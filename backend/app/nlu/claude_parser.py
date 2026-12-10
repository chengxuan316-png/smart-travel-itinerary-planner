"""Real NLU layer: one line of natural language -> structured Preferences.

This is the piece the whole project is arranged around, and its job is
deliberately small. Claude reads the traveller's sentence and fills in a
narrow set of fields. It does not choose places, order stops, or schedule
anything — the candidate filter, KMeans and the VRPTW solver do all of that,
from the fields returned here.

Two rules make that separation hold:

* Claude never constructs a `Preferences`. It fills a narrower wire schema
  whose interest tags are a closed enum, and *this module* builds the
  `Preferences` from it. The downstream contract stays ours.
* Anything that goes wrong falls back to the rule-based mock parser, which
  returns the same shape. No key, no network, a refusal, a malformed
  response — the planner keeps working, just less cleverly.
"""

import json
import logging
from typing import Any, Dict, List, Optional, Set, Tuple

import anthropic
from pydantic import BaseModel, Field, ValidationError
from typing_extensions import Literal

from app.config import settings
from app.llm import gateway
from app.models.preferences import (
    DEFAULT_DAY_END_MINUTE,
    DEFAULT_DAY_START_MINUTE,
    Preferences,
)
from app.nlu import mock_parser

logger = logging.getLogger(__name__)

#: Which parser produced a request's preferences, as reported to the client.
SOURCE_CLAUDE = "claude"
#: No key configured: the mock ran by design.
SOURCE_MOCK = "mock"
#: A key is configured but the Claude call failed, so the mock stood in.
SOURCE_FALLBACK = "mock_fallback"
#: No text to read: defaults only, set by the caller's explicit choices.
SOURCE_NONE = "none"
#: Parsed by a model reached through the LLM gateway.
SOURCE_GATEWAY = "llm_gateway"

#: The interest vocabulary the candidate filter actually scores against —
#: the categories and tags present in the POI dataset.
#:
#: Constraining Claude to these is not tidiness. An invented tag like
#: "coffee-shops" would produce a response that parses and validates
#: perfectly and then silently weights nothing, because no POI carries it.
#: A closed enum makes that failure unrepresentable.
KNOWN_TAGS = (
    "art",
    "atmospheric",
    "attraction",
    "budget",
    "busy",
    "cafe",
    "contemporary",
    "dessert",
    "electronics",
    "family-friendly",
    "food",
    "free",
    "hidden-gem",
    "historic",
    "iconic",
    "indoor",
    "landmark",
    "local-favorite",
    "market",
    "museum",
    "nature",
    "neon",
    "nightlife",
    "novelty",
    "otaku-culture",
    "outdoor",
    "performing-arts",
    "park",
    "photo-spot",
    "quiet",
    "shopping",
    "shrine_temple",
    "souvenirs",
    "traditional",
    "traditional-arts",
    "upscale",
    "view",
    "viewpoint",
    "waterfront",
    "wifi",
    "youth-culture",
)

#: Sentinels for "the traveller did not say". Plain required fields rather
#: than nullable unions: a required-and-enumerated schema is the shape most
#: reliably accepted by structured outputs, and there is no live call in the
#: test suite to catch a schema the API would reject.
_UNSET_TEXT = ""
_UNSET_COUNT = 0
_UNSET_MINUTE = -1

_MAX_TOKENS = 2048

#: Extraction, not composition — sampling variety is pure downside here.
_TEMPERATURE = 0.0

#: A day window the model infers has to stay usable. Measured runs put
#: "slow mornings" at 15:00 often enough to matter, which is not a morning
#: at all. Anything outside these bounds is treated as no cue rather than
#: clamped, so a bad inference degrades to the default instead of to a
#: quietly-wrong day.
_EARLIEST_START, _LATEST_START = 5 * 60, 12 * 60
_EARLIEST_END, _LATEST_END = 15 * 60, 24 * 60

#: This sits in the request path of every plan, so a hung call must not hold
#: the planner open. One retry, then fall back to the mock.
_TIMEOUT_SECONDS = 10.0
_MAX_RETRIES = 1

