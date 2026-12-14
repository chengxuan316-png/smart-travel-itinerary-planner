"""Prometheus metrics for the planner, served at GET /metrics.

nginx only forwards /api/, so /metrics is reachable inside the Compose network (where
Prometheus scrapes it) and not from the browser. Labels are fixed vocabularies (route
templates, tool names, error codes): nothing a traveller types becomes a label.
"""

import time

from fastapi import APIRouter, Request, Response
from app.catalog_status import snapshot
from app.venue_rules import DOCS
from prometheus_client import Gauge, CONTENT_TYPE_LATEST, REGISTRY, Counter, Histogram, generate_latest
from prometheus_client.openmetrics import exposition as openmetrics

router = APIRouter()

HTTP_REQUESTS = Counter("travel_http_requests_total", "API requests", ["route", "method", "status"])
HTTP_SECONDS = Histogram("travel_http_request_seconds", "API request latency", ["route"],
                         buckets=(.01, .05, .1, .25, .5, 1, 2.5, 5, 10, 30, 60, 120))
TURNS = Counter("travel_assistant_turns_total", "Assistant turns", ["stop_reason", "changed"])
TURN_SECONDS = Histogram("travel_assistant_turn_seconds", "Assistant turn latency",
                         buckets=(1, 2, 5, 10, 20, 30, 45, 60, 90, 120, 180))
ROUNDS = Histogram("travel_assistant_rounds", "Model calls per turn", buckets=(1, 2, 3, 4, 5, 6, 8, 10))
#: Same model label and the same numbers the gateway bills (its gateway_tokens_total), so
#: the dashboard can put the two side by side; a gap means calls from other clients or
#: tokens the gateway had to estimate.
TOKENS = Counter("travel_assistant_tokens_total", "Tokens the gateway reported", ["model", "direction"])
GATEWAY_CALLS = Counter("travel_gateway_calls_total", "Model calls sent to the gateway", ["model"])
TOOL_CALLS = Counter("travel_assistant_tool_calls_total", "Tool calls", ["tool", "outcome"])
SOLVES = Histogram("travel_solver_seconds", "Solver runs", ["outcome"],
                   buckets=(.05, .1, .25, .5, 1, 2, 4, 8, 16))
LOOKUPS = Counter("travel_knowledge_lookups_total", "Knowledge searches", ["outcome"])
#: Post-generation fact check: pass, fixed (after one rewrite), stripped, refused.
FACT_CHECKS = Counter("travel_fact_checks_total", "Assistant replies fact-checked", ["outcome"])


CATALOG = Gauge("travel_catalog_records", "Reviewed records by freshness (due is a subset of active)", ["state"])
COVERAGE = Gauge("travel_catalog_active_ratio", "Share of reviewed records in their validity window")


@router.get("/metrics", include_in_schema=False)
def metrics(request: Request) -> Response:
    status = snapshot(DOCS.values())
    COVERAGE.set(status.pop("ratio"))
    for state, count in status.items():
        CATALOG.labels(state).set(count)
    # Prometheus asks for OpenMetrics when exemplar storage is on; only that format
    # carries the trace id attached to each assistant turn (click through to Tempo).
    if "application/openmetrics-text" in request.headers.get("accept", ""):
        return Response(openmetrics.generate_latest(REGISTRY), media_type=openmetrics.CONTENT_TYPE_LATEST)
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


async def middleware(request: Request, call_next):
    started = time.monotonic()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        route = request.scope.get("route")
        template = getattr(route, "path", None) or "unmatched"
        if template != "/metrics":
            HTTP_REQUESTS.labels(template, request.method, str(status)).inc()
            HTTP_SECONDS.labels(template).observe(time.monotonic() - started)


def turn(response, seconds: float) -> None:
    exemplar = {"trace_id": response.trace_id} if response.trace_id else None
    TURNS.labels(response.stop_reason, str(response.changed).lower()).inc()
    TURN_SECONDS.observe(seconds, exemplar)
    ROUNDS.observe(response.rounds)
    TOKENS.labels(response.model, "prompt").inc(response.prompt_tokens)
    TOKENS.labels(response.model, "completion").inc(response.completion_tokens)
    GATEWAY_CALLS.labels(response.model).inc(len(response.gateway_request_ids))
    for step in response.steps:
        TOOL_CALLS.labels(step.tool if step.tool else "unknown", "ok" if step.ok else (step.code or "error")).inc()
