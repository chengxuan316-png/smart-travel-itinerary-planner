import pytest

from app.models.preferences import Preferences
from app.optimization.schedule import (
    METHOD_VRPTW,
    DayArrangement,
    schedule_day,
)
from app.optimization.travel import TravelMatrix
from tests.conftest import make_poi


def prefs(**overrides) -> Preferences:
    base = {"city": "Tokyo", "days": 1, "daily_intensity_cap": 8}
    base.update(overrides)
    return Preferences(**base)


def matrix_of(minutes) -> TravelMatrix:
    """A travel matrix with the given minutes and matching token distances."""
    km = [[m / 12.0 for m in row] for row in minutes]
    return TravelMatrix(minutes=minutes, kilometres=km, source="test")


def even_matrix(size: int, minutes: float = 10.0) -> TravelMatrix:
    grid = [[0.0 if i == j else minutes for j in range(size)] for i in range(size)]
    return matrix_of(grid)


def test_stops_are_scheduled_within_their_opening_hours():
    pois = [
        make_poi("morning", 35.6, 139.7, opening_hours="09:00-11:00", avg_stay_minutes=30),
        make_poi("afternoon", 35.6, 139.7, opening_hours="11:00-18:00", avg_stay_minutes=30),
    ]
    result = schedule_day(pois, even_matrix(2), prefs())

    assert result.dropped == []
    by_id = {s.poi.id: s for s in result.stops}
    assert 9 * 60 <= by_id["morning"].arrival_minute
    assert by_id["morning"].departure_minute <= 11 * 60
    assert 11 * 60 <= by_id["afternoon"].arrival_minute
    assert by_id["afternoon"].departure_minute <= 18 * 60


def test_visits_are_ordered_by_time():
    pois = [
        make_poi("late", 35.6, 139.7, opening_hours="12:00-18:00", avg_stay_minutes=30),
        make_poi("early", 35.6, 139.7, opening_hours="09:00-10:30", avg_stay_minutes=30),
    ]
    result = schedule_day(pois, even_matrix(2), prefs())

    assert [s.poi.id for s in result.stops] == ["early", "late"]
    arrivals = [s.arrival_minute for s in result.stops]
    assert arrivals == sorted(arrivals)


def test_a_stop_that_cannot_fit_the_day_is_dropped():
    # Opens at 18:00 and wants 90 minutes, on a day ending at 19:00.
    pois = [
        make_poi("open-all-day", 35.6, 139.7, opening_hours="24/7", avg_stay_minutes=60),
        make_poi("night-bar", 35.6, 139.7, opening_hours="18:00-24:00", avg_stay_minutes=90),
    ]
    result = schedule_day(pois, even_matrix(2), prefs())

    assert [p.id for p in result.dropped] == ["night-bar"]
    assert [s.poi.id for s in result.stops] == ["open-all-day"]


def test_extending_the_day_rescues_a_late_stop():
    pois = [
        make_poi("night-bar", 35.6, 139.7, opening_hours="18:00-24:00", avg_stay_minutes=90),
    ]
    tight = schedule_day(pois, even_matrix(1), prefs())
    generous = schedule_day(pois, even_matrix(1), prefs(day_end_minute=23 * 60))

    assert tight.stops == []
    assert [s.poi.id for s in generous.stops] == ["night-bar"]


def test_waiting_for_a_place_to_open_is_allowed():
    """Waiting is legal — it just has to be worth it.

    Here the late stop is explicitly requested, so the solver accepts a
    long gap to reach it rather than dropping it.
    """
    pois = [
        make_poi("first", 35.6, 139.7, opening_hours="24/7", avg_stay_minutes=30),
        make_poi("opens-late", 35.6, 139.7, opening_hours="15:00-18:00", avg_stay_minutes=30),
    ]
    result = schedule_day(
        pois, even_matrix(2, minutes=5.0), prefs(must_visit=["opens-late"])
    )

    assert result.dropped == []
    late = next(s for s in result.stops if s.poi.id == "opens-late")
    first = next(s for s in result.stops if s.poi.id == "first")
    assert late.arrival_minute >= 15 * 60
    # The gap really is idle time, not travel.
    assert late.arrival_minute - first.departure_minute > 60


