"""End-to-end itinerary construction.

The only module that reaches across the NLU, candidate, and optimization
layers. Keeping the orchestration here means every other module stays
independently testable, and the HTTP layer stays a thin adapter.

    free text -> preferences -> candidates -> days -> ordered stops
"""

from typing import Dict, List, Optional, Sequence

from app.api.schemas import (
    DayEdit,
    DayPlan,
    ItineraryMeta,
    Leg,
    PlaceSummary,
    PreferenceOverrides,
    ItineraryResponse,
    ReleasedPin,
    RouteGeometry,
    SkippedStop,
    Stop,
)
from app.candidates.filter import filter_pois, is_must_visit
from app.optimization.distance import haversine_km
from app.models.hours import format_minutes
from app.models.poi import POI
from app.models.preferences import Preferences
from app.nlu.parser import parse_with_source
from app.places.provider import places_for_city
from app.optimization.clustering import cluster_by_day, dominant_district
from app.optimization.travel import (
    SOURCE_ESTIMATE,
    build_travel_matrices,
    leg_mode,
    path_totals,
)
from app.optimization.schedule import (
    EMPTY_ARRANGEMENT,
    DayArrangement,
    ScheduledStop,
    schedule_day,
)

CLUSTERING_METHOD = "kmeans"


def _arrangements(
    day_edits: Sequence[DayEdit], clustered: Dict[int, List[POI]]
) -> Dict[int, DayArrangement]:
    """Turn the traveller's edits into per-day arrangements.

    Edits are matched against the day they were made on and filtered to the
    stops actually in it. A pin naming something that is no longer in that
    day — because the request changed and the days regrouped — is dropped
    rather than constraining a solve it no longer describes.
    """
    arrangements: Dict[int, DayArrangement] = {}
    for edit in day_edits:
        day_pois = clustered.get(edit.day_index)
        if not day_pois:
            continue

        present = {poi.id for poi in day_pois}
        order = [poi_id for poi_id in edit.order if poi_id in present]
        # Kept in the order the client sent them, which is the order they
        # were placed: it decides which pin gives way if they conflict.
        in_order = set(order)
        pinned = [poi_id for poi_id in dict.fromkeys(edit.pinned) if poi_id in in_order]
        if pinned:
            arrangements[edit.day_index] = DayArrangement(
                order=order, pinned=tuple(pinned)
            )
    return arrangements


def _to_stop(scheduled: ScheduledStop, order_index: int, pinned: bool) -> Stop:
    poi = scheduled.poi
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
        arrival_time=format_minutes(scheduled.arrival_minute),
        departure_time=format_minutes(scheduled.departure_minute),
        pinned=pinned,
        hours_estimated=poi.hours_estimated,
        google_place_id=poi.google_place_id,
    )


def _to_skipped(poi: POI, preferences: Preferences) -> SkippedStop:
    """Explain why a stop did not make the day."""
    window = poi.opening_window()
    day_start = format_minutes(preferences.day_start_minute)
    day_end = format_minutes(preferences.day_end_minute)

    usable = window.clipped_to(
        preferences.day_start_minute, preferences.day_end_minute
    )
    if usable.closes_minute - usable.opens_minute < poi.avg_stay_minutes:
        reason = (
            f"open {poi.opening_hours}, which leaves too little of a "
            f"{day_start}-{day_end} day for a {poi.avg_stay_minutes} minute visit"
        )
    else:
        reason = f"no time left in the {day_start}-{day_end} day"

    return SkippedStop(
        poi_id=poi.id,
        name=poi.name,
        opening_hours=poi.opening_hours,
        reason=reason,
    )


def _to_displaced(poi: POI, held: List[ScheduledStop]) -> SkippedStop:
    """Explain a stop the solver gave up to keep the traveller's pins.

    Names the pins but not their rank: once stops ahead of a pin are
    dropped, its displayed position no longer matches where it was placed.
    """
    names = ", ".join(stop.poi.name for stop in held)
    around = f"pinned {names}" if len(held) == 1 else f"your pinned stops ({names})"
    return SkippedStop(
        poi_id=poi.id,
        name=poi.name,
        opening_hours=poi.opening_hours,
        reason=(
            f"dropped to keep the order you set around {around} - "
            f"release the pin to bring it back"
        ),
    )


def _to_released(poi: POI, arrangement: DayArrangement) -> ReleasedPin:
    """Explain why a pin was let go."""
    rank = (arrangement.rank_of(poi.id) or 0) + 1
    others = " your other pins" if len(arrangement.pinned) > 1 else ""
    return ReleasedPin(
        poi_id=poi.id,
        name=poi.name,
        reason=(
            f"couldn't hold it as stop {rank}: its hours ({poi.opening_hours}) "
            f"don't fit there alongside{others or ' the rest of the day'}, "
            f"so the pin was released"
        ),
    )


