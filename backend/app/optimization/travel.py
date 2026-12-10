"""Real travel times between stops.

This is the I/O half of the routing seam that `distance.py` defines. It asks
the Mapbox Matrix API how long it actually takes to walk between stops, and
falls back to the straight-line estimate whenever it cannot — no token, a
network failure, an API error, or more stops than the API accepts.

Falling back is always safe: the planner produces the same itinerary shape
either way, just with rougher numbers, and the response says which was used.

Unlike `clustering` and `tsp`, this module performs I/O by design. It hands
back a plain matrix so the solvers stay pure.
"""

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
from typing import List, Optional, Sequence, Tuple

import httpx

from app.config import settings
from app.optimization.distance import (
    estimate_travel_minutes,
    haversine_km,
    hybrid_leg_minutes,
    transit_minutes,
)

logger = logging.getLogger(__name__)

SOURCE_MAPBOX = "mapbox_matrix"
SOURCE_ESTIMATE = "haversine_estimate"

_MATRIX_URL = "https://api.mapbox.com/directions-matrix/v1/mapbox"

#: Mapbox accepts at most 25 coordinates per matrix request on the walking,
#: cycling and driving profiles. A day never approaches this, but a caller
#: that does gets the estimate rather than an error.
MAX_MATRIX_POINTS = 25

_TIMEOUT_SECONDS = 6.0

#: Door-to-door speed per routing profile. `distance.py` stays generic; the
#: profile is only known here.
_PROFILE_SPEED_KMH = {"walking": 5.0, "cycling": 13.0, "driving": 20.0}
_FALLBACK_SPEED_KMH = 5.0

#: Streets do not run in straight lines. Calibrated against Mapbox walking
#: results across central Tokyo, where routed distance ran about 1.3-1.5x
#: the great-circle distance. Without it the estimate is optimistic in both
#: distance and time, and a fallback itinerary would promise a pace the
#: traveller cannot keep.
STREET_DETOUR_FACTOR = 1.35


@dataclass(frozen=True)
class TravelMatrix:
    """All-pairs travel cost between the points it was built from.

    `minutes[i][j]` is the time from point i to point j. `source` records
    where the numbers came from, so the API can report it honestly rather
    than implying a precision it does not have.
    """

    minutes: List[List[float]]
    kilometres: List[List[float]]
    source: str

    @property
    def is_estimated(self) -> bool:
        return self.source == SOURCE_ESTIMATE


def _leg_minutes(distance_km: float, own_mode_minutes: float, profile: str) -> float:
    """Apply the walk-or-transit rule, but only when the mode is walking.

    Cycling and driving are explicit choices by the caller — a long leg on
    those profiles is meant to be cycled or driven, not silently re-costed
    as a train ride.
    """
    if profile != "walking":
        return own_mode_minutes
    return hybrid_leg_minutes(distance_km, own_mode_minutes)


def _estimate_leg(
    a: Tuple[float, float], b: Tuple[float, float], profile: str
) -> Tuple[float, float]:
    """Approximate street distance and time between two points."""
    speed = _PROFILE_SPEED_KMH.get(profile, _FALLBACK_SPEED_KMH)
    km = haversine_km(a[0], a[1], b[0], b[1]) * STREET_DETOUR_FACTOR
    minutes = estimate_travel_minutes(km, avg_speed_kmh=speed)
    return km, _leg_minutes(km, minutes, profile)


def _estimated_matrix(
    points: Sequence[Tuple[float, float]], profile: str = "walking"
) -> TravelMatrix:
    size = len(points)
    minutes = [[0.0] * size for _ in range(size)]
    kilometres = [[0.0] * size for _ in range(size)]

    for i in range(size):
        for j in range(i + 1, size):
            km, mins = _estimate_leg(points[i], points[j], profile)
            kilometres[i][j] = kilometres[j][i] = km
            minutes[i][j] = minutes[j][i] = mins

    return TravelMatrix(minutes=minutes, kilometres=kilometres, source=SOURCE_ESTIMATE)


