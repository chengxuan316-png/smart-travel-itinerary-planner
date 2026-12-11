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
import re
from typing import Any, Dict, List, Optional

import httpx
from pydantic import BaseModel

from app.config import settings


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


def _http_client(timeout: float) -> httpx.Client:
    """Separate so tests can swap in an httpx.MockTransport."""
    return httpx.Client(timeout=timeout)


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
    """One non-streaming chat completion through the gateway."""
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
    try:
        with _http_client(timeout) as client:
            response = client.post(url, json=payload, headers=headers)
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
