"""One-day routes: neighbourhood walks, hand-written walks and hikes, and route days in a plan."""

import json

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.day_routes import curated
from app.day_routes.generated import MIN_SEPARATION_KM, neighbourhood_routes
from app.main import app
from app.models.poi import POI
from app.optimization.distance import haversine_km
from app.optimization.pipeline import build_itinerary

ROUTE = {
    "id": "testville-coast",
    "city": "Testville",
    "kind": "hike",
    "title": "Coast walk",
    "summary": "Along the coast.",
    "distance_km": 6,
    "walking_minutes": 120,
    "duration_text": "2 h",
    "start": "09:00",
    "stops": [
        {"key": "a", "name": "North beach", "query": "North beach", "stay": 20, "note": "Start."},
        {"key": "b", "name": "Headland", "query": "Headland", "stay": 10, "via": ["Lookout"]},
        {"key": "c", "name": "South beach", "query": "South beach", "stay": 30},
    ],
}

COORDS = {
    "North beach": (-33.890, 151.270),
    "Headland": (-33.900, 151.268),
    "Lookout": (-33.910, 151.266),
    "South beach": (-33.920, 151.258),
}


@pytest.fixture
def curated_files(tmp_path, monkeypatch):
    routes = tmp_path / "curated_routes.json"
    routes.write_text(json.dumps({"routes": [ROUTE]}))
    places = tmp_path / "curated_route_places.json"
    monkeypatch.setattr(curated, "ROUTES_PATH", routes)
    monkeypatch.setattr(curated, "PLACES_PATH", places)
    return places


@pytest.fixture
def fake_search(monkeypatch):
    calls = []

    def locate(query, city):
        calls.append(query)
        lat, lng = COORDS[query]
        return f"ChIJ{abs(hash(query))}", lat, lng

    monkeypatch.setattr(settings, "google_places_api_key", "test-key")
    monkeypatch.setattr(curated.google_places, "locate", locate)
    return calls


# --- neighbourhood routes -----------------------------------------------------


def test_neighbourhood_routes_are_walkable_days_in_different_areas(tokyo_pois):
    routes = neighbourhood_routes(tokyo_pois, "Tokyo")
    assert 1 <= len(routes) <= 3
    for route in routes:
        assert route.kind == "neighbourhood"
        assert route.day.route_id == route.id
        assert len(route.day.stops) >= 3
    centres = [r.id for r in routes]
    assert len(set(centres)) == len(centres)
    by_id = {p.id: p for p in tokyo_pois}
    picked = [by_id[r.id.split("-around-")[1]] for r in routes]
    for i, a in enumerate(picked):
        for b in picked[i + 1:]:
            assert haversine_km(a.lat, a.lng, b.lat, b.lng) >= MIN_SEPARATION_KM


# --- hand-written routes -------------------------------------------------------


def test_a_curated_route_keeps_its_order_and_adds_up_to_its_source(curated_files, fake_search):
    (raw,) = curated.routes_for("Testville, Nowhere")
    route = curated.build(raw, "Testville, Nowhere")

    assert [s.name for s in route.day.stops] == ["North beach", "Headland", "South beach"]
    assert route.day.route_kind == "hike"
    assert sum(leg.minutes for leg in route.day.legs) == pytest.approx(120, abs=1)
    assert sum(leg.km for leg in route.day.legs) == pytest.approx(6, abs=0.05)
    times = [s.arrival_time for s in route.day.stops]  # "HH:MM" sorts as time
    assert times == sorted(times) and route.day.starts_at == "09:00"
    assert route.stop_notes == {"testville-coast-a": "Start."}
    assert all(s.google_place_id for s in route.day.stops)


def test_curated_stops_are_looked_up_once_and_only_ids_and_coordinates_kept(curated_files, fake_search):
    (raw,) = curated.routes_for("Testville")
    curated.build(raw, "Testville")
    curated.build(raw, "Testville")
    assert len(fake_search) == 4  # once per stop and via point, not per build

    stored = json.loads(curated_files.read_text())
    assert set(stored["testville-coast/a"]) == {"place_id", "lat", "lng", "resolved_at"}


