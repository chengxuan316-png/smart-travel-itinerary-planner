"""Shared trips: keys, versions, merging concurrent edits, catching up."""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.trips import merge, service, store


def plan(**fields):
    base = {"days": 2, "city": "Tokyo", "text": "", "overrides": {"daily_intensity_cap": 4}}
    base.update(fields)
    return base


# ---------------------------------------------------------------- merging, alone


def full(**fields):
    """A plan dict with every field the merge looks at."""
    from app.api.schemas import ItineraryRequest

    return ItineraryRequest(**plan(**fields)).model_dump(mode="json")


def test_edits_to_different_things_both_land():
    base = full()
    mine = full(bookings=[{"poi_id": "tokyo-skytree", "day_index": 2, "minute": 900}])
    theirs = full(added=["senso-ji"], overrides={"daily_intensity_cap": 4, "budget_tier": "low"})

    merged, conflicts = merge.three_way(base, mine, theirs)

    assert conflicts == []
    assert merged["added"] == ["senso-ji"]
    assert merged["bookings"][0]["poi_id"] == "tokyo-skytree"
    assert merged["overrides"]["budget_tier"] == "low"


def test_the_same_thing_changed_two_ways_keeps_the_earlier_save():
    base = full()
    mine = full(day_hours=[{"day_index": 1, "start_minute": 600, "end_minute": 1080}])
    theirs = full(day_hours=[{"day_index": 1, "start_minute": 480, "end_minute": 1200}])

    merged, conflicts = merge.three_way(base, mine, theirs)

    assert merged["day_hours"] == theirs["day_hours"]
    assert conflicts == [("day_hours", 1)]


def test_settings_merge_field_by_field():
    base = full(overrides={"daily_intensity_cap": 4, "budget_tier": "medium"})
    mine = full(overrides={"daily_intensity_cap": 3, "budget_tier": "medium"})
    theirs = full(overrides={"daily_intensity_cap": 4, "budget_tier": "high"})

    merged, conflicts = merge.three_way(base, mine, theirs)

    assert (merged["overrides"]["daily_intensity_cap"], merged["overrides"]["budget_tier"]) == (3, "high")
    assert conflicts == []


def test_removals_and_additions_of_places_combine():
    base = full(added=["a", "b"])
    mine = full(added=["a"], removed=["c"])      # dropped b, removed c
    theirs = full(added=["a", "b", "d"])          # added d

    merged, _ = merge.three_way(base, mine, theirs)

    assert merged["added"] == ["a", "d"]
    assert merged["removed"] == ["c"]


def test_companions_merge_per_person():
    ann = {"name": "Ann", "interests": ["cafe"], "stops_per_day": None, "must_visit": [], "avoid": []}
    base = full(companions=[ann])
    mine = full(companions=[{**ann, "stops_per_day": 3}])
    theirs = full(companions=[ann, {**ann, "name": "Bo"}])

    merged, conflicts = merge.three_way(base, mine, theirs)

    assert [(c["name"], c["stops_per_day"]) for c in merged["companions"]] == [("Ann", 3), ("Bo", None)]
    assert conflicts == []


def test_changes_are_described_in_plain_words():
    before = full()
    after = full(
        added=["senso-ji"],
        bookings=[{"poi_id": "tokyo-skytree", "day_index": 2, "minute": 900}],
        day_assignments=[{"poi_id": "shibuya-sky", "day_index": 1}],
    )

    said = merge.describe(before, after, {"senso-ji": "Senso-ji Temple", "tokyo-skytree": "Tokyo Skytree"})

    assert "added Senso-ji Temple" in said
    assert "booked Tokyo Skytree for day 2 at 15:00" in said
    assert "put Shibuya Sky on day 1" in said  # no name known: the id, prettified


# ---------------------------------------------------------------- through HTTP


@pytest.fixture
def client():
    return TestClient(app)


def create(client, **fields):
    response = client.post("/api/trips", json={"plan": plan(**fields), "author": "Sean"})
    assert response.status_code == 201
    return response.json()


def put(client, trip, key, base_version, author, **fields):
    return client.put(
        f"/api/trips/{trip['trip_id']}",
        headers={"X-Trip-Key": key},
        json={"plan": plan(**fields), "base_version": base_version, "author": author},
    )


def test_keys_decide_who_may_edit(client):
    trip = create(client)
    url = f"/api/trips/{trip['trip_id']}"

    as_editor = client.get(url, headers={"X-Trip-Key": trip["edit_key"]}).json()
    as_viewer = client.get(url, headers={"X-Trip-Key": trip["view_key"]}).json()
    assert (as_editor["role"], as_editor["view_key"]) == ("edit", trip["view_key"])  # editors can share a view link
    assert (as_viewer["role"], as_viewer["view_key"]) == ("view", None)  # viewers learn no keys
    assert client.get(url, headers={"X-Trip-Key": "guess"}).status_code == 404
    assert client.get("/api/trips/nope", headers={"X-Trip-Key": trip["edit_key"]}).status_code == 404
    assert put(client, trip, trip["view_key"], 1, "Ann", added=["senso-ji"]).status_code == 403


def test_a_save_on_the_latest_version_moves_it_on(client):
    trip = create(client)

    saved = put(client, trip, trip["edit_key"], 1, "Sean", added=["senso-ji"]).json()

    assert saved["version"] == 2 and saved["merged"] is False
    state = client.get(f"/api/trips/{trip['trip_id']}?since=1", headers={"X-Trip-Key": trip["view_key"]}).json()
    assert state["plan"]["added"] == ["senso-ji"]
    assert state["changes"] == [{"version": 2, "author": "Sean", "changes": ["added Senso-ji Temple"]}]


