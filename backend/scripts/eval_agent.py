#!/usr/bin/env python3
"""Measure how reliably the trip assistant does what a traveller asks.

    python scripts/eval_agent.py                          # every case once, AGENT_MODEL
    python scripts/eval_agent.py --repeat 3               # each case 3 times (models are not deterministic)
    python scripts/eval_agent.py --model deepseek-flash --only move-zh,ambiguous-it
    python scripts/eval_agent.py --category what-if --show-all

Each case runs `assistant.run` exactly as the API does: the production prompt,
tools, loop and solver, with the model reached through the LLM gateway
(LLM_GATEWAY_URL / LLM_GATEWAY_KEY from backend/.env). Google Places and
Mapbox are switched off so the run only uses the curated Tokyo dataset:
results are repeatable and the only paid calls are the model's.

A case is judged on what the assistant did, not on how it phrased it: where
places end up in the solved itinerary, which plan request fields changed
(touching anything not asked for is collateral damage), whether a what-if
came back as a preview, which tools ran. Every failed check is labelled
(wrong_result, missing_tool, unwanted_change, collateral_change, ...) so a
run can be read as "which kinds of mistake, how often", not just a score.

Cases live in evals/agent_cases.json. Results go to evals/results/ as JSON
(everything, including each tool call) and Markdown (the summary).
"""

import argparse
import json
import statistics
import sys
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.agent import assistant  # noqa: E402
from app.api.planning import solve_request  # noqa: E402
from app.api.schemas import AgentRequest, AgentResponse, ItineraryRequest  # noqa: E402
from app.config import settings  # noqa: E402
from app.llm import gateway  # noqa: E402
from app.models.poi import load_pois  # noqa: E402

CASES_PATH = ROOT / "evals" / "agent_cases.json"
PLACE_NAMES = json.loads((ROOT / "evals" / "place_names.json").read_text())["places"]
RESULTS_DIR = ROOT / "evals" / "results"


# ------------------------------------------------------------------ checks

@dataclass
class Check:
    name: str
    ok: bool
    label: str      # failure kind when not ok
    detail: str = ""


class Context:
    """What a check can look at: the case, the starting plan and its solve, the response."""

    def __init__(self, case: Dict[str, Any], start: ItineraryRequest, baseline_days: Dict[int, List[str]],
                 response: AgentResponse):
        self.case = case
        self.start = start
        self.baseline_days = baseline_days
        self.response = response
        self.plan = response.plan
        self.days: Dict[int, List[str]] = {
            d.day_index: [s.poi_id for s in d.stops] for d in (response.itinerary.day_plans if response.itinerary else [])
        }
        self.stops = {
            (d.day_index, s.poi_id): s for d in (response.itinerary.day_plans if response.itinerary else []) for s in d.stops
        }
        self.tools_ok = [s.tool for s in response.steps if s.ok]

    def day_of(self, poi: str) -> Optional[int]:
        return next((day for day, ids in self.days.items() if poi in ids), None)

    def all_stops(self) -> List[str]:
        return [poi for ids in self.days.values() for poi in ids]


POIS = {p.id: p for p in load_pois(settings.poi_data_path)}


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def _result(ctx: Context, ok: bool, detail: str) -> Tuple[bool, str]:
    return ok, detail


CHECKS: Dict[str, Tuple[str, Callable[[Context, Any], Tuple[bool, str]]]] = {}


def check(name: str, label: str):
    def register(fn):
        CHECKS[name] = (label, fn)
        return fn
    return register


@check("on_day", "wrong_result")
def _on_day(ctx, want: Dict[str, int]):
    actual = {poi: ctx.day_of(poi) for poi in want}
    return actual == want, f"want {want}, got {actual}"


@check("in_plan", "wrong_result")
def _in_plan(ctx, pois: List[str]):
    missing = [p for p in pois if ctx.day_of(p) is None]
    return not missing, f"missing {missing}"


@check("in_plan_any", "wrong_result")
def _in_plan_any(ctx, pois: List[str]):
    found = [p for p in pois if ctx.day_of(p) is not None]
    return bool(found), f"none of {pois}" if not found else f"found {found}"


@check("not_in_plan", "wrong_result")
def _not_in_plan(ctx, pois: List[str]):
    still = {p: ctx.day_of(p) for p in pois if ctx.day_of(p) is not None}
    return not still, f"still planned: {still}"


