"""Place photos by Google place id — offline, with canned Google responses."""

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.places import google_photos
from app.places.google_places import CATEGORIES, to_poi
from tests.test_places import place

PLACE_ID = "ChIJ8T1GpMGOGGARDYGSgLooYa8"


class FakeGoogle:
    """Stands in for httpx.get: Place Details, then Place Photo media."""

    def __init__(self, photos=None, details_status=200, media_status=200):
        self.photos = photos if photos is not None else [{
            "name": f"places/{PLACE_ID}/photos/AbC123",
            "authorAttributions": [{"displayName": "Aiko", "uri": "https://maps.google.com/contrib/1"}],
            "googleMapsUri": "https://maps.google.com/photo/1",
        }]
        self.details_status = details_status
        self.media_status = media_status
        self.calls = []

    def __call__(self, url, headers=None, params=None, timeout=None):
        self.calls.append((url, headers, params))
        request = httpx.Request("GET", url)
        if url.endswith("/media"):
            if self.media_status != 200:
                return httpx.Response(self.media_status, json={}, request=request)
            return httpx.Response(200, json={"photoUri": "https://lh3.googleusercontent.com/p/xyz"}, request=request)
        if self.details_status != 200:
            return httpx.Response(self.details_status, json={}, request=request)
        return httpx.Response(200, json={"photos": self.photos}, request=request)


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(settings, "google_places_api_key", "test-key")
    monkeypatch.setattr(settings, "google_places_photos", True)

    def install(fake):
        monkeypatch.setattr(google_photos.httpx, "get", fake)
        return fake

    return install


def test_a_photo_comes_with_its_credit_and_maps_link(live):
    fake = live(FakeGoogle())
    photo = google_photos.fetch_photo(PLACE_ID, 480)

    assert photo == {
        "photo_uri": "https://lh3.googleusercontent.com/p/xyz",
        "author_name": "Aiko",
        "author_uri": "https://maps.google.com/contrib/1",
        "maps_uri": "https://maps.google.com/photo/1",
    }
    details, media = fake.calls
    assert details[1]["X-Goog-FieldMask"] == "photos"  # the IDs-only tier
    assert media[0].endswith(f"places/{PLACE_ID}/photos/AbC123/media")
    assert media[2] == {"maxWidthPx": 480, "skipHttpRedirect": "true"}


def test_every_request_fetches_a_fresh_photo_name(live):
    """Photo names may not be cached: two requests, two lookups."""
    fake = live(FakeGoogle())
    google_photos.fetch_photo(PLACE_ID)
    google_photos.fetch_photo(PLACE_ID)
    assert len(fake.calls) == 4


def test_a_place_without_photos_has_none(live):
    live(FakeGoogle(photos=[]))
    assert google_photos.fetch_photo(PLACE_ID) is None


def test_google_failures_mean_no_photo_not_an_error(live):
    live(FakeGoogle(details_status=403))
    assert google_photos.fetch_photo(PLACE_ID) is None
    live(FakeGoogle(media_status=500))
    assert google_photos.fetch_photo(PLACE_ID) is None


def test_a_photo_name_for_another_place_is_refused(live):
    live(FakeGoogle(photos=[{"name": "places/SomeOtherPlace123/photos/x"}]))
    assert google_photos.fetch_photo(PLACE_ID) is None


def test_width_is_clamped(live):
    fake = live(FakeGoogle())
    google_photos.fetch_photo(PLACE_ID, 99999)
    assert fake.calls[1][2]["maxWidthPx"] == google_photos.MAX_WIDTH_PX


