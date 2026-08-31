"""End-to-end itinerary construction.

The only module that reaches across the NLU, candidate, and optimization
layers. Keeping the orchestration here means every other module stays
independently testable, and the HTTP layer stays a thin adapter.

    free text -> preferences -> candidates -> days -> ordered stops
"""

from typing import Dict, List, Optional

from app.api.schemas import (
    DayPlan,
    ItineraryMeta,
    ItineraryResponse,
    RouteGeometry,
    Stop,
)
from app.candidates.filter import filter_pois
from app.config import settings
from app.models.poi import POI, load_pois
from app.nlu.mock_parser import parse_preferences
from app.optimization.clustering import cluster_by_day, dominant_district
from app.optimization.travel import (
    SOURCE_ESTIMATE,
    build_travel_matrices,
    path_totals,
)
from app.optimization.tsp import order_route

CLUSTERING_METHOD = "kmeans"


def _to_stop(poi: POI, order_index: int) -> Stop:
    return Stop(
        poi_id=poi.id,
        name=poi.name,
        lat=poi.lat,
        lng=poi.lng,
        district=poi.district,
        category=poi.category,
        tags=poi.tags,
        opening_hours=poi.opening_hours,
        avg_stay_minutes=poi.avg_stay_minutes,
        price_tier=poi.price_tier,
        order_index=order_index,
    )


def _route_geometry(ordered: List[POI]) -> Optional[RouteGeometry]:
    """GeoJSON line for a day, or None when there is nothing to draw.

    A LineString needs at least two positions, so a single-stop day gets no
    geometry — the frontend still renders its marker.
    """
    if len(ordered) < 2:
        return None
    return RouteGeometry(coordinates=[[poi.lng, poi.lat] for poi in ordered])


def build_itinerary(
    text: str, days: int, pois: Optional[List[POI]] = None
) -> ItineraryResponse:
    """Turn a free-text request into a solved, day-by-day itinerary.

    `pois` can be supplied to run against a different dataset; it defaults
    to the configured one.
    """
    dataset = pois if pois is not None else load_pois()

    preferences = parse_preferences(text, days=days)
    candidates = filter_pois(dataset, preferences)
    clustered = cluster_by_day(candidates, preferences.days, preferences)

    day_plans: List[DayPlan] = []
    tsp_methods: Dict[int, str] = {}
    travel_sources: set = set()
    scheduled = 0

    day_order = sorted(clustered)
    # Fetched together: the round trips are independent, and doing them one
    # day at a time dominated the response.
    matrices = build_travel_matrices(
        [[(poi.lat, poi.lng) for poi in clustered[day]] for day in day_order]
    )

    for day_index, matrix in zip(day_order, matrices):
        day_pois = clustered[day_index]

        # Solve on travel time, not straight-line distance: minutes are what
        # the traveller actually spends, and with real routing the two can
        # disagree sharply.
        ordered, _, method = order_route(day_pois, cost_matrix=matrix.minutes)

        position = {poi.id: index for index, poi in enumerate(day_pois)}
        solved_order = [position[poi.id] for poi in ordered]
        distance_km, travel_minutes = path_totals(matrix, solved_order)

        tsp_methods[day_index] = method
        travel_sources.add(matrix.source)
        scheduled += len(ordered)

        day_plans.append(
            DayPlan(
                day_index=day_index,
                district_label=dominant_district(ordered),
                stops=[_to_stop(poi, i) for i, poi in enumerate(ordered)],
                route_geojson=_route_geometry(ordered),
                total_distance_km=round(distance_km, 2),
                total_travel_minutes=round(travel_minutes),
                total_stay_minutes=sum(poi.avg_stay_minutes for poi in ordered),
            )
        )

    return ItineraryResponse(
        preferences=preferences,
        day_plans=day_plans,
        meta=ItineraryMeta(
            num_pois_in_dataset=len(dataset),
            num_candidate_pois=len(candidates),
            num_scheduled_pois=scheduled,
            clustering_method=CLUSTERING_METHOD,
            tsp_method_per_day=tsp_methods,
            # If any day fell back, report the itinerary as estimated —
            # claiming routed precision for a mixed result would overstate it.
            travel_source=(
                SOURCE_ESTIMATE
                if not travel_sources or SOURCE_ESTIMATE in travel_sources
                else sorted(travel_sources)[0]
            ),
            travel_profile=settings.travel_profile,
        ),
    )
