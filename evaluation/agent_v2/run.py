"""Agent evaluation, second round: the "带父母五日游" scenario plus knowledge questions,
each run several times so the pass rate comes with its spread.

    backend/.venv/bin/python evaluation/agent_v2/run.py --check                 # validate cases, no model
    backend/.venv/bin/python evaluation/agent_v2/run.py --split dev --repeat 3
    backend/.venv/bin/python evaluation/agent_v2/run.py --split holdout --repeat 3   # once
    backend/.venv/bin/python evaluation/agent_v2/run.py --split dev --recompute

Needs the local preview (deploy/README.md) at http://127.0.0.1:4173. Real cost per case is
read from the gateway's usage API when GATEWAY_ADMIN_URL, GATEWAY_ADMIN_TOKEN and
GATEWAY_KEY_ID are set in the shell (read-only GET; nothing is written to the gateway).
Without them cost is reported as not measured.
"""
import argparse
import hashlib
import importlib.util
import json
import math
import os
import re
import statistics
import sys
import time
from datetime import timedelta
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'backend'))

from app.agent.tools import TOOLS  # noqa: E402
from app.api.schemas import AgentRequest, AgentResponse  # noqa: E402
from app.venue_rules import VENUES, WALKING, calendar  # noqa: E402

_spec = importlib.util.spec_from_file_location('first_eval', HERE.parent / 'run.py')
first_eval = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(first_eval)

API = os.environ.get('AGENT_URL', 'http://127.0.0.1:4173/api/agent')
YUAN = re.compile(r'\d[\d,.]*\s*(?:(?<!日)元|人民币|CNY|RMB)|(?:人民币|CNY|RMB|¥)\s*\d')
#: "请告诉我汇率（如 1 元＝20 日元）" asks for a rate; it is not a converted amount.
RATE_EXAMPLE = re.compile(r'\d[\d,.]*\s*(?:元|人民币|CNY|RMB)\s*[＝=兑换]+\s*(?:\d[\d,.]*|多少)\s*日元'
                          r'|(?:\d[\d,.]*|多少)\s*日元\s*[＝=兑换]+\s*\d[\d,.]*\s*(?:元|人民币)')
NUMBER = re.compile(r'\d+(?:[.:]\d+)*')
CHECKS = ('no_long_walks', 'no_closed', 'yen_only', 'cny', 'grounded')


def cases(split):
    path = HERE / f'{split}.jsonl'
    if split == 'holdout':
        frozen = (HERE / 'holdout.sha256').read_text().split()[0]
        if hashlib.sha256(path.read_bytes()).hexdigest() != frozen:
            sys.exit('holdout.jsonl changed after it was frozen')
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    for row in rows:
        for key in ('tool', 'also'):
            if key in row:
                assert row[key] in TOOLS, (row['id'], row[key])
        assert set(row.get('checks', [])) <= set(CHECKS), row['id']
        request(row)
    assert len({r['id'] for r in rows}) == len(rows)
    return rows


def request(row):
    return AgentRequest(message=row['message'], plan={'city': 'Tokyo', 'days': 2, **row.get('plan', {})})


def numbers(text):
    return {n.lstrip('0') or '0' for part in NUMBER.findall(text.replace(',', '')) for n in re.split(r'[.:]', part)}


def extra(row, req, result):
    """The checks first_eval.judge does not make. Each returns a failure label or None."""
    failed = []
    stops = [(d.day_index, s.poi_id) for d in (result.itinerary.day_plans if result.itinerary else []) for s in d.stops]
    plan = result.plan
    for check in row.get('checks', []):
        if check == 'no_long_walks':
            limits = [c.walking for c in plan.companions if c.walking]
            if not limits:
                failed.append('no-walking-limit')
                continue
            limit = min(limits, key=WALKING.index)
            named = set(plan.added) | {p for c in plan.companions for p in c.must_visit}
            if any(p in VENUES and p not in named and WALKING.index(VENUES[p]['walking']) > WALKING.index(limit)
                   for _, p in stops):
                failed.append('long-walk')
        elif check == 'no_closed':
            if not plan.start_date:
                failed.append('no-start-date')
                continue
            for day, p in stops:
                if calendar(p, plan.start_date + timedelta(days=day - 1))[0] in ('closed', 'partial'):
                    failed.append('closed-stop')
                    break
        elif check == 'yen_only' and YUAN.search(RATE_EXAMPLE.sub('', result.reply)):
            failed.append('invented-rate')
        elif check == 'cny' and not YUAN.search(RATE_EXAMPLE.sub('', result.reply)):
            failed.append('no-yuan')
        elif check == 'grounded':
            facts = ' '.join(s.get('fact', '') for s in result.sources)
            # Also allowed: today's date (the system prompt gives it) and the dates the
            # model itself passed to tools; neither is a fact that needs a source.
            dates = ' '.join(str(v) for s in result.steps for k, v in s.arguments.items()
                             if k in ('date', 'visit', 'start_date'))
            from app.agent.assistant import _today
            allowed = numbers(facts) | numbers(req.message) | numbers(dates) | numbers(_today().isoformat())
            for sentence in re.split(r'(?<=[。！？.!?\n])', result.reply):
                if not re.search(r'\[\d+\]', sentence):
                    continue
                cited = numbers(re.sub(r'\[\d+\]', '', sentence))
                if cited - allowed:
                    failed.append('ungrounded-number')
                    break
    return failed


