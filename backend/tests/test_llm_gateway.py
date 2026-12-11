"""Parsing and guide reading through the LLM gateway, against a fake gateway.

httpx.MockTransport stands in for the gateway, so these tests check the wire
format we send and every way an answer can come back, without the network.
"""

import json

import httpx
import pytest

from app.config import settings
from app.guides import extract
from app.llm import gateway
from app.nlu import claude_parser, parser


def completion(content, status=200, headers=None):
    body = {
        "id": "chatcmpl-1",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 120, "completion_tokens": 40},
    }
    return httpx.Response(status, json=body, headers=headers or {"X-Request-Id": "req-123"})


@pytest.fixture
def fake_gateway(monkeypatch):
    """Turn the gateway on and capture what is sent to it."""
    monkeypatch.setattr(settings, "llm_gateway_url", "http://gateway.test/v1")
    monkeypatch.setattr(settings, "llm_gateway_key", "sk-gw-test")
    monkeypatch.setattr(settings, "llm_model", "deepseek-flash")
    state = {"requests": [], "reply": None}

    def handler(request: httpx.Request) -> httpx.Response:
        state["requests"].append(request)
        reply = state["reply"]
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(
        gateway, "_http_client", lambda timeout: httpx.Client(transport=httpx.MockTransport(handler))
    )
    return state


def sent(state, index=-1):
    return json.loads(state["requests"][index].content)


def test_parse_goes_through_the_gateway_with_its_key_and_json_mode(fake_gateway):
    fake_gateway["reply"] = completion(json.dumps({
        "city": "Tokyo", "days": 3, "daily_intensity_cap": 4,
        "tag_weights": [{"tag": "cafe", "weight": 3}],
        "must_visit": ["Senso-ji"], "exclude": [], "budget_tier": "low",
        "day_start_minute": 660, "day_end_minute": -1,
    }))

    prefs, source = parser.parse_with_source("Tokyo, relaxed, lots of cafes, not morning people")

    assert source == "llm_gateway"
    assert prefs.city == "Tokyo"
    assert prefs.tag_weights == {"cafe": 3.0}
    assert prefs.must_visit == ["senso-ji"]
    assert prefs.day_start_minute == 660
    request = fake_gateway["requests"][0]
    assert str(request.url) == "http://gateway.test/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer sk-gw-test"  # the gateway key, never a provider key
    body = sent(fake_gateway)
    assert body["model"] == "deepseek-flash"
    assert body["response_format"] == {"type": "json_object"}
    assert body["temperature"] == 0
    assert "JSON schema" in body["messages"][0]["content"]


def test_gateway_wins_over_a_direct_anthropic_key(fake_gateway, monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "sk-ant-should-not-be-used")
    monkeypatch.setattr(claude_parser, "_client", lambda: pytest.fail("called Claude directly"))
    fake_gateway["reply"] = completion(json.dumps({"city": "Tokyo"}))

    _, source = parser.parse_with_source("Tokyo")

    assert source == "llm_gateway"
    assert parser.active_mode() == parser.MODE_GATEWAY


def test_missing_fields_and_unknown_tags_degrade_instead_of_failing(fake_gateway):
    # JSON mode guarantees JSON, not the schema: a sparse answer with an
    # invented tag should still parse, keeping what is usable.
    fake_gateway["reply"] = completion(json.dumps({
        "city": "Kyoto",
        "tag_weights": [{"tag": "coffee-shops", "weight": 3}, {"tag": "shrine_temple", "weight": 2}],
    }))

    prefs, source = parser.parse_with_source("Kyoto, temples, coffee")

    assert source == "llm_gateway"
    assert prefs.city == "Kyoto"
    assert prefs.tag_weights == {"shrine_temple": 2.0}