def test_a_long_wait_for_an_unwanted_stop_is_not_taken():
    """The 298-minute-gap case, in miniature.

    Nothing about the request asks for the late venue, so buying it with
    hours of dead time is the wrong trade.
    """
    pois = [
        make_poi("first", 35.6, 139.7, opening_hours="24/7", avg_stay_minutes=30),
        make_poi("opens-late", 35.6, 139.7, opening_hours="17:00-23:00", avg_stay_minutes=60),
    ]
    result = schedule_day(pois, even_matrix(2, minutes=5.0), prefs())

    assert [p.id for p in result.dropped] == ["opens-late"]
    assert [s.poi.id for s in result.stops] == ["first"]


def test_a_wanted_stop_justifies_the_wait():
    """Same shape, but the traveller asked for this kind of place."""
    pois = [
        make_poi("first", 35.6, 139.7, opening_hours="24/7", avg_stay_minutes=30),
        make_poi(
            "opens-late",
            35.6,
            139.7,
            category="nightlife",
            tags=["nightlife"],
            opening_hours="17:00-23:00",
            avg_stay_minutes=60,
        ),
    ]
    result = schedule_day(
        pois,
        even_matrix(2, minutes=5.0),
        prefs(day_end_minute=23 * 60, tag_weights={"nightlife": 4.0}),
    )

    assert result.dropped == []
    assert {s.poi.id for s in result.stops} == {"first", "opens-late"}


def test_the_morning_is_not_thrown_away_to_hide_a_gap():
    """Idle time is counted from the start of the traveller's day.

    Penalising only the span between stops let the solver remove a midday
    gap by starting hours late instead, which is the same dead time moved
    to the morning.
    """
    pois = [
        make_poi("anytime", 35.6, 139.7, opening_hours="24/7", avg_stay_minutes=30),
        make_poi("also-anytime", 35.6, 139.7, opening_hours="24/7", avg_stay_minutes=30),
    ]
    result = schedule_day(pois, even_matrix(2, minutes=10.0), prefs())

    assert len(result.stops) == 2
    assert result.stops[0].arrival_minute == 9 * 60


def test_a_long_visit_is_not_dropped_for_being_long():
    """Time spent at a stop is not charged to the objective.

    If it were, an interesting 90-minute museum would look more expensive
    than a dull 20-minute one and get dropped first.
    """
    pois = [
        make_poi("quick", 35.6, 139.7, opening_hours="24/7", avg_stay_minutes=20),
        make_poi("long-museum", 35.6, 139.7, opening_hours="24/7", avg_stay_minutes=90),
    ]
    result = schedule_day(pois, even_matrix(2, minutes=10.0), prefs())

    assert result.dropped == []
    assert len(result.stops) == 2


def test_too_many_stops_for_the_time_available_drops_some():
    # Six stops, 90 minutes each, 40 minutes between: far past a 10-hour day.
    pois = [
        make_poi(f"p{i}", 35.6, 139.7, opening_hours="24/7", avg_stay_minutes=90)
        for i in range(6)
    ]
    result = schedule_day(pois, even_matrix(6, minutes=40.0), prefs())

    assert len(result.stops) < 6
    assert len(result.dropped) == 6 - len(result.stops)

    # Whatever survived must still fit the day end to end.
    last = max(result.stops, key=lambda s: s.arrival_minute)
    assert last.departure_minute <= 19 * 60


def test_the_worst_match_is_dropped_first():
    common = {"opening_hours": "24/7", "avg_stay_minutes": 200}
    pois = [
        make_poi("dull", 35.6, 139.7, category="landmark", **common),
        make_poi("wanted", 35.6, 139.7, category="cafe", tags=["cafe"], **common),
        make_poi("also-dull", 35.6, 139.7, category="landmark", **common),
    ]
    result = schedule_day(
        pois, even_matrix(3, minutes=30.0), prefs(tag_weights={"cafe": 5.0})
    )

    assert len(result.stops) < 3
    assert "wanted" in {s.poi.id for s in result.stops}