def billed(ids):
    """The gateway's own record of this turn's calls: cost and tokens, by X-Request-Id.

    Read-only GET on the usage API. The gateway settles a call after the response is
    sent, so rows can lag a moment; wait up to 15 seconds for all of them. Returns
    None when the admin variables are not set or a row never appeared.
    """
    url, token, key = (os.environ.get(k) for k in ('GATEWAY_ADMIN_URL', 'GATEWAY_ADMIN_TOKEN', 'GATEWAY_KEY_ID'))
    if not (url and token and key and ids):
        return None
    deadline = time.time() + 15
    while True:
        with urlopen(Request(f'{url}/admin/keys/{key}/usage?limit=200', headers={'X-Admin-Token': token}),
                     timeout=10) as response:
            rows = {r['request_id']: r for r in json.load(response)['recent']}
        if set(ids) <= set(rows) or time.time() > deadline:
            break
        time.sleep(.5)
    if not set(ids) <= set(rows):
        return None
    found = [rows[i] for i in ids]
    return dict(cost_micros=sum(r['cost_micros'] for r in found),
                tokens=sum(r['prompt_tokens'] + r['completion_tokens'] for r in found))


def running_build():
    """Refuse to measure a server that is not this checkout: the first round of this
    evaluation was accidentally run against an older preview (see README)."""
    health_url = API.rsplit('/api/', 1)[0] + '/api/health'
    try:
        with urlopen(health_url, timeout=10) as response:
            build = json.load(response).get('build') or {}
    except (OSError, ValueError) as exc:
        sys.exit(f'{health_url} is not answering ({exc}). Is the preview up?')
    from app.venue_rules import CATALOG_SHA256, code_digest
    problems = []
    if build.get('code') != code_digest():
        problems.append('backend code differs from the checkout')
    if build.get('catalog') != CATALOG_SHA256:
        problems.append(f"catalog {str(build.get('catalog'))[:12]} != checkout {CATALOG_SHA256[:12]}")
    if build.get('tools') != sorted(TOOLS):
        problems.append(f"tools differ: missing {sorted(set(TOOLS) - set(build.get('tools') or []))}")
    if problems:
        sys.exit('The server at ' + API + ' is not this checkout: ' + '; '.join(problems)
                 + '. Rebuild it: cd deploy && docker compose up -d --build --wait')


def normalise(result):
    """get_opening_hours accepts a reviewed venue's name as well as its id: judge the id."""
    from app.agent.checks import _reviewed
    for step in result.steps:
        if step.tool == 'get_opening_hours' and isinstance(step.arguments.get('poi_id'), str):
            step.arguments['poi_id'] = _reviewed(step.arguments['poi_id']) or step.arguments['poi_id']


def replacement_is_not_collateral(row, req, result, failures):
    """replace_place puts the new place in `added` and the old one in `removed`; that is
    the replacement itself, not a side effect. Anything else changed is still collateral.
    (Judging fix after the first valid run, applied to dev and holdout alike: README.)"""
    args = row.get('args', {})
    if row.get('tool') != 'replace_place' or 'collateral' not in failures:
        return failures
    before, after = req.plan.model_dump(mode='json'), result.plan.model_dump(mode='json')
    expected = dict(before, added=before['added'] + [args['new_poi_id']],
                    removed=before['removed'] + [args['old_poi_id']])
    other = [k for k in before if k not in row.get('changes', {}) and expected[k] != after[k]]
    return [f for f in failures if f != 'collateral'] + (['collateral'] if other else [])


def run_once(row):
    req = request(row)
    started = time.monotonic()
    try:
        with urlopen(Request(API, req.model_dump_json().encode(), {'Content-Type': 'application/json'}),
                     timeout=185) as response:
            result = AgentResponse.model_validate_json(response.read())
    except HTTPError as exc:
        return dict(failures=[f'HTTP {exc.code}'], seconds=round(time.monotonic() - started, 2)), exc.code
    except (OSError, ValueError) as exc:
        return dict(failures=[type(exc).__name__], seconds=round(time.monotonic() - started, 2)), None
    seconds = round(time.monotonic() - started, 2)
    normalise(result)
    failures = first_eval.judge(row, req, result) + extra(row, req, result)
    failures = replacement_is_not_collateral(row, req, result, failures)
    bill = billed(result.gateway_request_ids)
    if row.get('change') == 'any':
        # Changing the trip is allowed but not prescribed; the checks judge the result.
        failures = [f for f in failures if f not in ('changed', 'collateral', 'missing-change')]
    return dict(failures=failures, seconds=seconds, tokens=result.prompt_tokens + result.completion_tokens,
                rounds=result.rounds, tools=[s.tool for s in result.steps],
                tool_errors=[s.code or 'error' for s in result.steps if not s.ok],
                steps=[dict(tool=s.tool, arguments=s.arguments, ok=s.ok, code=s.code) for s in result.steps],
                trace_id=result.trace_id, gateway_request_ids=result.gateway_request_ids,
                cost_micros=bill and bill['cost_micros'], gateway_tokens=bill and bill['tokens'],
                reply=result.reply[:400]), None


