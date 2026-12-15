"""Request and response models for the itinerary API.

These are the wire contract with the frontend. `frontend/src/types/itinerary.ts`
mirrors them.
"""

from datetime import date
from typing import Any, Dict, List, Optional

from typing_extensions import Literal

from pydantic import BaseModel, Field, model_validator

from app.models.preferences import Preferences
from app.trip_tools import Preferences as SavedPreferences


class DayEdit(BaseModel):
    """One day as the traveller rearranged it.

    Sent back with the next request rather than stored server-side, so the
    planner stays stateless: the same text and day count always rebuild the
    same days, and these edits are re-applied on top.

    `order` is the day as it now reads; `pinned` are the stops they moved
    deliberately. Only pinned stops constrain the solve — the rest of the
    order is just the reference their ranks are read against.
    """

    day_index: int = Field(ge=1)
    order: List[str] = Field(default_factory=list, max_length=50)
    pinned: List[str] = Field(default_factory=list, max_length=50)


TravelMode = Literal["walking", "driving", "cycling"]


class Booking(BaseModel):
    """A stop the traveller booked for a set time: held on that day at that time."""

    poi_id: str = Field(max_length=200)
    day_index: int = Field(ge=1, le=14)
    #: Arrival, in minutes from midnight.
    minute: int = Field(ge=0, le=1439)


class Companion(BaseModel):
    """Someone travelling with the planner, with their own say over the trip.

    The planner's own interests, pace and saved places are the trip's
    settings as before; each companion adds theirs, and the trip is solved
    for everyone at once.
    """

    name: str = Field(min_length=1, max_length=40)
    #: Interest tags, like the filter row's.
    interests: List[str] = Field(default_factory=list, max_length=12)
    #: Their own pace in stops per day; the group goes at its slowest.
    stops_per_day: Optional[int] = Field(default=None, ge=1, le=12)
    #: Places they want to see, by poi id.
    must_visit: List[str] = Field(default_factory=list, max_length=10)
    #: Places they would rather skip, by poi id.
    avoid: List[str] = Field(default_factory=list, max_length=20)
    #: The most walking they can manage at one place: "low" or "medium". Places
    #: whose reviewed walking effort is higher are left out unless someone names them.
    walking: Optional[Literal["low", "medium"]] = None


class DayAssignment(BaseModel):
    """A stop the traveller wants on a given day, at whatever time fits.

    Like a booking without the clock: the stop is moved onto that day and
    kept there, and the day's solve decides when.
    """

    poi_id: str = Field(max_length=200)
    day_index: int = Field(ge=1, le=14)


class DayHours(BaseModel):
    """One day's own start and end, when it differs from the trip's."""

    day_index: int = Field(ge=1, le=14)
    start_minute: int = Field(ge=0, le=1440)
    end_minute: int = Field(ge=0, le=1440)

    @model_validator(mode="after")
    def _ends_after_start(self) -> "DayHours":
        if self.end_minute - self.start_minute < 60:
            raise ValueError(f"day {self.day_index} needs to run at least an hour")
        return self


class Hotel(BaseModel):
    """Where the traveller stays: each day starts and ends there."""

    name: str = Field(max_length=200)
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    google_place_id: Optional[str] = Field(default=None, max_length=300)


class Meals(BaseModel):
    """When the traveller wants to eat, in minutes from midnight. Unset: no meal."""

    lunch_minute: Optional[int] = Field(default=None, ge=600, le=900)
    dinner_minute: Optional[int] = Field(default=None, ge=1020, le=1320)


class PreferenceOverrides(BaseModel):
    """Corrections to what the parser understood, set field by field.

    The client shows the parsed preferences as editable chips; whatever the
    traveller changes comes back here and wins over the parse. Unset fields
    keep the parsed value.
    """

    daily_intensity_cap: Optional[int] = Field(default=None, ge=1, le=12)
    budget_tier: Optional[Literal["free", "low", "medium", "high"]] = None
    day_start_minute: Optional[int] = Field(default=None, ge=0, le=1440)
    day_end_minute: Optional[int] = Field(default=None, ge=0, le=1440)
    #: Replaces the parsed interests wholesale when set.
    tag_weights: Optional[Dict[str, float]] = None


