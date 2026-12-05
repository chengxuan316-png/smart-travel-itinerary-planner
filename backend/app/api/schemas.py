"""Request and response models for the itinerary API.

These are the wire contract with the frontend. `frontend/src/types/itinerary.ts`
mirrors them.
"""

from typing import Dict, List, Optional

from typing_extensions import Literal

from pydantic import BaseModel, Field

from app.models.preferences import Preferences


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


class ItineraryResponse(BaseModel):
    preferences: Preferences
    day_plans: List[DayPlan]
    meta: ItineraryMeta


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
