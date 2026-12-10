from app.candidates.filter import (
    MUST_VISIT_BONUS,
    filter_pois,
    is_must_visit,
    score_poi,
    within_budget,
)
from app.models.preferences import Preferences
from tests.conftest import make_poi


def prefs(**overrides) -> Preferences:
    base = {"city": "Tokyo", "days": 3, "daily_intensity_cap": 4}
    base.update(overrides)
    return Preferences(**base)


CAFE = make_poi("corner-cafe", 35.66, 139.70, category="cafe", tags=["cafe", "quiet"])
CLUB = make_poi("loud-club", 35.69, 139.70, category="nightlife", price_tier="high")
MUSEUM = make_poi("city-museum", 35.71, 139.77, category="museum", price_tier="medium")


def test_budget_excludes_more_expensive_pois():
    assert within_budget(CAFE, "free")
    assert not within_budget(MUSEUM, "low")
    assert within_budget(MUSEUM, "medium")
    assert within_budget(CLUB, "high")


def test_exclusions_match_category_and_tags():
    result = filter_pois([CAFE, CLUB, MUSEUM], prefs(exclude=["nightlife"]))
    assert CLUB not in result
    assert CAFE in result and MUSEUM in result


def test_budget_filters_the_candidate_set():
    result = filter_pois([CAFE, CLUB, MUSEUM], prefs(budget_tier="low"))
    assert result == [CAFE]


def test_tag_weights_rank_matches_first():
    result = filter_pois([CLUB, MUSEUM, CAFE], prefs(tag_weights={"cafe": 2.0}))
    assert result[0] == CAFE


def test_must_visit_survives_budget_and_exclusion():
    preferences = prefs(
        budget_tier="free", exclude=["nightlife"], must_visit=["loud-club"]
    )
    result = filter_pois([CAFE, CLUB, MUSEUM], preferences)

    assert CLUB in result
    assert is_must_visit(CLUB, preferences)
    assert score_poi(CLUB, preferences) >= MUST_VISIT_BONUS
    assert result[0] == CLUB  # ranked above everything else


def test_named_poi_does_not_pull_in_its_whole_district():
    shibuya_a = make_poi("shibuya-crossing", 35.659, 139.700, district="Shibuya")
    shibuya_b = make_poi("shibuya-sky", 35.658, 139.701, district="Shibuya")
    preferences = prefs(must_visit=["shibuya crossing"])

    assert is_must_visit(shibuya_a, preferences)
    assert not is_must_visit(shibuya_b, preferences)


def test_filtering_is_pure_and_deterministic():
    pois = [CLUB, MUSEUM, CAFE]
    preferences = prefs(tag_weights={"cafe": 2.0})

    first = filter_pois(pois, preferences)
    second = filter_pois(pois, preferences)

    assert first == second
    assert pois == [CLUB, MUSEUM, CAFE]  # input untouched


def test_real_dataset_narrows_on_a_budget(tokyo_pois):
    result = filter_pois(tokyo_pois, prefs(budget_tier="free"))
    assert 0 < len(result) < len(tokyo_pois)
    assert all(poi.price_tier == "free" for poi in result)


def test_plural_exclusions_match_singular_terms(tokyo_pois):
    """"No museums" used to exclude nothing: "museums" is not in "museum"."""
    preferences = prefs(exclude=["museums"], budget_tier="high")
    excluded = sorted(p.id for p in tokyo_pois if p not in filter_pois(tokyo_pois, preferences))
    assert excluded == ["mori-art-museum", "tokyo-national-museum"]


def test_plural_reaches_a_longer_word_it_starts():
    shop = make_poi("mall", 35.6, 139.7, category="shopping")
    assert shop not in filter_pois([shop], prefs(exclude=["shops"]))


def test_a_singular_inside_another_word_does_not_match():
    """"bars" must not exclude Akihabara just because it contains "bar"."""
    akiba = make_poi("electric-town", 35.69, 139.77, district="Akihabara")
    assert akiba in filter_pois([akiba], prefs(exclude=["bars"]))


def test_words_ending_in_ss_are_left_alone():
    glass = make_poi("glass-museum", 35.6, 139.7, name="Glass Museum")
    assert not is_must_visit(make_poi("gla", 35.6, 139.7), prefs(must_visit=["glass"]))
    assert is_must_visit(glass, prefs(must_visit=["glass"]))


def test_equal_matches_rank_by_review_count():
    # With no interests every place scores 0; the default trip should then
    # lead with the city's best-known places, as the explore page does.
    from app.candidates.filter import filter_pois
    from app.models.preferences import Preferences
    from tests.conftest import make_poi

    pois = [
        make_poi("quiet", 35.0, 139.0, rating_count=40),
        make_poi("famous", 35.0, 139.0, rating_count=90_000),
        make_poi("unrated", 35.0, 139.0),
        make_poi("known", 35.0, 139.0, rating_count=5_000),
    ]
    prefs = Preferences(city="Tokyo", days=1, daily_intensity_cap=4)

    assert [p.id for p in filter_pois(pois, prefs)] == ["famous", "known", "quiet", "unrated"]


def test_interest_still_beats_reviews():
    from app.candidates.filter import filter_pois
    from app.models.preferences import Preferences
    from tests.conftest import make_poi

    pois = [
        make_poi("famous-tower", 35.0, 139.0, rating_count=90_000),
        make_poi("small-cafe", 35.0, 139.0, category="cafe", tags=["cafe"], rating_count=200),
    ]
    prefs = Preferences(city="Tokyo", days=1, daily_intensity_cap=4, tag_weights={"cafe": 2.0})

    assert [p.id for p in filter_pois(pois, prefs)] == ["small-cafe", "famous-tower"]
