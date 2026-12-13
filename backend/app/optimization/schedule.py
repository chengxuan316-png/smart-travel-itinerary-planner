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
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from ortools.constraint_solver import pywrapcp, routing_enums_pb2

from app import telemetry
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

#: How far past the traveller's end a day may run when they lengthened a
#: stop in it. They chose to keep every stop and let the day run on; this
#: only stops a day from running into the next morning.
LATE_ALLOWANCE_MINUTES = 240
LATEST_MINUTE = 24 * 60 - 1

#: Per minute a stop runs past the traveller's end, on a day allowed to run
#: late. Low enough that keeping a stop beats ending on time, so a day with
#: a longer stay runs on rather than losing what was in it.
LATE_PENALTY_WEIGHT = 1

#: Leaving out a meal costs this much: lunch is worth a long detour.
MEAL_DROP_PENALTY = 1500

#: When bookings or lengthened stops cannot all be held, they become
#: droppable at this cost: kept whenever any schedule allows it.
SOFT_HOLD_PENALTY = 100_000

#: A day with a hotel may end this long after its last stop: the way back.
_RETURN_MINUTES = 240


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


@dataclass(frozen=True)
class DayRules:
    """What the traveller fixed about a day, beyond the order of its stops.

    `booked` holds a stop at the time they booked (poi id -> arrival minute),
    whatever its listed hours say: they know their ticket. `meals` narrows a
    restaurant's arrival to a meal window (poi id -> earliest, latest).
    `keep` are stops not to drop: the ones they lengthened. `may_run_late`
    lets the day run past its end rather than lose a stop. `hotel_index`
    is the hotel's row in the travel matrix: the day leaves from it and
    returns to it.
    """

    booked: Mapping[str, int] = field(default_factory=dict)
    meals: Mapping[str, Tuple[int, int]] = field(default_factory=dict)
    keep: frozenset = frozenset()
    may_run_late: bool = False
    hotel_index: Optional[int] = None


NO_RULES = DayRules()


def day_bounds(
    pois: Sequence[POI], preferences: Preferences, rules: DayRules = NO_RULES
) -> Tuple[int, int]:
    """The span the day may use: its hours, stretched for bookings and late days."""
    start, end = preferences.day_start_minute, preferences.day_end_minute
    if rules.may_run_late:
        end = min(end + LATE_ALLOWANCE_MINUTES, LATEST_MINUTE)
    for poi in pois:
        booked = rules.booked.get(poi.id)
        if booked is not None:
            start = min(start, booked)
            end = max(end, min(booked + poi.avg_stay_minutes, 24 * 60))
    return start, end


