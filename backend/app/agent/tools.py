"""The trip assistant's tools.

The assistant never writes an itinerary. Every tool except `plan` edits the
*plan request*: the same constraints the traveller sets by tapping (places,
bookings, day hours, stays, pace). `plan` hands that request to the existing
solver and reports what it built. So everything the model says about times
and order comes from OR-Tools, and anything the traveller could not have set
by hand, the assistant cannot set either.

Tools validate their own arguments and answer errors as data ({"error": ...})
rather than raising, so a model that passes a bad id or an impossible time
gets told why and can correct itself on its next step.
"""

import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field, ValidationError
from typing_extensions import Literal

from app import knowledge, preview_tool, trip_tools
from app.agent import checks
from app.agent.turn_authority import query_only
from app.agent.booking_authority import authorized_booking
from app.venue_rules import VENUES, WALKING
from app.optimization.distance import haversine_km
from app.api.planning import PlanRequestError, place_summary, solve_request
from app.api.schemas import (
    Booking,
    Companion,
    DayAssignment,
    DayHours,
    ItineraryRequest,
    ItineraryResponse,
    PlaceSummary,
    PreferenceOverrides,
)
from app.models.hours import format_minutes
from app.nlu.claude_parser import KNOWN_TAGS
from app.optimization.clustering import InsufficientCandidatesError
from app.optimization.pipeline import InvalidOverridesError
from app.places import google_places
from app.places.provider import PlacesUnavailableError, UnsupportedCityError, places_for_city

MAX_DAYS = 14
_HHMM = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


class ToolError(ValueError):
    """A tool could not do what it was asked; the message goes to the model.

    `code` is for code, so nothing downstream parses the message:
    invalid_request, invalid_arguments, unknown_tool, no_city, unsupported_city,
    places_unavailable, unknown_place, unknown_companion, no_such_day, bad_time, unsolvable,
    and the calendar codes of app.conditions.CalendarConflict. `detail` carries the
    day, place and hours a calendar code concerns.
    """

    def __init__(self, message: str, code: str = "invalid_request", **detail: Any):
        super().__init__(message)
        self.code = code
        self.detail = {k: v for k, v in detail.items() if v is not None}


def solver_error(error: Exception, prefix: str = "") -> ToolError:
    """A planner failure as a ToolError, keeping a calendar conflict's code."""
    from app.conditions import CalendarConflict
    cause = error
    while cause is not None and not isinstance(cause, CalendarConflict):
        cause = cause.__cause__
    if cause is not None:
        return ToolError(prefix + str(error), cause.code, day=cause.day, place=cause.place, hours=cause.hours)
    return ToolError(prefix + str(error), "unsolvable")


def _minutes(value: str, field: str) -> int:
    match = _HHMM.match(value.strip())
    if not match:
        raise ToolError(f"{field} must be a time like 09:30, got {value!r}", "bad_time")
    return int(match.group(1)) * 60 + int(match.group(2))


# ---------------------------------------------------------------- arguments


class FindPlacesArgs(BaseModel):
    query: str = Field(min_length=1, max_length=100)
    limit: int = Field(default=8, ge=1, le=15)


class UpdateTripArgs(BaseModel):
    days: Optional[int] = Field(default=None, ge=1, le=MAX_DAYS)
    stops_per_day: Optional[int] = Field(default=None, ge=1, le=12)
    budget: Optional[Literal["free", "low", "medium", "high"]] = None
    day_start: Optional[str] = None
    day_end: Optional[str] = None
    interests: Optional[List[str]] = None


class PlaceIdsArgs(BaseModel):
    poi_ids: List[str] = Field(min_length=1, max_length=10)


class MoveToDayArgs(BaseModel):
    poi_ids: List[str] = Field(min_length=1, max_length=10)
    day: int = Field(ge=1, le=MAX_DAYS)


class ReplaceArgs(BaseModel):
    old_poi_id: str
    new_poi_id: str


