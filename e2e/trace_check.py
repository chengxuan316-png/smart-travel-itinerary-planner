"""End-to-end check: one assistant turn is one trace across both services, in Tempo.

Fixed request "把浅草寺移到第二天", the same scripted model and injected
failover as gateway_failover.py (the primary upstream fails its first call).
The page's follow-up merge is sent with the turn's traceparent, as the page
does. Then the trace is fetched back from Tempo and checked:

  - spans from travel-backend and llm-gateway share one trace id,
  - every gateway request hangs under the llm.chat span that sent it,
  - the failed round shows two upstream attempts, the others one,
  - the upstream received a traceparent naming the attempt span,
  - the tools, the OR-Tools solves and the merge are in the same tree.

It ends by printing the tree with durations: where the time went.

Needs Tempo and a gateway exporting traces:

    cd llm-gateway && docker compose --profile monitoring up -d
    TRACING_EXPORT=true GATEWAY_ADMIN_TOKEN=e2e-admin java -jar target/llm-gateway-*.jar
    cd travel/backend && OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318 \\
        .venv/bin/python ../e2e/trace_check.py

Ports 9000 and 9001 must be free. Exits non-zero if any check fails.
"""

import os
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from gateway_failover import ADMIN_TOKEN, GATEWAY, MESSAGE, MODEL, TARGET, Upstreams, serve  # noqa: E402

TEMPO = os.environ.get("TEMPO_URL", "http://localhost:3200")


class TracedUpstreams(Upstreams):
    """The scripted upstreams, also keeping the traceparent each call carried."""

    def __init__(self) -> None:
        super().__init__()
        self.traceparents: List[str] = []


def main() -> int:
    if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        print("Set OTEL_EXPORTER_OTLP_ENDPOINT (e.g. http://localhost:4318) so the backend exports its spans.")
        return 2
    upstreams = TracedUpstreams()
    servers = [serve(upstreams, "primary", 9000), serve(upstreams, "backup", 9001)]
    _record_traceparents(servers, upstreams)
    admin = httpx.Client(base_url=GATEWAY, headers={"X-Admin-Token": ADMIN_TOKEN}, timeout=10)
    try:
        reset = admin.post("/admin/upstreams/mock-openai/reset")
        if reset.status_code not in (204, 404):
            reset.raise_for_status()
        created = admin.post("/admin/keys", json={"name": "e2e-trace", "balanceUsd": 1}).json()

        from fastapi.testclient import TestClient

        from app import telemetry
        from app.config import settings
        from app.main import app

        settings.llm_gateway_url = f"{GATEWAY}/v1"
        settings.llm_gateway_key = created["key"]
        settings.agent_model = MODEL
        settings.mapbox_token = None
        settings.google_places_api_key = None

        client = TestClient(app)
        plan = {"days": 2, "city": "Tokyo", "day_assignments": [{"poi_id": TARGET, "day_index": 1}]}
        started = time.time()
        response = client.post("/api/agent", json={"message": MESSAGE, "plan": plan})
        response.raise_for_status()
        body = response.json()
        # What the page does next with an applied change: merge it, sending the turn's trace.
        client.post("/api/plans/merge", headers={"traceparent": body["traceparent"]}, json={
            "base": plan, "mine": body["plan"], "theirs": plan, "whose": "the assistant's change",
        }).raise_for_status()
        telemetry.provider().force_flush()
        print(f"\n请求：{MESSAGE}   用时 {time.time() - started:.2f}s   trace_id={body['trace_id']}")

        spans = await_trace(body["trace_id"], expected_rounds=len(body["gateway_request_ids"]))
        return report(body, spans, upstreams.traceparents)
    finally:
        for server in servers:
            server.shutdown()


def _record_traceparents(servers, upstreams: TracedUpstreams) -> None:
    """Wrap the fake upstreams' handler so each call's traceparent is kept."""
    for server in servers:
        handler = server.RequestHandlerClass
        original = handler.do_POST

        def do_post(self, _original=original):
            upstreams.traceparents.append(self.headers.get("traceparent", ""))
            _original(self)

        handler.do_POST = do_post


def await_trace(trace_id: str, expected_rounds: int) -> List[Dict[str, Any]]:
    """Fetch the trace from Tempo until both services' spans are in.

    The gateway batches its exports (a few seconds), so poll."""
    deadline = time.time() + 30
    spans: List[Dict[str, Any]] = []
    while time.time() < deadline:
        found = httpx.get(f"{TEMPO}/api/traces/{trace_id}", timeout=5)
        if found.status_code == 200:
            spans = flatten(found.json())
            gateway_roots = [s for s in spans if s["service"] == "llm-gateway" and s["kind"] == "SPAN_KIND_SERVER"]
            if len(gateway_roots) >= expected_rounds and any(s["name"] == "plan.merge" for s in spans):
                return spans
        time.sleep(1)
    return spans


