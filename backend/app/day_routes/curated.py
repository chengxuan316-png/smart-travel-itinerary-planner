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
from typing import Dict, List, Optional, Sequence, Tuple

import httpx

from ..api.schemas import DayPlan, DayRoute, Leg, RouteGeometry, Stop
from ..config import REPO_ROOT, settings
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


def _lookups(route: dict) -> List[Tuple[str, str]]:
    """(storage key, query) for every stop and every `via` point of a route."""
    found = []
    for stop in route["stops"]:
        found.append((stop["key"], stop["query"]))
        for index, query in enumerate(stop.get("via", [])):
            found.append((f"{stop['key']}/via{index}", query))
    return found


def _resolve(route: dict, city: str) -> Optional[Dict[str, dict]]:
    """Place id and coordinates for each stop and via point, or None if any is missing."""
    with _lock:
        stored = _load(PLACES_PATH)
        now = time.time()
        found: Dict[str, dict] = {}
        changed = False
        for name, query in _lookups(route):
            key = f"{route['id']}/{name}"
            entry = stored.get(key)
            fresh = entry and now - entry.get("resolved_at", 0) < COORDINATES_MAX_AGE_SECONDS
            if not fresh:
                if not google_places.is_available():
                    return None
                try:
                    # A day trip's stops are in its own town, not the city it
                    # starts from: searching "Barcelona" for Girona's walls
                    # finds a street in Barcelona.
                    found_place = google_places.locate(query, route.get("where") or city)
                except google_places.PlacesApiError as error:
                    logger.warning("Could not find %s on Google (%s)", query, error)
                    return None
                if not found_place:
                    logger.warning("Google found nothing for curated stop %r", query)
                    return None
                place_id, lat, lng = found_place
                entry = {"place_id": place_id, "lat": lat, "lng": lng, "resolved_at": now}
                stored[key] = entry
                changed = True
            found[name] = entry
        if changed:
            PLACES_PATH.write_text(json.dumps(stored, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return found


_DIRECTIONS_URL = "https://api.mapbox.com/directions/v5/mapbox/walking"


def walking_path(points: Sequence[Tuple[float, float]]) -> List[List[float]]:
    """The line a walker follows through the stops, [lng, lat] pairs.

    Mapbox walking directions follow footpaths and tracks, so a cliff walk
    is drawn along the cliff rather than across the town behind it. Without
    a token, or if the request fails, the stops are joined with straight
    lines: right in order, rough in shape.
    """
    straight = [[lng, lat] for lat, lng in points]
    if not settings.mapbox_token or len(points) < 2 or len(points) > 25:
        return straight
    coordinates = ";".join(f"{lng},{lat}" for lat, lng in points)
    try:
        response = httpx.get(
            f"{_DIRECTIONS_URL}/{coordinates}",
            params={"geometries": "geojson", "overview": "full", "access_token": settings.mapbox_token},
            timeout=8.0,
        )
        if response.status_code != 200:
            logger.warning("Mapbox walking directions answered %s", response.status_code)
            return straight
        routes = response.json().get("routes") or []
        line = routes[0]["geometry"]["coordinates"] if routes else None
    except (httpx.HTTPError, ValueError, KeyError, IndexError) as error:
        logger.warning("Could not fetch a walking path (%s)", error)
        return straight
    return line or straight


#: How far one stop may be from the middle of its route's others.
MAX_STOP_SPREAD_KM = 20.0


def _stray_stop(stops: List[dict], points: List[Tuple[float, float]]) -> Optional[str]:
    """The name of a stop that lies far from the route's middle, if any."""
    lats = sorted(lat for lat, _ in points)
    lngs = sorted(lng for _, lng in points)
    middle = (lats[len(lats) // 2], lngs[len(lngs) // 2])
    for stop, (lat, lng) in zip(stops, points):
        if haversine_km(lat, lng, *middle) > MAX_STOP_SPREAD_KM:
            return stop["name"]
    return None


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
    stray = _stray_stop(stops, points)
    if stray:
        # A stop Google placed far from the others is the wrong place:
        # better no route than a route through somewhere else.
        logger.warning("Leaving out %s: %s is far from the other stops", route["id"], stray)
        return None

    def via(stop: dict) -> List[Tuple[float, float]]:
        keys = [f"{stop['key']}/via{i}" for i in range(len(stop.get("via", [])))]
        return [(places[k]["lat"], places[k]["lng"]) for k in keys]

    # The line through every stop and the lookouts between them, and each
    # hop's length along it.
    path: List[Tuple[float, float]] = []
    hops: List[float] = []
    for index, stop in enumerate(stops):
        path.append(points[index])
        if index + 1 < len(stops):
            leg = [points[index], *via(stop), points[index + 1]]
            path.extend(leg[1:-1])
            hops.append(sum(haversine_km(*a, *b) for a, b in zip(leg, leg[1:])))
    total = sum(hops) or 1.0
    walk_minutes = route["walking_minutes"]

    clock = _minutes(route.get("start", "09:00"))
    planned: List[Stop] = []
    legs: List[Leg] = []
    walked_km = 0.0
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
            to_next = stop.get("to_next")
            if to_next:
                # A day trip says how each hop is made: a train, a ferry, a walk.
                mode, minutes, note = to_next["mode"], to_next["minutes"], to_next.get("note")
                km = round(hops[index] * 1.3, 2) if mode == "walk" else round(hops[index], 2)
                if mode == "walk":
                    walked_km += km
            else:
                # A walk's source gives its total: split it by distance.
                mode, note = "walk", None
                minutes = round(walk_minutes * hops[index] / total)
                km = round(route["distance_km"] * hops[index] / total, 2)
            legs.append(
                Leg(
                    from_poi_id=poi_id,
                    to_poi_id=f"{route['id']}-{stops[index + 1]['key']}",
                    mode=mode,
                    minutes=minutes,
                    km=km,
                    note=note,
                )
            )
            clock += minutes

    day = DayPlan(
        day_index=0,
        district_label=route["title"],
        stops=planned,
        legs=legs,
        # A walk is drawn along its footpaths; a day trip with trains or
        # ferries in it joins its stops directly, as no walking path would be true.
        route_geojson=RouteGeometry(
            type="LineString",
            coordinates=(
                walking_path(path)
                if all(leg.mode == "walk" for leg in legs)
                else [[lng, lat] for lat, lng in path]
            ),
        ),
        total_distance_km=route["distance_km"] or round(walked_km, 1),
        total_travel_minutes=sum(leg.minutes for leg in legs),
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
        from_city=route.get("from_city"),
        difficulty=route.get("difficulty"),
        getting_there=route.get("getting_there"),
        alert=route.get("alert"),
        source_name=route.get("source_name"),
        source_url=route.get("source_url"),
        stop_notes={f"{route['id']}-{s['key']}": s["note"] for s in stops if s.get("note")},
        day=day,
    )