def _route_geometry(ordered: List[POI]) -> Optional[RouteGeometry]:
    """GeoJSON line for a day, or None when there is nothing to draw.

    A LineString needs at least two positions, so a single-stop day gets no
    geometry — the frontend still renders its marker.
    """
    if len(ordered) < 2:
        return None
    return RouteGeometry(coordinates=[[poi.lng, poi.lat] for poi in ordered])


class InvalidOverridesError(ValueError):
    """The traveller's corrections do not form a valid set of preferences."""


def _apply_overrides(
    preferences: Preferences,
    city: Optional[str],
    overrides: Optional[PreferenceOverrides],
    added: Sequence[str],
) -> Preferences:
    """The parse, corrected by what the traveller set explicitly.

    Rebuilt through the model so a corrected day window is validated like a
    parsed one.
    """
    fields = preferences.model_dump()
    if city and city.strip():
        fields["city"] = city.strip()
    if overrides is not None:
        fields.update(overrides.model_dump(exclude_none=True))
    if added:
        # An id matches only its own POI through the filter's term matching.
        fields["must_visit"] = list(dict.fromkeys([*fields["must_visit"], *added]))
    try:
        return Preferences(**fields)
    except ValueError as error:
        # A day ending before it starts, typically: one bound overridden
        # against a parsed other. The traveller can fix it, so say so.
        raise InvalidOverridesError(f"Those settings don't work together: {error}") from error


def _from_summary(place: PlaceSummary) -> POI:
    """A place the traveller added by search, as a candidate POI."""
    return POI(
        id=place.poi_id,
        name=place.name,
        lat=place.lat,
        lng=place.lng,
        district=place.district,
        category=place.category,
        tags=place.tags,
        opening_hours=place.opening_hours,
        avg_stay_minutes=place.avg_stay_minutes,
        price_tier=place.price_tier,
        hours_estimated=place.hours_estimated,
        google_place_id=place.google_place_id,
        rating=place.rating,
        rating_count=place.rating_count,
    )


def _legs(day_stops, position: Dict[str, int], matrix, profile: str) -> List[Leg]:
    legs = []
    for here, there in zip(day_stops, day_stops[1:]):
        a, b = position[here.poi.id], position[there.poi.id]
        legs.append(
            Leg(
                from_poi_id=here.poi.id,
                to_poi_id=there.poi.id,
                mode=leg_mode(matrix, a, b, profile),
                minutes=round(matrix.minutes[a][b]),
                km=round(matrix.kilometres[a][b], 2),
            )
        )
    return legs


