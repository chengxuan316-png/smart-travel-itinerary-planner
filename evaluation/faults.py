"""Isolated Java gateway, private mock upstreams, disposable DB and Redis."""
import os,sys,time,subprocess,threading,secrets,json,socket,hashlib,importlib.util
from pathlib import Path
from contextlib import ExitStack
from http.server import ThreadingHTTPServer
import httpx
from fastapi.testclient import TestClient
root=Path(__file__).resolve().parent
work=root/'work'/('traced' if '--trace' in sys.argv else 'faults')
work.mkdir(parents=True,exist_ok=True)
sys.path.insert(0,str(root.parent/'backend'))
from app.main import app
from app.config import settings
from app.llm import gateway
spec=importlib.util.spec_from_file_location('fixture',root.parent/'e2e/gateway_failover.py')
fixture=importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)
target=root/'work/trace-gateway/target' if '--trace' in sys.argv else Path(os.environ.get('GATEWAY_REPO',Path.home()/'llm-gateway'))/'target'
jar,=target.glob('llm-gateway-*.jar')

class Upstreams(fixture.Upstreams):
    def __init__(self):
        super().__init__()
        self.primary_failures_left=0
        self.scenario='normal'
        self.injected=False
    def handle(self,upstream,request_id,body):
        if upstream=='primary' and not self.injected and self.scenario!='normal':
            self.injected=True
            code={'timeout':504,'limited':429,'failed':503}[self.scenario]
            self.calls.append(dict(upstream=upstream,request_id=request_id,status=code,reply=None))
            if self.scenario=='timeout':
                time.sleep(2)
            return code,{'error':{'message':'isolated test','type':'server_error'}}
        return super().handle(upstream,request_id,body)

def docker(*args):
    return subprocess.check_output(['docker',*args],text=True).strip()

def port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        return sock.getsockname()[1]

def run(stack):
    env={k:os.environ[k] for k in ('HOME','PATH','JAVA_HOME','LANG') if k in os.environ}
    tracing='--trace' in sys.argv
    if tracing:
        from trace_check import Collector
        collector=Collector(stack,env)
    dbpw=secrets.token_hex(16)
    admin_token=secrets.token_hex(20)
    mysql=docker('run','--rm','-d','-p','127.0.0.1::3306','--tmpfs','/var/lib/mysql',
        '-e','MYSQL_RANDOM_ROOT_PASSWORD=yes','-e','MYSQL_DATABASE=llm_gateway',
        '-e','MYSQL_USER=gateway','-e','MYSQL_PASSWORD='+dbpw,'mysql:8.4')
    stack.callback(docker,'stop',mysql)
    redis=docker('run','--rm','-d','-p','127.0.0.1::6379','redis:7.4-alpine')
    stack.callback(docker,'stop',redis)
    for _ in range(60):
        if 'init process done' in docker('logs',mysql): break
        time.sleep(.5)
    upstreams=Upstreams()
    for alias,label in [('MOCK_BASE_URL','primary'),('MOCK_BACKUP_BASE_URL','backup')]:
        server=fixture.serve(upstreams,label,0)
        server.handle_error=lambda *args:None
        stack.callback(server.server_close)
        stack.callback(server.shutdown)
        env[alias]='http://127.0.0.1:'+str(server.server_port)
    local=port()
    env.update(MYSQL_PORT=docker('port',mysql,'3306').split(':')[-1],MYSQL_PASSWORD=dbpw,
               REDIS_PORT=docker('port',redis,'6379').split(':')[-1],MYSQL_HOST='127.0.0.1',REDIS_HOST='127.0.0.1',
               GATEWAY_ADMIN_TOKEN=admin_token,SERVER_PORT=str(local),SERVER_ADDRESS='127.0.0.1',
               GATEWAY_FIRST_BYTE_TIMEOUT='750ms',USAGE_JOURNAL_DIR=str(work/secrets.token_hex(6)))
    log=stack.enter_context((work/'java.log').open('w'))
    java=subprocess.Popen(['java','-Xmx384m','-jar',str(jar)],cwd=work,env=env,stdout=log,stderr=subprocess.STDOUT)
    def stop():
        java.terminate()
        java.wait(timeout=30)
    stack.callback(stop)
    url='http://127.0.0.1:'+str(local)
    admin=stack.enter_context(httpx.Client(base_url=url,headers={'X-Admin-Token':admin_token},timeout=5,trust_env=False))
    for _ in range(100):
        if java.poll() is not None: raise RuntimeError('Test gateway startup failed')
        try:
            if admin.get('/actuator/health').status_code==200: break
        except httpx.HTTPError: pass
        time.sleep(.4)
    else: raise RuntimeError('Test gateway unavailable')
    settings.llm_gateway_url=url+'/v1'
    settings.agent_model='mock-gpt-ha'
    settings.mapbox_token=settings.google_places_api_key=settings.anthropic_api_key=None
    client=stack.enter_context(TestClient(app))
    out=[]
    for case in ['normal','timeout','limited','failed']:
        created=admin.post('/admin/keys',json={'name':'test-'+case,'balanceUsd':1})
        created.raise_for_status()
        key=created.json()
        settings.llm_gateway_key=key['key']
        upstreams.calls.clear()
        upstreams.scenario=case
        upstreams.injected=False
        plan=dict(days=2,city='Tokyo',day_assignments=[dict(poi_id='senso-ji',day_index=1)])
        t=time.monotonic()
        r=client.post('/api/agent',json=dict(message=fixture.MESSAGE,plan=plan))
        duration=time.monotonic()-t
        data=r.json()
        ids=data.get('gateway_request_ids',[])
        usage=fixture.await_usage(admin,key['id'],len(ids))
        attempts=[(c['upstream'],c['status'] if case!='timeout' or c['status']!=504 else 'delayed') for c in upstreams.calls]
        days=[[s['poi_id'] for s in d['stops']] for d in (data.get('itinerary') or {}).get('day_plans',[])]
        moved=sum(s['tool']=='move_to_day' and s['ok'] for s in data.get('steps',[]))
        rows=usage['recent']
        settled=bool(ids) and usage['requests']==len(ids) and all(sum(row['request_id']==rid for row in rows)==1 for rid in ids)
        backup=any(row['provider']=='mock-openai-backup' and row['attempts']==2 for row in rows)
        ok=len(days)==2 and 'senso-ji' in days[1] and 'senso-ji' not in days[0] and moved==1
        row=dict(scenario=case,status=r.status_code,seconds=round(duration,3),attempts=attempts,successful_move=ok,
                 backup_settled=backup,one_usage_per_round=settled,rounds=len(ids))
        if tracing:
            row['trace']=collector.check(data,rows)
        print(row,flush=True)
        out.append(row)
        (root/('trace-results.json' if tracing else 'fault-results.json')).write_text(json.dumps(dict(jar_sha256=hashlib.sha256(jar.read_bytes()).hexdigest(),results=out),indent=2))
    if tracing and not all(r['trace']['verified'] and r['successful_move'] and r['one_usage_per_round'] and r['backup_settled']==(r['scenario']!='normal') for r in out):
        raise RuntimeError('Cross-service checks failed')
if __name__=='__main__':
    with ExitStack() as stack:
        run(stack)
