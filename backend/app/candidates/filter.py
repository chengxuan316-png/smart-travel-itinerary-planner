"""Candidate generation: narrow the full POI set down to what the traveller
is actually eligible to visit, and score how well each one matches.

Hard constraints (budget, exclusions) are applied here. Capacity — how many
stops fit in a day — is not, because that depends on day assignment, which
this layer knows nothing about; see `optimization.clustering`.

Both functions are pure: same inputs, same output, no global state.
"""

from typing import List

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


def _matches_any(poi: POI, phrases: List[str]) -> bool:
    """True if any user phrase appears inside one of the POI's attributes.

    Deliberately one-directional. Matching the other way round would make
    "Shibuya Crossing" match the district "Shibuya", pulling in every POI in
    the neighbourhood when the user named exactly one place.
    """
    terms = _poi_terms(poi)
    for phrase in phrases:
        needle = phrase.strip().lower()
        if not needle:
            continue
        if any(needle in term for term in terms):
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

    # Stable sort on a negated score keeps dataset order for equal scores,
    # so results are deterministic.
    return sorted(eligible, key=lambda poi: -score_poi(poi, preferences))