class CompanionArgs(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    interests: Optional[List[str]] = None
    stops_per_day: Optional[int] = Field(default=None, ge=1, le=12)
    must_visit: Optional[List[str]] = None
    avoid: Optional[List[str]] = None
    walking: Optional[Literal["low", "medium"]] = None


class CompanionNameArgs(BaseModel):
    name: str = Field(min_length=1, max_length=40)


class BookArgs(BaseModel):
    poi_id: str
    day: int = Field(ge=1, le=MAX_DAYS)
    time: str


class DayHoursArgs(BaseModel):
    day: int = Field(ge=1, le=MAX_DAYS)
    start: str
    end: str


class StayArgs(BaseModel):
    poi_id: str
    minutes: int = Field(ge=15, le=600)


class NoArgs(BaseModel):
    pass


# ---------------------------------------------------------------- the session


class TripSession:
    """One assistant turn's working copy of the plan request.

    Holds the request being edited, the city's places (loaded once), places
    found on Google during the turn, and the latest solve.
    """

    def __init__(self, plan: ItineraryRequest):
        self.request = plan.model_copy(deep=True)
        #: Show the result as a what-if instead of applying it.
        self.sources = {}
        self.searched = False
        #: Knowledge searches this turn, by normalised query, for the per-turn budget.
        self.lookups: Dict[str, Any] = {}
        self.user_message: Optional[str] = None
        self.original_start = plan.start_date
        self.original_days = plan.days
        self.original_ids = frozenset()
        self.last_edit = None
        self.preferences = None
        self.preview = False
        self.itinerary: Optional[ItineraryResponse] = None
        #: Edited since the last solve: the final answer must be re-solved.
        self.dirty = False
        self.changed = False
        self._city_places: Optional[Dict[str, PlaceSummary]] = None
        self._found: Dict[str, PlaceSummary] = {p.poi_id: p for p in plan.extra_places}

    @property
    def read_only(self):
        # Sessions outside the assistant (e.g. the explicit conditions form)
        # have no conversational turn. They do not receive model tool calls.
        return self.user_message is not None and query_only(self.user_message)

    @property
    def tool_specs(self):
        if not self.read_only:
            return TOOL_SPECS
        return [spec for spec in TOOL_SPECS if spec["function"]["name"] in READ_ONLY]

    # -- places --------------------------------------------------------------

    def city_places(self) -> Dict[str, PlaceSummary]:
        if self._city_places is None:
            if not self.request.city:
                raise ToolError("The trip has no city yet. Ask the traveller where they are going.", "no_city")
            try:
                places = places_for_city(self.request.city)
            except (UnsupportedCityError, PlacesUnavailableError) as error:
                raise ToolError(str(error), "places_unavailable") from error
            self._city_places = {poi.id: place_summary(poi) for poi in places.pois}
        return self._city_places

    def place(self, poi_id: str) -> PlaceSummary:
        known = self.city_places().get(poi_id) or self._found.get(poi_id)
        if known is None:
            raise ToolError(
                f"Unknown poi_id {poi_id!r}. Use an id returned by find_places or shown in the plan.",
                "unknown_place",
            )
        return known

    def _edit(self, **changes: Any) -> None:
        self.request = self.request.model_copy(update=changes)
        self.dirty = True
        self.changed = True

    def _keep_extra(self, place: PlaceSummary) -> None:
        """A Google-found place travels with the request, like the UI's own places."""
        if place.poi_id in self.city_places():
            return
        if all(p.poi_id != place.poi_id for p in self.request.extra_places):
            self._edit(extra_places=[*self.request.extra_places, place])

    # -- tools ---------------------------------------------------------------

    def _churn(self, op: str, ids: List[str]) -> None:
        """Refuse a third add/remove of the same place in one turn (blind test a06: the
        model kept re-adding places the solver had dropped until it ran out of rounds)."""
        seen = self.__dict__.setdefault("_edits", {})
        for poi_id in ids:
            if len(seen.get(poi_id, [])) >= 2:
                raise ToolError(f"{self.place(poi_id).name} was already added or removed twice this turn.", "churn")
        for poi_id in ids:
            seen.setdefault(poi_id, []).append(op)

    def _city_reach(self):
        """Centre of the city's own places and how far from it a place may be: the
        farthest of them plus a margin (Tokyo Disney Resort fits, Kamakura does not)."""
        places = list(self.city_places().values())
        if not places:
            return None, 0.0
        centre = (sum(p.lat for p in places) / len(places), sum(p.lng for p in places) / len(places))
        return centre, max(haversine_km(*centre, p.lat, p.lng) for p in places) + 12.0

    def walking_limit(self) -> Optional[str]:
        """The tightest walking limit among the companions, if any."""
        limits = [c.walking for c in self.request.companions if c.walking]
        return min(limits, key=WALKING.index) if limits else None

    def too_much_walking(self, poi_id: str) -> bool:
        limit = self.walking_limit()
        return bool(limit and poi_id in VENUES
                    and WALKING.index(VENUES[poi_id]["walking"]) > WALKING.index(limit))

    def find_places(self, args: FindPlacesArgs) -> Dict[str, Any]:
        candidates = {**self.city_places(), **self._found}
        matches = _rank(candidates.values(), args.query)[: args.limit]
        source = "city"
        outside_note = None
        if not matches and google_places.is_available() and self.request.city:
            try:
                found = google_places.search_places(args.query, self.request.city)
            except google_places.PlacesApiError as error:
                raise ToolError(f"Google search failed: {error}", "places_unavailable") from error
            centre, reach = self._city_reach()
            outside = [poi for poi in found if centre and haversine_km(*centre, poi.lat, poi.lng) > reach]
            found = [poi for poi in found if poi not in outside]
            for poi in found:
                self._found[poi.id] = place_summary(poi)
            matches = [self._found[poi.id] for poi in found][: args.limit]
            source = "google"
            if outside:
                # Blind test a25: "add a Kamakura day trip" put Kamakura and Enoshima into a
                # Tokyo plan. The planner only routes within the city's area.
                outside_note = (f"Left out {len(outside)} result(s) outside the {self.request.city} area "
                                f"(e.g. {outside[0].name}): this planner cannot schedule them. Tell the traveller.")
            else:
                outside_note = None
        scheduled = self._scheduled_days()
        result: Dict[str, Any] = {
            "source": source,
            **({"outside_city": outside_note} if source == "google" and outside_note else {}),
            "places": [_brief(place, scheduled.get(place.poi_id)) for place in matches],
        }
        limit = self.walking_limit()
        if limit:
            result["group_walking_limit"] = limit
            for brief in result["places"]:
                if self.too_much_walking(brief["poi_id"]):
                    brief["too_much_walking"] = True
        if not matches:
            # An empty list alone sends a model off trying synonyms one search at a
            # time (the agent eval saw ten in a row). Say what can be found instead.
            places = candidates.values()
            result["hint"] = (
                f"Nothing here matches {args.query!r}. Search by one of this city's categories "
                f"({', '.join(sorted({p.category for p in places}))}) or tags "
                f"({', '.join(sorted({t for p in places for t in p.tags}))}), an area, or a place name. "
                "If the traveller wants something the city's list does not have, say so rather than searching on."
            )
        return result

    def update_trip(self, args: UpdateTripArgs) -> Dict[str, Any]:
        before = self.request.overrides or PreferenceOverrides()
        overrides = before.model_copy()
        changes: Dict[str, Any] = {}
        if args.days is not None:
            changes["days"] = args.days
        if args.stops_per_day is not None:
            overrides.daily_intensity_cap = args.stops_per_day
        if args.budget is not None:
            overrides.budget_tier = args.budget
        if args.day_start is not None:
            overrides.day_start_minute = _minutes(args.day_start, "day_start")
        if args.day_end is not None:
            overrides.day_end_minute = _minutes(args.day_end, "day_end")
        start = overrides.day_start_minute
        end = overrides.day_end_minute
        if start is not None and end is not None and end <= start:
            raise ToolError("day_end must be after day_start", "bad_time")
        if args.interests is not None:
            unknown = [tag for tag in args.interests if tag not in KNOWN_TAGS]
            if unknown:
                raise ToolError(f"Unknown interests {unknown}. Use only: {', '.join(KNOWN_TAGS)}")
            # Weight 2, the same as an interest picked in the filter row.
            overrides.tag_weights = {tag: 2.0 for tag in args.interests}
        # Only touch overrides when something in them changed: "make it 3 days"
        # must not turn an unset overrides into an explicit, empty one.
        if overrides != before:
            changes["overrides"] = overrides
        self._edit(**changes)
        return {"ok": True, "trip": self.state()}

    def add_places(self, args: PlaceIdsArgs) -> Dict[str, Any]:
        places = [self.place(poi_id) for poi_id in args.poi_ids]
        for place in places:
            self._keep_extra(place)
        ids = [p.poi_id for p in places]
        self._churn("add", ids)
        already = [p.name for p in places if p.poi_id in self.request.added]
        added = list(dict.fromkeys([*self.request.added, *ids]))
        removed = [poi_id for poi_id in self.request.removed if poi_id not in ids]
        self._edit(added=added, removed=removed)
        result: Dict[str, Any] = {"ok": True, "added": [p.name for p in places]}
        if already:
            result["already_in_trip"] = (f"{', '.join(already)} was already in the trip. If the plan leaves it "
                                         "out, the days are full: say so instead of adding it again.")
        heavy = [p.name for p in places if self.too_much_walking(p.poi_id)]
        if heavy:
            # Named places stay even past a walking limit; the traveller should hear about it.
            result["walking_warning"] = (f"{', '.join(heavy)}: more walking than {self.walking_limit()} "
                                         "for this group. Kept because asked for; tell the traveller.")
        return result

    def remove_places(self, args: PlaceIdsArgs) -> Dict[str, Any]:
        names = [self.place(poi_id).name for poi_id in args.poi_ids]
        self._churn("remove", list(args.poi_ids))
        ids = set(args.poi_ids)
        self._edit(
            removed=list(dict.fromkeys([*self.request.removed, *args.poi_ids])),
            added=[poi_id for poi_id in self.request.added if poi_id not in ids],
            bookings=[b for b in self.request.bookings if b.poi_id not in ids],
            day_assignments=[a for a in self.request.day_assignments if a.poi_id not in ids],
            stay_minutes={k: v for k, v in self.request.stay_minutes.items() if k not in ids},
            day_edits=[
                edit.model_copy(update={
                    "order": [p for p in edit.order if p not in ids],
                    "pinned": [p for p in edit.pinned if p not in ids],
                })
                for edit in self.request.day_edits
            ],
        )
        return {"ok": True, "removed": names}

    def move_to_day(self, args: MoveToDayArgs) -> Dict[str, Any]:
        if args.day > self.request.days:
            raise ToolError(f"The trip has {self.request.days} days; there is no day {args.day}.", "no_such_day")
        places = [self.place(poi_id) for poi_id in args.poi_ids]
        for place in places:
            self._keep_extra(place)
        ids = {p.poi_id for p in places}
        assignments = [a for a in self.request.day_assignments if a.poi_id not in ids]
        assignments += [DayAssignment(poi_id=p.poi_id, day_index=args.day) for p in places]
        self._edit(
            day_assignments=assignments,
            # A booking would pin it to its old day and time; moving it means the
            # traveller let that time go.
            bookings=[b for b in self.request.bookings if b.poi_id not in ids],
            added=list(dict.fromkeys([*self.request.added, *ids])),
            removed=[p for p in self.request.removed if p not in ids],
        )
        return {"ok": True, "moved": [p.name for p in places], "day": args.day}

    def replace_place(self, args: ReplaceArgs) -> Dict[str, Any]:
        """Swap one stop for another in one step, keeping the day it was on.

        A booking was for the old place's time, so the new place keeps the day but not
        the time. Companions who named the old place now name the new one.
        """
        old, new = self.place(args.old_poi_id), self.place(args.new_poi_id)
        if old.poi_id == new.poi_id:
            raise ToolError("Pick a different place to replace it with.")
        day = next((b.day_index for b in self.request.bookings if b.poi_id == old.poi_id), None) \
            or next((a.day_index for a in self.request.day_assignments if a.poi_id == old.poi_id), None) \
            or self._scheduled_days().get(old.poi_id)
        booked = any(b.poi_id == old.poi_id for b in self.request.bookings)
        self._keep_extra(new)
        swap = lambda ids: list(dict.fromkeys(new.poi_id if i == old.poi_id else i for i in ids))  # noqa: E731
        assignments = [a for a in self.request.day_assignments if a.poi_id not in (old.poi_id, new.poi_id)]
        if day:
            assignments.append(DayAssignment(poi_id=new.poi_id, day_index=day))
        self._edit(
            added=[i for i in dict.fromkeys([*self.request.added, new.poi_id]) if i != old.poi_id],
            removed=[i for i in dict.fromkeys([*self.request.removed, old.poi_id]) if i != new.poi_id],
            bookings=[b for b in self.request.bookings if b.poi_id not in (old.poi_id, new.poi_id)],
            day_assignments=assignments,
            stay_minutes={k: v for k, v in self.request.stay_minutes.items() if k != old.poi_id},
            companions=[c.model_copy(update={"must_visit": swap(c.must_visit),
                                             "avoid": [i for i in c.avoid if i != new.poi_id]})
                        for c in self.request.companions],
            day_edits=[e.model_copy(update={"order": swap(e.order), "pinned": swap(e.pinned)})
                       for e in self.request.day_edits],
        )
        return {"ok": True, "replaced": old.name, "with": new.name, "day": day,
                "note": "The booked time was not carried over; book the new place if it needs a time."
                        if booked else None}

    def set_companion(self, args: CompanionArgs) -> Dict[str, Any]:
        """Add someone to the group, or update them: only the fields sent change."""
        existing = next((c for c in self.request.companions if c.name.lower() == args.name.lower()), None)
        if args.interests is not None:
            unknown = [tag for tag in args.interests if tag not in KNOWN_TAGS]
            if unknown:
                raise ToolError(f"Unknown interests {unknown}. Use only: {', '.join(KNOWN_TAGS)}")
        for poi_id in [*(args.must_visit or []), *(args.avoid or [])]:
            self._keep_extra(self.place(poi_id))
        base = existing or Companion(name=args.name)
        updated = base.model_copy(update={
            key: value
            for key, value in {
                "interests": args.interests,
                "stops_per_day": args.stops_per_day,
                "must_visit": args.must_visit,
                "avoid": args.avoid,
                "walking": args.walking,
            }.items()
            if value is not None
        })
        if existing is None and len(self.request.companions) >= 8:
            raise ToolError("A group can have at most 8 companions.")
        companions = [c for c in self.request.companions if c is not existing] + [updated]
        self._edit(companions=companions)
        return {"ok": True, "companion": updated.name, "group": [c.name for c in companions]}

    def remove_companion(self, args: CompanionNameArgs) -> Dict[str, Any]:
        kept = [c for c in self.request.companions if c.name.lower() != args.name.lower()]
        if len(kept) == len(self.request.companions):
            names = ", ".join(c.name for c in self.request.companions) or "none"
            raise ToolError(f"No companion named {args.name!r}. Companions: {names}", "unknown_companion")
        self._edit(companions=kept)
        return {"ok": True, "removed_companion": args.name}

    def book(self, args: BookArgs) -> Dict[str, Any]:
        place = self.place(args.poi_id)
        if args.day > self.request.days:
            raise ToolError(f"The trip has {self.request.days} days; there is no day {args.day}.", "no_such_day")
        minute = _minutes(args.time, "time")
        if args.day > self.original_days or not authorized_booking(
            self.user_message, places={**self._found, **self.city_places()}, poi_id=place.poi_id,
            day=args.day, minute=minute,
            start=self.original_start if self.request.start_date == self.original_start else None,
        ):
            raise ToolError("Only pin a stop if the current message explicitly authorizes that place, "
                            "day and exact time. Ask for clarification. Never infer a pin from a ticket query.",
                            "unauthorized_booking")
        self._keep_extra(place)
        bookings = [b for b in self.request.bookings if b.poi_id != place.poi_id]
        bookings.append(Booking(poi_id=place.poi_id, day_index=args.day, minute=minute))
        added = list(dict.fromkeys([*self.request.added, place.poi_id]))
        self._edit(bookings=bookings, added=added,
                   day_assignments=[a for a in self.request.day_assignments if a.poi_id != place.poi_id],
                   removed=[p for p in self.request.removed if p != place.poi_id])
        return {"ok": True, "booked": f"{place.name}, day {args.day} at {format_minutes(minute)}"}

    def set_day_hours(self, args: DayHoursArgs) -> Dict[str, Any]:
        if args.day > self.request.days:
            raise ToolError(f"The trip has {self.request.days} days; there is no day {args.day}.", "no_such_day")
        start, end = _minutes(args.start, "start"), _minutes(args.end, "end")
        if end <= start:
            raise ToolError("end must be after start", "bad_time")
        hours = [h for h in self.request.day_hours if h.day_index != args.day]
        hours.append(DayHours(day_index=args.day, start_minute=start, end_minute=end))
        self._edit(day_hours=sorted(hours, key=lambda h: h.day_index))
        return {"ok": True, "day": args.day, "hours": f"{args.start}-{args.end}"}

    def set_stay(self, args: StayArgs) -> Dict[str, Any]:
        place = self.place(args.poi_id)
        self._edit(stay_minutes={**self.request.stay_minutes, place.poi_id: args.minutes})
        return {"ok": True, "stay": f"{place.name}: {args.minutes} min"}

    def show_as_preview(self, _: NoArgs) -> Dict[str, Any]:
        self.preview = True
        return {"ok": True, "note": "These changes will be shown as a what-if, not applied."}

    def plan(self, _: NoArgs) -> Dict[str, Any]:
        # Answer lookups against the original solve, without re-running routing.
        if self.read_only and self.itinerary is not None and not self.dirty:
            return plan_summary(self.itinerary)
        try:
            self.itinerary = solve_request(self.request)
        except (
            PlanRequestError,
            InsufficientCandidatesError,
            InvalidOverridesError,
            UnsupportedCityError,
            PlacesUnavailableError,
        ) as error:
            raise solver_error(error, "The planner could not solve this trip: ") from error
        self.dirty = False
        return plan_summary(self.itinerary)

    # -- reading -------------------------------------------------------------

    def _scheduled_days(self) -> Dict[str, int]:
        if self.itinerary is None:
            return {}
        return {
            stop.poi_id: day.day_index
            for day in self.itinerary.day_plans
            for stop in day.stops
        }

    def state(self) -> Dict[str, Any]:
        """The constraints as they stand, in the units the tools take."""
        r = self.request
        o = r.overrides or PreferenceOverrides()
        names = lambda ids: [self._name(i) for i in ids]  # noqa: E731
        return {
            "city": r.city,
            "start_date": str(r.start_date) if r.start_date else None,
            "rainy_days": r.rainy_days,
            "days": r.days,
            "stops_per_day": o.daily_intensity_cap,
            "budget": o.budget_tier,
            "day_start": None if o.day_start_minute is None else format_minutes(o.day_start_minute),
            "day_end": None if o.day_end_minute is None else format_minutes(o.day_end_minute),
            "interests": sorted((o.tag_weights or {}).keys()),
            "must_include": names(r.added),
            "removed": names(r.removed),
            "bookings": [
                f"{self._name(b.poi_id)} ({b.poi_id}): day {b.day_index} at {format_minutes(b.minute)}"
                for b in r.bookings
            ],
            "on_days": [
                f"{self._name(a.poi_id)} ({a.poi_id}): day {a.day_index}" for a in r.day_assignments
            ],
            "day_hours": [
                f"day {h.day_index}: {format_minutes(h.start_minute)}-{format_minutes(h.end_minute)}"
                for h in r.day_hours
            ],
            "stays": {self._name(k): v for k, v in r.stay_minutes.items()},
            "hotel": r.hotel.name if r.hotel else None,
            "companions": [
                {
                    "name": c.name,
                    "interests": c.interests,
                    "stops_per_day": c.stops_per_day,
                    "must_visit": [self._name(p) for p in c.must_visit],
                    "avoid": [self._name(p) for p in c.avoid],
                    "walking": c.walking,
                }
                for c in r.companions
            ],
        }

    def _name(self, poi_id: str) -> str:
        place = (self._city_places or {}).get(poi_id) or self._found.get(poi_id)
        if place is not None:
            return place.name
        if self.itinerary is not None:
            for day in self.itinerary.day_plans:
                for stop in day.stops:
                    if stop.poi_id == poi_id:
                        return stop.name
        return poi_id


def plan_summary(itinerary: ItineraryResponse) -> Dict[str, Any]:
    """The solve, compact enough to put in front of the model every step."""
    days = []
    for day in itinerary.day_plans:
        entry: Dict[str, Any] = {
            "day": day.day_index,
            "area": day.district_label,
            "stops": [
                f"{s.arrival_time}-{s.departure_time} {s.name} ({s.poi_id})"
                + (" [booked]" if s.booked else "")
                + (f" [{s.meal}]" if s.meal else "")
                + (f" [for {', '.join(s.for_travellers)}]" if s.for_travellers else "")
                for s in day.stops
            ],
        }
        if day.route_title:
            entry["route"] = day.route_title
        if day.skipped:
            entry["could_not_fit"] = [f"{s.name}: {s.reason}" for s in day.skipped]
        if day.released_pins:
            entry["released"] = [f"{p.name}: {p.reason}" for p in day.released_pins]
        if day.notes:
            entry["notes"] = day.notes
        days.append(entry)
    summary: Dict[str, Any] = {"days": days, "travel_times": itinerary.meta.travel_source}
    if itinerary.travellers:
        summary["travellers"] = [
            f"{t.name}: {t.stops_for_them} stops for them, "
            f"{t.must_visit_placed}/{t.must_visit_total} must-sees placed"
            + (f" (missing {', '.join(t.missing)})" if t.missing else "")
            for t in itinerary.travellers
        ]
    if itinerary.group_notes:
        summary["group_notes"] = itinerary.group_notes
    return summary


def _brief(place: PlaceSummary, day: Optional[int]) -> Dict[str, Any]:
    brief: Dict[str, Any] = {
        "poi_id": place.poi_id,
        "name": place.name,
        "category": place.category,
        "district": place.district,
        "hours": place.opening_hours + (" (estimated)" if place.hours_estimated else ""),
    }
    if place.rating is not None:
        brief["rating"] = place.rating
        brief["reviews"] = place.rating_count
    if place.poi_id in VENUES:
        brief["walking"] = VENUES[place.poi_id]["walking"]
    brief["in_plan"] = f"day {day}" if day else "no"
    return brief


def _rank(places, query: str) -> List[PlaceSummary]:
    """Places matching a query: name first, then category, tag and district.

    Deliberately simple keyword matching over the city's own list. The model
    is told to search in the places' language (English names), and a miss
    falls through to Google search when a key is set.
    """
    needle = query.strip().lower()
    words = [w for w in re.split(r"[\s,]+", needle) if len(w) > 1]
    scored: List[Tuple[float, int, PlaceSummary]] = []
    for place in places:
        name = place.name.lower()
        score = 0.0
        if needle and needle in name:
            score += 5
        for word in words:
            stem = word[:-1] if word.endswith("s") and len(word) > 3 else word
            if stem in name:
                score += 2
            if stem in place.category.lower() or any(stem in tag for tag in place.tags):
                score += 1
            if stem in place.district.lower():
                score += 1
        if score > 0:
            scored.append((score, place.rating_count or 0, place))
    scored.sort(key=lambda item: (-item[0], -item[1]))
    return [place for _, _, place in scored]


# ---------------------------------------------------------------- the catalogue


def _fn(name: str, description: str, properties: Dict[str, Any], required: List[str]) -> Dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required,
                           "additionalProperties": False},
        },
    }