def test_a_fenced_json_answer_is_accepted(fake_gateway):
    fake_gateway["reply"] = completion('```json\n{"city": "Tokyo", "days": 2}\n```')

    prefs, source = parser.parse_with_source("Tokyo for two days", days=None)

    assert source == "llm_gateway"
    assert prefs.days == 2


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(401, json={"error": {"message": "Invalid API key"}}),
        httpx.Response(429, json={"error": {"message": "Rate limit reached for requests"}}),
        httpx.Response(503, json={"error": {"message": "All upstreams are unavailable"}}),
        httpx.ReadTimeout("slow"),
        httpx.ConnectError("refused"),
    ],
    ids=["bad-key", "rate-limited", "upstreams-down", "timeout", "gateway-down"],
)
def test_every_gateway_failure_falls_back_to_the_mock(fake_gateway, reply):
    fake_gateway["reply"] = reply

    prefs, source = parser.parse_with_source("Tokyo, 3 days, relaxed")

    assert source == "mock_fallback"
    assert prefs.city == "Tokyo"  # the mock still produced a usable parse


@pytest.mark.parametrize("content", ["not json at all", "[1, 2]", json.dumps({"days": "three"})])
def test_an_unreadable_answer_falls_back_to_the_mock(fake_gateway, content):
    fake_gateway["reply"] = completion(content)

    _, source = parser.parse_with_source("Tokyo, 3 days")

    assert source == "mock_fallback"


def test_error_message_and_request_id_are_surfaced(fake_gateway):
    fake_gateway["reply"] = httpx.Response(429, json={"error": {"message": "You exceeded your current quota"}})

    with pytest.raises(gateway.GatewayRateLimited, match="exceeded your current quota"):
        gateway.chat([{"role": "user", "content": "hi"}], "m")

    fake_gateway["reply"] = completion("hi")
    assert gateway.chat([{"role": "user", "content": "hi"}], "m").request_id == "req-123"


def test_guide_is_read_through_the_gateway(fake_gateway):
    fake_gateway["reply"] = completion(json.dumps({
        "city": "Tokyo",
        "places": [
            {"name": "浅草寺", "search_name": "Senso-ji", "area": "Asakusa", "tip": "早上去人少"},
            {"name": "Sensoji", "search_name": "senso-ji"},
        ],
    }))

    reading = extract.read_guide("浅草寺早上去人少……")

    assert reading.city == "Tokyo"
    assert [p.search_name for p in reading.places] == ["Senso-ji"]  # duplicates collapse as before
    assert reading.places[0].tip == "早上去人少"


def test_guide_rate_limit_says_so(fake_gateway):
    fake_gateway["reply"] = httpx.Response(429, json={"error": {"message": "Rate limit reached for tokens"}})

    with pytest.raises(extract.GuideUnavailableError, match="rate limiting"):
        extract.read_guide("anything")


def test_a_rate_limit_carries_the_wait_and_the_reason(fake_gateway):
    fake_gateway["reply"] = httpx.Response(
        429, headers={"Retry-After": "17"},
        json={"error": {"message": "Rate limit reached for requests per minute. Limit: 60. Retry in 17s.",
                        "code": "rate_limit_exceeded"}})

    with pytest.raises(gateway.GatewayRateLimited) as caught:
        gateway.chat([{"role": "user", "content": "hi"}], "m")

    assert caught.value.retry_after == 17
    assert not caught.value.out_of_credit
    fake_gateway["reply"] = httpx.Response(429, json={"error": {"message": "quota", "code": "insufficient_quota"}})
    with pytest.raises(gateway.GatewayRateLimited) as caught:
        gateway.chat([{"role": "user", "content": "hi"}], "m")
    assert caught.value.out_of_credit and caught.value.retry_after is None


def test_every_call_says_which_client_sent_it(fake_gateway, monkeypatch):
    fake_gateway["reply"] = completion("hi")
    gateway.chat([{"role": "user", "content": "hi"}], "m")
    assert fake_gateway["requests"][-1].headers["x-gateway-client"] == "travel-web"

    monkeypatch.setattr(settings, "llm_gateway_client", "travel-eval")
    gateway.chat([{"role": "user", "content": "hi"}], "m")
    assert fake_gateway["requests"][-1].headers["x-gateway-client"] == "travel-eval"
