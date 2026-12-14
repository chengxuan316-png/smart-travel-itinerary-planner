"""The one way this backend talks to a language model: through the LLM gateway.

The gateway (the llm-gateway project) exposes a single OpenAI-compatible
`/chat/completions` endpoint in front of every provider. This backend holds
only a virtual gateway key; provider keys, per-key rate limits, billing and
failover between providers all live in the gateway. Switching the model that
parses requests from DeepSeek to Claude is a config change here, not a code
change.

Plain httpx rather than a provider SDK: the wire format is small, httpx is
already a dependency, and keeping the HTTP visible makes errors easy to map
onto the fallbacks the callers already have.
"""

import json
import logging
import re
import threading
from typing import Any, Dict, List, Optional

import httpx
from opentelemetry.trace import SpanKind, Status, StatusCode
from pydantic import BaseModel

from app import telemetry
from app.config import settings

logger = logging.getLogger(__name__)


class GatewayError(Exception):
    """The gateway could not give an answer. Subclasses say why."""

    def __init__(self, message: str, status: Optional[int] = None, code: Optional[str] = None):
        super().__init__(message)
        self.status = status
        #: The OpenAI-style error code, e.g. rate_limit_exceeded or insufficient_quota.
        self.code = code


class GatewayAuthError(GatewayError):
    """The virtual key was rejected (missing, revoked or expired)."""


class GatewayRateLimited(GatewayError):
    """Over this key's request or token rate, or out of balance."""

    def __init__(self, message: str, status: Optional[int] = None, code: Optional[str] = None,
                 retry_after: Optional[int] = None):
        super().__init__(message, status, code)
        #: Seconds until a retry would pass (the gateway works it out from its
        #: sliding window), or None when waiting will not help (out of balance).
        self.retry_after = retry_after

    @property
    def out_of_credit(self) -> bool:
        return self.code == "insufficient_quota"


class GatewayBadRequest(GatewayError):
    """The gateway or the model refused the request itself."""


class GatewayUnavailable(GatewayError):
    """Could not reach the gateway, it timed out, or every upstream failed."""


class ChatResult(BaseModel):
    """One completion, reduced to what callers use."""

    message: Dict[str, Any]
    finish_reason: Optional[str] = None
    usage: Dict[str, Any] = {}
    #: The gateway's X-Request-Id: the same id is in its logs and usage table,
    #: so a bad answer here can be traced to the exact upstream call.
    request_id: Optional[str] = None


def is_configured() -> bool:
    return bool(settings.llm_gateway_url and settings.llm_gateway_key)


# One client for the whole process, so calls reuse kept-alive connections to
# the gateway instead of opening a new one each time: an assistant turn makes
# several calls in a row, and a gateway behind HTTPS would otherwise cost a TCP
# and TLS handshake per round. httpx.Client is safe to share between threads.
_client: Optional[httpx.Client] = None
_client_lock = threading.Lock()

#: Below the gateway's own idle timeout, so this side drops an idle connection
#: before the server closes it under a request.
_KEEPALIVE_SECONDS = 15.0


_MAX_CONNECTIONS = 32
_MAX_IDLE_CONNECTIONS = 8


def _new_client() -> httpx.Client:
    """Separate so tests can swap in an httpx.MockTransport."""
    # The limits go on the transport: it owns the connection pool. Given to
    # httpx.Client alongside a transport, they are silently ignored and the
    # pool runs on httpx's defaults (idle connections dropped after 5 s, so a
    # slow model round would reconnect every time).
    transport = httpx.HTTPTransport(
        limits=httpx.Limits(
            max_connections=_MAX_CONNECTIONS,
            max_keepalive_connections=_MAX_IDLE_CONNECTIONS,
            keepalive_expiry=_KEEPALIVE_SECONDS,
        ),
        # Retries only a failed connection attempt (nothing was sent), so a
        # request is never sent twice and never billed twice.
        retries=1,
    )
    return httpx.Client(transport=transport)


def _http_client() -> httpx.Client:
    global _client
    with _client_lock:
        if _client is None or _client.is_closed:
            _client = _new_client()
        return _client


def close() -> None:
    """Close the shared connections (on shutdown)."""
    global _client
    with _client_lock:
        if _client is not None:
            _client.close()
            _client = None


def chat(
    messages: List[Dict[str, Any]],
    model: str,
    *,
    tools: Optional[List[Dict[str, Any]]] = None,
    tool_choice: Optional[str] = None,
    response_format: Optional[Dict[str, Any]] = None,
    temperature: Optional[float] = None,
    max_tokens: Optional[int] = None,
    timeout: float = 30.0,
) -> ChatResult:
    """One non-streaming chat completion through the gateway.

    Traced as one client span; the gateway continues the trace from the
    `traceparent` header, so its admission, upstream attempts and relay show
    up underneath this call.
    """
    with telemetry.tracer.start_as_current_span("llm.chat", kind=SpanKind.CLIENT) as span:
        span.set_attribute("gen_ai.request.model", model)
        span.set_attribute("llm.tool_choice", tool_choice or "")
        span.set_attribute("llm.messages", len(messages))
        try:
            result = _chat(messages, model, tools=tools, tool_choice=tool_choice,
                           response_format=response_format, temperature=temperature,
                           max_tokens=max_tokens, timeout=timeout)
        except GatewayError as error:
            span.set_attribute("http.response.status_code", error.status or 0)
            span.set_attribute("gateway.error_code", error.code or "")
            span.record_exception(error)
            span.set_status(Status(StatusCode.ERROR, str(error)))
            raise
        span.set_attribute("gateway.request_id", result.request_id or "")
        span.set_attribute("gen_ai.response.finish_reason", result.finish_reason or "")
        span.set_attribute("gen_ai.usage.input_tokens", int(result.usage.get("prompt_tokens") or 0))
        span.set_attribute("gen_ai.usage.output_tokens", int(result.usage.get("completion_tokens") or 0))
        span.set_attribute("llm.tool_calls", len(result.message.get("tool_calls") or []))
        return result