class ItineraryRequest(BaseModel):
    """A free-text trip request.

    `days` is explicit rather than inferred only from `text`: it decides how
    many clusters the optimizer builds, and a rule-based extraction is too
    fragile to be the sole source for a value the whole solve depends on.
    The parser still reads `text` for everything else.
    """

    text: str = Field(default="", max_length=2000)
    days: int = Field(ge=1, le=14)
    start_date: Optional[date] = Field(default=None, le=date(9999,12,17))
    rainy_days: List[int] = Field(default_factory=list, max_length=14)
    day_edits: List[DayEdit] = Field(default_factory=list, max_length=14)
    #: The city picked from the location menus. Wins over any city in
    #: `text`, so a picked city is never re-read from prose.
    city: Optional[str] = Field(default=None, max_length=100)
    #: How the traveller gets between stops. "walking" also takes transit
    #: where it beats walking; "driving" and "cycling" are taken literally.
    travel_mode: TravelMode = "walking"
    overrides: Optional[PreferenceOverrides] = None
    #: POI ids the traveller removed: never planned.
    removed: List[str] = Field(default_factory=list, max_length=100)
    #: POI ids the traveller added: planned as must-visits.
    added: List[str] = Field(default_factory=list, max_length=50)
    #: Places the traveller found by searching, which the city's own list
    #: does not include. Added to the candidates; list their ids in `added`
    #: to make them must-visits.
    extra_places: List["PlaceSummary"] = Field(default_factory=list, max_length=30)
    #: Ids of one-day routes (GET /api/routes) the traveller chose. Each
    #: takes a whole day as the route lays it out; the rest are planned.
    route_days: List[str] = Field(default_factory=list, max_length=14)
    #: How long the traveller wants at a stop, in minutes, by poi id. A day
    #: holding one may run past its end rather than lose a stop.
    stay_minutes: Dict[str, int] = Field(default_factory=dict, max_length=100)
    bookings: List[Booking] = Field(default_factory=list, max_length=20)
    day_assignments: List[DayAssignment] = Field(default_factory=list, max_length=30)
    companions: List[Companion] = Field(default_factory=list, max_length=8)
    day_hours: List[DayHours] = Field(default_factory=list, max_length=14)
    hotel: Optional[Hotel] = None
    meals: Optional[Meals] = None

    @model_validator(mode="after")
    def _sane_stays(self) -> "ItineraryRequest":
        for poi_id, minutes in self.stay_minutes.items():
            if not 10 <= minutes <= 600:
                raise ValueError(f"a stay of {minutes} minutes at {poi_id} is not between 10 and 600")
        return self


class Stop(BaseModel):
    """One POI at its solved position in a day."""

    poi_id: str
    name: str
    lat: float
    lng: float
    district: str
    category: str
    tags: List[str]
    opening_hours: str
    avg_stay_minutes: int
    price_tier: str
    order_index: int
    #: Clock times for this visit, as "HH:MM". Present once the day has been
    #: scheduled against opening hours.
    arrival_time: str
    departure_time: str
    #: True when the traveller placed this stop themselves, so the UI can
    #: show it as held rather than solver-chosen.
    pinned: bool = False
    #: True when `opening_hours` is estimated, not reported (market streets).
    hours_estimated: bool = False
    #: Google's id for the place, when known: the UI fetches its photo.
    google_place_id: Optional[str] = None
    #: The stay the planner would give this place; `avg_stay_minutes` is
    #: the traveller's own when `stay_set`.
    default_stay_minutes: Optional[int] = None
    stay_set: bool = False
    #: Held at the time the traveller booked.
    booked: bool = False
    #: "lunch" or "dinner" when this stop is the day's meal.
    meal: Optional[Literal["lunch", "dinner"]] = None
    #: Who in the group this stop is for: travellers who named it or share
    #: its interests. Empty when travelling alone.
    for_travellers: List[str] = Field(default_factory=list)


class RouteGeometry(BaseModel):
    """GeoJSON LineString for a day's route.

    Coordinates are [lng, lat] — GeoJSON order, which is the reverse of the
    lat/lng order used everywhere else in this codebase. Mapbox expects it
    this way; do not "fix" it.
    """

    type: str = "LineString"
    coordinates: List[List[float]]


class SkippedStop(BaseModel):
    """A candidate that could not be fitted into the day.

    Reported rather than silently omitted: "the bar you asked for opens at
    18:00 and your day ends at 19:00" is information the traveller needs.
    """

    poi_id: str
    name: str
    opening_hours: str
    reason: str


