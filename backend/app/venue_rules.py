"""Small, reviewed Tokyo calendar shared by retrieval and the route solver."""
from datetime import date, datetime
from zoneinfo import ZoneInfo
from pathlib import Path
import json

CATALOG = Path(__file__).with_name('tokyo.json')
if not CATALOG.exists():
    CATALOG = Path('/catalog.json')
DOCS = {row['id']:row for row in json.loads(CATALOG.read_text())}
TNM = 'tokyo-national-museum'
MORI = 'mori-art-museum'
TOCHO = 'tocho-observatory'
AKIBA = 'yodobashi-akiba'
ROOMS = {TNM:'tnm-hours', MORI:'mori', TOCHO:'tocho', AKIBA:'akiba'}

OUTDOOR = {DOCS[k]['place']:k for k in ('zoo','gyoen','hama','meiji','senso','yoyogi')}
VENUES = {**ROOMS, **OUTDOOR}

def current(key, visit=None):
    row = DOCS[key]
    today = datetime.now(ZoneInfo('Asia/Tokyo')).date().isoformat()
    return (row['checked'] <= today < row['expires'] and
            (not visit or row['checked'] <= visit.isoformat() < row['expires']))

def calendar(place, visit):
    """Return status, hours, last-entry margin. Unknown is not verified open."""
    if place not in VENUES or not visit or not current(VENUES[place], visit):
        return 'unknown', None, 0
    day = visit.isoformat()
    weekday = visit.weekday()
    key = VENUES[place]
    if key in ('zoo','gyoen','hama'):
        end = '2027-01-03' if key=='gyoen' else '2027-01-01'
        if '2026-12-29' <= day <= end:
            return 'closed',None,0
        if key!='hama' and (day=='2027-01-12' or (weekday==0 and day!='2027-01-11')):
            return 'closed',None,0
        hours, margin = {'zoo':('09:30-17:00',60),'gyoen':('09:00-16:30',30),'hama':('09:00-17:00',30)}[key]
        return 'regular',hours,margin
    if key=='senso':
        return 'regular','06:30-17:00',0
    if key=='meiji':
        if '2026-12-31' <= day <= '2027-01-03':
            return 'unverified',None,0
        return 'regular','06:40-16:00' if visit.month==12 else '06:40-16:20',0
    if key=='yoyogi':
        return 'unknown',None,0
    if place == TNM:
        if current('tnm-dec',visit):
            for kind in ('closed','partial'):
                if any(a<=day<=b for a,b in DOCS['tnm-dec'][kind]):
                    return kind, None, 0
        # Adult Day in Japan 2027 falls on Monday Jan 11.
        if day=='2027-01-12' or (weekday==0 and day!='2027-01-11'):
            return 'closed', None, 0
        if day=='2027-01-01':
            return 'regular','12:00-20:00',30
        late = weekday in (4,5) or day=='2027-01-10'
        return 'regular','09:30-20:00' if late else '09:30-17:00',30
    if place == MORI:
        early = weekday==1 and day!='2027-02-23'
        return 'regular','10:00-17:00' if early else '10:00-22:00',30
    if place == TOCHO and '2026-12-28' <= day <= '2027-01-04':
        return 'unverified',None,0
    return 'regular','09:30-22:00',30 if place == TOCHO else 0