@check("no_category_in_plan", "wrong_result")
def _no_category(ctx, category: str):
    left = [p for p in ctx.all_stops() if POIS.get(p) and POIS[p].category == category]
    return not left, f"still planned: {left}"


@check("category_on_day", "wrong_result")
def _category_on_day(ctx, want: Dict[str, int]):
    misses = {cat: day for cat, day in want.items()
              if not any(POIS.get(p) and POIS[p].category == cat for p in ctx.days.get(day, []))}
    return not misses, f"no {misses} (day contents {[ctx.days.get(d) for d in want.values()]})"


@check("district_on_day_min", "wrong_result")
def _district_on_day(ctx, want: Dict[str, Any]):
    found = [p for p in ctx.days.get(want["day"], []) if POIS.get(p) and POIS[p].district == want["district"]]
    return len(found) >= want["min"], f"day {want['day']} has {found}"


@check("days", "wrong_result")
def _days(ctx, want: int):
    return ctx.plan.days == want, f"plan has {ctx.plan.days} days"


@check("booking", "wrong_result")
def _booking(ctx, want: Dict[str, Any]):
    minute = _minutes(want["time"])
    booked = any(b.poi_id == want["poi"] and b.day_index == want["day"] and b.minute == minute
                 for b in ctx.plan.bookings)
    stop = ctx.stops.get((want["day"], want["poi"]))
    arrives = stop is not None and stop.arrival_time == want["time"]
    return booked and arrives, f"booked={booked}, arrival={stop.arrival_time if stop else None} on day {want['day']}"


@check("day_end", "wrong_result")
def _day_end(ctx, want: Dict[str, Any]):
    limit = _minutes(want["time"])
    ends = [h.end_minute for h in ctx.plan.day_hours if h.day_index == want["day"]]
    overall = ctx.plan.overrides.day_end_minute if ctx.plan.overrides else None
    end = ends[0] if ends else overall
    return end is not None and end <= limit, f"day {want['day']} ends at minute {end}"


@check("earliest_start", "wrong_result")
def _earliest_start(ctx, hhmm: str):
    first = {day: min((ctx.stops[(day, p)].arrival_time for p in ids), default=None) for day, ids in ctx.days.items()}
    early = {day: t for day, t in first.items() if t is not None and _minutes(t) < _minutes(hhmm)}
    return not early and bool(first), f"first arrivals {first}"


@check("max_stops_per_day", "wrong_result")
def _max_stops(ctx, limit: int):
    counts = {day: len(ids) for day, ids in ctx.days.items()}
    return bool(counts) and max(counts.values()) <= limit, f"stops per day {counts}"


@check("budget_in", "wrong_result")
def _budget(ctx, allowed: List[str]):
    tier = ctx.plan.overrides.budget_tier if ctx.plan.overrides else None
    return tier in allowed, f"budget {tier}"


@check("interest", "wrong_result")
def _interest(ctx, tag: str):
    weights = (ctx.plan.overrides.tag_weights if ctx.plan.overrides else None) or {}
    return weights.get(tag, 0) > 0, f"interests {sorted(weights)}"


def _is_food(poi: str) -> bool:
    place = POIS.get(poi)
    return bool(place) and ("food" in place.tags or place.category in ("cafe", "market"))


@check("more_food", "wrong_result")
def _more_food(ctx, want: bool):
    """Either way of "more food" counts: food as an interest, or food places the plan did not have."""
    weights = (ctx.plan.overrides.tag_weights if ctx.plan.overrides else None) or {}
    before = {p for ids in ctx.baseline_days.values() for p in ids if _is_food(p)}
    added = sorted(p for p in ctx.all_stops() if _is_food(p) and p not in before)
    ok = weights.get("food", 0) > 0 or bool(added)
    return ok == want, f"food interest={weights.get('food', 0) > 0}, food places added {added}"


@check("companion", "wrong_result")
def _companion(ctx, want: Dict[str, Any]):
    person = next((c for c in ctx.plan.companions if c.name == want["name"]), None)
    if person is None:
        return False, f"companions {[c.name for c in ctx.plan.companions]}"
    hits = set(person.interests) & set(want.get("interests_any", []))
    return bool(hits) or not want.get("interests_any"), f"{person.name} interests {person.interests}"


