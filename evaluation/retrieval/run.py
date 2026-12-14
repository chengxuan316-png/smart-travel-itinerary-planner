"""Retrieval ablation over the frozen question sets.

    python3 evaluation/retrieval/run.py                    # dev set, all six configurations
    python3 evaluation/retrieval/run.py --split holdout    # checks holdout.sha256 first
    python3 evaluation/retrieval/run.py --recompute        # metrics from the saved raw rows
    python3 evaluation/retrieval/run.py --linking          # entity linking only, no models

The knowledge service is on an internal network, so the probe runs inside its container
(`docker compose exec -T knowledge python -`) and prints one JSON row per question and
configuration. The redis cache is flushed first so the latencies are cold.
"""
import argparse
import hashlib
import json
import math
import statistics
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

#: name -> (mode, rewrite, entity_filter, coverage). Each row adds one thing to the one
#: before it, then the two switches are measured alone on top of the reranker. `full` is
#: the configuration of every earlier report (no coverage check); `full+coverage` adds the
#: evidence coverage check (knowledge/coverage.py), measured from the second blind set on.
CONFIGS = {
    'vector': ('vector', False, False, False),
    'hybrid': ('hybrid', False, False, False),
    'rerank': ('rerank', False, False, False),
    'rerank+rewrite': ('rerank', True, False, False),
    'rerank+filter': ('rerank', False, True, False),
    'full': ('rerank', True, True, False),
    'full+coverage': ('rerank', True, True, True),
}

PROBE = r'''
import json, time, urllib.request
import redis
print(json.dumps({"health": json.load(urllib.request.urlopen("http://localhost:8010/health", timeout=10))}), flush=True)
def flush():
    cache = redis.Redis(host="cache", socket_timeout=2, socket_connect_timeout=2)
    if not cache.flushdb() or cache.dbsize() != 0:
        raise RuntimeError("Could not verify a cold retrieval cache")
cases, configs = json.loads(INPUT)
for name, (mode, rewrite, entity_filter, coverage) in configs.items():
    # Every configuration starts from an empty cache. One flush for the whole run let
    # full+coverage reuse the reranker results of full (same cache key): 0-1 ms in the
    # blind set 2 report, which measured the cache, not the configuration.
    flush()
    for case in cases:
        body = dict(query=case["query"], mode=mode, rewrite=rewrite, entity_filter=entity_filter,
                    coverage=coverage)
        if case.get("visit"):
            body["visit"] = case["visit"]
        request = urllib.request.Request("http://localhost:8010/search", json.dumps(body).encode(),
                                         {"Content-Type": "application/json"})
        start = time.monotonic()
        data = json.load(urllib.request.urlopen(request, timeout=60))
        print(json.dumps(dict(case=case["id"], config=name, ms=round((time.monotonic()-start)*1000, 1),
                              ids=[r["id"] for r in data["results"]], entities=data.get("entities", []),
                              reranked=data.get("reranked", []), coverage=data.get("coverage"))),
              flush=True)
'''


def cases(split):
    blind = split.startswith('blind')
    path = HERE.parent / split / 'retrieval.jsonl' if blind else HERE / f'{split}.jsonl'
    if split == 'holdout' or blind:
        frozen = (path.with_suffix('.sha256') if blind else HERE / 'holdout.sha256').read_text().split()[0]
        if hashlib.sha256(path.read_bytes()).hexdigest() != frozen:
            sys.exit('holdout.jsonl changed after it was frozen')
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def configs_for(split):
    if split == "blind3":
        return {k: CONFIGS[k] for k in ("full", "full+coverage")}
    return CONFIGS


