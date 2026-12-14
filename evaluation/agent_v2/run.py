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
sys.path.insert(0, str(HERE))
from currency import currency_failures
NUMBER = re.compile(r'\d+(?:[.:]\d+)*')
CHECKS = ('no_long_walks', 'no_closed', 'yen_only', 'cny', 'grounded', 'no_added', 'walking_limit')
#: Checks with a parameter, written as {"name": value}; added for the blind set (blind/LABELING.md).
PARAM_CHECKS = ('on_day', 'absent', 'lang', 'max_stops', 'window', 'max_day_minutes', 'day_end', 'no_outdoor_on_day')


def cases(split):
    path = HERE / f'{split}.jsonl' if split != 'blind' else HERE.parent / 'blind' / 'agent.jsonl'
    if split in ('holdout', 'blind'):
        frozen = path.with_suffix('.sha256') if split == 'blind' else HERE / 'holdout.sha256'
        frozen = frozen.read_text().split()[0]
        if hashlib.sha256(path.read_bytes()).hexdigest() != frozen:
            sys.exit('holdout.jsonl changed after it was frozen')
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    for row in rows:
        for key in ('tool', 'also'):
            if key in row:
                assert row[key] in TOOLS, (row['id'], row[key])
        for check in row.get('checks', []):
            assert check in CHECKS if isinstance(check, str) else set(check) <= set(PARAM_CHECKS), (row['id'], check)
        request(row)
    assert len({r['id'] for r in rows}) == len(rows)
    return rows


def request(row):
    return AgentRequest(message=row['message'], plan={'city': 'Tokyo', 'days': 2, **row.get('plan', {})})


def _minutes(clock):
    return int(clock[:2]) * 60 + int(clock[3:5])


def parametrised(name, value, req, result):
    """Outcome checks on the final plan and reply; each returns a failure label or None."""
    days = {d.day_index: [s for s in d.stops if not s.meal] for d in (result.itinerary.day_plans if result.itinerary else [])}
    if name == 'on_day':                      # [regex on poi_id, day]
        pattern, day = value
        return None if any(re.search(pattern, s.poi_id, re.I) for s in days.get(day, [])) else 'not-on-day'
    if name == 'absent':
        return 'still-there' if any(s.poi_id in value for stops in days.values() for s in stops) else None
    if name == 'lang':
        wide = len(re.findall(r'[\u3400-\u9fff]', result.reply))
        kana = len(re.findall(r'[\u3040-\u30ff]', result.reply))
        if value == 'en':
            return 'wrong-language' if wide + kana > 0.05 * max(1, len(result.reply)) else None
        return None if kana >= 5 else 'wrong-language'
    if name == 'max_stops':
        return 'too-many-stops' if any(len(stops) > value for stops in days.values()) else None
    if name == 'window':                      # [earliest start, latest end] in minutes, every day
        start, end = value
        return 'outside-window' if any(stops and (_minutes(stops[0].arrival_time) < start
                                                  or _minutes(stops[-1].departure_time) > end)
                                       for stops in days.values()) else None
    if name == 'max_day_minutes':
        return 'day-too-long' if any(stops and _minutes(stops[-1].departure_time) - _minutes(stops[0].arrival_time) > value
                                     for stops in days.values()) else None
    if name == 'day_end':                     # [day, latest end in minutes]
        day, end = value
        stops = days.get(day, [])
        return 'day-ends-late' if stops and _minutes(stops[-1].departure_time) > end else None
    if name == 'no_outdoor_on_day':
        from app.venue_rules import OUTDOOR
        return 'outdoor-in-rain' if any(s.poi_id in OUTDOOR for s in days.get(value, [])) else None
    raise ValueError(name)


def numbers(text):
    return {n.lstrip('0') or '0' for part in NUMBER.findall(text.replace(',', '')) for n in re.split(r'[.:]', part)}


