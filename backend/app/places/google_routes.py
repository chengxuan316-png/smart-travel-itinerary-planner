"""Step-by-step transit directions for one hop, from the Google Routes API.

The planner costs a walking day with a walk-or-transit heuristic; this is
what a traveller sees when they open a hop: walk 4 min, Ginza Line 3 stops,
walk 2 min. Asked only when a hop is opened, so a plan costs nothing until
someone looks.

A basic transit request (no traffic-aware routing) bills as Compute Routes
Essentials. Nothing is stored.

Departure time: trips have no dates yet, so a hop is routed on the next
weekday at its planned clock time. The city's time zone is approximated
from longitude (15 degrees an hour), which is close enough to pick a
representative timetable; the times shown are indicative.
"""

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import List, Optional

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

ENDPOINT = "https://routes.googleapis.com/directions/v2:computeRoutes"
FIELD_MASK = ",".join(
    [
        "routes.legs.duration",
        "routes.legs.steps.travelMode",
        "routes.legs.steps.staticDuration",
        "routes.legs.steps.distanceMeters",
        "routes.legs.steps.transitDetails",
    ]
)
_TIMEOUT_SECONDS = 8.0
_CLOCK = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


class RoutesApiError(Exception):
    """Google Routes could not be queried."""


def is_available() -> bool:
    return bool(settings.google_places_api_key)


def departure_time(clock: str, lng: float, now: Optional[datetime] = None) -> str:
    """RFC3339 UTC for `clock` (local "HH:MM") on the next weekday.

    Local time is approximated from longitude; see the module docstring.
    """
    match = _CLOCK.match(clock)
    if not match:
        raise ValueError(f"not a clock time: {clock!r}")
    now = now or datetime.now(timezone.utc)
    offset = timedelta(hours=round(lng / 15))
    day = (now + offset).date() + timedelta(days=1)
    while day.weekday() >= 5:  # Saturday, Sunday
        day += timedelta(days=1)
    local = datetime(day.year, day.month, day.day, int(match.group(1)), int(match.group(2)))
    return (local - offset).strftime("%Y-%m-%dT%H:%M:%SZ")


def _seconds(duration: Optional[str]) -> int:
    """'754s' -> 754."""
    if not duration:
        return 0
    try:
        return int(float(duration.rstrip("s")))
    except ValueError:
        return 0


def _minutes(seconds: int) -> int:
    return max(1, round(seconds / 60)) if seconds else 0


def _transit_step(step: dict) -> dict:
    details = step.get("transitDetails") or {}
    line = details.get("transitLine") or {}
    vehicle = line.get("vehicle") or {}
    stops = details.get("stopDetails") or {}
    times = (details.get("localizedValues") or {})
    return {
        "kind": "transit",
        "minutes": _minutes(_seconds(step.get("staticDuration"))),
        "meters": step.get("distanceMeters") or 0,
        "line_name": line.get("name") or line.get("nameShort"),
        "line_short": line.get("nameShort"),
        "line_color": line.get("color"),
        "line_text_color": line.get("textColor"),
        "vehicle_type": vehicle.get("type"),
        "vehicle_name": (vehicle.get("name") or {}).get("text"),
        "from_stop": (stops.get("departureStop") or {}).get("name"),
        "to_stop": (stops.get("arrivalStop") or {}).get("name"),
        "stop_count": details.get("stopCount"),
        "headsign": details.get("headsign"),
        "depart_text": ((times.get("departureTime") or {}).get("time") or {}).get("text"),
        "arrive_text": ((times.get("arrivalTime") or {}).get("time") or {}).get("text"),
    }


def summarise(route: dict) -> Optional[dict]:
    """Collapse a route's steps into walk and ride segments."""
    legs = route.get("legs") or []
    if not legs:
        return None
    segments: List[dict] = []
    for step in legs[0].get("steps") or []:
        if step.get("travelMode") == "TRANSIT" and step.get("transitDetails"):
            segments.append(_transit_step(step))
            continue
        seconds = _seconds(step.get("staticDuration"))
        meters = step.get("distanceMeters") or 0
        if segments and segments[-1]["kind"] == "walk":
            segments[-1]["_seconds"] += seconds
            segments[-1]["meters"] += meters
        else:
            segments.append({"kind": "walk", "_seconds": seconds, "meters": meters})
    for segment in segments:
        if segment["kind"] == "walk":
            segment["minutes"] = _minutes(segment.pop("_seconds"))
    segments = [s for s in segments if s["kind"] == "transit" or s["minutes"] > 0]
    return {
        "minutes": _minutes(_seconds(legs[0].get("duration"))),
        "steps": segments,
    }


def transit_route(
    from_lat: float, from_lng: float, to_lat: float, to_lng: float, clock: str
) -> Optional[dict]:
    """The transit route for one hop, or None when Google has none.

    Raises RoutesApiError when Google cannot be reached or refuses.
    """
    body = {
        "origin": {"location": {"latLng": {"latitude": from_lat, "longitude": from_lng}}},
        "destination": {"location": {"latLng": {"latitude": to_lat, "longitude": to_lng}}},
        "travelMode": "TRANSIT",
        "departureTime": departure_time(clock, from_lng),
        "languageCode": "en",
    }
    try:
        response = httpx.post(
            ENDPOINT,
            headers={
                "X-Goog-Api-Key": settings.google_places_api_key or "",
                "X-Goog-FieldMask": FIELD_MASK,
            },
            json=body,
            timeout=_TIMEOUT_SECONDS,
        )
    except httpx.HTTPError as error:
        raise RoutesApiError(f"could not reach Google Routes ({error})") from error
    if response.status_code == 403:
        # The usual cause: the key's project has Places but not Routes.
        raise RoutesApiError(
            "Transit directions need the Routes API: enable it for this Google key's "
            "project (and allow it if the key is restricted to certain APIs)."
        )
    if response.status_code != 200:
        try:
            message = response.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            message = response.text[:200]
        raise RoutesApiError(f"Google Routes answered {response.status_code}: {message}")
    routes = response.json().get("routes") or []
    return summarise(routes[0]) if routes else None
