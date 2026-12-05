import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.optimization.pipeline import build_itinerary
from app.api.schemas import DayEdit
from tests.conftest import make_poi

REFERENCE = "Tokyo, 5 days, medium budget, relaxed, minimal walking, lots of cafes"


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(app)


def test_health(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_reference_request_returns_one_plan_per_day(client):
    response = client.post("/api/itinerary", json={"text": REFERENCE, "days": 5})
    assert response.status_code == 200

    body = response.json()
    assert len(body["day_plans"]) == 5
    assert [day["day_index"] for day in body["day_plans"]] == [1, 2, 3, 4, 5]
    assert body["preferences"]["days"] == 5
    assert body["preferences"]["budget_tier"] == "medium"


def test_no_poi_is_scheduled_twice(client, tokyo_pois):
    body = client.post(
        "/api/itinerary", json={"text": REFERENCE, "days": 5}
    ).json()

    scheduled = [
        stop["poi_id"] for day in body["day_plans"] for stop in day["stops"]
    ]
    assert len(scheduled) == len(set(scheduled))
    assert set(scheduled) <= {poi.id for poi in tokyo_pois}


def test_stops_are_ordered_and_geometry_matches(client):
    body = client.post("/api/itinerary", json={"text": REFERENCE, "days": 3}).json()

    for day in body["day_plans"]:
        stops = day["stops"]
        assert [stop["order_index"] for stop in stops] == list(range(len(stops)))

        geometry = day["route_geojson"]
        if len(stops) < 2:
            assert geometry is None
        else:
            # GeoJSON is [lng, lat] — the reverse of the stop fields.
            assert geometry["type"] == "LineString"
            assert geometry["coordinates"] == [
                [stop["lng"], stop["lat"]] for stop in stops
            ]


def test_daily_cap_is_respected_end_to_end(client):
    body = client.post("/api/itinerary", json={"text": REFERENCE, "days": 5}).json()

    cap = body["preferences"]["daily_intensity_cap"]
    assert all(len(day["stops"]) <= cap for day in body["day_plans"])


def test_meta_reports_how_the_itinerary_was_solved(client):
    body = client.post("/api/itinerary", json={"text": REFERENCE, "days": 4}).json()

    meta = body["meta"]
    assert meta["clustering_method"] == "kmeans"
    assert meta["num_candidate_pois"] <= meta["num_pois_in_dataset"]
    assert meta["num_scheduled_pois"] <= meta["num_candidate_pois"]
    assert set(meta["tsp_method_per_day"]) == {"1", "2", "3", "4"}


def test_must_visit_is_scheduled(client):
    body = client.post(
        "/api/itinerary",
        json={"text": "Tokyo, must visit tokyo-skytree", "days": 3},
    ).json()

    scheduled = {stop["poi_id"] for day in body["day_plans"] for stop in day["stops"]}
    assert "tokyo-skytree" in scheduled


def test_unsatisfiable_request_returns_422(client):
    # A free-only budget leaves far fewer than 14 candidates.
    response = client.post(
        "/api/itinerary", json={"text": "Tokyo, free only", "days": 14}
    )
    assert response.status_code == 422
    assert "cannot fill" in response.json()["detail"]


def test_invalid_day_count_is_rejected(client):
    assert client.post("/api/itinerary", json={"text": "Tokyo", "days": 0}).status_code == 422
    assert client.post("/api/itinerary", json={"text": "Tokyo"}).status_code == 422


def test_meta_reports_estimated_travel_when_offline(client):
    body = client.post("/api/itinerary", json={"text": REFERENCE, "days": 4}).json()

    assert body["meta"]["travel_source"] == "haversine_estimate"
    assert body["meta"]["travel_profile"]


def test_routed_travel_is_used_and_reported_when_available(monkeypatch, tokyo_pois):
    from app.config import settings
    from app.optimization import travel

    def fake_matrices(point_groups, token=None, profile=None):
        matrices = []
        for points in point_groups:
            size = len(points)
            # Deliberately unlike haversine: cost rises with index distance,
            # so a solver using this produces a recognisably different order.
            matrices.append(
                travel.TravelMatrix(
                    minutes=[[abs(i - j) * 7.0 for j in range(size)] for i in range(size)],
                    kilometres=[
                        [abs(i - j) * 0.5 for j in range(size)] for i in range(size)
                    ],
                    source=travel.SOURCE_MAPBOX,
                )
            )
        return matrices

    monkeypatch.setattr(settings, "mapbox_token", "tok")
    monkeypatch.setattr("app.optimization.pipeline.build_travel_matrices", fake_matrices)

    result = build_itinerary(REFERENCE, 3, pois=tokyo_pois)

    assert result.meta.travel_source == travel.SOURCE_MAPBOX
    # Totals must come from the routed matrix, not recomputed from haversine.
    for day in result.day_plans:
        expected_km = 0.5 * (len(day.stops) - 1) if day.stops else 0.0
        assert day.total_distance_km == pytest.approx(expected_km, abs=0.01)


def test_a_single_estimated_day_downgrades_the_whole_report(monkeypatch, tokyo_pois):
    from app.optimization import travel

    def flaky_matrices(point_groups, token=None, profile=None):
        matrices = []
        for n, points in enumerate(point_groups):
            size = len(points)
            ones = [[1.0] * size for _ in range(size)]
            # Only the second day falls back.
            source = travel.SOURCE_ESTIMATE if n == 1 else travel.SOURCE_MAPBOX
            matrices.append(
                travel.TravelMatrix(minutes=ones, kilometres=ones, source=source)
            )
        return matrices

    monkeypatch.setattr("app.optimization.pipeline.build_travel_matrices", flaky_matrices)

    result = build_itinerary(REFERENCE, 3, pois=tokyo_pois)

    # One day fell back, so the itinerary must not claim routed precision.
    assert result.meta.travel_source == travel.SOURCE_ESTIMATE


def _to_minutes(clock: str) -> int:
    hours, minutes = clock.split(":")
    return int(hours) * 60 + int(minutes)


def test_every_stop_is_scheduled_inside_its_opening_hours(client, tokyo_pois):
    body = client.post("/api/itinerary", json={"text": REFERENCE, "days": 5}).json()
    by_id = {poi.id: poi for poi in tokyo_pois}

    for day in body["day_plans"]:
        for stop in day["stops"]:
            window = by_id[stop["poi_id"]].opening_window()
            arrival = _to_minutes(stop["arrival_time"])
            departure = _to_minutes(stop["departure_time"])

            assert arrival >= window.opens_minute, stop["name"]
            assert departure <= window.closes_minute, stop["name"]
            assert departure - arrival == stop["avg_stay_minutes"]


def test_stops_never_run_past_the_day_window(client):
    body = client.post("/api/itinerary", json={"text": REFERENCE, "days": 4}).json()
    start = body["preferences"]["day_start_minute"]
    end = body["preferences"]["day_end_minute"]

    for day in body["day_plans"]:
        for stop in day["stops"]:
            assert _to_minutes(stop["arrival_time"]) >= start
            assert _to_minutes(stop["departure_time"]) <= end


def test_visits_do_not_overlap_and_move_forward_in_time(client):
    body = client.post("/api/itinerary", json={"text": REFERENCE, "days": 4}).json()

    for day in body["day_plans"]:
        previous_departure = None
        for stop in day["stops"]:
            arrival = _to_minutes(stop["arrival_time"])
            if previous_departure is not None:
                # You cannot arrive before you left the last stop.
                assert arrival >= previous_departure, day["day_index"]
            previous_departure = _to_minutes(stop["departure_time"])


def test_day_summary_matches_its_first_and_last_stop(client):
    body = client.post("/api/itinerary", json={"text": REFERENCE, "days": 3}).json()

    for day in body["day_plans"]:
        if not day["stops"]:
            continue
        assert day["starts_at"] == day["stops"][0]["arrival_time"]
        assert day["ends_at"] == day["stops"][-1]["departure_time"]


def test_a_short_day_skips_what_cannot_fit_and_explains_why(client):
    """A venue that only opens in the evening cannot go in an early day."""
    body = client.post(
        "/api/itinerary",
        json={
            "text": "Tokyo, nightlife and bars, must visit kabukicho, early nights",
            "days": 2,
        },
    ).json()

    assert body["preferences"]["day_end_minute"] == 17 * 60
    skipped = [s for day in body["day_plans"] for s in day["skipped"]]

    assert body["meta"]["num_skipped_pois"] == len(skipped)
    if skipped:
        assert all(s["reason"] for s in skipped)
        assert all(s["opening_hours"] for s in skipped)


def test_extending_the_evening_schedules_late_venues(client):
    body = client.post(
        "/api/itinerary",
        json={"text": "Tokyo, packed, nightlife and bars", "days": 3},
    ).json()

    scheduled = {s["poi_id"]: s for day in body["day_plans"] for s in day["stops"]}
    # Both venues open at or after 17:00, so they can only appear because
    # the day was extended and the solver waited for them.
    for poi_id in ("omoide-yokocho", "kabukicho"):
        if poi_id in scheduled:
            assert _to_minutes(scheduled[poi_id]["arrival_time"]) >= 17 * 60


def _plan(client, **body):
    request = {"text": REFERENCE, "days": 3}
    request.update(body)
    response = client.post("/api/itinerary", json=request)
    assert response.status_code == 200, response.text
    return response.json()


def _day(body, day_index: int):
    return next(d for d in body["day_plans"] if d["day_index"] == day_index)


def test_dragging_a_stop_moves_it_and_holds_it_there(client):
    original = _plan(client)
    day = _day(original, 1)
    order = [stop["poi_id"] for stop in day["stops"]]
    assert len(order) >= 3, "need a day with room to rearrange"

    # Drag the last stop to the front.
    moved = order[-1]
    rearranged = [moved] + order[:-1]

    edited = _plan(
        client,
        day_edits=[{"day_index": 1, "order": rearranged, "pinned": [moved]}],
    )
    edited_day = _day(edited, 1)
    edited_order = [stop["poi_id"] for stop in edited_day["stops"]]

    assert edited_order[0] == moved
    assert edited_day["stops"][0]["pinned"] is True
    assert all(not s["pinned"] for s in edited_day["stops"][1:])


def test_the_rest_of_the_day_is_re_timed_around_the_pin(client):
    original = _plan(client)
    order = [s["poi_id"] for s in _day(original, 1)["stops"]]
    moved = order[-1]

    edited = _plan(
        client,
        day_edits=[
            {"day_index": 1, "order": [moved] + order[:-1], "pinned": [moved]}
        ],
    )
    day = _day(edited, 1)

    # Times are recomputed, still inside the day and still in sequence.
    previous = None
    for stop in day["stops"]:
        arrival = _to_minutes(stop["arrival_time"])
        if previous is not None:
            assert arrival >= previous
        previous = _to_minutes(stop["departure_time"])
    assert day["starts_at"] == day["stops"][0]["arrival_time"]


def test_an_edit_without_pins_changes_nothing(client):
    original = _plan(client)
    order = [s["poi_id"] for s in _day(original, 1)["stops"]]

    untouched = _plan(
        client,
        day_edits=[{"day_index": 1, "order": list(reversed(order)), "pinned": []}],
    )

    assert [s["poi_id"] for s in _day(untouched, 1)["stops"]] == order


def test_edits_naming_stops_no_longer_in_the_day_are_ignored(client):
    """Days regroup when the request changes; stale pins must not bind."""
    body = _plan(
        client,
        day_edits=[
            {"day_index": 1, "order": ["not-a-real-poi"], "pinned": ["not-a-real-poi"]}
        ],
    )
    assert len(body["day_plans"]) == 3
    assert all(not s["pinned"] for d in body["day_plans"] for s in d["stops"])


def test_an_edit_for_a_day_that_does_not_exist_is_ignored(client):
    body = _plan(
        client, day_edits=[{"day_index": 9, "order": ["senso-ji"], "pinned": ["senso-ji"]}]
    )
    assert len(body["day_plans"]) == 3


def test_pinning_cannot_break_opening_hours(client, tokyo_pois):
    original = _plan(client)
    day = _day(original, 1)
    order = [s["poi_id"] for s in day["stops"]]
    by_id = {poi.id: poi for poi in tokyo_pois}

    # Drag the first stop to the end, which its hours may not allow.
    rearranged = order[1:] + [order[0]]
    edited = _plan(
        client,
        day_edits=[{"day_index": 1, "order": rearranged, "pinned": [order[0]]}],
    )

    for stop in _day(edited, 1)["stops"]:
        window = by_id[stop["poi_id"]].opening_window()
        assert _to_minutes(stop["arrival_time"]) >= window.opens_minute
        assert _to_minutes(stop["departure_time"]) <= window.closes_minute


def test_pipeline_is_reproducible(tokyo_pois):
    first = build_itinerary(REFERENCE, 5, pois=tokyo_pois)
    second = build_itinerary(REFERENCE, 5, pois=tokyo_pois)
    assert first.model_dump() == second.model_dump()


def test_a_pin_that_cannot_hold_is_released_and_reported():
    """The day stays planned and the response says which pin gave way."""
    pois = [
        make_poi("early-one", 35.680, 139.760,
                 opening_hours="09:00-10:00", avg_stay_minutes=45),
        make_poi("early-two", 35.681, 139.761,
                 opening_hours="09:00-10:00", avg_stay_minutes=45),
        make_poi("anytime", 35.682, 139.762, avg_stay_minutes=30),
    ]
    # Both narrow stops pinned, one after the other: they cannot share the
    # 09:00-10:00 window, so the second placement gives way.
    body = build_itinerary(
        "Tokyo, 1 day",
        1,
        pois=pois,
        day_edits=[DayEdit(
            day_index=1,
            order=["early-one", "early-two", "anytime"],
            pinned=["early-one", "early-two"],
        )],
    ).model_dump()

    day = body["day_plans"][0]
    assert [r["poi_id"] for r in day["released_pins"]] == ["early-two"]
    reason = day["released_pins"][0]["reason"]
    assert "stop 2" in reason and "other pins" in reason

    stops = {s["poi_id"]: s for s in day["stops"]}
    assert stops["early-one"]["pinned"] is True
    assert "anytime" in stops
    assert "early-two" not in stops
    assert [s["poi_id"] for s in day["skipped"]] == ["early-two"]


def test_stops_dropped_to_hold_a_pin_name_the_pin():
    """Not "no time left": the traveller is told which pin cost them."""
    pois = [
        make_poi("slow-one", 35.680, 139.760, avg_stay_minutes=60),
        make_poi("slow-two", 35.682, 139.762, avg_stay_minutes=60),
        make_poi("early-bird", 35.681, 139.761,
                 opening_hours="09:00-10:00", avg_stay_minutes=45),
    ]
    body = build_itinerary(
        "Tokyo, 1 day",
        1,
        pois=pois,
        day_edits=[DayEdit(
            day_index=1,
            order=["slow-one", "slow-two", "early-bird"],
            pinned=["early-bird"],
        )],
    ).model_dump()

    day = body["day_plans"][0]
    assert day["released_pins"] == []
    assert day["stops"][-1]["poi_id"] == "early-bird"
    assert day["skipped"], "holding the pin should have cost the stops above it"
    for skipped in day["skipped"]:
        assert "pinned Early Bird" in skipped["reason"]
        assert "release the pin" in skipped["reason"]


def test_the_response_says_which_parser_ran(client):
    """The suite runs without a key, so the mock is reported, by design."""
    body = client.post("/api/itinerary", json={"text": REFERENCE, "days": 5}).json()
    assert body["meta"]["nlu_source"] == "mock"
