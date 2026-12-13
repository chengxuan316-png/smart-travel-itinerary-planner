"""Run against the private preview. --agent uses real gateway quota."""
import time,json,sys,urllib.request as http
def post(path,**body):
    time.sleep(5.1)
    req=http.Request('http://127.0.0.1:4173/api/'+path,json.dumps(body).encode(),{'Content-Type':'application/json'})
    with http.urlopen(req,timeout=180) as response:
        return json.load(response)
for day,state in [('15','closed'),('23','partial'),('31','closed')]:
    r=post('knowledge',query='东京国立博物馆开放时间',visit='2026-12-'+day)
    assert r['results'][0]['visit_status']==state,r
    print(day,state)
assert not post('knowledge',query='东京迪士尼门票多少钱')['results']
assert not post('knowledge',city='Paris',query='Tokyo subway')['results']
if '--agent' in sys.argv:
    for question in ['东京地铁72小时通票成人多少钱，能坐JR吗？请给来源。','东京迪士尼门票多少钱？请查资料，不要改行程。']:
        r=post('agent',plan={'city':'Tokyo','days':2},message=question)
        print(r['reply'][:400],[s['tool'] for s in r['steps']],r.get('sources'),flush=True)
        assert not r['changed']
        if 'JR' in question:
            assert r['sources'] and 'tokyometro.jp' in r['sources'][0]['source']
            assert '2000' in r['reply'].replace(',','')
        else:
            assert not r['sources'] and not any(c.isdigit() for c in r['reply'])
