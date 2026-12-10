"""Live POIs for cities the local dataset does not cover, from Google Places.

One Text Search per category ("museums in Kyoto", "parks and gardens in
Kyoto", ...), each result normalised into the same `POI` the rest of the
planner already understands. Nothing downstream knows the data is live.

Three rules shape the normalisation:

* **No opening hours, no POI** — with one exception. The scheduler treats
  hours as hard constraints, so a place without them cannot be scheduled
  honestly and is dropped. Market streets and shopping arcades are the
  exception: they have no single schedule because every stall keeps its own,
  yet they are often the point of a visit (Kyoto's Nishiki Market reports no
  hours). They get conservative daytime hours, flagged as estimated.
* **One daily window.** `POI.opening_hours` is a single "HH:MM-HH:MM" (or
  "24/7"), with no weekdays. A place's window is the one it keeps on most of
  the days it opens; days it is closed are ignored. A museum shut on Mondays
  therefore schedules as open every day — a known simplification until trips
  carry dates.
* **Tags come only from the planner's vocabulary.** A tag no candidate scorer
  knows weights nothing, so types are mapped onto existing tags, never passed
  through.

Opening hours, price level and rating are Enterprise-tier fields, which have
the smallest free monthly allowance, so results are kept briefly in memory.
Never on disk: Google's terms allow storing only place ids (indefinitely)
and coordinates (up to 30 days), so the cache lives and dies with the
server process and expires within the hour.
"""

import logging
import re
import statistics
import time
import unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from threading import Lock
from typing import Dict, List, Optional, Sequence, Tuple

import httpx

from app.config import settings
from app.models.poi import POI
from app.optimization.distance import haversine_km

logger = logging.getLogger(__name__)

ENDPOINT = "https://places.googleapis.com/v1/places:searchText"

#: Everything `to_poi` reads. The mask sets the SKU: opening hours, price
#: level and rating make this an Enterprise Text Search request.
FIELD_MASK = ",".join(
    [
        "places.id",
        "places.displayName",
        "places.location",
        "places.types",
        "places.addressComponents",
        "places.businessStatus",
        "places.regularOpeningHours",
        "places.priceLevel",
        "places.rating",
        "places.userRatingCount",
    ]
)

_TIMEOUT_SECONDS = 10.0
_PAGE_SIZE = 20

#: Results further than this from the middle of a city's results are
#: dropped: a text search for "markets in Kyoto" can surface a market an
#: hour away, and one far stop drags a whole KMeans cluster with it.
MAX_KM_FROM_CENTRE = 20.0

#: Review count at which a place is treated as one of the city's sights.
ICONIC_REVIEW_COUNT = 10_000

#: Stand-in hours for a market street or arcade that reports none: the part
#: of the day most of its stalls are reliably open.
ESTIMATED_STREET_HOURS = "10:00-18:00"
#: Stand-in hours for a place the traveller added themselves that reports
#: none: they asked for it, so it is kept, flagged as estimated.
ESTIMATED_DAY_HOURS = "09:00-18:00"
_STREET_TYPES = {"market", "farmers_market", "shopping_mall"}


@dataclass(frozen=True)
class Category:
    """One Text Search, and how its results become POIs."""

    name: str
    query: str
    tags: Tuple[str, ...]
    #: Used when Google reports no price level for a result. "free" is only
    #: believed for a place open around the clock — temple grounds and parks
    #: you can walk into — while one with gates and hours is assumed to charge
    #: something: Kiyomizu-dera and Kinkaku-ji both report no price level.
    default_price: str
    avg_stay_minutes: int


