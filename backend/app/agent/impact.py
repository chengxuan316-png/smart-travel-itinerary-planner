"""What a change does to the trip, in a few lines, for a what-if preview.

Compares the trip as solved before the assistant's change with the trip as
solved after it: places that drop out (with the planner's reason), places
that join or move day, days that start or end at another time, and whether
each booking still holds.
"""

from typing import Dict, List, Optional, Tuple

from app.api.schemas import DayPlan, ItineraryRequest, ItineraryResponse, Stop
from app.models.hours import format_minutes

MAX_LINES = 10


def impact(
    before: Optional[ItineraryResponse], after: Optional[ItineraryResponse], plan: ItineraryRequest
) -> List[str]:
    if before is None or after is None:
        return []
    was = _stops(before)
    now = _stops(after)
    reasons = _reasons(after)
    lines: List[str] = []

    for poi_id, (day, stop) in was.items():
        if poi_id not in now:
            why = reasons.get(poi_id)
            lines.append(f"{stop.name} drops out of day {day}" + (f": {why}" if why else ""))
    for poi_id, (day, stop) in now.items():
        if poi_id not in was:
            lines.append(f"{stop.name} joins day {day} at {stop.arrival_time}")
        elif was[poi_id][0] != day:
            lines.append(f"{stop.name} moves from day {was[poi_id][0]} to day {day}")

    old_days = {d.day_index: d for d in before.day_plans}
    for day in after.day_plans:
        old = old_days.get(day.day_index)
        if old and (old.starts_at, old.ends_at) != (day.starts_at, day.ends_at) and day.starts_at:
            lines.append(
                f"Day {day.day_index} runs {day.starts_at}–{day.ends_at} (was {old.starts_at}–{old.ends_at})"
            )
    for day in after.day_plans:
        if day.day_index not in old_days:
            lines.append(f"Day {day.day_index} is added: {len(day.stops)} stops in {day.district_label}")

    for booking in plan.bookings:
        held = now.get(booking.poi_id)
        when = f"day {booking.day_index} at {format_minutes(booking.minute)}"
        if held and held[0] == booking.day_index and held[1].booked:
            lines.append(f"The booking at {held[1].name}, {when}, still holds")
        else:
            name = held[1].name if held else (was.get(booking.poi_id, (0, None))[1] or _Named(booking.poi_id)).name
            why = reasons.get(booking.poi_id)
            lines.append(f"The booking at {name}, {when}, can't be kept" + (f": {why}" if why else ""))

    return lines[:MAX_LINES] or ["Nothing in the days changes."]


class _Named:
    def __init__(self, poi_id: str):
        self.name = poi_id.replace("-", " ").title()


def _stops(itinerary: ItineraryResponse) -> Dict[str, Tuple[int, Stop]]:
    return {stop.poi_id: (day.day_index, stop) for day in itinerary.day_plans for stop in day.stops}


def _reasons(itinerary: ItineraryResponse) -> Dict[str, str]:
    reasons: Dict[str, str] = {}
    day: DayPlan
    for day in itinerary.day_plans:
        for skipped in day.skipped:
            reasons[skipped.poi_id] = skipped.reason
        for pin in day.released_pins:
            reasons.setdefault(pin.poi_id, pin.reason)
    return reasons
