"""Stop ordering within a single day.

A day's route is an *open path*: it ends at the last stop rather than
returning to the first. Naive TSP formulations solve a closed tour, which
would order a day's stops to loop back and produce visibly worse routes.

Two solvers behind one entry point:

* few stops  -> OR-Tools routing, effectively optimal at this size
* many stops -> nearest-neighbour construction + 2-opt improvement

Both return the same shape, so callers never branch on which one ran.

Pure: same POIs in, same order out. No global state.
"""

from typing import List, Optional, Sequence, Tuple

from ortools.constraint_solver import pywrapcp, routing_enums_pb2

from app import telemetry
from app.models.poi import POI
from app.optimization.distance import distance_matrix

#: At or below this many stops, solve with OR-Tools; above it, use the
#: heuristic. OR-Tools is near-instant at this size, and a day rarely
#: exceeds it — the heuristic exists so the solver degrades gracefully
#: rather than becoming the bottleneck.
EXACT_SOLVE_MAX_POIS = 8

METHOD_EXACT = "ortools_exact"
METHOD_HEURISTIC = "nearest_neighbor_2opt"
METHOD_TRIVIAL = "trivial"

#: OR-Tools costs must be integers. The matrix may be in minutes or in
#: kilometres, so scale by a fixed factor to keep three decimals of
#: precision either way.
_COST_SCALE = 1000

#: Guided local search never stops early — it always spends its whole
#: budget — so this is paid in full on every day of every plan. At eight
#: stops the optimum is reached in single-digit milliseconds; 60ms is a
#: safety margin, and the brute-force comparison in the tests is what
#: guarantees it is still enough.
_SOLVER_TIME_LIMIT_MS = 60


def _points(pois: Sequence[POI]) -> List[Tuple[float, float]]:
    return [(poi.lat, poi.lng) for poi in pois]


def _solve_exact(matrix: List[List[float]]) -> List[int]:
    """Open-path TSP via OR-Tools.

    A dummy node at zero cost to and from every real stop turns the closed
    tour OR-Tools solves into an open path: the tour enters at the first
    stop and leaves after the last, and dropping the dummy leaves the path.
    """
    size = len(matrix)
    dummy = size

    manager = pywrapcp.RoutingIndexManager(size + 1, 1, dummy)
    routing = pywrapcp.RoutingModel(manager)

    def cost(from_index: int, to_index: int) -> int:
        from_node = manager.IndexToNode(from_index)
        to_node = manager.IndexToNode(to_index)
        if from_node == dummy or to_node == dummy:
            return 0
        return int(round(matrix[from_node][to_node] * _COST_SCALE))

    transit_index = routing.RegisterTransitCallback(cost)
    routing.SetArcCostEvaluatorOfAllVehicles(transit_index)

    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = (
        routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    )
    params.local_search_metaheuristic = (
        routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    )
    params.time_limit.FromMilliseconds(_SOLVER_TIME_LIMIT_MS)

    # Each OR-Tools search is a span: a slow solve shows up as exactly that.
    with telemetry.tracer.start_as_current_span("solver.ortools") as span:
        span.set_attribute("solver.problem", "route")
        span.set_attribute("solver.nodes", manager.GetNumberOfNodes())
        solution = routing.SolveWithParameters(params)
        span.set_attribute("solver.found", solution is not None)
    if solution is None:
        raise RuntimeError("OR-Tools found no route")

    order: List[int] = []
    index = routing.Start(0)
    while not routing.IsEnd(index):
        node = manager.IndexToNode(index)
        if node != dummy:
            order.append(node)
        index = solution.Value(routing.NextVar(index))

    return order


def _nearest_neighbour(matrix: List[List[float]], start: int) -> List[int]:
    size = len(matrix)
    unvisited = set(range(size)) - {start}
    order = [start]
    while unvisited:
        current = order[-1]
        nxt = min(unvisited, key=lambda node: (matrix[current][node], node))
        order.append(nxt)
        unvisited.remove(nxt)
    return order


def _order_length(matrix: List[List[float]], order: Sequence[int]) -> float:
    return sum(matrix[order[i]][order[i + 1]] for i in range(len(order) - 1))


def _two_opt(matrix: List[List[float]], order: List[int]) -> List[int]:
    """Improve an open path by reversing segments while it helps."""
    improved = True
    best = list(order)
    while improved:
        improved = False
        for i in range(len(best) - 1):
            for j in range(i + 1, len(best)):
                candidate = best[:i] + best[i : j + 1][::-1] + best[j + 1 :]
                if _order_length(matrix, candidate) < _order_length(matrix, best) - 1e-12:
                    best = candidate
                    improved = True
    return best


def _solve_heuristic(matrix: List[List[float]]) -> List[int]:
    """Nearest-neighbour from every start, each refined by 2-opt.

    Trying all starts matters for an open path, where the endpoints are free
    and a bad start cannot be recovered by looping back.
    """
    best_order: List[int] = []
    best_length = float("inf")
    for start in range(len(matrix)):
        candidate = _two_opt(matrix, _nearest_neighbour(matrix, start))
        length = _order_length(matrix, candidate)
        if length < best_length - 1e-12:
            best_order, best_length = candidate, length
    return best_order


def order_route(
    pois: List[POI], cost_matrix: Optional[List[List[float]]] = None
) -> Tuple[List[POI], float, str]:
    """Order one day's stops into the cheapest open path.

    `cost_matrix` is what gets minimised — real travel minutes when routing
    data is available. Without it the solver falls back to straight-line
    distance, and the returned total is in kilometres rather than minutes.

    Returns the ordered POIs, the total cost along that path in the matrix's
    own units, and which solver produced it.
    """
    if len(pois) < 2:
        return list(pois), 0.0, METHOD_TRIVIAL

    points = _points(pois)
    matrix = cost_matrix if cost_matrix is not None else distance_matrix(points)

    if len(matrix) != len(pois):
        raise ValueError(
            f"cost_matrix has {len(matrix)} rows for {len(pois)} stops"
        )

    if len(pois) <= EXACT_SOLVE_MAX_POIS:
        order, method = _solve_exact(matrix), METHOD_EXACT
    else:
        order, method = _solve_heuristic(matrix), METHOD_HEURISTIC

    if sorted(order) != list(range(len(pois))):
        raise RuntimeError(f"{method} produced an invalid route: {order}")

    return [pois[i] for i in order], _order_length(matrix, order), method