def test_a_must_visit_survives_the_squeeze():
    common = {"opening_hours": "24/7", "avg_stay_minutes": 200}
    pois = [
        make_poi("filler-a", 35.6, 139.7, **common),
        make_poi("essential", 35.6, 139.7, **common),
        make_poi("filler-b", 35.6, 139.7, **common),
    ]
    result = schedule_day(
        pois, even_matrix(3, minutes=30.0), prefs(must_visit=["essential"])
    )

    assert "essential" in {s.poi.id for s in result.stops}


def test_travel_time_is_reported_for_the_solved_order():
    pois = [
        make_poi(f"p{i}", 35.6, 139.7, opening_hours="24/7", avg_stay_minutes=30)
        for i in range(3)
    ]
    result = schedule_day(pois, even_matrix(3, minutes=10.0), prefs())

    assert len(result.stops) == 3
    assert result.travel_minutes == pytest.approx(20.0)  # two legs of ten
    assert result.method == METHOD_VRPTW


def flexible_day(count: int):
    """Stops with no opening-hours pressure, so only pinning decides order."""
    return [
        make_poi(f"p{i}", 35.6, 139.7, opening_hours="24/7", avg_stay_minutes=30)
        for i in range(count)
    ]


def arrangement_of(order, pinned):
    return DayArrangement(order=[p.id for p in order], pinned=frozenset(pinned))


def test_an_untouched_day_is_unaffected_by_the_arrangement():
    """Order without pins is only a reference, never a constraint."""
    pois = flexible_day(4)
    matrix = even_matrix(4)

    solved = schedule_day(pois, matrix, prefs())
    reordered = schedule_day(
        pois, matrix, prefs(), DayArrangement(order=[p.id for p in reversed(pois)])
    )

    assert [s.poi.id for s in solved.stops] == [s.poi.id for s in reordered.stops]


def test_a_pinned_stop_holds_the_position_it_was_given():
    pois = flexible_day(4)
    # The traveller drags p3 to the front.
    wanted = [pois[3], pois[0], pois[1], pois[2]]

    result = schedule_day(
        pois, even_matrix(4), prefs(), arrangement_of(wanted, {"p3"})
    )

    assert [s.poi.id for s in result.stops][0] == "p3"


def test_a_pin_in_the_middle_keeps_its_rank():
    pois = flexible_day(5)
    wanted = [pois[1], pois[2], pois[4], pois[0], pois[3]]

    result = schedule_day(
        pois, even_matrix(5), prefs(), arrangement_of(wanted, {"p4"})
    )

    scheduled = [s.poi.id for s in result.stops]
    assert scheduled.index("p4") == 2


def test_unpinned_stops_are_still_free_to_be_reordered():
    """The pin fixes one rank; the rest is still the solver's to arrange."""
    pois = flexible_day(4)
    # p0 pinned first. The others are arranged in an order the solver is
    # free to improve on, since travel between them differs.
    minutes = [
        [0.0, 30.0, 60.0, 90.0],
        [30.0, 0.0, 5.0, 40.0],
        [60.0, 5.0, 0.0, 5.0],
        [90.0, 40.0, 5.0, 0.0],
    ]
    wanted = [pois[0], pois[3], pois[1], pois[2]]

    result = schedule_day(
        pois, matrix_of(minutes), prefs(), arrangement_of(wanted, {"p0"})
    )

    scheduled = [s.poi.id for s in result.stops]
    assert scheduled[0] == "p0"
    # The cheap chain after p0 is p1 -> p2 -> p3, not the arranged order.
    assert scheduled == ["p0", "p1", "p2", "p3"]


def test_two_pins_keep_their_relative_order():
    pois = flexible_day(5)
    wanted = [pois[4], pois[1], pois[0], pois[2], pois[3]]

    result = schedule_day(
        pois, even_matrix(5), prefs(), arrangement_of(wanted, {"p4", "p0"})
    )

    scheduled = [s.poi.id for s in result.stops]
    assert scheduled.index("p4") < scheduled.index("p0")
    assert scheduled[0] == "p4"
    assert scheduled.index("p0") == 2


