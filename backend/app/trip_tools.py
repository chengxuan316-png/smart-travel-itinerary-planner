"""Tokyo planning tools. Only public city coordinates leave this module."""
from datetime import date, datetime, timedelta
from threading import Lock
from time import monotonic, sleep
from typing import List, Optional, Literal
from zoneinfo import ZoneInfo
import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ConfigDict

from app.venue_rules import VENUES, valid, price, source

router = APIRouter()
JST = ZoneInfo('Asia/Tokyo')
URL = 'https://api.open-meteo.com/v1/forecast'
SOURCE = 'https://open-meteo.com/'
_lock = Lock()
_cache = {}

class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')

class Weather(Strict):
    start_date: Optional[date] = Field(default=None,le=date(9999,12,16))
    days: int = Field(default=1,ge=1,le=16)

class Reading(BaseModel):
    time: datetime
    temperature_2m: float = Field(ge=-80,le=65)
    precipitation: float = Field(ge=0,le=2000)

class Forecast(BaseModel):
    time: List[date]
    precipitation_probability_max: List[Optional[int]]
    temperature_2m_min: List[Optional[float]]
    temperature_2m_max: List[Optional[float]]

class Report(BaseModel):
    timezone: Literal['Asia/Tokyo']
    current: Reading
    daily: Forecast

def fetch():
    for attempt in range(2):
        try:
            response = httpx.get(URL, params=dict(latitude=35.68, longitude=139.76,
                timezone='Asia/Tokyo',forecast_days=16,current='temperature_2m,precipitation',
                daily='precipitation_probability_max,temperature_2m_max,temperature_2m_min'),
                timeout=3.0)
            response.raise_for_status()
            data = Report.model_validate(response.json())
            now = datetime.now(JST).replace(tzinfo=None)
            if abs((now-data.current.time).total_seconds()) > 5400:
                raise ValueError('Outdated weather')
            d=data.daily
            if not d.time or d.time[0]!=now.date() or any(len(col)!=len(d.time) for col in
                    (d.precipitation_probability_max,d.temperature_2m_min,d.temperature_2m_max)):
                raise ValueError('Incomplete weather')
            if any(x is not None and not 0<=x<=100 for x in d.precipitation_probability_max):
                raise ValueError('Invalid precipitation probability')
            return data
        except (httpx.TransportError,httpx.HTTPStatusError) as exc:
            if attempt or (isinstance(exc,httpx.HTTPStatusError) and exc.response.status_code<500):
                raise
            sleep(.15)

def report():
    with _lock:
        if _cache.get('until',0)>monotonic() and _cache.get('day')==datetime.now(JST).date():
            return _cache['report']
        if _cache.get('retry_at',0)>monotonic():
            return None
        try:
            data=fetch()
        except (httpx.HTTPError,ValueError,TypeError):
            _cache.clear()
            _cache['retry_at']=monotonic()+30
            return None
        _cache.update(until=monotonic()+600,day=data.daily.time[0],report=data)
        return data

@router.post('/api/weather')
def weather(args:Weather):
    data=report()
    if not data:
        raise HTTPException(503,'Forecast unavailable. You can still select rainy days manually.')
    start=args.start_date or data.daily.time[0]
    d=data.daily
    rows=[]
    for i in range(args.days):
        day=start+timedelta(days=i)
        row=dict(day=i+1,date=day.isoformat(),low=None,high=None,precip_max_pct=None)
        if day in d.time:
            j=d.time.index(day)
            row.update(low=d.temperature_2m_min[j],high=d.temperature_2m_max[j],
                       precip_max_pct=d.precipitation_probability_max[j])
        rows.append(row)
    return dict(city='Tokyo',timezone='Asia/Tokyo',source=SOURCE,
                now=data.current.model_dump(mode='json'),days=rows,
                note='Celsius, current precipitation in mm. Maximum hourly precipitation probability per day. Null means unavailable.')

class Costs(Strict):
    adults: int = Field(default=1,ge=1,le=20)
    food_daily: Optional[int] = Field(default=None,ge=0,le=1000000)
    transport_daily: Optional[int] = Field(default=None,ge=0,le=1000000)
    lodging_nightly: Optional[int] = Field(default=None,ge=0,le=10000000)
    limit_jpy: Optional[int] = Field(default=None,ge=0,le=1000000000)

