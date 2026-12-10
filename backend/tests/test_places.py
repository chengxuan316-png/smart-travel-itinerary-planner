"""Google Places normalisation, fetching and city resolution — all offline.

Every HTTP call is replaced with canned Text Search responses shaped like
the documented API, so the suite never spends Places quota.
"""

import httpx
import pytest

from app.config import settings
from app.nlu.claude_parser import KNOWN_TAGS
from app.optimization.pipeline import build_itinerary
from app.places import google_places
from app.places.google_places import CATEGORIES, TYPE_TAGS, daily_window, to_poi
from app.places.provider import (
    SOURCE_GOOGLE,
    SOURCE_LOCAL,
    PlacesUnavailableError,
    UnsupportedCityError,
    places_for_city,
)

MUSEUM = CATEGORIES[0]


def period(open_day, open_hm, close_day=None, close_hm=None):
    oh, om = open_hm
    result = {"open": {"day": open_day, "hour": oh, "minute": om}}
    if close_hm is not None:
        ch, cm = close_hm
        result["close"] = {"day": open_day if close_day is None else close_day,
                           "hour": ch, "minute": cm}
    return result


def week(open_hm, close_hm, days=range(7)):
    return {"periods": [period(d, open_hm, d, close_hm) for d in days]}


def place(place_id="ChIJabc123", name="Kyoto National Museum", lat=34.99, lng=135.77,
          hours=None, **extra):
    data = {
        "id": place_id,
        "displayName": {"text": name},
        "location": {"latitude": lat, "longitude": lng},
        "types": ["museum", "tourist_attraction"],
        "addressComponents": [
            {"longText": "Higashiyama Ward", "types": ["sublocality_level_1"]},
            {"longText": "Kyoto", "types": ["locality"]},
        ],
        "businessStatus": "OPERATIONAL",
        "regularOpeningHours": week((9, 30), (17, 0)) if hours is None else hours,
    }
    data.update(extra)
    return data


# --- opening hours -------------------------------------------------------------


def test_regular_hours_become_one_window():
    assert daily_window(week((9, 30), (17, 0))) == "09:30-17:00"


def test_always_open_is_24_7():
    assert daily_window({"periods": [period(0, (0, 0))]}) == "24/7"


def test_past_midnight_wraps_like_the_dataset_does():
    hours = {"periods": [period(d, (18, 0), (d + 1) % 7, (2, 0)) for d in range(7)]}
    assert daily_window(hours) == "18:00-02:00"


def test_closing_at_midnight_reads_24_00():
    hours = {"periods": [period(d, (17, 0), (d + 1) % 7, (0, 0)) for d in range(7)]}
    assert daily_window(hours) == "17:00-24:00"


def test_the_most_common_window_wins_and_closed_days_are_ignored():
    # Closed Monday, late on Friday: the usual Tuesday-Sunday hours win.
    hours = week((9, 0), (17, 0), days=[0, 2, 3, 4, 6])
    hours["periods"].append(period(5, (9, 0), 5, (20, 0)))
    assert daily_window(hours) == "09:00-17:00"


def test_a_lunch_break_keeps_the_longer_stretch():
    periods = []
    for d in range(7):
        periods += [period(d, (11, 0), d, (14, 0)), period(d, (17, 0), d, (22, 0))]
    assert daily_window({"periods": periods}) == "17:00-22:00"


def test_no_periods_means_no_usable_hours():
    assert daily_window({}) is None
    assert daily_window({"periods": []}) is None


# --- one place -> one POI ------------------------------------------------------


def test_a_place_becomes_a_poi():
    poi = to_poi(place(priceLevel="PRICE_LEVEL_MODERATE", userRatingCount=25_000),
                 MUSEUM, "Kyoto")

    assert poi.name == "Kyoto National Museum"
    assert poi.category == "museum"
    assert poi.opening_hours == "09:30-17:00"
    assert poi.district == "Higashiyama Ward"
    assert poi.price_tier == "medium"
    assert {"museum", "indoor", "attraction", "iconic"} <= set(poi.tags)
    assert poi.id.startswith("kyoto-national-museum-")