def _chat(
    messages: List[Dict[str, Any]],
    model: str,
    *,
    tools: Optional[List[Dict[str, Any]]],
    tool_choice: Optional[str],
    response_format: Optional[Dict[str, Any]],
    temperature: Optional[float],
    max_tokens: Optional[int],
    timeout: float,
) -> ChatResult:
    if not is_configured():
        raise GatewayUnavailable("The LLM gateway is not configured (LLM_GATEWAY_URL, LLM_GATEWAY_KEY).")

    payload: Dict[str, Any] = {"model": model, "messages": messages, "stream": False}
    if tools:
        payload["tools"] = tools
    if tool_choice:
        payload["tool_choice"] = tool_choice
    if response_format:
        payload["response_format"] = response_format
    if temperature is not None:
        payload["temperature"] = temperature
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens

    url = settings.llm_gateway_url.rstrip("/") + "/chat/completions"
    headers = {
        "Authorization": f"Bearer {settings.llm_gateway_key}",
        "X-Gateway-Client": settings.llm_gateway_client,
    }
    telemetry.inject(headers)
    try:
        try:
            response = _http_client().post(url, json=payload, headers=headers, timeout=timeout)
        except (httpx.ConnectError, httpx.RemoteProtocolError) as error:
            # A pooled connection the gateway had already closed, or a connection that never
            # opened: no response came back, so sending again cannot double-bill. Once only.
            # (Evaluation saw two 502s in 0.4 s, before any model call.)
            logger.warning("gateway connection failed before a response (%s); retrying once", error)
            response = _http_client().post(url, json=payload, headers=headers, timeout=timeout)
    except httpx.TimeoutException as error:
        raise GatewayUnavailable(f"The LLM gateway timed out after {timeout:.0f}s") from error
    except httpx.HTTPError as error:
        raise GatewayUnavailable(f"Cannot reach the LLM gateway: {error}") from error

    status = response.status_code
    if status != 200:
        message = _error_message(response)
        code = _error_code(response)
        if status in (401, 403):
            raise GatewayAuthError(message, status, code)
        if status == 429:
            raise GatewayRateLimited(message, status, code, _retry_after(response))
        if status in (400, 404, 413, 422):
            raise GatewayBadRequest(message, status, code)
        raise GatewayUnavailable(message, status, code)

    try:
        body = response.json()
        choice = body["choices"][0]
        return ChatResult(
            message=choice["message"],
            finish_reason=choice.get("finish_reason"),
            usage=body.get("usage") or {},
            request_id=response.headers.get("x-request-id"),
        )
    except (ValueError, KeyError, IndexError, TypeError) as error:
        raise GatewayUnavailable("The LLM gateway returned a response this client cannot read") from error


def _error_code(response: httpx.Response) -> Optional[str]:
    try:
        return (response.json().get("error") or {}).get("code")
    except (ValueError, AttributeError):
        return None


def _retry_after(response: httpx.Response) -> Optional[int]:
    try:
        return max(1, int(response.headers["retry-after"]))
    except (KeyError, ValueError):
        return None


def _error_message(response: httpx.Response) -> str:
    """The OpenAI-style error message the gateway sends, or the status."""
    try:
        error = response.json().get("error") or {}
        if error.get("message"):
            return f"{response.status_code}: {error['message']}"
    except (ValueError, AttributeError):
        pass
    return f"The LLM gateway answered HTTP {response.status_code}"


_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)


def json_content(result: ChatResult) -> Any:
    """The JSON object a JSON-mode reply carries in its content.

    OpenAI-compatible JSON mode guarantees valid JSON but, unlike Claude's
    structured outputs, not the schema, so callers still validate. Some
    models wrap the object in a markdown fence when JSON mode is not
    honoured by their provider; that one wrapper is tolerated and nothing
    more is scraped.
    """
    content = result.message.get("content") or ""
    text = content.strip()
    fenced = _FENCE.match(text)
    if fenced:
        text = fenced.group(1)
    return json.loads(text)


def schema_instruction(model_cls) -> str:
    """The line that tells a JSON-mode model what shape to return."""
    return (
        "\n\nReply with a single JSON object and nothing else. It must match this JSON schema:\n"
        + json.dumps(model_cls.model_json_schema(), ensure_ascii=False)
    )