SYSTEM_PROMPT = """You extract structured travel preferences from a traveller's request.

You are a parser, not a planner. You do not choose places to visit, build
itineraries, order stops, or schedule anything — a constraint solver does all
of that from the fields you return. Your only job is to turn one line of
natural language into those fields.

Report what the traveller said, including what they clearly implied — "not
morning people" is a statement about their day even though it names no hour.
When they give no cue for a field at all, leave it at its empty value and let
the system default apply. Do not invent interests, places, or constraints
they never gestured at.

Fields:
- city: the destination they named, or "" if none.
- days: trip length in days, or 0 if not stated.
- daily_intensity_cap: maximum stops per day their pacing implies, or 0 if
  they say nothing about pace. Guide: "very relaxed" 3, "relaxed"/"easy" 4,
  "moderate" 5, "packed"/"see everything" 7. One lower if they ask to
  minimise walking.
- tag_weights: interests they expressed, weighted 0.5 to 5.0; higher means
  they want more of it. A passing mention is about 1.5, "lots of" or "I
  love" is about 3. Use only the listed tags. Empty if they name no
  interests.
- must_visit: specific named places they insist on — names, not categories.
  Empty if they name none.
- exclude: things they explicitly do not want. Empty if none.
- budget_tier: free, low, medium or high, or "" if they signal no budget.
- day_start_minute / day_end_minute: when their day runs, in minutes from
  midnight (09:00 is 540), or -1 when there is no timing cue at all.
  Infer these from any genuine cue about time of day or pace, whether it is
  direct or indirect. "Back by six" and "we start at ten" are direct; "not
  morning people", "slow mornings", "out till late" and "early nights" are
  indirect but still about the clock, and you should act on them.
  When a cue is indirect, move the window one step, not to an extreme: a
  later start is 10:00 (600) or 11:00 (660), an earlier start 07:00 (420) or
  08:00 (480), a later end 22:00 (1320) or 23:00 (1380), an earlier end
  17:00 (1020). A start is never later than 12:00 and an end never earlier
  than 15:00 — a sightseeing day has to be usable.
  Do not derive a day window from anything that is not itself about timing —
  a budget, a mood, an interest, or who they are travelling with. "With a
  toddler" says how busy the day should be, not when it starts; leave both
  at -1 in that case.

Available tags: {tags}""".format(tags=", ".join(KNOWN_TAGS))


class _TagWeight(BaseModel):
    tag: Literal[KNOWN_TAGS]  # type: ignore[valid-type]
    weight: float = Field(ge=0.0, le=5.0)


class _ParsedRequest(BaseModel):
    """What Claude is allowed to return. Not what the planner consumes."""

    city: str
    days: int
    daily_intensity_cap: int
    tag_weights: List[_TagWeight]
    must_visit: List[str]
    exclude: List[str]
    budget_tier: Literal["free", "low", "medium", "high", ""]
    day_start_minute: int
    day_end_minute: int


def is_available() -> bool:
    """Whether a real parse can even be attempted: through the gateway, or
    straight to Claude."""
    return gateway.is_configured() or bool(settings.anthropic_api_key)


def _within(value: int, low: int, high: int, default: int) -> int:
    """A stated minute if it is usable, otherwise the default.

    An out-of-range answer means the cue was misread, so falling back beats
    clamping: 15:00 clamped to 12:00 is still not the "slow morning" the
    traveller asked for, and it would look deliberate.
    """
    if value == _UNSET_MINUTE or not (low <= value <= high):
        return default
    return value