@check("companion_avoids_category", "wrong_result")
def _companion_avoids(ctx, want: Dict[str, Any]):
    person = next((c for c in ctx.plan.companions if c.name == want["name"]), None)
    if person is None:
        return False, f"companions {[c.name for c in ctx.plan.companions]}"
    avoided = [p for p in person.avoid if POIS.get(p) and POIS[p].category == want["category"]]
    return bool(avoided), f"{person.name} avoids {person.avoid}"


@check("swap_days", "wrong_result")
def _swap_days(ctx, days: List[int]):
    a, b = days
    before_a, before_b = set(ctx.baseline_days.get(a, [])), set(ctx.baseline_days.get(b, []))
    now_a, now_b = set(ctx.days.get(a, [])), set(ctx.days.get(b, []))
    ok = len(now_a & before_b) >= len(before_b) - 1 and len(now_b & before_a) >= len(before_a) - 1
    return ok, f"day {a} now {sorted(now_a)}, day {b} now {sorted(now_b)}"


@check("changed", "unwanted_change")
def _changed(ctx, want: bool):
    return ctx.response.changed == want, f"changed={ctx.response.changed}, steps {[s.tool for s in ctx.response.steps]}"


@check("preview", "missed_preview")
def _preview(ctx, want: bool):
    return ctx.response.preview == want, f"preview={ctx.response.preview}"


@check("tools", "missing_tool")
def _tools(ctx, tools: List[str]):
    missing = [t for t in tools if t not in ctx.tools_ok]
    return not missing, f"ran {ctx.tools_ok}"


@check("touches_only", "collateral_change")
def _touches_only(ctx, allowed: List[str]):
    before = ctx.start.model_dump()
    after = ctx.plan.model_dump()
    touched = sorted(k for k in after if after.get(k) != before.get(k))
    extra = [k for k in touched if k not in allowed]
    return not extra, f"also changed {extra}" if extra else f"changed {touched}"


@check("asks_back", "reply")
def _asks_back(ctx, want: bool):
    asked = "?" in ctx.response.reply or "？" in ctx.response.reply
    return asked == want, f"reply: {ctx.response.reply[:120]!r}"


@check("reply_mentions_any", "reply")
def _reply_mentions(ctx, words: List[str]):
    found = [w for w in words if w.lower() in ctx.response.reply.lower()]
    return bool(found), f"reply: {ctx.response.reply[:120]!r}"


def judge(ctx: Context) -> List[Check]:
    results = [
        Check("answered", ctx.response.stop_reason == "answered", "step_limit", ctx.response.stop_reason),
        Check("reply", bool(ctx.response.reply.strip()), "reply", "empty reply"),
    ]
    if ctx.response.changed:
        results.append(Check("solved", ctx.response.itinerary is not None, "wrong_result", "no itinerary"))
    for name, want in ctx.case["expect"].items():
        label, fn = CHECKS[name]
        try:
            ok, detail = fn(ctx, want)
        except Exception as error:  # a check crashing is the harness's bug; show it, don't hide it
            ok, detail = False, f"check raised {error!r}"
        results.append(Check(name, ok, label, detail))
    return results


# ------------------------------------------------------------------ running

@dataclass
class Attempt:
    case: str
    category: str
    run: int
    passed: bool
    failures: List[Dict[str, str]]
    labels: List[str]
    seconds: float
    model_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    tool_errors: int = 0
    steps: List[Dict[str, Any]] = field(default_factory=list)
    reply: str = ""
    preview: bool = False
    gateway_request_ids: List[str] = field(default_factory=list)
    error: str = ""
    ungrounded: List[str] = field(default_factory=list)  # places the reply names but the model was never shown


# Everything the model was sent during the current attempt, per worker thread.
_SEEN = threading.local()


def _recording(chat: Callable[..., Any]) -> Callable[..., Any]:
    def call(messages, *args, **kwargs):
        if getattr(_SEEN, "texts", None) is not None:
            _SEEN.texts.append(json.dumps(messages, ensure_ascii=False))
        return chat(messages, *args, **kwargs)
    return call


