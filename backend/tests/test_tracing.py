"""One traveller action is one trace: the turn, its model rounds, the gateway
calls (which carry the trace on to the gateway), the tools, the solver, and
the merge and save the page sends afterwards.

The gateway is faked at the HTTP level (httpx.MockTransport) so the real
client code runs, header injection included. Spans are collected in memory.
"""

import json
from typing import Any, Dict, List

import httpx
import pytest
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app import telemetry
from app.config import settings
from app.llm import gateway
from app.main import app

TRACE = "4bf92f3577b34da6a3ce929d0e0e4736"
PAGE_SPAN = "00f067aa0ba902b7"

_exporter = InMemorySpanExporter()
telemetry.provider().add_span_processor(SimpleSpanProcessor(_exporter))


@pytest.fixture
def spans():
    _exporter.clear()
    yield _exporter
    _exporter.clear()


def _completion(message: Dict[str, Any], request_id: str) -> httpx.Response:
    body = {"choices": [{"message": message, "finish_reason": "tool_calls" if message.get("tool_calls") else "stop"}],
            "usage": {"prompt_tokens": 900, "completion_tokens": 25}}
    return httpx.Response(200, json=body, headers={"x-request-id": request_id})


@pytest.fixture
def fake_gateway(monkeypatch):
    """A gateway that moves Senso-ji to day 2, then answers. Records request headers."""
    monkeypatch.setattr(settings, "llm_gateway_url", "http://gateway.test/v1")
    monkeypatch.setattr(settings, "llm_gateway_key", "sk-gw-test")
    monkeypatch.setattr(settings, "agent_model", "deepseek-flash")
    seen: List[httpx.Headers] = []
    replies = [
        {"role": "assistant", "content": None, "tool_calls": [{
            "id": "c1", "type": "function",
            "function": {"name": "move_to_day", "arguments": json.dumps({"poi_ids": ["senso-ji"], "day": 2})}}]},
        {"role": "assistant", "content": "浅草寺移到第二天了。"},
    ]

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers)
        return _completion(replies[len(seen) - 1], f"req-{len(seen)}")

    monkeypatch.setattr(gateway, "_new_client", lambda: httpx.Client(transport=httpx.MockTransport(handle)))
    return seen


def _ask(client: TestClient, headers: Dict[str, str]) -> Dict[str, Any]:
    response = client.post("/api/agent", headers=headers, json={
        "message": "把浅草寺移到第二天", "plan": {"days": 2, "city": "Tokyo", "added": ["senso-ji"]}})
    assert response.status_code == 200, response.text
    return response.json()


def _by_name(finished) -> Dict[str, list]:
    named: Dict[str, list] = {}
    for span in finished:
        named.setdefault(span.name, []).append(span)
    return named


def test_an_assistant_turn_is_one_tree_that_continues_the_pages_trace(fake_gateway, spans):
    body = _ask(TestClient(app), {"traceparent": f"00-{TRACE}-{PAGE_SPAN}-01"})

    finished = spans.get_finished_spans()
    assert finished and all(format(s.context.trace_id, "032x") == TRACE for s in finished)
    assert body["trace_id"] == TRACE

    named = _by_name(finished)
    turn = named["assistant.turn"][0]
    rounds = sorted(named["assistant.round"], key=lambda s: s.start_time)
    chats = sorted(named["llm.chat"], key=lambda s: s.start_time)
    assert len(rounds) == 2 and len(chats) == 2
    assert all(r.parent.span_id == turn.context.span_id for r in rounds)
    assert [c.parent.span_id for c in chats] == [r.context.span_id for r in rounds]
    # The tool runs inside the round whose model call asked for it.
    move = named["tool.move_to_day"][0]
    assert move.parent.span_id == rounds[0].context.span_id and move.attributes["tool.ok"] is True
    assert chats[0].attributes["gateway.request_id"] == "req-1"
    assert turn.attributes["assistant.rounds"] == 2
    # The final re-plan: a solve and at least one OR-Tools search, in the same trace.
    assert named["solver.solve"] and named["solver.ortools"]


def test_each_gateway_call_carries_the_trace_with_its_own_span_as_parent(fake_gateway, spans):
    _ask(TestClient(app), {"traceparent": f"00-{TRACE}-{PAGE_SPAN}-01"})

    chats = sorted(_by_name(spans.get_finished_spans())["llm.chat"], key=lambda s: s.start_time)
    sent = [headers["traceparent"] for headers in fake_gateway]
    assert sent == [f"00-{TRACE}-{format(c.context.span_id, '016x')}-01" for c in chats]


def test_a_turn_without_an_incoming_trace_starts_one_and_returns_it(fake_gateway, spans):
    body = _ask(TestClient(app), {})

    assert body["trace_id"] and len(body["trace_id"]) == 32
    assert body["traceparent"].startswith(f"00-{body['trace_id']}-")
    assert fake_gateway[0]["traceparent"].split("-")[1] == body["trace_id"]


def test_the_merge_the_page_sends_afterwards_joins_the_turns_trace(fake_gateway, spans):
    client = TestClient(app)
    body = _ask(client, {})
    plan = {"days": 2, "city": "Tokyo", "added": ["senso-ji"]}

    merged = client.post("/api/plans/merge", headers={"traceparent": body["traceparent"]}, json={
        "base": plan, "mine": body["plan"], "theirs": plan, "whose": "the assistant's change"})
    assert merged.status_code == 200, merged.text

    merges = _by_name(spans.get_finished_spans())["plan.merge"]
    assert format(merges[0].context.trace_id, "032x") == body["trace_id"]


def test_a_failed_gateway_call_is_marked_as_an_error(monkeypatch, spans):
    monkeypatch.setattr(settings, "llm_gateway_url", "http://gateway.test/v1")
    monkeypatch.setattr(settings, "llm_gateway_key", "sk-gw-test")
    monkeypatch.setattr(gateway, "_new_client", lambda: httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(429, json={"error": {"message": "slow down", "code": "rate_limit_exceeded"}},
                                       headers={"retry-after": "7"}))))

    with pytest.raises(gateway.GatewayRateLimited):
        gateway.chat([{"role": "user", "content": "hi"}], "deepseek-flash")

    chat = _by_name(spans.get_finished_spans())["llm.chat"][0]
    assert not chat.status.is_ok
    assert chat.attributes["http.response.status_code"] == 429
    assert chat.attributes["gateway.error_code"] == "rate_limit_exceeded"


def test_the_pages_polling_is_not_traced_but_saving_is(spans):
    client = TestClient(app)
    created = client.post("/api/trips", json={"plan": {"days": 2, "city": "Tokyo"}, "author": "Sean"}).json()
    spans.clear()
    trip, key = created["trip_id"], created["edit_key"]

    assert client.get(f"/api/trips/{trip}?since=1", headers={"X-Trip-Key": key}).status_code == 200
    assert spans.get_finished_spans() == ()

    saved = client.put(f"/api/trips/{trip}", headers={"X-Trip-Key": key},
                       json={"plan": {"days": 3, "city": "Tokyo"}, "base_version": 1, "author": "Sean"})
    assert saved.status_code == 200, saved.text
    assert "trip.save" in _by_name(spans.get_finished_spans())
