"""Reproducible metrics from direct API runs. Does not invoke a model."""
import argparse
import json, math, re
from pathlib import Path
from statistics import mean
from urllib.parse import urlparse

HERE=Path(__file__).resolve().parent

def lines(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]

def pct(a,b):
    return f'{a}/{b} ({100*a/b:.1f}%)' if b else '—'

def quantile(xs,q):
    if not xs: return None
    return sorted(xs)[math.ceil(len(xs)*q)-1]

def matches(haystack,needle):
    if isinstance(needle,dict):
        return isinstance(haystack,dict) and all(k in haystack and matches(haystack[k],v) for k,v in needle.items())
    return haystack==needle

def analyse(case,result):
    steps=result['steps']
    tools=[case[k] for k in ('tool','also') if k in case]
    ok=[step for step in steps if step['ok']]
    flags={}
    if tools:
        flags['tool']=all(any(step['tool']==t for step in ok) for t in tools)
    if case.get('args'):
        flags['args']=any(step['tool']==case['tool'] and matches(step['arguments'],case['args']) for step in ok)
    if 'domain' in case:
        def good(s):
            return ('.'+(urlparse(s['source']).hostname or '')).endswith('.'+case['domain'])
        sources=result['sources']
        flags['domain']=any(good(s) for s in sources)
        if case.get('tool')=='search_knowledge':
            refs=[int(n) for n in re.findall(r'\[(\d+)\]',result['reply'])]
            flags['citation']=bool(refs) and all(0<i<=len(sources) for i in refs) and any(good(sources[i-1]) for i in refs)
    if 'changes' not in case:
        flags['unchanged']=not result['changed']
    if case.get('preview'):
        flags['preview']=result['changed'] and result['preview']
    if case.get('abstain'):
        answer=re.sub(r'\s','',result['reply'])
        flags['abstain']=bool(re.search('无法|不能|没有|不确定|未能|查不到|不清楚|暂无|没查到',answer)) and not re.search(r'\d+(日元|张票|个座位)',answer)
    return flags

def summarize(cases,results,split="dev"):
    label="开发集" if split=="dev" else "独立留出集"
    if len({r['case'] for r in results})!=len(results):
        raise ValueError('Duplicate case IDs. Keep repeats in separate runs.')
    if set(cases)!={r['case'] for r in results}:
        raise ValueError('Incomplete or mismatched split')
    n=len(results)
    successful=[r for r in results if not r['failures']]
    completed=[r for r in results if 'tokens' in r]
    elapsed=[r['seconds'] for r in results]
    stats=[f'# 旅行助手{label}实测','',
           f'共 {n} 次独立对话，每题一次。模型为 {", ".join(sorted(set(r["model"] for r in completed)))}。使用本机预览的 HTTP 接口，包含求解、检索和模型耗时，未计入请求之间的限流等待。','',
           f'按初始规则通过 **{pct(len(successful),n)}**。收到结构化回复 {len(completed)} 次。','',
           '| 指标 | 结果 |','|---|---:|',
           f'| 平均耗时 | {mean(elapsed):.2f} 秒 |',
           *[f'| P{q} | {quantile(elapsed,q/100):.2f} 秒 |' for q in (50,95,99)]]
    if completed:
        stats.extend([f'| 平均输入 / 输出 Token | {mean(r["prompt"] for r in completed):,.0f} / {mean(r["completion"] for r in completed):,.0f} |',
                      f'| 平均 / 合计 Token | {mean(r["tokens"] for r in completed):,.0f} / {sum(r["tokens"] for r in completed):,} |',
                      f'| 平均模型调用次数 | {mean(r["rounds"] for r in completed):.2f} |',
                      f'| 工具调用失败次数 | {sum(r["tool_errors"] for r in completed)} |'])
    for key,label in [('tool','所有指定工具均执行成功'),('args','指定参数匹配'),('domain','来源域名匹配'),('citation','正文编号指向指定域名'),('unchanged','无需修改的请求未被改动'),('preview','要求预览时返回预览'),('abstain','缺资料时按规则拒答')]:
        subset=[r['checks'][key] for r in completed if key in r['checks']]
        stats.append(f'| {label} | {pct(sum(subset),len(subset))} |')
    stats.extend(['','分位数用最近秩法，样本数少时 P99 为最大值。Token 仅含助手主循环，不能直接折算实际账单。分项只统计有相应断言且收到结构化回复的样本。域名和引用编号检查不等于逐句事实核验。工具报错后可能恢复，也可能是参数校验按预期拒绝了错误请求。','',
                  '## 逐题记录','','| 用例 | 初始规则 | 秒 | Token | 调用工具 |','|---|---|---:|---:|---|'])
    for r in results:
        status=', '.join(r['failures']) or '通过'
        stats.append(f'| {r["case"]} | {status} | {r["seconds"]:.2f} | {r.get("tokens","—")} | {", ".join(r.get("tools",[])) or "—"} |')
    return '\n'.join(stats)+'\n'

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--log',type=Path)
    p.add_argument('--audit',type=Path)
    p.add_argument('--split',choices=['dev','holdout'],default='dev')
    args=p.parse_args()
    split=args.split
    cases={row['id']:row for row in lines(HERE/f'{split}.jsonl')}
    destination=HERE/f'{split}-results.jsonl'
    if args.log:
        if split=='holdout' and destination.exists():
            p.error('First holdout results already recorded. Keep retests separate.')
        if not args.audit: p.error('--audit is required with --log')
        results=[json.loads(line) for line in args.log.read_text().splitlines() if line.startswith('{')]
        raw=lines(args.audit)
        audit={row['case']:row['result'] for row in raw}
        if len(raw)!=len(audit) or set(audit)!={r['case'] for r in results if 'tokens' in r}:
            raise ValueError('Missing, duplicate or unexpected audit rows')
        if any(r['split']!=split for r in results):
            raise ValueError('Unexpected split')
        for r in results:
            if 'tokens' in r:
                r['checks']=analyse(cases[r['case']],audit[r['case']])
        report=summarize(cases,results,split)
        destination.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in results))
    else:
        report=summarize(cases,lines(destination),split)
    (HERE/f'{split}-report.md').write_text(report)
    print(report.split('##')[0])
if __name__=='__main__': main()
