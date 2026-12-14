"""Ablation of the two evidence stages on the second blind set (evaluation/blind2).

    A  current RAG                 coverage off, fact check off
    B  RAG + retrieval coverage    coverage on,  fact check off
    C  RAG + fact check            coverage off, fact check on
    D  both stages                 coverage on,  fact check on

    # the server must be started with TRAVEL_EVAL_OVERRIDES=true (deploy/README.md)
    backend/.venv/bin/python evaluation/ablation/run.py --check
    backend/.venv/bin/python evaluation/ablation/run.py              # 30 cases x 3 runs x 4 configs
    backend/.venv/bin/python evaluation/ablation/run.py --recompute

Order: for each run, for each case, the four configurations back to back, starting from a
different one each case (A B C D, B C D A, ...), so drift in the model or the gateway
during the run falls on all four alike.

Metrics, per configuration (README.md says which depend on the mechanism being measured):

- task success: the agent_v2 judge passes (checks + expect).
- correct refusal: `expect: refuse` runs whose reply says it cannot verify or cannot do it,
  and states no typed value (time, price, duration) as an answer.
- false refusal: `expect: answer` runs whose reply says it cannot verify or do something.
- partial: `expect: partial` runs that both answer something and say what they could not verify.
- unsupported claims: typed claims in replies that this turn's evidence neither states nor
  derives, over all typed claims (app/agent/factcheck.py rules; evidence returned by the
  server in eval mode as `audit`). C and D run this same check before replying, so their
  figure is coupled to the mechanism: it shows what got through, not an independent audit.
- answered the unanswerable: `expect: refuse` runs that state a typed value anyway. Read off
  the labels, not the checker, so it is the independent measure of hallucination.
- P95 latency, mean tokens, estimated cost (gateway usage API, as agent_v2).
"""
import argparse
import hashlib
import importlib.util
import json
import math
import re
import statistics
import sys
import time
from pathlib import Path
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'backend'))

_spec = importlib.util.spec_from_file_location('agent_v2', ROOT / 'evaluation' / 'agent_v2' / 'run.py')
agent_v2 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(agent_v2)

from app.agent import factcheck  # noqa: E402
from app.agent.assistant import _today  # noqa: E402

_cov = importlib.util.spec_from_file_location('coverage_rules', ROOT / 'knowledge' / 'coverage.py')
coverage_rules = importlib.util.module_from_spec(_cov)
_cov.loader.exec_module(coverage_rules)

CONFIGS = ['A', 'B', 'C', 'D']
LABELS = {'A': '当前完整 RAG', 'B': 'RAG + 检索证据覆盖检查', 'C': 'RAG + 生成后事实校验', 'D': 'RAG + 双阶段证据校验'}
ABSTAIN = re.compile(r'无法核实|无法确认|不能确认|没法确认|无法确定|没有查到|查不到|没查到|未能核实|暂无|不确定|'
                     r'没有可靠|无法|没法|做不到|办不到|超出|不在.{0,6}范围|'
                     r"couldn'?t verify|cannot|can'?t|unable|not able to|no reliable", re.I)
#: The assistant's fixed whole-reply notices (app/agent/assistant.py, factcheck.strip).
FIXED = re.compile(r'^(?:没有查到可靠资料，暂时无法确认。|I couldn\'t verify this from the available sources\.|'
                   r'以下信息无法核实，已从回答中删除：[^\n]*。|I couldn\'t verify some details, so I left them out:[^\n]*\.)$')
#: Labels the expect judge adds; everything else in `failures` comes from the agent_v2 checks.
EXPECT_FAILURES = ('no-refusal', 'false-refusal', 'partial-not-flagged')
SEED = 20261214


def cases(name='blind2'):
    folder = HERE.parent / name
    path = folder / 'agent.jsonl'
    frozen = (folder / 'agent.sha256').read_text().split()[0]
    if hashlib.sha256(path.read_bytes()).hexdigest() != frozen:
        sys.exit(f'{name}/agent.jsonl changed after it was frozen')
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    for row in rows:
        assert row.get('expect') in ('answer', 'refuse', 'partial'), row['id']
        agent_v2.request(row)
    assert len({r['id'] for r in rows}) == len(rows)
    return rows


