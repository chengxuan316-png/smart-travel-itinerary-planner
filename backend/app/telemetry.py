"""Tracing: one trace per traveller action, across this backend and the gateway.

A request to the assistant becomes a tree: the turn, each model round, the
gateway call inside it (the gateway continues the same trace from the
`traceparent` header it is sent), each tool, and every OR-Tools solve. The
point is to answer "why did that take twelve seconds?" by looking, not guessing.

Spans are always recorded, so trace ids exist for logs and responses, but they
leave the process only when an OTLP endpoint is configured
(OTEL_EXPORTER_OTLP_ENDPOINT, e.g. http://localhost:4318 for the Tempo in
docker-compose). Without one, nothing is sent and nothing logs errors.
"""
from __future__ import annotations

import logging
from typing import Dict, Optional

from opentelemetry import propagate, trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.trace.sampling import (
    ALWAYS_ON, Decision, ParentBased, Sampler, SamplingResult,
)
from opentelemetry.trace import SpanKind

logger = logging.getLogger(__name__)

SERVICE_NAME = "travel-backend"

tracer = trace.get_tracer("travel")

_provider: Optional[TracerProvider] = None

#: Requests the page sends on a timer. Traced, they would bury the traces of
#: real actions in Grafana's search.
_POLLING = frozenset({"GET /api/trips/{trip_id}", "GET /health"})


class _SkipPolling(Sampler):
    """Record everything except the page's polling (when it starts a trace)."""

    def should_sample(self, parent_context, trace_id, name, kind=None, attributes=None, links=None,
                      trace_state=None) -> SamplingResult:
        if kind == SpanKind.SERVER and name in _POLLING:
            return SamplingResult(Decision.DROP)
        return ALWAYS_ON.should_sample(parent_context, trace_id, name, kind, attributes, links, trace_state)

    def get_description(self) -> str:
        return "SkipPolling"


def provider() -> TracerProvider:
    """The process's tracer provider, created on first use."""
    global _provider
    if _provider is None:
        _provider = TracerProvider(
            resource=Resource.create({"service.name": SERVICE_NAME}),
            sampler=ParentBased(root=_SkipPolling()),
        )
        trace.set_tracer_provider(_provider)
    return _provider


def setup(app, otlp_endpoint: Optional[str]) -> None:
    """Record spans for every API request; export them if an endpoint is set."""
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    tracer_provider = provider()
    if otlp_endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        endpoint = otlp_endpoint.rstrip("/")
        if not endpoint.endswith("/v1/traces"):
            endpoint += "/v1/traces"
        tracer_provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
        logger.info("exporting traces to %s", endpoint)
    # Without exclude_spans every request also gets "http send"/"http receive"
    # children, one per chunk: clutter in the tree that says nothing about time.
    FastAPIInstrumentor.instrument_app(app, tracer_provider=tracer_provider, exclude_spans=["receive", "send"])


def inject(headers: Dict[str, str]) -> Dict[str, str]:
    """Add the current trace to outgoing request headers (W3C traceparent)."""
    propagate.inject(headers)
    return headers


def current_ids() -> Dict[str, Optional[str]]:
    """The current trace as {trace_id, traceparent}, or Nones outside a trace.

    `trace_id` is what to search for in Grafana. `traceparent` lets the page
    hang its follow-up requests (merging and saving the assistant's change)
    under the same trace, so one action is one tree.
    """
    context = trace.get_current_span().get_span_context()
    if not context.is_valid:
        return {"trace_id": None, "traceparent": None}
    trace_id = format(context.trace_id, "032x")
    flags = format(int(context.trace_flags), "02x")
    return {"trace_id": trace_id, "traceparent": f"00-{trace_id}-{format(context.span_id, '016x')}-{flags}"}
