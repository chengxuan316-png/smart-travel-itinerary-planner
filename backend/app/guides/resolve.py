"""The guide's places, checked against Google: real, and in the trip's city."""

from __future__ import annotations

import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from typing import List, Optional, Tuple

from app.models.poi import POI
from app.places import google_places

from .extract import GuidePlace


def _find(place: GuidePlace, city: str) -> Optional[POI]:
    query = " ".join(part for part in (place.search_name, place.area) if part)
    try:
        results = google_places.search_places(query, city, limit=1)
        if not results and place.search_name != place.name:
            results = google_places.search_places(place.name, city, limit=1)
    except google_places.PlacesApiError:
        return None
    return results[0] if results else None


def resolve(places: List[GuidePlace], city: str) -> List[Tuple[GuidePlace, Optional[POI]]]:
    """Each place with the Google place it names in `city`, or None if none was found.

    One search per place (two at most, when the romanised name finds
    nothing), run side by side.
    """
    if not places:
        return []
    with ThreadPoolExecutor(max_workers=min(8, len(places))) as pool:
        found = list(pool.map(lambda p: _find(p, city), places))
    # Two names in the guide for one place (a nickname and its real name)
    # keep the first.
    seen = set()
    resolved = []
    for place, poi in zip(places, found):
        if poi is not None and poi.id in seen:
            continue
        if poi is not None:
            seen.add(poi.id)
        resolved.append((place, poi))
    return resolved


#: Words too common to show two names mean the same place.
_GENERIC = {
    "the", "and", "tokyo", "kyoto", "paris", "sydney", "new", "york", "city", "shop", "store",
    "restaurant", "ramen", "cafe", "coffee", "bar", "market", "street", "park", "museum",
    "temple", "shrine", "station", "main", "branch", "head", "japan", "food", "house",
}


def _words(text: str) -> set:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return {w for w in re.split(r"[^a-z0-9]+", plain) if len(w) >= 3 and w not in _GENERIC}


def names_agree(place: GuidePlace, found: str) -> bool:
    """Whether Google's name plausibly names the place the guide meant.

    True when they share a distinctive word ("Ichiran" in "ICHIRAN
    Shibuya"), or when the guide gives no Latin name to compare with, so
    there is nothing to say against the match. "Ichiran" against "Ippudo"
    shares nothing, and is flagged for the traveller to check.
    """
    asked = _words(place.search_name) | _words(place.name)
    if not asked:
        return True
    return bool(asked & _words(found))
