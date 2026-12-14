"""Recheck only currency assertions in saved replies. Never call the API."""
import argparse
import json
from run import HERE, cases, report, currency_failures


def rescore(split, tag):
    rows = cases(split)
    index = {r['id']:r for r in rows}
    path = HERE / f'results-{split}-{tag}.jsonl'
    results = [json.loads(line) for line in path.read_text().splitlines()]
    pairs = {(r['case'],r['run']) for r in results}
    if len(pairs)!=len(results) or pairs!={(k,n) for k in index for n in {i['run'] for i in results}}:
        raise ValueError('Incomplete or duplicate observations')
    changes = []
    for r in results:
        checks = index[r['case']].get('checks',[])
        if 'reply' not in r or not ('cny' in checks or 'yen_only' in checks):
            continue
        if len(r['reply']) == 400:
            raise ValueError('Possibly truncated reply: '+r['case'])
        old = r['failures']
        new = [f for f in old if f not in ('no-yuan','invented-rate')]
        new += currency_failures(checks, r['reply'])
        if set(old)!=set(new):
            changes.append(f"- {r['case']} 第 {r['run']} 次，{old or '通过'} → {new or '通过'}")
        r['failures'] = new
    text = report(rows,results,split+'-'+tag+'-currency')
    text += '\n## 离线复算说明\n\n仅复核原回答中的人民币金额标记，不验证换算数值。其余判定、费用和耗时来自原记录。未重新请求模型。\n\n'
    text += '\n'.join(changes)+'\n'
    dest = HERE/f'report-{split}-{tag}-currency.md'
    with dest.open('x') as f:
        f.write(text)
    print(dest, len(changes), 'changed', sum(not r['failures'] for r in results),'/',len(results))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--tag',required=True)
    args = parser.parse_args()
    for split in ('dev','holdout'):
        rescore(split,args.tag)