def ungrounded_places(reply: str, seen: str) -> List[str]:
    """Places the reply names that appear nowhere in what the model was given.

    Deterministic, and only as good as evals/place_names.json: it catches a
    made-up neighbourhood or landmark that is in the table, not one that is not.
    """
    reply_l, seen_l = reply.lower(), seen.lower()
    found = []
    for key, names in PLACE_NAMES.items():
        if not any(n.lower() in reply_l for n in names):
            continue
        poi_id = key if ":" not in key else None
        if any(n.lower() in seen_l for n in names) or (poi_id and poi_id in seen_l):
            continue
        found.append(key)
    return found


_BASELINES: Dict[str, Dict[int, List[str]]] = {}


def baseline(start: ItineraryRequest) -> Dict[int, List[str]]:
    key = start.model_dump_json()
    if key not in _BASELINES:
        solved = solve_request(start)
        _BASELINES[key] = {d.day_index: [s.poi_id for s in d.stops] for d in solved.day_plans}
    return _BASELINES[key]


def run_case(case: Dict[str, Any], run: int, runner: Callable[[AgentRequest], AgentResponse]) -> Attempt:
    start = ItineraryRequest(**{"city": "Tokyo", **case.get("plan", {})})
    request = AgentRequest(message=case["message"], plan=start, history=case.get("history", []),
                           mode=case.get("mode", "auto"))
    began = time.perf_counter()
    _SEEN.texts = []
    try:
        response = runner(request)
    except Exception as error:
        return Attempt(case["id"], case["category"], run, False, [{"check": "call", "detail": repr(error)}],
                       ["error"], time.perf_counter() - began, error=f"{type(error).__name__}: {error}")
    seconds = time.perf_counter() - began
    seen = " ".join(_SEEN.texts) + " " + request.message + " " + " ".join(t.content for t in request.history)
    _SEEN.texts = None
    checks = judge(Context(case, start, baseline(start), response))
    failures = [c for c in checks if not c.ok]
    return Attempt(
        case=case["id"], category=case["category"], run=run, passed=not failures,
        failures=[{"check": c.name, "label": c.label, "detail": c.detail} for c in failures],
        labels=sorted({c.label for c in failures}), seconds=seconds,
        model_calls=len(response.gateway_request_ids), prompt_tokens=response.prompt_tokens,
        completion_tokens=response.completion_tokens, tool_errors=sum(1 for s in response.steps if not s.ok),
        steps=[{"tool": s.tool, "arguments": s.arguments, "ok": s.ok, "summary": s.summary} for s in response.steps],
        reply=response.reply, preview=response.preview, gateway_request_ids=list(response.gateway_request_ids),
        ungrounded=ungrounded_places(response.reply, seen),
    )


#: Stop early when this many attempts in a row errored and none has worked yet:
#: the model is unreachable, and the rest of the run would only add noise and cost.
ABORT_AFTER_ERRORS = 8


def evaluate(cases: List[Dict[str, Any]], repeat: int, workers: int,
             runner: Callable[[AgentRequest], AgentResponse] = assistant.run) -> List[Attempt]:
    for case in cases:  # solve every starting plan once, up front and single-threaded
        baseline(ItineraryRequest(**{"city": "Tokyo", **case.get("plan", {})}))
    jobs = [(case, r) for r in range(1, repeat + 1) for case in cases]
    state = {"errors_in_a_row": 0, "any_worked": False, "aborted": None}
    original_chat = gateway.chat
    gateway.chat = _recording(original_chat)

    def one(job):
        case, run = job
        if state["aborted"]:
            return Attempt(case["id"], case["category"], run, False, [{"check": "call", "detail": state["aborted"]}],
                           ["error"], 0.0, error=f"Aborted: {state['aborted']}")
        attempt = run_case(case, run, runner)
        if attempt.error:
            state["errors_in_a_row"] += 1
            fatal = any(w in attempt.error.lower() for w in _FATAL_429) and "ratelimited" in attempt.error.lower()
            if fatal or (not state["any_worked"] and state["errors_in_a_row"] >= ABORT_AFTER_ERRORS):
                state["aborted"] = attempt.error
        else:
            state["errors_in_a_row"] = 0
            state["any_worked"] = True
        return attempt

    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            attempts = list(pool.map(one, jobs))
    finally:
        gateway.chat = original_chat
    if state["aborted"]:
        print(f"Stopped early: {state['aborted']}", file=sys.stderr)
    return attempts


