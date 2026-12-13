"""The calendar interpreter: every rule comes from tokyo.json, none from code."""
from datetime import date, datetime
from unittest.mock import patch

import pytest

from app import venue_rules as v


@pytest.fixture(autouse=True)
def today():
    with patch('app.venue_rules.datetime') as clock:
        clock.now.return_value = datetime(2026, 12, 13, 12)
        yield


def status(place, day):
    return v.calendar(place, date.fromisoformat(day))


def test_every_passage_and_venue_is_reviewed_and_sourced():
    assert len(v.DOCS) >= 100
    for row in list(v.DOCS.values()) + list(v.VENUES.values()):
        assert row['source'].startswith('https://') and row['checked'] <= row['expires']
    for doc in v.DOCS.values():
        assert doc['place'] is None or doc['place'] in v.VENUES
        assert all(p in v.VENUES for p in doc.get('related', []))
    for venue in v.VENUES.values():
        assert venue['audience'] and venue['walking'] in ('low', 'medium', 'high')


def test_weekend_and_holiday_hours():
    assert status('tokyo-skytree', '2026-12-14')[1] == '10:00-22:00'   # Monday
    assert status('tokyo-skytree', '2026-12-19')[1] == '09:00-22:00'   # Saturday
    assert status('tokyo-skytree', '2027-01-11')[1] == '09:00-22:00'   # Coming of Age Day


def test_late_opening_on_the_eve_of_a_holiday():
    assert status('tokyo-national-museum', '2027-01-10')[1] == '09:30-20:00'   # Sunday before a holiday
    assert status('tokyo-national-museum', '2026-12-20')[1] == '09:30-17:00'   # ordinary Sunday


def test_weekly_closure_moves_only_when_the_source_says_so():
    # Edo-Tokyo Museum: "if a closing falls on a holiday, it opens and closes the next day"
    assert status('edo-tokyo-museum', '2027-01-11')[0] == 'regular'
    assert status('edo-tokyo-museum', '2027-01-12')[0] == 'closed'
    # The science museum's source names Mondays without the rule: a holiday Monday stays closed.
    assert status('national-museum-nature-science', '2027-02-01')[0] == 'closed'


def test_market_closed_on_holidays_and_its_weekly_days():
    assert status('tsukiji-outer-market', '2026-12-16')[0] == 'closed'   # Wednesday
    assert status('tsukiji-outer-market', '2026-12-20')[0] == 'closed'   # Sunday
    assert status('tsukiji-outer-market', '2027-01-11')[0] == 'closed'   # holiday
    assert status('tsukiji-outer-market', '2026-12-17') == ('regular', '09:00-13:00', 0)


def test_season_wraps_over_the_new_year():
    assert status('shinjuku-gyoen', '2027-01-07')[1] == '09:00-16:30'
    assert status('senso-ji', '2027-01-07')[1] == '06:30-17:00'


def test_a_closure_notice_beats_regular_hours():
    assert status('miraikan', '2027-01-07')[0] == 'closed'
    assert status('shibuya-sky', '2027-01-01')[0] == 'closed'


def test_venues_without_reviewed_hours_are_unknown_not_open():
    assert status('kabuki-za', '2026-12-17') == ('unknown', None, 0)
    assert status('not-a-venue', '2026-12-17') == ('unknown', None, 0)
    assert status('tokyo-skytree', '2028-01-05') == ('unknown', None, 0)   # past the holiday table


def test_prices_pick_the_tier_for_the_date_or_say_they_are_an_upper_bound():
    assert v.price('mori-art-museum', visit=date(2026, 12, 15)) == (2800, False)   # Tuesday
    assert v.price('mori-art-museum', visit=date(2026, 12, 19)) == (3000, False)   # Saturday
    assert v.price('mori-art-museum', visit=date(2027, 1, 11)) == (3000, False)    # holiday
    assert v.price('mori-art-museum') == (3000, True)
    assert v.price('tokyo-tower') == (1500, False)
    assert v.price('kabuki-za') == (None, False)


def test_rain_candidates_are_reviewed_indoor_venues():
    assert {'tokyo-national-museum', 'tokyo-skytree', 'tokyo-tower'} <= v.ROOMS
    assert 'shibuya-sky' not in v.ROOMS and 'ueno-zoo' not in v.ROOMS
