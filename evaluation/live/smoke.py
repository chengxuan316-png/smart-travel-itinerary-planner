"""Live test. Uses the configured model and routing quotas."""
import json
import urllib.request as http
from urllib.error import HTTPError

base = "http://127.0.0.1:4173"
def api(path, body=None):
    data = json.dumps(body).encode() if body else None
    req = http.Request(base + '/api/' + path, data, {'Content-Type':'application/json'})
    try:
        with http.urlopen(req,timeout=190) as resp:
            return json.load(resp)
    except HTTPError as exc:
        print(path, exc.code, str(json.load(exc).get('detail'))[:140])
        raise

assert api('health')['status']=='ok'
plan = dict(city='Tokyo',days=2,text='Tokyo, two relaxed days with cafes')
trip = api('itinerary',plan)
meta = trip['meta']
print({k:meta[k] for k in ('nlu_source','travel_source','num_scheduled_pois','poi_source')},flush=True)
assert len(trip['day_plans'])==2 and meta['num_scheduled_pois']>0
result = api('agent',dict(plan=plan,mode='preview',message='Please add Senso-ji to my trip and preview the result.'))
print(result['model'],result['stop_reason'],[(s['tool'],s['ok']) for s in result['steps']],len(result['gateway_request_ids']),result['reply'][:130])
assert result['stop_reason']=='answered' and result['reply'] and result['steps']
assert meta['nlu_source']=='llm_gateway'
assert meta['travel_source']=='mapbox_matrix'
assert all(step['ok'] for step in result['steps']) and result['gateway_request_ids']
