"""Adjust only the affected clusters, before travel matrices and OR-Tools."""
from datetime import timedelta
from app.venue_rules import calendar, ROOMS, VENUES, valid
from app.candidates.filter import is_must_visit, score_poi, within_budget, _matches_any
from app.optimization.distance import haversine_km

class CalendarConflict(ValueError):
    """A fixed stop the calendar rules out. `code` says which rule, for callers that
    must not parse the message: fixed_stop_closed, booking_outside_hours,
    no_indoor_replacement."""

    def __init__(self, code, day, message, place=None, hours=None):
        super().__init__(message)
        self.code, self.day, self.place, self.hours = code, day, place, hours


def adjust(clusters, dataset, prefs, start, rainy, bookings, assignments, edits, stays, notes):
    used = {p.id for group in clusters.values() for p in group}
    pins = {key for e in edits for key in e.pinned}
    for day, group in clusters.items():
        when = start + timedelta(days=day-1) if start else None
        if day not in rainy and not when:
            continue
        pref = prefs[day]
        messages = notes.setdefault(day, [])
        if when:
            messages.append(f"{when.isoformat()} · Tokyo local date. Only selected venues have calendar checks.")
        if day in rainy:
            messages.append("Rain plan · indoor stops preferred. Transfers may still be outdoors.")
        fixed = set(bookings.get(day,{})) | assignments.get(day,set()) | pins | set(stays)
        kept, removed = [], []
        def check(poi):
            status, hours, margin = calendar(poi.id,when)
            if hours:
                poi = poi.model_copy(update={'opening_hours':hours,'entry_margin':margin})
            return status,poi
        for old in group:
            status,p = check(old)
            protected = p.id in fixed or is_must_visit(p,pref)
            if status in ('closed','partial'):
                reason = 'closed' if status=='closed' else 'only selected galleries open'
                if p.id in fixed:
                    raise CalendarConflict('fixed_stop_closed', day, f"Day {day}: {p.name} · {reason} on {when}. "
                                           "Review the fixed stop first.", place=p.id)
                messages.append(f"{p.name} omitted · {reason} on {when}.")
                removed.append(p)
                continue
            if when and p.id in VENUES and status in ('unknown','unverified'):
                messages.append(f"{p.name}: date-specific hours unverified. Check before visiting.")
            booked = bookings.get(day,{}).get(p.id)
            if booked is not None and status=='regular':
                w = p.opening_window()
                if not w.opens_minute <= booked <= w.closes_minute-max(p.entry_margin,p.avg_stay_minutes):
                    raise CalendarConflict('booking_outside_hours', day,
                                           f"Day {day}: {p.name} booking conflicts with {p.opening_hours}.",
                                           place=p.id, hours=p.opening_hours)
            if day in rainy and p.id not in ROOMS:
                if not protected:
                    removed.append(p)
                    continue
                messages.append(f"Kept requested stop {p.name}. Indoor coverage unverified.")
            kept.append(p)
        # Reserve other days' venues. Never move a booking to fill a gap.
        options = []
        for poi in dataset:
            if poi.id in used or poi.id not in ROOMS or not valid(poi.id,when):
                continue
            if not within_budget(poi,pref.budget_tier) or _matches_any(poi,pref.exclude):
                continue
            status,p = check(poi)
            if when and status!='regular':
                continue
            w = p.opening_window()
            if max(w.opens_minute,pref.day_start_minute)+p.avg_stay_minutes <= min(w.closes_minute,pref.day_end_minute):
                options.append(p)
        for old in removed:
            if not options:
                break
            def cost(p):
                km = haversine_km(old.lat,old.lng,p.lat,p.lng)
                return km - score_poi(p,pref),p.id
            best = min(options,key=cost)
            options.remove(best)
            kept.append(best)
            used.add(best.id)
        if removed and len(kept)<len(group):
            messages.append("Fewer stops · not enough eligible indoor alternatives.")
        if not kept and group:
            raise CalendarConflict('no_indoor_replacement', day,
                                   f"Day {day}: no eligible replacements. Keep the original plan or relax constraints.")
        clusters[day] = kept
