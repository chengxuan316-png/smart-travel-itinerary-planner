"""Offline tests for the real NLU parser.

No test here makes a network call. What matters is the two halves the live
call cannot show: that a good response maps onto exactly the Preferences the
planner already consumes, and that every way the call can go wrong lands
back on the mock instead of breaking the pipeline.
"""

import os

import anthropic
import httpx
import pytest
from pydantic import ValidationError

from app.config import settings
from app.models.preferences import (
    DEFAULT_DAY_END_MINUTE,
    DEFAULT_DAY_START_MINUTE,
    Preferences,
)
from app.nlu import claude_parser, mock_parser, parser
from app.nlu.claude_parser import KNOWN_TAGS, _ParsedRequest

REFERENCE = "Tokyo, 5 days, medium budget, relaxed, minimal walking, lots of cafes"


def wire(**overrides) -> _ParsedRequest:
    """A well-formed response of the shape Claude is constrained to."""
    fields = {
        "city": "Tokyo",
        "days": 5,
        "daily_intensity_cap": 3,
        "tag_weights": [{"tag": "cafe", "weight": 3.0}],
        "must_visit": [],
        "exclude": [],
        "budget_tier": "medium",
        "day_start_minute": -1,
        "day_end_minute": -1,
    }
    fields.update(overrides)
    return _ParsedRequest.model_validate(fields)


@pytest.fixture
def with_key(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "sk-ant-test")


def stub_parse(monkeypatch, result):
    """Replace the API call. `result` is returned, or raised if it is an error."""

    class _Response:
        def __init__(self, parsed):
            self.parsed_output = parsed
            self.stop_reason = "end_turn"

    def fake(*args, **kwargs):
        if isinstance(result, BaseException):
            raise result
        return result if hasattr(result, "stop_reason") else _Response(result)

    monkeypatch.setattr(
        "anthropic.resources.messages.Messages.parse", fake, raising=False
    )


# --- no key: the app runs exactly as it does today ------------------------