class ReleasedPin(BaseModel):
    """A stop the traveller pinned whose pin could not be honoured.

    Pins are hard constraints, so when they admit no schedule together the
    planner releases the conflicting one rather than emptying the day. The
    stop is then placed like any other — it appears in `stops` unpinned, or
    in `skipped` — and the client should stop sending the pin.
    """

    poi_id: str
    name: str
    reason: str


class Leg(BaseModel):
    """The trip from one stop to the next."""

    from_poi_id: str
    to_poi_id: str
    #: "walk", "transit", "drive" or "cycle". In walking mode a leg is
    #: "transit" where the transit estimate beats the walk.
    mode: str
    minutes: int
    km: float
    #: How to make this hop, when a route says ("Enoden from Kamakura to Hase").
    note: Optional[str] = None
    #: The line to draw for a walking hop, along the streets ([lng, lat] pairs).
    #: None when there is no routing token, and for transit, whose real line
    #: is unknown: the map draws those hops as plain arcs.
    path: Optional[List[List[float]]] = None


class DayPlan(BaseModel):
    day_index: int
    district_label: str
    stops: List[Stop]
    skipped: List[SkippedStop] = Field(default_factory=list)
    released_pins: List[ReleasedPin] = Field(default_factory=list)
    legs: List[Leg] = Field(default_factory=list)
    route_geojson: Optional[RouteGeometry] = None
    total_distance_km: float
    total_travel_minutes: int
    total_stay_minutes: int
    #: When the day actually runs, "HH:MM", from the first arrival to the
    #: last departure.
    starts_at: Optional[str] = None
    ends_at: Optional[str] = None
    #: Set when the day is a one-day route the traveller chose: it keeps the
    #: route's own order and is not re-planned.
    route_id: Optional[str] = None
    route_kind: Optional[str] = None
    route_title: Optional[str] = None
    #: The day's own hours, "HH:MM", as the plan used them.
    hours_start: Optional[str] = None
    hours_end: Optional[str] = None
    #: How far the last stop ends past `hours_end`, when the traveller
    #: lengthened a stay and the day runs on.
    late_by_minutes: int = 0
    #: The trips from the hotel to the first stop and back from the last,
    #: with "hotel" as the hotel's id. Empty without a hotel.
    hotel_legs: List[Leg] = Field(default_factory=list)
    #: Things the traveller should know about the day ("no restaurant near
    #: this day for lunch").
    notes: List[str] = Field(default_factory=list)



RouteKind = Literal["neighbourhood", "signature", "hike", "daytrip"]


class DayRoute(BaseModel):
    """A ready-made day: a walk through one neighbourhood, a named walk, or a hike.

    `neighbourhood` routes are built from the city's places by the planner;
    `signature` walks and `hike`s are written by hand, with their facts
    taken from the source they link to.
    """

    id: str
    kind: RouteKind
    title: str
    summary: str
    distance_km: float
    #: As the source gives it ("2-3 h"), or the planner's own estimate.
    duration_text: str
    #: How far the place is from the city, for day trips ("About 1 h by train").
    from_city: Optional[str] = None
    difficulty: Optional[str] = None
    getting_there: Optional[str] = None
    #: Closures or conditions worth knowing before setting out.
    alert: Optional[str] = None
    source_name: Optional[str] = None
    source_url: Optional[str] = None
    #: A line about a stop, by poi id.
    stop_notes: Dict[str, str] = Field(default_factory=dict)
    day: DayPlan


class RoutesResponse(BaseModel):
    city: str
    routes: List[DayRoute]

class ItineraryMeta(BaseModel):
    """How the itinerary was produced — useful for debugging and for showing
    that the route was solved rather than generated."""

    num_pois_in_dataset: int
    num_candidate_pois: int
    num_scheduled_pois: int
    num_skipped_pois: int
    clustering_method: str
    tsp_method_per_day: Dict[int, str]
    #: Where travel times came from: real routing, or a straight-line
    #: estimate. Reported so the UI can say which, rather than implying a
    #: precision the numbers may not have.
    travel_source: str
    travel_profile: str
    #: Which parser read the request: "claude", "mock" (no key configured),
    #: "mock_fallback" (a key is set but the Claude call failed) or "none"
    #: (no text: the trip was set entirely through explicit choices). Reported
    #: because a fallback is otherwise indistinguishable from a working parse.
    nlu_source: str = "mock"
    #: Where the POIs came from: "local_dataset", "google_places", or
    #: "provided" when the caller passed its own (tests, scripts).
    poi_source: str = "local_dataset"
    #: The city the POIs cover.
    poi_city: str = ""