@lru_cache(maxsize=256)
def _fetch_mapbox_matrix(
    points: Tuple[Tuple[float, float], ...], token: str, profile: str
) -> Optional[Tuple[Tuple[Tuple[float, ...], ...], Tuple[Tuple[float, ...], ...]]]:
    """Call the Matrix API, or return None if it cannot be used.

    Cached because the same day's stops are re-solved on every replan, and
    walking times between fixed points do not change. Hashable arguments and
    a tuple result are what make it cacheable.
    """
    # Mapbox wants lng,lat — the reverse of the (lat, lng) used everywhere
    # else in this codebase. Same trap as the GeoJSON coordinate order.
    coordinates = ";".join(f"{lng},{lat}" for lat, lng in points)
    url = f"{_MATRIX_URL}/{profile}/{coordinates}"

    try:
        response = httpx.get(
            url,
            params={"annotations": "duration,distance", "access_token": token},
            timeout=_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as error:
        logger.warning("Mapbox matrix request failed (%s); estimating instead", error)
        return None

    if payload.get("code") != "Ok":
        logger.warning(
            "Mapbox matrix returned %s; estimating instead", payload.get("code")
        )
        return None

    durations = payload.get("durations")
    distances = payload.get("distances")
    if not durations or not distances:
        logger.warning("Mapbox matrix response missing annotations; estimating instead")
        return None

    return (
        tuple(tuple(row) for row in durations),
        tuple(tuple(row) for row in distances),
    )


def build_travel_matrix(
    points: Sequence[Tuple[float, float]],
    token: Optional[str] = None,
    profile: Optional[str] = None,
) -> TravelMatrix:
    """Travel cost between every pair of (lat, lng) points.

    Prefers real routed times; estimates from straight-line distance when
    that is not possible.
    """
    if len(points) < 2:
        size = len(points)
        empty = [[0.0] * size for _ in range(size)]
        return TravelMatrix(minutes=empty, kilometres=empty, source=SOURCE_ESTIMATE)

    resolved_token = token if token is not None else settings.mapbox_token
    resolved_profile = profile or settings.travel_profile

    if not resolved_token or len(points) > MAX_MATRIX_POINTS:
        return _estimated_matrix(points, resolved_profile)

    fetched = _fetch_mapbox_matrix(
        tuple(tuple(point) for point in points), resolved_token, resolved_profile
    )
    if fetched is None:
        return _estimated_matrix(points, resolved_profile)

    durations, distances = fetched

    # A leg with no walkable route comes back as null; fall back to the
    # estimate for that pair rather than discarding the whole matrix.
    minutes: List[List[float]] = []
    kilometres: List[List[float]] = []
    for i, (duration_row, distance_row) in enumerate(zip(durations, distances)):
        minute_row: List[float] = []
        km_row: List[float] = []
        for j, (seconds, metres) in enumerate(zip(duration_row, distance_row)):
            if seconds is None or metres is None:
                km, mins = _estimate_leg(points[i], points[j], resolved_profile)
                km_row.append(km)
                minute_row.append(mins)
            else:
                km = metres / 1000.0
                km_row.append(km)
                minute_row.append(
                    _leg_minutes(km, seconds / 60.0, resolved_profile)
                )
        minutes.append(minute_row)
        kilometres.append(km_row)

    return TravelMatrix(minutes=minutes, kilometres=kilometres, source=SOURCE_MAPBOX)


def build_travel_matrices(
    point_groups: Sequence[Sequence[Tuple[float, float]]],
    token: Optional[str] = None,
    profile: Optional[str] = None,
) -> List[TravelMatrix]:
    """Build several matrices at once, fetching them concurrently.

    One matrix per day, requested in sequence, dominated a plan's response
    time — each round trip to Mapbox costs far more than the solve that
    follows it. The requests are independent, so they overlap.
    """
    if len(point_groups) < 2:
        return [build_travel_matrix(group, token, profile) for group in point_groups]

    with ThreadPoolExecutor(max_workers=min(len(point_groups), 8)) as pool:
        return list(
            pool.map(
                lambda group: build_travel_matrix(group, token, profile),
                point_groups,
            )
        )


# --- the lines drawn on the map --------------------------------------------

_DIRECTIONS_URL = "https://api.mapbox.com/directions/v5/mapbox"


@lru_cache(maxsize=1024)
def _fetch_path(
    points: Tuple[Tuple[float, float], ...], token: str, profile: str
) -> Optional[Tuple[Tuple[float, float], ...]]:
    """Mapbox directions through the points, as [lng, lat] pairs, or None.

    Cached like the matrices: a replan re-draws the same hops between the
    same places, and the street between them does not move.
    """
    coordinates = ";".join(f"{lng},{lat}" for lat, lng in points)
    try:
        response = httpx.get(
            f"{_DIRECTIONS_URL}/{profile}/{coordinates}",
            params={"geometries": "geojson", "overview": "full", "access_token": token},
            timeout=8.0,
        )
        if response.status_code != 200:
            logger.warning("Mapbox directions answered %s", response.status_code)
            return None
        routes = response.json().get("routes") or []
        line = routes[0]["geometry"]["coordinates"] if routes else None
    except (httpx.HTTPError, ValueError, KeyError, IndexError) as error:
        logger.warning("Could not fetch a path (%s)", error)
        return None
    if not line:
        return None
    return tuple((float(lng), float(lat)) for lng, lat in line)


def street_path(
    points: Sequence[Tuple[float, float]], profile: str = "walking", token: Optional[str] = None
) -> Optional[List[List[float]]]:
    """The line along the streets through (lat, lng) points, or None without
    a token, for fewer than two or more than 25 points, or on any failure."""
    token = token if token is not None else settings.mapbox_token
    if not token or len(points) < 2 or len(points) > 25:
        return None
    found = _fetch_path(tuple((round(lat, 6), round(lng, 6)) for lat, lng in points), token, profile)
    return [list(pair) for pair in found] if found else None


def walking_path(points: Sequence[Tuple[float, float]]) -> List[List[float]]:
    """A walking line through the points, or straight lines between them."""
    return street_path(points, "walking") or [[lng, lat] for lat, lng in points]


def street_paths(
    hops: Sequence[Tuple[Tuple[float, float], Tuple[float, float]]], profile: str = "walking"
) -> List[Optional[List[List[float]]]]:
    """A street line for each (from, to) hop, fetched concurrently.

    Each hop is its own request so a plan's walking legs can be drawn along
    the streets while its transit legs are not: no walking path is the line
    a train takes.
    """
    if not hops or not settings.mapbox_token:
        return [None] * len(hops)
    with ThreadPoolExecutor(max_workers=min(len(hops), 8)) as pool:
        return list(pool.map(lambda hop: street_path(hop, profile), hops))


_PROFILE_MODES = {"driving": "drive", "cycling": "cycle"}


def leg_mode(matrix: TravelMatrix, a: int, b: int, profile: str) -> str:
    """How the leg from a to b is travelled, as costed in the matrix.

    Walking legs were costed as min(walk, transit estimate); the leg is
    "transit" when the transit estimate is the one that won.
    """
    if profile != "walking":
        return _PROFILE_MODES.get(profile, profile)
    minutes, km = matrix.minutes[a][b], matrix.kilometres[a][b]
    return "transit" if transit_minutes(km) <= minutes + 1e-6 else "walk"


def path_totals(
    matrix: TravelMatrix, order: Sequence[int]
) -> Tuple[float, float]:
    """Total kilometres and minutes along a path visiting `order` in turn.

    An open path: the totals cover the legs between consecutive stops, with
    no return to the start.
    """
    kilometres = sum(
        matrix.kilometres[order[i]][order[i + 1]] for i in range(len(order) - 1)
    )
    minutes = sum(
        matrix.minutes[order[i]][order[i + 1]] for i in range(len(order) - 1)
    )
    return kilometres, minutes


def clear_cache() -> None:
    """Drop cached matrices. Used by tests; also useful if a profile changes."""
    _fetch_mapbox_matrix.cache_clear()
    _fetch_path.cache_clear()