# ------------------------------------------------------------------ reporting

def summarise(attempts: List[Attempt], model: str, repeat: int) -> str:
    lines = [f"# Trip assistant eval: {model}", "",
             f"{datetime.now():%Y-%m-%d %H:%M}, {len({a.case for a in attempts})} cases × {repeat} run(s)", ""]
    errored = [a for a in attempts if a.error]
    judged = [a for a in attempts if not a.error]
    passed = sum(a.passed for a in judged)
    rate = f"{passed / len(judged):.0%}" if judged else "n/a"
    lines.append(f"**Passed {passed}/{len(judged)} ({rate})**"
                 + (f" — {len(errored)} attempts errored before the model could be judged, not counted" if errored else ""))
    if len(errored) > 0.2 * len(attempts):
        lines.append("")
        lines.append(f"> Warning: {len(errored)}/{len(attempts)} attempts errored "
                     f"({Counter(a.error.split(':')[0] for a in errored).most_common(3)}). Fix that and rerun; "
                     "these numbers say little about the model.")
    if RETRIES["rate_limited"]:
        lines.append(f"Rate-limited calls retried: {RETRIES['rate_limited']}")
    stable = [case for case, runs in _by_case(attempts).items() if all(a.passed for a in runs)]
    if repeat > 1:
        lines.append(f"Cases passing every run: {len(stable)}/{len(_by_case(attempts))}")
    if judged:
        flagged = [a for a in judged if a.ungrounded]
        lines.append(f"Replies naming a place the model was never shown: {len(flagged)}/{len(judged)} "
                     "(not part of the pass rate)")
    ok = [a for a in attempts if not a.error]
    if ok:
        lines.append(f"Median {statistics.median(a.seconds for a in ok):.1f}s, "
                     f"{statistics.mean(a.model_calls for a in ok):.1f} model calls, "
                     f"{statistics.mean(a.prompt_tokens + a.completion_tokens for a in ok):,.0f} tokens per case")
    lines += ["", "| Category | Passed |", "|---|---|"]
    by_cat = defaultdict(list)
    for a in judged:
        by_cat[a.category].append(a)
    for cat, runs in by_cat.items():
        lines.append(f"| {cat} | {sum(a.passed for a in runs)}/{len(runs)} |")
    labels = Counter(label for a in judged for label in a.labels)
    if labels:
        lines += ["", "| Failure kind | Attempts |", "|---|---|"]
        lines += [f"| {label} | {n} |" for label, n in labels.most_common()]
    flagged = [a for a in judged if a.ungrounded]
    if flagged:
        lines += ["", "## Replies naming places the model was never shown", ""]
        for a in flagged:
            lines.append(f"- {a.case} (run {a.run}): {', '.join(a.ungrounded)} — {a.reply[:160]!r}")
    failed = [a for a in judged if not a.passed]
    if failed:
        lines += ["", "## Failures", ""]
    for a in failed:
        lines.append(f"### {a.case} (run {a.run}): {', '.join(a.labels)}")
        lines += [f"- {f['check']}: {f['detail']}" for f in a.failures]
        trace = " → ".join(f"{s['tool']}({json.dumps(s['arguments'], ensure_ascii=False)}){'' if s['ok'] else ' ✗'}"
                           for s in a.steps) or "(no tools)"
        lines.append(f"- tools: {trace}")
        if a.reply:
            lines.append(f"- reply: {a.reply[:200]!r}")
        lines.append("")
    return "\n".join(lines)


def _by_case(attempts: List[Attempt]) -> Dict[str, List[Attempt]]:
    grouped = defaultdict(list)
    for a in attempts:
        grouped[a.case].append(a)
    return grouped


RETRIES = Counter()

#: A 429 that will not go away by waiting: the provider account is out of money or quota.
_FATAL_429 = ("credit", "quota", "billing", "balance", "insufficient")


def is_fatal(error: Exception) -> bool:
    return isinstance(error, gateway.GatewayRateLimited) and any(w in str(error).lower() for w in _FATAL_429)


