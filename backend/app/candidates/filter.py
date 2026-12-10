"""Candidate generation: narrow the full POI set down to what the traveller
is actually eligible to visit, and score how well each one matches.

Hard constraints (budget, exclusions) are applied here. Capacity — how many
stops fit in a day — is not, because that depends on day assignment, which
this layer knows nothing about; see `optimization.clustering`.

Both functions are pure: same inputs, same output, no global state.
"""

import re
from typing import List, Optional, Tuple

from app.models.poi import POI
from app.models.preferences import PRICE_TIER_RANK, Preferences

#: Score added for a must-visit match, large enough that a must-visit POI
#: survives any per-day trimming.
MUST_VISIT_BONUS = 1000.0


def _poi_terms(poi: POI) -> List[str]:
    """Every lowercase string a user phrase could reasonably match against."""
    return [
        poi.id.lower(),
        poi.name.lower(),
        poi.category.lower(),
        poi.district.lower(),
        *(tag.lower() for tag in poi.tags),
    ]


def _singular(needle: str) -> Optional[str]:
    """The phrase with a plural "s" dropped, or None if it has none.

    Only the plain "-s" plural: the dataset's terms are singular ("museum",
    "cafe", "park"), and people ask for "museums" and "cafes".
    """
    if len(needle) > 3 and needle.endswith("s") and not needle.endswith("ss"):
        return needle[:-1]
    return None


def _starts_a_word(needle: str, term: str) -> bool:
    return re.search(r"(?<![a-z0-9])" + re.escape(needle), term) is not None


def _matches_any(poi: POI, phrases: List[str]) -> bool:
    """True if any user phrase appears inside one of the POI's attributes.

    Deliberately one-directional. Matching the other way round would make
    "Shibuya Crossing" match the district "Shibuya", pulling in every POI in
    the neighbourhood when the user named exactly one place.

    A plural phrase also matches through its singular, but only where the
    singular starts a word: "museums" reaches "mori-art-museum" and "shops"
    reaches "shopping", while "bars" must not reach "akihabara".
    """
    terms = _poi_terms(poi)
    for phrase in phrases:
        needle = phrase.strip().lower()
        if not needle:
            continue
        if any(needle in term for term in terms):
            return True
        singular = _singular(needle)
        if singular and any(_starts_a_word(singular, term) for term in terms):
            return True
    return False


def is_must_visit(poi: POI, preferences: Preferences) -> bool:
    return _matches_any(poi, preferences.must_visit)


def score_poi(poi: POI, preferences: Preferences) -> float:
    """How well a POI matches the stated interests.

    Used to rank candidates and to decide which stops survive when a day is
    trimmed to `daily_intensity_cap`.
    """
    score = 0.0
    for tag, weight in preferences.tag_weights.items():
        needle = tag.lower()
        if any(needle in term for term in _poi_terms(poi)):
            score += weight

    if is_must_visit(poi, preferences):
        score += MUST_VISIT_BONUS

    return score


def rank_key(poi: POI, preferences: Preferences) -> Tuple[float, int]:
    """Sort key, best first: match score, then how many people reviewed it.

    The review count only breaks ties. Without it, places that match equally
    (every place, when no interests are picked) kept the order of the data
    file or of Google's search results, so the default trip skipped the
    city's best-known sights that the explore page puts first. Review count
    is the same measure as the explore page's must-sees, so the two agree.
    Places with no count (the curated dataset) keep their file order.
    """
    return (-score_poi(poi, preferences), -(poi.rating_count or 0))


def within_budget(poi: POI, budget_tier: str) -> bool:
    """A POI is affordable if it is no more expensive than the stated tier."""
    budget_rank = PRICE_TIER_RANK.get(budget_tier)
    if budget_rank is None:
        return True
    return PRICE_TIER_RANK[poi.price_tier] <= budget_rank


def filter_pois(pois: List[POI], preferences: Preferences) -> List[POI]:
    """Return eligible POIs, best match first.

    Must-visit POIs bypass the budget and exclusion filters — an explicit
    request outranks an inferred constraint.
    """
    eligible: List[POI] = []
    for poi in pois:
        if is_must_visit(poi, preferences):
            eligible.append(poi)
            continue
        if _matches_any(poi, preferences.exclude):
            continue
        if not within_budget(poi, preferences.budget_tier):
            continue
        eligible.append(poi)

    # Stable sort: places equal on score and reviews keep dataset order, so
    # results are deterministic.
    return sorted(eligible, key=lambda poi: rank_key(poi, preferences))
