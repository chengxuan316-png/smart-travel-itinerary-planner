"""Sharing a trip: create it, open it with a key, save edits, catch up.

Keys, not accounts. A trip has an edit key and a view key; whoever has the
link has that role. A wrong key answers "not found", the same as a trip
that does not exist, so a key cannot be probed for.
"""

import hmac
import sqlite3
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from app import telemetry
from app.api.schemas import ItineraryRequest
from app.places.provider import PlacesError, places_for_city
from app.trips import merge, store

EDIT = "edit"
VIEW = "view"
#: Rounds of read-merge-write before giving up: each lost round means another
#: save landed in between, which several times in a row is very unlikely.


class TripNotFound(Exception):
    """No such trip, or not with that key."""


class TripReadOnly(Exception):
    """A view key tried to save."""


class TripConflict(Exception):
    """The save could not be merged in (an unknown base version, or a race lost too often)."""


@dataclass
class Saved:
    version: int
    plan: dict
    #: True when the save was made on an older version and merged in.
    merged: bool = False
    #: The other edits that landed in between, as {version, author, changes}.
    theirs: List[dict] = field(default_factory=list)
    #: Things both sides changed; the earlier save was kept.
    conflicts: List[str] = field(default_factory=list)


def role(trip: store.Trip, key: str) -> str:
    if key and hmac.compare_digest(key, trip.edit_key):
        return EDIT
    if key and hmac.compare_digest(key, trip.view_key):
        return VIEW
    raise TripNotFound()


def open_trip(trip_id: str, key: str):
    trip = store.get(trip_id)
    if trip is None:
        raise TripNotFound()
    return trip, role(trip, key)


def create(plan: ItineraryRequest, author: str) -> store.Trip:
    return store.create(_dump(plan), author, merge.describe(None, _dump(plan), {}))


def save(trip_id: str, key: str, base_version: int, plan: ItineraryRequest, author: str) -> Saved:
    with telemetry.tracer.start_as_current_span("trip.save") as span:
        span.set_attribute("trip.base_version", base_version)
        saved = _save(trip_id, key, base_version, plan, author)
        span.set_attribute("trip.version", saved.version)
        span.set_attribute("trip.merged", saved.merged)
        span.set_attribute("merge.conflicts", len(saved.conflicts))
        return saved


def _save(trip_id: str, key: str, base_version: int, plan: ItineraryRequest, author: str) -> Saved:
    trip, who = open_trip(trip_id, key)
    if who != EDIT:
        raise TripReadOnly()
    mine = _dump(plan)

    # Read, merge and write under the write lock: savers queue instead of racing,
    # so an edit that merges cleanly is never turned away for losing a race.
    try:
        with store.write_lock():
            trip = store.get(trip_id)
            if base_version < 1 or base_version > trip.version:
                raise TripConflict(f"Version {base_version} is not a version of this trip.")
            current = store.version(trip_id, trip.version)
            names = _names(current.plan, mine)

            if base_version == trip.version:
                merged, clashes, theirs = mine, [], []
            else:
                base = store.version(trip_id, base_version)
                merged, clashes = merge.three_way(base.plan, mine, current.plan)
                theirs = [
                    {"version": v.version, "author": v.author, "changes": v.changes}
                    for v in store.since(trip_id, base_version)
                ]

            changes = merge.describe(current.plan, merged, names)
            conflicts = [merge.describe_conflict(f, k, names, kept=merged) for f, k in clashes]
            if not changes:
                # Nothing new (the same plan saved twice, or every change lost a conflict).
                return Saved(trip.version, current.plan, base_version != trip.version, theirs, conflicts)

            new_version = store.save_if_current(trip_id, trip.version, merged, author, changes)
            if new_version is not None:
                return Saved(new_version, merged, base_version != trip.version, theirs, conflicts)
            raise TripConflict("The trip changed while saving. Try again.")  # cannot happen under the lock
    except sqlite3.OperationalError as error:  # waited the whole connection timeout for the lock
        raise TripConflict("The trip is being edited too quickly to save. Try again.") from error


def changes_since(trip_id: str, key: str, version: int):
    trip, who = open_trip(trip_id, key)
    newer = store.since(trip_id, version)
    latest = store.version(trip_id, trip.version)
    return trip, who, newer, latest


def merge_plans(base: ItineraryRequest, mine: ItineraryRequest, theirs: ItineraryRequest, whose: str):
    """Three-way merge for the client: an assistant's reply, or a draft to rebase.

    The same merge the server applies to saves, so the page and the shared
    trip agree on what a merge means.
    """
    with telemetry.tracer.start_as_current_span("plan.merge") as span:
        span.set_attribute("merge.whose", whose)
        b, m, t = _dump(base), _dump(mine), _dump(theirs)
        merged, clashes = merge.three_way(b, m, t)
        span.set_attribute("merge.conflicts", len(clashes))
        names = _names(t, m)
        return merged, [merge.describe_conflict(f, k, names, kept=merged, whose=whose) for f, k in clashes]


def _dump(plan: ItineraryRequest) -> dict:
    return plan.model_dump(mode="json")


def _names(*plans: dict) -> Dict[str, str]:
    """Place names for describing changes: the plans' own, then the city's."""
    names: Dict[str, str] = {}
    city: Optional[str] = next((p.get("city") for p in plans if p.get("city")), None)
    if city:
        try:
            names.update({poi.id: poi.name for poi in places_for_city(city).pois})
        except PlacesError:
            pass
    names.update(merge.names_from(plans))
    return names
