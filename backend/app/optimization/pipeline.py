"""End-to-end itinerary construction.

The only module that reaches across the NLU, candidate, and optimization
layers. Keeping the orchestration here means every other module stays
independently testable, and the HTTP layer stays a thin adapter.

    free text -> preferences -> candidates -> days -> ordered stops
"""

import math
import re
import statistics
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from app.api.schemas import (
    Booking,
    Companion,
    DayAssignment,
    DayEdit,
    DayHours,
    Hotel,
    Meals,
    DayPlan,
    ItineraryMeta,
    Leg,
    PlaceSummary,
    PreferenceOverrides,
    ItineraryResponse,
    ReleasedPin,
    RouteGeometry,
    TravellerTally,
    SkippedStop,
    Stop,
)
from app.candidates.filter import _matches_any, filter_pois, is_must_visit, within_budget
from app.candidates.group import YOU, Traveller, blend, fans_of, tally
from app.optimization.distance import haversine_km
from app.venue_rules import too_much_walking
from app.models.hours import format_minutes
from app.models.poi import POI
from app.models.preferences import Preferences
from app.nlu.parser import parse_with_source
from app.places import google_places
from app.places.provider import places_for_city
from app.optimization.clustering import cluster_by_day, dominant_district
from app.optimization.travel import (
    SOURCE_ESTIMATE,
    build_travel_matrices,
    leg_mode,
    path_totals,
    street_paths,
)
from app.optimization.schedule import (
    EMPTY_ARRANGEMENT,
    NO_RULES,
    DayArrangement,
    DayRules,
    ScheduledStop,
    day_bounds,
    schedule_day,
)

CLUSTERING_METHOD = "kmeans"

#: A meal may start this long either side of the time the traveller set.
MEAL_SLACK_MINUTES = 45
#: Where a meal is looked for around a day's stops: close first, then wider.
MEAL_RADII_KM = (1.2, 3.0)
#: Each kilometre from the day's centre costs this much rating when choosing.
MEAL_KM_COST = 0.25
#: What a meal can be. Not markets: Google's "markets" include antique and
#: flea markets, so a market cannot be trusted to feed anyone.
MEAL_CATEGORIES = {"lunch": ("restaurant",), "dinner": ("restaurant",)}
#: Bayesian prior for meal ratings: a 5.0 from three reviews is not a 4.6
#: from three thousand.
_PRIOR_RATING, _PRIOR_COUNT = 4.2, 200


#: Places further than this from where the trip is centred stay out of the
#: days unless the traveller asked for them: the reach is the larger of a
#: floor and a multiple of the typical candidate's distance. Without it a
#: handful of suburban temples became a day of their own, an hour out.
REACH_MIN_KM = 8.0
REACH_MEDIAN_FACTOR = 2.5


def _trip_centre(candidates: Sequence[POI], hotel: Optional[Hotel]) -> Tuple[float, float]:
    """The hotel, or the centre of the candidates weighted by how visited they are."""
    if hotel is not None:
        return hotel.lat, hotel.lng
    weights = [math.log1p(poi.rating_count or 0) + 1 for poi in candidates]
    total = sum(weights)
    return (
        sum(w * poi.lat for w, poi in zip(weights, candidates)) / total,
        sum(w * poi.lng for w, poi in zip(weights, candidates)) / total,
    )


def _within_reach(
    candidates: List[POI], preferences: Preferences, centre: Tuple[float, float], needed: int
) -> List[POI]:
    """Leave out stray far-off places, keeping anything the traveller asked for.

    Falls back to every candidate when trimming would leave too few to fill
    the days.
    """
    if not candidates:
        return candidates
    distance = {poi.id: haversine_km(poi.lat, poi.lng, *centre) for poi in candidates}
    reach = max(REACH_MIN_KM, REACH_MEDIAN_FACTOR * statistics.median(distance.values()))
    kept = [
        poi
        for poi in candidates
        if distance[poi.id] <= reach or is_must_visit(poi, preferences)
    ]
    return kept if len(kept) >= needed else candidates


