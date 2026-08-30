"""Mock NLU layer: free text -> structured Preferences.

Phase 1 placeholder for the Anthropic Claude call. It is deliberately
rule-based and dependency-free so the whole pipeline runs with no API key.

The real parser will replace `parse_preferences` with a Claude call that
returns the same Preferences shape — nothing downstream should need to
change when that happens.
"""

import re
from typing import Dict, List, Optional

from app.models.preferences import Preferences

DEFAULT_CITY = "Tokyo"
DEFAULT_DAYS = 3
DEFAULT_INTENSITY_CAP = 4
DEFAULT_BUDGET_TIER = "medium"

#: Interest phrases -> the POI tag/category they favour, and how strongly.
#: Longer phrases are matched first so "art museum" beats "museum".
_INTEREST_KEYWORDS: List[tuple] = [
    ("cafe", "cafe", 2.0),
    ("cafes", "cafe", 2.0),
    ("coffee", "cafe", 2.0),
    ("temple", "shrine_temple", 2.0),
    ("temples", "shrine_temple", 2.0),
    ("shrine", "shrine_temple", 2.0),
    ("shrines", "shrine_temple", 2.0),
    ("museum", "museum", 2.0),
    ("museums", "museum", 2.0),
    ("art", "art", 1.5),
    ("park", "park", 2.0),
    ("parks", "park", 2.0),
    ("nature", "nature", 1.5),
    ("green space", "park", 2.0),
    ("shopping", "shopping", 2.0),
    ("nightlife", "nightlife", 2.0),
    ("bars", "nightlife", 2.0),
    ("food", "food", 1.5),
    ("market", "market", 1.5),
    ("markets", "market", 1.5),
    ("view", "view", 1.5),
    ("views", "view", 1.5),
    ("history", "historic", 1.5),
    ("historic", "historic", 1.5),
    ("quiet", "quiet", 1.5),
    ("photo", "photo-spot", 1.5),
]

#: Pacing language -> maximum stops per day. Calibrated so a "relaxed" day
#: is still a real day out (roughly a morning and an afternoon plus a stop
#: either side), not a near-empty one.
_PACE_KEYWORDS: List[tuple] = [
    ("very relaxed", 3),
    ("super relaxed", 3),
    ("relaxed", 4),
    ("slow", 4),
    ("easy", 4),
    ("leisurely", 4),
    ("moderate", 5),
    ("balanced", 5),
    ("packed", 7),
    ("busy", 7),
    ("intense", 7),
    ("see everything", 7),
]

#: Phrases asking for less movement also reduce the number of daily stops.
_LOW_MOBILITY_KEYWORDS = (
    "minimal walking",
    "little walking",
    "less walking",
    "not much walking",
    "avoid walking",
)

_BUDGET_KEYWORDS: List[tuple] = [
    ("free", "free"),
    ("no budget", "free"),
    ("budget", "low"),
    ("cheap", "low"),
    ("low budget", "low"),
    ("affordable", "low"),
    ("mid range", "medium"),
    ("mid-range", "medium"),
    ("medium budget", "medium"),
    ("moderate budget", "medium"),
    ("luxury", "high"),
    ("high end", "high"),
    ("high-end", "high"),
    ("splurge", "high"),
    ("expensive", "high"),
]

#: Phase 1 is single-city; this exists so the parser reports what it saw
#: rather than silently assuming.
_KNOWN_CITIES = ("tokyo",)


def _extract_city(text: str) -> str:
    for city in _KNOWN_CITIES:
        if city in text:
            return city.title()
    return DEFAULT_CITY


def _extract_days(text: str) -> Optional[int]:
    match = re.search(r"(\d+)\s*(?:day|days|nights?)\b", text)
    if match:
        days = int(match.group(1))
        if days > 0:
            return days
    return None


def _extract_intensity_cap(text: str) -> int:
    cap = DEFAULT_INTENSITY_CAP
    for phrase, value in _PACE_KEYWORDS:
        if phrase in text:
            cap = value
            break
    if any(phrase in text for phrase in _LOW_MOBILITY_KEYWORDS):
        cap = max(2, cap - 1)
    return cap


def _extract_budget_tier(text: str) -> str:
    # Longest phrase first, so "medium budget" wins over "budget".
    for phrase, tier in sorted(_BUDGET_KEYWORDS, key=lambda pair: -len(pair[0])):
        if phrase in text:
            return tier
    return DEFAULT_BUDGET_TIER


def _extract_tag_weights(text: str) -> Dict[str, float]:
    weights: Dict[str, float] = {}
    for phrase, tag, weight in _INTEREST_KEYWORDS:
        if re.search(rf"\b{re.escape(phrase)}\b", text):
            weights[tag] = max(weights.get(tag, 0.0), weight)
    return weights


#: Markers introducing an exclusion list. "avoid" is deliberately absent:
#: it collides with mobility phrasing like "avoid walking", which is pacing,
#: not a POI exclusion.
_EXCLUDE_MARKERS = r"exclude|without|don't want|dont want|no interest in"

_MUST_VISIT_MARKERS = r"must[- ]visit|must see|have to see|definitely want to see"


def _extract_list_after(text: str, markers: str) -> List[str]:
    """Pull a comma-separated list following a marker phrase.

    e.g. "must visit Senso-ji, Shibuya Crossing" -> ["senso-ji", "shibuya crossing"]
    """
    match = re.search(rf"\b(?:{markers})\b\s*:?\s*([^.;]+)", text)
    if not match:
        return []
    items = [item.strip() for item in match.group(1).split(",")]
    return [item for item in items if item]


def parse_preferences(text: str, days: Optional[int] = None) -> Preferences:
    """Parse a free-text travel request into structured Preferences.

    `days` from the caller wins over anything found in the text: it drives
    the number of clusters, and a rule-based extraction is too fragile to be
    the only source for a value the optimizer depends on.
    """
    lowered = text.lower()

    resolved_days = days if days is not None else (_extract_days(lowered) or DEFAULT_DAYS)

    return Preferences(
        city=_extract_city(lowered),
        days=resolved_days,
        daily_intensity_cap=_extract_intensity_cap(lowered),
        tag_weights=_extract_tag_weights(lowered),
        must_visit=_extract_list_after(lowered, _MUST_VISIT_MARKERS),
        exclude=_extract_list_after(lowered, _EXCLUDE_MARKERS),
        budget_tier=_extract_budget_tier(lowered),
    )