def test_without_a_key_the_mock_runs(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", None)

    assert not claude_parser.is_available()
    assert parser.active_mode() == parser.MODE_MOCK

    from_dispatcher = parser.parse_preferences(REFERENCE, days=5)
    from_mock = mock_parser.parse_preferences(REFERENCE, days=5)
    assert from_dispatcher.model_dump() == from_mock.model_dump()


def test_without_a_key_no_api_call_is_attempted(monkeypatch):
    def explode(*args, **kwargs):
        raise AssertionError("must not call the API without a key")

    monkeypatch.setattr(settings, "anthropic_api_key", "")
    monkeypatch.setattr(
        "anthropic.resources.messages.Messages.parse", explode, raising=False
    )

    assert claude_parser.parse_preferences(REFERENCE, days=5).city == "Tokyo"


def test_with_a_key_the_dispatcher_selects_claude(with_key):
    assert claude_parser.is_available()
    assert parser.active_mode() == parser.MODE_CLAUDE


# --- a good response maps onto the planner's Preferences ------------------


def test_a_good_response_validates_as_preferences(monkeypatch, with_key):
    stub_parse(monkeypatch, wire())

    result = claude_parser.parse_preferences(REFERENCE, days=5)

    assert isinstance(result, Preferences)
    # Round-trips through the real schema, so downstream sees nothing new.
    assert Preferences.model_validate(result.model_dump()) == result
    assert result.city == "Tokyo"
    assert result.days == 5
    assert result.daily_intensity_cap == 3
    assert result.tag_weights == {"cafe": 3.0}
    assert result.budget_tier == "medium"


def test_unstated_fields_fall_back_to_the_same_defaults_as_the_mock(
    monkeypatch, with_key
):
    stub_parse(
        monkeypatch,
        wire(city="", daily_intensity_cap=0, budget_tier="", tag_weights=[]),
    )

    result = claude_parser.parse_preferences("something vague", days=3)

    assert result.city == mock_parser.DEFAULT_CITY
    assert result.daily_intensity_cap == mock_parser.DEFAULT_INTENSITY_CAP
    assert result.budget_tier == mock_parser.DEFAULT_BUDGET_TIER
    assert result.day_start_minute == DEFAULT_DAY_START_MINUTE
    assert result.day_end_minute == DEFAULT_DAY_END_MINUTE
    assert result.tag_weights == {}


def test_a_day_window_is_carried_through(monkeypatch, with_key):
    stub_parse(monkeypatch, wire(day_start_minute=11 * 60, day_end_minute=23 * 60))

    result = claude_parser.parse_preferences("late starts, nightlife", days=2)

    assert result.day_start_minute == 11 * 60
    assert result.day_end_minute == 23 * 60


def test_the_callers_day_count_wins(monkeypatch, with_key):
    stub_parse(monkeypatch, wire(days=9))

    assert claude_parser.parse_preferences(REFERENCE, days=4).days == 4


def test_must_visit_and_exclude_are_normalised(monkeypatch, with_key):
    stub_parse(
        monkeypatch,
        wire(must_visit=["  Senso-ji  ", ""], exclude=["Nightlife"]),
    )

    result = claude_parser.parse_preferences(REFERENCE, days=3)

    assert result.must_visit == ["senso-ji"]
    assert result.exclude == ["nightlife"]


# --- the schema is what keeps the output usable ---------------------------


def test_the_schema_rejects_a_tag_the_filter_cannot_score():
    """An invented tag would validate and then silently weight nothing."""
    with pytest.raises(ValidationError):
        wire(tag_weights=[{"tag": "coffee-shops", "weight": 3.0}])


def test_the_schema_rejects_an_unknown_budget_tier():
    with pytest.raises(ValidationError):
        wire(budget_tier="luxury")


def test_every_known_tag_is_accepted_by_the_schema():
    entry = wire(tag_weights=[{"tag": tag, "weight": 1.0} for tag in KNOWN_TAGS])
    assert len(entry.tag_weights) == len(KNOWN_TAGS)


def test_known_tags_match_the_dataset_vocabulary(tokyo_pois):
    """The enum has to track the data, or weights stop matching anything."""
    in_data = {poi.category for poi in tokyo_pois}
    in_data |= {tag for poi in tokyo_pois for tag in poi.tags}
    unknown = in_data - set(KNOWN_TAGS)

    assert not unknown, f"dataset vocabulary missing from KNOWN_TAGS: {sorted(unknown)}"


# --- every failure lands back on the mock ---------------------------------


def status_error(kind, code: int):
    """Build a real SDK error — they need a response carrying a request."""
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    response = httpx.Response(code, request=request, json={"error": {}})
    return kind("api error", response=response, body=None)


def api_failures():
    return [
        (anthropic.APIConnectionError(request=httpx.Request("POST", "https://x")), "connection"),
        (status_error(anthropic.AuthenticationError, 401), "auth"),
        (status_error(anthropic.RateLimitError, 429), "rate-limit"),
        (status_error(anthropic.BadRequestError, 400), "bad-request"),
        (status_error(anthropic.InternalServerError, 500), "server"),
    ]


@pytest.mark.parametrize(
    "failure", [f for f, _ in api_failures()], ids=[i for _, i in api_failures()]
)
def test_api_failures_fall_back_to_the_mock(monkeypatch, with_key, failure):
    stub_parse(monkeypatch, failure)
    expected = mock_parser.parse_preferences(REFERENCE, days=5)

    result = claude_parser.parse_preferences(REFERENCE, days=5)
    assert result.model_dump() == expected.model_dump()


def test_an_unrecognised_error_is_not_swallowed(monkeypatch, with_key):
    """Only known API failures degrade quietly.

    A bug in our own code must surface rather than hide behind a
    plausible-looking itinerary built from mock preferences.
    """
    stub_parse(monkeypatch, RuntimeError("something unexpected"))

    with pytest.raises(RuntimeError):
        claude_parser.parse_preferences(REFERENCE, days=5)


def test_a_refusal_falls_back_to_the_mock(monkeypatch, with_key):
    class _Refused:
        parsed_output = None
        stop_reason = "refusal"

    stub_parse(monkeypatch, _Refused())

    result = claude_parser.parse_preferences(REFERENCE, days=5)
    assert result.model_dump() == mock_parser.parse_preferences(
        REFERENCE, days=5
    ).model_dump()


def test_a_missing_parsed_output_falls_back(monkeypatch, with_key):
    class _Empty:
        parsed_output = None
        stop_reason = "end_turn"

    stub_parse(monkeypatch, _Empty())

    assert claude_parser.parse_preferences(REFERENCE, days=5).city == "Tokyo"


def test_a_malformed_parsed_output_falls_back(monkeypatch, with_key):
    """Whatever comes back, it is not allowed to break the pipeline."""

    class _Garbage:
        tag_weights = "not a list"
        city = 42

    class _Response:
        parsed_output = _Garbage()
        stop_reason = "end_turn"

    stub_parse(monkeypatch, _Response())

    result = claude_parser.parse_preferences(REFERENCE, days=5)
    assert isinstance(result, Preferences)
    assert result.model_dump() == mock_parser.parse_preferences(
        REFERENCE, days=5
    ).model_dump()


def test_an_inverted_day_window_is_treated_as_a_parse_failure(monkeypatch, with_key):
    """Preferences rejects it outright, so it must be repaired before use."""
    stub_parse(monkeypatch, wire(day_start_minute=20 * 60, day_end_minute=9 * 60))

    result = claude_parser.parse_preferences(REFERENCE, days=5)

    assert result.day_start_minute == DEFAULT_DAY_START_MINUTE
    assert result.day_end_minute == DEFAULT_DAY_END_MINUTE


def test_a_nonsense_day_count_falls_back_to_the_default(monkeypatch, with_key):
    stub_parse(monkeypatch, wire(days=0))

    assert claude_parser.parse_preferences(REFERENCE).days == mock_parser.DEFAULT_DAYS


def test_an_implausible_day_start_is_treated_as_no_cue(monkeypatch, with_key):
    """Measured runs put "slow mornings" at 15:00 before the prompt was
    anchored. Falling back beats clamping: 15:00 clamped to 12:00 is still
    not a slow morning, and it would look deliberate."""
    stub_parse(monkeypatch, wire(day_start_minute=15 * 60, day_end_minute=-1))

    result = claude_parser.parse_preferences("slow mornings", days=3)

    assert result.day_start_minute == DEFAULT_DAY_START_MINUTE


def test_an_implausible_day_end_is_treated_as_no_cue(monkeypatch, with_key):
    stub_parse(monkeypatch, wire(day_start_minute=-1, day_end_minute=8 * 60))

    result = claude_parser.parse_preferences("early nights", days=3)

    assert result.day_end_minute == DEFAULT_DAY_END_MINUTE


def test_a_plausible_inferred_window_is_kept(monkeypatch, with_key):
    stub_parse(monkeypatch, wire(day_start_minute=11 * 60, day_end_minute=23 * 60))

    result = claude_parser.parse_preferences("late start, out till late", days=3)

    assert (result.day_start_minute, result.day_end_minute) == (11 * 60, 23 * 60)


# --- what the prompt actually elicits (live) ------------------------------
#
# These assert Claude's behaviour, not our mapping, so only a real call can
# show them. They stay opt-in: the default suite must not touch the network.

live = pytest.mark.skipif(
    os.getenv("LIVE_NLU_TESTS") != "1",
    reason="set LIVE_NLU_TESTS=1 to run the live API checks",
)


@pytest.fixture
def live_key(monkeypatch):
    """Restore the real key, which `offline_by_default` clears."""
    from app.config import Settings

    key = Settings().anthropic_api_key
    if not key:
        pytest.skip("no ANTHROPIC_API_KEY configured")
    monkeypatch.setattr(settings, "anthropic_api_key", key)


@live
@pytest.mark.live
def test_live_indirect_timing_cue_moves_the_day_start(live_key):
    """"Not really morning people" names no hour but is still about the clock."""
    result = claude_parser.parse_preferences(
        "we're not really morning people, three days in Tokyo", days=3
    )

    assert result.day_start_minute > DEFAULT_DAY_START_MINUTE


@live
@pytest.mark.live
def test_live_out_late_moves_the_day_end(live_key):
    result = claude_parser.parse_preferences(
        "Tokyo, we want to be out till late for the bar scene", days=2
    )

    assert result.day_end_minute > DEFAULT_DAY_END_MINUTE


@live
@pytest.mark.live
def test_live_company_is_not_a_timing_cue(live_key):
    """Travelling with a toddler says how busy a day is, not when it starts.

    The guardrail has to stay meaningful: inferring a day window from this
    would be inventing a constraint the traveller never gestured at.
    """
    result = claude_parser.parse_preferences(
        "3 days in Tokyo with a toddler, nothing too intense, skip anything pricey",
        days=3,
    )

    assert result.day_start_minute == DEFAULT_DAY_START_MINUTE
    assert result.day_end_minute == DEFAULT_DAY_END_MINUTE


@live
@pytest.mark.live
def test_live_negation_is_understood(live_key):
    """The case keyword matching gets backwards.

    The mock sees "intense" inside "nothing too intense" and returns the
    packed cap of 7 — the opposite of what was asked.
    """
    text = "3 days in Tokyo with a toddler, nothing too intense, skip anything pricey"

    result = claude_parser.parse_preferences(text, days=3)
    from_mock = mock_parser.parse_preferences(text, days=3)

    assert result.daily_intensity_cap <= 4
    assert result.daily_intensity_cap < from_mock.daily_intensity_cap
    assert result.budget_tier in ("free", "low")


# --- the pipeline cannot tell which parser ran ----------------------------


def test_the_itinerary_pipeline_is_unchanged_by_the_parser(monkeypatch, with_key, tokyo_pois):
    from app.optimization.pipeline import build_itinerary

    stub_parse(monkeypatch, wire())
    with_claude = build_itinerary(REFERENCE, 5, pois=tokyo_pois)

    monkeypatch.setattr(settings, "anthropic_api_key", None)
    with_mock = build_itinerary(REFERENCE, 5, pois=tokyo_pois)

    # Same shape, same contract; only the parsed preferences may differ.
    assert len(with_claude.day_plans) == len(with_mock.day_plans) == 5
    assert with_claude.meta.num_pois_in_dataset == with_mock.meta.num_pois_in_dataset
    for plan in with_claude.day_plans:
        for stop in plan.stops:
            assert stop.arrival_time and stop.departure_time


# --- models that reject temperature ----------------------------------------


def _bad_request(message: str) -> anthropic.BadRequestError:
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return anthropic.BadRequestError(
        message, response=httpx.Response(400, request=request), body=None
    )


def test_a_model_that_rejects_temperature_is_retried_without_it(monkeypatch):
    """Newer models answer 400 to temperature; that must not mean the mock."""
    monkeypatch.setattr(claude_parser, "_NO_TEMPERATURE", set())
    calls = []

    class _Response:
        stop_reason = "end_turn"
        parsed_output = wire()

    def fake(self, **kwargs):
        calls.append(kwargs)
        if "temperature" in kwargs:
            raise _bad_request("`temperature` is deprecated for this model.")
        return _Response()

    monkeypatch.setattr("anthropic.resources.messages.Messages.parse", fake)
    client = anthropic.Anthropic(api_key="sk-ant-test")

    claude_parser.request_parse(client, "Tokyo, 3 days", "claude-new")
    claude_parser.request_parse(client, "Tokyo, 3 days", "claude-new")

    assert ["temperature" in c for c in calls] == [True, False, False]
    assert "claude-new" in claude_parser._NO_TEMPERATURE


def test_other_bad_requests_are_not_retried(monkeypatch):
    monkeypatch.setattr(claude_parser, "_NO_TEMPERATURE", set())
    calls = []

    def fake(self, **kwargs):
        calls.append(kwargs)
        raise _bad_request("output schema not supported")

    monkeypatch.setattr("anthropic.resources.messages.Messages.parse", fake)
    client = anthropic.Anthropic(api_key="sk-ant-test")

    with pytest.raises(anthropic.BadRequestError):
        claude_parser.request_parse(client, "Tokyo", "claude-haiku-4-5")
    assert len(calls) == 1
    assert claude_parser._NO_TEMPERATURE == set()


# --- which parser ran is reported ------------------------------------------


def test_source_is_mock_without_a_key(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", None)
    _, source = parser.parse_with_source(REFERENCE, days=5)
    assert source == claude_parser.SOURCE_MOCK


def test_source_is_claude_when_the_call_succeeds(with_key, monkeypatch):
    stub_parse(monkeypatch, wire())
    prefs, source = parser.parse_with_source(REFERENCE, days=5)
    assert source == claude_parser.SOURCE_CLAUDE
    assert prefs.tag_weights == {"cafe": 3.0}


def test_source_marks_a_fallback_when_the_call_fails(with_key, monkeypatch):
    """The case that used to be invisible: key set, call failed, mock ran."""
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    stub_parse(
        monkeypatch,
        anthropic.AuthenticationError(
            "invalid x-api-key",
            response=httpx.Response(401, request=request),
            body=None,
        ),
    )
    _, source = parser.parse_with_source(REFERENCE, days=5)
    assert source == claude_parser.SOURCE_FALLBACK


def test_blank_text_is_not_sent_to_claude(with_key, monkeypatch):
    """A trip set through menus has no text; parsing it would only fail."""
    def fail(*args, **kwargs):
        raise AssertionError("Claude must not be called for blank text")

    monkeypatch.setattr("anthropic.resources.messages.Messages.parse", fail)
    prefs, source = parser.parse_with_source("   ", days=4)
    assert source == claude_parser.SOURCE_NONE
    assert prefs.days == 4
