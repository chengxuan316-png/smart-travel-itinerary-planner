import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.optimization.pipeline import build_itinerary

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


def test_pipeline_is_reproducible(tokyo_pois):
    first = build_itinerary(REFERENCE, 5, pois=tokyo_pois)
    second = build_itinerary(REFERENCE, 5, pois=tokyo_pois)
    assert first.model_dump() == second.model_dump()
