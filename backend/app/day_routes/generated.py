"""Neighbourhood routes, built from a city's own places.

A route is a walkable patch of the city where several well-rated sights,
a meal and a coffee sit close together; the planner then orders and times
them like any other day. Nothing is written by hand, so every city gets
some, and nothing is claimed beyond what the places' data says.
"""

from __future__ import annotations

import math
from typing import List, Sequence

from ..api.schemas import DayRoute, PreferenceOverrides
from ..models.poi import POI
from ..optimization.distance import haversine_km

#: Places a neighbourhood is built around: what people walk across town for.
SIGHTS = {"landmark", "viewpoint", "shrine_temple", "museum", "park", "market", "waterfront"}
MEALS = {"restaurant", "market"}
COFFEE = {"cafe"}

#: How far apart the stops may be: a patch you can walk across.
RADIUS_KM = 1.0
#: How far apart two routes' centres must be, so they show different areas.
MIN_SEPARATION_KM = 2.5
MAX_ROUTES = 3


def _score(poi: POI) -> float:
    """Rated well by many: a Bayesian rating weighted by how much it is reviewed."""
    count = poi.rating_count or 0
    rating = poi.rating or 0.0
    if not count or not rating:
        # The curated dataset has no ratings: its own "iconic" mark stands in.
        return 2.0 if "iconic" in poi.tags else 1.0
    bayes = (count * rating + 100 * 4.3) / (count + 100)
    return bayes * math.log10(count + 10)


def _pick(near: Sequence[POI]) -> List[POI]:
    """Three sights, a meal and a coffee: the best-scored of each, if present."""
    ranked = sorted(near, key=_score, reverse=True)
    sights = [p for p in ranked if p.category in SIGHTS][:3]
    taken = {p.id for p in sights}
    meal = next((p for p in ranked if p.category in MEALS and p.id not in taken), None)
    if meal:
        taken.add(meal.id)
    coffee = next((p for p in ranked if p.category in COFFEE and p.id not in taken), None)
    return sights + [p for p in (meal, coffee) if p]


def neighbourhood_routes(
    pois: Sequence[POI], city: str, travel_mode: str = "walking"
) -> List[DayRoute]:
    """Up to three one-day walks through the city's best-rated patches."""
    # Imported here: the pipeline imports the schemas this module builds.
    from ..optimization.pipeline import build_itinerary

    candidates = sorted((p for p in pois if p.category in SIGHTS), key=_score, reverse=True)[:40]
    centres: List[POI] = []
    routes: List[DayRoute] = []
    for centre in candidates:
        if len(routes) == MAX_ROUTES:
            break
        if any(haversine_km(centre.lat, centre.lng, c.lat, c.lng) < MIN_SEPARATION_KM for c in centres):
            continue
        near = [p for p in pois if haversine_km(centre.lat, centre.lng, p.lat, p.lng) <= RADIUS_KM]
        chosen = _pick(near)
        sights = sum(1 for p in chosen if p.category in SIGHTS)
        if sights < 2 or not any(p.category in MEALS for p in chosen):
            continue

        plan = build_itinerary(
            text="",
            days=1,
            pois=chosen,
            city=city,
            travel_mode=travel_mode,
            overrides=PreferenceOverrides(daily_intensity_cap=len(chosen)),
            added=[p.id for p in chosen],
        )
        day = plan.day_plans[0] if plan.day_plans else None
        if day is None or len(day.stops) < 3:
            continue

        centres.append(centre)
        route_id = f"{city.split(',')[0].strip().lower()}-around-{centre.id}"
        # A district label that is just the city's name says nothing: name the place instead.
        label = day.district_label
        if label.strip().lower() == city.split(",")[0].strip().lower():
            label = centre.name
        title = f"A day around {label}"
        day = day.model_copy(
            update={"route_id": route_id, "route_kind": "neighbourhood", "route_title": title}
        )
        walking = day.total_travel_minutes
        hours = (day.total_stay_minutes + walking) / 60
        routes.append(
            DayRoute(
                id=route_id,
                kind="neighbourhood",
                title=title,
                summary=(
                    f"{centre.name} and the best-rated places within a short walk of it, "
                    "with a meal and a coffee, timed to their opening hours."
                ),
                distance_km=day.total_distance_km,
                duration_text=f"About {round(hours)} h, {walking} min of it moving",
                day=day,
            )
        )
    return routes
