"""Time-window scheduling for a single day.

Phase 1 ordered a day's stops by travel cost alone, which could send you to
a temple before it opens or a museum after it shuts. This solves the same
route as a TSP with time windows: every stop must be reached while it is
open and while the traveller's day is still running, allowing for how long
they linger at each one.

Two things follow from adding time:

* A stop can become unschedulable — a bar opening at 18:00 cannot be fitted
  into a day ending at 19:00 if you want an hour there. Those are dropped
  rather than failing the whole day, and reported so the caller can say so.
* Waiting is allowed. Arriving before a place opens is legal; the schedule
  simply shows the wait.

Pins the traveller set are hard constraints. When they admit no schedule
together, the one that breaks feasibility is released and reported, and the
rest of the day is still solved.

Pure: same stops, matrix and preferences in, same schedule out.
"""

from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

from ortools.constraint_solver import pywrapcp, routing_enums_pb2

from app.candidates.filter import score_poi
from app.models.poi import POI
from app.models.preferences import Preferences
from app.optimization.travel import TravelMatrix

METHOD_VRPTW = "ortools_vrptw"
METHOD_TRIVIAL = "trivial"

#: What one minute of the traveller's day costs, measured from when their
#: day begins to when the last stop ends. Time windows stay hard
#: constraints; this is what makes the solver care about *dead* time.
#:
#: Without it a day would idle five hours to reach a bar opening at 17:00,
#: because waiting was free. Measuring from the stated day start rather than
#: from the first arrival matters: penalising only the span between stops
#: lets the solver "fix" a midday gap by starting at 13:52 instead, which
#: removes the gap by throwing away the morning. Both are idle time, and
#: this counts both.
IDLE_PENALTY_WEIGHT = 1

#: Cost of leaving a stop out, in the same minute currency. Read it as: a
#: stop is worth roughly this much dead time before dropping it is the
#: better trade.
DROP_PENALTY_BASE = 200

#: Added per point of match score, so a stop the traveller actually asked
#: for justifies a much longer wait than a filler one. Must-visit POIs carry
#: a large score bonus and stay effectively undroppable.
DROP_PENALTY_PER_SCORE = 300

#: Guided local search always spends its whole budget, and this is paid per
#: day of every plan. Schedules were byte-identical down to 30ms across the
#: request shapes tried, so 60ms is margin rather than need.
_SOLVER_TIME_LIMIT_MS = 60


@dataclass(frozen=True)
class DayArrangement:
    """What the traveller did to a day by hand.

    `order` is the day as they arranged it; `pinned` are the stops they
    placed deliberately, in the order they placed them. Pinned stops hold
    their rank in that order and are not dropped; everything else is
    re-solved around them. The placement order only matters when pins
    conflict: earlier ones are kept and the later one is released.

    Order without pins carries no weight — it is only the reference the
    pinned ranks are read against, so re-solving an untouched day is
    unaffected by whatever order it happens to be in.
    """

    order: Sequence[str] = ()
    pinned: Sequence[str] = ()

    def rank_of(self, poi_id: str) -> Optional[int]:
        try:
            return list(self.order).index(poi_id)
        except ValueError:
            return None

    @property
    def is_empty(self) -> bool:
        return not self.pinned


EMPTY_ARRANGEMENT = DayArrangement()


@dataclass(frozen=True)
class ScheduledStop:
    poi: POI
    arrival_minute: int

    @property
    def departure_minute(self) -> int:
        return self.arrival_minute + self.poi.avg_stay_minutes


@dataclass(frozen=True)
class DaySchedule:
    """A solved day: what to visit, when, and what would not fit."""

    stops: List[ScheduledStop]
    dropped: List[POI]
    travel_minutes: float
    method: str
    #: Pinned stops whose pin could not be honoured alongside the others.
    #: Each is then placed by the solver like any other stop (or dropped).
    released_pins: List[POI] = field(default_factory=list)
    #: Dropped stops that fit the day without the pins: the solver gave them
    #: up to hold a pinned stop where the traveller put it. A subset of
    #: `dropped`, reported so the reason can name the pin, not the clock.
    displaced_by_pins: List[POI] = field(default_factory=list)

    @property
    def pois(self) -> List[POI]:
        return [stop.poi for stop in self.stops]


def _fits_in_day(poi: POI, preferences: Preferences) -> bool:
    """Whether a stop could be visited at all on a day this long.

    Checked before building the model: an impossible window would make the
    whole solve infeasible rather than costing one stop.
    """
    window = poi.opening_window().clipped_to(
        preferences.day_start_minute, preferences.day_end_minute
    )
    return window.closes_minute - window.opens_minute >= poi.avg_stay_minutes


def _latest_arrival(poi: POI, preferences: Preferences) -> int:
    window = poi.opening_window().clipped_to(
        preferences.day_start_minute, preferences.day_end_minute
    )
    return window.closes_minute - poi.avg_stay_minutes


