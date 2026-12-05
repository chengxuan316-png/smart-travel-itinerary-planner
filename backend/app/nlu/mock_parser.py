"""Mock NLU layer: free text -> structured Preferences.

Phase 1 placeholder for the Anthropic Claude call. It is deliberately
rule-based and dependency-free so the whole pipeline runs with no API key.

The real parser will replace `parse_preferences` with a Claude call that
returns the same Preferences shape — nothing downstream should need to
change when that happens.
"""

import re
from typing import Dict, List, Optional, Tuple

from app.models.hours import MINUTES_PER_DAY
from app.models.preferences import (
    DEFAULT_DAY_END_MINUTE,
    DEFAULT_DAY_START_MINUTE,
    Preferences,
)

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
    ("restaurants", "food", 1.5),
    ("dessert", "dessert", 1.5),
    ("desserts", "dessert", 1.5),
    ("kids", "family-friendly", 1.5),
    ("family", "family-friendly", 1.5),
    ("theatre", "performing-arts", 1.5),
    ("theater", "performing-arts", 1.5),
    ("concert", "performing-arts", 1.5),
    ("live music", "performing-arts", 1.5),
    ("beach", "waterfront", 1.5),
    ("beaches", "waterfront", 1.5),
    ("waterfront", "waterfront", 1.5),
    ("anime", "otaku-culture", 2.0),
    ("manga", "otaku-culture", 2.0),
    ("hidden gems", "hidden-gem", 1.5),
    ("off the beaten path", "hidden-gem", 1.5),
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

#: Phrases that shift when the day begins, as minutes from midnight.
_DAY_START_KEYWORDS: List[tuple] = [
    ("very early", 7 * 60),
    ("early start", 7 * 60),
    ("early riser", 7 * 60),
    ("start early", 7 * 60),
    ("dawn", 6 * 60),
    ("sunrise", 6 * 60),
    ("late start", 11 * 60),
    ("late starts", 11 * 60),
    ("start late", 11 * 60),
    ("sleep in", 11 * 60),
    ("not a morning person", 11 * 60),
    ("no early mornings", 10 * 60),
    ("lazy morning", 11 * 60),
]

#: Phrases that shift when the day ends.
_DAY_END_KEYWORDS: List[tuple] = [
    ("late night", 23 * 60),
    ("late nights", 23 * 60),
    ("stay out late", 23 * 60),
    ("evening", 21 * 60),
    ("evenings", 21 * 60),
    ("nightlife", 23 * 60),
    ("early night", 17 * 60),
    ("early nights", 17 * 60),
    ("back early", 17 * 60),
]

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

#: Cities the keyword rules recognise. Recognising a city is what lets the
#: planner refuse one it cannot plan: with "tokyo" alone, "Paris, 3 days"
#: read as Tokyo and was answered with a Tokyo itinerary.
_KNOWN_CITIES = (
    "tokyo", "kyoto", "osaka", "nara", "sapporo", "fukuoka", "hiroshima",
    "yokohama", "seoul", "busan", "beijing", "shanghai", "hong kong", "taipei",
    "singapore", "bangkok", "hanoi", "ho chi minh city", "kuala lumpur", "bali",
    "sydney", "melbourne", "auckland", "paris", "london", "rome", "barcelona",
    "madrid", "lisbon", "amsterdam", "berlin", "prague", "vienna", "istanbul",
    "dubai", "new york", "los angeles", "san francisco", "chicago", "toronto",
    "vancouver", "mexico city",
)


def _extract_city(text: str) -> str:
    """The first known city named in the (lowercased) text."""
    found = [
        (match.start(), city)
        for city in _KNOWN_CITIES
        for match in [re.search(r"\b" + re.escape(city) + r"\b", text)]
        if match
    ]
    if not found:
        return DEFAULT_CITY
    return min(found)[1].title()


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


def _extract_explicit_time(text: str, markers: str) -> Optional[int]:
    """Read an explicit clock time, e.g. "start at 10:30" or "until 9pm"."""
    match = re.search(
        rf"\b(?:{markers})\s+(\d{{1,2}})(?::(\d{{2}}))?\s*(am|pm)?", text
    )
    if not match:
        return None

    hour = int(match.group(1))
    minute = int(match.group(2) or 0)
    meridiem = match.group(3)

    if meridiem == "pm" and hour < 12:
        hour += 12
    elif meridiem == "am" and hour == 12:
        hour = 0

    if hour > 24 or minute > 59:
        return None
    return min(hour * 60 + minute, MINUTES_PER_DAY)


def _extract_day_window(text: str) -> Tuple[int, int]:
    """When the traveller's day runs, defaulting to 09:00-19:00."""
    start = DEFAULT_DAY_START_MINUTE
    end = DEFAULT_DAY_END_MINUTE

    # Longest phrase first, as with budget: "early nights" is a statement
    # about the day's end, while "nightlife" mostly names an interest, and
    # a request can contain both.
    for phrase, minute in sorted(_DAY_START_KEYWORDS, key=lambda pair: -len(pair[0])):
        if phrase in text:
            start = minute
            break

    for phrase, minute in sorted(_DAY_END_KEYWORDS, key=lambda pair: -len(pair[0])):
        if phrase in text:
            end = minute
            break

    explicit_start = _extract_explicit_time(text, r"start(?:ing)? at|from")
    if explicit_start is not None:
        start = explicit_start

    explicit_end = _extract_explicit_time(text, r"until|till|til|end(?:ing)? at|back by")
    if explicit_end is not None:
        end = explicit_end

    # A request that inverts the day is a parse failure, not an instruction;
    # fall back rather than handing the solver an impossible window.
    if end <= start:
        return DEFAULT_DAY_START_MINUTE, DEFAULT_DAY_END_MINUTE
    return start, end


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
    day_start, day_end = _extract_day_window(lowered)

    return Preferences(
        city=_extract_city(lowered),
        days=resolved_days,
        daily_intensity_cap=_extract_intensity_cap(lowered),
        tag_weights=_extract_tag_weights(lowered),
        must_visit=_extract_list_after(lowered, _MUST_VISIT_MARKERS),
        exclude=_extract_list_after(lowered, _EXCLUDE_MARKERS),
        budget_tier=_extract_budget_tier(lowered),
        day_start_minute=day_start,
        day_end_minute=day_end,
    )