def _to_preferences(parsed: _ParsedRequest, days: Optional[int]) -> Preferences:
    """Build the planner's Preferences from Claude's narrower answer.

    Every field is either taken from the traveller's own words or left to the
    same default the mock parser uses, so a sparse answer degrades to today's
    behaviour rather than to something arbitrary.
    """
    weights: Dict[str, float] = {}
    for entry in parsed.tag_weights:
        # Belt and braces: the enum already forbids unknown tags, but the
        # filter must never be handed one if the schema is ever loosened.
        if entry.tag in KNOWN_TAGS and entry.weight > 0:
            weights[entry.tag] = max(weights.get(entry.tag, 0.0), entry.weight)

    start = _within(
        parsed.day_start_minute,
        _EARLIEST_START,
        _LATEST_START,
        DEFAULT_DAY_START_MINUTE,
    )
    end = _within(
        parsed.day_end_minute, _EARLIEST_END, _LATEST_END, DEFAULT_DAY_END_MINUTE
    )
    if end <= start:
        # Same treatment the mock gives an inverted day: a parse failure,
        # not an instruction.
        start, end = DEFAULT_DAY_START_MINUTE, DEFAULT_DAY_END_MINUTE

    # The caller's day count always wins — it drives the cluster count, and
    # the API takes it as an explicit field for exactly that reason.
    resolved_days = days if days is not None else parsed.days
    if not resolved_days or resolved_days < 1:
        resolved_days = mock_parser.DEFAULT_DAYS

    return Preferences(
        city=parsed.city or mock_parser.DEFAULT_CITY,
        days=resolved_days,
        daily_intensity_cap=(
            parsed.daily_intensity_cap
            if parsed.daily_intensity_cap > _UNSET_COUNT
            else mock_parser.DEFAULT_INTENSITY_CAP
        ),
        tag_weights=weights,
        must_visit=[item.strip().lower() for item in parsed.must_visit if item.strip()],
        exclude=[item.strip().lower() for item in parsed.exclude if item.strip()],
        budget_tier=parsed.budget_tier or mock_parser.DEFAULT_BUDGET_TIER,
        day_start_minute=start,
        day_end_minute=end,
    )


#: Models that rejected `temperature`. Newer models deprecate it and answer
#: 400, which would otherwise send every parse to the mock without a visible
#: error. Learned on first refusal rather than hard-coded by name, so a new
#: model works either way.
_NO_TEMPERATURE: Set[str] = set()


def _rejects_temperature(error: anthropic.BadRequestError) -> bool:
    return "temperature" in str(error).lower()


def request_parse(client: anthropic.Anthropic, text: str, model: str):
    """One structured-output call, exactly as the planner makes it.

    Kept separate from the fallback logic so `scripts/eval_parser.py` can
    measure a model on the production prompt, schema and settings without
    a failure being quietly papered over by the mock.

    `temperature=0` is sent where the model accepts it. A model that rejects
    the parameter is retried once without it and remembered.
    """
    request = dict(
        model=model,
        max_tokens=_MAX_TOKENS,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": text}],
        output_format=_ParsedRequest,
    )
    if model in _NO_TEMPERATURE:
        return client.messages.parse(**request)
    try:
        return client.messages.parse(**request, temperature=_TEMPERATURE)
    except anthropic.BadRequestError as error:
        if not _rejects_temperature(error):
            raise
        logger.info("%s does not accept temperature; sending without it", model)
        _NO_TEMPERATURE.add(model)
        return client.messages.parse(**request)


def _client() -> anthropic.Anthropic:
    return anthropic.Anthropic(
        api_key=settings.anthropic_api_key,
        timeout=_TIMEOUT_SECONDS,
        max_retries=_MAX_RETRIES,
    )


def parse_preferences(text: str, days: Optional[int] = None) -> Preferences:
    """Parse a free-text travel request, falling back to the mock parser.

    Signature and return type match `mock_parser.parse_preferences` exactly,
    so the planner's contract does not depend on which one ran.
    """
    return parse_with_source(text, days)[0]


def _fallback(text: str, days: Optional[int]) -> Tuple[Preferences, str]:
    return mock_parser.parse_preferences(text, days=days), SOURCE_FALLBACK


