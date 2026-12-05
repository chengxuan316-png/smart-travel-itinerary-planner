from app.nlu.mock_parser import DEFAULT_DAYS, parse_preferences

EXAMPLE = "Tokyo, 5 days, medium budget, relaxed, minimal walking, lots of cafes"


def test_parses_the_reference_request():
    prefs = parse_preferences(EXAMPLE, days=5)

    assert prefs.city == "Tokyo"
    assert prefs.days == 5
    assert prefs.budget_tier == "medium"
    assert "cafe" in prefs.tag_weights
    # "relaxed" caps the day at 4 stops; "minimal walking" trims one more.
    assert prefs.daily_intensity_cap == 3


def test_explicit_days_wins_over_text():
    prefs = parse_preferences("Tokyo, 5 days", days=3)
    assert prefs.days == 3


def test_days_falls_back_to_text_then_default():
    assert parse_preferences("Tokyo for 7 days").days == 7
    assert parse_preferences("Tokyo trip").days == DEFAULT_DAYS


def test_pacing_language_sets_intensity_cap():
    assert parse_preferences("Tokyo, relaxed pace").daily_intensity_cap == 4
    assert parse_preferences("Tokyo, packed schedule").daily_intensity_cap == 7
    assert parse_preferences("Tokyo trip").daily_intensity_cap == 4


def test_low_mobility_phrasing_trims_one_stop():
    assert parse_preferences("Tokyo, relaxed, minimal walking").daily_intensity_cap == 3
    assert parse_preferences("Tokyo, packed, minimal walking").daily_intensity_cap == 6


def test_budget_phrases_map_to_tiers():
    assert parse_preferences("Tokyo, medium budget").budget_tier == "medium"
    assert parse_preferences("Tokyo on a cheap trip").budget_tier == "low"
    assert parse_preferences("Tokyo, luxury hotels").budget_tier == "high"
    assert parse_preferences("Tokyo trip").budget_tier == "medium"


def test_interest_words_become_tag_weights():
    prefs = parse_preferences("Tokyo, lots of temples and museums, some parks")
    assert prefs.tag_weights["shrine_temple"] > 0
    assert prefs.tag_weights["museum"] > 0
    assert prefs.tag_weights["park"] > 0
    assert "nightlife" not in prefs.tag_weights


def test_must_visit_and_exclude_lists():
    prefs = parse_preferences(
        "Tokyo, must visit Senso-ji, Shibuya Crossing. Exclude nightlife, shopping"
    )
    assert prefs.must_visit == ["senso-ji", "shibuya crossing"]
    assert prefs.exclude == ["nightlife", "shopping"]


def test_mobility_phrasing_is_not_read_as_an_exclusion():
    prefs = parse_preferences("Tokyo, avoid walking too much")
    assert prefs.exclude == []


def test_day_window_defaults_to_nine_to_seven():
    prefs = parse_preferences("Tokyo trip")
    assert prefs.day_start_minute == 9 * 60
    assert prefs.day_end_minute == 19 * 60
    assert prefs.day_length_minutes == 10 * 60


def test_late_start_phrasing_shifts_the_morning():
    assert parse_preferences("Tokyo, late starts").day_start_minute == 11 * 60
    assert parse_preferences("Tokyo, we like to sleep in").day_start_minute == 11 * 60
    # The end of the day is untouched.
    assert parse_preferences("Tokyo, late starts").day_end_minute == 19 * 60


def test_early_start_phrasing_shifts_the_morning():
    assert parse_preferences("Tokyo, early start").day_start_minute == 7 * 60
    assert parse_preferences("Tokyo, I'm an early riser").day_start_minute == 7 * 60


def test_evening_phrasing_extends_the_day():
    assert parse_preferences("Tokyo, we want nightlife").day_end_minute == 23 * 60
    assert parse_preferences("Tokyo, early nights please").day_end_minute == 17 * 60


def test_an_explicit_day_end_beats_an_interest_word():
    # "nightlife" names an interest and also hints at a late day; "early
    # nights" is a direct statement about when the day ends, so it wins.
    prefs = parse_preferences("Tokyo, nightlife and bars, early nights")
    assert prefs.day_end_minute == 17 * 60
    assert "nightlife" in prefs.tag_weights


def test_explicit_clock_times_win():
    prefs = parse_preferences("Tokyo, start at 10:30, until 8pm")
    assert prefs.day_start_minute == 10 * 60 + 30
    assert prefs.day_end_minute == 20 * 60


def test_explicit_time_overrides_a_phrase():
    # "late starts" says 11:00, the explicit time says otherwise.
    prefs = parse_preferences("Tokyo, late starts, but start at 08:00")
    assert prefs.day_start_minute == 8 * 60


def test_an_inverted_day_falls_back_to_the_default():
    # A day that ends before it begins is a parse failure, not a request.
    prefs = parse_preferences("Tokyo, start at 20:00, until 9am")
    assert prefs.day_start_minute == 9 * 60
    assert prefs.day_end_minute == 19 * 60


def test_empty_text_still_produces_usable_defaults():
    prefs = parse_preferences("", days=4)
    assert prefs.city == "Tokyo"
    assert prefs.days == 4
    assert prefs.daily_intensity_cap > 0
    assert prefs.tag_weights == {}


def test_other_cities_are_recognised_not_read_as_tokyo():
    assert parse_preferences("Paris, 3 days, museums").city == "Paris"
    assert parse_preferences("3 days in New York").city == "New York"
    assert parse_preferences("Kyoto then Osaka").city == "Kyoto"
    assert parse_preferences("no city named here").city == "Tokyo"
