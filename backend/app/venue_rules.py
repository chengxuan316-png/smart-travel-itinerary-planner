"""Reviewed Tokyo calendar, read from data and shared by retrieval, the solver and the budget.

Every rule lives in tokyo.json: weekly closing days (moved to the next weekday when they
fall on a public holiday), seasonal and weekday hours, dated exceptions, prices. This
module only interprets them, so adding a venue means adding data, not code.
"""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
import hashlib
import json

CATALOG = Path(__file__).with_name('tokyo.json')
if not CATALOG.exists():
    CATALOG = Path('/catalog.json')
_RAW = CATALOG.read_bytes()
#: The reviewed snapshot this process loaded; the same digest knowledge/approved.sha256 holds.
CATALOG_SHA256 = hashlib.sha256(_RAW).hexdigest()
DATA = json.loads(_RAW)


def code_digest() -> str:
    """Digest of this backend's Python source, so an evaluation can tell a stale build
    from the checkout even when the tool list did not change."""
    root = Path(__file__).parent
    digest = hashlib.sha256()
    for path in sorted(root.rglob('*.py')):
        digest.update(path.relative_to(root).as_posix().encode() + b'\0' + path.read_bytes())
    return digest.hexdigest()
DOCS = {row['id']: row for row in DATA['docs']}
VENUES = DATA['venues']
HOLIDAYS = set(DATA['holidays']['dates'])
HOLIDAYS_THROUGH = DATA['holidays']['through']

TNM = 'tokyo-national-museum'
MORI = 'mori-art-museum'
TOCHO = 'tocho-observatory'
AKIBA = 'yodobashi-akiba'
#: Venues reviewed as indoor: the only candidates for a rain plan.
ROOMS = {place for place, v in VENUES.items() if v.get('indoor')}
OUTDOOR = {place for place, v in VENUES.items() if not v.get('indoor')}


def _today():
    return datetime.now(ZoneInfo('Asia/Tokyo')).date().isoformat()


def _fresh(row, visit=None):
    today = _today()
    return (row['checked'] <= today < row['expires'] and
            (not visit or row['checked'] <= visit.isoformat() < row['expires']))


def current(key, visit=None):
    """A reviewed passage that is in force today and, if given, on the visit date."""
    return _fresh(DOCS[key], visit)


def valid(place, visit=None):
    """A venue whose reviewed rules are in force today and on the visit date."""
    return place in VENUES and _fresh(VENUES[place], visit)


def holiday(day):
    return day.isoformat() in HOLIDAYS


def _weekly_closed(rules, day):
    """Closed on its weekly day. With holiday_shift, a weekly day that is a public holiday
    stays open and the venue closes on the next day that is not a holiday instead."""
    closed = set(rules.get('weekly_closed') or [])
    if not closed:
        return False
    if not rules.get('holiday_shift'):
        return day.weekday() in closed
    if holiday(day):
        return False
    if day.weekday() in closed:
        return True
    back = day - timedelta(days=1)
    while holiday(back) and (day - back).days <= 7:
        if back.weekday() in closed:
            return True
        back -= timedelta(days=1)
    return False


def moved_closure(place, day):
    """The day a weekly closure moves to when it falls on a public holiday, or None.

    Only for venues whose source says the closure moves (holiday_shift): the first
    following day that is not a holiday and that the calendar shows as closed.
    """
    rules = VENUES.get(place) or {}
    if not (rules.get('holiday_shift') and holiday(day) and day.weekday() in (rules.get('weekly_closed') or [])):
        return None
    after = day + timedelta(days=1)
    while holiday(after) and (after - day).days <= 7:
        after += timedelta(days=1)
    return after if _weekly_closed(rules, after) else None


def _in_season(season, day):
    if not season:
        return True
    start, end = season
    md = day.strftime('%m-%d')
    return start <= md <= end if start <= end else (md >= start or md <= end)


def _hours(rules, day):
    tomorrow = day + timedelta(days=1)
    for rule in rules.get('hours') or []:
        if not _in_season(rule.get('season'), day):
            continue
        if 'weekdays' in rule and day.weekday() not in rule['weekdays']:
            continue
        if rule.get('before_holiday') and not holiday(tomorrow):
            continue
        if rule.get('holiday') and not holiday(day):
            continue
        return f"{rule['open']}-{rule['close']}"
    return None


def usual_calendar(place, visit):
    """What the weekly, holiday and seasonal rules give for a date, ignoring the review
    window and dated exceptions. Not a check of that date: callers must say so."""
    rules = VENUES[place]
    if visit.isoformat() > HOLIDAYS_THROUGH:
        return 'unknown', None, 0
    if _weekly_closed(rules, visit) or (rules.get('holiday_closed') and holiday(visit)):
        return 'closed', None, 0
    hours = _hours(rules, visit)
    return ('regular' if hours else 'unknown'), hours, rules.get('last_entry_min', 0) if hours else 0


def calendar(place, visit):
    """Return status, hours, last-entry margin. Unknown is not verified open.

    Statuses: regular, closed, partial (only some galleries), unverified (a reviewed
    source says special hours apply but does not give them), unknown.
    """
    if not visit or not valid(place, visit) or visit.isoformat() > HOLIDAYS_THROUGH:
        return 'unknown', None, 0
    rules = VENUES[place]
    day = visit.isoformat()
    margin = rules.get('last_entry_min', 0)
    for exception in rules.get('exceptions') or []:
        start, end = exception['dates']
        if start <= day <= end:
            if 'hours' in exception:
                return 'regular', exception['hours'], margin
            return exception['status'], None, 0
    if _weekly_closed(rules, visit) or (rules.get('holiday_closed') and holiday(visit)):
        return 'closed', None, 0
    hours = _hours(rules, visit)
    if hours is None:
        return 'unknown', None, 0
    return 'regular', hours, margin


def price(place, kind='adult_jpy', visit=None):
    """A reviewed price and whether it is an upper estimate (no date to pick the tier)."""
    value = (VENUES.get(place) or {}).get('prices', {}).get(kind)
    if not isinstance(value, dict):
        return value, False
    if visit is None:
        return max(value.values()), True
    weekend = visit.weekday() >= 5 or holiday(visit)
    return value['weekend_holiday' if weekend else 'weekday'], False


#: Reviewed walking effort at a place, lowest first. Set by the catalog's editor from the
#: venue's layout (one building, a garden circuit, a zoo), not taken from the venue.
WALKING = ('low', 'medium', 'high')


def too_much_walking(limit):
    """Reviewed venues that ask for more walking than `limit` allows."""
    if limit not in WALKING:
        return []
    return [p for p, v in VENUES.items() if WALKING.index(v.get('walking', 'high')) > WALKING.index(limit)]


def source(place):
    v = VENUES[place]
    return {'title': v['title'], 'source': v['source'], 'checked': v['checked']}
