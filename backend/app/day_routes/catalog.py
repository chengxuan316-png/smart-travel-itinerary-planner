"""Every one-day route for a city: neighbourhood walks, named walks, hikes."""

from __future__ import annotations

import time
from threading import Lock
from typing import Dict, List, Tuple

from ..api.schemas import DayRoute
from ..config import settings
from ..places.provider import places_for_city
from . import curated
from .generated import neighbourhood_routes

#: city and travel mode -> (built at, routes). Memory only, like the places
#: they are built from.
_cache: Dict[Tuple[str, str], Tuple[float, List[DayRoute]]] = {}
_lock = Lock()


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def routes_for_city(city: str, travel_mode: str = "walking") -> List[DayRoute]:
    """Named walks and hikes first (hand-written), then neighbourhood walks.

    Raises the places provider's errors when the city has no places.
    """
    key = (city.strip().lower(), travel_mode)
    ttl = settings.places_cache_ttl_minutes * 60
    with _lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]

    places = places_for_city(city)
    routes = [r for r in (curated.build(route, city) for route in curated.routes_for(city)) if r]
    # Generated walks come last: next to a day trip or a classic walk they
    # are the plainer choice, kept for travellers staying in town.
    routes += neighbourhood_routes(places.pois, city, travel_mode)

    with _lock:
        _cache[key] = (time.time(), routes)
    return routes


def find(city: str, route_ids: List[str], travel_mode: str = "walking") -> List[DayRoute]:
    """The routes with these ids, in the order given; unknown ids are skipped."""
    by_id = {route.id: route for route in routes_for_city(city, travel_mode)}
    return [by_id[route_id] for route_id in route_ids if route_id in by_id]
