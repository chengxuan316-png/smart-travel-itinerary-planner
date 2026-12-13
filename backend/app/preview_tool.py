from datetime import date
from typing import Optional, List
from pydantic import BaseModel, Field, conint
from app.venue_rules import DOCS, VENUES, current

class Conditions(BaseModel):
    start_date: Optional[date] = Field(default=None, le=date(9999,12,17))
    rainy_days: Optional[List[conint(ge=1, le=14)]] = Field(default=None, max_length=14)

def preview(session,args):
    from app.agent.tools import ToolError, plan_summary
    from app.api.planning import solve_request, PlanRequestError
    from app.optimization.pipeline import InvalidOverridesError
    from app.optimization.clustering import InsufficientCandidatesError
    from app.places.provider import UnsupportedCityError, PlacesUnavailableError
    if not args.model_fields_set:
        raise ToolError("Specify a trip start date or rainy days.")
    changes = args.model_dump(exclude_unset=True)
    if 'rainy_days' in changes:
        changes['rainy_days'] = sorted(set(args.rainy_days or []))
    candidate = session.request.model_copy(update=changes)
    try:
        solved = solve_request(candidate)
    except (InvalidOverridesError, PlanRequestError, InsufficientCandidatesError,
            UnsupportedCityError, PlacesUnavailableError) as exc:
        raise ToolError(str(exc)) from exc
    session.request = candidate
    session.changed = session.preview = True
    session.dirty = False
    session.itinerary = solved
    for day in solved.day_plans:
        for stop in day.stops:
            key = VENUES.get(stop.poi_id)
            if key and current(key):
                session.sources[key] = {k:DOCS[key][k] for k in ('title','source','checked')}
    return plan_summary(solved)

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
    if not step or step.ok:
        return None
    match = re.fullmatch(r'Day (\d+): .+ booking conflicts with (\d\d:\d\d-\d\d:\d\d)\.', step.summary)
    if not match:
        return None
    day, hours = match.groups()
    if re.search(r'[一-鿿]', message):
        return f'第 {day} 天的预约与营业时间（{hours}）冲突，无法按原预约完成参观。已保留原行程。'
    return f'The day {day} booking conflicts with visiting hours ({hours}). Your original plan is unchanged.'
