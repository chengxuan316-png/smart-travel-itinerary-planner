"""End-to-end check: trip assistant -> LLM gateway -> failing primary, healthy backup.

Fixed request: "把浅草寺移到第二天". The gateway's `mock-gpt-ha` model routes to
`mock-openai` (:9000, weight 1) with `mock-openai-backup` (:9001, weight 0) as
its fallback. This script plays both upstreams with one scripted model: the
primary answers its first call with 503, every other call is served normally,
and the "model" asks for find_places -> move_to_day -> plan -> a short answer.

Then, following the gateway request ids the assistant reports back, it checks:
  - which round failed over (and that only that round did),
  - how many times move_to_day actually ran,
  - that Senso-ji ends up on day 2 and not on day 1,
  - that every round produced exactly one usage (settlement) row.

Needs a running gateway with its default mock providers and an admin token:

    cd llm-gateway && sh init-env.sh && docker compose up -d mysql redis
    java -jar target/llm-gateway-*.jar
    # Export GATEWAY_ADMIN_TOKEN from the gateway .env in a second terminal.
    cd travel/backend && .venv/bin/python ../e2e/gateway_failover.py

Ports 9000 and 9001 must be free (the gateway's own mock must not be running).
Exits non-zero if any check fails.
"""

import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

GATEWAY = os.environ.get("GATEWAY_URL", "http://localhost:8080")
ADMIN_TOKEN = os.environ["GATEWAY_ADMIN_TOKEN"]
MODEL = "mock-gpt-ha"
MESSAGE = "把浅草寺移到第二天"
TARGET = "senso-ji"


# --------------------------------------------------------------- fake model

