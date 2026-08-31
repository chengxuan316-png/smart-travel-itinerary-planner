"""Travel cost estimation.

This is the seam a later phase swaps for a real routing/traffic API. Every
other optimization module must go through these functions rather than doing
its own distance maths, so that swap stays a one-file change.

Phase 1 estimates travel time as great-circle distance over an average city
speed — no road network, no transit schedules.
"""

from math import asin, cos, radians, sin, sqrt
from typing import List, Sequence, Tuple

EARTH_RADIUS_KM = 6371.0

#: Average door-to-door speed across a dense city on mixed transit/walking.
#: Deliberately conservative: it is an estimate, not a routing result.
DEFAULT_AVG_SPEED_KMH = 15.0

#: Above this distance, nobody walks — they take a train. Routing gives us
#: walking times only, so past this point a walking figure stops describing
#: what the traveller would actually do: a 5 km leg is a 60-minute walk on
#: paper and a 15-minute train ride in practice.
TRANSIT_THRESHOLD_KM = 1.5

#: In-vehicle transit speed once moving.
TRANSIT_SPEED_KMH = 20.0

#: Fixed cost of using transit at all: walking to the station, waiting for a
#: train, transferring, walking out the other end.
#:
#: Without it the cost curve inverts at the threshold — a 1.51 km hop came
#: out at 4.5 minutes against 18 for a 1.50 km walk, so the solver was
#: rewarded for travelling further and day routes inflated accordingly.
#: These three constants are the whole mode-choice model; tune them together.
TRANSIT_OVERHEAD_MINUTES = 12.0


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance between two coordinates, in kilometres."""
    lat1_r, lng1_r, lat2_r, lng2_r = map(radians, (lat1, lng1, lat2, lng2))
    dlat = lat2_r - lat1_r
    dlng = lng2_r - lng1_r

    a = sin(dlat / 2) ** 2 + cos(lat1_r) * cos(lat2_r) * sin(dlng / 2) ** 2
    return 2 * EARTH_RADIUS_KM * asin(sqrt(a))


def estimate_travel_minutes(
    distance_km: float, avg_speed_kmh: float = DEFAULT_AVG_SPEED_KMH
) -> float:
    """Convert a distance into an estimated travel time in minutes."""
    if avg_speed_kmh <= 0:
        raise ValueError("avg_speed_kmh must be positive")
    return (distance_km / avg_speed_kmh) * 60.0


def is_transit_leg(distance_km: float) -> bool:
    """Whether a leg is long enough that a traveller would take transit."""
    return distance_km > TRANSIT_THRESHOLD_KM


def transit_minutes(distance_km: float) -> float:
    """Door-to-door transit time: the ride plus the overhead of taking it."""
    return TRANSIT_OVERHEAD_MINUTES + estimate_travel_minutes(
        distance_km, avg_speed_kmh=TRANSIT_SPEED_KMH
    )


def hybrid_leg_minutes(distance_km: float, walking_minutes: float) -> float:
    """Time for one leg, costed by the mode the traveller would actually use.

    Short legs keep their measured walking time. Past the threshold the leg
    is priced as transit, because a walking figure for a cross-city hop
    describes a trip nobody takes — but only when transit is genuinely
    faster, so the choice can never make a leg look worse than walking it.

    This is a mode-choice heuristic layered on walking data, not transit
    routing: no timetables, no stations, no transfers. Real transit routing
    is a later phase.
    """
    if not is_transit_leg(distance_km):
        return walking_minutes
    return min(walking_minutes, transit_minutes(distance_km))


def distance_matrix(points: Sequence[Tuple[float, float]]) -> List[List[float]]:
    """Symmetric all-pairs distance matrix in kilometres.

    `points` are (lat, lng) pairs. Built once per solve so the TSP layer
    never recomputes the same leg twice.
    """
    size = len(points)
    matrix = [[0.0] * size for _ in range(size)]
    for i in range(size):
        for j in range(i + 1, size):
            km = haversine_km(points[i][0], points[i][1], points[j][0], points[j][1])
            matrix[i][j] = km
            matrix[j][i] = km
    return matrix


def path_length_km(
    points: Sequence[Tuple[float, float]], order: Sequence[int]
) -> float:
    """Total distance of an open path visiting `points` in `order`."""
    return sum(
        haversine_km(
            points[order[i]][0],
            points[order[i]][1],
            points[order[i + 1]][0],
            points[order[i + 1]][1],
        )
        for i in range(len(order) - 1)
    )
