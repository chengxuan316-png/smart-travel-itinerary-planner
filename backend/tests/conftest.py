from typing import List

import pytest

from app.config import settings
from app.models.poi import POI, load_pois
from app.optimization import travel


@pytest.fixture(autouse=True)
def offline_by_default(monkeypatch):
    """Keep the suite off the network.

    A developer with MAPBOX_TOKEN set in .env would otherwise have every
    pipeline test call the Matrix API — slow, flaky, and billable. Tests
    that exercise the Mapbox path pass a token explicitly instead.
    """
    monkeypatch.setattr(settings, "mapbox_token", None)
    travel.clear_cache()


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