def test_a_pinned_stop_is_not_dropped_to_save_time():
    """Pinning is a decision the traveller made; the solver does not undo it.

    Unpinned, this late venue is dropped rather than waited for.
    """
    pois = [
        make_poi("first", 35.6, 139.7, opening_hours="24/7", avg_stay_minutes=30),
        make_poi("opens-late", 35.6, 139.7, opening_hours="17:00-23:00", avg_stay_minutes=60),
    ]
    matrix = even_matrix(2, minutes=5.0)

    without_pin = schedule_day(pois, matrix, prefs())
    with_pin = schedule_day(
        pois,
        matrix,
        prefs(),
        DayArrangement(order=["first", "opens-late"], pinned=frozenset({"opens-late"})),
    )

    assert [p.id for p in without_pin.dropped] == ["opens-late"]
    assert with_pin.dropped == []
    assert "opens-late" in {s.poi.id for s in with_pin.stops}


def test_pinning_respects_opening_hours(tokyo_pois):
    """Hours stay hard constraints — a pin cannot schedule a shut venue."""
    morning = make_poi(
        "morning-only", 35.6, 139.7, opening_hours="09:00-11:00", avg_stay_minutes=30
    )
    others = flexible_day(3)
    pois = others + [morning]
    # Dragged to last, which its hours cannot support alongside the rest.
    wanted = others + [morning]

    result = schedule_day(
        pois, even_matrix(4, minutes=45.0), prefs(), arrangement_of(wanted, {"morning-only"})
    )

    for stop in result.stops:
        window = stop.poi.opening_window()
        assert stop.arrival_minute >= window.opens_minute
        assert stop.departure_minute <= window.closes_minute


def test_an_unsatisfiable_pin_reports_rather_than_crashing():
    """Two stops each pinned to a slot the other needs."""
    a = make_poi("a", 35.6, 139.7, opening_hours="09:00-10:00", avg_stay_minutes=45)
    b = make_poi("b", 35.6, 139.7, opening_hours="09:00-10:00", avg_stay_minutes=45)
    # b pinned first, though both need almost the same narrow window.
    result = schedule_day(
        [a, b],
        even_matrix(2, minutes=30.0),
        prefs(),
        DayArrangement(order=["b", "a"], pinned=frozenset({"a", "b"})),
    )

    assert len(result.stops) + len(result.dropped) == 2


def narrow_pair_and_filler():
    """Two stops that cannot share their narrow morning window, plus a free one."""
    a = make_poi("a", 35.6, 139.7, opening_hours="09:00-10:00", avg_stay_minutes=45)
    b = make_poi("b", 35.6, 139.7, opening_hours="09:00-10:00", avg_stay_minutes=45)
    c = make_poi("c", 35.6, 139.7, opening_hours="24/7", avg_stay_minutes=30)
    return [a, b, c]


def test_conflicting_pins_release_the_later_one_and_keep_the_day():
    """The day used to come back empty; now only the conflicting pin goes."""
    pois = narrow_pair_and_filler()
    result = schedule_day(
        pois,
        even_matrix(3, minutes=30.0),
        prefs(),
        DayArrangement(order=["b", "a", "c"], pinned=("b", "a")),
    )

    assert [p.id for p in result.released_pins] == ["a"]
    scheduled = [s.poi.id for s in result.stops]
    assert scheduled[0] == "b"
    assert "c" in scheduled
    assert [p.id for p in result.dropped] == ["a"]


def test_placement_order_decides_which_pin_gives_way():
    pois = narrow_pair_and_filler()
    result = schedule_day(
        pois,
        even_matrix(3, minutes=30.0),
        prefs(),
        DayArrangement(order=["b", "a", "c"], pinned=("a", "b")),
    )

    # "a" was placed first, so it stands; "b" is the placement undone.
    assert [p.id for p in result.released_pins] == ["b"]
    assert "a" in {s.poi.id for s in result.stops}


def test_a_lone_pin_is_held_by_dropping_unpinned_stops_ahead_of_it():
    """Not a release: precedence only binds stops that stay in the day.

    Pinned behind three slow stops its 11:00 close cannot follow, the pin
    still holds — the solver drops unpinned stops ranked above it until it fits. Pins
    only conflict with each other, because only pinned stops are undroppable.
    """
    morning = make_poi(
        "morning-only", 35.6, 139.7, opening_hours="09:00-11:00", avg_stay_minutes=30
    )
    others = flexible_day(3)
    pois = others + [morning]

    result = schedule_day(
        pois,
        even_matrix(4, minutes=45.0),
        prefs(),
        DayArrangement(order=[p.id for p in pois], pinned=("morning-only",)),
    )

    assert result.released_pins == []
    assert [s.poi.id for s in result.stops][-1] == "morning-only"
    assert result.dropped, "the stops ahead of it should have given way"
    assert all(p.id.startswith("p") for p in result.dropped)
    # And they are reported as displaced by the pin, not as out of time.
    assert result.displaced_by_pins == result.dropped


