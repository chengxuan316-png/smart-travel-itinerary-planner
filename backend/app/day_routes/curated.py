"""Hand-written routes: named walks and hikes, laid out in their own order.

The facts shown with each route come from `data/curated_routes.json`, which
takes them from the source each route links to. Stops are found on Google
once by name; only what its terms allow is kept on disk: the place id
(indefinitely) and coordinates (up to 30 days), in
`data/curated_route_places.json`.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from threading import Lock
from typing import Dict, List, Optional

from ..api.schemas import DayPlan, DayRoute, Leg, RouteGeometry, Stop
from ..config import REPO_ROOT
from ..models.hours import format_minutes
from ..optimization.distance import haversine_km
from ..places import google_places

logger = logging.getLogger(__name__)

ROUTES_PATH = REPO_ROOT / "data" / "curated_routes.json"
PLACES_PATH = REPO_ROOT / "data" / "curated_route_places.json"

#: Google allows coordinates to be kept this long; older ones are looked up again.
COORDINATES_MAX_AGE_SECONDS = 30 * 24 * 3600

_lock = Lock()


def _city_key(city: str) -> str:
    return city.split(",")[0].strip().lower()


def _load(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def routes_for(city: str) -> List[dict]:
    """The hand-written routes for a city, as written."""
    data = _load(ROUTES_PATH)
    return [r for r in data.get("routes", []) if _city_key(r["city"]) == _city_key(city)]


def _resolve(route: dict, city: str) -> Optional[Dict[str, dict]]:
    """Each stop's place id and coordinates, by stop key, or None if any is missing."""
    with _lock:
        stored = _load(PLACES_PATH)
        now = time.time()
        found: Dict[str, dict] = {}
        changed = False
        for stop in route["stops"]:
            key = f"{route['id']}/{stop['key']}"
            entry = stored.get(key)
            fresh = entry and now - entry.get("resolved_at", 0) < COORDINATES_MAX_AGE_SECONDS
            if not fresh:
                if not google_places.is_available():
                    return None
                try:
                    results = google_places.search_places(stop["query"], city, limit=1)
                except google_places.PlacesApiError as error:
                    logger.warning("Could not find %s on Google (%s)", stop["query"], error)
                    return None
                if not results:
                    logger.warning("Google found nothing for curated stop %r", stop["query"])
                    return None
                poi = results[0]
                entry = {
                    "place_id": poi.google_place_id,
                    "lat": poi.lat,
                    "lng": poi.lng,
                    "resolved_at": now,
                }
                stored[key] = entry
                changed = True
            found[stop["key"]] = entry
        if changed:
            PLACES_PATH.write_text(json.dumps(stored, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return found


def _minutes(clock: str) -> int:
    hours, minutes = clock.split(":")
    return int(hours) * 60 + int(minutes)


def build(route: dict, city: str) -> Optional[DayRoute]:
    """Lay a hand-written route out as a day: its stops in order, timed.

    The walking time between stops is the source's total split in
    proportion to distance, so the day adds up to what the source says even
    though each leg is an estimate.
    """
    places = _resolve(route, city)
    if places is None:
        return None

    stops = route["stops"]
    points = [(places[s["key"]]["lat"], places[s["key"]]["lng"]) for s in stops]
    hops = [haversine_km(*a, *b) for a, b in zip(points, points[1:])]
    total = sum(hops) or 1.0
    walk_minutes = route["walking_minutes"]

    clock = _minutes(route.get("start", "09:00"))
    planned: List[Stop] = []
    legs: List[Leg] = []
    for index, stop in enumerate(stops):
        lat, lng = points[index]
        poi_id = f"{route['id']}-{stop['key']}"
        arrival = clock
        departure = arrival + stop["stay"]
        planned.append(
            Stop(
                poi_id=poi_id,
                name=stop["name"],
                lat=lat,
                lng=lng,
                district=route["title"],
                category=stop.get("category", "attraction"),
                tags=["outdoor"],
                opening_hours="24/7",
                avg_stay_minutes=stop["stay"],
                price_tier="free",
                order_index=index,
                arrival_time=format_minutes(arrival),
                departure_time=format_minutes(departure),
                google_place_id=places[stop["key"]]["place_id"],
            )
        )
        clock = departure
        if index < len(hops):
            minutes = round(walk_minutes * hops[index] / total)
            legs.append(
                Leg(
                    from_poi_id=poi_id,
                    to_poi_id=f"{route['id']}-{stops[index + 1]['key']}",
                    mode="walk",
                    minutes=minutes,
                    km=round(route["distance_km"] * hops[index] / total, 2),
                )
            )
            clock += minutes

    day = DayPlan(
        day_index=0,
        district_label=route["title"],
        stops=planned,
        legs=legs,
        route_geojson=RouteGeometry(type="LineString", coordinates=[[lng, lat] for lat, lng in points]),
        total_distance_km=route["distance_km"],
        total_travel_minutes=walk_minutes,
        total_stay_minutes=sum(s["stay"] for s in stops),
        starts_at=planned[0].arrival_time,
        ends_at=planned[-1].departure_time,
        route_id=route["id"],
        route_kind=route["kind"],
        route_title=route["title"],
    )
    return DayRoute(
        id=route["id"],
        kind=route["kind"],
        title=route["title"],
        summary=route["summary"],
        distance_km=route["distance_km"],
        duration_text=route["duration_text"],
        difficulty=route.get("difficulty"),
        getting_there=route.get("getting_there"),
        alert=route.get("alert"),
        source_name=route.get("source_name"),
        source_url=route.get("source_url"),
        stop_notes={f"{route['id']}-{s['key']}": s["note"] for s in stops if s.get("note")},
        day=day,
    )
