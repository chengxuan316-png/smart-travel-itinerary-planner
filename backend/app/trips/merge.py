"""Merging two people's edits to one trip, and saying what changed.

A shared trip is one `ItineraryRequest` with a version number. When someone
saves an edit made on an older version, the server does not refuse it: it
three-way merges their plan with the current one, using the version they
started from as the base.

Merging is per field, and per item for the trip's lists (a booking, a stay,
a day's hours, a companion are each one item, keyed by what they are about).
For each one:

* both sides agree, or only one side changed it  -> take the change;
* both changed it, differently                    -> a real conflict.

A real conflict keeps the version already saved (the other person got there
first) and is reported to whoever saved second, so nothing is lost silently
and nobody's earlier save is overwritten. Edits to different things, which
is nearly all of them, merge cleanly.

Pure functions over plain dicts (`ItineraryRequest.model_dump()`).
"""

from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from app.models.hours import format_minutes

Plan = Dict[str, Any]

#: Fields holding one value each.
SCALARS = ("text", "days", "city", "travel_mode", "hotel", "meals", "route_days", "start_date", "rainy_days")
#: Fields that are sets of poi ids.
ID_SETS = ("added", "removed")
#: Lists of items, each keyed by what it is about.
KEYED: Dict[str, Callable[[dict], Any]] = {
    "bookings": lambda item: item["poi_id"],
    "day_assignments": lambda item: item["poi_id"],
    "day_hours": lambda item: item["day_index"],
    "day_edits": lambda item: item["day_index"],
    "companions": lambda item: item["name"].strip().lower(),
    "extra_places": lambda item: item["poi_id"],
}


def three_way(base: Plan, mine: Plan, theirs: Plan) -> Tuple[Plan, List[Tuple[str, Any]]]:
    """Merge `mine` (made on `base`) into `theirs` (the current version).

    Returns the merged plan and the conflicts as (field, key) pairs: the
    things both sides changed differently, where `theirs` was kept.
    """
    merged: Plan = dict(theirs)
    conflicts: List[Tuple[str, Any]] = []

    for field in SCALARS:
        value, clash = _pick(base.get(field), mine.get(field), theirs.get(field))
        merged[field] = value
        if clash:
            conflicts.append((field, None))

    # The trip-wide settings, one sub-field at a time: one person changing
    # the pace and another the budget is not a conflict.
    b, m, t = (p.get("overrides") or {} for p in (base, mine, theirs))
    overrides = dict(t)
    for key in set(b) | set(m) | set(t):
        value, clash = _pick(b.get(key), m.get(key), t.get(key))
        overrides[key] = value
        if clash:
            conflicts.append(("overrides", key))
    merged["overrides"] = overrides if any(v is not None for v in overrides.values()) else theirs.get("overrides")

    for field in ID_SETS:
        b, m, t = (list(p.get(field) or []) for p in (base, mine, theirs))
        gained = [x for x in m if x not in b]
        dropped = {x for x in b if x not in m}
        merged[field] = [x for x in dict.fromkeys([*t, *gained]) if x not in dropped]

    for field, key_of in KEYED.items():
        items, clashes = _merge_keyed(
            base.get(field) or [], mine.get(field) or [], theirs.get(field) or [], key_of
        )
        merged[field] = items
        conflicts.extend((field, key) for key in clashes)

    b, m, t = (dict(p.get("stay_minutes") or {}) for p in (base, mine, theirs))
    stays: Dict[str, int] = {}
    for key in dict.fromkeys([*t, *m, *b]):
        value, clash = _pick(b.get(key), m.get(key), t.get(key))
        if value is not None:
            stays[key] = value
        if clash:
            conflicts.append(("stay_minutes", key))
    merged["stay_minutes"] = stays

    return merged, conflicts


def _pick(base: Any, mine: Any, theirs: Any) -> Tuple[Any, bool]:
    """The three-way rule for one value. True when both changed it differently."""
    if mine == theirs or mine == base:
        return theirs, False
    if theirs == base:
        return mine, False
    return theirs, True