def _earliest_arrival(poi: POI, preferences: Preferences) -> int:
    window = poi.opening_window().clipped_to(
        preferences.day_start_minute, preferences.day_end_minute
    )
    return window.opens_minute


def _pin_ranks(
    routing,
    manager,
    time_dimension,
    schedulable: Sequence[POI],
    pinned_nodes: Sequence[int],
    arrangement: DayArrangement,
    horizon: int,
) -> None:
    """Hold each pinned stop at the rank the traveller gave it.

    Expressed as precedence on arrival times: everything they placed above a
    pinned stop must be visited before it, everything below after. That
    leaves the unpinned stops free to permute among themselves on either
    side, which is the "re-optimize around it" half of the behaviour.

    A stop the solver drops must not constrain anything, so each precedence
    is relaxed by the horizon when the other stop is inactive. Without that,
    a dropped stop's leftover arrival variable can make the day look
    infeasible.
    """
    if not pinned_nodes:
        return

    solver = routing.solver()
    ranks = {
        node: arrangement.rank_of(poi.id) for node, poi in enumerate(schedulable)
    }

    for pinned in pinned_nodes:
        pinned_rank = ranks[pinned]
        pinned_cumul = time_dimension.CumulVar(manager.NodeToIndex(pinned))

        for node, rank in ranks.items():
            if node == pinned or rank is None or rank == pinned_rank:
                continue

            other_index = manager.NodeToIndex(node)
            other_cumul = time_dimension.CumulVar(other_index)
            slack = horizon * (1 - routing.ActiveVar(other_index))

            if rank < pinned_rank:
                solver.Add(other_cumul <= pinned_cumul + slack)
            else:
                solver.Add(pinned_cumul <= other_cumul + slack)


def _travel_minutes_between(
    matrix: TravelMatrix, order: Sequence[int]
) -> float:
    return sum(
        matrix.minutes[order[i]][order[i + 1]] for i in range(len(order) - 1)
    )


def schedule_day(
    pois: List[POI],
    matrix: TravelMatrix,
    preferences: Preferences,
    arrangement: DayArrangement = EMPTY_ARRANGEMENT,
) -> DaySchedule:
    """Order and time a day's stops, dropping any that cannot be fitted.

    `arrangement` carries the traveller's own edits: pinned stops keep the
    rank they were given and are not dropped, while everything else is
    re-solved around them.
    """
    schedulable = [poi for poi in pois if _fits_in_day(poi, preferences)]
    unschedulable = [poi for poi in pois if not _fits_in_day(poi, preferences)]

    if not schedulable:
        return DaySchedule([], list(pois), 0.0, METHOD_TRIVIAL)

    if len(schedulable) == 1:
        poi = schedulable[0]
        return DaySchedule(
            stops=[ScheduledStop(poi, _earliest_arrival(poi, preferences))],
            dropped=unschedulable,
            travel_minutes=0.0,
            method=METHOD_TRIVIAL,
        )

    pins = _usable_pins(schedulable, arrangement)

    def solve(held: Sequence[str]):
        return _solve(pois, schedulable, matrix, preferences, arrangement, held)

    solved = solve(pins)
    kept: List[str] = list(pins)
    released: List[str] = []
    if solved is None:
        # The pins admit no schedule together. Rather than empty the day,
        # re-admit them in the order they were placed and release whichever
        # one breaks feasibility: earlier decisions stand, and the placement
        # that caused the conflict is the one undone.
        kept = []
        for pin in pins:
            attempt = solve(kept + [pin])
            if attempt is None:
                released.append(pin)
            else:
                kept.append(pin)
                solved = attempt
        if solved is None:
            solved = solve([])

    if solved is None:
        # Unreachable in practice: with no pins every stop is droppable.
        return DaySchedule([], list(pois), 0.0, METHOD_VRPTW)

    stops, visited = solved
    scheduled_ids = {stop.poi.id for stop in stops}
    dropped = unschedulable + [
        poi for poi in schedulable if poi.id not in scheduled_ids
    ]
    by_id = {poi.id: poi for poi in schedulable}

    # A pin is honoured partly by dropping stops ranked around it, which
    # would otherwise read as "no time left". Re-solving without pins tells
    # the two apart: a stop that fits then was displaced by a pin.
    displaced: List[POI] = []
    lost = [poi for poi in schedulable if poi.id not in scheduled_ids]
    if kept and lost:
        unpinned = solve([])
        fits_unpinned = {stop.poi.id for stop in unpinned[0]} if unpinned else set()
        displaced = [poi for poi in lost if poi.id in fits_unpinned]

    return DaySchedule(
        stops=stops,
        dropped=dropped,
        travel_minutes=_travel_minutes_between(matrix, visited),
        method=METHOD_VRPTW,
        released_pins=[by_id[pin] for pin in released],
        displaced_by_pins=displaced,
    )