def test_a_place_without_hours_is_dropped():
    """The scheduler treats hours as hard constraints; none means unschedulable."""
    no_hours = place()
    del no_hours["regularOpeningHours"]
    assert to_poi(no_hours, MUSEUM, "Kyoto") is None


def test_a_closed_place_is_dropped():
    assert to_poi(place(businessStatus="CLOSED_PERMANENTLY"), MUSEUM, "Kyoto") is None


def test_unknown_price_uses_the_category_default():
    assert to_poi(place(), MUSEUM, "Kyoto").price_tier == MUSEUM.default_price


TEMPLE = next(c for c in CATEGORIES if c.name == "shrine_temple")


def test_a_gated_temple_with_no_price_is_not_assumed_free():
    """Kiyomizu-dera reports no price level but charges admission."""
    gated = to_poi(place(types=["buddhist_temple"]), TEMPLE, "Kyoto")
    assert gated.price_tier == "low"


def test_grounds_open_around_the_clock_stay_free():
    open_grounds = place(types=["place_of_worship"],
                         regularOpeningHours={"periods": [period(0, (0, 0))]})
    assert to_poi(open_grounds, TEMPLE, "Kyoto").price_tier == "free"


def test_a_district_in_local_script_gives_way_to_an_english_one():
    components = [
        {"longText": "右京区", "types": ["sublocality_level_1"]},
        {"longText": "Kyoto", "types": ["locality"]},
    ]
    assert to_poi(place(addressComponents=components), MUSEUM, "Kyoto").district == "Kyoto"


def test_every_emitted_tag_is_one_the_parser_can_ask_for():
    """A tag outside the vocabulary would weight nothing, silently."""
    emitted = {t for c in CATEGORIES for t in c.tags}
    emitted |= {t for tags in TYPE_TAGS.values() for t in tags}
    emitted.add("iconic")
    assert emitted <= set(KNOWN_TAGS)


# --- fetching -------------------------------------------------------------------


class FakePlaces:
    """Stands in for httpx.post: answers each query from a table, counts calls."""

    def __init__(self, by_query=None, status=200):
        self.by_query = by_query or {}
        self.status = status
        self.calls = []

    def __call__(self, url, headers, json, timeout):
        self.calls.append((json["textQuery"], headers["X-Goog-FieldMask"]))
        request = httpx.Request("POST", url)
        if self.status != 200:
            body = {"error": {"code": self.status, "message": "API key not valid."}}
            return httpx.Response(self.status, json=body, request=request)
        places = self.by_query.get(json["textQuery"], [])
        return httpx.Response(200, json={"places": places}, request=request)


@pytest.fixture
def live(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "google_places_api_key", "test-key")

    def install(fake):
        monkeypatch.setattr(google_places.httpx, "post", fake)
        return fake

    return install


def kyoto_places():
    return {
        "museums in Kyoto": [place("m1", "Kyoto National Museum", 34.990, 135.773)],
        "temples, shrines and churches in Kyoto": [
            place("t1", "Kiyomizu-dera", 34.995, 135.785, types=["buddhist_temple"]),
            place("t2", "Fushimi Inari", 34.967, 135.773, types=["place_of_worship"],
                  regularOpeningHours={"periods": [period(0, (0, 0))]}),
        ],
        "parks and gardens in Kyoto": [
            place("p1", "Maruyama Park", 35.003, 135.781, types=["park"]),
            # Also found by the museum search: kept once, as a museum.
            place("m1", "Kyoto National Museum", 34.990, 135.773),
        ],
        "top tourist attractions in Kyoto": [
            # No hours: dropped.
            {**place("x1", "Philosopher's Path", 35.02, 135.79),
             "regularOpeningHours": None},
            # Osaka, 40 km away: outside the city.
            place("far", "Osaka Castle", 34.687, 135.526),
        ],
    }