def _merge_keyed(base, mine, theirs, key_of) -> Tuple[List[dict], List[Any]]:
    b = {key_of(item): item for item in base}
    m = {key_of(item): item for item in mine}
    t = {key_of(item): item for item in theirs}
    out: List[dict] = []
    clashes: List[Any] = []
    # The current order first, then what this side added.
    for key in dict.fromkeys([*t, *m, *b]):
        value, clash = _pick(b.get(key), m.get(key), t.get(key))
        if value is not None:
            out.append(value)
        if clash:
            clashes.append(key)
    return out, clashes


# ---------------------------------------------------------------- saying what changed


def describe(before: Optional[Plan], after: Plan, names: Mapping[str, str]) -> List[str]:
    """What an edit did, in a few plain phrases ("booked Shibuya Sky for day 2 at 15:00")."""
    if before is None:
        return ["created the trip"]
    name = lambda poi_id: names.get(poi_id) or _pretty(poi_id)  # noqa: E731
    out: List[str] = []

    if before.get("start_date") != after.get("start_date"):
        out.append("changed the start date")
    if before.get("rainy_days", []) != after.get("rainy_days", []):
        out.append("changed the rainy days")
    if before.get("city") != after.get("city"):
        out.append(f"moved the trip to {after.get('city')}")
    if before.get("days") != after.get("days"):
        out.append(f"made it {after.get('days')} days")
    if before.get("travel_mode") != after.get("travel_mode"):
        out.append(f"switched to {after.get('travel_mode')}")

    for poi in _gained(before, after, "added"):
        out.append(f"added {name(poi)}")
    for poi in _gained(before, after, "removed"):
        out.append(f"took out {name(poi)}")
    for poi in _gained(after, before, "removed"):
        out.append(f"put back {name(poi)}")

    for key, old, new in _keyed_changes(before, after, "bookings"):
        if new is None:
            out.append(f"cancelled the booking at {name(key)}")
        else:
            out.append(f"booked {name(key)} for day {new['day_index']} at {format_minutes(new['minute'])}")
    for key, old, new in _keyed_changes(before, after, "day_assignments"):
        out.append(f"let {name(key)} go on any day" if new is None else f"put {name(key)} on day {new['day_index']}")
    for key, old, new in _keyed_changes(before, after, "day_hours"):
        out.append(
            f"reset day {key}'s hours" if new is None
            else f"set day {key} to {format_minutes(new['start_minute'])}–{format_minutes(new['end_minute'])}"
        )
    for key, old, new in _keyed_changes(before, after, "day_edits"):
        out.append(f"rearranged day {key}")
    for key, old, new in _keyed_changes(before, after, "companions"):
        if old is None:
            out.append(f"added {new['name']} to the group")
        elif new is None:
            out.append(f"took {old['name']} out of the group")
        else:
            out.append(f"updated what {new['name']} wants")

    b_stays, a_stays = before.get("stay_minutes") or {}, after.get("stay_minutes") or {}
    for key in dict.fromkeys([*b_stays, *a_stays]):
        if b_stays.get(key) != a_stays.get(key):
            out.append(
                f"set the stay at {name(key)} to {a_stays[key]} min" if key in a_stays
                else f"reset the stay at {name(key)}"
            )

    bo, ao = before.get("overrides") or {}, after.get("overrides") or {}
    if bo.get("daily_intensity_cap") != ao.get("daily_intensity_cap") and ao.get("daily_intensity_cap"):
        out.append(f"changed the pace to {ao['daily_intensity_cap']} stops a day")
    if bo.get("budget_tier") != ao.get("budget_tier") and ao.get("budget_tier"):
        out.append(f"changed the budget to {ao['budget_tier']}")
    if (bo.get("day_start_minute"), bo.get("day_end_minute")) != (ao.get("day_start_minute"), ao.get("day_end_minute")):
        if ao.get("day_start_minute") is not None and ao.get("day_end_minute") is not None:
            out.append(
                f"set the days to {format_minutes(ao['day_start_minute'])}–{format_minutes(ao['day_end_minute'])}"
            )
    if (bo.get("tag_weights") or {}) != (ao.get("tag_weights") or {}):
        out.append("changed the interests")

    if before.get("hotel") != after.get("hotel"):
        hotel = after.get("hotel")
        out.append(f"set the hotel to {hotel['name']}" if hotel else "removed the hotel")
    if before.get("meals") != after.get("meals"):
        out.append("changed the meal times")
    if before.get("route_days") != after.get("route_days"):
        out.append("changed the one-day routes")
    return out


