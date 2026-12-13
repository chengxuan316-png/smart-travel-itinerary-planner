"""One solve of a plan request, shared by the HTTP route and the trip assistant.

Raises domain errors only; turning them into HTTP status codes is the route's
job, and the assistant turns them into text the model can act on.
"""

import time

from app import telemetry
from app.api.schemas import ItineraryRequest, ItineraryResponse, PlaceSummary
from app.day_routes import catalog as day_routes
from app.models.poi import POI
from app.optimization.pipeline import build_itinerary


class PlanRequestError(ValueError):
    """The request names something that cannot be planned as asked."""


def solve_request(request: ItineraryRequest) -> ItineraryResponse:
    from app.metrics import SOLVES
    started = time.monotonic()
    outcome = "error"
    with telemetry.tracer.start_as_current_span("solver.solve") as span:
        span.set_attribute("trip.city", request.city or "")
        span.set_attribute("trip.days", request.days)
        try:
            response = _solve_request(request)
            outcome = "ok"
            return response
        except ValueError as error:
            outcome = type(error).__name__
            raise
        finally:
            SOLVES.labels(outcome).observe(time.monotonic() - started)


def _solve_request(request: ItineraryRequest) -> ItineraryResponse:
    route_days = []
    if request.route_days:
        if not request.city:
            raise PlanRequestError("Pick a city to use its routes.")
        routes = day_routes.find(request.city, request.route_days, request.travel_mode)
        missing = set(request.route_days) - {route.id for route in routes}
        if missing:
            raise PlanRequestError(
                "A route you picked is no longer available. Pick it again from the list."
            )
        route_days = [route.day for route in routes]
    return build_itinerary(
        request.text,
        request.days,
        start_date=request.start_date, rainy_days=request.rainy_days,
        day_edits=request.day_edits,
        city=request.city,
        travel_mode=request.travel_mode,
        overrides=request.overrides,
        removed=request.removed,
        added=request.added,
        extra_places=request.extra_places,
        route_days=route_days,
        stay_minutes=request.stay_minutes,
        bookings=request.bookings,
        day_assignments=request.day_assignments,
        companions=request.companions,
        day_hours=request.day_hours,
        hotel=request.hotel,
        meals=request.meals,
    )


def place_summary(poi: POI) -> PlaceSummary:
    return PlaceSummary(
        poi_id=poi.id,
        name=poi.name,
        lat=poi.lat,
        lng=poi.lng,
        category=poi.category,
        district=poi.district,
        opening_hours=poi.opening_hours,
        hours_estimated=poi.hours_estimated,
        price_tier=poi.price_tier,
        tags=poi.tags,
        google_place_id=poi.google_place_id,
        rating=poi.rating,
        rating_count=poi.rating_count,
        avg_stay_minutes=poi.avg_stay_minutes,
    )
