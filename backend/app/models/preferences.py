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


#: When a day of sightseeing starts and ends, in minutes from midnight.
#: A traveller who says nothing gets 09:00-19:00.
DEFAULT_DAY_START_MINUTE = 9 * 60
DEFAULT_DAY_END_MINUTE = 19 * 60


class Preferences(BaseModel):
    """Parsed, structured form of a free-text travel request.

    `daily_intensity_cap` is the maximum number of stops allowed on a single
    day — a hard constraint the optimizer must respect, derived from pacing
    language such as "relaxed" or "packed".

    `day_start_minute` and `day_end_minute` bound each day, and together
    with each stop's opening hours they are what the time-window solver
    schedules against.
    """

    city: str
    days: int = Field(gt=0)
    daily_intensity_cap: int = Field(gt=0)
    tag_weights: Dict[str, float] = Field(default_factory=dict)
    must_visit: List[str] = Field(default_factory=list)
    exclude: List[str] = Field(default_factory=list)
    budget_tier: str = "medium"
    day_start_minute: int = Field(default=DEFAULT_DAY_START_MINUTE, ge=0, le=1440)
    day_end_minute: int = Field(default=DEFAULT_DAY_END_MINUTE, ge=0, le=1440)

    def model_post_init(self, __context) -> None:
        if self.day_end_minute <= self.day_start_minute:
            raise ValueError(
                f"day ends at {self.day_end_minute} which is not after its "
                f"start at {self.day_start_minute}"
            )

    @property
    def day_length_minutes(self) -> int:
        return self.day_end_minute - self.day_start_minute