def describe_conflict(
    field: str,
    key: Any,
    names: Mapping[str, str],
    kept: Optional[Plan] = None,
    whose: str = "your change",
) -> str:
    """One conflict, for the side whose change gave way, with what was kept.

    `kept` is the plan that was saved; `whose` names the change that lost
    ("your change", "the assistant's change").
    """
    name = names.get(key) if isinstance(key, str) else None
    thing = {
        "bookings": f"the booking at {name or _pretty(str(key))}",
        "day_assignments": f"which day {name or _pretty(str(key))} is on",
        "day_hours": f"day {key}'s hours",
        "day_edits": f"the order of day {key}",
        "companions": f"what {key} wants",
        "stay_minutes": f"the stay at {name or _pretty(str(key))}",
        "overrides": {
            "daily_intensity_cap": "the pace",
            "budget_tier": "the budget",
            "day_start_minute": "when the days start",
            "day_end_minute": "when the days end",
            "tag_weights": "the interests",
        }.get(str(key), "the trip's settings"),
    }.get(field) or {
        "days": "the number of days",
        "city": "the city",
        "hotel": "the hotel",
        "meals": "the meal times",
        "travel_mode": "how you get around",
        "route_days": "the one-day routes",
        "text": "the trip description",
    }.get(field, field)
    said = f"{thing[0].upper()}{thing[1:]} changed meanwhile, so {whose} to it was not applied."
    value = _kept_value(field, key, kept) if kept is not None else None
    return f"{said} It stays {value}." if value else said


def _kept_value(field: str, key: Any, plan: Plan) -> Optional[str]:
    """What the saved plan holds for the thing in conflict, in words."""
    if field in KEYED:
        item = next((i for i in plan.get(field) or [] if KEYED[field](i) == key), None)
        if field == "bookings":
            return f"booked for day {item['day_index']} at {format_minutes(item['minute'])}" if item else "unbooked"
        if field == "day_assignments":
            return f"on day {item['day_index']}" if item else "free to go on any day"
        if field == "day_hours":
            return (
                f"at {format_minutes(item['start_minute'])}–{format_minutes(item['end_minute'])}"
                if item else "at the trip's hours"
            )
        return None
    if field == "stay_minutes":
        minutes = (plan.get("stay_minutes") or {}).get(key)
        return f"at {minutes} min" if minutes else "at the planner's own length"
    if field == "overrides":
        value = (plan.get("overrides") or {}).get(key)
        if value is None:
            return None
        if key in ("day_start_minute", "day_end_minute"):
            return f"at {format_minutes(value)}"
        if key == "daily_intensity_cap":
            return f"at {value} stops a day"
        if key == "budget_tier":
            return f"at {value}"
        return None
    if field == "days":
        return f"at {plan.get('days')} days"
    return None


def _gained(before: Plan, after: Plan, field: str) -> List[str]:
    old = set(before.get(field) or [])
    return [x for x in after.get(field) or [] if x not in old]


def _keyed_changes(before: Plan, after: Plan, field: str):
    key_of = KEYED[field]
    b = {key_of(item): item for item in before.get(field) or []}
    a = {key_of(item): item for item in after.get(field) or []}
    for key in dict.fromkeys([*b, *a]):
        if b.get(key) != a.get(key):
            yield key, b.get(key), a.get(key)


def _pretty(poi_id: str) -> str:
    return poi_id.replace("-", " ").title()


def names_from(plans: Sequence[Plan]) -> Dict[str, str]:
    """Place names the plans themselves carry (places found by search)."""
    return {
        place["poi_id"]: place["name"]
        for plan in plans
        for place in plan.get("extra_places") or []
    }