def test_two_people_editing_the_same_version_are_both_kept(client):
    # Ann and Bo both opened version 1. Ann saves first; Bo saves on top of v1.
    trip = create(client)
    key = trip["edit_key"]
    assert put(client, trip, key, 1, "Ann", added=["senso-ji"]).json()["version"] == 2

    bo = put(client, trip, key, 1, "Bo", bookings=[{"poi_id": "tokyo-skytree", "day_index": 2, "minute": 900}])

    saved = bo.json()
    assert bo.status_code == 200
    assert saved["version"] == 3 and saved["merged"] is True
    assert saved["plan"]["added"] == ["senso-ji"]  # Ann's
    assert saved["plan"]["bookings"][0]["poi_id"] == "tokyo-skytree"
    assert saved["theirs"] == [{"version": 2, "author": "Ann", "changes": ["added Senso-ji Temple"]}]
    assert saved["conflicts"] == []


def test_a_real_conflict_is_reported_not_overwritten(client):
    trip = create(client)
    key = trip["edit_key"]
    put(client, trip, key, 1, "Ann", day_hours=[{"day_index": 1, "start_minute": 480, "end_minute": 1200}])

    bo = put(client, trip, key, 1, "Bo", day_hours=[{"day_index": 1, "start_minute": 660, "end_minute": 1080}])

    saved = bo.json()
    assert saved["plan"]["day_hours"][0]["start_minute"] == 480  # Ann saved first
    assert saved["conflicts"] == [
        "Day 1's hours changed meanwhile, so your change to it was not applied. It stays at 08:00–20:00."
    ]
    assert saved["version"] == 2  # Bo's save changed nothing else, so no new version


def test_a_lost_race_is_retried_with_a_fresh_merge(client, monkeypatch):
    trip = create(client)
    real = store.save_if_current
    calls = {"n": 0}

    def racy(trip_id, expected, plan_, author, changes):
        calls["n"] += 1
        if calls["n"] == 1:
            # Another save lands between this one's read and its write.
            ann = {**store.version(trip_id, expected).plan, "added": ["meiji-shrine"]}
            real(trip_id, expected, ann, "Ann", ["added Meiji Shrine"])
            return None
        return real(trip_id, expected, plan_, author, changes)

    monkeypatch.setattr(store, "save_if_current", racy)

    saved = put(client, trip, trip["edit_key"], 1, "Bo", removed=["senso-ji"]).json()

    assert saved["version"] == 3
    assert saved["plan"]["added"] == ["meiji-shrine"] and saved["plan"]["removed"] == ["senso-ji"]


def test_an_unknown_base_version_is_refused(client):
    trip = create(client)

    assert put(client, trip, trip["edit_key"], 7, "Bo", added=["x"]).status_code == 409


def test_concurrent_saves_from_threads_all_land(client):
    """The compare-and-set holds under real concurrency: no save is lost."""
    from concurrent.futures import ThreadPoolExecutor

    trip = create(client)
    places = ["senso-ji", "tokyo-skytree", "meiji-shrine", "shibuya-sky", "ueno-park", "yoyogi-park"]

    def save_one(poi):
        return put(client, trip, trip["edit_key"], 1, poi, added=[poi]).status_code

    with ThreadPoolExecutor(max_workers=6) as pool:
        codes = list(pool.map(save_one, places))

    assert codes == [200] * 6
    state = client.get(f"/api/trips/{trip['trip_id']}", headers={"X-Trip-Key": trip["edit_key"]}).json()
    assert sorted(state["plan"]["added"]) == sorted(places)
    assert state["version"] == 7



def test_a_booking_conflict_says_which_time_was_kept(client):
    trip = create(client)
    key = trip["edit_key"]
    put(client, trip, key, 1, "Ann", bookings=[{"poi_id": "tokyo-skytree", "day_index": 2, "minute": 600}])

    saved = put(client, trip, key, 1, "Bo", bookings=[{"poi_id": "tokyo-skytree", "day_index": 2, "minute": 900}]).json()

    assert saved["conflicts"] == [
        "The booking at Tokyo Skytree changed meanwhile, so your change to it was not applied. "
        "It stays booked for day 2 at 10:00."
    ]


def test_the_merge_endpoint_merges_an_assistant_reply_into_the_current_draft(client):
    base = plan()
    assistant = plan(days=3, bookings=[{"poi_id": "tokyo-skytree", "day_index": 2, "minute": 900}])
    draft = plan(added=["senso-ji"], bookings=[{"poi_id": "tokyo-skytree", "day_index": 2, "minute": 600}])

    merged = client.post("/api/plans/merge", json={
        "base": base, "mine": assistant, "theirs": draft, "whose": "the assistant's change",
    }).json()

    assert merged["plan"]["days"] == 3                       # the assistant's change landed
    assert merged["plan"]["added"] == ["senso-ji"]           # the teammate's place stayed
    assert merged["plan"]["bookings"][0]["minute"] == 600    # the earlier booking won
    assert merged["conflicts"] == [
        "The booking at Tokyo Skytree changed meanwhile, so the assistant's change to it was not applied. "
        "It stays booked for day 2 at 10:00."
    ]
