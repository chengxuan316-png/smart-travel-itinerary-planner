import json, urllib.request as http
body=dict(message='查询东京今天和明天的天气，另外按保存的费用偏好计算当前行程预算，给出小计和未计价项，不改行程。',plan=dict(city='Tokyo',days=2),preferences=dict(pace='relaxed',costs=dict(adults=2,food_daily=3000,transport_daily=800,lodging_nightly=12000,limit_jpy=40000)))
req=http.Request('http://127.0.0.1:4173/api/agent',json.dumps(body).encode(),{'Content-Type':'application/json'})
with http.urlopen(req,timeout=160) as response:
    r=json.load(response)
print([(s['tool'],s['ok'],s['summary']) for s in r['steps']],r['reply'][:620])
assert not r['changed']
assert {'get_weather','calculate_budget'} <= {s['tool'] for s in r['steps'] if s['ok']}