def test_a_city_is_fetched_once_per_category_with_the_enterprise_mask(live):
    fake = live(FakePlaces(kyoto_places()))
    google_places.fetch_city("Kyoto")

    assert sorted(q for q, _ in fake.calls) == sorted(
        c.query.format(city="Kyoto") for c in CATEGORIES
    )
    assert all("places.regularOpeningHours" in mask for _, mask in fake.calls)


def test_results_are_deduplicated_filtered_and_kept_near_the_centre(live):
    live(FakePlaces(kyoto_places()))
    pois = google_places.fetch_city("Kyoto")

    names = sorted(p.name for p in pois)
    assert names == ["Fushimi Inari", "Kiyomizu-dera", "Kyoto National Museum", "Maruyama Park"]
    museum = next(p for p in pois if p.name == "Kyoto National Museum")
    assert museum.category == "museum"
    inari = next(p for p in pois if p.name == "Fushimi Inari")
    assert inari.opening_hours == "24/7"


def test_a_second_fetch_comes_from_the_cache(live):
    fake = live(FakePlaces(kyoto_places()))
    google_places.fetch_city("Kyoto")
    first = len(fake.calls)
    google_places.fetch_city("Kyoto")
    assert len(fake.calls) == first


def test_a_stale_cache_is_refetched(live, monkeypatch):
    fake = live(FakePlaces(kyoto_places()))
    google_places.fetch_city("Kyoto")
    monkeypatch.setattr(settings, "places_cache_ttl_minutes", 0.0)
    google_places.fetch_city("Kyoto")
    assert len(fake.calls) == 2 * len(CATEGORIES)


def test_an_api_error_carries_googles_message(live):
    live(FakePlaces(status=403))
    with pytest.raises(google_places.PlacesApiError, match="API key not valid"):
        google_places.fetch_city("Kyoto")


def test_a_failed_search_is_not_cached(live):
    live(FakePlaces(status=500))
    with pytest.raises(google_places.PlacesApiError):
        google_places.fetch_city("Kyoto")
    assert google_places._cache == {}


def test_nothing_is_written_to_disk(live, tmp_path, monkeypatch):
    """Google's terms allow storing place ids and coordinates, not results."""
    monkeypatch.chdir(tmp_path)
    live(FakePlaces(kyoto_places()))
    google_places.fetch_city("Kyoto")
    assert list(tmp_path.iterdir()) == []
    assert google_places._cache


# --- choosing a source by city --------------------------------------------------


def test_the_dataset_city_uses_the_local_dataset(tokyo_pois):
    for name in ("Tokyo", "tokyo", "Tokyo, Japan", ""):
        places = places_for_city(name)
        assert places.source == SOURCE_LOCAL
        assert len(places.pois) == len(tokyo_pois)


def test_another_city_without_a_key_is_refused_not_answered_with_tokyo():
    with pytest.raises(UnsupportedCityError, match="GOOGLE_PLACES_API_KEY"):
        places_for_city("Paris")


def test_another_city_with_a_key_comes_from_google(live):
    live(FakePlaces(kyoto_places()))
    places = places_for_city("Kyoto")
    assert places.source == SOURCE_GOOGLE
    assert places.city == "Kyoto"
    assert len(places.pois) == 4


def test_a_city_with_no_schedulable_places_is_unavailable(live):
    live(FakePlaces({}))
    with pytest.raises(PlacesUnavailableError, match="no places"):
        places_for_city("Atlantis")


def test_an_upstream_failure_is_unavailable_not_unsupported(live):
    live(FakePlaces(status=500))
    with pytest.raises(PlacesUnavailableError):
        places_for_city("Kyoto")


# --- through the pipeline and the API ---------------------------------------------


def test_the_pipeline_plans_a_live_city(live):
    live(FakePlaces(kyoto_places()))
    body = build_itinerary("Kyoto, 1 day", 1).model_dump()

    assert body["meta"]["poi_source"] == SOURCE_GOOGLE
    assert body["meta"]["poi_city"] == "Kyoto"
    scheduled = {s["name"] for d in body["day_plans"] for s in d["stops"]}
    assert scheduled and scheduled <= {
        "Fushimi Inari", "Kiyomizu-dera", "Kyoto National Museum", "Maruyama Park"
    }


