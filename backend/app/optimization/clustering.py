"""Day assignment: which POIs belong to which day.

Groups candidates geographically so a single day stays inside one part of
the city, then enforces the per-day stop cap. Ordering *within* a day is a
separate concern — see `optimization.tsp`.

Pure: same POIs and preferences in, same day assignment out. KMeans is
seeded so results are reproducible.
"""

from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from sklearn.cluster import KMeans

from app.candidates.filter import is_must_visit, rank_key, score_poi
from app.models.poi import POI
from app.models.preferences import Preferences
from app.optimization.distance import haversine_km

RANDOM_SEED = 42

#: How far a displaced stop may sit from the centre of the day it joins.
#: Filling a day is only worth it while the day still reads as one area —
#: beyond this the stop is dropped rather than stretching the day across
#: the city.
MAX_REDISTRIBUTION_KM = 4.0


class InsufficientCandidatesError(ValueError):
    """Fewer candidate POIs than days — no itinerary can be built."""


def _centroid(pois: Sequence[POI]) -> Tuple[float, float]:
    return (
        sum(poi.lat for poi in pois) / len(pois),
        sum(poi.lng for poi in pois) / len(pois),
    )


def _apply_cap(
    grouped: Dict[int, List[POI]],
    cap: int,
    preferences: Preferences,
    caps: Optional[Mapping[int, int]] = None,
) -> Dict[int, List[POI]]:
    """Enforce the per-day cap, moving displaced stops to their nearest day
    with room rather than discarding them.

    KMeans balances clusters by geography, not by size, so a dense district
    can overflow while a sparse day sits below the cap. Dropping the
    overflow would lose good stops the traveller has capacity for.

    Stops are ranked by match score, so must-visit POIs (which carry a large
    bonus) are never the ones displaced. Anything still homeless once every
    day is full is dropped — the trip genuinely has no room for it.
    """
    kept: Dict[int, List[POI]] = {}
    overflow: List[POI] = []

    def room(day_index: int) -> int:
        """A day with shorter hours holds fewer stops."""
        return (caps or {}).get(day_index, cap)

    for day_index, day_pois in grouped.items():
        ranked = sorted(day_pois, key=lambda poi: rank_key(poi, preferences))
        kept[day_index] = ranked[: room(day_index)]
        overflow.extend(ranked[room(day_index):])

    if not overflow:
        return kept

    # Placed against the cluster the day settled on, so a displaced stop
    # joins the day it is geographically closest to.
    centroids = {
        day_index: _centroid(day_pois)
        for day_index, day_pois in kept.items()
        if day_pois
    }

    # Best matches get first choice of the remaining room.
    overflow.sort(key=lambda poi: rank_key(poi, preferences))
    for poi in overflow:
        must = is_must_visit(poi, preferences)
        candidates = [
            day_index
            for day_index, day_pois in kept.items()
            if len(day_pois) < room(day_index) and day_index in centroids
        ]
        if candidates:
            nearest = min(
                candidates,
                key=lambda day_index: haversine_km(poi.lat, poi.lng, *centroids[day_index]),
            )
            # A must-visit goes wherever there is room; anything else only nearby.
            if must or haversine_km(poi.lat, poi.lng, *centroids[nearest]) <= MAX_REDISTRIBUTION_KM:
                kept[nearest].append(poi)
                continue
        if must:
            _displace_for(poi, kept, centroids, preferences)

    return kept


def _displace_for(
    poi: POI,
    kept: Dict[int, List[POI]],
    centroids: Dict[int, Tuple[float, float]],
    preferences: Preferences,
) -> None:
    """Make room for a must-visit when every day is full.

    The traveller asked for it, so it takes the place of the weakest stop
    they did not ask for, on the nearest day that has one. If every stop on
    every day is a must-visit, it stays out and the caller reports it.
    """
    by_distance = sorted(
        (day for day in kept if day in centroids),
        key=lambda day: haversine_km(poi.lat, poi.lng, *centroids[day]),
    )
    for day in by_distance:
        optional = [p for p in kept[day] if not is_must_visit(p, preferences)]
        if optional:
            # Lowest score, and among equals the least reviewed (rank_key's
            # last place).
            weakest = max(optional, key=lambda p: rank_key(p, preferences))
            kept[day].remove(weakest)
            kept[day].append(poi)
            return


def cluster_by_day(
    pois: List[POI],
    num_days: int,
    preferences: Preferences,
    caps: Optional[Mapping[int, int]] = None,
) -> Dict[int, List[POI]]:
    """Assign candidate POIs to days, returning a 1-indexed day -> POI map.

    Days are numbered west to east by cluster centroid, so the numbering is
    stable across runs rather than reflecting KMeans' internal label order.
    """
    if num_days < 1:
        raise ValueError("num_days must be at least 1")
    if len(pois) < num_days:
        raise InsufficientCandidatesError(
            f"{len(pois)} candidate POIs cannot fill {num_days} days; "
            "loosen the budget or exclusion filters, or request fewer days"
        )

    coordinates = np.array([[poi.lat, poi.lng] for poi in pois])
    labels = KMeans(
        n_clusters=num_days, random_state=RANDOM_SEED, n_init=10
    ).fit_predict(coordinates)

    grouped: Dict[int, List[POI]] = {}
    for poi, label in zip(pois, labels):
        grouped.setdefault(int(label), []).append(poi)

    ordered_labels = sorted(grouped, key=lambda label: _centroid(grouped[label])[1])
    by_day = {
        day_index: grouped[label]
        for day_index, label in enumerate(ordered_labels, start=1)
    }

    capped = _apply_cap(by_day, preferences.daily_intensity_cap, preferences, caps)

    # Restore the candidate list's order within each day; the TSP layer
    # decides the visiting order, and a stable order here keeps results
    # reproducible.
    position = {poi.id: index for index, poi in enumerate(pois)}
    return {
        day_index: sorted(day_pois, key=lambda poi: position[poi.id])
        for day_index, day_pois in capped.items()
    }


def dominant_district(pois: Sequence[POI]) -> str:
    """Human-readable label for a day, from the districts it covers."""
    if not pois:
        return "Unassigned"

    counts: Dict[str, int] = {}
    for poi in pois:
        counts[poi.district] = counts.get(poi.district, 0) + 1

    ranked = sorted(counts, key=lambda district: (-counts[district], district))
    return " / ".join(ranked[:2])