#: Specific categories first: a place found by several searches keeps the
#: first category that found it, so a temple is a temple, not an "attraction".
CATEGORIES: Tuple[Category, ...] = (
    Category("museum", "museums in {city}", ("museum", "indoor"), "medium", 90),
    Category("shrine_temple", "temples, shrines and churches in {city}",
             ("historic",), "free", 45),
    Category("park", "parks and gardens in {city}",
             ("park", "nature", "outdoor"), "free", 60),
    Category("viewpoint", "observation decks and viewpoints in {city}",
             ("view", "photo-spot"), "medium", 60),
    Category("market", "markets in {city}", ("market", "food"), "low", 60),
    Category("cafe", "popular cafes in {city}", ("cafe",), "low", 45),
    Category("nightlife", "nightlife and bars in {city}", ("nightlife",), "medium", 90),
    Category("shopping", "shopping streets and malls in {city}", ("shopping",), "medium", 60),
    Category("landmark", "top tourist attractions in {city}",
             ("attraction", "photo-spot"), "low", 45),
    # Interest searches: each fills an interest the nine above leave thin.
    # A category name may repeat; the first search to find a place sets its
    # category, and every search that finds it adds its tags.
    Category("restaurant", "best local restaurants in {city}", ("food",), "medium", 75),
    Category("cafe", "bakeries and dessert shops in {city}", ("dessert", "food"), "low", 30),
    Category("museum", "art galleries in {city}", ("art",), "low", 60),
    Category("family", "zoos, aquariums and theme parks in {city}",
             ("family-friendly",), "medium", 150),
    Category("theatre", "theatres, concert halls and live music in {city}",
             ("performing-arts",), "medium", 120),
    Category("waterfront", "beaches, harbours and waterfront promenades in {city}",
             ("waterfront", "nature", "outdoor"), "free", 60),
    Category("shopping", "anime and manga shops in {city}",
             ("otaku-culture", "shopping"), "low", 45),
)

#: Categories whose places are public outdoor spaces: a beach or promenade
#: that reports no hours is open in daylight, so it is kept with estimated
#: hours (flagged), as a market street is.
_OPEN_AIR_CATEGORIES = {"waterfront"}
ESTIMATED_OPEN_AIR_HOURS = "07:00-20:00"

#: Google place types onto the planner's tag vocabulary. Every value must be
#: a tag the parser can emit (tests check this against `KNOWN_TAGS`).
TYPE_TAGS: Dict[str, Tuple[str, ...]] = {
    "art_gallery": ("art",),
    "art_museum": ("art", "museum"),
    "museum": ("museum",),
    "history_museum": ("historic", "museum"),
    "park": ("park", "nature"),
    "national_park": ("park", "nature"),
    "garden": ("park", "nature"),
    "botanical_garden": ("park", "nature"),
    "zoo": ("family-friendly", "attraction"),
    "aquarium": ("family-friendly", "attraction", "indoor"),
    "amusement_park": ("family-friendly", "attraction"),
    "water_park": ("family-friendly", "outdoor"),
    "playground": ("family-friendly", "outdoor"),
    "planetarium": ("family-friendly", "indoor"),
    "science_museum": ("family-friendly", "museum"),
    "childrens_museum": ("family-friendly", "museum"),
    "restaurant": ("food",),
    "food_court": ("food",),
    "performing_arts_theater": ("performing-arts", "indoor"),
    "concert_hall": ("performing-arts", "indoor"),
    "opera_house": ("performing-arts", "indoor"),
    "live_music_venue": ("performing-arts", "nightlife"),
    "amphitheatre": ("performing-arts", "outdoor"),
    "beach": ("waterfront", "nature", "outdoor"),
    "marina": ("waterfront", "outdoor"),
    "hiking_area": ("nature", "outdoor"),
    "castle": ("historic",),
    "monument": ("historic",),
    "cultural_landmark": ("historic",),
    "book_store": ("shopping",),
    "cafe": ("cafe",),
    "coffee_shop": ("cafe",),
    "bakery": ("dessert",),
    "dessert_shop": ("dessert",),
    "ice_cream_shop": ("dessert",),
    "market": ("market",),
    "farmers_market": ("market", "food"),
    "shopping_mall": ("shopping", "indoor"),
    "department_store": ("shopping", "indoor"),
    "night_club": ("nightlife",),
    "bar": ("nightlife",),
    "observation_deck": ("view",),
    "historical_landmark": ("historic",),
    "historical_place": ("historic",),
    "tourist_attraction": ("attraction",),
    "place_of_worship": ("historic",),
    "church": ("historic",),
    "hindu_temple": ("historic",),
    "buddhist_temple": ("historic",),
    "mosque": ("historic",),
    "synagogue": ("historic",),
}