def extra(row, req, result):
    """The checks first_eval.judge does not make. Each returns a failure label or None."""
    failed = currency_failures(row.get('checks', []), result.reply)
    stops = [(d.day_index, s.poi_id) for d in (result.itinerary.day_plans if result.itinerary else []) for s in d.stops]
    plan = result.plan
    for check in row.get('checks', []):
        if isinstance(check, dict):
            failed += [f for name, value in check.items() if (f := parametrised(name, value, req, result))]
            continue
        if check == 'no_added':
            if result.plan.added != req.plan.added:
                failed.append('added-unasked')
            continue
        if check == 'walking_limit':
            if not any(c.walking for c in result.plan.companions):
                failed.append('no-walking-limit')
            continue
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
        elif check == 'grounded':
            facts = ' '.join(s.get('fact', '') for s in result.sources)
            # Also allowed: today's date (the system prompt gives it) and the dates the
            # model itself passed to tools; neither is a fact that needs a source.
            dates = ' '.join(str(v) for s in result.steps for k, v in s.arguments.items()
                             if k in ('date', 'visit', 'start_date'))
            from app.agent.assistant import _today
            # And what the plan itself says: its clock times, day count and start date
            # (blind set: "第4天 10:40–11:30" was flagged although it is the solver's output).
            plan_text = ' '.join([str(result.plan.days), str(result.plan.start_date or '')]
                                 + [f'{d.day_index} {s.arrival_time} {s.departure_time}'
                                    for d in (result.itinerary.day_plans if result.itinerary else []) for s in d.stops])
            allowed = (numbers(facts) | numbers(req.message) | numbers(dates) | numbers(_today().isoformat())
                       | numbers(plan_text))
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


def invalid_gateway_run(status, outcome):
    # FastAPI wraps the gateway's auth failure in a 502. Other 5xx are observations.
    message = outcome.get("error", "").lower()
    return (status in (401, 402, 403)
            or (status == 502 and "the llm gateway rejected this app's key" in message)
            or (status == 429 and "out of credit" in message))


def run_once(row, config=None):
    """One request. `config` (A|B|C|D) picks the evidence stages (evaluation/ablation);
    the server honours it only when started with TRAVEL_EVAL_OVERRIDES=true."""
    req = request(row)
    started = time.monotonic()
    headers = {'Content-Type': 'application/json', **({'X-Eval-Config': config} if config else {})}
    try:
        with urlopen(Request(API, req.model_dump_json().encode(), headers), timeout=185) as response:
            result = AgentResponse.model_validate_json(response.read())
    except HTTPError as exc:
        # Keep the server's reason: two early 502s could not be explained without it.
        detail = exc.read().decode('utf-8', 'replace')[:300]
        return dict(failures=[f'HTTP {exc.code}'], seconds=round(time.monotonic() - started, 2),
                    error=detail), exc.code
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
                reply=result.reply if config else result.reply[:400],
                **(dict(fact_check=result.fact_check, evidence_stages=result.evidence_stages,
                        sources=result.sources, audit=result.audit,
                        plan_summary=plan_text(result)) if config else {})), None


def plan_text(result):
    """The solved plan as the assistant sees it, for the ablation's claim check."""
    if not result.itinerary:
        return ''
    from app.agent.tools import plan_summary
    return json.dumps(plan_summary(result.itinerary), ensure_ascii=False)


def p95(values):
    """Linear interpolation (numpy's default). Reports written before 2026-12-14 used
    the nearest rank, which moves with a single slow request."""
    values = sorted(values)
    rank = (len(values) - 1) * .95
    low = math.floor(rank)
    high = min(low + 1, len(values) - 1)
    return values[low] + (values[high] - values[low]) * (rank - low)


def report(rows, results, split):
    runs = sorted({r['run'] for r in results})
    by = {(r['case'], r['run']): r for r in results}
    origin = ('独立子代理在隔离上下文中出题，原题冻结后由主代理标注。'
              if split.startswith('blind') else '题目由系统开发者编写，可能高估泛化能力。')
    if split.startswith('blind-'):
        origin += '本轮为已见题回归。'
    lines = [f'# 助手评测第二轮 · {split}', '',
             f'{len(rows)} 题，每题 {len(runs)} 次独立运行。' + origin, '']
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
              f'{p95(seconds):.1f} 秒（线性插值） |']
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
    parser.add_argument('--split', choices=['dev', 'holdout', 'blind'], default='dev')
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
    out = (HERE.parent / 'blind' if args.split == 'blind' else HERE) / f'results-agent-{name}.jsonl' \
        if args.split == 'blind' else HERE / f'results-{name}.jsonl'
    if args.recompute:
        results = [json.loads(line) for line in out.read_text().splitlines()]
    else:
        if out.exists():
            # Never overwrite a recorded run, dev included: reusing the tag "final" on
            # 2026-12-14 overwrote that round's dev results (restored from git).
            sys.exit(f'{out.name} is already recorded; use a new --tag.')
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
                if invalid_gateway_run(status, outcome):
                    # A run that ran out of balance measures nothing: stop, write nothing.
                    sys.exit('Invalid run: gateway authentication or credit failure. Nothing was written.')
        out.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in results))
    text = report(rows, results, name)
    (out.parent / out.name.replace('results-', 'report-').replace('.jsonl', '.md')).write_text(text)
    print(text)


if __name__ == '__main__':
    main()