def build_itinerary(
    text: str,
    days: int,
    pois: Optional[List[POI]] = None,
    day_edits: Sequence[DayEdit] = (),
    city: Optional[str] = None,
    travel_mode: str = "walking",
    overrides: Optional[PreferenceOverrides] = None,
    removed: Sequence[str] = (),
    added: Sequence[str] = (),
    extra_places: Sequence[PlaceSummary] = (),
    route_days: Sequence[DayPlan] = (),
) -> ItineraryResponse:
    """Turn a free-text request into a solved, day-by-day itinerary.

    `pois` can be supplied to run against a different dataset; it defaults
    to the configured one. `day_edits` carries the traveller's own
    rearrangements, which are re-applied on top of a fresh solve. `city`,
    `overrides`, `removed` and `added` are the traveller's explicit choices
    and win over anything parsed from `text`.

    `route_days` are ready-made days (one-day routes) the traveller chose:
    each takes one of the `days` as it is, after the planned days, and its
    places are not planned again.
    """
    parsed, nlu_source = parse_with_source(text, days=days)
    preferences = _apply_overrides(parsed, city, overrides, added)

    # The city decides the dataset: the curated one for its own city, live
    # data for any other. Raises PlacesError rather than planning the wrong
    # city. Callers that pass `pois` (tests, scripts) skip the lookup.
    if pois is not None:
        dataset, poi_source, poi_city = pois, "provided", preferences.city
    else:
        places = places_for_city(preferences.city)
        dataset, poi_source, poi_city = places.pois, places.source, places.city
    if extra_places:
        known = {poi.id for poi in dataset}
        dataset = list(dataset) + [
            _from_summary(place) for place in extra_places if place.poi_id not in known
        ]
    route_days = list(route_days)[: preferences.days]
    planned_days = preferences.days - len(route_days)
    gone = set(removed) | {stop.poi_id for day in route_days for stop in day.stops}
    if gone:
        dataset = [poi for poi in dataset if poi.id not in gone]
    candidates = filter_pois(dataset, preferences)
    clustered = (
        cluster_by_day(candidates, planned_days, preferences) if planned_days > 0 else {}
    )

    day_plans: List[DayPlan] = []
    tsp_methods: Dict[int, str] = {}
    travel_sources: set = set()
    scheduled = 0
    skipped_total = 0

    arrangements = _arrangements(day_edits, clustered)

    day_order = sorted(clustered)
    # Fetched together: the round trips are independent, and doing them one
    # day at a time dominated the response.
    matrices = build_travel_matrices(
        [[(poi.lat, poi.lng) for poi in clustered[day]] for day in day_order],
        profile=travel_mode,
    )

    for day_index, matrix in zip(day_order, matrices):
        day_pois = clustered[day_index]

        # Solved against the clock, not just distance: a stop has to be
        # reachable while it is open and while the day is still running.
        arrangement = arrangements.get(day_index, EMPTY_ARRANGEMENT)
        day = schedule_day(day_pois, matrix, preferences, arrangement)
        ordered = day.pois
        released_ids = {poi.id for poi in day.released_pins}
        held = set(arrangement.pinned) - released_ids
        held_stops = [stop for stop in day.stops if stop.poi.id in held]
        displaced_ids = {poi.id for poi in day.displaced_by_pins}

        position = {poi.id: index for index, poi in enumerate(day_pois)}
        solved_order = [position[poi.id] for poi in ordered]
        distance_km, _ = path_totals(matrix, solved_order)

        tsp_methods[day_index] = day.method
        travel_sources.add(matrix.source)
        scheduled += len(ordered)
        skipped_total += len(day.dropped)

        day_plans.append(
            DayPlan(
                day_index=day_index,
                district_label=dominant_district(ordered),
                stops=[
                    _to_stop(stop, i, stop.poi.id in held)
                    for i, stop in enumerate(day.stops)
                ],
                skipped=[
                    _to_displaced(poi, held_stops)
                    if poi.id in displaced_ids and held_stops
                    else _to_skipped(poi, preferences)
                    for poi in day.dropped
                ],
                released_pins=[
                    _to_released(poi, arrangement) for poi in day.released_pins
                ],
                legs=_legs(day.stops, position, matrix, travel_mode),
                route_geojson=_route_geometry(ordered),
                total_distance_km=round(distance_km, 2),
                total_travel_minutes=round(day.travel_minutes),
                total_stay_minutes=sum(poi.avg_stay_minutes for poi in ordered),
                starts_at=(
                    format_minutes(day.stops[0].arrival_minute) if day.stops else None
                ),
                ends_at=(
                    format_minutes(day.stops[-1].departure_minute)
                    if day.stops
                    else None
                ),
            )
        )

    # Must-visits the days had no room for at all: said, not silently lost.
    placed = {poi.id for pois in clustered.values() for poi in pois}
    homeless = [
        poi for poi in candidates if poi.id not in placed and is_must_visit(poi, preferences)
    ]
    for poi in homeless:
        nearest = min(
            day_plans,
            key=lambda d: min(
                (haversine_km(poi.lat, poi.lng, s.lat, s.lng) for s in d.stops), default=1e9
            ),
            default=None,
        )
        if nearest is not None:
            nearest.skipped.append(
                SkippedStop(
                    poi_id=poi.id,
                    name=poi.name,
                    opening_hours=poi.opening_hours,
                    reason=(
                        f"Every day already holds {preferences.daily_intensity_cap} places you "
                        "asked for. Pick a busier pace or add a day to fit it."
                    ),
                )
            )

    # The chosen routes, as laid out, after the planned days.
    next_index = max((d.day_index for d in day_plans), default=0) + 1
    for offset, route_day in enumerate(route_days):
        day_plans.append(route_day.model_copy(update={"day_index": next_index + offset}))
        scheduled += len(route_day.stops)

    return ItineraryResponse(
        preferences=preferences,
        day_plans=day_plans,
        meta=ItineraryMeta(
            num_pois_in_dataset=len(dataset),
            num_candidate_pois=len(candidates),
            num_scheduled_pois=scheduled,
            num_skipped_pois=skipped_total,
            clustering_method=CLUSTERING_METHOD,
            tsp_method_per_day=tsp_methods,
            # If any day fell back, report the itinerary as estimated —
            # claiming routed precision for a mixed result would overstate it.
            travel_source=(
                SOURCE_ESTIMATE
                if not travel_sources or SOURCE_ESTIMATE in travel_sources
                else sorted(travel_sources)[0]
            ),
            travel_profile=travel_mode,
            nlu_source=nlu_source,
            poi_source=poi_source,
            poi_city=poi_city,
        ),
    )