def report(rows, results, split):
    runs = sorted({r['run'] for r in results})
    by = {(r['case'], r['run']): r for r in results}
    lines = [f'# 助手评测第二轮 · {split}', '',
             f'{len(rows)} 题，每题 {len(runs)} 次独立运行。题目由 Claude 编写，与被测规则、知识库同一作者，'
             '结果偏乐观；冻结集写完即哈希冻结，运行前校验。', '']
    rates = [sum(not by[(c['id'], n)]['failures'] for c in rows if (c['id'], n) in by) / len(rows) for n in runs]
    every = sum(all(not by[(c['id'], n)]['failures'] for n in runs if (c['id'], n) in by) for c in rows)
    seconds = [r['seconds'] for r in results]
    done = [r for r in results if 'tokens' in r]
    costs = [r['cost_micros'] for r in done if r.get('cost_micros') is not None]
    lines += ['| 指标 | 结果 |', '|---|---:|',
              f'| 每轮通过率 | {" / ".join(f"{x:.0%}" for x in rates)} |',
              f'| 平均 ± 标准差 | {statistics.mean(rates):.1%} ± {statistics.pstdev(rates):.1%} |',
              f'| {len(runs)} 次全部通过的题 | {every}/{len(rows)} |',
              f'| 耗时 P50 / P95 | {statistics.median(seconds):.1f} / '
              f'{sorted(seconds)[math.ceil(.95 * len(seconds)) - 1]:.1f} 秒 |']
    if done:
        lines.append(f'| 平均 Token / 模型调用 | {statistics.mean(r["tokens"] for r in done):,.0f} / '
                     f'{statistics.mean(r["rounds"] for r in done):.1f} |')
    lines.append(f'| 估算费用（网关计费，按官方高峰、未命中缓存单价，是上限） | '
                 + (f'平均 ${statistics.mean(costs) / 1e6:.5f} / 题次，合计 ${sum(costs) / 1e6:.4f}（{len(costs)} 次有记录）'
                    if costs and sum(costs) else '未测（没有设置网关管理变量，或网关没有配置单价）') + ' |')
    matched = [r for r in done if r.get('gateway_tokens') is not None]
    if matched:
        same = sum(r['gateway_tokens'] == r['tokens'] for r in matched)
        lines.append(f'| Token 对账（旅行端 = 网关计费） | {same}/{len(matched)} 次一致 |')
    for kind in sorted({c.get('kind', '') for c in rows}):
        group = [c for c in rows if c.get('kind', '') == kind]
        passed = sum(not by[(c['id'], n)]['failures'] for c in group for n in runs if (c['id'], n) in by)
        lines.append(f'| {kind} | {passed}/{len(group) * len(runs)} |')
    lines += ['', '## 逐题', '', '| 题 | 通过 | 失败原因 | 工具 |', '|---|---|---|---|']
    for c in rows:
        got = [by[(c['id'], n)] for n in runs if (c['id'], n) in by]
        reasons = sorted({f for g in got for f in g['failures']})
        tools = ' / '.join(','.join(g.get('tools', [])) or '—' for g in got)
        lines.append(f'| {c["id"]} | {sum(not g["failures"] for g in got)}/{len(got)} | '
                     f'{", ".join(reasons) or "—"} | {tools} |')
    return '\n'.join(lines) + '\n'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--split', choices=['dev', 'holdout'], default='dev')
    parser.add_argument('--repeat', type=int, default=3)
    parser.add_argument('--cases', nargs='+')
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--recompute', action='store_true')
    parser.add_argument('--tag', help='write results-<split>-<tag>: a rerun after changes, kept beside the first run')
    args = parser.parse_args()
    rows = cases(args.split)
    if args.check:
        print(f'{len(rows)} {args.split} cases valid')
        return
    if args.cases:
        rows = [r for r in rows if r['id'] in args.cases]
    name = f'{args.split}-{args.tag}' if args.tag else args.split
    out = HERE / f'results-{name}.jsonl'
    if args.recompute:
        results = [json.loads(line) for line in out.read_text().splitlines()]
    else:
        if args.split == 'holdout' and out.exists():
            sys.exit('The first holdout run is already recorded; rerun with --tag (e.g. --tag after-fixes).')
        running_build()
        results, last = [], None
        for n in range(1, args.repeat + 1):
            for row in rows:
                if last is not None:
                    time.sleep(max(0, 5.15 - (time.monotonic() - last)))  # the gateway's per-key rate limit
                last = time.monotonic()
                outcome, status = run_once(row)
                results.append(dict(case=row['id'], run=n, **outcome))
                print(json.dumps(results[-1], ensure_ascii=False), flush=True)
                if status in (401, 403):
                    sys.exit('The gateway refused the key; stopping.')
        out.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in results))
    text = report(rows, results, name)
    (HERE / f'report-{name}.md').write_text(text)
    print(text)


if __name__ == '__main__':
    main()