def parse_with_source(
    text: str, days: Optional[int] = None
) -> Tuple[Preferences, str]:
    """As `parse_preferences`, plus which parser actually produced the result.

    Reported to the client so a fallback is visible: a revoked key or a
    rejected request otherwise looks exactly like a working planner.
    """
    if not is_available():
        return mock_parser.parse_preferences(text, days=days), SOURCE_MOCK
    if gateway.is_configured():
        return _parse_via_gateway(text, days)

    try:
        response = request_parse(_client(), text, settings.anthropic_model)
    except anthropic.AuthenticationError:
        logger.warning("Anthropic key rejected; parsing with the mock instead")
        return _fallback(text, days)
    except anthropic.BadRequestError as error:
        # Most likely the output schema was refused. Worth a loud log: it
        # means the real parser will never run until it is fixed.
        logger.error("Anthropic rejected the request (%s); using the mock", error)
        return _fallback(text, days)
    except anthropic.RateLimitError:
        logger.warning("Anthropic rate limited; parsing with the mock instead")
        return _fallback(text, days)
    except (anthropic.APIStatusError, anthropic.APIConnectionError) as error:
        logger.warning("Anthropic call failed (%s); parsing with the mock", error)
        return _fallback(text, days)

    if getattr(response, "stop_reason", None) == "refusal":
        logger.warning("Anthropic declined to parse the request; using the mock")
        return _fallback(text, days)

    parsed = getattr(response, "parsed_output", None)
    if parsed is None:
        logger.warning("Anthropic returned no parsed output; using the mock")
        return _fallback(text, days)

    try:
        return _to_preferences(parsed, days), SOURCE_CLAUDE
    except (ValidationError, ValueError, AttributeError, TypeError) as error:
        logger.warning("Parsed preferences failed validation (%s); using the mock", error)
        return _fallback(text, days)


# ---------------------------------------------------------------- via the gateway

#: What a field is when the model leaves it out. JSON mode guarantees JSON,
#: not this schema, so a missing field means "the traveller did not say",
#: the same as its unset value, rather than failing the whole parse.
_UNSET_ANSWER: Dict[str, Any] = {
    "city": _UNSET_TEXT,
    "days": _UNSET_COUNT,
    "daily_intensity_cap": _UNSET_COUNT,
    "tag_weights": [],
    "must_visit": [],
    "exclude": [],
    "budget_tier": "",
    "day_start_minute": _UNSET_MINUTE,
    "day_end_minute": _UNSET_MINUTE,
}

GATEWAY_SYSTEM_PROMPT = SYSTEM_PROMPT + gateway.schema_instruction(_ParsedRequest)


def request_parse_via_gateway(text: str, model: str) -> _ParsedRequest:
    """One JSON-mode call through the gateway, validated into the wire schema.

    Separate from the fallback logic for the same reason as `request_parse`:
    the eval script measures a model with failures visible.
    """
    result = gateway.chat(
        [
            {"role": "system", "content": GATEWAY_SYSTEM_PROMPT},
            {"role": "user", "content": text},
        ],
        model,
        response_format={"type": "json_object"},
        temperature=_TEMPERATURE,
        max_tokens=_MAX_TOKENS,
        timeout=_TIMEOUT_SECONDS,
    )
    answer = gateway.json_content(result)
    if not isinstance(answer, dict):
        raise ValueError("the model returned JSON that is not an object")
    merged = dict(_UNSET_ANSWER)
    merged.update({key: value for key, value in answer.items() if value is not None})
    # Structured outputs made an unknown tag unrepresentable; JSON mode does
    # not, so unknown tags are dropped here instead of failing the parse.
    if isinstance(merged.get("tag_weights"), list):
        merged["tag_weights"] = [
            entry
            for entry in merged["tag_weights"]
            if isinstance(entry, dict) and entry.get("tag") in KNOWN_TAGS
        ]
    return _ParsedRequest.model_validate(merged)


def _parse_via_gateway(text: str, days: Optional[int]) -> Tuple[Preferences, str]:
    try:
        parsed = request_parse_via_gateway(text, settings.llm_model)
        return _to_preferences(parsed, days), SOURCE_GATEWAY
    except gateway.GatewayAuthError as error:
        logger.warning("LLM gateway rejected the key (%s); parsing with the mock", error)
    except gateway.GatewayRateLimited as error:
        logger.warning("LLM gateway rate limited this key (%s); parsing with the mock", error)
    except gateway.GatewayError as error:
        logger.warning("LLM gateway call failed (%s); parsing with the mock", error)
    except (json.JSONDecodeError, ValidationError, ValueError, TypeError) as error:
        logger.warning("Model answer did not fit the schema (%s); parsing with the mock", error)
    return _fallback(text, days)
