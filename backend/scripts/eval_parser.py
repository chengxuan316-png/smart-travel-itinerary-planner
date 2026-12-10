#!/usr/bin/env python3
"""Measure how accurately each model parses travel requests.

    python scripts/eval_parser.py                     # default models
    python scripts/eval_parser.py --models mock       # free: the fallback parser
    python scripts/eval_parser.py --models claude-haiku-4-5,claude-opus-5-5
    python scripts/eval_parser.py --only toddler,no-museums --show-all
    python scripts/eval_parser.py --models gateway:deepseek-flash,gateway:claude-haiku

A `gateway:` prefix sends the case through the LLM gateway
(`claude_parser.request_parse_via_gateway`: JSON mode, validated here) using
the gateway's model alias. That needs LLM_GATEWAY_URL and LLM_GATEWAY_KEY.

Every call goes through `claude_parser.request_parse` and `_to_preferences`,
so a model is judged on the production prompt, schema, settings and
post-processing. Unlike production, a failed call is counted as a failure
rather than handed to the mock.

Scoring is on what the planner actually consumes: the final `Preferences`,
with must_visit and exclude resolved to POI ids through the candidate
filter's own matching. A phrase that reads well but matches no POI fails.

Cases live in evals/parser_cases.json. Real models need ANTHROPIC_API_KEY in
backend/.env, and each run makes one paid call per case per model.
"""

import argparse
import json
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import anthropic  # noqa: E402

from app.candidates.filter import _matches_any, is_must_visit  # noqa: E402
from app.config import settings  # noqa: E402
from app.llm import gateway  # noqa: E402
from app.models.poi import POI, load_pois  # noqa: E402
from app.models.preferences import Preferences  # noqa: E402
from app.nlu import claude_parser, mock_parser  # noqa: E402

CASES_PATH = Path(__file__).resolve().parents[1] / "evals" / "parser_cases.json"
DEFAULT_MODELS = "claude-haiku-4-5,claude-sonnet-5-5,claude-opus-5-5"
MOCK = "mock"
GATEWAY_PREFIX = "gateway:"

#: Production gives up after this long and falls back to the mock, so a call
#: slower than this would have silently become a mock parse.
PRODUCTION_TIMEOUT_S = claude_parser._TIMEOUT_SECONDS

FIELDS = ("city", "intensity", "budget", "window", "tags", "must_visit", "exclude")


@dataclass
class Outcome:
    case_id: str
    model: str
    seconds: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    error: Optional[str] = None
    checks: Dict[str, bool] = field(default_factory=dict)
    misses: List[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.error is None and all(self.checks.values())


def _parse(model: str, case: dict, client) -> Tuple[Optional[Preferences], Outcome]:
    outcome = Outcome(case_id=case["id"], model=model)
    days = case.get("days")
    started = time.perf_counter()

    if model == MOCK:
        prefs = mock_parser.parse_preferences(case["text"], days=days)
        outcome.seconds = time.perf_counter() - started
        return prefs, outcome

    if model.startswith(GATEWAY_PREFIX):
        try:
            parsed = claude_parser.request_parse_via_gateway(case["text"], model[len(GATEWAY_PREFIX):])
            outcome.seconds = time.perf_counter() - started
            return claude_parser._to_preferences(parsed, days), outcome
        except Exception as error:  # every failure production would fall back on
            outcome.seconds = time.perf_counter() - started
            outcome.error = f"{type(error).__name__}: {error}"[:200]
            return None, outcome

    try:
        response = claude_parser.request_parse(client, case["text"], model)
    except anthropic.APIError as error:
        outcome.seconds = time.perf_counter() - started
        outcome.error = f"{type(error).__name__}: {error}"[:200]
        return None, outcome
    outcome.seconds = time.perf_counter() - started

    usage = getattr(response, "usage", None)
    if usage is not None:
        outcome.input_tokens = usage.input_tokens
        outcome.output_tokens = usage.output_tokens

    if getattr(response, "stop_reason", None) == "refusal":
        outcome.error = "refused"
        return None, outcome
    parsed = getattr(response, "parsed_output", None)
    if parsed is None:
        outcome.error = "no parsed output"
        return None, outcome
    try:
        return claude_parser._to_preferences(parsed, days), outcome
    except Exception as error:  # the same failures production falls back on
        outcome.error = f"post-processing: {error}"[:200]
        return None, outcome


def _tags_ok(tags: Dict[str, float], expect: dict) -> Tuple[bool, str]:
    present = {tag for tag, weight in tags.items() if weight > 0}
    for want in expect.get("tags_all", []):
        group = [want] if isinstance(want, str) else want
        if not present.intersection(group):
            return False, f"missing tag {'|'.join(group)}"
    for unwanted in expect.get("tags_none", []):
        if unwanted in present:
            return False, f"unwanted tag {unwanted}"
    if "tags_count" in expect and len(present) != expect["tags_count"]:
        return False, f"expected {expect['tags_count']} tags"
    return True, ""


def _score(prefs: Preferences, case: dict, pois: List[POI], outcome: Outcome) -> None:
    expect = case["expect"]
    got_tags = {t: round(w, 1) for t, w in prefs.tag_weights.items()}

    def check(name: str, ok: bool, detail: str) -> None:
        outcome.checks[name] = ok
        if not ok:
            outcome.misses.append(f"{name}: {detail}")

    cities = expect.get("city", ["Tokyo"])
    check("city", prefs.city.lower() in {c.lower() for c in cities},
          f"got {prefs.city!r}, want {cities}")

    if "intensity" in expect:
        check("intensity", prefs.daily_intensity_cap in expect["intensity"],
              f"got {prefs.daily_intensity_cap}, want {expect['intensity']}")
    if "budget" in expect:
        check("budget", prefs.budget_tier in expect["budget"],
              f"got {prefs.budget_tier}, want {expect['budget']}")
    if "start" in expect or "end" in expect:
        ok = (prefs.day_start_minute in expect.get("start", [prefs.day_start_minute])
              and prefs.day_end_minute in expect.get("end", [prefs.day_end_minute]))
        check("window", ok,
              f"got {prefs.day_start_minute}-{prefs.day_end_minute}, "
              f"want start {expect.get('start', 'any')} end {expect.get('end', 'any')}")
    if any(k in expect for k in ("tags_all", "tags_none", "tags_count")):
        ok, why = _tags_ok(prefs.tag_weights, expect)
        check("tags", ok, f"{why}; got {got_tags}")
    if "must_visit" in expect:
        ids = sorted(p.id for p in pois if is_must_visit(p, prefs))
        check("must_visit", ids == sorted(expect["must_visit"]),
              f"phrases {prefs.must_visit} -> {ids}, want {sorted(expect['must_visit'])}")
    if "exclude" in expect:
        ids = sorted(p.id for p in pois if _matches_any(p, prefs.exclude))
        check("exclude", ids == sorted(expect["exclude"]),
              f"phrases {prefs.exclude} -> {ids}, want {sorted(expect['exclude'])}")


def _validate_cases(cases: List[dict], pois: List[POI]) -> None:
    known = {p.id for p in pois}
    for case in cases:
        for key in ("must_visit", "exclude"):
            unknown = set(case["expect"].get(key, [])) - known
            if unknown:
                sys.exit(f"case {case['id']}: unknown POI ids in {key}: {sorted(unknown)}")
        for want in case["expect"].get("tags_all", []) + case["expect"].get("tags_none", []):
            for tag in [want] if isinstance(want, str) else want:
                if tag not in claude_parser.KNOWN_TAGS:
                    sys.exit(f"case {case['id']}: unknown tag {tag}")


def _percentile(values: List[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(q * (len(ordered) - 1))))]