def test_stale_coordinates_are_looked_up_again(curated_files, fake_search):
    (raw,) = curated.routes_for("Testville")
    curated.build(raw, "Testville")
    stored = json.loads(curated_files.read_text())
    for entry in stored.values():
        entry["resolved_at"] -= curated.COORDINATES_MAX_AGE_SECONDS + 1
    curated_files.write_text(json.dumps(stored))
    curated.build(raw, "Testville")
    assert len(fake_search) == 8


def test_without_a_key_or_stored_places_a_curated_route_is_left_out(curated_files):
    (raw,) = curated.routes_for("Testville")
    assert curated.build(raw, "Testville") is None


def test_the_real_curated_routes_carry_their_source_and_facts():
    data = json.loads(curated.ROUTES_PATH.read_text())
    for route in data["routes"]:
        assert route["source_url"].startswith("https://")
        if route["kind"] != "daytrip":  # a day trip's time is in its hops instead
            assert route["distance_km"] > 0 and route["walking_minutes"] > 0
        assert len(route["stops"]) >= 2
        assert len({s["key"] for s in route["stops"]}) == len(route["stops"])


# --- route days in a plan --------------------------------------------------------


def test_a_route_day_takes_one_of_the_days_and_its_places_are_not_planned_again(tokyo_pois):
    route = neighbourhood_routes(tokyo_pois, "Tokyo")[0]
    plan = build_itinerary("", days=3, pois=tokyo_pois, city="Tokyo", route_days=[route.day])

    assert len(plan.day_plans) == 3
    last = plan.day_plans[-1]
    assert last.route_id == route.id and last.day_index == 3
    route_ids = {s.poi_id for s in route.day.stops}
    planned = {s.poi_id for d in plan.day_plans[:-1] for s in d.stops}
    assert not route_ids & planned


def test_a_trip_can_be_all_route_days(tokyo_pois):
    route = neighbourhood_routes(tokyo_pois, "Tokyo")[0]
    plan = build_itinerary("", days=1, pois=tokyo_pois, city="Tokyo", route_days=[route.day])
    assert [d.route_id for d in plan.day_plans] == [route.id]


def test_the_api_lists_routes_and_plans_with_them(curated_files):
    # curated_files: no hand-written routes or stored places from this machine leak in.
    client = TestClient(app)
    listed = client.get("/api/routes", params={"city": "Tokyo"})
    assert listed.status_code == 200
    routes = listed.json()["routes"]
    assert routes and all(r["kind"] == "neighbourhood" for r in routes)

    body = {"days": 2, "city": "Tokyo", "route_days": [routes[0]["id"]]}
    planned = client.post("/api/itinerary", json=body)
    assert planned.status_code == 200
    assert planned.json()["day_plans"][-1]["route_id"] == routes[0]["id"]

    unknown = client.post("/api/itinerary", json={**body, "route_days": ["nope"]})
    assert unknown.status_code == 422


def test_without_a_mapbox_token_the_path_joins_the_stops_in_order():
    points = [(-33.0, 151.0), (-33.1, 151.1)]
    assert curated.walking_path(points) == [[151.0, -33.0], [151.1, -33.1]]


def test_a_walking_path_follows_mapbox_when_it_answers(monkeypatch):
    monkeypatch.setattr(settings, "mapbox_token", "pk.test")
    line = [[151.0, -33.0], [151.05, -33.02], [151.1, -33.1]]

    class Answer:
        status_code = 200

        @staticmethod
        def json():
            return {"routes": [{"geometry": {"coordinates": line}}]}

    monkeypatch.setattr(curated.httpx, "get", lambda *a, **k: Answer())
    assert curated.walking_path([(-33.0, 151.0), (-33.1, 151.1)]) == line


