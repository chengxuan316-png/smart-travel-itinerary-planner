from typing import List

import pytest

from app.models.poi import POI, load_pois


@pytest.fixture(scope="session")
def tokyo_pois() -> List[POI]:
    """The real Phase 1 dataset."""
    return load_pois()


def make_poi(poi_id: str, lat: float, lng: float, **overrides) -> POI:
    """Build a synthetic POI for tests that need controlled geometry."""
    fields = {
        "id": poi_id,
        "name": poi_id.replace("-", " ").title(),
        "lat": lat,
        "lng": lng,
        "district": "TestDistrict",
        "category": "landmark",
        "tags": [],
        "opening_hours": "24/7",
        "avg_stay_minutes": 30,
        "price_tier": "free",
    }
    fields.update(overrides)
    return POI.model_validate(fields)
