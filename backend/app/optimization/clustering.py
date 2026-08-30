"""Day assignment: which POIs belong to which day.

Groups candidates geographically so a single day stays inside one part of
the city, then enforces the per-day stop cap. Ordering *within* a day is a
separate concern — see `optimization.tsp`.

Pure: same POIs and preferences in, same day assignment out. KMeans is
seeded so results are reproducible.
"""

from typing import Dict, List, Sequence, Tuple

import numpy as np
from sklearn.cluster import KMeans

from app.candidates.filter import score_poi
from app.models.poi import POI
from app.models.preferences import Preferences

RANDOM_SEED = 42


class InsufficientCandidatesError(ValueError):
    """Fewer candidate POIs than days — no itinerary can be built."""


def _centroid(pois: Sequence[POI]) -> Tuple[float, float]:
    return (
        sum(poi.lat for poi in pois) / len(pois),
        sum(poi.lng for poi in pois) / len(pois),
    )


def _trim_to_cap(pois: List[POI], cap: int, preferences: Preferences) -> List[POI]:
    """Keep the `cap` best-matching stops, in the dataset's original order.

    Must-visit POIs carry a large score bonus, so they are never trimmed.
    """
    if len(pois) <= cap:
        return pois

    ranked = sorted(pois, key=lambda poi: -score_poi(poi, preferences))
    kept = set(poi.id for poi in ranked[:cap])
    return [poi for poi in pois if poi.id in kept]


def cluster_by_day(
    pois: List[POI], num_days: int, preferences: Preferences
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

    return {
        day_index: _trim_to_cap(
            grouped[label], preferences.daily_intensity_cap, preferences
        )
        for day_index, label in enumerate(ordered_labels, start=1)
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