def test_via_points_shape_the_line_but_are_not_stops(curated_files, fake_search):
    (raw,) = curated.routes_for("Testville")
    route = curated.build(raw, "Testville")
    assert len(route.day.stops) == 3
    assert [151.266, -33.910] in route.day.route_geojson.coordinates


# --- must-visits are never lost silently ------------------------------------------


def test_a_must_visit_takes_the_place_of_a_stop_nobody_asked_for(tokyo_pois):
    # Ask for more places in one corner than its day can hold.
    asakusa = [p for p in tokyo_pois if p.lng > 139.78][:6]
    plan = build_itinerary(
        "", days=3, pois=tokyo_pois, city="Tokyo", added=[p.id for p in asakusa],
    )
    planned = {s.poi_id for d in plan.day_plans for s in d.stops}
    skipped = {s.poi_id for d in plan.day_plans for s in d.skipped}
    for poi in asakusa:
        assert poi.id in planned or poi.id in skipped, poi.name


def test_a_day_trip_keeps_each_hops_own_transport(curated_files, fake_search):
    trip = {
        **ROUTE,
        "id": "testville-trip",
        "kind": "daytrip",
        "distance_km": 0,
        "walking_minutes": 0,
        "from_city": "1 h by train",
        "stops": [
            {"key": "a", "name": "North beach", "query": "North beach", "stay": 30,
             "to_next": {"mode": "transit", "minutes": 20, "note": "Local train"}},
            {"key": "c", "name": "South beach", "query": "South beach", "stay": 30},
        ],
    }
    curated_files.parent.joinpath("curated_routes.json").write_text(json.dumps({"routes": [trip]}))
    route = curated.build(curated.routes_for("Testville")[0], "Testville")
    (leg,) = route.day.legs
    assert (leg.mode, leg.minutes, leg.note) == ("transit", 20, "Local train")
    assert route.from_city == "1 h by train"
    assert route.day.ends_at == "10:20"  # 09:00 + 30 + 20 + 30
    assert len(route.day.route_geojson.coordinates) == 2  # no walking path across a train ride


def test_every_real_day_trip_says_how_each_hop_is_made():
    data = json.loads(curated.ROUTES_PATH.read_text())
    for route in data["routes"]:
        if route["kind"] != "daytrip":
            continue
        assert route.get("from_city")
        for stop in route["stops"][:-1]:
            assert stop["to_next"]["mode"] in ("walk", "transit")


def test_a_route_with_a_stop_found_far_away_is_left_out(curated_files, monkeypatch):
    far = dict(COORDS, **{"South beach": (-27.47, 153.02)})  # Brisbane, not the coast here

    def locate(query, city):
        lat, lng = far[query]
        return "ChIJx", lat, lng

    monkeypatch.setattr(settings, "google_places_api_key", "test-key")
    monkeypatch.setattr(curated.google_places, "locate", locate)
    assert curated.build(curated.routes_for("Testville")[0], "Testville") is None


def test_a_route_searches_its_own_town(curated_files, monkeypatch):
    towns = []

    def locate(query, city):
        towns.append(city)
        lat, lng = COORDS[query]
        return "ChIJx", lat, lng

    monkeypatch.setattr(settings, "google_places_api_key", "test-key")
    monkeypatch.setattr(curated.google_places, "locate", locate)
    curated.build({**curated.routes_for("Testville")[0], "where": "Seaside, Testland"}, "Testville")
    assert set(towns) == {"Seaside, Testland"}


def test_locate_keeps_a_place_closed_for_the_season(monkeypatch):
    from app.places import google_places

    closed = {"id": "ChIJmonet", "location": {"latitude": 49.07, "longitude": 1.53},
              "businessStatus": "CLOSED_TEMPORARILY", "displayName": {"text": "Monet"}}
    monkeypatch.setattr(google_places, "_search", lambda query: [closed])
    assert google_places.locate("Monet's garden", "Giverny") == ("ChIJmonet", 49.07, 1.53)