def _weighted_rating(poi: POI) -> float:
    count = poi.rating_count or 0
    rating = poi.rating or _PRIOR_RATING
    return (rating * count + _PRIOR_RATING * _PRIOR_COUNT) / (count + _PRIOR_COUNT)


def _day_preferences(preferences: Preferences, hours: Optional[DayHours]) -> Preferences:
    if hours is None:
        return preferences
    return preferences.model_copy(
        update={"day_start_minute": hours.start_minute, "day_end_minute": hours.end_minute}
    )


def _day_caps(
    preferences: Preferences, hours_by_day: Mapping[int, DayHours], planned_days: int
) -> Dict[int, int]:
    """Stops per day, scaled by how long each day runs against the trip's own hours."""
    caps: Dict[int, int] = {}
    for day, hours in hours_by_day.items():
        if day > planned_days:
            continue
        share = (hours.end_minute - hours.start_minute) / preferences.day_length_minutes
        caps[day] = max(1, min(12, round(preferences.daily_intensity_cap * share)))
    return caps


def _place_bookings(
    clustered: Dict[int, List[POI]],
    bookings: Sequence[Booking],
    by_id: Mapping[str, POI],
    planned_days: int,
) -> Dict[int, Dict[str, int]]:
    """Move each booked stop onto the day it was booked for.

    Returns the bookings per day, poi id -> arrival minute. A booking for a
    place no longer in the trip, or for a route day, is let go.
    """
    booked: Dict[int, Dict[str, int]] = {}
    for booking in bookings:
        poi = by_id.get(booking.poi_id)
        if poi is None or booking.day_index > planned_days:
            continue
        for day_pois in clustered.values():
            day_pois[:] = [p for p in day_pois if p.id != poi.id]
        for day_booked in booked.values():
            day_booked.pop(poi.id, None)
        clustered.setdefault(booking.day_index, []).append(poi)
        booked.setdefault(booking.day_index, {})[poi.id] = booking.minute
    return booked


def _place_assignments(
    clustered: Dict[int, List[POI]],
    assignments: Sequence[DayAssignment],
    by_id: Mapping[str, POI],
    planned_days: int,
    booked: set,
) -> Dict[int, frozenset]:
    """Move each stop the traveller put on a day onto that day.

    Returns the ids kept on each day: they are not dropped while any schedule
    can hold them. A booked stop stays where its booking puts it; a stop no
    longer in the trip, or put on a route day, is let go.
    """
    kept: Dict[int, set] = {}
    for assignment in assignments:
        poi = by_id.get(assignment.poi_id)
        if poi is None or poi.id in booked or assignment.day_index > planned_days:
            continue
        for day_pois in clustered.values():
            day_pois[:] = [p for p in day_pois if p.id != poi.id]
        for day_kept in kept.values():
            day_kept.discard(poi.id)
        clustered.setdefault(assignment.day_index, []).append(poi)
        kept.setdefault(assignment.day_index, set()).add(poi.id)
    return {day: frozenset(ids) for day, ids in kept.items()}


def _open_for(poi: POI, earliest: int, latest: int) -> bool:
    """Whether a visit to `poi` can start somewhere in [earliest, latest]."""
    window = poi.opening_window()
    return window.opens_minute <= latest and window.closes_minute - poi.avg_stay_minutes >= earliest


def _choose_meal(
    pool: Sequence[POI],
    kind: str,
    earliest: int,
    latest: int,
    centre: Tuple[float, float],
    taken: set,
) -> Optional[POI]:
    """The best-rated place to eat near the day, open at the meal time."""
    options = [
        poi
        for poi in pool
        if poi.category in MEAL_CATEGORIES[kind]
        and poi.id not in taken
        and _open_for(poi, earliest, latest)
    ]
    for radius in MEAL_RADII_KM:
        near = [
            (haversine_km(poi.lat, poi.lng, *centre), poi)
            for poi in options
        ]
        near = [(km, poi) for km, poi in near if km <= radius]
        if near:
            return max(near, key=lambda pair: _weighted_rating(pair[1]) - MEAL_KM_COST * pair[0])[1]
    return None


