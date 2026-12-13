from datetime import datetime,timedelta
from unittest.mock import Mock,patch
import httpx
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app import trip_tools as t
from app.agent.tools import TripSession,run_tool
from app.api.schemas import ItineraryRequest
from app.config import settings

client=TestClient(app)
@pytest.fixture(autouse=True)
def reset_cache():
    t._cache.clear()
    yield
    t._cache.clear()

def payload():
    now=datetime.now(t.JST).replace(tzinfo=None)
    return dict(timezone='Asia/Tokyo',current=dict(time=now.isoformat(),temperature_2m=11,precipitation=0),
        daily=dict(time=[now.date().isoformat()],precipitation_probability_max=[60],
                   temperature_2m_min=[3],temperature_2m_max=[13]))

def response(data):
    return httpx.Response(200,json=data,request=httpx.Request('GET',t.URL))

def test_retry_then_cache(monkeypatch):
    get=Mock(side_effect=[httpx.ReadTimeout('slow'),response(payload())])
    monkeypatch.setattr(t.httpx,'get',get)
    r=client.post('/api/weather',json={'days':2}).json()
    assert r['days'][0]['precip_max_pct']==60 and r['days'][1]['precip_max_pct'] is None
    assert client.post('/api/weather',json={}).status_code==200 and get.call_count==2

def test_outage_cooldown(monkeypatch):
    get=Mock(side_effect=httpx.ConnectError('down'))
    monkeypatch.setattr(t.httpx,'get',get)
    for _ in range(3):
        assert client.post('/api/weather',json={}).status_code==503
    assert get.call_count==2

def test_rate_limit(monkeypatch):
    get=Mock(return_value=httpx.Response(429,request=httpx.Request('GET',t.URL)))
    monkeypatch.setattr(t.httpx,'get',get)
    assert client.post('/api/weather',json={}).status_code==503
    assert get.call_count==1

@pytest.mark.parametrize('bad',['stale','bad_pct','missing','bad_zone'])
def test_weather_validation(monkeypatch,bad):
    data=payload()
    if bad=='stale': data['current']['time']='2020-01-01T00:00'
    if bad=='bad_pct': data['daily']['precipitation_probability_max']=[101]
    if bad=='missing': data['daily']['temperature_2m_min']=[]
    if bad=='bad_zone': data['timezone']='UTC'
    monkeypatch.setattr(t.httpx,'get',Mock(return_value=response(data)))
    assert client.post('/api/weather',json={}).status_code==503

def test_costs_without_gateway(monkeypatch):
    monkeypatch.setattr(settings,'llm_gateway_url',None)
    row=dict(poi_id='unknown',name='Temple',price_tier='medium')
    costs=dict(adults=2,food_daily=3000,transport_daily=800,lodging_nightly=12000,limit_jpy=26000)
    r=client.post('/api/budget',json=dict(days=[[row],[]],costs=costs)).json()
    assert r['subtotal']==27200 and r['difference']==-1200 and r['unpriced']==['Day 1 · Temple']

def test_group_museum_admission():
    with patch.object(t,'valid',return_value=True):
        place=t.Place(poi_id='tokyo-national-museum',name='TNM',price_tier='medium')
        r=t.budget(t.Quote(days=[[place]],costs=t.Costs(adults=2)))
        assert r['subtotal']==2000 and 'Lodging' not in r['unpriced'] and r['sources']

def test_memory_defaults_and_override():
    s=TripSession(ItineraryRequest(city='Tokyo',days=2))
    s.preferences=t.Preferences(costs=t.Costs(adults=2,food_daily=4000))
    ok,r=run_tool(s,'calculate_budget',{'adults':3})
    assert ok and r['items'][0]==dict(label='Food',count=6,unit_jpy=4000)
    assert not s.changed

def test_duplicate_and_intermediate_edit():
    s=TripSession(ItineraryRequest(city='Tokyo',days=2))
    for n,duplicate in [(3,False),(3,True),(2,False),(3,False)]:
        ok,r=run_tool(s,'update_trip',dict(days=n))
        assert ok and bool(r.get('duplicate'))==duplicate and s.request.days==n

def test_scope():
    s=TripSession(ItineraryRequest(city='Kyoto',days=2))
    assert not run_tool(s,'get_weather',{})[0]
    assert not run_tool(s,'calculate_budget',{})[0]
    assert client.post('/api/budget',json=dict(days=[[]],costs={'food_daily':-10})).status_code==422

def test_meals_counted_once():
    meal=t.Place(poi_id='cafe',name='Cafe',price_tier='medium',meal='lunch')
    r=t.budget(t.Quote(days=[[meal]],costs=t.Costs(adults=2,food_daily=3000,transport_daily=0)))
    assert r['subtotal']==6000 and not r['unpriced']

def test_rain_keeps_meal_window():
    from app.models.poi import load_pois
    from app.api.schemas import Meals
    from app.optimization.pipeline import build_itinerary
    data=load_pois(settings.poi_data_path)
    restaurant=data[0].model_copy(update={'id':'test-food','lat':35.688,'lng':139.747,'name':'Lunch','category':'restaurant','price_tier':'low'})
    trip=build_itinerary('',1,city='Tokyo',pois=data+[restaurant],rainy_days=[1],meals=Meals(lunch_minute=750))
    assert any(s.meal=='lunch' for s in trip.day_plans[0].stops)

def test_no_key_retains_local_endpoints(monkeypatch):
    monkeypatch.setattr(settings,'llm_gateway_url',None)
    monkeypatch.setattr(t.httpx,'get',Mock(return_value=response(payload())))
    assert client.post('/api/agent',json=dict(plan=dict(city='Tokyo',days=2),message='hello')).status_code==422
    assert client.post('/api/weather',json={}).status_code==200
    r=client.post('/api/conditions',json=dict(plan=dict(city='Tokyo',days=2),settings=dict(rainy_days=[2])))
    assert r.status_code==200 and r.json()['preview']
