import pytest

from app.models.hours import (
    ALWAYS_OPEN,
    MINUTES_PER_DAY,
    OpeningWindow,
    format_minutes,
    parse_opening_hours,
    parse_time_minutes,
)


def test_parses_times_to_minutes_from_midnight():
    assert parse_time_minutes("00:00") == 0
    assert parse_time_minutes("09:30") == 570
    assert parse_time_minutes("23:59") == 1439
    # A venue closing at midnight has no valid datetime.time, which is why
    # the module works in minutes.
    assert parse_time_minutes("24:00") == MINUTES_PER_DAY


def test_rejects_impossible_times():
    for bad in ("25:00", "12:60", "9:5", "noon", "", "12"):
        with pytest.raises(ValueError):
            parse_time_minutes(bad)


def test_parses_a_normal_range():
    window = parse_opening_hours("09:00-17:00")
    assert window.opens_minute == 540
    assert window.closes_minute == 1020
    assert not window.always_open


def test_parses_always_open():
    assert parse_opening_hours("24/7") == ALWAYS_OPEN
    assert parse_opening_hours("24/7").always_open


def test_closing_at_midnight_is_the_end_of_the_day():
    window = parse_opening_hours("18:00-24:00")
    assert window.closes_minute == MINUTES_PER_DAY


def test_a_range_ending_before_it_starts_spans_midnight():
    # Otherwise this reads as an empty window and the venue is never open.
    window = parse_opening_hours("18:00-02:00")
    assert window.opens_minute == 1080
    assert window.closes_minute == 2 * 60 + MINUTES_PER_DAY
    assert window.closes_minute > window.opens_minute


def test_rejects_unreadable_hours():
    for bad in ("mornings", "9-5", "09:00 to 17:00", ""):
        with pytest.raises(ValueError):
            parse_opening_hours(bad)


def test_overlap_against_a_day_window():
    morning_only = parse_opening_hours("06:00-10:00")

    assert morning_only.overlaps(9 * 60, 19 * 60)
    assert not morning_only.overlaps(11 * 60, 19 * 60)
    # Touching at the boundary is not an overlap: arriving exactly at
    # closing time leaves no time to visit.
    assert not morning_only.overlaps(10 * 60, 19 * 60)


def test_clipping_to_a_day_window():
    window = parse_opening_hours("06:00-23:00").clipped_to(9 * 60, 19 * 60)
    assert window.opens_minute == 9 * 60
    assert window.closes_minute == 19 * 60


def test_formatting_is_readable_and_wraps():
    assert format_minutes(570) == "09:30"
    assert format_minutes(0) == "00:00"
    assert format_minutes(MINUTES_PER_DAY + 120) == "02:00"


def test_every_dataset_poi_has_readable_hours(tokyo_pois):
    for poi in tokyo_pois:
        window = poi.opening_window()
        assert isinstance(window, OpeningWindow)
        assert window.closes_minute > window.opens_minute, poi.id


def test_a_bad_opening_hours_string_fails_at_load():
    from app.models.poi import POI

    with pytest.raises(ValueError, match="opening hours"):
        POI.model_validate(
            {
                "id": "broken",
                "name": "Broken",
                "lat": 35.0,
                "lng": 139.0,
                "district": "X",
                "category": "landmark",
                "tags": [],
                "opening_hours": "sometimes",
                "avg_stay_minutes": 30,
                "price_tier": "free",
            }
        )