_IDS = {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 10,
        "description": "poi_id values from find_places or the plan"}
_TIME = {"type": "string", "description": "24-hour time, HH:MM"}

TOOL_SPECS: List[Dict[str, Any]] = [
    _fn("get_weather", "Tokyo weather today and daily maximum hourly precipitation probability. "
        "Defaults to today. Use explicit trip start_date for a trip. Missing dates are unknown.",
        trip_tools.Weather.model_json_schema()["properties"], []),
    _fn("calculate_budget", "Estimate Tokyo group expenses in JPY from planned stops. Only use "
        "provided amounts. Food and transport are per adult per day. Lodging is per group per night. "
        "limit_jpy is for the whole group. jpy_per_cny only when the traveller stated an exchange "
        "rate in this conversation; never supply one yourself.",
        trip_tools.BudgetArgs.model_json_schema()["properties"], []),
    _fn("preview_conditions","Preview Tokyo calendar or indoor changes with the solver. "
        "Provide start_date only when the traveller gives the trip start. rainy_days replaces "
        "the list of 1-based days, [] clears it. indoor_only true when the traveller wants the rainy "
        "days indoors: outdoor places fixed to them move to the nearest dry day (booked times stay). "
        "Do not change other constraints.",
        {"start_date":{"type":"string","format":"date"},
         "rainy_days":{"type":"array","items":{"type":"integer","minimum":1,"maximum":14}},
         "indoor_only":{"type":"boolean"}},[]),
    _fn("search_knowledge", "Search reviewed Tokyo facts about admission, closing dates, opening hours, "
        "transit passes, reservations and rainy-day alternatives. Give place and topic in query.",
        {"query":{"type":"string","maxLength":300},"visit":{"type":"string","format":"date"}},["query"]),
    _fn("find_places",
        "Search the trip city's places by name, kind or area. Search in English (place names "
        "are in English): a kind of place ('ramen', 'museum', 'beach'), an area or neighbourhood, or a "
        "place's name. Returns poi_ids to use with other tools.",
        {"query": {"type": "string"}, "limit": {"type": "integer", "minimum": 1, "maximum": 15}},
        ["query"]),
    _fn("update_trip",
        "Change the whole trip's shape. Only send what changes. stops_per_day: Chill 3, Balanced 4, "
        "Busy 6. interests replaces the current list.",
        {"days": {"type": "integer", "minimum": 1, "maximum": MAX_DAYS},
         "stops_per_day": {"type": "integer", "minimum": 1, "maximum": 12},
         "budget": {"type": "string", "enum": ["free", "low", "medium", "high"]},
         "day_start": _TIME, "day_end": _TIME,
         "interests": {"type": "array", "items": {"type": "string", "enum": list(KNOWN_TAGS)}}},
        []),
    _fn("add_places", "Make sure these places are in the trip. The planner picks the day and time.",
        {"poi_ids": _IDS}, ["poi_ids"]),
    _fn("remove_places", "Take these places out of the trip.", {"poi_ids": _IDS}, ["poi_ids"]),
    _fn("move_to_day", "Put places on a given day, at whatever time the planner finds. Use this "
                       "when the traveller wants something on a particular day but gave no time.",
        {"poi_ids": _IDS, "day": {"type": "integer", "minimum": 1}}, ["poi_ids", "day"]),
    _fn("set_companion",
        "Add someone travelling with the traveller, or update them (only the fields you send "
        "change). Their interests, pace, must-sees and places to skip are planned for alongside "
        "everyone else's; the group goes at its slowest pace.",
        {"name": {"type": "string"},
         "interests": {"type": "array", "items": {"type": "string", "enum": list(KNOWN_TAGS)}},
         "stops_per_day": {"type": "integer", "minimum": 1, "maximum": 12},
         "must_visit": _IDS, "avoid": _IDS,
         "walking": {"type": "string", "enum": ["low", "medium"],
                     "description": "Most walking they manage at one place, e.g. older parents: low"}},
        ["name"]),
    _fn("remove_companion", "Take a companion out of the group.", {"name": {"type": "string"}}, ["name"]),
    _fn("book", "Pin a local arrival time only for an explicit request or an existing ticket. "
                "Match the named place, day and exact time in one instruction. Never buy or check tickets.",
        {"poi_id": {"type": "string"}, "day": {"type": "integer", "minimum": 1}, "time": _TIME},
        ["poi_id", "day", "time"]),
    _fn("set_day_hours", "Set when one day starts and ends, e.g. an arrival day from 15:00.",
        {"day": {"type": "integer", "minimum": 1}, "start": _TIME, "end": _TIME},
        ["day", "start", "end"]),
    _fn("set_stay", "Set how long to stay at one place, in minutes.",
        {"poi_id": {"type": "string"}, "minutes": {"type": "integer", "minimum": 15, "maximum": 600}},
        ["poi_id", "minutes"]),
    _fn("replace_place", "Swap one place in the trip for another in one step, on the same day. Use it "
        "for 'instead of X', and to fix a stop validate_itinerary flags.",
        {"old_poi_id": {"type": "string"}, "new_poi_id": {"type": "string"}}, ["old_poi_id", "new_poi_id"]),
    _fn("get_opening_hours", "A place's hours on a date from the reviewed Tokyo calendar (holidays, "
        "closures, special hours). Give day (a trip day; needs the start date) or date. Places without "
        "a reviewed calendar come back unverified.",
        {"poi_id": {"type": "string", "description": "poi_id, or the name of a reviewed Tokyo venue "
                    "(e.g. 江户东京博物馆) that find_places does not list"},
         "day": {"type": "integer", "minimum": 1, "maximum": 14},
         "date": {"type": "string", "format": "date"}}, ["poi_id"]),
    _fn("get_transit_time", "Travel time between two places: the planned leg if they are consecutive "
        "in the plan, otherwise a routed or estimated time.",
        {"from_poi_id": {"type": "string"}, "to_poi_id": {"type": "string"}}, ["from_poi_id", "to_poi_id"]),
    _fn("validate_itinerary", "Check the solved plan before you present it: closures and hours on the "
        "trip's dates, last entry, and the group's walking limits. Call after plan when the trip has a "
        "start date or a companion with a walking limit, and fix any errors.", {}, []),
    _fn("show_as_preview",
        "Mark this turn's changes as a what-if: the traveller sees the result and decides whether "
        "to use it. Call it when they ask what would happen ('what if', 'would we miss', "
        "'如果…会…'), not when they ask you to make a change.", {}, []),
    _fn("plan", "Run the planner on the trip as it now stands and see the days it builds, with "
                "times and anything that could not fit. Call it after changing things and before "
                "describing the result.", {}, []),
]

