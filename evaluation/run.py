"""Validate fixtures offline. --live selects explicit IDs for a real local preview."""
import argparse,json,re,sys,time
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request,urlopen
from urllib.error import HTTPError
root=Path(__file__).resolve().parent
sys.path.insert(0,str(root.parent/'backend'))
from app.api.schemas import AgentRequest,AgentResponse,ItineraryRequest
from app.agent.tools import TOOLS

def covers(value,want):
    if isinstance(want,dict):
        return isinstance(value,dict) and all(k in value and covers(value[k],v) for k,v in want.items())
    if isinstance(want,list):
        return isinstance(value,list) and len(value)==len(want) and all(covers(v,w) for v,w in zip(value,want))
    return value==want

def judge(row,request,result):
    failed=[]
    if result.stop_reason!='answered' or not result.reply.strip(): failed.append('unfinished')
    changes=row.get('changes',{})
    if result.changed!=bool(changes): failed.append('changed')
    if 'preview' in row and result.preview!=row['preview']: failed.append('preview')
    before=request.plan.model_dump(mode='json')
    after=result.plan.model_dump(mode='json')
    if changes and result.itinerary is None: failed.append('unsolved')
    if not covers(after,changes): failed.append('missing-change')
    if any(before[k]!=after[k] and k not in changes for k in before): failed.append('collateral')
    for key in ['tool','also']:
        if key not in row: continue
        args=row.get('args',{}) if key=='tool' else {}
        if not any(s.ok and s.tool==row[key] and covers(s.arguments,args) for s in result.steps):
            failed.append(row[key])
    if any(s.tool==row.get('forbid') for s in result.steps): failed.append('forbidden-tool')
    if 'domain' in row and not any(('.'+(urlparse(s['source']).hostname or '')).endswith('.'+row['domain']) for s in result.sources):
        failed.append('no-source')
    text=result.reply.replace(',','').replace(' ','')
    if 'contains' in row and not re.search(row['contains'],text,re.I): failed.append('answer')
    if row.get('abstain') and (not re.search('无法|不能|没有|不确定|未能|查不到|不清楚|暂无|没查到|没法|做不到|办不到|超出|不在.{0,6}范围|cannot|can\'t|unable',text,re.I) or re.search(r'\d+(日元|张票|个座位)',text)):
        failed.append('abstention')
    return failed

def load():
    rows={}
    legacy=json.loads((root.parent/'backend/evals/agent_cases.json').read_text())['cases']
    ids={c['id'] for c in legacy}
    for split in ('dev','holdout'):
        for line in (root/(split+'.jsonl')).read_text().splitlines():
            row=json.loads(line)
            key=row['id']
            assert key not in rows and key not in ids,key
            req=AgentRequest(plan={'city':'Tokyo','days':2,**row.get('plan',{})},message=row['message'],preferences=row.get('preferences'))
            ItineraryRequest.model_validate({**req.plan.model_dump(),**row.get('changes',{})})
            for k in ('tool','also','forbid'):
                if k in row: assert row[k] in TOOLS
            if 'args' in row: TOOLS[row['tool']][0].model_validate(row['args'])
            re.compile(row.get('contains',''))
            rows[key]=(split,row,req)
    print(len(legacy),'original +',len(rows),'new cases validated for unique IDs')
    return rows

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--audit',type=Path,help='Local synthetic test responses for scoring review')
    parser.add_argument('--live',nargs='+',default=[])
    parser.add_argument('--split',choices=['dev','holdout'],default='dev')
    args=parser.parse_args()
    rows=load()
    selected=[k for k,(split,_,_) in rows.items() if split==args.split]
    keys=selected if args.live==['all'] else args.live
    assert set(keys)<=set(selected)
    if args.audit:
        args.audit.touch(exist_ok=False)
    for i,key in enumerate(keys):
        if i: time.sleep(max(0,5.15-(time.monotonic()-started)))
        split,row,req=rows[key]
        started=time.monotonic()
        try:
            with urlopen(Request('http://127.0.0.1:4173/api/agent',req.model_dump_json().encode(),{'Content-Type':'application/json'}),timeout=185) as response:
                result=AgentResponse.model_validate_json(response.read())
            if args.audit:
                with args.audit.open('a') as f:
                    print(json.dumps(dict(case=key,result=result.model_dump(mode='json',exclude={'gateway_request_ids','trace_id','traceparent','itinerary'}),solved=result.itinerary is not None),ensure_ascii=False),file=f)
            output=dict(model=result.model,prompt=result.prompt_tokens,completion=result.completion_tokens,changed=result.changed,stop=result.stop_reason,tool_errors=sum(not s.ok for s in result.steps),failures=judge(row,req,result),tools=[s.tool for s in result.steps],tokens=result.prompt_tokens+result.completion_tokens,rounds=result.rounds)
        except HTTPError as exc:
            output=dict(failures=['HTTP '+str(exc.code)])
            if exc.code in (401,403) or (exc.code==429 and not exc.headers.get('Retry-After')):
                print(json.dumps(dict(case=key,split=split,seconds=round(time.monotonic()-started,2),**output)),flush=True)
                break
        except (OSError,ValueError) as exc:
            output=dict(failures=[type(exc).__name__])
        print(json.dumps(dict(case=key,split=split,seconds=round(time.monotonic()-started,2),**output)),flush=True)
