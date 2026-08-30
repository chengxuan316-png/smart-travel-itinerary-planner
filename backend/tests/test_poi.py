import json

import pytest
from pydantic import ValidationError

from app.models.poi import POI, load_pois

EXPECTED_DISTRICTS = {
    "Shibuya",
    "Harajuku",
    "Shinjuku",
    "Asakusa",
    "Ginza",
    "Ueno",
    "Akihabara",
    "Roppongi",
}


def test_dataset_loads_and_validates(tokyo_pois):
    assert len(tokyo_pois) == 35
    assert all(isinstance(poi, POI) for poi in tokyo_pois)


def test_dataset_ids_are_unique(tokyo_pois):
    ids = [poi.id for poi in tokyo_pois]
    assert len(ids) == len(set(ids))


def test_dataset_covers_expected_districts(tokyo_pois):
    assert {poi.district for poi in tokyo_pois} == EXPECTED_DISTRICTS


def test_dataset_coordinates_are_within_tokyo(tokyo_pois):
    # Loose bounding box around greater Tokyo — catches swapped lat/lng.
    for poi in tokyo_pois:
        assert 35.5 < poi.lat < 35.9, poi.id
        assert 139.6 < poi.lng < 139.9, poi.id


def test_rejects_unknown_price_tier():
    with pytest.raises((ValidationError, ValueError)):
        POI.model_validate(
            {
                "id": "bad",
                "name": "Bad",
                "lat": 35.0,
                "lng": 139.0,
                "district": "X",
                "category": "landmark",
                "tags": [],
                "opening_hours": "24/7",
                "avg_stay_minutes": 30,
                "price_tier": "luxury",
            }
        )


def test_rejects_duplicate_ids(tmp_path):
    duplicated = [
        {
            "id": "same",
            "name": "One",
            "lat": 35.0,
            "lng": 139.0,
            "district": "X",
            "category": "landmark",
            "tags": [],
            "opening_hours": "24/7",
            "avg_stay_minutes": 30,
            "price_tier": "free",
        }
    ] * 2
    path = tmp_path / "dupes.json"
    path.write_text(json.dumps(duplicated), encoding="utf-8")

    with pytest.raises(ValueError, match="Duplicate POI ids"):
        load_pois(path)
