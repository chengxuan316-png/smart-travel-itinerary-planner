import { useState } from 'react';
import { defaultsKey, forecast, quote, readDefaults } from '../api/itineraryClient';
import type { Costs, Forecast, Quote, TravelDefaults } from '../api/itineraryClient';
import type { ItineraryResponse } from '../types/itinerary';
import './extras.css';

type Calendar = {start_date:string|null; rainy_days:number[]};
type Props = {calendar:Calendar; itinerary:ItineraryResponse; busy:boolean;
  preview:(message:string, settings:Calendar)=>void};
const blank:TravelDefaults={pace:'balanced',interest:'any',diet:'unspecified',costs:{adults:1}};
const fields = [
  ['adults','Adults',20],['food_daily','Meals / adult / day',1000000],
  ['transport_daily','Transport / adult / day',1000000],
  ['lodging_nightly','Room total / night',10000000],['limit_jpy','Group budget',1000000000],
] as const;
const choices = [
  ['pace','Pace',['relaxed','balanced','busy']],
  ['interest','Interest',['any','museums','food','parks','shopping','temples']],
  ['diet','Diet',['unspecified','vegetarian','vegan','no pork','no seafood']],
] as const;
const yen=(amount:number)=>'¥'+amount.toLocaleString('en-US');

export default function TripExtras({calendar,itinerary,busy,preview}:Props){
  const [start,setStart]=useState(calendar.start_date ?? '');
  const [weather,setWeather]=useState<Forecast>();
  const [estimate,setEstimate]=useState<{trip:ItineraryResponse;value:Quote}>();
  const [saved,setSaved]=useState(readDefaults);
  const [version,setVersion]=useState(0);
  const [notice,setNotice]=useState('');
  const [loading,setLoading]=useState('');
  const [error,setError]=useState('');
  const defaults=saved ?? blank;
  const result=estimate?.trip===itinerary ? estimate.value : undefined;
  const rainy=weather?.days.filter(d=>(d.precip_max_pct ?? 0)>=50).map(d=>d.day) ?? [];
  const previous=calendar.rainy_days;
  async function run(kind:string,operation:()=>Promise<void>){
    setError('');setLoading(kind);
    try {await operation()} catch(e){setError(e instanceof Error ? e.message : 'Request failed.')}
    finally {setLoading('')}
  }
  return <div className="trip-extras">
    <details>
      <summary>Tokyo forecast</summary>
      <div className="extra-body">
        <label>First day<input type="date" value={start} disabled={!!loading} onChange={e=>{setStart(e.target.value);setWeather(undefined)}}/></label>
        <button type="button" className="btn-secondary" disabled={!!loading} onClick={()=>{
          setWeather(undefined);
          void run('weather',async()=>setWeather(await forecast(start||null,itinerary.day_plans.length)));
        }}>{loading==='weather'?'Checking…':'Check forecast'}</button>
        <small>Blank starts today in Tokyo. Maximum hourly precipitation probability.</small>
        {weather && <>
          <div>Tokyo · {weather.now.time.replace('T',' ')} JST<br/>{weather.now.temperature_2m} °C · {weather.now.precipitation} mm</div>
          {weather.days.map(d=><div className="extra-row" key={d.date}>
            <span>{d.date}</span><span>{d.low!=null&&d.high!=null?d.low+'–'+d.high+' °C':''}</span>
            <strong>{d.precip_max_pct==null?'N/A':d.precip_max_pct+'%'}</strong>
          </div>)}
          <small>Weather by <a href="https://open-meteo.com/" target="_blank" rel="noreferrer">Open-Meteo</a>. N/A means no forecast.</small>
          {rainy.length>0 && <button type="button" className="btn-secondary" disabled={busy}
            onClick={e=>{
              e.currentTarget.closest('details')?.removeAttribute('open');
              preview('Preview indoor stops for days at 50% or above',{start_date:weather.days[0].date,
                rainy_days:[...new Set([...previous,...rainy])].sort((a,b)=>a-b)});
            }}>Preview indoor stops · ≥50%</button>}
        </>}
      </div>
    </details>
    <details>
      <summary>Budget &amp; preferences{saved?' · saved':''}</summary>
      <form className="extra-body" key={version} onChange={()=>{setNotice('');setEstimate(undefined)}} onSubmit={e=>{
        e.preventDefault();
        const form=new FormData(e.currentTarget);
        const costs:Costs={adults:1};
        for(const [key] of fields) if(form.get(key)) costs[key]=Number(form.get(key));
        const action=(e.nativeEvent as SubmitEvent).submitter?.getAttribute('value');
        if(action==='remember'){
          const next={pace:String(form.get('pace')),interest:String(form.get('interest')),diet:String(form.get('diet')),costs};
          try{localStorage.setItem(defaultsKey,JSON.stringify(next));setSaved(next);setNotice('Saved on this browser.')}
          catch{setNotice('Storage unavailable. Nothing saved.')}
        }else void run('budget',async()=>setEstimate({trip:itinerary,value:await quote(itinerary,calendar.start_date,costs)}));
      }}>
        <small>Japanese yen · leave unknown amounts blank.</small>
        <fieldset disabled={!!loading}>
          {fields.map(([key,label,max])=><label key={key}>{label}<input name={key} type="number" inputMode="numeric"
            defaultValue={defaults.costs[key]} max={max} min={key==='adults'?1:0} required={key==='adults'}/></label>)}
        </fieldset>
        <button type="submit" value="estimate" className="btn-secondary" disabled={!!loading}>Calculate budget</button>
        {result && <div className="extra-total" aria-live="polite">
          <strong>Group subtotal · {yen(result.subtotal)}</strong>
          {result.items.map((i,k)=><div key={k}>{i.label} · {i.count} × {yen(i.unit_jpy)}</div>)}
          {result.difference!=null && <div>{yen(Math.abs(result.difference))} {result.difference<0?'over budget':'left before extras'}</div>}
          <small>Excludes flights, shopping and special exhibits.</small>
          {!!result.unpriced.length && <div>Unpriced · {result.unpriced.join(', ')}</div>}
          {result.sources.map(s=><a key={s.title} href={s.source} target="_blank" rel="noreferrer">{s.title}</a>)}
        </div>}
        {choices.map(([key,label,values])=><label key={key}>{label}<select name={key} defaultValue={defaults[key]}>
          {values.map(value=><option key={value}>{value}</option>)}</select></label>)}
        <small>Saving keeps these preferences and costs in this browser and sends them with future assistant messages. Deleting stops future use.</small>
        <button type="submit" value="remember" className="btn-secondary">{saved?'Update saved preferences':'Save preferences'}</button>
        {saved && <button type="button" className="link" onClick={()=>{
          try{localStorage.removeItem(defaultsKey);setSaved(undefined);setVersion(v=>v+1);setEstimate(undefined);setNotice('Saved preferences deleted.')}
          catch{setNotice('Unable to delete saved preferences.')}
        }}>Delete preferences</button>}
        <small role="status">{notice}</small>
      </form>
    </details>
    {error && <p role="alert">{error}</p>}
  </div>;
}