#: name -> (argument model, method)
TOOLS: Dict[str, Tuple[type, Callable[[TripSession, Any], Dict[str, Any]]]] = {
    "get_weather": (trip_tools.Weather, trip_tools.get_weather),
    "calculate_budget": (trip_tools.BudgetArgs, trip_tools.calculate_budget),
    "preview_conditions": (preview_tool.Conditions, preview_tool.preview),
    "search_knowledge": (knowledge.Lookup, knowledge.tool),
    "find_places": (FindPlacesArgs, TripSession.find_places),
    "update_trip": (UpdateTripArgs, TripSession.update_trip),
    "add_places": (PlaceIdsArgs, TripSession.add_places),
    "remove_places": (PlaceIdsArgs, TripSession.remove_places),
    "move_to_day": (MoveToDayArgs, TripSession.move_to_day),
    "set_companion": (CompanionArgs, TripSession.set_companion),
    "remove_companion": (CompanionNameArgs, TripSession.remove_companion),
    "book": (BookArgs, TripSession.book),
    "set_day_hours": (DayHoursArgs, TripSession.set_day_hours),
    "set_stay": (StayArgs, TripSession.set_stay),
    "replace_place": (ReplaceArgs, TripSession.replace_place),
    "get_opening_hours": (checks.HoursArgs, checks.get_opening_hours),
    "get_transit_time": (checks.TransitArgs, checks.get_transit_time),
    "validate_itinerary": (checks.NoArgs, checks.validate_itinerary),
    "show_as_preview": (NoArgs, TripSession.show_as_preview),
    "plan": (NoArgs, TripSession.plan),
}