def test_tokyo_reports_the_local_dataset():
    body = build_itinerary("Tokyo, 2 days", 2).model_dump()
    assert body["meta"]["poi_source"] == SOURCE_LOCAL
    assert body["meta"]["poi_city"] == "Tokyo"


def test_the_api_refuses_an_unsupported_city_with_a_reason():
    from fastapi.testclient import TestClient

    from app.main import app

    response = TestClient(app).post("/api/itinerary", json={"text": "Paris, 3 days", "days": 3})
    assert response.status_code == 422
    assert "Paris" in response.json()["detail"]


def test_the_api_reports_an_upstream_failure_as_502(live):
    from fastapi.testclient import TestClient

    from app.main import app

    live(FakePlaces(status=500))
    response = TestClient(app).post("/api/itinerary", json={"text": "Kyoto, 2 days", "days": 2})
    assert response.status_code == 502
    assert "Kyoto" in response.json()["detail"]


def test_a_district_with_no_english_name_falls_back_to_the_city():
    components = [
        {"longText": "右京区", "types": ["sublocality_level_1"]},
        {"longText": "京都市", "types": ["locality"]},
    ]
    assert to_poi(place(addressComponents=components), MUSEUM, "Kyoto").district == "Kyoto"


# --- market streets without hours ----------------------------------------------

MARKET = next(c for c in CATEGORIES if c.name == "market")


def no_hours(**extra):
    data = place(**extra)
    del data["regularOpeningHours"]
    return data


def test_a_market_street_without_hours_gets_estimated_daytime_hours():
    """Kyoto's Nishiki Market reports no hours; dropping it lost the city's market."""
    nishiki = to_poi(no_hours(name="Nishiki Market", types=["market", "tourist_attraction"]),
                     MARKET, "Kyoto")
    assert nishiki.opening_hours == google_places.ESTIMATED_STREET_HOURS
    assert nishiki.hours_estimated is True


def test_reported_hours_are_not_marked_estimated():
    assert to_poi(place(types=["market"]), MARKET, "Kyoto").hours_estimated is False


def test_only_streets_get_estimated_hours():
    assert to_poi(no_hours(types=["museum"]), MUSEUM, "Kyoto") is None


def test_the_merchants_association_is_not_a_street():
    union = no_hours(name="Shinkyogoku Shopping Street Union",
                     types=["shopping_mall", "association_or_organization"])
    assert to_poi(union, MARKET, "Kyoto") is None


def test_the_api_flags_estimated_hours(live):
    live(FakePlaces({"markets in Kyoto": [
        no_hours(place_id="n1", name="Nishiki Market", types=["market"]),
        place("m2", "Another Market", 35.0, 135.77, types=["market"]),
        place("m3", "Third Market", 35.01, 135.76, types=["market"]),
    ]}))
    body = build_itinerary("Kyoto, 1 day, markets", 1).model_dump()
    stops = {s["name"]: s for d in body["day_plans"] for s in d["stops"]}
    assert stops["Nishiki Market"]["hours_estimated"] is True
    assert stops["Another Market"]["hours_estimated"] is False


def test_block_numbers_are_not_districts_but_accented_names_are():
    from app.places.google_places import _district

    def comp(text, kind):
        return {"longText": text, "types": [kind]}

    assert _district([comp("2", "sublocality_level_1"), comp("Minato City", "locality")]) == "Minato City"
    assert _district([comp("4 Chome", "sublocality_level_1"), comp("Shibakoen", "neighborhood")]) == "Shibakoen"
    assert _district([comp("1-chōme", "sublocality_level_1"), comp("Taito City", "locality")]) == "Taito City"
    assert _district([comp("Île de la Cité", "neighborhood")]) == "Île de la Cité"
    assert _district([comp("右京区", "sublocality_level_1")]) is None


# --- interests ------------------------------------------------------------------


def _category(name, query_word):
    return next(c for c in CATEGORIES if c.name == name and query_word in c.query)


