"""Read-only checks the assistant can run on a trip: a place's hours on a date, the
travel time between two places, and a review of the solved plan.

None of them edits the plan request. Hours come only from the reviewed venue rules
(app/tokyo.json); a place without them is reported as unverified, never as open.
"""

from datetime import date, date as Date, timedelta
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.models.hours import format_minutes
from app.optimization.travel import SOURCE_ESTIMATE, build_travel_matrix
from app.venue_rules import VENUES, WALKING, calendar, moved_closure, source, usual_calendar, valid


class HoursArgs(BaseModel):
    poi_id: str
    #: A day of the trip (needs the trip's start date) or a calendar date.
    day: Optional[int] = Field(default=None, ge=1, le=14)
    date: Optional[Date] = None


class TransitArgs(BaseModel):
    from_poi_id: str
    to_poi_id: str


class NoArgs(BaseModel):
    pass


def _visit(session, day: Optional[int], when: Optional[date]) -> Optional[date]:
    from app.agent.tools import ToolError
    if when is not None:
        return when
    if day is None:
        return None
    if day > session.request.days:
        raise ToolError(f"The trip has {session.request.days} days; there is no day {day}.", "no_such_day")
    if session.request.start_date is None:
        raise ToolError("The trip has no start date, so day numbers have no calendar date. "
                        "Ask the traveller when the trip starts.", "no_start_date")
    return session.request.start_date + timedelta(days=day - 1)


def _squash(text: str) -> str:
    return "".join(text.lower().split()).replace("-", "")


def _reviewed(name: str) -> Optional[str]:
    """A reviewed venue named by id, title or alias: some are not in the city's place list."""
    if name in VENUES:
        return name
    wanted = _squash(name)
    for place, rules in VENUES.items():
        if any(_squash(a) == wanted for a in [rules["title"], *rules.get("aliases", [])]):
            return place
    return None


def get_opening_hours(session, args: HoursArgs) -> Dict[str, Any]:
    from app.agent.tools import ToolError
    venue = _reviewed(args.poi_id)
    try:
        place = session.place(venue or args.poi_id)
        poi_id, name, usual = place.poi_id, place.name, place.opening_hours
    except ToolError:
        if venue is None:
            raise
        poi_id, name, usual = venue, VENUES[venue]["title"], None
    visit = _visit(session, args.day, args.date)
    result: Dict[str, Any] = {"poi_id": poi_id, "name": name, "date": visit.isoformat() if visit else None}
    if poi_id in VENUES and visit is not None and valid(poi_id) and not valid(poi_id, visit):
        # Reviewed rules in force today but not yet re-checked for that date (blind test
        # a11: asked about a Monday after the rules' review window, the reply did not even
        # say the museum usually closes on Mondays). Give the usual pattern, marked as such.
        status, hours, margin = usual_calendar(poi_id, visit)
        session.sources["calendar:" + poi_id] = {**source(poi_id), "fact": f"{name}: usual pattern on a "
                                                 f"{visit.strftime('%A')} ({visit.isoformat()}): {status}"
                                                 + (f" {hours}" if hours else "")
                                                 + f"; rules reviewed up to {VENUES[poi_id]['expires']}"}
        result.update(verified=False, usual_status=status, usual_hours=hours,
                      note=f"Reviewed rules cover dates up to {VENUES[poi_id]['expires']}. This is the usual "
                           "pattern for that weekday and holiday, not a check of that date: say so.")
        return result
    if poi_id not in VENUES or not valid(poi_id, visit):
        result.update(verified=False, usual_hours=usual,
                      note="No reviewed calendar for this place: these are usual hours, not checked "
                           "against the date. Say they are unverified.")
        return result
    session.sources["calendar:" + poi_id] = source(poi_id)
    if visit is None:
        result.update(verified=False, usual_hours=usual,
                      note="Give a date (or a trip day with a start date) to check closures and special hours.")
        return result
    status, hours, margin = calendar(poi_id, visit)
    result.update(verified=status != "unknown", status=status, hours=hours, source=source(poi_id)["source"])
    if hours and margin:
        closes = int(hours[-5:-3]) * 60 + int(hours[-2:])
        result["last_entry"] = format_minutes(closes - margin)
    if status in ("unknown", "unverified"):
        result["note"] = "The reviewed source does not give hours for this date. Say they are unverified."
    moved = moved_closure(poi_id, visit)
    if moved:
        result["closed_instead"] = moved.isoformat()
    # What a citation of this source stands for: the calendar's answer, with the clock
    # times worked out, so a reply never has to do the arithmetic itself.
    # Its own key: five reviewed passages share an id with their venue, and a citation
    # already given for the passage must keep pointing at the passage's words.
    session.sources["calendar:" + poi_id] = {**source(poi_id), "fact": f"{name} {visit.isoformat()}: {status}"
                               + (f" {hours}" if hours else "")
                               + (f", last entry {result['last_entry']}" if result.get("last_entry") else "")
                               + (f"; holiday, so closed on {moved.isoformat()} instead" if moved else "")}
    if session.too_much_walking(poi_id):
        result["walking_warning"] = (f"{name} takes {VENUES[poi_id]['walking']} walking, more than this group's "
                                     f"{session.walking_limit()} limit. Mention it.")
    return result


