"""The traveller's own say over a day: stays, bookings, hours, hotel, meals."""

import pytest
from fastapi.testclient import TestClient

from app.api.schemas import Booking, DayHours, Hotel, Meals
from app.main import app
from app.models.preferences import Preferences
from app.optimization.pipeline import build_itinerary
from app.optimization.schedule import DayRules, schedule_day
from app.optimization.travel import TravelMatrix
from app.places.google_places import CATEGORIES, stay_for
from tests.conftest import make_poi


def prefs(**overrides) -> Preferences:
    base = {"city": "Tokyo", "days": 1, "daily_intensity_cap": 8}
    base.update(overrides)
    return Preferences(**base)


def even_matrix(size: int, minutes: float = 10.0) -> TravelMatrix:
    grid = [[0.0 if i == j else minutes for j in range(size)] for i in range(size)]
    return TravelMatrix(grid, [[m / 12 for m in row] for row in grid], "test")


# --- default stays -------------------------------------------------------

def _category(name: str):
    return next(c for c in CATEGORIES if c.name == name)


def test_a_famous_museum_gets_longer_than_a_small_one():
    museum = _category("museum")
    assert stay_for(museum, 120_000) == 180
    assert stay_for(museum, 100) < museum.avg_stay_minutes
    assert stay_for(museum, None) == museum.avg_stay_minutes


def test_meals_and_coffee_keep_their_stay_however_popular():
    cafe = _category("cafe")
    assert stay_for(cafe, 120_000) == cafe.avg_stay_minutes


# --- scheduler rules ------------------------------------------------------

def test_a_booking_holds_the_stop_at_its_time_even_outside_listed_hours():
    pois = [
        make_poi("a", 35.6, 139.7, avg_stay_minutes=60),
        make_poi("tour", 35.6, 139.7, opening_hours="10:00-12:00", avg_stay_minutes=60),
    ]
    day = schedule_day(pois, even_matrix(2), prefs(), rules=DayRules(booked={"tour": 14 * 60}))
    by_id = {s.poi.id: s for s in day.stops}
    assert by_id["tour"].arrival_minute == 14 * 60
    assert "a" in by_id


def test_a_lengthened_stay_lets_the_day_run_late_instead_of_dropping():
    pois = [make_poi(f"p{i}", 35.6, 139.7, avg_stay_minutes=120) for i in range(5)]
    strict = schedule_day(pois, even_matrix(5), prefs())
    late = schedule_day(
        pois, even_matrix(5), prefs(), rules=DayRules(keep=frozenset({"p0"}), may_run_late=True)
    )
    assert strict.dropped  # 10 h of stays do not fit 09:00-19:00
    assert late.dropped == []
    assert late.stops[-1].departure_minute > 19 * 60


def test_a_meal_is_placed_inside_its_window():
    pois = [
        make_poi("sight-1", 35.6, 139.7, avg_stay_minutes=90),
        make_poi("sight-2", 35.6, 139.7, avg_stay_minutes=90),
        make_poi("lunch", 35.6, 139.7, category="restaurant", avg_stay_minutes=60),
    ]
    rules = DayRules(meals={"lunch": (12 * 60, 13 * 60)})
    day = schedule_day(pois, even_matrix(3), prefs(), rules=rules)
    lunch = next(s for s in day.stops if s.poi.id == "lunch")
    assert 12 * 60 <= lunch.arrival_minute <= 13 * 60


def test_the_day_leaves_from_the_hotel():
    pois = [make_poi("a", 35.6, 139.7), make_poi("b", 35.6, 139.7)]
    # Hotel is row 2, 40 minutes from everything.
    grid = [[0, 10, 40], [10, 0, 40], [40, 40, 0]]
    matrix = TravelMatrix(grid, [[m / 12 for m in r] for r in grid], "test")
    day = schedule_day(pois, matrix, prefs(), rules=DayRules(hotel_index=2))
    assert day.stops[0].arrival_minute >= 9 * 60 + 40


# --- pipeline ---------------------------------------------------------------

def _city():
    sights = [
        make_poi(f"sight-{i}", 35.68 + i * 0.002, 139.76, category="museum", avg_stay_minutes=60)
        for i in range(8)
    ]
    food = [
        make_poi(
            "noodles", 35.684, 139.761, category="restaurant", tags=["food"],
            opening_hours="11:00-22:00", avg_stay_minutes=60, price_tier="low",
            rating=4.6, rating_count=900,
        ),
    ]
    return sights + food


def test_stay_minutes_change_the_stop_and_keep_the_planner_default():
    plan = build_itinerary("museums", 1, pois=_city(), stay_minutes={"sight-0": 150})
    stop = next(s for d in plan.day_plans for s in d.stops if s.poi_id == "sight-0")
    assert stop.avg_stay_minutes == 150
    assert stop.default_stay_minutes == 60
    assert stop.stay_set


def test_a_day_with_its_own_hours_uses_them_and_holds_fewer_stops():
    full = build_itinerary("museums", 2, pois=_city())
    short = build_itinerary(
        "museums", 2, pois=_city(),
        day_hours=[DayHours(day_index=1, start_minute=15 * 60, end_minute=19 * 60)],
    )
    day_one = short.day_plans[0]
    assert day_one.hours_start == "15:00"
    assert all(s.arrival_time >= "15:00" for s in day_one.stops)
    assert len(day_one.stops) <= len(full.day_plans[0].stops)


def test_lunch_is_added_near_the_day():
    plan = build_itinerary("museums", 1, pois=_city(), meals=Meals(lunch_minute=12 * 60 + 30))
    lunch = [s for s in plan.day_plans[0].stops if s.meal == "lunch"]
    assert [s.poi_id for s in lunch] == ["noodles"]
    assert "11:45" <= lunch[0].arrival_time <= "13:15"


def test_a_booking_moves_the_stop_to_its_day():
    plan = build_itinerary(
        "museums", 2, pois=_city(),
        bookings=[Booking(poi_id="sight-7", day_index=1, minute=16 * 60)],
    )
    day_one = plan.day_plans[0]
    booked = next(s for s in day_one.stops if s.poi_id == "sight-7")
    assert booked.booked and booked.arrival_time == "16:00"


def test_hotel_legs_bracket_each_day():
    plan = build_itinerary(
        "museums", 1, pois=_city(), hotel=Hotel(name="Hotel", lat=35.69, lng=139.77)
    )
    legs = plan.day_plans[0].hotel_legs
    assert legs[0].from_poi_id == "hotel" and legs[-1].to_poi_id == "hotel"


def test_the_api_rejects_a_day_shorter_than_an_hour():
    client = TestClient(app)
    response = client.post(
        "/api/itinerary",
        json={
            "text": "museums", "days": 1, "city": "Tokyo",
            "day_hours": [{"day_index": 1, "start_minute": 600, "end_minute": 630}],
        },
    )
    assert response.status_code == 422


def test_a_long_visit_is_kept_when_the_day_has_room_for_it():
    # Regression: the idle charge counted time at stops, so a 3 h visit that
    # fitted easily was dropped and a day open until 21:30 ended mid-afternoon.
    pois = [
        make_poi("morning", 35.6, 139.7, opening_hours="09:30-17:00", avg_stay_minutes=135),
        make_poi("evening", 35.6, 139.7, opening_hours="08:00-22:00", avg_stay_minutes=180),
    ]
    grid = [[0, 40], [40, 0]]
    matrix = TravelMatrix(grid, [[m / 12 for m in r] for r in grid], "test")
    day = schedule_day(pois, matrix, prefs(day_start_minute=600, day_end_minute=1290))
    assert day.dropped == []