def _plan_meals(
    clustered: Dict[int, List[POI]],
    meals: Meals,
    day_prefs: Mapping[int, Preferences],
    pool: Sequence[POI],
    booked: Mapping[int, Mapping[str, int]],
    find_more: Optional[Callable[[str], List[POI]]] = None,
    notes: Optional[Dict[int, List[str]]] = None,
) -> Dict[int, Dict[str, Tuple[str, int, int]]]:
    """Give each day its meals: poi id -> (kind, earliest, latest arrival).

    A place to eat the day already holds takes the meal; otherwise the
    best-rated one near the day's stops joins it. Meals do not count toward
    the day's number of stops. A meal outside the day's hours is skipped.
    """
    taken = {poi.id for day_pois in clustered.values() for poi in day_pois}
    planned: Dict[int, Dict[str, Tuple[str, int, int]]] = {}
    for day in sorted(clustered):
        day_pois = clustered[day]
        if not day_pois:
            continue
        prefs = day_prefs[day]
        centre = (
            sum(p.lat for p in day_pois) / len(day_pois),
            sum(p.lng for p in day_pois) / len(day_pois),
        )
        rules: Dict[str, Tuple[str, int, int]] = {}
        for kind, minute in (("lunch", meals.lunch_minute), ("dinner", meals.dinner_minute)):
            if minute is None or not (
                prefs.day_start_minute <= minute <= prefs.day_end_minute - 30
            ):
                continue
            earliest, latest = minute - MEAL_SLACK_MINUTES, minute + MEAL_SLACK_MINUTES
            meal = next(
                (
                    poi
                    for poi in day_pois
                    if poi.category in MEAL_CATEGORIES[kind]
                    and poi.id not in rules
                    and poi.id not in booked.get(day, {})
                    and _open_for(poi, earliest, latest)
                ),
                None,
            ) or _choose_meal(pool, kind, earliest, latest, centre, taken)
            if meal is None and find_more is not None:
                # The city's own list is short on places to eat: search the
                # day's neighbourhood itself.
                area = dominant_district(day_pois).split(" / ")[0]
                meal = _choose_meal(find_more(area), kind, earliest, latest, centre, taken)
            if meal is None:
                if notes is not None:
                    notes.setdefault(day, []).append(
                        f"No restaurant found near this day for {kind} around "
                        f"{format_minutes(minute)}. Add one with Add a place."
                    )
                continue
            if meal.id not in {p.id for p in day_pois}:
                day_pois.append(meal)
                taken.add(meal.id)
            rules[meal.id] = (kind, earliest, latest)
        planned[day] = rules
    return planned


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