class BudgetArgs(Costs):
    #: Only from the traveller: the assistant never supplies a rate.
    jpy_per_cny: Optional[float] = Field(default=None,gt=1,le=1000)

class Place(Strict):
    poi_id: str = Field(max_length=200)
    name: str = Field(max_length=200)
    price_tier: str = Field(max_length=40)
    meal: Optional[Literal["lunch","dinner"]] = None

class Quote(Strict):
    costs: Costs
    start_date: Optional[date] = Field(default=None,le=date(9999,12,17))
    days: List[List[Place]] = Field(min_length=1,max_length=14)

@router.post('/api/budget')
def budget(req:Quote):
    c=req.costs
    days=len(req.days)
    items=[]
    missing=[]
    sources={}
    for label,amount,count in [('Food',c.food_daily,days*c.adults),
                               ('Local transport',c.transport_daily,days*c.adults),
                               ('Lodging',c.lodging_nightly,days-1)]:
        if not count:
            continue
        if amount is None:
            missing.append(label)
        else:
            items.append(dict(label=label,count=count,unit_jpy=amount))
    for index,stops in enumerate(req.days):
        visit=req.start_date+timedelta(days=index) if req.start_date else None
        for stop in stops:
            if stop.meal:
                continue  # Covered once by the daily food allowance or the missing Food line.
            label=f'Day {index+1} · {stop.name}'
            cost,upper=price(stop.poi_id,'adult_jpy',visit) if valid(stop.poi_id,visit) else (None,False)
            if cost is not None:
                note=VENUES[stop.poi_id].get('price_label')
                label+=(f' ({note})' if note else '')+(' (upper estimate)' if upper else '')
                items.append(dict(label=label,count=c.adults,unit_jpy=cost))
                sources[stop.poi_id]=source(stop.poi_id)
            elif stop.price_tier=='free' and stop.poi_id not in VENUES:
                continue
            else:
                missing.append(label)
    total=sum(item['count']*item['unit_jpy'] for item in items)
    return dict(currency='JPY',subtotal=total,items=items,unpriced=missing,
                difference=None if c.limit_jpy is None else c.limit_jpy-total,
                sources=list(sources.values()),note='Group estimate only. Excludes flights, shopping, special exhibits and unpriced costs. Food and transit per adult per day, lodging for group per night.')

def require_tokyo(session):
    from app.agent.tools import ToolError
    if (session.request.city or '').split(',')[0].strip().lower() not in ('tokyo','东京','東京'):
        raise ToolError('Only Tokyo is supported.', 'unsupported_city')

def get_weather(session,args):
    from app.agent.tools import ToolError
    require_tokyo(session)
    try:
        result=weather(args)
    except HTTPException as exc:
        raise ToolError(exc.detail) from exc
    session.sources['weather']=dict(title='Open-Meteo · Tokyo',source=SOURCE,checked=result['now']['time'][:10])
    return result

def calculate_budget(session,args):
    require_tokyo(session)
    if session.dirty or session.itinerary is None:
        session.plan(None)
    days=[[Place(poi_id=s.poi_id,name=s.name,price_tier=s.price_tier,meal=s.meal) for s in d.stops]
          for d in session.itinerary.day_plans]
    rate=getattr(args,'jpy_per_cny',None)
    costs=Costs(**args.model_dump(exclude={'jpy_per_cny'}))
    result=budget(Quote(costs=costs,start_date=session.request.start_date,days=days))
    for source in result['sources']:
        session.sources[source['title']]=source
    if rate:
        result['subtotal_cny']=round(result['subtotal']/rate)
        result['exchange_rate']=f'1 CNY = {rate:g} JPY, as given by the traveller'
    else:
        result['exchange_rate']='none given: report JPY only and ask for the rate if CNY is wanted'
    return result

class Preferences(Strict):
    pace: Literal['relaxed','balanced','busy'] = 'balanced'
    interest: Literal['any','museums','food','parks','shopping','temples'] = 'any'
    diet: Literal['unspecified','vegetarian','vegan','no pork','no seafood'] = 'unspecified'
    costs: Costs = Field(default_factory=Costs)
