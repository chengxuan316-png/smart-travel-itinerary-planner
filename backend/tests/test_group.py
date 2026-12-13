"""Planning for several travellers: blending preferences, and the tally."""

import pytest

from app.api.planning import solve_request
from app.api.schemas import Companion, ItineraryRequest, PreferenceOverrides
from app.candidates.group import PER_TRAVELLER_WEIGHT, YOU, Traveller, blend, fans_of
from tests.conftest import make_poi


def test_each_traveller_brings_the_same_total_weight():
    # Eight interests must not outvote one: each traveller is scaled to the same total.
    many = Traveller("Ann", {tag: 2.0 for tag in ["cafe", "art", "park", "food", "view", "market", "museum", "quiet"]})
    one = Traveller("Bo", {"shrine_temple": 2.0})

    weights = blend([many, one]).tag_weights

    assert weights["shrine_temple"] == pytest.approx(PER_TRAVELLER_WEIGHT / 2)
    assert sum(w for tag, w in weights.items() if tag != "shrine_temple") == pytest.approx(PER_TRAVELLER_WEIGHT / 2)


def test_shared_interests_add_up():
    weights = blend([Traveller("A", {"cafe": 2.0}), Traveller("B", {"cafe": 2.0, "park": 2.0})]).tag_weights

    assert weights["cafe"] > weights["park"]


def test_travellers_without_interests_do_not_dilute_the_others():
    weights = blend([Traveller(YOU, {}, is_you=True), Traveller("Bo", {"park": 2.0})]).tag_weights

    assert weights == {"park": PER_TRAVELLER_WEIGHT}


def test_the_group_goes_at_its_slowest_pace():
    group = blend([Traveller(YOU, stops_per_day=6, is_you=True), Traveller("Gran", stops_per_day=3)])

    assert group.stops_per_day == 3
    assert any("Gran's pace" in note for note in group.notes)


def test_a_must_see_outranks_someone_elses_rather_not():
    group = blend([Traveller("Ann", avoid=["senso-ji", "zoo"]), Traveller("Bo", must_visit=["senso-ji"])])

    assert group.must_visit == ["senso-ji"]
    assert group.avoid == ["zoo"]
    assert group.notes == ["Bo wants {senso-ji}, which Ann would rather skip. It stays in: a must-see wins."]


def test_a_stop_is_for_whoever_named_it_or_shares_its_interest():
    temple = make_poi("old-temple", 35.0, 139.0, category="shrine_temple", tags=["historic"])
    people = [Traveller("Ann", {"cafe": 2.0}), Traveller("Bo", {"shrine_temple": 2.0}),
              Traveller("Cy", must_visit=["old-temple"])]

    assert fans_of(temple, people) == ["Bo", "Cy"]


# ---------------------------------------------------------------- through the planner


def plan(**fields):
    fields.setdefault("days", 2)
    return solve_request(ItineraryRequest(city="Tokyo", **fields))


def stop_ids(response):
    return [s.poi_id for d in response.day_plans for s in d.stops]


def test_everyones_must_sees_are_planned_and_avoided_places_left_out():
    response = plan(
        overrides=PreferenceOverrides(daily_intensity_cap=4),
        companions=[
            Companion(name="Ann", must_visit=["tokyo-skytree"], avoid=["meiji-shrine"]),
            Companion(name="Bo", must_visit=["shibuya-sky"]),
        ],
    )

    ids = stop_ids(response)
    assert {"tokyo-skytree", "shibuya-sky"} <= set(ids)
    assert "meiji-shrine" not in ids
    ann = next(t for t in response.travellers if t.name == "Ann")
    assert ann.must_visit_placed == ann.must_visit_total == 1


def test_stops_say_whom_they_are_for_and_everyone_is_tallied():
    response = plan(
        overrides=PreferenceOverrides(tag_weights={"museum": 2.0}),
        companions=[Companion(name="Bo", interests=["shrine_temple"])],
    )

    assert [t.name for t in response.travellers] == ["You", "Bo"]
    stops = [s for d in response.day_plans for s in d.stops]
    assert any("Bo" in s.for_travellers for s in stops)
    assert any("You" in s.for_travellers for s in stops)
    for t in response.travellers:
        assert t.stops_for_them == sum(1 for s in stops if t.name in s.for_travellers)


def test_the_slowest_pace_caps_every_day():
    response = plan(
        overrides=PreferenceOverrides(daily_intensity_cap=6),
        companions=[Companion(name="Gran", stops_per_day=3)],
    )

    for day in response.day_plans:
        assert len([s for s in day.stops if not s.meal]) <= 3
    assert any("Gran's pace" in note for note in response.group_notes)


def test_a_conflict_note_names_the_place():
    response = plan(companions=[
        Companion(name="Ann", avoid=["senso-ji"]),
        Companion(name="Bo", must_visit=["senso-ji"]),
    ])

    assert "senso-ji" in stop_ids(response)
    assert any("Senso-ji Temple" in note and "{" not in note for note in response.group_notes)


def test_alone_nothing_changes():
    alone = plan()

    assert alone.travellers == [] and alone.group_notes == []
    assert all(s.for_travellers == [] for d in alone.day_plans for s in d.stops)


def test_a_walking_limit_leaves_out_long_walks_unless_someone_names_them():
    response = plan(
        days=4,
        overrides=PreferenceOverrides(daily_intensity_cap=6, tag_weights={"park": 2.0, "nature": 2.0}),
        companions=[Companion(name="Mum", walking="low"), Companion(name="Dad", must_visit=["shinjuku-gyoen"])],
    )

    ids = set(stop_ids(response))
    assert not ids & {"ueno-zoo", "yoyogi-park", "ueno-park", "hamarikyu-gardens"}
    assert "shinjuku-gyoen" in ids  # medium walking, but Dad asked for it
    assert any("a lot of walking for Mum" in note for note in response.group_notes)


def test_walking_limits_are_ordered_low_medium_high():
    from app.venue_rules import too_much_walking
    assert too_much_walking(None) == []
    assert "ueno-zoo" in too_much_walking("medium") and "ueno-park" not in too_much_walking("medium")