def arrival_window(
    poi: POI, start: int, end: int, rules: DayRules = NO_RULES
) -> Optional[Tuple[int, int]]:
    """When the traveller may arrive at a stop, or None if it cannot fit at all.

    Checked before building the model: an impossible window would make the
    whole solve infeasible rather than costing one stop.
    """
    booked = rules.booked.get(poi.id)
    if booked is not None:
        return booked, booked
    window = poi.opening_window().clipped_to(start, end)
    earliest = window.opens_minute
    latest = window.closes_minute - poi.avg_stay_minutes
    if poi.entry_margin:
        latest = min(latest, poi.opening_window().closes_minute - poi.entry_margin)
    meal = rules.meals.get(poi.id)
    if meal is not None:
        earliest, latest = max(earliest, meal[0]), min(latest, meal[1])
    return (earliest, latest) if latest >= earliest else None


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
    rules: DayRules = NO_RULES,
) -> DaySchedule:
    """Order and time a day's stops, dropping any that cannot be fitted.

    `arrangement` carries the traveller's own edits: pinned stops keep the
    rank they were given and are not dropped, while everything else is
    re-solved around them. `rules` carries bookings, meals, the hotel and
    whether the day may run late.
    """
    start, end = day_bounds(pois, preferences, rules)
    windows = {poi.id: arrival_window(poi, start, end, rules) for poi in pois}
    schedulable = [poi for poi in pois if windows[poi.id] is not None]
    unschedulable = [poi for poi in pois if windows[poi.id] is None]

    if not schedulable:
        return DaySchedule([], list(pois), 0.0, METHOD_TRIVIAL)

    if len(schedulable) == 1:
        poi = schedulable[0]
        earliest, latest = windows[poi.id]
        arrival = earliest
        if rules.hotel_index is not None:
            here = pois.index(poi)
            out = int(round(matrix.minutes[rules.hotel_index][here]))
            arrival = min(max(earliest, start + out), latest)
        return DaySchedule(
            stops=[ScheduledStop(poi, arrival)],
            dropped=unschedulable,
            travel_minutes=0.0,
            method=METHOD_TRIVIAL,
        )

    pins = _usable_pins(schedulable, arrangement)

    def solve(held: Sequence[str], strict: bool = True):
        return _solve(
            pois, schedulable, matrix, preferences, arrangement, held,
            rules, windows, start, end, strict,
        )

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
        # Bookings or lengthened stops that cannot all be held: keep as many
        # as fit, and let the caller say which one gave way.
        kept, released = [], list(pins)
        solved = solve([], strict=False)

    if solved is None:
        # Unreachable in practice: with nothing strict every stop is droppable.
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
    rules: DayRules,
    windows: Dict[str, Optional[Tuple[int, int]]],
    start: int,
    end: int,
    strict: bool = True,
) -> Optional[Tuple[List[ScheduledStop], List[int]]]:
    """Build and solve one day's model with `pins` held at their ranks.

    Returns the scheduled stops and their indices into `pois`, or None when
    no schedule satisfies the pins. With `strict` off, bookings and kept
    stops may be dropped, at a cost that keeps them whenever they fit.
    """
    index_in_full = {poi.id: i for i, poi in enumerate(pois)}
    size = len(schedulable)
    dummy = size
    hotel = rules.hotel_index

    manager = pywrapcp.RoutingIndexManager(size + 1, 1, dummy)
    routing = pywrapcp.RoutingModel(manager)

    def row(node: int) -> Optional[int]:
        """The node's row in the matrix; the dummy is the hotel, if any."""
        if node == dummy:
            return hotel
        return index_in_full[schedulable[node].id]

    def travel_between(from_index: int, to_index: int) -> int:
        """Just the trip. Without a hotel the dummy is free at both ends."""
        a = row(manager.IndexToNode(from_index))
        b = row(manager.IndexToNode(to_index))
        if a is None or b is None or a == b:
            return 0
        return int(round(matrix.minutes[a][b]))

    def elapsed(from_index: int, to_index: int) -> int:
        """Minutes spent at the origin plus the trip to the destination.

        The dummy node is the open-path trick: it costs nothing to leave or
        enter, so the tour OR-Tools solves reads as a path. With a hotel it
        is the hotel, and leaving or returning to it takes the trip.
        """
        from_node = manager.IndexToNode(from_index)
        stay = 0 if from_node == dummy else schedulable[from_node].avg_stay_minutes
        return stay + travel_between(from_index, to_index)

    # Arc cost is travel only. Time spent *at* a stop must stay out of the
    # objective: it belongs in the schedule, but charging for it would make
    # a long visit look expensive and get it dropped for being interesting.
    cost_index = routing.RegisterTransitCallback(travel_between)
    routing.SetArcCostEvaluatorOfAllVehicles(cost_index)

    horizon = end + (_RETURN_MINUTES if hotel is not None else 0)
    transit_index = routing.RegisterTransitCallback(elapsed)
    routing.AddDimension(
        transit_index,
        # Slack is waiting time: arriving before a place opens is allowed.
        end - start,
        horizon,
        False,  # the day does not start at time zero, it starts at day_start
        "Time",
    )
    time_dimension = routing.GetDimensionOrDie("Time")

    # Charge for how much of the traveller's day gets used up, so idle time
    # is no longer free — whether it sits between two stops or in front of
    # the first one. The windows stay hard constraints; this only changes
    # which feasible schedule the solver prefers.
    time_dimension.SetCumulVarSoftUpperBound(
        routing.End(0), start, IDLE_PENALTY_WEIGHT
    )

    pinned_nodes = [node for node, poi in enumerate(schedulable) if poi.id in pins]

    for node, poi in enumerate(schedulable):
        index = manager.NodeToIndex(node)
        earliest, latest = windows[poi.id]
        time_dimension.CumulVar(index).SetRange(earliest, latest)
        if rules.may_run_late:
            # Running on is allowed, but each minute past the stated end
            # still counts, so the day runs no later than it has to.
            time_dimension.SetCumulVarSoftUpperBound(
                index,
                max(0, preferences.day_end_minute - poi.avg_stay_minutes),
                LATE_PENALTY_WEIGHT,
            )
        if node in pinned_nodes:
            # The traveller put this one here on purpose, so it is not the
            # solver's to drop. If the pins cannot all hold, `schedule_day`
            # releases one and solves again.
            continue
        if poi.id in rules.booked or poi.id in rules.keep:
            if not strict:
                routing.AddDisjunction([index], SOFT_HOLD_PENALTY)
            continue
        # Dropping is allowed but expensive, and least expensive for the
        # stops that matched the request worst.
        # The stay is added back because the idle charge on the day's end
        # counts time spent *at* stops too: without it a long visit looked
        # like that much dead time, and a day open until 21:30 ended at
        # 16:00 having dropped a museum it had room for. With it, keeping a
        # stop costs only the travel and waiting it adds.
        penalty = (
            DROP_PENALTY_BASE
            + poi.avg_stay_minutes
            + int(score_poi(poi, preferences) * DROP_PENALTY_PER_SCORE)
        )
        if poi.id in rules.meals:
            penalty += MEAL_DROP_PENALTY
        routing.AddDisjunction([index], penalty)

    _pin_ranks(
        routing,
        manager,
        time_dimension,
        schedulable,
        pinned_nodes,
        arrangement,
        horizon,
    )

    time_dimension.CumulVar(routing.Start(0)).SetRange(start, end)
    time_dimension.CumulVar(routing.End(0)).SetRange(start, horizon)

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
        span.set_attribute("solver.problem", "day")
        span.set_attribute("solver.nodes", manager.GetNumberOfNodes())
        solution = routing.SolveWithParameters(params)
        span.set_attribute("solver.found", solution is not None)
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
