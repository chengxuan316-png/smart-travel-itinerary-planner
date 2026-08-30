"""Structured travel preferences — the contract between the NLU layer and
everything downstream.

This is the only thing the LLM layer is allowed to produce. Once a request
has been turned into a Preferences object, the itinerary is decided purely
by the optimization modules.
"""

from typing import Dict, List

from pydantic import BaseModel, Field

BUDGET_TIERS = ("free", "low", "medium", "high")

#: Ranking of price tiers, used to compare a POI's price_tier against a
#: requested budget_tier.
PRICE_TIER_RANK: Dict[str, int] = {tier: rank for rank, tier in enumerate(BUDGET_TIERS)}


class Preferences(BaseModel):
    """Parsed, structured form of a free-text travel request.

    `daily_intensity_cap` is the maximum number of stops allowed on a single
    day — a hard constraint the optimizer must respect, derived from pacing
    language such as "relaxed" or "packed".
    """

    city: str
    days: int = Field(gt=0)
    daily_intensity_cap: int = Field(gt=0)
    tag_weights: Dict[str, float] = Field(default_factory=dict)
    must_visit: List[str] = Field(default_factory=list)
    exclude: List[str] = Field(default_factory=list)
    budget_tier: str = "medium"