def _usable_pins(
    schedulable: Sequence[POI], arrangement: DayArrangement
) -> List[str]:
    """Pins that name a schedulable stop with a rank, in placement order.

    A set carries no placement order, so it is read in rank order instead.
    """
    present = {poi.id for poi in schedulable}
    placed = (
        list(arrangement.pinned)
        if isinstance(arrangement.pinned, (list, tuple))
        else sorted(arrangement.pinned, key=lambda pin: arrangement.rank_of(pin) or 0)
    )
    return [
        pin
        for pin in dict.fromkeys(placed)
        if pin in present and arrangement.rank_of(pin) is not None
    ]


def _solve(
    pois: List[POI],
    schedulable: List[POI],
    matrix: TravelMatrix,
    preferences: Preferences,
    arrangement: DayArrangement,
    pins: Sequence[str],
) -> Optional[Tuple[List[ScheduledStop], List[int]]]:
    """Build and solve one day's model with `pins` held at their ranks.

    Returns the scheduled stops and their indices into `pois`, or None when
    no schedule satisfies the pins.
    """
    index_in_full = {poi.id: i for i, poi in enumerate(pois)}
    size = len(schedulable)
    dummy = size

    manager = pywrapcp.RoutingIndexManager(size + 1, 1, dummy)
    routing = pywrapcp.RoutingModel(manager)

    def travel_between(from_index: int, to_index: int) -> int:
        """Just the trip, with the dummy node free at both ends."""
        from_node = manager.IndexToNode(from_index)
        to_node = manager.IndexToNode(to_index)
        if from_node == dummy or to_node == dummy:
            return 0

        a = index_in_full[schedulable[from_node].id]
        b = index_in_full[schedulable[to_node].id]
        return int(round(matrix.minutes[a][b]))

    def elapsed(from_index: int, to_index: int) -> int:
        """Minutes spent at the origin plus the trip to the destination.

        The dummy node is the open-path trick: it costs nothing to leave or
        enter, so the tour OR-Tools solves reads as a path.
        """
        from_node = manager.IndexToNode(from_index)
        if from_node == dummy:
            return 0
        return schedulable[from_node].avg_stay_minutes + travel_between(
            from_index, to_index
        )

    # Arc cost is travel only. Time spent *at* a stop must stay out of the
    # objective: it belongs in the schedule, but charging for it would make
    # a long visit look expensive and get it dropped for being interesting.
    cost_index = routing.RegisterTransitCallback(travel_between)
    routing.SetArcCostEvaluatorOfAllVehicles(cost_index)

    transit_index = routing.RegisterTransitCallback(elapsed)
    routing.AddDimension(
        transit_index,
        # Slack is waiting time: arriving before a place opens is allowed.
        preferences.day_length_minutes,
        preferences.day_end_minute,
        False,  # the day does not start at time zero, it starts at day_start
        "Time",
    )
    time_dimension = routing.GetDimensionOrDie("Time")

    # Charge for how much of the traveller's day gets used up, so idle time
    # is no longer free — whether it sits between two stops or in front of
    # the first one. The windows stay hard constraints; this only changes
    # which feasible schedule the solver prefers.
    time_dimension.SetCumulVarSoftUpperBound(
        routing.End(0), preferences.day_start_minute, IDLE_PENALTY_WEIGHT
    )

    pinned_nodes = [node for node, poi in enumerate(schedulable) if poi.id in pins]

    for node, poi in enumerate(schedulable):
        index = manager.NodeToIndex(node)
        time_dimension.CumulVar(index).SetRange(
            _earliest_arrival(poi, preferences), _latest_arrival(poi, preferences)
        )
        if node in pinned_nodes:
            # The traveller put this one here on purpose, so it is not the
            # solver's to drop. If the pins cannot all hold, `schedule_day`
            # releases one and solves again.
            continue
        # Dropping is allowed but expensive, and least expensive for the
        # stops that matched the request worst.
        penalty = DROP_PENALTY_BASE + int(
            score_poi(poi, preferences) * DROP_PENALTY_PER_SCORE
        )
        routing.AddDisjunction([index], penalty)

    _pin_ranks(
        routing,
        manager,
        time_dimension,
        schedulable,
        pinned_nodes,
        arrangement,
        preferences.day_end_minute,
    )

    for endpoint in (routing.Start(0), routing.End(0)):
        time_dimension.CumulVar(endpoint).SetRange(
            preferences.day_start_minute, preferences.day_end_minute
        )

    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = (
        routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    )
    params.local_search_metaheuristic = (
        routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    )
    params.time_limit.FromMilliseconds(_SOLVER_TIME_LIMIT_MS)

    solution = routing.SolveWithParameters(params)
    if solution is None:
        return None

    stops: List[ScheduledStop] = []
    visited: List[int] = []
    index = routing.Start(0)
    while not routing.IsEnd(index):
        node = manager.IndexToNode(index)
        if node != dummy:
            arrival = solution.Min(time_dimension.CumulVar(index))
            stops.append(ScheduledStop(schedulable[node], arrival))
            visited.append(index_in_full[schedulable[node].id])
        index = solution.Value(routing.NextVar(index))

    return stops, visited