class Upstreams:
    """Both fake upstreams: one scripted model, a log of every call."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.calls: List[Dict[str, Any]] = []
        self.primary_failures_left = 1

    def handle(self, upstream: str, request_id: str, body: Dict[str, Any]):
        with self.lock:
            if upstream == "primary" and self.primary_failures_left > 0:
                self.primary_failures_left -= 1
                self.calls.append({"upstream": upstream, "request_id": request_id, "status": 503, "reply": None})
                return 503, {"error": {"message": "overloaded (injected)", "type": "server_error"}}
            message, reply = scripted_reply(body["messages"])
            self.calls.append({"upstream": upstream, "request_id": request_id, "status": 200, "reply": reply})
        return 200, {
            "id": "chatcmpl-e2e",
            "object": "chat.completion",
            "model": body.get("model", "mock-llm"),
            "choices": [{"index": 0, "message": message,
                         "finish_reason": "tool_calls" if message.get("tool_calls") else "stop"}],
            "usage": {"prompt_tokens": 800, "completion_tokens": 20, "total_tokens": 820},
        }


def scripted_reply(messages: List[Dict[str, Any]]):
    """What a sensible model would do next, decided from the conversation so far."""
    called = [c["function"]["name"] for m in messages if m["role"] == "assistant"
              for c in m.get("tool_calls") or []]
    if not called:
        return tool_call("find_places", {"query": "Senso-ji"}), "find_places"
    last = called[-1]
    if last == "find_places":
        found = json.loads(next(m["content"] for m in reversed(messages) if m["role"] == "tool"))
        poi = next(p["poi_id"] for p in found["places"] if "senso" in p["name"].lower())
        return tool_call("move_to_day", {"poi_ids": [poi], "day": 2}), "move_to_day"
    if last == "move_to_day":
        return tool_call("plan", {}), "plan"
    return {"role": "assistant", "content": "已把浅草寺移到第二天。"}, "answer"


def tool_call(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    return {"role": "assistant", "content": None, "tool_calls": [{
        "id": f"call_{name}", "type": "function",
        "function": {"name": name, "arguments": json.dumps(args)},
    }]}


def serve(upstreams: Upstreams, name: str, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            status, payload = upstreams.handle(name, self.headers.get("X-Request-Id", ""), body)
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


# --------------------------------------------------------------- the check

def main() -> int:
    upstreams = Upstreams()
    servers = [serve(upstreams, "primary", 9000), serve(upstreams, "backup", 9001)]
    admin = httpx.Client(base_url=GATEWAY, headers={"X-Admin-Token": ADMIN_TOKEN}, timeout=10)
    try:
        # A primary left open by an earlier run would hide the failover we want to see.
        # 404 means no breaker exists yet, which is just as good.
        reset = admin.post("/admin/upstreams/mock-openai/reset")
        if reset.status_code not in (204, 404):
            reset.raise_for_status()
        created = admin.post("/admin/keys", json={"name": "e2e-failover", "balanceUsd": 1}).json()

        from app.config import settings
        from fastapi.testclient import TestClient

        from app.main import app

        settings.llm_gateway_url = f"{GATEWAY}/v1"
        settings.llm_gateway_key = created["key"]
        settings.agent_model = MODEL
        settings.mapbox_token = None
        settings.google_places_api_key = None

        plan = {"days": 2, "city": "Tokyo", "day_assignments": [{"poi_id": TARGET, "day_index": 1}]}
        response = TestClient(app).post("/api/agent", json={"message": MESSAGE, "plan": plan})
        response.raise_for_status()
        body = response.json()
        ids: List[str] = body["gateway_request_ids"]

        usage = await_usage(admin, created["id"], len(ids))
        return report(body, ids, upstreams.calls, usage)
    finally:
        for server in servers:
            server.shutdown()


def await_usage(admin: httpx.Client, key_id: int, expected: int) -> Dict[str, Any]:
    """Usage rows are written in batches; wait for them, then a little longer
    so a duplicate written late would still be caught."""
    deadline = time.time() + 15
    while True:
        usage = admin.get(f"/admin/keys/{key_id}/usage", params={"limit": 50}).json()
        if usage["requests"] >= expected or time.time() > deadline:
            break
        time.sleep(0.3)
    time.sleep(2)
    return admin.get(f"/admin/keys/{key_id}/usage", params={"limit": 50}).json()


def report(body, ids, calls, usage) -> int:
    rows = usage["recent"]
    failures: List[str] = []

    def check(ok: bool, what: str) -> None:
        print(("  ok    " if ok else "  FAIL  ") + what)
        if not ok:
            failures.append(what)

    print(f"\n请求：{MESSAGE}   模型：{MODEL}")
    print(f"回复：{body['reply']}\n")
    print("轮次  网关请求 ID                             上游调用                         用量记录")
    for round_no, rid in enumerate(ids, 1):
        tried = [c for c in calls if c["request_id"] == rid]
        trail = " -> ".join(f"{c['upstream']}:{c['status']}" for c in tried)
        mine = [r for r in rows if r["request_id"] == rid]
        row = ", ".join(f"{r['provider']} attempts={r['attempts']} {r['outcome']}" for r in mine) or "无"
        reply = next((c["reply"] for c in tried if c["status"] == 200), "-")
        print(f"{round_no:>3}   {rid}  {trail:<22} {reply:<11} {row}")
    print()

    failed_over = [n for n, rid in enumerate(ids, 1)
                   if any(c["request_id"] == rid and c["status"] == 503 for c in calls)]
    check(failed_over == [1], f"只有第 1 轮发生故障切换（实际：{failed_over}）")
    first = [c for c in calls if c["request_id"] == ids[0]]
    check([(c["upstream"], c["status"]) for c in first] == [("primary", 503), ("backup", 200)],
          "第 1 轮：主上游 503，备用上游返回工具调用")
    check(all(c["request_id"] in ids for c in calls), "上游收到的每次调用都能对回一轮助手请求")

    moves = [s for s in body["steps"] if s["tool"] == "move_to_day"]
    served_moves = [c for c in calls if c["reply"] == "move_to_day"]
    check(len(moves) == 1 and len(served_moves) == 1,
          f"move_to_day 模型下发 {len(served_moves)} 次、执行 {len(moves)} 次（应各 1 次）")

    days = {d["day_index"]: [s["poi_id"] for s in d["stops"]] for d in body["itinerary"]["day_plans"]}
    check(TARGET in days.get(2, []) and TARGET not in days.get(1, []),
          f"浅草寺在第 2 天、不在第 1 天（第 1 天 {len(days.get(1, []))} 站，第 2 天 {len(days.get(2, []))} 站）")
    check(any(a["poi_id"] == TARGET and a["day_index"] == 2 for a in body["plan"]["day_assignments"]),
          "返回的计划请求里浅草寺固定在第 2 天")

    per_id = {rid: sum(1 for r in rows if r["request_id"] == rid) for rid in ids}
    check(all(n == 1 for n in per_id.values()), f"每轮恰好一条结算记录（{list(per_id.values())}）")
    check(usage["requests"] == len(ids), f"这个 key 共 {usage['requests']} 条记录，等于轮数 {len(ids)}")
    first_row = next(r for r in rows if r["request_id"] == ids[0])
    check(first_row["provider"] == "mock-openai-backup" and first_row["attempts"] == 2,
          "第 1 轮的结算记在备用上游，attempts=2")
    check(all(r["provider"] == "mock-openai" and r["attempts"] == 1 for r in rows if r["request_id"] != ids[0]),
          "其余轮次回到主上游，attempts=1")

    print("\n全部通过" if not failures else f"\n{len(failures)} 项失败")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