def flatten(trace: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Tempo's OTLP JSON → one dict per span, with its service name."""
    spans = []
    for batch in trace.get("batches") or trace.get("resourceSpans") or []:
        attrs = {a["key"]: a["value"] for a in batch["resource"]["attributes"]}
        service = attrs.get("service.name", {}).get("stringValue", "?")
        for scope in batch.get("scopeSpans") or batch.get("instrumentationLibrarySpans") or []:
            for span in scope["spans"]:
                spans.append({
                    "service": service,
                    "name": span["name"],
                    "kind": span.get("kind", ""),
                    "id": span["spanId"],
                    "parent": span.get("parentSpanId", ""),
                    "start": int(span["startTimeUnixNano"]),
                    "end": int(span["endTimeUnixNano"]),
                    "attrs": {a["key"]: next(iter(a["value"].values()), None) for a in span.get("attributes", [])},
                    "error": span.get("status", {}).get("code") == "STATUS_CODE_ERROR",
                })
    return spans


def _hex(span_id: str) -> str:
    """Tempo returns span ids base64-encoded; traceparent uses hex."""
    import base64
    try:
        return base64.b64decode(span_id).hex()
    except ValueError:
        return span_id


def report(body, spans, traceparents) -> int:
    failures: List[str] = []

    def check(ok: bool, what: str) -> None:
        print(("  ok    " if ok else "  FAIL  ") + what)
        if not ok:
            failures.append(what)

    by_id = {s["id"]: s for s in spans}
    named = defaultdict(list)
    for s in spans:
        named[s["name"]].append(s)
    rounds = len(body["gateway_request_ids"])

    print_tree(spans)
    print()
    check({s["service"] for s in spans} >= {"travel-backend", "llm-gateway"},
          f"同一条 trace 里有两个服务的 span（{sorted({s['service'] for s in spans})}）")
    chats = named["llm.chat"]
    gateway_roots = [s for s in spans if s["service"] == "llm-gateway" and not by_id.get(s["parent"], {}).get("service") == "llm-gateway"]
    check(len(chats) == rounds, f"每轮一个 llm.chat span（{len(chats)} 个，{rounds} 轮）")
    check(len(gateway_roots) == rounds and all(by_id.get(g["parent"], {}).get("name") == "llm.chat" for g in gateway_roots),
          "网关每个请求都挂在发出它的 llm.chat 下面")
    attempts = named["gateway.upstream.attempt"]
    per_request = defaultdict(list)
    for a in attempts:
        per_request[a["parent"]].append(a)
    counts = sorted(len(v) for v in per_request.values())
    check(counts == [1] * (rounds - 1) + [2], f"切换的那轮有 2 次上游尝试，其余各 1 次（{counts}）")
    failed = [a for a in attempts if a["attrs"].get("result") == "retryable_status"]
    check(len(failed) == 1 and failed[0]["error"], "失败的那次尝试标成错误（主上游 503）")
    attempt_ids = {_hex(a["id"]) for a in attempts}
    sent_parents = {tp.split("-")[2] for tp in traceparents if tp.count("-") == 3}
    check(len(traceparents) == rounds + 1 and sent_parents == attempt_ids,
          "上游收到的每个 traceparent 都指向对应的尝试 span")
    for name in ("assistant.turn", "tool.find_places", "tool.move_to_day", "tool.plan",
                 "solver.solve", "solver.ortools", "gateway.quota.admit", "gateway.relay",
                 "gateway.settle", "plan.merge"):
        check(bool(named[name]), f"有 {name}")
    turn = named["assistant.turn"][0] if named["assistant.turn"] else None
    if turn:
        check(all(_under(r, turn, by_id) for r in named["assistant.round"]), "每一轮都在 assistant.turn 下面")

    print("\n全部通过" if not failures else f"\n{len(failures)} 项失败")
    return 1 if failures else 0


def _under(span, ancestor, by_id) -> bool:
    while span:
        if span["parent"] == ancestor["id"]:
            return True
        span = by_id.get(span["parent"])
    return False


def print_tree(spans: List[Dict[str, Any]]) -> None:
    """The trace as an indented list: start offset, duration, service, name."""
    by_id = {s["id"]: s for s in spans}
    children = defaultdict(list)
    roots = []
    for s in spans:
        (children[s["parent"]] if s["parent"] in by_id else roots).append(s)
    t0 = min(s["start"] for s in spans)
    skip = {"http send", "http receive"}

    def walk(span, depth):
        if any(span["name"].endswith(x) for x in skip):
            return
        ms = (span["end"] - span["start"]) / 1e6
        offset = (span["start"] - t0) / 1e6
        note = _note(span)
        mark = " ✗" if span["error"] else ""
        print(f"  {offset:>7.0f}ms {ms:>7.1f}ms  {'  ' * depth}{span['name']}{mark}  [{span['service']}]{note}")
        for child in sorted(children[span["id"]], key=lambda c: c["start"]):
            walk(child, depth + 1)

    print("\n  开始      用时")
    for root in sorted(roots, key=lambda r: r["start"]):
        walk(root, 0)


def _note(span) -> str:
    a = span["attrs"]
    keys = ("provider", "result", "assistant.round", "gateway.request_id", "solver.problem", "decision")
    parts = [f"{k.split('.')[-1]}={a[k]}" for k in keys if a.get(k) not in (None, "")]
    return ("  " + " ".join(parts)) if parts else ""


if __name__ == "__main__":
    sys.exit(main())