class PlaceSummary(BaseModel):
    """A candidate the traveller can add, for the add-a-place search."""

    poi_id: str
    name: str
    lat: float
    lng: float
    category: str
    district: str
    opening_hours: str
    hours_estimated: bool
    price_tier: str
    tags: List[str]
    google_place_id: Optional[str] = None
    rating: Optional[float] = None
    rating_count: Optional[int] = None
    avg_stay_minutes: int = 60


class PlacesResponse(BaseModel):
    city: str
    source: str
    places: List[PlaceSummary]


class PhotoResponse(BaseModel):
    """One photo of a place, ready to show with the credit Google requires."""

    #: A short-lived image URL from Google; fetched fresh for every request.
    photo_uri: str
    author_name: Optional[str] = None
    author_uri: Optional[str] = None
    #: Where the traveller can see the photo on Google Maps.
    maps_uri: Optional[str] = None


class TransitStep(BaseModel):
    """One part of a hop: a walk, or a ride on one line."""

    kind: str  # "walk" or "transit"
    minutes: int
    meters: int = 0
    line_name: Optional[str] = None
    line_short: Optional[str] = None
    #: Hex colours as the operator publishes them, for a line badge.
    line_color: Optional[str] = None
    line_text_color: Optional[str] = None
    #: "SUBWAY", "BUS", "RAIL", "TRAM" and so on.
    vehicle_type: Optional[str] = None
    vehicle_name: Optional[str] = None
    from_stop: Optional[str] = None
    to_stop: Optional[str] = None
    stop_count: Optional[int] = None
    headsign: Optional[str] = None
    depart_text: Optional[str] = None
    arrive_text: Optional[str] = None


class TransitRoute(BaseModel):
    minutes: int
    steps: List[TransitStep]


class TravellerTally(BaseModel):
    """How the plan treats one traveller, so an unfair plan shows."""

    name: str
    is_you: bool = False
    #: Stops that match their interests or that they named.
    stops_for_them: int
    must_visit_total: int
    must_visit_placed: int
    #: Names of their must-sees the plan could not fit.
    missing: List[str] = Field(default_factory=list)


class ItineraryResponse(BaseModel):
    preferences: Preferences
    day_plans: List[DayPlan]
    meta: ItineraryMeta
    #: One row per traveller when there are companions; empty otherwise.
    travellers: List[TravellerTally] = Field(default_factory=list)
    #: What the group's preferences decided: pace, must-see conflicts.
    group_notes: List[str] = Field(default_factory=list)


ItineraryRequest.model_rebuild()


class GuideRequest(BaseModel):
    """A travel guide to read: its pasted text, or a link to it."""

    #: The trip's city: places are looked up there.
    city: str = Field(max_length=100)
    text: str = Field(default="", max_length=20000)
    url: Optional[str] = Field(default=None, max_length=2000)


class GuideMatch(BaseModel):
    #: The place as the guide names it.
    name: str
    #: What the guide says about it, in its own language; may be empty.
    tip: str = ""
    #: The Google place it names in the trip's city, or None if none was found.
    place: Optional[PlaceSummary] = None
    #: Why there is no place, when there is none.
    reason: Optional[str] = None
    #: Google's place has a name that shares nothing with the guide's: the
    #: traveller should check it is the place meant.
    uncertain: bool = False


class GuideResponse(BaseModel):
    city: str
    #: The city the guide seems to be about, as Claude read it; may be empty.
    guide_city: str = ""
    title: Optional[str] = None
    matches: List[GuideMatch]


class AgentTurn(BaseModel):
    """One earlier line of the conversation with the trip assistant."""

    role: Literal["user", "assistant"]
    content: str = Field(max_length=4000)


class AgentRequest(BaseModel):
    """A message to the trip assistant, with the trip as it stands.

    The server keeps no conversation: the client sends the recent turns and
    its current plan request each time, the same way `day_edits` travel.
    """

    message: str = Field(min_length=1, max_length=1000)
    plan: ItineraryRequest
    preferences: Optional[SavedPreferences] = None
    history: List[AgentTurn] = Field(default_factory=list, max_length=20)
    #: "preview" always answers with a what-if the client applies only on
    #: the traveller's say-so; "auto" lets the message decide.
    mode: Literal["auto", "preview"] = "auto"


