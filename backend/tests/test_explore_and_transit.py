"""Ratings, live data for the dataset city, searching for your own places,
and step-by-step transit — all offline."""

from datetime import datetime, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.schemas import PlaceSummary
from app.config import settings
from app.main import app
from app.optimization.pipeline import build_itinerary
from app.places import google_places, google_routes
from app.places.google_places import CATEGORIES, category_for, to_poi
from app.places.provider import SOURCE_GOOGLE, SOURCE_LOCAL, places_for_city
from tests.test_places import FakePlaces, kyoto_places, place

MUSEUM = CATEGORIES[0]


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(settings, "prefer_live_places", True)
    monkeypatch.setattr(settings, "google_places_api_key", "test-key")

    def install(fake):
        monkeypatch.setattr(google_places.httpx, "post", fake)
        return fake

    return install


# --- ratings and categories ------------------------------------------------------


def test_live_places_carry_their_rating():
    poi = to_poi(place(rating=4.6, userRatingCount=12345), MUSEUM, "Kyoto")
    assert (poi.rating, poi.rating_count) == (4.6, 12345)


def test_a_searched_place_finds_its_category_from_its_types():
    assert category_for({"types": ["buddhist_temple"]}).name == "shrine_temple"
    assert category_for({"types": ["coffee_shop"]}).name == "cafe"
    assert category_for({"types": ["establishment"]}).name == "landmark"


# --- the dataset city goes live when it can ----------------------------------------


def test_with_a_key_the_dataset_city_comes_from_google_for_its_ratings(live):
    live(FakePlaces({"museums in Tokyo, Japan": [place("t1", "Tokyo National Museum", 35.71, 139.77)]}))
    places = places_for_city("Tokyo, Japan")
    assert places.source == SOURCE_GOOGLE
    assert [p.name for p in places.pois] == ["Tokyo National Museum"]


def test_if_google_fails_the_dataset_city_falls_back_to_the_dataset(live, tokyo_pois):
    live(FakePlaces(status=500))
    places = places_for_city("Tokyo")
    assert places.source == SOURCE_LOCAL
    assert len(places.pois) == len(tokyo_pois)


def test_preferring_the_dataset_is_a_setting(live, monkeypatch):
    monkeypatch.setattr(settings, "prefer_live_places", False)
    fake = live(FakePlaces({}))
    assert places_for_city("Tokyo").source == SOURCE_LOCAL
    assert fake.calls == []


# --- searching for your own places ----------------------------------------------------


def test_search_keeps_a_place_without_hours_as_estimated(live):
    no_hours = place("x9", "Philosopher's Path", 35.02, 135.79, types=["tourist_attraction"])
    del no_hours["regularOpeningHours"]
    live(FakePlaces({"philosopher, Kyoto": [no_hours]}))
    found = google_places.search_places("philosopher", "Kyoto")
    assert [p.name for p in found] == ["Philosopher's Path"]
    assert found[0].hours_estimated and found[0].opening_hours == google_places.ESTIMATED_DAY_HOURS


def test_the_search_endpoint(live):
    live(FakePlaces({"teahouse, Kyoto": [place("k1", "Ippodo Tea", 35.01, 135.76, types=["cafe"])]}))
    body = TestClient(app).get("/api/places/search", params={"city": "Kyoto", "q": "teahouse"}).json()
    assert [p["name"] for p in body["places"]] == ["Ippodo Tea"]
    assert body["places"][0]["category"] == "cafe"


def test_searching_needs_a_key():
    response = TestClient(app).get("/api/places/search", params={"city": "Kyoto", "q": "tea"})
    assert response.status_code == 422


def test_a_searched_place_can_be_planned_as_a_must_see(tokyo_pois):
    extra = PlaceSummary(
        poi_id="my-secret-cafe", name="My Secret Cafe", lat=35.6702, lng=139.7027,
        category="cafe", district="Harajuku", opening_hours="09:00-18:00",
        hours_estimated=True, price_tier="low", tags=["cafe"], avg_stay_minutes=40,
    )
    body = build_itinerary("", 2, pois=tokyo_pois, extra_places=[extra], added=["my-secret-cafe"]).model_dump()
    planned = {s["poi_id"] for d in body["day_plans"] for s in d["stops"]}
    assert "my-secret-cafe" in planned


def test_the_api_accepts_extra_places():
    client = TestClient(app)
    response = client.post("/api/itinerary", json={
        "text": "", "days": 2, "city": "Tokyo",
        "extra_places": [{
            "poi_id": "my-secret-cafe", "name": "My Secret Cafe", "lat": 35.6702, "lng": 139.7027,
            "category": "cafe", "district": "Harajuku", "opening_hours": "09:00-18:00",
            "hours_estimated": True, "price_tier": "low", "tags": ["cafe"], "avg_stay_minutes": 40,
        }],
        "added": ["my-secret-cafe"],
    })
    assert response.status_code == 200
    planned = {s["poi_id"] for d in response.json()["day_plans"] for s in d["stops"]}
    assert "my-secret-cafe" in planned