def _report(model: str, outcomes: List[Outcome], show_all: bool) -> dict:
    passed = sum(o.passed for o in outcomes)
    errors = [o for o in outcomes if o.error]
    times = [o.seconds for o in outcomes if not o.error]
    per_field = {}
    for name in FIELDS:
        scored = [o.checks[name] for o in outcomes if name in o.checks]
        if scored:
            per_field[name] = (sum(scored), len(scored))

    print(f"\n=== {model} ===")
    print(f"cases passed  {passed}/{len(outcomes)}   call failures {len(errors)}")
    if times and model != MOCK:
        slow = sum(t > PRODUCTION_TIMEOUT_S for t in times)
        print(f"latency       median {statistics.median(times):.2f}s  "
              f"p90 {_percentile(times, 0.9):.2f}s  max {max(times):.2f}s  "
              f"over {PRODUCTION_TIMEOUT_S:.0f}s: {slow}")
        tokens_in = sum(o.input_tokens for o in outcomes)
        tokens_out = sum(o.output_tokens for o in outcomes)
        print(f"tokens        {tokens_in} in / {tokens_out} out")
    print("per field     " + "  ".join(f"{k} {a}/{b}" for k, (a, b) in per_field.items()))

    for o in outcomes:
        if o.error:
            print(f"  ERROR {o.case_id}: {o.error}")
        elif o.misses or show_all:
            print(f"  {'FAIL' if o.misses else 'ok  '} {o.case_id}: " + "; ".join(o.misses))

    return {
        "model": model,
        "passed": passed,
        "total": len(outcomes),
        "call_failures": len(errors),
        "per_field": {k: list(v) for k, v in per_field.items()},
        "latency_s": times,
        "outcomes": [o.__dict__ for o in outcomes],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--models", default=DEFAULT_MODELS,
                        help=f"comma-separated model ids, or '{MOCK}'")
    parser.add_argument("--only", help="comma-separated case ids")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--show-all", action="store_true", help="list passing cases too")
    parser.add_argument("--out", type=Path, help="write the full results as JSON")
    args = parser.parse_args()

    pois = load_pois()
    cases = json.loads(CASES_PATH.read_text())["cases"]
    _validate_cases(cases, pois)
    if args.only:
        wanted = set(args.only.split(","))
        cases = [c for c in cases if c["id"] in wanted]

    models = [m.strip() for m in args.models.split(",") if m.strip()]
    client = None
    if any(m.startswith(GATEWAY_PREFIX) for m in models) and not gateway.is_configured():
        sys.exit("LLM_GATEWAY_URL and LLM_GATEWAY_KEY are not set in backend/.env")
    if any(m != MOCK and not m.startswith(GATEWAY_PREFIX) for m in models):
        if not settings.anthropic_api_key:
            sys.exit("ANTHROPIC_API_KEY is not set in backend/.env")
        # Generous timeout: this measures latency, it does not enforce it.
        client = anthropic.Anthropic(api_key=settings.anthropic_api_key,
                                     timeout=60.0, max_retries=2)

    print(f"{len(cases)} cases x {len(models)} models")
    results = []
    for model in models:
        def run(case: dict) -> Outcome:
            prefs, outcome = _parse(model, case, client)
            if prefs is not None:
                _score(prefs, case, pois, outcome)
            return outcome

        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            outcomes = list(pool.map(run, cases))
        results.append(_report(model, outcomes, args.show_all))

    if args.out:
        args.out.write_text(json.dumps(results, indent=2))
        print(f"\nwrote {args.out}")


if __name__ == "__main__":
    main()