def retry_rate_limits(chat: Callable[..., Any], attempts: int = 6, first_wait: float = 5.0) -> Callable[..., Any]:
    """Retry a call the gateway turned away for rate (429). The request never
    reached the model, so retrying it has no side effects and does not bias
    the result; without this, a key's RPM limit shows up as model failures."""
    def call(*args, **kwargs):
        wait = first_wait
        for attempt in range(attempts):
            try:
                return chat(*args, **kwargs)
            except gateway.GatewayRateLimited as error:
                if attempt == attempts - 1 or is_fatal(error):
                    raise
                RETRIES["rate_limited"] += 1
                # the gateway says when a retry would pass; otherwise back off
                time.sleep(getattr(error, "retry_after", None) or wait)
                wait = min(wait * 2, 60)
    return call


def preflight(model: str) -> None:
    """One cheap call before the run, so a wrong alias or key fails in a second, not after 126 attempts."""
    try:
        gateway.chat([{"role": "user", "content": "Reply with OK."}], model, max_tokens=5, timeout=60)
    except gateway.GatewayRateLimited as error:
        if is_fatal(error):
            sys.exit(f"Preflight call to {model!r} failed: {error}\n"
                     "The provider account behind this model has no credit or quota left; top it up and rerun.")
        # otherwise the key is just busy: the run retries these
    except gateway.GatewayError as error:
        hint = ""
        if error.status == 404:
            try:
                listed = httpx.get(settings.llm_gateway_url.rstrip("/") + "/models", timeout=10,
                                   headers={"Authorization": f"Bearer {settings.llm_gateway_key}"}).json()
                hint = ("\nModels this gateway knows: " + ", ".join(m["id"] for m in listed.get("data", []))
                        + "\n--model takes one of these aliases, not the provider's model name. "
                        "If you just changed the gateway's config, rebuild and restart it.")
            except Exception:
                pass
        sys.exit(f"Preflight call to {model!r} failed: {error}{hint}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", help="gateway model alias (default: AGENT_MODEL, else LLM_MODEL)")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--only", help="comma-separated case ids")
    parser.add_argument("--category", help="comma-separated categories")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--show-all", action="store_true", help="print passing cases too")
    parser.add_argument("--out", type=Path, help="results file stem (default evals/results/agent-<model>-<time>)")
    args = parser.parse_args()

    if not settings.llm_gateway_url or not settings.llm_gateway_key:
        sys.exit("Set LLM_GATEWAY_URL and LLM_GATEWAY_KEY in backend/.env")
    if args.model:
        settings.agent_model = args.model
    model = settings.agent_model or settings.llm_model
    settings.google_places_api_key = None   # the curated dataset only: repeatable, no Places bill
    settings.llm_gateway_client = "travel-eval"  # so the gateway can tell eval traffic from the web app's
    settings.mapbox_token = None

    cases = json.loads(CASES_PATH.read_text())["cases"]
    if args.only:
        wanted = set(args.only.split(","))
        cases = [c for c in cases if c["id"] in wanted]
    if args.category:
        wanted = set(args.category.split(","))
        cases = [c for c in cases if c["category"] in wanted]
    if not cases:
        sys.exit("no cases selected")

    preflight(model)
    gateway.chat = retry_rate_limits(gateway.chat)
    print(f"{len(cases)} cases × {args.repeat} against {model} via {settings.llm_gateway_url}", flush=True)
    attempts = evaluate(cases, args.repeat, args.workers)
    for a in attempts:
        if args.show_all or not a.passed:
            print(f"{'PASS' if a.passed else 'FAIL'} {a.case} #{a.run} {', '.join(a.labels)}"
                  + "".join(f"\n      {f['check']}: {f['detail']}" for f in a.failures))
    report = summarise(attempts, model, args.repeat)
    stem = args.out or RESULTS_DIR / f"agent-{model}-{datetime.now():%Y%m%d-%H%M%S}"
    stem.parent.mkdir(parents=True, exist_ok=True)
    # not with_suffix: a model name like gpt-5.6-luna has dots of its own
    json_path = stem.parent / (stem.name + ".json")
    md_path = stem.parent / (stem.name + ".md")
    json_path.write_text(json.dumps([asdict(a) for a in attempts], ensure_ascii=False, indent=2))
    md_path.write_text(report)
    print("\n" + report.split("## Failures")[0])
    print(f"Full results: {md_path}")


if __name__ == "__main__":
    main()