# --- transit details -----------------------------------------------------------------


def test_departure_is_the_next_weekday_at_the_planned_local_time():
    friday = datetime(2026, 12, 4, 3, 0, tzinfo=timezone.utc)  # Friday 12:00 in Tokyo
    # Tokyo, ~UTC+9: next weekday after Friday is Monday 7 Dec; 10:00 local is 01:00Z.
    assert google_routes.departure_time("10:00", 139.7, now=friday) == "2026-12-07T01:00:00Z"


def test_a_bad_clock_time_is_rejected():
    with pytest.raises(ValueError):
        google_routes.departure_time("25:00", 0)


ROUTE = {"legs": [{
    "duration": "1080s",
    "steps": [
        {"travelMode": "WALK", "staticDuration": "120s", "distanceMeters": 150},
        {"travelMode": "WALK", "staticDuration": "130s", "distanceMeters": 160},
        {"travelMode": "TRANSIT", "staticDuration": "480s", "distanceMeters": 3000, "transitDetails": {
            "stopDetails": {"departureStop": {"name": "Omotesando"}, "arrivalStop": {"name": "Ginza"}},
            "localizedValues": {"departureTime": {"time": {"text": "10:06"}}, "arrivalTime": {"time": {"text": "10:14"}}},
            "headsign": "Asakusa", "stopCount": 3,
            "transitLine": {"name": "Ginza Line", "nameShort": "G", "color": "#ff9500", "textColor": "#000000",
                            "vehicle": {"type": "SUBWAY", "name": {"text": "Subway"}}},
        }},
        {"travelMode": "WALK", "staticDuration": "200s", "distanceMeters": 240},
    ],
}]}


def test_a_route_collapses_into_walks_and_rides():
    summary = google_routes.summarise(ROUTE)
    assert summary["minutes"] == 18
    kinds = [(s["kind"], s["minutes"]) for s in summary["steps"]]
    assert kinds == [("walk", 4), ("transit", 8), ("walk", 3)]
    ride = summary["steps"][1]
    assert (ride["line_name"], ride["line_short"], ride["vehicle_type"]) == ("Ginza Line", "G", "SUBWAY")
    assert (ride["from_stop"], ride["to_stop"], ride["stop_count"]) == ("Omotesando", "Ginza", 3)
    assert (ride["depart_text"], ride["arrive_text"], ride["line_color"]) == ("10:06", "10:14", "#ff9500")


class FakeRoutes:
    def __init__(self, body=None, status=200):
        self.body = {"routes": [ROUTE]} if body is None else body
        self.status = status
        self.calls = []

    def __call__(self, url, headers=None, json=None, timeout=None):
        self.calls.append((headers, json))
        return httpx.Response(self.status, json=self.body, request=httpx.Request("POST", url))


def test_the_transit_endpoint(monkeypatch):
    monkeypatch.setattr(settings, "google_places_api_key", "test-key")
    fake = FakeRoutes()
    monkeypatch.setattr(google_routes.httpx, "post", fake)
    body = TestClient(app).get("/api/transit", params={
        "from_lat": 35.665, "from_lng": 139.712, "to_lat": 35.671, "to_lng": 139.765, "at": "10:00",
    }).json()
    assert [s["kind"] for s in body["steps"]] == ["walk", "transit", "walk"]
    headers, request = fake.calls[0]
    assert request["travelMode"] == "TRANSIT"
    assert "routes.legs.steps.transitDetails" in headers["X-Goog-FieldMask"]
    assert "TRAFFIC" not in str(request)  # stays a basic (Essentials) request


def test_no_route_is_a_404_and_google_errors_a_502(monkeypatch):
    monkeypatch.setattr(settings, "google_places_api_key", "test-key")
    client = TestClient(app)
    params = {"from_lat": 0, "from_lng": 0, "to_lat": 0.01, "to_lng": 0.01}
    monkeypatch.setattr(google_routes.httpx, "post", FakeRoutes(body={}))
    assert client.get("/api/transit", params=params).status_code == 404
    monkeypatch.setattr(google_routes.httpx, "post", FakeRoutes(body={"error": {"message": "Routes API not enabled"}}, status=403))
    response = client.get("/api/transit", params=params)
    assert response.status_code == 502 and "enable it" in response.json()["detail"]


def test_transit_needs_a_key():
    params = {"from_lat": 0, "from_lng": 0, "to_lat": 0.01, "to_lng": 0.01}
    assert TestClient(app).get("/api/transit", params=params).status_code == 422
