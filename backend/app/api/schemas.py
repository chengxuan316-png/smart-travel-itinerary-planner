"""Request and response models for the itinerary API.

These are the wire contract with the frontend. `frontend/src/types/itinerary.ts`
mirrors them.
"""

from typing import Dict, List, Optional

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


class DayPlan(BaseModel):
    day_index: int
    district_label: str
    stops: List[Stop]
    skipped: List[SkippedStop] = Field(default_factory=list)
    released_pins: List[ReleasedPin] = Field(default_factory=list)
    route_geojson: Optional[RouteGeometry] = None
    total_distance_km: float
    total_travel_minutes: int
    total_stay_minutes: int
    #: When the day actually runs, "HH:MM", from the first arrival to the
    #: last departure.
    starts_at: Optional[str] = None
    ends_at: Optional[str] = None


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
    #: Which parser read the request: "claude", "mock" (no key configured)
    #: or "mock_fallback" (a key is set but the Claude call failed). Reported
    #: because a fallback is otherwise indistinguishable from a working parse.
    nlu_source: str = "mock"
    #: Where the POIs came from: "local_dataset", "google_places", or
    #: "provided" when the caller passed its own (tests, scripts).
    poi_source: str = "local_dataset"
    #: The city the POIs cover.
    poi_city: str = ""


class ItineraryResponse(BaseModel):
    preferences: Preferences
    day_plans: List[DayPlan]
    meta: ItineraryMeta