PRICE_LEVELS = {
    "PRICE_LEVEL_FREE": "free",
    "PRICE_LEVEL_INEXPENSIVE": "low",
    "PRICE_LEVEL_MODERATE": "medium",
    "PRICE_LEVEL_EXPENSIVE": "high",
    "PRICE_LEVEL_VERY_EXPENSIVE": "high",
}

#: Address component types, most specific first, that name a neighbourhood
#: well enough to label a day with.
_DISTRICT_TYPES = ("sublocality_level_1", "neighborhood", "sublocality", "locality")

_MINUTES_PER_DAY = 24 * 60
_MINUTES_PER_WEEK = 7 * _MINUTES_PER_DAY


class PlacesApiError(Exception):
    """Google Places could not be queried."""


def is_available() -> bool:
    return bool(settings.google_places_api_key)


# --- opening hours -----------------------------------------------------------


def _week_minute(point: dict) -> int:
    return (
        point.get("day", 0) * _MINUTES_PER_DAY
        + point.get("hour", 0) * 60
        + point.get("minute", 0)
    )


def daily_window(opening_hours: dict) -> Optional[str]:
    """Google's weekly periods as one "HH:MM-HH:MM" or "24/7", or None.

    None means no usable hours — never open, or nothing reported — and the
    caller drops the place.
    """
    periods = opening_hours.get("periods") or []
    if not periods:
        return None

    per_day: Dict[int, Tuple[int, int]] = {}
    for period in periods:
        opens, closes = period.get("open"), period.get("close")
        if opens is None:
            continue
        if closes is None:
            # Google's encoding of "always open": opens Sunday 00:00, no close.
            if _week_minute(opens) == 0:
                return "24/7"
            continue

        start = _week_minute(opens)
        end = _week_minute(closes)
        if end <= start:
            end += _MINUTES_PER_WEEK  # wraps past Saturday night
        length = end - start
        if length >= _MINUTES_PER_DAY:
            return "24/7"

        day = opens.get("day", 0)
        window = (start - day * _MINUTES_PER_DAY, start - day * _MINUTES_PER_DAY + length)
        # A lunch break splits a day in two; keep its longest stretch.
        if day not in per_day or length > per_day[day][1] - per_day[day][0]:
            per_day[day] = window

    if not per_day:
        return None

    counts = Counter(per_day.values())
    opens_at, closes_at = max(counts, key=lambda w: (counts[w], w[1] - w[0]))
    close_text = (
        "24:00" if closes_at == _MINUTES_PER_DAY else _clock(closes_at % _MINUTES_PER_DAY)
    )
    return f"{_clock(opens_at)}-{close_text}"


