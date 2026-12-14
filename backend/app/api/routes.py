from typing import Optional

from fastapi import APIRouter, Header, HTTPException

from app import stages

from app.agent import assistant
from app.api.schemas import (
    AgentRequest,
    AgentResponse,
    ItineraryRequest,
    ItineraryResponse,
    PhotoResponse,
    TransitRoute,
    PlaceSummary,
    PlacesResponse,
    RoutesResponse,
    TravelMode,
    GuideMatch,
    GuideRequest,
    GuideResponse,
)
from app.day_routes import catalog as day_routes
from app.guides import extract as guide_extract
from app.guides import fetch as guide_fetch
from app.guides import resolve as guide_resolve
from app.llm import gateway
from app.optimization.distance import haversine_km
from app.optimization.clustering import InsufficientCandidatesError
from app.api.planning import PlanRequestError, place_summary, solve_request
from app.optimization.pipeline import InvalidOverridesError
from app.places import google_photos, google_places, google_routes
from app.places.provider import (
    PlacesUnavailableError,
    UnsupportedCityError,
    places_for_city,
)

router = APIRouter(prefix="/api")


@router.get("/health")
def health() -> dict:
    """Liveness, plus what this process is running, so an evaluation can refuse to
    measure a stale build (evaluation/agent_v2/run.py compares both with the checkout)."""
    from app.agent.tools import TOOLS
    from app.venue_rules import CATALOG_SHA256, code_digest
    default = stages.default()
    return {"status": "ok", "build": {"catalog": CATALOG_SHA256, "tools": sorted(TOOLS), "code": code_digest()},
            "evidence": {"coverage": default.coverage, "fact_check": default.fact_check,
                         "eval_overrides": stages.overrides_allowed()}}


@router.post("/itinerary", response_model=ItineraryResponse)
def create_itinerary(request: ItineraryRequest) -> ItineraryResponse:
    """Solve an itinerary for a free-text request."""
    try:
        return solve_request(request)
    except PlanRequestError as error:
        raise HTTPException(status_code=422, detail=str(error))
    except InsufficientCandidatesError as error:
        # The request is well-formed but unsatisfiable — the filters left
        # too few places to fill the requested days.
        raise HTTPException(status_code=422, detail=str(error))
    except InvalidOverridesError as error:
        raise HTTPException(status_code=422, detail=str(error))
    except UnsupportedCityError as error:
        # Well-formed, but for a city this deployment cannot plan.
        raise HTTPException(status_code=422, detail=str(error))
    except PlacesUnavailableError as error:
        # The upstream place data failed, not the request.
        raise HTTPException(status_code=502, detail=str(error))


_summary = place_summary


@router.post("/agent", response_model=AgentResponse)
def ask_assistant(request: AgentRequest,
                  x_eval_config: Optional[str] = Header(default=None)) -> AgentResponse:
    """One message to the trip assistant: it edits the plan with tools and
    the solver re-plans. Needs the LLM gateway.

    X-Eval-Config (A|B|C|D) picks the evidence stages for an ablation run; it is honoured
    only when TRAVEL_EVAL_OVERRIDES=true (app/stages.py)."""
    try:
        token = stages.use(x_eval_config)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    try:
        return _ask(request)
    finally:
        stages.reset(token)


def _ask(request: AgentRequest) -> AgentResponse:
    if not gateway.is_configured():
        raise HTTPException(
            status_code=422,
            detail="The trip assistant needs the LLM gateway: set LLM_GATEWAY_URL and "
                   "LLM_GATEWAY_KEY in backend/.env.",
        )
    if not request.plan.city:
        raise HTTPException(status_code=422, detail="Pick a city before asking the assistant.")
    try:
        return assistant.run(request)
    except gateway.GatewayAuthError:
        raise HTTPException(status_code=502, detail="The LLM gateway rejected this app's key.")
    except gateway.GatewayRateLimited as error:
        raise _rate_limited(error)
    except gateway.GatewayBadRequest as error:
        if error.code == "request_exceeds_rate_limit":
            raise HTTPException(
                status_code=400,
                detail="This request is too large for the assistant's per-minute token limit. "
                       "Try a shorter conversation or ask for less at once.",
            )
        # Most often a model without function calling behind AGENT_MODEL.
        raise HTTPException(
            status_code=502,
            detail=f"The model refused the request ({error}). Its model needs function calling.",
        )
    except gateway.GatewayError as error:
        raise HTTPException(status_code=502, detail=f"Could not reach the assistant: {error}")


#: A guide's place farther than this from the city's places is somewhere else.
GUIDE_MAX_KM_FROM_CITY = 60.0


