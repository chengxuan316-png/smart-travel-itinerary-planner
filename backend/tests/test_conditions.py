from datetime import date, datetime
from unittest.mock import patch
import pytest
from app.api.schemas import ItineraryRequest, Booking
from app.agent.tools import TripSession, run_tool
from app.venue_rules import calendar, MORI, TNM, ROOMS
from app.trips.merge import three_way
from app.optimization.schedule import arrival_window
from app.models.poi import load_pois
from app.config import settings

@pytest.fixture(autouse=True)
def freeze_catalog_date():
    with patch('app.venue_rules.datetime') as clock:
        clock.now.return_value = datetime(2026,12,13,12)
        yield

@pytest.mark.parametrize('day,status', [('2026-12-14','closed'),('2026-12-15','closed'),
 ('2026-12-23','partial'),('2026-12-29','closed'),('2027-01-11','regular'),
 ('2027-01-12','closed'),('2027-04-01','unknown')])
def test_holidays(day,status):
    assert calendar(TNM,date.fromisoformat(day))[0]==status

def test_hours():
    assert calendar(MORI,date(2026,12,15))[1]=='10:00-17:00'
    assert calendar(MORI,date(2027,2,23))[1]=='10:00-22:00'
    assert calendar(TNM,date(2027,1,1))[1]=='12:00-20:00'
    poi=next(p for p in load_pois(settings.poi_data_path) if p.id==TNM)
    short=poi.model_copy(update={'entry_margin':30,'avg_stay_minutes':10})
    assert arrival_window(short,540,1200)[1]==990

@pytest.mark.parametrize('place,minute',[(TNM,600),(MORI,1000)])
def test_booking_stays(place,minute):
    plan=ItineraryRequest(city='Tokyo',days=2,bookings=[Booking(poi_id=place,day_index=2,minute=minute)])
    session=TripSession(plan)
    ok,result=run_tool(session,'preview_conditions',{'start_date':'2026-12-14','rainy_days':[2]})
    assert not ok and 'Day 2' in result['error']
    assert session.request==plan and not session.changed

def test_replan():
    plan=ItineraryRequest(city='Tokyo',days=3)
    session=TripSession(plan)
    before=session.plan(None)
    ok,result=run_tool(session,'preview_conditions',{'rainy_days':[2]})
    assert ok and session.preview and plan.rainy_days==[]
    for i in (0,2):
        assert before['days'][i]['stops']==result['days'][i]['stops']
    assert all(p.poi_id in ROOMS for p in session.itinerary.day_plans[1].stops)
    merged,conflicts=three_way(plan.model_dump(),session.request.model_dump(),dict(plan.model_dump(),text='other'))
    assert not conflicts and merged['rainy_days']==[2] and merged['text']=='other'

def test_invalid_day():
    session=TripSession(ItineraryRequest(city='Tokyo',days=2))
    ok,result=run_tool(session,'preview_conditions',{'rainy_days':[3]})
    assert not ok and not session.changed

@pytest.mark.parametrize('poi,day,status,hours,margin',[
    ('shinjuku-gyoen','2027-01-03','closed',None,0),
    ('shinjuku-gyoen','2026-12-18','regular','09:00-16:30',30),
    ('ueno-zoo','2026-12-18','regular','09:30-17:00',60),
    ('hamarikyu-gardens','2026-12-31','closed',None,0),
    ('senso-ji','2026-12-16','regular','06:30-17:00',0),
    ('meiji-shrine','2026-12-17','regular','06:40-16:00',0),
    ('meiji-shrine','2027-01-02','unverified',None,0)])
def test_outdoor(poi,day,status,hours,margin):
    assert poi not in ROOMS
    assert calendar(poi,date.fromisoformat(day))==(status,hours,margin)