def test_without_a_key_nothing_is_requested(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("no request without a key")

    monkeypatch.setattr(google_photos.httpx, "get", fail)
    assert google_photos.fetch_photo(PLACE_ID) is None


def test_the_api_returns_the_photo(live):
    live(FakeGoogle())
    body = TestClient(app).get(f"/api/photos/{PLACE_ID}?w=320").json()
    assert body["photo_uri"].startswith("https://lh3.googleusercontent.com/")
    assert body["author_name"] == "Aiko"


def test_the_api_404s_without_a_photo(live):
    live(FakeGoogle(photos=[]))
    assert TestClient(app).get(f"/api/photos/{PLACE_ID}").status_code == 404


def test_the_api_rejects_something_that_is_not_a_place_id():
    response = TestClient(app).get("/api/photos/..%2F..%2Fsecret")
    assert response.status_code in (404, 422)
    assert TestClient(app).get("/api/photos/bad!id").status_code == 422


def test_live_pois_carry_their_place_id():
    poi = to_poi(place(place_id=PLACE_ID), CATEGORIES[0], "Kyoto")
    assert poi.google_place_id == PLACE_ID


# --- city photos -------------------------------------------------------------


def test_a_city_id_is_looked_up_once_then_kept(live, monkeypatch, tmp_path):
    store = tmp_path / "city_place_ids.json"
    monkeypatch.setattr(settings, "city_place_ids_path", store)
    searches = []

    def fake_post(url, headers=None, json=None, timeout=None):
        searches.append((json, headers))
        return httpx.Response(200, json={"places": [{"id": PLACE_ID}]}, request=httpx.Request("POST", url))

    monkeypatch.setattr(google_photos.httpx, "post", fake_post)
    live(FakeGoogle())

    first = google_photos.fetch_city_photo("Kyoto, Japan")
    second = google_photos.fetch_city_photo("Kyoto, Japan")

    assert first and second and first["photo_uri"] == second["photo_uri"]
    assert len(searches) == 1
    assert searches[0][1]["X-Goog-FieldMask"] == "places.id"  # IDs-only tier
    assert searches[0][0]["textQuery"] == "Kyoto, Japan"
    import json as _json
    assert _json.loads(store.read_text()) == {"Kyoto, Japan": PLACE_ID}


def test_only_the_place_id_is_kept_for_a_city(live, monkeypatch, tmp_path):
    """No photo names or URLs reach the file: those may not be stored."""
    store = tmp_path / "city_place_ids.json"
    monkeypatch.setattr(settings, "city_place_ids_path", store)
    monkeypatch.setattr(
        google_photos.httpx, "post",
        lambda url, **kw: httpx.Response(200, json={"places": [{"id": PLACE_ID}]}, request=httpx.Request("POST", url)),
    )
    live(FakeGoogle())
    google_photos.fetch_city_photo("Rome, Italy")
    text = store.read_text()
    assert "photos/" not in text and "googleusercontent" not in text


def test_a_city_without_a_match_has_no_photo(live, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "city_place_ids_path", tmp_path / "ids.json")
    monkeypatch.setattr(
        google_photos.httpx, "post",
        lambda url, **kw: httpx.Response(200, json={}, request=httpx.Request("POST", url)),
    )
    live(FakeGoogle())
    assert google_photos.fetch_city_photo("Atlantis") is None


def test_the_city_photo_endpoint(live, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "city_place_ids_path", tmp_path / "ids.json")
    monkeypatch.setattr(
        google_photos.httpx, "post",
        lambda url, **kw: httpx.Response(200, json={"places": [{"id": PLACE_ID}]}, request=httpx.Request("POST", url)),
    )
    live(FakeGoogle())
    body = TestClient(app).get("/api/city-photo", params={"city": "Paris, France"}).json()
    assert body["author_name"] == "Aiko"


def test_the_city_photo_endpoint_404s_without_a_key():
    assert TestClient(app).get("/api/city-photo", params={"city": "Paris"}).status_code == 404


def test_pick_photo_prefers_a_large_landscape_photo():
    from app.places.google_photos import pick_photo

    portrait = {"name": "p", "widthPx": 3000, "heightPx": 4000}
    small_wide = {"name": "s", "widthPx": 800, "heightPx": 500}
    big_wide = {"name": "b", "widthPx": 4000, "heightPx": 2600}
    assert pick_photo([portrait, small_wide, big_wide])["name"] == "b"
    assert pick_photo([portrait, small_wide])["name"] == "s"
    # Nothing landscape: keep Google's own first choice.
    assert pick_photo([portrait, {"name": "q", "widthPx": 1000, "heightPx": 1000}])["name"] == "p"
    # Missing sizes never crash and never win.
    assert pick_photo([{"name": "x"}, big_wide])["name"] == "b"