class AgentStep(BaseModel):
    """One tool the assistant called, for the UI to show what it did."""

    tool: str
    arguments: Dict[str, Any] = Field(default_factory=dict)
    ok: bool
    summary: str
    #: Why a failed step failed, in a fixed vocabulary (see app.agent.tools.ToolError),
    #: with the day, place and hours it concerns when there are any.
    code: Optional[str] = None
    detail: Dict[str, Any] = Field(default_factory=dict)


class AgentResponse(BaseModel):
    sources: List[Dict[str,str]] = Field(default_factory=list)
    reply: str
    #: The plan request after the assistant's changes. The client adopts it
    #: as its own, so every later edit starts from what the assistant did.
    plan: ItineraryRequest
    #: The solve of `plan`; None only when it could not be solved.
    itinerary: Optional[ItineraryResponse] = None
    steps: List[AgentStep] = Field(default_factory=list)
    changed: bool = False
    #: A what-if: `plan` and `itinerary` show the change, but the client does
    #: not apply it until the traveller chooses to.
    preview: bool = False
    #: Positive server grant. A missing or false grant cannot trigger a client write.
    auto_apply: bool = False
    #: What the change does to the days, line by line.
    impact: List[str] = Field(default_factory=list)
    #: "answered", or "step_limit" when it ran out of tool rounds.
    stop_reason: str = "answered"
    model: str
    #: The trace of this turn, to look up in Grafana. `traceparent` is sent
    #: back on the requests that merge and save the change, so they join it.
    trace_id: Optional[str] = None
    traceparent: Optional[str] = None
    #: X-Request-Id of every gateway call, to find them in the gateway's logs.
    gateway_request_ids: List[str] = Field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    #: Model calls made this turn (each may have run several tools).
    rounds: int = 0
    #: Post-generation fact check: outcome pass|fixed|stripped|refused, the claims that
    #: failed, whether the reply was rewritten, what was removed. None when it is off.
    fact_check: Optional[Dict[str, Any]] = None
    #: A|B|C|D when the evidence stages match an ablation configuration (app/stages.py).
    evidence_stages: Optional[str] = None
    #: Evaluation only (TRAVEL_EVAL_OVERRIDES=true): every tool result the model saw this
    #: turn, so the ablation can measure unsupported claims against the same evidence.
    audit: Optional[List[str]] = None


# ---------------------------------------------------------------- shared trips


class TripCreate(BaseModel):
    plan: ItineraryRequest
    #: The name the creator goes by in the trip's history.
    author: str = Field(min_length=1, max_length=40)


class TripCreated(BaseModel):
    trip_id: str
    #: Whoever has this key can edit; the view key can only look.
    edit_key: str
    view_key: str
    version: int


class TripChange(BaseModel):
    """One saved version: who saved it and what it changed."""

    version: int
    author: str
    changes: List[str]


class TripState(BaseModel):
    trip_id: str
    version: int
    role: Literal["edit", "view"]
    #: The view-only key, for editors to share; None for viewers.
    view_key: Optional[str] = None
    plan: ItineraryRequest
    #: Versions after the one asked about (all of them when opening).
    changes: List[TripChange] = Field(default_factory=list)


class TripSave(BaseModel):
    plan: ItineraryRequest
    #: The version this edit was made on. Older than the current one is fine:
    #: the edit is merged in.
    base_version: int = Field(ge=1)
    author: str = Field(min_length=1, max_length=40)


class TripSaved(BaseModel):
    version: int
    #: The trip as saved: the client adopts it, merged edits included.
    plan: ItineraryRequest
    merged: bool = False
    #: Other people's edits that landed while this one was being made.
    theirs: List[TripChange] = Field(default_factory=list)
    #: This edit's changes that gave way to an earlier save of the same thing.
    conflicts: List[str] = Field(default_factory=list)


class PlanMerge(BaseModel):
    """Merge `mine` (made on `base`) into `theirs`, the way saves are merged."""

    base: ItineraryRequest
    mine: ItineraryRequest
    theirs: ItineraryRequest
    #: Who made `mine`, for the conflict messages.
    whose: Literal["your change", "the assistant's change"] = "your change"


class PlanMerged(BaseModel):
    plan: ItineraryRequest
    #: Things `mine` changed that `theirs` had changed differently; `theirs` kept.
    conflicts: List[str] = Field(default_factory=list)
