"""POI domain model and dataset loader.

The POI is the single shared vocabulary between every layer: candidate
filtering, clustering, and TSP ordering all operate on lists of these.
"""

import json
from pathlib import Path
from typing import List, Optional

from pydantic import BaseModel, Field

from app.config import settings
from app.models.hours import OpeningWindow, parse_opening_hours

PriceTier = str
VALID_PRICE_TIERS = ("free", "low", "medium", "high")


class POI(BaseModel):
    """A single point of interest.

    `opening_hours` is a display-only string in Phase 1 — no algorithm reads
    it. Time-window constraints are Phase 2.
    """

    id: str
    name: str
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    district: str
    category: str
    tags: List[str]
    entry_margin: int = 0
    opening_hours: str
    avg_stay_minutes: int = Field(gt=0)
    price_tier: str
    #: True when `opening_hours` is a stand-in rather than reported hours —
    #: a market street with no single schedule. The UI says so.
    hours_estimated: bool = False
    #: Google's place id, when known: for live cities it comes with the
    #: search; for the curated dataset scripts/resolve_place_ids.py adds it.
    #: Place ids are the one piece of Places data that may be stored
    #: indefinitely, which is why photos are fetched through them.
    google_place_id: Optional[str] = None
    #: Google's rating (1-5) and how many reviews it rests on, for live
    #: places. Used to rank, never stored beyond the in-memory search cache.
    rating: Optional[float] = None
    rating_count: Optional[int] = None

    def model_post_init(self, __context) -> None:
        if self.price_tier not in VALID_PRICE_TIERS:
            raise ValueError(
                f"POI {self.id!r} has price_tier {self.price_tier!r}; "
                f"expected one of {VALID_PRICE_TIERS}"
            )
        # Parsed eagerly so a malformed string fails at load, rather than
        # when the scheduler tries to place a stop at it.
        try:
            parse_opening_hours(self.opening_hours)
        except ValueError as error:
            raise ValueError(f"POI {self.id!r}: {error}") from error

    def opening_window(self) -> OpeningWindow:
        """When this place is open, in minutes from midnight."""
        return parse_opening_hours(self.opening_hours)


def load_pois(path: Optional[Path] = None) -> List[POI]:
    """Read and validate the POI dataset.

    Pure with respect to the caller: pass an explicit `path` to load a
    different dataset (tests do this); defaults to the configured dataset.
    """
    source = Path(path) if path is not None else settings.poi_data_path
    with open(source, "r", encoding="utf-8") as handle:
        raw = json.load(handle)

    pois = [POI.model_validate(row) for row in raw]

    ids = [poi.id for poi in pois]
    duplicates = {poi_id for poi_id in ids if ids.count(poi_id) > 1}
    if duplicates:
        raise ValueError(f"Duplicate POI ids in {source}: {sorted(duplicates)}")

    return pois