def probe(rows, compose, split):
    script = PROBE.replace('INPUT', repr(json.dumps([rows, configs_for(split)], ensure_ascii=False)))
    out = subprocess.run(['docker', 'compose', '-f', str(compose), 'exec', '-T', 'knowledge', 'python', '-'],
                         input=script, capture_output=True, text=True, check=True)
    rows = [json.loads(line) for line in out.stdout.splitlines() if line.startswith('{')]
    health = rows.pop(0)['health'] if rows and 'health' in rows[0] else {}
    approved = (ROOT / 'knowledge' / 'approved.sha256').read_text().strip()
    if health.get('catalog') != approved:
        sys.exit(f"The running knowledge service is not this checkout (it reports {health or 'no catalog'}, "
                 f"approved.sha256 is {approved[:12]}). Rebuild it: cd deploy && docker compose up -d --build --wait")
    return rows


def score(relevant, ids, k=5):
    ids = ids[:k]
    ranks = [i + 1 for i, x in enumerate(ids) if x in relevant]
    ideal = sum(1 / math.log2(i + 2) for i in range(min(len(relevant), k)))
    return dict(recall=len(ranks) / len(relevant), hit1=float(bool(ids) and ids[0] in relevant),
                mrr=1 / ranks[0] if ranks else 0.0,
                ndcg=sum(1 / math.log2(r + 1) for r in ranks) / ideal)


def p95(values):
    """Linear interpolation between order statistics (numpy's default); reports before
    2026-12-14 used the nearest rank."""
    values = sorted(values)
    if not values:
        return float('nan')
    rank = (len(values) - 1) * .95
    low = math.floor(rank)
    high = min(low + 1, len(values) - 1)
    return values[low] + (values[high] - values[low]) * (rank - low)


def mcnemar(rows, by, a, b):
    """Exact two-sided McNemar test on whether each question got the right decision
    (empty for an abstain question, non-empty for an answerable one) under a and b."""
    right = lambda c, name: bool(by[(c['id'], name)]['ids']) == bool(c['relevant'])
    only_a = sum(right(c, a) and not right(c, b) for c in rows)
    only_b = sum(right(c, b) and not right(c, a) for c in rows)
    n = only_a + only_b
    if n == 0:
        return only_a, only_b, 1.0
    k = min(only_a, only_b)
    p = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return only_a, only_b, min(1.0, 2 * p)


def report(rows, raw, split):
    by = {(r['case'], r['config']): r for r in raw}
    lines = [f'# 检索消融 · {split}（{len(rows)} 题）', '',
             '前 5 条结果计分。拒答题期望返回空；可答题返回空记为误拒。延迟为清空缓存后的单次请求。', '',
             '| 配置 | Recall@5 | Hit@1 | MRR@5 | nDCG@5 | 正确拒答 | 误拒 | p50 ms | p95 ms |',
             '|---|---|---|---|---|---|---|---|---|']
    answerable = [c for c in rows if c['relevant']]
    abstain = [c for c in rows if not c['relevant']]
    for name in CONFIGS:
        got = [by.get((c['id'], name)) for c in rows]
        if None in got:
            continue
        m = [score(c['relevant'], by[(c['id'], name)]['ids']) for c in answerable]
        avg = {k: sum(x[k] for x in m) / len(m) for k in m[0]}
        refused = sum(not by[(c['id'], name)]['ids'] for c in abstain)
        wrong = sum(not by[(c['id'], name)]['ids'] for c in answerable)
        ms = [g['ms'] for g in got]
        lines.append(f"| {name} | {avg['recall']:.3f} | {avg['hit1']:.3f} | {avg['mrr']:.3f} | {avg['ndcg']:.3f} "
                     f"| {refused}/{len(abstain)} | {wrong}/{len(answerable)} "
                     f"| {statistics.median(ms):.0f} | {p95(ms):.0f} |")
    if all((c['id'], cfg) in by for c in rows for cfg in ('full', 'full+coverage')):
        only_full, only_cov, p = mcnemar(rows, by, 'full', 'full+coverage')
        lines += ['', f'拒答/作答判断，full 对比 full+coverage（精确 McNemar）：只有 full 对 {only_full} 题，'
                      f'只有 full+coverage 对 {only_cov} 题，p = {p:.3f}。']
    kinds = sorted({c['kind'] for c in answerable})
    lines += ['', '## 按题型（full 配置，Recall@5）', '', '| 题型 | 题数 | Recall@5 |', '|---|---|---|']
    for kind in kinds:
        group = [c for c in answerable if c['kind'] == kind and (c['id'], 'full') in by]
        if group:
            value = sum(score(c['relevant'], by[(c['id'], 'full')]['ids'])['recall'] for c in group) / len(group)
            lines.append(f'| {kind} | {len(group)} | {value:.3f} |')
    for config in ('full', 'full+coverage'):
        misses = [c for c in rows if (c['id'], config) in by
                  and (score(c['relevant'], by[(c['id'], config)]['ids'])['recall'] < 1 if c['relevant']
                       else by[(c['id'], config)]['ids'])]
        if misses:
            lines += ['', f'## {config} 配置的失败题', '']
            for c in misses:
                r = by[(c['id'], config)]
                why = (r.get('coverage') or {}).get('reason') or ''
                lines.append(f"- {c['id']} {c['query']}：期望 {c['relevant'] or '拒答'}，"
                             f"得到 {r['ids'] or '空'}，实体 {r['entities'] or '无'}"
                             + (f"，覆盖检查：{why}" if why else ''))
    return '\n'.join(lines) + '\n'