#: Tools that leave the plan request as it was.
READ_ONLY = {"plan", "find_places", "get_weather", "calculate_budget", "search_knowledge", "show_as_preview",
             "get_opening_hours", "get_transit_time", "validate_itinerary"}

#: What to do after a failure, by code. The model reads it with the error; nothing parses it.
NEXT = {
    "booking_outside_hours": "Tell the traveller the hours and ask for another time or day; do not move the booking yourself.",
    "fixed_stop_closed": "Offer another day (move_to_day) or a replacement (replace_place); ask which they prefer.",
    "no_indoor_replacement": "Say there are not enough reviewed indoor places for that day; offer fewer stops or keep the plan.",
    "unsolvable": "Undo or narrow the last change (fewer stops, longer day hours, fewer fixed times), plan again, "
                  "and if it still fails ask the traveller which constraint to relax.",
    "unknown_place": "Call find_places and use an id it returns.",
    "no_start_date": "Ask the traveller for the trip's start date.",
    "churn": "Stop editing this place. Answer with the plan as it stands and say what did not fit.",
    "search_limit": "Answer from the evidence you already have. For one place's hours on a date use "
                    "get_opening_hours; to check every stop of a plan use validate_itinerary.",
}


def run_tool(session: TripSession, name: str, arguments: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
    """Call one tool. Never raises for a bad call: the error is the result."""
    entry = TOOLS.get(name)
    if entry is None:
        return False, {"error": f"No tool named {name!r}. Tools: {', '.join(TOOLS)}", "code": "unknown_tool"}
    if name not in READ_ONLY and session.read_only:
        return False, {"code": "unauthorized_booking" if name == "book" else "read_only_turn",
                       "error": "This turn is read-only. The original trip is unchanged."}
    model, method = entry
    try:
        if name == "calculate_budget" and session.preferences:
            arguments = {**session.preferences.costs.model_dump(), **arguments}
        args = model.model_validate(arguments)
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc']) or 'arguments'}: {e['msg']}" for e in error.errors()
        )
        return False, {"error": f"Invalid arguments for {name}: {problems}", "code": "invalid_arguments"}
    try:
        from app.agent.scope import MOVE
        if session.user_message is not None and MOVE.search(session.user_message):
            targets = {"add_places": "poi_ids", "move_to_day": "poi_ids",
                       "book": "poi_id", "replace_place": "new_poi_id"}
            if name in targets:
                ids = getattr(args, targets[name])
                for target in ids if isinstance(ids, list) else [ids]:
                    if target not in session.original_ids:
                        raise ToolError("Not in original itinerary. Confirm addition first.", "confirm_add")
        editing = name not in READ_ONLY
        signature = (name, args.model_dump())
        if editing and session.last_edit == signature:
            return True, {"duplicate": True, "note": "Already applied in this turn."}
        result = method(session, args)
        if editing:
            session.last_edit = signature
        return True, result
    except ToolError as error:
        result = {"error": str(error), "code": error.code, **error.detail}
        if error.code in NEXT:
            result["next"] = NEXT[error.code]
        return False, result
