import pytest

from app.models.preferences import Preferences
from app.optimization.clustering import (
    InsufficientCandidatesError,
    cluster_by_day,
    dominant_district,
)
from tests.conftest import make_poi


def prefs(**overrides) -> Preferences:
    base = {"city": "Tokyo", "days": 2, "daily_intensity_cap": 10}
    base.update(overrides)
    return Preferences(**base)


# Two clearly separated blobs: west (139.70) and east (139.80).
WEST = [make_poi(f"west-{i}", 35.66 + i * 0.001, 139.700 + i * 0.001) for i in range(4)]
EAST = [make_poi(f"east-{i}", 35.71 + i * 0.001, 139.800 + i * 0.001) for i in range(4)]


def test_separated_blobs_land_in_separate_days():
    days = cluster_by_day(WEST + EAST, 2, prefs())

    assert set(days) == {1, 2}
    grouped = [{poi.id for poi in stops} for stops in days.values()]
    assert {poi.id for poi in WEST} in grouped
    assert {poi.id for poi in EAST} in grouped


def test_days_are_numbered_west_to_east():
    days = cluster_by_day(WEST + EAST, 2, prefs())
    assert all(poi.id.startswith("west") for poi in days[1])
    assert all(poi.id.startswith("east") for poi in days[2])


def test_every_poi_is_assigned_exactly_once_when_under_cap():
    pois = WEST + EAST
    days = cluster_by_day(pois, 2, prefs())

    assigned = [poi.id for stops in days.values() for poi in stops]
    assert sorted(assigned) == sorted(poi.id for poi in pois)


def test_daily_cap_is_enforced():
    days = cluster_by_day(WEST + EAST, 2, prefs(daily_intensity_cap=2))
    assert all(len(stops) <= 2 for stops in days.values())


def test_cap_keeps_the_best_matching_stops():
    cafe = make_poi("west-cafe", 35.661, 139.701, category="cafe", tags=["cafe"])
    days = cluster_by_day(
        WEST + [cafe] + EAST,
        2,
        prefs(daily_intensity_cap=1, tag_weights={"cafe": 5.0}),
    )
    assert days[1] == [cafe]


def test_must_visit_is_never_trimmed():
    landmark = make_poi("west-landmark", 35.663, 139.703)
    days = cluster_by_day(
        WEST + [landmark] + EAST,
        2,
        prefs(daily_intensity_cap=1, must_visit=["west-landmark"]),
    )
    assert days[1] == [landmark]


def test_fewer_candidates_than_days_is_a_typed_error():
    with pytest.raises(InsufficientCandidatesError):
        cluster_by_day(WEST[:2], 3, prefs())


def test_rejects_zero_days():
    with pytest.raises(ValueError):
        cluster_by_day(WEST, 0, prefs())


def test_clustering_is_reproducible():
    first = cluster_by_day(WEST + EAST, 2, prefs())
    second = cluster_by_day(WEST + EAST, 2, prefs())
    assert {d: [p.id for p in s] for d, s in first.items()} == {
        d: [p.id for p in s] for d, s in second.items()
    }


def test_real_dataset_clusters_into_coherent_districts(tokyo_pois):
    days = cluster_by_day(tokyo_pois, 5, prefs(days=5, daily_intensity_cap=10))

    assert len(days) == 5
    assert all(len(stops) > 0 for stops in days.values())
    # Each day should be dominated by a small number of districts, not
    # scattered across the whole city.
    for stops in days.values():
        assert len({poi.district for poi in stops}) <= 3


def test_dominant_district_labels_a_day():
    pois = [
        make_poi("a", 35.6, 139.7, district="Ginza"),
        make_poi("b", 35.6, 139.7, district="Ginza"),
        make_poi("c", 35.6, 139.7, district="Ueno"),
    ]
    assert dominant_district(pois) == "Ginza / Ueno"
    assert dominant_district([]) == "Unassigned"