def _clock(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


# --- one place -> one POI ----------------------------------------------------


def _slug(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "place"


#: A Japanese ward as Google names it: "Shibuya City", "Higashiyama Ward",
#: "Kita-ku". The first group is the name travellers use.
_JAPANESE_WARD = re.compile(r"^(.+?)(?:\s+(?:City|Ward)|-ku)$")


def _district(components: Sequence[dict]) -> Optional[str]:
    """The most specific neighbourhood name, preferring one in Latin script.

    Google sometimes returns components in the local script despite
    `languageCode=en` ("右京区" for Ukyo Ward). A coarser English name, or
    failing that the city itself (the caller's fallback), labels a day
    better than a name the traveller may not be able to read.

    Japan is the exception to "most specific": there the neighbourhood types
    hold the town (Higashiikebukuro, Naitomachi, Yoyogikamizonocho), which
    few visitors know, and the ward (Toshima, Shinjuku, Shibuya) is the
    locality. Japanese places are labelled by their ward.
    """
    if _country(components) == "JP":
        for component in components:
            types = component.get("types", [])
            name = component.get("longText") or component.get("shortText") or ""
            if ("locality" in types or "sublocality_level_1" in types) and _readable_district(name):
                ward = _JAPANESE_WARD.match(name.strip())
                if ward:
                    return ward.group(1)
    for wanted in _DISTRICT_TYPES:
        for component in components:
            name = component.get("longText") or component.get("shortText")
            if wanted in component.get("types", []) and name and _readable_district(name):
                return name
    return None


def _country(components: Sequence[dict]) -> Optional[str]:
    for component in components:
        if "country" in component.get("types", []):
            return component.get("shortText")
    return None


def _readable_district(name: str) -> bool:
    """A name a traveller can read and that names a place.

    Latin script only, accents allowed ("Montmartre", "Île de la Cité"); no
    bare block numbers or Japanese chome ("2", "4 Chome"), which Google
    files under the same component types in Japan.
    """
    letters = [c for c in name if c.isalpha()]
    if not letters:
        return False
    if not all(unicodedata.name(c, "").startswith("LATIN") for c in letters):
        return False
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return not (plain[:1].isdigit() or re.search(r"\bchome\b", plain, re.IGNORECASE))


def _is_street(place: dict) -> bool:
    """A market or arcade, where hours belong to each stall, not the place.

    Excludes the merchants' association that often shares the street's name.
    """
    types = set(place.get("types", []))
    return bool(types & _STREET_TYPES) and "association_or_organization" not in types


def _price(place: dict, category: Category, hours: str) -> str:
    if place.get("priceLevel") in PRICE_LEVELS:
        return PRICE_LEVELS[place["priceLevel"]]
    if category.default_price == "free" and hours != "24/7":
        return "low"
    return category.default_price


def to_poi(
    place: dict, category: Category, city: str, estimate_missing: bool = False
) -> Optional[POI]:
    """Normalise one Text Search result, or None if it cannot be scheduled.

    `estimate_missing` keeps a place without hours, with daytime hours
    flagged as estimated: for places the traveller searched for and chose.
    """
    if place.get("businessStatus") not in (None, "OPERATIONAL"):
        return None
    hours = daily_window(place.get("regularOpeningHours") or {})
    estimated = False
    if hours is None:
        if _is_street(place):
            hours, estimated = ESTIMATED_STREET_HOURS, True
        elif category.name in _OPEN_AIR_CATEGORIES:
            hours, estimated = ESTIMATED_OPEN_AIR_HOURS, True
        elif estimate_missing:
            hours, estimated = ESTIMATED_DAY_HOURS, True
        else:
            return None

    location = place.get("location") or {}
    name = (place.get("displayName") or {}).get("text")
    place_id = place.get("id")
    if not name or not place_id or "latitude" not in location:
        return None

    tags = set(category.tags)
    for place_type in place.get("types", []):
        tags.update(TYPE_TAGS.get(place_type, ()))
        if place_type.endswith("_restaurant"):  # ramen_restaurant, sushi_restaurant…
            tags.add("food")
    tags.update(_derived_tags(place))

    return POI(
        # Readable, and unique enough: the place id suffix separates two
        # branches of the same café.
        id=f"{_slug(name)}-{_slug(place_id)[-6:]}",
        name=name,
        lat=location["latitude"],
        lng=location["longitude"],
        district=_district(place.get("addressComponents") or []) or city,
        category=category.name,
        tags=sorted(tags),
        opening_hours=hours,
        avg_stay_minutes=stay_for(category, place.get("userRatingCount")),
        price_tier=_price(place, category, hours),
        hours_estimated=estimated,
        google_place_id=place_id,
        rating=place.get("rating"),
        rating_count=place.get("userRatingCount"),
    )


#: Categories whose places vary a lot in size: a world-famous museum takes
#: an afternoon, a one-room gallery twenty minutes. Their stay is scaled by
#: how many people have reviewed the place, a rough but free proxy for size.
#: Meals, coffee, bars and shows take about as long wherever they are.
_SIZED_CATEGORIES = {
    "museum", "family", "park", "landmark", "shrine_temple",
    "waterfront", "viewpoint", "market", "shopping",
}

#: (fewer than this many reviews, stay multiplier), checked in order.
_STAY_SCALE = ((300, 0.75), (3_000, 1.0), (15_000, 1.25), (50_000, 1.5))
_STAY_SCALE_TOP = 2.0
STAY_MIN_MINUTES, STAY_MAX_MINUTES = 20, 240


def stay_for(category: Category, review_count: Optional[int]) -> int:
    """How long a visit usually takes, from the category and the place's size.

    Rounded to 15 minutes so the plan reads like one a person wrote. A place
    with no review count keeps the category's stay.
    """
    base = category.avg_stay_minutes
    if category.name not in _SIZED_CATEGORIES or not review_count:
        return base
    factor = next(
        (scale for limit, scale in _STAY_SCALE if review_count < limit), _STAY_SCALE_TOP
    )
    minutes = round(base * factor / 15) * 15
    return max(STAY_MIN_MINUTES, min(STAY_MAX_MINUTES, minutes))


#: A hidden gem: rated at least this well...
HIDDEN_GEM_MIN_RATING = 4.7
#: ...by enough people to trust, but few enough that it is not on every list.
HIDDEN_GEM_REVIEWS = (50, 2_000)


def _derived_tags(place: dict) -> set:
    """Tags read from Google's numbers rather than its types.

    Each says only what the data says: many reviews, a high rating from a
    modest number of people, an expensive price level.
    """
    tags = set()
    rating = place.get("rating") or 0
    count = place.get("userRatingCount") or 0
    if count >= ICONIC_REVIEW_COUNT:
        tags.add("iconic")
    elif rating >= HIDDEN_GEM_MIN_RATING and HIDDEN_GEM_REVIEWS[0] <= count <= HIDDEN_GEM_REVIEWS[1]:
        tags.add("hidden-gem")
    if place.get("priceLevel") in ("PRICE_LEVEL_EXPENSIVE", "PRICE_LEVEL_VERY_EXPENSIVE"):
        tags.add("upscale")
    return tags


#: Google types to the category a searched-for place joins, most specific first.
_TYPE_CATEGORIES = (
    (("museum", "art_gallery", "art_museum", "history_museum"), "museum"),
    (("place_of_worship", "church", "hindu_temple", "buddhist_temple", "mosque",
      "synagogue", "shinto_shrine"), "shrine_temple"),
    (("park", "national_park", "garden", "botanical_garden"), "park"),
    (("zoo", "aquarium", "amusement_park", "water_park"), "family"),
    (("performing_arts_theater", "concert_hall", "opera_house", "live_music_venue"),
     "theatre"),
    (("beach", "marina"), "waterfront"),
    (("observation_deck",), "viewpoint"),
    (("market", "farmers_market"), "market"),
    (("cafe", "coffee_shop", "bakery", "dessert_shop"), "cafe"),
    (("restaurant", "food_court"), "restaurant"),
    (("bar", "night_club"), "nightlife"),
    (("shopping_mall", "department_store", "store"), "shopping"),
)


def category_for(place: dict) -> Category:
    """The category a place found by name belongs to, from its types."""
    types = set(place.get("types", []))
    if "restaurant" in types or any(t.endswith("_restaurant") for t in types):
        types.add("restaurant")
    by_name: Dict[str, Category] = {}
    for category in CATEGORIES:
        by_name.setdefault(category.name, category)  # the main search, not an interest one
    for type_names, category_name in _TYPE_CATEGORIES:
        if types.intersection(type_names):
            return by_name[category_name]
    return by_name["landmark"]


def locate(query: str, city: str) -> Optional[Tuple[str, float, float]]:
    """Google's place id and coordinates for the first match, open or not.

    For hand-written routes, which only need to know where a stop is: a
    garden closed for the winter is still where it was, and the route says
    when it opens. `search_places` drops such places, rightly, for planning.
    """
    for place in _search(f"{query}, {city}"):
        location = place.get("location") or {}
        if place.get("id") and "latitude" in location:
            return place["id"], location["latitude"], location["longitude"]
    return None


def search_places(query: str, city: str, limit: int = 8) -> List[POI]:
    """Places matching the traveller's own search, for them to add.

    Kept even without reported hours (flagged as estimated): the traveller
    is asking for this place by name.
    """
    text = query.strip()
    if not text:
        return []
    places = _search(f"{text}, {city}")
    results: List[POI] = []
    for place in places:
        poi = to_poi(place, category_for(place), city, estimate_missing=True)
        if poi is not None:
            results.append(poi)
        if len(results) >= limit:
            break
    return results


# --- fetching ----------------------------------------------------------------


#: query -> (fetched at, raw places). Memory only; see the module docstring.
_cache: Dict[str, Tuple[float, List[dict]]] = {}
_cache_lock = Lock()


def _read_cache(query: str) -> Optional[List[dict]]:
    with _cache_lock:
        entry = _cache.get(query.lower())
    if entry is None:
        return None
    fetched_at, places = entry
    if time.monotonic() - fetched_at > settings.places_cache_ttl_minutes * 60:
        with _cache_lock:
            _cache.pop(query.lower(), None)
        return None
    return places


def _write_cache(query: str, places: List[dict]) -> None:
    with _cache_lock:
        _cache[query.lower()] = (time.monotonic(), places)


def clear_cache() -> None:
    """Forget every cached search. Used by tests."""
    with _cache_lock:
        _cache.clear()


def _search(query: str) -> List[dict]:
    """One Text Search page, from the cache when it is fresh."""
    cached = _read_cache(query)
    if cached is not None:
        return cached

    try:
        response = httpx.post(
            ENDPOINT,
            headers={
                "X-Goog-Api-Key": settings.google_places_api_key or "",
                "X-Goog-FieldMask": FIELD_MASK,
            },
            json={"textQuery": query, "pageSize": _PAGE_SIZE, "languageCode": "en"},
            timeout=_TIMEOUT_SECONDS,
        )
    except httpx.HTTPError as error:
        raise PlacesApiError(f"could not reach Google Places ({error})") from error

    if response.status_code != 200:
        try:
            message = response.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            message = response.text[:200]
        raise PlacesApiError(f"Google Places answered {response.status_code}: {message}")

    places = response.json().get("places", [])
    _write_cache(query, places)
    return places


def _near_the_centre(pois: List[POI]) -> List[POI]:
    if len(pois) < 3:
        return pois
    centre = (
        statistics.median(p.lat for p in pois),
        statistics.median(p.lng for p in pois),
    )
    return [
        p for p in pois
        if haversine_km(centre[0], centre[1], p.lat, p.lng) <= MAX_KM_FROM_CENTRE
    ]


def fetch_city(city: str) -> List[POI]:
    """Schedulable POIs for a city, one search per category.

    Raises PlacesApiError if any search fails: a city planned from half its
    categories would look complete and not be.
    """
    queries = [category.query.format(city=city) for category in CATEGORIES]
    with ThreadPoolExecutor(max_workers=len(queries)) as pool:
        results = list(pool.map(_search, queries))

    seen: Dict[str, POI] = {}
    dropped = 0
    for category, places in zip(CATEGORIES, results):
        for place in places:
            place_id = place.get("id")
            if not place_id:
                continue
            if place_id in seen:
                # Found again by another search: keep its category, gain the tags.
                known = seen[place_id]
                seen[place_id] = known.model_copy(
                    update={"tags": sorted(set(known.tags) | set(category.tags))}
                )
                continue
            poi = to_poi(place, category, city)
            if poi is None:
                dropped += 1
                continue
            seen[place_id] = poi

    pois = _near_the_centre(list(seen.values()))
    logger.info(
        "Google Places: %d POIs for %s (%d without usable hours dropped)",
        len(pois), city, dropped,
    )
    return pois
