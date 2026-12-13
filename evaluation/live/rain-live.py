import json, urllib.request as http
plan=dict(city='Tokyo',days=3)
def api(path, **args):
    request=http.Request('http://127.0.0.1:4173/api/'+path,json.dumps(args).encode(),{'Content-Type':'application/json'})
    return json.load(http.urlopen(request,timeout=180))
r=api('agent',plan=plan,message='东京三日游，2026-12-14 出发，第二天下雨，帮我把第二天改成室内行程，先预览。其他天不要动。')
print([(s['tool'],s['ok']) for s in r['steps']],r['reply'][:520],r['plan'].get('rainy_days'),r['plan'].get('start_date'))
assert r['preview'] and r['plan']['rainy_days']==[2] and r['plan']['start_date']=='2026-12-14'
assert all(s['poi_id']!='tokyo-national-museum' for s in r['itinerary']['day_plans'][1]['stops'])