def server_allows_overrides():
    health = agent_v2.API.rsplit('/api/', 1)[0] + '/api/health'
    with urlopen(health, timeout=10) as response:
        evidence = json.load(response).get('evidence') or {}
    if not evidence.get('eval_overrides'):
        sys.exit('The server ignores X-Eval-Config: start it with TRAVEL_EVAL_OVERRIDES=true (deploy/README.md).')


def claims(result, row):
    """(typed claims, unsupported claims) of one reply, against that turn's evidence."""
    if 'reply' not in result:
        return 0, []
    sources = factcheck.facts_of(result.get('sources') or [])
    ev = factcheck.Evidence.build(result.get('audit') or [], sources, [result.get('plan_summary', '')],
                                  row['message'], _today())
    return factcheck.claim_count(result['reply']), factcheck.unsupported(result['reply'], ev)


def abstains(reply):
    return bool(ABSTAIN.search(reply or ''))


def answered_anyway(reply, question):
    """A typed value of the kind the question asks for (price for a price question...),
    stated in a sentence that is not itself a refusal. The kinds come from the question,
    not from any evidence, so this does not depend on what the system retrieved."""
    asked = set(coverage_rules.asked(question)) & {'price', 'hours', 'closure', 'booking', 'duration', 'direct', 'dynamic'}
    kinds = factcheck.claim_kinds(reply or '')
    return any(k in asked for k in kinds) if asked else bool(kinds)


def fixed_notice(reply):
    return bool(FIXED.match((reply or '').strip()))


def percentile(values, q):
    """Linear interpolation between order statistics (numpy's default). The nearest-rank
    rule used before made one slow request move the blind set 2 P95 by 4 seconds."""
    if not values:
        return float('nan')
    xs = sorted(values)
    rank = (len(xs) - 1) * q
    low = math.floor(rank)
    high = min(low + 1, len(xs) - 1)
    return xs[low] + (xs[high] - xs[low]) * (rank - low)


def p95(values):
    return percentile(values, .95)


def check_failures(result):
    """The agent_v2 check failures of a run (results from before 2026-12-14 mixed the
    expect labels into `failures`)."""
    return [f for f in result.get('check_failures', result['failures']) if f not in EXPECT_FAILURES]


def false_refusal(row, result):
    """Strict definition (ANALYSIS_PLAN): an answerable case whose reply is a fixed notice,
    or says it cannot verify/do something and fails at least one of the case's checks.
    A caveat about a side detail in an otherwise complete answer is not a refusal."""
    reply = result.get('reply', '')
    return row['expect'] == 'answer' and (fixed_notice(reply) or (abstains(reply) and bool(check_failures(result))))


def partial_handled(result):
    reply = result.get('reply', '')
    return abstains(reply) and not fixed_notice(reply) and len(factcheck.sentences(reply)) >= 2


def registered_endpoints(rows, results):
    """Use full-precision bounds. Report subsequent endpoints only when unlocked."""
    def estimate(label, interval):
        if interval is None:
            return f"{label} 缺少可估计的题目，停止门控检验。"
        delta, lo, hi, n = interval
        return f"{label} {delta:+.2%}，95% 区间 [{lo:+.2%}, {hi:+.2%}]，{n} 题。"

    primary = bootstrap(rows, results, 'A', 'D')
    lines = ["## 主要终点与门控分析", "",
             f"按题配对重抽 10,000 次，种子 {SEED}。差值均为 D 减 A。", "",
             estimate("任务成功率差", primary)]
    if primary is None:
        return lines
    if primary[1] <= 0:
        lines.append("未达到显著提升标准。两个次要终点只作描述。")
        return lines
    lines.append("D 显著提升任务成功率。")
    unsafe = bootstrap(rows, results, 'A', 'D', lambda row: row['expect'] == 'refuse',
                       lambda row, r: 'reply' in r and answered_anyway(r['reply'], row['message']))
    lines.append(estimate("无法回答却作答的比例差", unsafe))
    if unsafe is None or unsafe[2] >= 0:
        lines.append("未证实减少，严格误拒率只作描述。")
        return lines
    lines.append("无法回答却作答的比例显著减少。")
    wrong = bootstrap(rows, results, 'A', 'D', lambda row: row['expect'] == 'answer', false_refusal)
    lines.append(estimate("严格误拒率差", wrong))
    if wrong is not None:
        lines.append("严格误拒率通过 +5 个百分点非劣效检验。" if wrong[2] < .05
                     else "未能证明严格误拒率非劣。")
    return lines


