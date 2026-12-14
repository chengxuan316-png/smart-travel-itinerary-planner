from datetime import date
from typing import Optional, List
from pydantic import BaseModel, Field, conint
from app.venue_rules import ROOMS, VENUES, valid, source

class Conditions(BaseModel):
    start_date: Optional[date] = Field(default=None, le=date(9999,12,17))
    rainy_days: Optional[List[conint(ge=1, le=14)]] = Field(default=None, max_length=14)
    #: The traveller wants the rainy days indoors: outdoor places fixed to those days
    #: move to the nearest dry day. Booked times never move.
    indoor_only: Optional[bool] = None


def move_outdoor_off(plan, rainy):
    """Day assignments of outdoor places on rainy days, moved to the nearest dry day.

    Returns the new assignments and what moved. Blind test a18: asked to make a rainy
    day indoors, three runs in a row kept the outdoor places fixed to it, because the
    model only described the problem; doing it here makes the request a single step.
    """
    from app.api.schemas import DayAssignment
    dry = [d for d in range(1, plan.days + 1) if d not in rainy]
    booked = {b.poi_id for b in plan.bookings}
    load = {d: sum(a.day_index == d for a in plan.day_assignments) for d in dry}
    moved, out = [], []
    for a in plan.day_assignments:
        if a.day_index in rainy and a.poi_id not in ROOMS and a.poi_id not in booked and dry:
            target = min(dry, key=lambda d: (abs(d - a.day_index), load[d]))
            load[target] += 1
            out.append(DayAssignment(poi_id=a.poi_id, day_index=target))
            moved.append({"poi_id": a.poi_id, "from": a.day_index, "to": target})
        else:
            out.append(a)
    return out, moved

def preview(session,args):
    from app.agent.tools import ToolError, plan_summary, solver_error
    from app.api.planning import solve_request, PlanRequestError
    from app.optimization.pipeline import InvalidOverridesError
    from app.optimization.clustering import InsufficientCandidatesError
    from app.places.provider import UnsupportedCityError, PlacesUnavailableError
    if not args.model_fields_set:
        raise ToolError("Specify a trip start date or rainy days.")
    changes = args.model_dump(exclude_unset=True)
    indoor_only = changes.pop('indoor_only', None)
    if 'rainy_days' in changes:
        changes['rainy_days'] = sorted(set(args.rainy_days or []))
    moved = []
    if indoor_only:
        rainy_days = set(changes.get('rainy_days', session.request.rainy_days or []))
        changes['day_assignments'], moved = move_outdoor_off(session.request, rainy_days)
    candidate = session.request.model_copy(update=changes)
    try:
        solved = solve_request(candidate)
    except (InvalidOverridesError, PlanRequestError, InsufficientCandidatesError,
            UnsupportedCityError, PlacesUnavailableError) as exc:
        raise solver_error(exc) from exc
    session.request = candidate
    session.changed = session.preview = True
    session.dirty = False
    session.itinerary = solved
    for day in solved.day_plans:
        for stop in day.stops:
            if stop.poi_id in VENUES and valid(stop.poi_id):
                session.sources["calendar:" + stop.poi_id] = source(stop.poi_id)
    result = plan_summary(solved)
    if moved:
        result["moved_to_dry_days"] = moved
    rainy = set(candidate.rainy_days or [])
    fixed = {(a.day_index, a.poi_id) for a in candidate.day_assignments} | \
            {(b.day_index, b.poi_id) for b in candidate.bookings}
    kept = [{"day": d.day_index, "poi_id": s.poi_id, "name": s.name} for d in solved.day_plans
            if d.day_index in rainy for s in d.stops if (d.day_index, s.poi_id) in fixed and s.poi_id not in ROOMS]
    if kept:
        # Blind test a18: "it will pour on day 2, make it indoor" kept the three outdoor
        # places fixed to day 2 and only added indoor ones after them.
        result["kept_outdoor"] = kept
        result["next"] = ("These stay outdoors because they are fixed to the rainy day. If the traveller wants "
                          "that day indoors, call preview_conditions again with indoor_only true.")
    return result

def description(plan):
    rainy = ', '.join(map(str,plan.rainy_days)) or 'none'
    return f"Start: {plan.start_date or 'unspecified'} · Rainy days: {rainy}"

def summary(plan, solved, chinese=False):
    """Use only solver output for the conditions result, even after a model turn."""
    lines = ['这是预览，原行程尚未修改。' if chinese else 'Preview only. Your current plan is unchanged.']
    if plan.start_date:
        lines.append(('出发日期 ' if chinese else 'Starts ') + plan.start_date.isoformat())
    for day in solved.day_plans:
        label = f'第 {day.day_index} 天' if chinese else f'Day {day.day_index}'
        if day.day_index in plan.rainy_days:
            lines.append(label + ' · ' + ' → '.join(f'{p.arrival_time}–{p.departure_time} {p.name}' for p in day.stops))
        for note in day.notes:
            if 'Tokyo local date' in note:
                continue
            if chinese:
                if note.startswith('Rain plan'):
                    note = '优先选择已核实的室内地点，换乘仍可能经过室外。'
                elif note.startswith('Fewer stops'):
                    note = '符合条件的室内备选不足，行程有所缩短。'
                elif note.startswith('Kept requested stop '):
                    note = '保留指定地点 ' + note.split('Kept requested stop ')[1].split('. Indoor')[0] + '，尚未核实能否避雨。'
                elif ' omitted · ' in note:
                    note = note.split(' omitted · ')[0] + (' 当日仅部分开放，未排入。' if 'only selected' in note else ' 当日闭馆，未排入。')
            lines.append(label + ' · ' + note)
    return '\n'.join(lines)

def conflict_reply(steps, message):
    """Show the last rejected preview's solver constraint even without search hits."""
    import re
    step = next((s for s in reversed(steps) if s.tool == 'preview_conditions'), None)
    if not step or step.ok or step.code != 'booking_outside_hours':
        return None
    day, hours = step.detail.get('day'), step.detail.get('hours')
    if re.search(r'[一-鿿]', message):
        return f'第 {day} 天的预约与营业时间（{hours}）冲突，无法按原预约完成参观。已保留原行程。'
    return f'The day {day} booking conflicts with visiting hours ({hours}). Your original plan is unchanged.'