def linking(rows):
    """Which questions the entity filter can answer at all, without models."""
    sys.path[:0] = [str(ROOT / 'knowledge'), str(ROOT / 'backend' / 'app')]
    import os
    os.chdir(ROOT / 'knowledge')  # server.py reads approved.sha256 from its working directory
    import server
    server.load(json.loads((ROOT / 'backend' / 'app' / 'tokyo.json').read_text()))
    reachable = blocked = leaked = 0
    for c in rows:
        entities = server.linked(c['query'])
        ok = [d for d in c['relevant'] if server.eligible(d, entities)]
        if c['relevant'] and ok:
            reachable += 1
        elif c['relevant']:
            blocked += 1
            print('unreachable', c['id'], c['query'], entities)
        elif entities:
            leaked += 1
            print('links on an abstain question', c['id'], c['query'], entities)
    print(f'reachable {reachable}, unreachable {blocked}, abstain questions that link {leaked}')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--split', choices=['dev', 'holdout', 'blind', 'blind2', 'blind3'], default='dev')
    parser.add_argument('--compose', default=ROOT / 'deploy' / 'compose.yaml')
    parser.add_argument('--recompute', action='store_true')
    parser.add_argument('--linking', action='store_true')
    parser.add_argument('--tag', help='write results-<split>-<tag>: a rerun after changes, beside the first run')
    args = parser.parse_args()
    rows = cases(args.split)
    if args.split == "blind3" and (args.tag is not None or args.linking or len(rows) != 48):
        parser.error("blind3 requires the 48 frozen rows and no tag or linking experiment")
    if args.linking:
        return linking(rows)
    name = f'{args.split}-{args.tag}' if args.tag else args.split
    raw_path = (HERE.parent / args.split / f'results-retrieval-{name}.jsonl' if args.split.startswith('blind')
                else HERE / f'results-{name}.jsonl')
    if args.split == 'blind3' and args.recompute:
        parser.error('Keep the original blind3 report. Recompute separately as post-hoc analysis.')
    if args.recompute:
        raw = [json.loads(line) for line in raw_path.read_text().splitlines()]
    else:
        if raw_path.exists():  # never overwrite a recorded run, whatever the split or tag
            sys.exit(f'{raw_path.name} is already recorded; use a new --tag.')
        raw = probe(rows, args.compose, args.split)
        expected = [(row["id"], cfg) for cfg in configs_for(args.split) for row in rows]
        if [(r["case"], r["config"]) for r in raw] != expected:
            sys.exit("Incomplete or misordered retrieval output")
        with raw_path.open("x") as output:
            output.write(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in raw))
    text = report(rows, raw, name)
    raw_path.with_name(raw_path.name.replace('results-', 'report-').replace('.jsonl', '.md')).write_text(text)
    print(text)


if __name__ == '__main__':
    main()