def _to_stop(
    scheduled: ScheduledStop,
    order_index: int,
    pinned: bool,
    rules: DayRules = NO_RULES,
    meal_kinds: Optional[Mapping[str, str]] = None,
    default_stays: Optional[Mapping[str, int]] = None,
) -> Stop:
    poi = scheduled.poi
    default_stay = (default_stays or {}).get(poi.id, poi.avg_stay_minutes)
    return Stop(
        default_stay_minutes=default_stay,
        stay_set=poi.id in (default_stays or {}) and poi.id in rules.keep,
        booked=poi.id in rules.booked,
        meal=(meal_kinds or {}).get(poi.id),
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


def _duration(minutes: int) -> str:
    hours, rest = divmod(minutes, 60)
    if not hours:
        return f"{rest} min"
    return f"{hours} h" if not rest else f"{hours} h {rest} min"


def _to_skipped(
    poi: POI,
    preferences: Preferences,
    rules: DayRules = NO_RULES,
    bounds: Optional[Tuple[int, int]] = None,
    meal_kinds: Optional[Mapping[str, str]] = None,
) -> SkippedStop:
    """Explain why a stop did not make the day."""
    window = poi.opening_window()
    start, end = bounds or (preferences.day_start_minute, preferences.day_end_minute)
    # Named by the traveller's own hours; a late day says how late it may go.
    day_start = format_minutes(preferences.day_start_minute)
    day_end = format_minutes(preferences.day_end_minute)
    running_late = (
        f", even running until {format_minutes(end)}"
        if rules.may_run_late and end > preferences.day_end_minute
        else ""
    )

    booked = rules.booked.get(poi.id)
    meal = (meal_kinds or {}).get(poi.id)
    usable = window.clipped_to(start, end)
    if booked is not None:
        reason = (
            f"couldn't keep it at {format_minutes(booked)} alongside your other "
            "bookings this day - change one of the times"
        )
    elif meal:
        reason = f"couldn't fit {meal} here at the time you set without breaking the rest of the day"
    elif usable.closes_minute - usable.opens_minute < poi.avg_stay_minutes:
        reason = (
            f"open {poi.opening_hours}, which leaves too little of a "
            f"{day_start}-{day_end} day for a {poi.avg_stay_minutes} minute visit"
        )
    else:
        closes = usable.closes_minute
        if closes < end:
            # The place's closing time is what binds, not the day's end:
            # say so, since a shorter stay is then the way to fit it in.
            reason = (
                f"closes at {format_minutes(closes)}, so a {_duration(poi.avg_stay_minutes)} "
                f"visit has to start by {format_minutes(closes - poi.avg_stay_minutes)}, and the "
                "day is full until then. A shorter stay may fit it"
            )
        else:
            reason = f"no time left in the {day_start}-{day_end} day{running_late}"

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


def _draw_walks(day_plans: List[DayPlan], travel_mode: str) -> None:
    """Give each walking leg its line along the streets, all days at once.

    Only walks: a leg costed as transit gets no path, because a walking line
    is not where the train goes, and the map draws it as an arc instead.
    """
    if travel_mode != "walking":
        return
    walks = []
    for day in day_plans:
        where = {stop.poi_id: (stop.lat, stop.lng) for stop in day.stops}
        for leg in day.legs:
            if leg.mode == "walk" and leg.from_poi_id in where and leg.to_poi_id in where:
                walks.append((leg, (where[leg.from_poi_id], where[leg.to_poi_id])))
    paths = street_paths([hop for _, hop in walks], "walking")
    for (leg, _), path in zip(walks, paths):
        leg.path = path


def _hotel_legs(day_stops, position: Dict[str, int], matrix, profile: str, hotel: int) -> List[Leg]:
    """The trip out from the hotel to the first stop, and back from the last."""
    if not day_stops:
        return []
    first, last = position[day_stops[0].poi.id], position[day_stops[-1].poi.id]

    def leg(a: int, b: int, from_id: str, to_id: str) -> Leg:
        return Leg(
            from_poi_id=from_id,
            to_poi_id=to_id,
            mode=leg_mode(matrix, a, b, profile),
            minutes=round(matrix.minutes[a][b]),
            km=round(matrix.kilometres[a][b], 2),
        )

    return [
        leg(hotel, first, "hotel", day_stops[0].poi.id),
        leg(last, hotel, day_stops[-1].poi.id, "hotel"),
    ]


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
    stay_minutes: Optional[Mapping[str, int]] = None,
    bookings: Sequence[Booking] = (),
    day_assignments: Sequence[DayAssignment] = (),
    companions: Sequence[Companion] = (),
    day_hours: Sequence[DayHours] = (),
    hotel: Optional[Hotel] = None,
    meals: Optional[Meals] = None,
    start_date=None, rainy_days=(),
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

    The rest is the traveller's own say over the days: `stay_minutes` sets
    how long they stay at a stop (and lets that day run late rather than
    lose a stop), `bookings` hold stops at booked times, `day_hours` give a
    day its own start and end, `hotel` is where each day starts and ends,
    and `meals` places lunch and dinner.
    """
    stay_minutes = dict(stay_minutes or {})
    travellers: List[Traveller] = []
    group_notes: List[str] = []
    walking_notes: List[str] = []
    if companions:
        # The planner's own settings are one traveller among the group.
        you = Traveller(
            name=YOU,
            interests=dict((overrides.tag_weights if overrides else None) or {}),
            must_visit=list(added),
            stops_per_day=overrides.daily_intensity_cap if overrides else None,
            is_you=True,
        )
        travellers = [you] + [
            Traveller(
                name=c.name,
                interests={tag: 2.0 for tag in c.interests},
                must_visit=list(c.must_visit),
                avoid=[*c.avoid, *too_much_walking(c.walking)],
                stops_per_day=c.stops_per_day,
            )
            for c in companions
        ]
        for c in companions:
            left_out = [p for p in too_much_walking(c.walking) if p not in added
                        and not any(p in other.must_visit for other in companions)]
            if left_out and (city or 'Tokyo').lower().split(',')[0].strip() in ('tokyo', '东京', '東京'):
                walking_notes.append(f"Left out places with a lot of walking for {c.name}.")
        group = blend(travellers)
        group_notes = group.notes + walking_notes
        base = overrides or PreferenceOverrides()
        overrides = base.model_copy(update={
            "tag_weights": group.tag_weights or base.tag_weights,
            "daily_intensity_cap": group.stops_per_day or base.daily_intensity_cap,
        })
        added = list(dict.fromkeys([*added, *group.must_visit]))
        # A companion's must-see outranks a place the planner took out.
        removed = [poi for poi in [*removed, *group.avoid] if poi not in group.must_visit]
    parsed, nlu_source = parse_with_source(text, days=days)
    added = list(dict.fromkeys(
        [*added, *(b.poi_id for b in bookings), *(a.poi_id for a in day_assignments)]
    ))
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
    # The traveller's own stays replace the planner's; the planner's are
    # kept to offer "Normal" again.
    default_stays = {poi.id: poi.avg_stay_minutes for poi in dataset if poi.id in stay_minutes}
    if stay_minutes:
        dataset = [
            poi.model_copy(update={"avg_stay_minutes": stay_minutes[poi.id]})
            if poi.id in stay_minutes
            else poi
            for poi in dataset
        ]
    hours_by_day = {h.day_index: h for h in day_hours}
    candidates = filter_pois(dataset, preferences)
    if planned_days > 0:
        candidates = _within_reach(
            candidates,
            preferences,
            _trip_centre(candidates, hotel) if candidates else (0.0, 0.0),
            planned_days * preferences.daily_intensity_cap,
        )
    clustered = (
        cluster_by_day(
            candidates,
            planned_days,
            preferences,
            caps=_day_caps(preferences, hours_by_day, planned_days),
        )
        if planned_days > 0
        else {}
    )
    day_prefs = {
        day: _day_preferences(preferences, hours_by_day.get(day)) for day in clustered
    }
    by_id = {poi.id: poi for poi in dataset}
    booked_by_day = _place_bookings(clustered, bookings, by_id, planned_days)
    assigned_by_day = _place_assignments(
        clustered, day_assignments, by_id, planned_days,
        {poi_id for day in booked_by_day.values() for poi_id in day},
    )
    meals_by_day: Dict[int, Dict[str, Tuple[str, int, int]]] = {}
    meal_notes: Dict[int, List[str]] = {}
    if start_date or rainy_days:
        from app.conditions import adjust
        if preferences.city.lower().split(',')[0].strip() not in ('tokyo','东京','東京'):
            raise InvalidOverridesError("Calendar and indoor previews currently cover Tokyo only.")
        if any(d < 1 or d > planned_days for d in rainy_days):
            raise InvalidOverridesError("Pick a planned day within the trip, not a fixed route.")
        if start_date and route_days:
            raise InvalidOverridesError("Fixed routes cannot yet be verified against calendar dates.")
        try:
            adjust(clustered, dataset, day_prefs, start_date, rainy_days, booked_by_day,
                   assigned_by_day, day_edits, stay_minutes, meal_notes)
        except ValueError as exc:
            raise InvalidOverridesError(str(exc)) from exc

    if meals is not None and (meals.lunch_minute is not None or meals.dinner_minute is not None):
        # Every place to eat in the city, not just those matching the
        # interests: lunch is lunch. Budget and exclusions still apply.
        pool = [
            poi
            for poi in dataset
            if within_budget(poi, preferences.budget_tier)
            and not _matches_any(poi, preferences.exclude)
        ]
        find_more = None
        if pois is None and google_places.is_available():
            searched: Dict[str, List[POI]] = {}

            def find_more(area: str) -> List[POI]:
                if area not in searched:
                    try:
                        found = google_places.search_places(f"restaurants in {area}", preferences.city)
                    except google_places.PlacesApiError:
                        found = []
                    searched[area] = [
                        poi
                        for poi in found
                        if poi.id not in gone and within_budget(poi, preferences.budget_tier)
                    ]
                return searched[area]

        meals_by_day = _plan_meals(
            clustered, meals, day_prefs, pool, booked_by_day, find_more, meal_notes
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
    # The hotel rides at the end of each day's points, so its row in the
    # matrix is the day's length.
    hotel_point = [(hotel.lat, hotel.lng)] if hotel is not None else []
    matrices = build_travel_matrices(
        [[(poi.lat, poi.lng) for poi in clustered[day]] + hotel_point for day in day_order],
        profile=travel_mode,
    )

    for day_index, matrix in zip(day_order, matrices):
        day_pois = clustered[day_index]
        day_preferences = day_prefs[day_index]
        day_meals = meals_by_day.get(day_index, {})
        meal_kinds = {poi_id: kind for poi_id, (kind, _, _) in day_meals.items()}
        lengthened = frozenset(poi.id for poi in day_pois if poi.id in stay_minutes)
        rules = DayRules(
            booked=booked_by_day.get(day_index, {}),
            meals={poi_id: (lo, hi) for poi_id, (_, lo, hi) in day_meals.items()},
            keep=lengthened | assigned_by_day.get(day_index, frozenset()),
            may_run_late=bool(lengthened),
            hotel_index=len(day_pois) if hotel is not None else None,
        )
        bounds = day_bounds(day_pois, day_preferences, rules)

        # Solved against the clock, not just distance: a stop has to be
        # reachable while it is open and while the day is still running.
        arrangement = arrangements.get(day_index, EMPTY_ARRANGEMENT)
        day = schedule_day(day_pois, matrix, day_preferences, arrangement, rules)
        ordered = day.pois
        if day_index in rainy_days or start_date:
            protected = set(arrangement.pinned) | set(rules.booked) | set(assigned_by_day.get(day_index, ()))
            if protected - {p.id for p in ordered} or day.released_pins:
                raise InvalidOverridesError(f"Day {day_index}: fixed stops cannot all be kept.")
            if not ordered and day_pois:
                raise InvalidOverridesError(f"Day {day_index}: no feasible stops in this time window.")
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
                    _to_stop(stop, i, stop.poi.id in held, rules, meal_kinds, default_stays)
                    for i, stop in enumerate(day.stops)
                ],
                skipped=[
                    _to_displaced(poi, held_stops)
                    if poi.id in displaced_ids and held_stops
                    else _to_skipped(poi, day_preferences, rules, bounds, meal_kinds)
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
                notes=meal_notes.get(day_index, []),
                hours_start=format_minutes(day_preferences.day_start_minute),
                hours_end=format_minutes(day_preferences.day_end_minute),
                late_by_minutes=(
                    max(0, day.stops[-1].departure_minute - day_preferences.day_end_minute)
                    if day.stops
                    else 0
                ),
                hotel_legs=(
                    _hotel_legs(day.stops, position, matrix, travel_mode, len(day_pois))
                    if hotel is not None
                    else []
                ),
            )
        )

    _draw_walks(day_plans, travel_mode)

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

    tallies: List[TravellerTally] = []
    if travellers:
        by_id_all = {poi.id: poi for poi in dataset}
        planned: List[POI] = []
        for day_plan in day_plans:
            for stop in day_plan.stops:
                poi = by_id_all.get(stop.poi_id)
                if poi is not None:
                    stop.for_travellers = fans_of(poi, travellers)
                    planned.append(poi)
        names = {poi.id: poi.name for poi in dataset}
        tallies = [TravellerTally(**row) for row in tally(travellers, planned, names)]
        group_notes = [
            re.sub(r"\{([^{}]+)\}", lambda m: names.get(m.group(1), m.group(1)), note)
            for note in group_notes
        ]

    return ItineraryResponse(
        travellers=tallies,
        group_notes=group_notes,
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
