"""Guides: pasted text or a link -> named places with tips, checked on Google."""

import pytest
from fastapi.testclient import TestClient

from app.api import routes as api_routes
from app.config import settings
from app.guides import extract, fetch, resolve
from app.guides.extract import GuidePlace, GuideReading
from app.main import app
from app.models.poi import POI


def poi(name, lat=35.68, lng=139.76):
    return POI(id=name.lower().replace(" ", "-"), name=name, lat=lat, lng=lng, district="Ginza",
               category="restaurant", tags=["food"], opening_hours="11:00-22:00",
               avg_stay_minutes=60, price_tier="medium", google_place_id=f"ChIJ{abs(hash(name))}")


# --- reading the text ---------------------------------------------------------


class FakeClient:
    def __init__(self, reading, **kwargs):
        self.reading = reading
        self.messages = self
        self.requests = []

    def parse(self, **request):
        self.requests.append(request)
        return type("Response", (), {"parsed_output": self.reading, "stop_reason": "end_turn"})()


def test_a_guide_is_read_once_per_place_and_capped(monkeypatch):
    reading = GuideReading(city="Tokyo", places=[
        GuidePlace(name="一兰拉面", search_name="Ichiran", tip="Go before 11"),
        GuidePlace(name="ICHIRAN", search_name="ichiran"),
        *[GuidePlace(name=f"P{i}", search_name=f"Place {i}") for i in range(40)],
    ])
    monkeypatch.setattr(settings, "anthropic_api_key", "test-key")
    client = FakeClient(reading)
    monkeypatch.setattr(extract.anthropic, "Anthropic", lambda **kw: client)

    result = extract.read_guide("x" * 50_000)
    assert result.places[0].tip == "Go before 11"
    assert [p.search_name for p in result.places].count("ichiran") == 0  # duplicate dropped
    assert len(result.places) == extract.MAX_PLACES
    sent = client.requests[0]["messages"][0]["content"]
    assert len(sent) < extract.MAX_TEXT_CHARS + 50  # long guides are cut


def test_without_a_claude_key_reading_says_so():
    with pytest.raises(extract.GuideUnavailableError, match="ANTHROPIC_API_KEY"):
        extract.read_guide("some guide")


# --- reading a link -------------------------------------------------------------


def test_page_text_drops_scripts_and_keeps_the_description():
    reader = fetch._Text()
    reader.feed(
        "<html><head><title>Tokyo eats</title>"
        "<meta name='description' content='Day 1: Tsukiji, then Ichiran.'></head>"
        "<body><script>var x = 1</script><p>Go to Tsukiji early.</p></body></html>"
    )
    assert reader.title == "Tokyo eats"
    assert "Tsukiji" in reader.description
    assert "var x" not in "".join(reader.parts)
    assert "Go to Tsukiji early." in "".join(reader.parts)


@pytest.mark.parametrize("url", ["http://localhost:8000/x", "http://127.0.0.1/", "ftp://example.com/a", "notaurl"])
def test_links_to_this_machine_or_odd_schemes_are_not_opened(url):
    with pytest.raises(fetch.GuideLinkError):
        fetch.read_link(url)


# --- checking places on Google ---------------------------------------------------


def test_each_place_is_found_on_google_with_a_fallback_to_the_written_name(monkeypatch):
    calls = []

    def search(query, city, limit=8):
        calls.append(query)
        return [poi("Ichiran Shibuya")] if query == "一兰拉面" else []

    monkeypatch.setattr(resolve.google_places, "search_places", search)
    found = resolve.resolve([GuidePlace(name="一兰拉面", search_name="Ichiran", area="Shibuya")], "Tokyo")
    assert calls == ["Ichiran Shibuya", "一兰拉面"]
    assert found[0][1].name == "Ichiran Shibuya"


def test_two_names_for_one_place_keep_the_first(monkeypatch):
    monkeypatch.setattr(resolve.google_places, "search_places", lambda q, c, limit=8: [poi("Ichiran")])
    found = resolve.resolve(
        [GuidePlace(name="一兰", search_name="Ichiran"), GuidePlace(name="ICHIRAN", search_name="ICHIRAN ramen")],
        "Tokyo",
    )
    assert [p.name for p, _ in found] == ["一兰"]


# --- the endpoint ---------------------------------------------------------------


def test_the_endpoint_returns_places_with_tips_and_explains_the_rest(monkeypatch, tokyo_pois):
    monkeypatch.setattr(settings, "google_places_api_key", "test-key")
    monkeypatch.setattr(api_routes.guide_extract, "read_guide", lambda text: GuideReading(city="Tokyo", places=[
        GuidePlace(name="一兰拉面", search_name="Ichiran", tip="Go before 11"),
        GuidePlace(name="Nowhere Café", search_name="Nowhere Cafe"),
        GuidePlace(name="大阪城", search_name="Osaka Castle"),
    ]))
    found = {"Ichiran": poi("Ichiran Shibuya"), "Osaka Castle": poi("Osaka Castle", 34.687, 135.526)}
    monkeypatch.setattr(api_routes.guide_resolve.google_places, "search_places",
                        lambda q, c, limit=8: [found[q]] if q in found else [])
    monkeypatch.setattr(api_routes, "places_for_city",
                        lambda city: type("City", (), {"pois": tokyo_pois})())

    body = TestClient(app).post("/api/guide", json={"city": "Tokyo, Japan", "text": "a guide"}).json()
    ichiran, nowhere, osaka = body["matches"]
    assert ichiran["place"]["name"] == "Ichiran Shibuya" and ichiran["tip"] == "Go before 11"
    assert nowhere["place"] is None and "Not found" in nowhere["reason"]
    assert osaka["place"] is None and osaka["reason"] == "Not in Tokyo"


def test_the_endpoint_needs_text_or_a_link():
    response = TestClient(app).post("/api/guide", json={"city": "Tokyo", "text": "  "})
    assert response.status_code == 422


@pytest.mark.parametrize("guide,search,found,agree", [
    ("一兰拉面（涩谷店）", "Ichiran Shibuya", "ICHIRAN Shibuya", True),
    ("一兰拉面（涩谷店）", "Ichiran Ramen", "Ippudo - Ebisu", False),
    ("築地场外市场", "Tsukiji Outer Market", "Fish Market Tsukiji Outer Market", True),
    ("Blue Bottle Coffee 青山店", "Blue Bottle Coffee Aoyama", "Blue Bottle Coffee Aoyama", True),
    ("晴空塔", "Tokyo Skytree", "Tokyo Skytree", True),
    ("某家小店", "某家小店", "Some Shop", True),  # nothing Latin to compare: not flagged
])
def test_names_agree_only_on_a_distinctive_word(guide, search, found, agree):
    assert resolve.names_agree(GuidePlace(name=guide, search_name=search), found) is agree