def test_numbers_give_iconic_hidden_gem_and_upscale():
    famous = to_poi(place(rating=4.6, userRatingCount=50_000), MUSEUM, "Kyoto")
    gem = to_poi(place(rating=4.8, userRatingCount=420), MUSEUM, "Kyoto")
    meh = to_poi(place(rating=4.2, userRatingCount=420), MUSEUM, "Kyoto")
    pricey = to_poi(place(priceLevel="PRICE_LEVEL_VERY_EXPENSIVE"), MUSEUM, "Kyoto")
    assert "iconic" in famous.tags and "hidden-gem" not in famous.tags
    assert "hidden-gem" in gem.tags
    assert "hidden-gem" not in meh.tags
    assert "upscale" in pricey.tags


def test_any_kind_of_restaurant_is_food():
    ramen = to_poi(place(types=["ramen_restaurant"]), _category("restaurant", "restaurants"), "Tokyo")
    assert "food" in ramen.tags


def test_a_beach_without_hours_is_kept_with_estimated_daylight_hours():
    beach = to_poi(
        place(types=["beach"], regularOpeningHours=None),
        _category("waterfront", "beaches"),
        "Sydney",
    )
    assert beach is not None and beach.hours_estimated
    assert beach.opening_hours == google_places.ESTIMATED_OPEN_AIR_HOURS
    assert {"waterfront", "nature"} <= set(beach.tags)


def test_a_place_found_by_two_searches_keeps_its_category_and_gains_tags(live):
    shrine_search = _category("shrine_temple", "temples").query.format(city="Kyoto")
    art_search = _category("museum", "art galleries").query.format(city="Kyoto")
    temple = place("t1", "Ryoan-ji", 35.03, 135.72, types=["buddhist_temple"])
    live(FakePlaces({shrine_search: [temple], art_search: [temple]}))
    (poi,) = [p for p in google_places.fetch_city("Kyoto") if p.name == "Ryoan-ji"]
    assert poi.category == "shrine_temple"
    assert "art" in poi.tags


def test_a_searched_museum_joins_the_main_museum_category_not_the_art_one():
    assert google_places.category_for({"types": ["museum"]}).query.startswith("museums")
    assert google_places.category_for({"types": ["sushi_restaurant"]}).name == "restaurant"
    assert google_places.category_for({"types": ["aquarium"]}).name == "family"


def test_japanese_places_are_labelled_by_ward_not_town():
    # Live Tokyo days read "Higashiikebukuro / Naitomachi": the towns Google
    # files as neighbourhoods. Visitors know the wards.
    from app.places.google_places import _district

    def comp(text, *kinds, short=None):
        return {"longText": text, "shortText": short or text, "types": list(kinds)}

    tokyo = [
        comp("Higashiikebukuro", "sublocality_level_1", "sublocality", "political"),
        comp("Toshima City", "locality", "political"),
        comp("Tokyo", "administrative_area_level_1", "political"),
        comp("Japan", "country", "political", short="JP"),
    ]
    assert _district(tokyo) == "Toshima"

    kyoto = [
        comp("Gionmachi Minamigawa", "sublocality_level_2"),
        comp("Higashiyama Ward", "sublocality_level_1"),
        comp("Kyoto", "locality"),
        comp("Japan", "country", short="JP"),
    ]
    assert _district(kyoto) == "Higashiyama"

    no_ward = [comp("Hakone", "locality"), comp("Japan", "country", short="JP")]
    assert _district(no_ward) == "Hakone"  # falls back to the usual order


def test_other_countries_keep_the_most_specific_neighbourhood():
    from app.places.google_places import _district

    def comp(text, *kinds, short=None):
        return {"longText": text, "shortText": short or text, "types": list(kinds)}

    new_york = [
        comp("Midtown", "neighborhood"),
        comp("Manhattan", "sublocality_level_1"),
        comp("New York", "locality"),
        comp("United States", "country", short="US"),
    ]
    assert _district(new_york) == "Manhattan"
