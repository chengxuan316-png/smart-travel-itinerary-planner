"""Side-by-side comparison. --generate uses the configured local gateway once per case."""
import json,sys,time,random
from pathlib import Path
from datetime import datetime,timezone
from collections import Counter
from dotenv import dotenv_values
base=Path(__file__).resolve().parent
sys.path.insert(0,str(base.parent/'backend'))
from app.config import settings
from app.models.poi import load_pois
from app.models.preferences import Preferences
from app.optimization.clustering import cluster_by_day
from app.optimization.travel import build_travel_matrix
from app.optimization.schedule import schedule_day
import httpx
pois={p.id:p for p in load_pois(settings.poi_data_path)}
cases=[
 ('classic',2,540,1140,'senso-ji meiji-shrine tokyo-skytree takeshita-street ueno-park shibuya-crossing ameyoko-market yoyogi-park'),
 ('galleries',2,570,1080,'mori-art-museum tokyo-national-museum roppongi-hills ueno-zoo tocho-observatory shinjuku-gyoen kanda-myojin-shrine akihabara-electric-town'),
 ('evening',2,810,1260,'hamarikyu-gardens shibuya-sky ginza-crossing meiji-shrine kabuki-za takeshita-street tokyo-tower shibuya-crossing'),
 ('short',2,600,900,'shinjuku-gyoen ueno-zoo tokyo-national-museum yoyogi-park meiji-shrine ameyoko-market takeshita-street ueno-park'),
 ('mixed',3,540,1080,'senso-ji tokyo-tower shibuya-sky nakamise-street ginza-crossing meiji-shrine roppongi-hills tokyo-skytree shibuya-crossing hamarikyu-gardens sumida-park yoyogi-park'),
 ('late',3,720,1140,'shinjuku-gyoen mori-art-museum tokyo-national-museum tocho-observatory tokyo-tower ueno-zoo kabukicho roppongi-hills ueno-park omoide-yokocho nogi-shrine ameyoko-market')]
def model_plan(name,n,start,end,ids):
    cache=base/'routes'/f'{name}.json'
    if cache.exists():
        return json.loads(cache.read_text())
    if '--generate' not in sys.argv:
        raise SystemExit('Missing model capture: '+name)
    env=dotenv_values(base.parent/'backend/.env')
    settings.llm_gateway_url=env['LLM_GATEWAY_URL']
    assert settings.llm_gateway_url in ('http://localhost:8080/v1','http://127.0.0.1:8080/v1')
    settings.llm_gateway_key=env['LLM_GATEWAY_KEY']
    settings.llm_gateway_client='travel-eval'
    model=env.get('AGENT_MODEL') or env['LLM_MODEL']
    records=[[k,pois[k].district,pois[k].lat,pois[k].lng,pois[k].opening_hours,pois[k].avg_stay_minutes] for k in ids]
    random.Random(42).shuffle(records)
    prompt=(f'Build a Tokyo trip. Return JSON {{"days":[["id",...],...]}} only. {n} days, 4 stops per day. '
        f'Visit each id once, minimise travel and finish visits during opening hours. Daily window {start} to {end} in minutes from midnight. '
        'No hotel legs. Input [id,district,latitude,longitude,opening hours,stay minutes]. '+json.dumps(records))
    begin=time.monotonic()
    r=httpx.post(settings.llm_gateway_url+'/chat/completions',trust_env=False,
         headers={'Authorization':'Bearer '+settings.llm_gateway_key,'X-Gateway-Client':'travel-eval'},
         json=dict(model=model,messages=[dict(role='user',content=prompt)],response_format={'type':'json_object'},
                   temperature=0,max_tokens=1000,thinking={'type':'disabled'}),timeout=60)
    r.raise_for_status()
    choice=r.json()['choices'][0]
    print(name,choice['finish_reason'],r.json()['usage'].get('total_tokens'),flush=True)
    content=(choice['message'].get('content') or '').strip()
    payload=json.loads(content[content.index("{"):content.rindex("}")+1])
    result=dict(model=model,seconds=round(time.monotonic()-begin,3),usage=r.json()["usage"],thinking="disabled",
                captured=datetime.now(timezone.utc).isoformat(),prompt=prompt,days=payload['days'])
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(result,ensure_ascii=False,indent=2))
    return result

def score(name,method,groups,n,start,end,ids):
    days=[]
    for group in groups:
        matrix=build_travel_matrix([(p.lat,p.lng) for p in group],token='')
        clock=start
        travel=0
        order=[]
        for i,p in enumerate(group):
            leg=round(matrix.minutes[i-1][i]) if i else 0
            travel+=leg
            w=p.opening_window()
            arrival=max(clock+leg,w.opens_minute)
            clock=arrival+p.avg_stay_minutes
            order.append(dict(id=p.id,arrival=arrival,departure=clock,violation=clock>min(w.closes_minute,end)))
        days.append(dict(stops=order,travel_min=travel))
    visits=[s for d in days for s in d['stops']]
    counts=Counter(s['id'] for s in visits)
    return dict(case=name,method=method,days=days,requested=len(ids),placed=len(visits),
        missing=sum(k not in counts for k in ids),duplicates=sum(v-1 for v in counts.values()),
        violations=sum(s['violation'] for s in visits),travel_min=sum(d['travel_min'] for d in days))

def run():
    rows=[]
    for name,n,start,end,raw in cases:
        ids=raw.split()
        model=model_plan(name,n,start,end,ids)
        groups=model['days']
        if len(groups)!=n or any(len(g)!=4 for g in groups) or Counter(sum(groups,[]))!=Counter(ids):
            raise ValueError(f'{name}: model returned invalid assignment, inspect capture')
        days=[[pois[k] for k in g] for g in groups]
        pref=Preferences(city='Tokyo',days=n,daily_intensity_cap=4,must_visit=ids,
                         day_start_minute=start,day_end_minute=end)
        clusters=cluster_by_day(sum(days,[]),n,pref)
        clustered=[clusters[i+1] for i in range(n)]
        assert Counter(p.id for g in clustered for p in g)==Counter(ids)
        solved=[]
        for group in clustered:
            matrix=build_travel_matrix([(p.lat,p.lng) for p in group],token='')
            solved.append(schedule_day(group,matrix,pref).pois)
        for method,groups in [('LLM',days),('KMeans',clustered),('OR-Tools',solved)]:
            row=score(name,method,groups,n,start,end,ids)
            rows.append(row)
            print(name,method,row['travel_min'],row['missing'],row['violations'],flush=True)
    (base/'route-results.json').write_text(json.dumps(rows,indent=2))
    for method in ['LLM','KMeans','OR-Tools']:
        subset=[r for r in rows if r['method']==method]
        print(method,'days',sum(len(r['days']) for r in subset),{k:sum(r[k] for r in subset) for k in ('requested','placed','missing','violations','travel_min')})
if __name__=='__main__':run()