def get_transit_time(session, args: TransitArgs) -> Dict[str, Any]:
    start, end = session.place(args.from_poi_id), session.place(args.to_poi_id)
    if session.itinerary is not None:
        for day in session.itinerary.day_plans:
            for leg in getattr(day, "legs", None) or []:
                if (leg.from_poi_id, leg.to_poi_id) == (start.poi_id, end.poi_id):
                    return {"from": start.name, "to": end.name, "minutes": leg.minutes, "km": round(leg.km, 1),
                            "mode": leg.mode, "basis": f"the planned leg on day {day.day_index}"}
    matrix = build_travel_matrix([(start.lat, start.lng), (end.lat, end.lng)])
    return {"from": start.name, "to": end.name, "minutes": round(matrix.minutes[0][1]),
            "km": round(matrix.kilometres[0][1], 1),
            "basis": "routed" if matrix.source != SOURCE_ESTIMATE else
                     "estimate from straight-line distance; say it is approximate"}


def _walking_limit(session) -> Optional[str]:
    limits = [c.walking for c in session.request.companions if c.walking]
    return min(limits, key=WALKING.index) if limits else None


def validate_itinerary(session, _: NoArgs) -> Dict[str, Any]:
    """Check the solved plan against the reviewed calendar, booked times and walking limits.

    Errors are things that would go wrong on the day; warnings are things nobody checked.
    """
    if session.dirty or session.itinerary is None:
        session.plan(None)
    request, issues = session.request, []

    def issue(level: str, code: str, day: int, message: str, place: Optional[str] = None) -> None:
        issues.append({k: v for k, v in dict(level=level, code=code, day=day, place=place,
                                                message=message).items() if v is not None})

    limit = _walking_limit(session)
    wanted = set(request.added) | {p for c in request.companions for p in c.must_visit}
    unreviewed = 0
    for day in session.itinerary.day_plans:
        visit = request.start_date + timedelta(days=day.day_index - 1) if request.start_date else None
        for stop in day.stops:
            if stop.meal:
                continue
            reviewed = stop.poi_id in VENUES and valid(stop.poi_id, visit)
            if not reviewed:
                unreviewed += 1
            if limit and reviewed and WALKING.index(VENUES[stop.poi_id]["walking"]) > WALKING.index(limit):
                if stop.poi_id in wanted:
                    issue("warning", "walking_kept", day.day_index,
                          f"{stop.name} takes {VENUES[stop.poi_id]['walking']} walking; kept because it was asked for.",
                          stop.poi_id)
                else:
                    issue("error", "too_much_walking", day.day_index,
                          f"{stop.name} takes {VENUES[stop.poi_id]['walking']} walking, more than the group's limit.",
                          stop.poi_id)
            if not visit or not reviewed:
                continue
            status, hours, margin = calendar(stop.poi_id, visit)
            if status in ("closed", "partial"):
                issue("error", f"{status}_on_date", day.day_index,
                      f"{stop.name} is {'closed' if status == 'closed' else 'only partly open'} on {visit}.",
                      stop.poi_id)
            elif status in ("unknown", "unverified"):
                issue("warning", "hours_unverified", day.day_index,
                      f"{stop.name}: hours on {visit} are not in the reviewed source.", stop.poi_id)
            elif hours:
                opens, closes = (int(t[:2]) * 60 + int(t[3:]) for t in hours.split("-"))
                arrive, leave = (int(t[:2]) * 60 + int(t[3:]) for t in (stop.arrival_time, stop.departure_time))
                if arrive < opens or leave > closes:
                    issue("error", "outside_hours", day.day_index,
                          f"{stop.name} planned {stop.arrival_time}-{stop.departure_time}, open {hours}.", stop.poi_id)
                elif margin and arrive > closes - margin:
                    issue("error", "after_last_entry", day.day_index,
                          f"{stop.name}: last entry {format_minutes(closes - margin)}, arrival {stop.arrival_time}.",
                          stop.poi_id)
        for skipped in day.skipped:
            issue("warning", "could_not_fit", day.day_index, f"{skipped.name}: {skipped.reason}")
    if request.start_date is None:
        issue("warning", "no_start_date", 0, "No start date: closures and holidays were not checked.")
    if unreviewed:
        issue("warning", "unreviewed_places", 0,
              f"{unreviewed} stops have no reviewed calendar"
              + (" or walking effort" if limit else "") + "; their hours are usual hours only.")
    errors = [i for i in issues if i["level"] == "error"]
    return {"ok": not errors, "errors": len(errors), "issues": issues[:20],
            "next": "Fix errors with replace_place, move_to_day or book, then plan and validate again."
                    if errors else None}