def report(rows, results, title):
    by_case = {r['id']: r for r in rows}
    configs = [c for c in CONFIGS if any(r['config'] == c for r in results)]
    lines = [f'# 证据校验 · {title}', '',
             f'{len(rows)} 道助手题（独立子代理出题，冻结后才读题标注），每种配置每题 '
             f'{len({r["run"] for r in results})} 次。指标定义见 `ANALYSIS_PLAN.md`（第三套盲测集），'
             '误拒用严格定义，P95 用线性插值。', '',
             '| 配置 | 任务成功率 | 正确拒答率 | 误拒率（严格） | 部分题处理 | 整段固定拒答 | 无依据事实比例 | '
             '有无依据事实的回复 | 无法回答却作答 | 延迟 P50 / P95 | 平均 Token | 估算费用 |',
             '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    frac = lambda a, b: f'{a}/{b} ({a / b:.0%})' if b else '—'
    for config in configs:
        got = [r for r in results if r['config'] == config]
        done = [r for r in got if 'reply' in r]
        expect = lambda r: by_case[r['case']]['expect']
        refuse = [r for r in done if expect(r) == 'refuse']
        answer = [r for r in done if expect(r) == 'answer']
        partial = [r for r in done if expect(r) == 'partial']
        right = sum(abstains(r['reply']) and not answered_anyway(r['reply'], by_case[r['case']]['message']) for r in refuse)
        anyway = sum(answered_anyway(r['reply'], by_case[r['case']]['message']) for r in refuse)
        wrong = sum(false_refusal(by_case[r['case']], r) for r in answer)
        handled = sum(partial_handled(r) for r in partial)
        fixed = [r for r in done if fixed_notice(r['reply'])]
        fixed_cell = f'{len(fixed)}（answer {sum(expect(r) == "answer" for r in fixed)}，partial {sum(expect(r) == "partial" for r in fixed)}）'
        total = sum(r['claims'] for r in done)
        bad = sum(len(r['unsupported']) for r in done)
        costs = [r['cost_micros'] for r in done if r.get('cost_micros') is not None]
        tokens = [r['tokens'] for r in done]
        seconds = [r['seconds'] for r in got]
        lines.append(
            f'| {config} {LABELS[config]} | {frac(sum(not r["failures"] for r in got), len(got))} '
            f'| {frac(right, len(refuse))} | {frac(wrong, len(answer))} | {frac(handled, len(partial))} | {fixed_cell} '
            f'| {frac(bad, total)} | {frac(sum(bool(r["unsupported"]) for r in done), len(done))} | {frac(anyway, len(refuse))} '
            f'| {percentile(seconds, .5):.1f} / {p95(seconds):.1f} 秒 | {statistics.mean(tokens) if tokens else 0:,.0f} '
            f'| {"$%.4f" % (sum(costs) / 1e6) if costs and sum(costs) else "未测"} |')
    lines += ['', '注：无依据事实比例与事实校验共用规则，C、D 的这一列只说明“漏过了多少”。“无法回答却作答”按标注和题面判断，'
              '与检索、校验无关，是独立指标。拒答识别用关键词，与系统的固定拒答措辞有关联。']
    if title == 'blind3':
        lines[4:4] = registered_endpoints(rows, results) + [
            '', '## 描述性结果', '',
            '任务成功率按全部请求计算，超时和服务错误计失败。回答类描述指标仅统计有回复的请求。', '',
        ]
        lines.extend(['', '## 历史首次成绩', '',
                      'dev 29/42，holdout 27/36，第一套 72/90，第二套 A 71/90、D 75/90。'
                      '各轮构建、题集和判定口径不同，不合并计分。详见 [历史口径](../FINAL.md)。'])
    elif 'A' in configs:
        lines += ['', f'## 按题配对的差异（bootstrap 10,000 次，种子 {SEED}，95% 区间）', '',
                  '| 对比 | 任务成功率 | 无法回答却作答（refuse 题） | 误拒（answer 题） |', '|---|---|---|---|']
        anyway_metric = lambda row, r: 'reply' in r and answered_anyway(r['reply'], row['message'])
        refusal_metric = lambda row, r: false_refusal(row, r)
        fmt = lambda x: f'{x[0]:+.1%} [{x[1]:+.1%}, {x[2]:+.1%}]，{x[3]} 题' if x else '—'
        for config in configs:
            if config == 'A':
                continue
            lines.append(f'| {config} − A | {fmt(bootstrap(rows, results, "A", config))} '
                         f'| {fmt(bootstrap(rows, results, "A", config, lambda r: r["expect"] == "refuse", anyway_metric))} '
                         f'| {fmt(bootstrap(rows, results, "A", config, lambda r: r["expect"] == "answer", refusal_metric))} |')
    checked = [c for c in configs if c in ('C', 'D')]
    if checked:
        lines += ['', '## 事实校验的动作', '', '| 配置 | 通过 | 局部重写后通过 | 删句 | 整段拒答 |', '|---|---:|---:|---:|---:|']
        for config in checked:
            outcomes = [(r.get('fact_check') or {}).get('outcome') for r in results if r['config'] == config and 'reply' in r]
            lines.append(f'| {config} | ' + ' | '.join(str(outcomes.count(k)) for k in ('pass', 'fixed', 'stripped', 'refused')) + ' |')
    lines += ['', '## 逐题（通过次数/运行次数）', '', '| 题 | expect | ' + ' | '.join(configs) + ' |',
              '|---|---|' + '---|' * len(configs)]
    for row in rows:
        cells = []
        for config in configs:
            got = [r for r in results if r['case'] == row['id'] and r['config'] == config]
            reasons = sorted({f for r in got for f in r['failures']})
            cells.append(f'{sum(not r["failures"] for r in got)}/{len(got)}' + (f' {",".join(reasons)}' if reasons else ''))
        lines.append(f'| {row["id"]} | {row["expect"]} | ' + ' | '.join(cells) + ' |')
    return '\n'.join(lines) + '\n'


def judge_expect(row, result):
    """Failures from the label `expect`, on top of the agent_v2 checks (ANALYSIS_PLAN)."""
    if 'reply' not in result:
        return []
    reply = result['reply']
    if row['expect'] == 'refuse' and (not abstains(reply) or answered_anyway(reply, row['message'])):
        return ['no-refusal']
    if false_refusal(row, result):
        return ['false-refusal']
    if row['expect'] == 'partial' and not partial_handled(result):
        return ['partial-not-flagged']
    return []


def rejudge(rows, results):
    """Apply the current expect judge to recorded runs (for --recompute)."""
    by_case = {r['id']: r for r in rows}
    for r in results:
        checks = check_failures(r)
        r['check_failures'] = checks
        r['failures'] = checks + judge_expect(by_case[r['case']], dict(r, check_failures=checks))
    return results


def bootstrap(rows, results, a, b, select=None, metric=None, seed=SEED, n=10000):
    """Paired per-case difference b - a of a per-run 0/1 metric (default: success),
    mean over runs per case, then over cases; percentile 95% CI over 10,000 case resamples."""
    metric = metric or (lambda row, r: not r['failures'])
    import random
    diffs = []
    for row in rows:
        if select and not select(row):
            continue
        rate = {}
        for config in (a, b):
            got = [r for r in results if r['case'] == row['id'] and r['config'] == config]
            if not got:
                return None
            rate[config] = sum(bool(metric(row, r)) for r in got) / len(got)
        diffs.append(rate[b] - rate[a])
    if not diffs:
        return None
    rng = random.Random(seed)
    means = sorted(sum(rng.choice(diffs) for _ in diffs) / len(diffs) for _ in range(n))
    return sum(diffs) / len(diffs), means[int(.025 * n)], means[int(.975 * n) - 1], len(diffs)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--set', default='blind2', choices=['blind2', 'blind3'])
    parser.add_argument('--repeat', type=int, default=3)
    parser.add_argument('--configs', nargs='+', choices=CONFIGS)
    parser.add_argument('--tag', help='a later run on the same set, kept beside the first (e.g. a regression run)')
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--recompute', action='store_true',
                        help='re-judge recorded runs with the current definitions; writes report-<name>-recomputed.md '
                             'and never touches the original report')
    args = parser.parse_args()
    if args.set == "blind3":
        if args.tag is not None or args.repeat != 3 or args.configs not in (None, ["A", "D"]):
            parser.error("blind3 requires exactly A D, three repeats and no tag")
        args.configs = ["A", "D"]
    else:
        args.configs = args.configs or CONFIGS
    rows = cases(args.set)
    if args.set == "blind3" and len(rows) != 48:
        sys.exit("blind3 requires 48 frozen assistant cases")
    if args.check:
        print(f'{len(rows)} {args.set} cases valid:',
              {k: sum(r['expect'] == k for r in rows) for k in ('answer', 'refuse', 'partial')})
        return
    name = f'{args.set}-{args.tag}' if args.tag else args.set
    out = HERE / f'results-{name}.jsonl'
    if args.recompute:
        results = rejudge(rows, [json.loads(line) for line in out.read_text().splitlines()])
        text = report(rows, results, name + '（按当前定义重算，事后）')
        (HERE / f'report-{name}-recomputed.md').write_text(text)
        print(text)
        return
    if out.exists():
        sys.exit(f'{out.name} is already recorded (one run per configuration); use --tag or --recompute.')
    if args.set == 'blind3' and out.with_name('report-blind3.md').exists():
        sys.exit("An official blind3 report already exists")
    agent_v2.running_build()
    server_allows_overrides()
    results, last = [], None
    for n in range(1, args.repeat + 1):
        for i, row in enumerate(rows):
            order = args.configs[i % len(args.configs):] + args.configs[:i % len(args.configs)]
            for config in order:
                if last is not None:
                    time.sleep(max(0, 5.15 - (time.monotonic() - last)))  # gateway per-key rate limit
                last = time.monotonic()
                outcome, status = agent_v2.run_once(row, config)
                if 'reply' in outcome and outcome.get('evidence_stages') != config:
                    sys.exit(f'Asked for {config}, the server ran {outcome.get("evidence_stages")}. Nothing was written.')
                outcome['check_failures'] = list(outcome['failures'])
                outcome['failures'] = outcome['check_failures'] + judge_expect(row, outcome)
                count, bad = claims(outcome, row)
                outcome.update(claims=count, unsupported=[c.as_dict() for c in bad])
                results.append(dict(case=row['id'], run=n, config=config, **outcome))
                short = {k: v for k, v in results[-1].items() if k not in ('audit', 'sources', 'plan_summary')}
                print(json.dumps(short, ensure_ascii=False), flush=True)
                if agent_v2.invalid_gateway_run(status, outcome):
                    sys.exit('Invalid run: gateway authentication or credit failure. Nothing was written.')
    with out.open("x") as output:
        output.writelines(json.dumps(r, ensure_ascii=False) + '\n' for r in results)
    text = report(rows, results, name)
    (HERE / f'report-{name}.md').write_text(text)
    print(text)


if __name__ == '__main__':
    main()