@router.post("/guide", response_model=GuideResponse)
def read_guide(request: GuideRequest) -> GuideResponse:
    """The places a pasted guide (or its link) names, found on Google in the trip's city."""
    title = None
    text = request.text.strip()
    if request.url and not text:
        try:
            text, title = guide_fetch.read_link(request.url)
        except guide_fetch.GuideLinkError as error:
            raise HTTPException(status_code=422, detail=str(error))
    if not text:
        raise HTTPException(status_code=422, detail="Paste a guide's text or a link to it.")
    if not google_places.is_available():
        raise HTTPException(
            status_code=503,
            detail="Finding a guide's places needs a Google Places key (GOOGLE_PLACES_API_KEY).",
        )
    try:
        reading = guide_extract.read_guide(text)
        city = places_for_city(request.city)
    except guide_extract.GuideUnavailableError as error:
        raise HTTPException(status_code=503, detail=str(error))
    except UnsupportedCityError as error:
        raise HTTPException(status_code=422, detail=str(error))
    except PlacesUnavailableError as error:
        raise HTTPException(status_code=502, detail=str(error))

    pois = city.pois
    centre = (
        (sorted(p.lat for p in pois)[len(pois) // 2], sorted(p.lng for p in pois)[len(pois) // 2])
        if pois
        else None
    )
    matches = []
    for place, poi in guide_resolve.resolve(reading.places, request.city):
        if poi is None:
            matches.append(GuideMatch(name=place.name, tip=place.tip, reason="Not found on Google Maps"))
        elif centre and haversine_km(centre[0], centre[1], poi.lat, poi.lng) > GUIDE_MAX_KM_FROM_CITY:
            matches.append(
                GuideMatch(name=place.name, tip=place.tip, reason=f"Not in {request.city.split(',')[0]}")
            )
        else:
            matches.append(
                GuideMatch(
                    name=place.name,
                    tip=place.tip,
                    place=_summary(poi),
                    uncertain=not guide_resolve.names_agree(place, poi.name),
                )
            )
    return GuideResponse(city=request.city, guide_city=reading.city, title=title, matches=matches)


@router.get("/routes", response_model=RoutesResponse)
def list_routes(city: str, mode: TravelMode = "walking") -> RoutesResponse:
    """One-day routes for a city: named walks and hikes, then neighbourhood walks."""
    try:
        return RoutesResponse(city=city, routes=day_routes.routes_for_city(city, mode))
    except UnsupportedCityError as error:
        raise HTTPException(status_code=422, detail=str(error))
    except PlacesUnavailableError as error:
        raise HTTPException(status_code=502, detail=str(error))


@router.get("/places/search", response_model=PlacesResponse)
def search_places(city: str, q: str) -> PlacesResponse:
    """Find any place in the city by name, for the traveller to add."""
    if not google_places.is_available():
        raise HTTPException(
            status_code=422,
            detail="Searching for your own places needs GOOGLE_PLACES_API_KEY in backend/.env.",
        )
    try:
        found = google_places.search_places(q, city)
    except google_places.PlacesApiError as error:
        raise HTTPException(status_code=502, detail=f"Couldn't search Google Places: {error}")
    return PlacesResponse(city=city, source="google_places", places=[_summary(p) for p in found])


@router.get("/places", response_model=PlacesResponse)
def list_places(city: str) -> PlacesResponse:
    """Every candidate in a city, for the add-a-place search.

    Uses the same source as planning (and, for live cities, the same cache),
    so a place found here is one the planner can schedule.
    """
    try:
        places = places_for_city(city)
    except UnsupportedCityError as error:
        raise HTTPException(status_code=422, detail=str(error))
    except PlacesUnavailableError as error:
        raise HTTPException(status_code=502, detail=str(error))
    return PlacesResponse(
        city=places.city,
        source=places.source,
        places=[
            _summary(poi) for poi in sorted(places.pois, key=lambda p: p.name.lower())
        ],
    )


@router.get("/photos/{place_id}", response_model=PhotoResponse)
def place_photo(place_id: str, w: int = 480) -> PhotoResponse:
    """A place's first photo, by Google place id, with its required credit.

    Fetched fresh on every call (photo names may not be cached); 404 when
    there is no photo, so the client keeps its fallback tile.
    """
    if not google_photos.valid_place_id(place_id):
        raise HTTPException(status_code=422, detail="Not a Google place id.")
    if not google_photos.is_available():
        raise HTTPException(status_code=404, detail="Place photos are not enabled.")
    photo = google_photos.fetch_photo(place_id, w)
    if photo is None:
        raise HTTPException(status_code=404, detail="No photo for this place.")
    return PhotoResponse(**photo)


@router.get("/city-photo", response_model=PhotoResponse)
def city_photo(city: str, w: int = 800) -> PhotoResponse:
    """A photo of a city for the home screen, with its required credit."""
    if not google_photos.is_available():
        raise HTTPException(status_code=404, detail="Place photos are not enabled.")
    photo = google_photos.fetch_city_photo(city, w)
    if photo is None:
        raise HTTPException(status_code=404, detail="No photo for this city.")
    return PhotoResponse(**photo)


@router.get("/transit", response_model=TransitRoute)
def transit(
    from_lat: float, from_lng: float, to_lat: float, to_lng: float, at: str = "10:00"
) -> TransitRoute:
    """Step-by-step transit for one hop, asked when the traveller opens it."""
    for lat, lng in ((from_lat, from_lng), (to_lat, to_lng)):
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            raise HTTPException(status_code=422, detail="Coordinates out of range.")
    if not google_routes.is_available():
        raise HTTPException(
            status_code=422,
            detail="Transit directions need GOOGLE_PLACES_API_KEY with the Routes API enabled.",
        )
    try:
        route = google_routes.transit_route(from_lat, from_lng, to_lat, to_lng, at)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    except google_routes.RoutesApiError as error:
        raise HTTPException(status_code=502, detail=str(error))
    if route is None:
        raise HTTPException(status_code=404, detail="Google has no transit route for this hop.")
    return TransitRoute(**route)


def _rate_limited(error: gateway.GatewayRateLimited) -> HTTPException:
    """A 429 the page can act on: how long to wait, or that waiting will not help.

    The wait goes in the body as well as the header: the page runs on another
    origin and cannot read Retry-After unless CORS exposes it.
    """
    if error.out_of_credit:
        return HTTPException(status_code=429, detail={
            "message": "The assistant's gateway key is out of credit. Top it up to keep using the assistant.",
            "retry_after": None,
        })
    wait = error.retry_after
    return HTTPException(
        status_code=429,
        detail={
            "message": "The assistant is busy right now (too many requests on its key)."
                       + (f" Try again in {wait} s." if wait else " Try again shortly."),
            "retry_after": wait,
        },
        headers={"Retry-After": str(wait)} if wait else None,
    )
