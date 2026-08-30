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


def test_empty_text_still_produces_usable_defaults():
    prefs = parse_preferences("", days=4)
    assert prefs.city == "Tokyo"
    assert prefs.days == 4
    assert prefs.daily_intensity_cap > 0
    assert prefs.tag_weights == {}