def test_stops_that_never_fit_are_not_blamed_on_a_pin():
    """A stop dropped with or without the pin stays a time problem."""
    pois = flexible_day(2) + [
        make_poi("tiny-window", 35.6, 139.7, opening_hours="09:00-09:20",
                 avg_stay_minutes=15),
        # Dropped even unpinned: waiting until 17:00 costs more than it is worth.
        make_poi("opens-late", 35.6, 139.7, opening_hours="17:00-23:00",
                 avg_stay_minutes=60),
    ]
    # Unpinned, tiny-window goes first and fits; pinning p1 first pushes it
    # past its window, so it is displaced. opens-late was never going to fit.
    result = schedule_day(
        pois,
        even_matrix(4, minutes=10.0),
        prefs(),
        DayArrangement(order=["p1", "tiny-window", "p0", "opens-late"], pinned=("p1",)),
    )
    assert "opens-late" in {p.id for p in result.dropped}
    assert [p.id for p in result.displaced_by_pins] == ["tiny-window"]

    unpinned = schedule_day(pois, even_matrix(4, minutes=10.0), prefs())
    assert unpinned.displaced_by_pins == []


def test_a_day_without_drops_reports_nothing_displaced():
    pois = flexible_day(4)
    wanted = [pois[3], pois[0], pois[1], pois[2]]
    result = schedule_day(
        pois, even_matrix(4), prefs(), arrangement_of(wanted, {"p3"})
    )
    assert result.dropped == [] and result.displaced_by_pins == []


def test_satisfiable_pins_release_nothing():
    pois = flexible_day(4)
    wanted = [pois[3], pois[0], pois[1], pois[2]]
    result = schedule_day(
        pois, even_matrix(4), prefs(), arrangement_of(wanted, {"p3"})
    )
    assert result.released_pins == []


def test_pins_naming_unknown_stops_are_ignored():
    pois = flexible_day(3)
    result = schedule_day(
        pois,
        even_matrix(3),
        prefs(),
        DayArrangement(order=["ghost", "p0"], pinned=frozenset({"ghost"})),
    )

    assert len(result.stops) == 3


def test_empty_and_single_stop_days():
    assert schedule_day([], even_matrix(0), prefs()).stops == []

    solo = [make_poi("only", 35.6, 139.7, opening_hours="10:00-12:00")]
    result = schedule_day(solo, even_matrix(1), prefs())
    assert len(result.stops) == 1
    assert result.stops[0].arrival_minute == 10 * 60


def test_scheduling_is_reproducible():
    pois = [
        make_poi("a", 35.6, 139.7, opening_hours="09:00-13:00", avg_stay_minutes=40),
        make_poi("b", 35.6, 139.7, opening_hours="12:00-17:00", avg_stay_minutes=40),
        make_poi("c", 35.6, 139.7, opening_hours="24/7", avg_stay_minutes=40),
    ]
    first = schedule_day(pois, even_matrix(3), prefs())
    second = schedule_day(pois, even_matrix(3), prefs())

    assert [(s.poi.id, s.arrival_minute) for s in first.stops] == [
        (s.poi.id, s.arrival_minute) for s in second.stops
    ]


def test_real_dataset_day_respects_hours(tokyo_pois):
    asakusa = [p for p in tokyo_pois if p.district == "Asakusa"]
    result = schedule_day(asakusa, even_matrix(len(asakusa), minutes=8.0), prefs())

    for stop in result.stops:
        window = stop.poi.opening_window()
        assert stop.arrival_minute >= window.opens_minute, stop.poi.id
        assert stop.departure_minute <= window.closes_minute, stop.poi.id
        assert stop.departure_minute <= 19 * 60
