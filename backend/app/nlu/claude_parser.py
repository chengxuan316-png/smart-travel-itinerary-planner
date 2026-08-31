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

import logging
from typing import Dict, List, Optional

import anthropic
from pydantic import BaseModel, Field, ValidationError
from typing_extensions import Literal

from app.config import settings
from app.models.preferences import (
    DEFAULT_DAY_END_MINUTE,
    DEFAULT_DAY_START_MINUTE,
    Preferences,
)
from app.nlu import mock_parser

logger = logging.getLogger(__name__)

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

#: This sits in the request path of every plan, so a hung call must not hold
#: the planner open. One retry, then fall back to the mock.
_TIMEOUT_SECONDS = 10.0
_MAX_RETRIES = 1

SYSTEM_PROMPT = """You extract structured travel preferences from a traveller's request.

You are a parser, not a planner. You do not choose places to visit, build
itineraries, order stops, or schedule anything — a constraint solver does all
of that from the fields you return. Your only job is to turn one line of
natural language into those fields.

Report only what the traveller actually said or clearly implied. When
something is not mentioned, leave it at its empty value and let the system
default apply. Do not invent interests, places, or constraints they did not
express.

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
  midnight (09:00 is 540), or -1 if they say nothing about timing. Set them
  for phrases like "late start", "early riser", "we want nightlife", or
  "back by six".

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
    """Whether a real parse can even be attempted."""
    return bool(settings.anthropic_api_key)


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

    start = (
        parsed.day_start_minute
        if parsed.day_start_minute != _UNSET_MINUTE
        else DEFAULT_DAY_START_MINUTE
    )
    end = (
        parsed.day_end_minute
        if parsed.day_end_minute != _UNSET_MINUTE
        else DEFAULT_DAY_END_MINUTE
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


def _client() -> anthropic.Anthropic:
    return anthropic.Anthropic(
        api_key=settings.anthropic_api_key,
        timeout=_TIMEOUT_SECONDS,
        max_retries=_MAX_RETRIES,
    )


def parse_preferences(text: str, days: Optional[int] = None) -> Preferences:
    """Parse a free-text travel request, falling back to the mock parser.

    Signature and return type match `mock_parser.parse_preferences` exactly,
    so nothing downstream can tell which one ran.
    """
    if not is_available():
        return mock_parser.parse_preferences(text, days=days)

    try:
        response = _client().messages.parse(
            model=settings.anthropic_model,
            max_tokens=_MAX_TOKENS,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": text}],
            output_format=_ParsedRequest,
        )
    except anthropic.AuthenticationError:
        logger.warning("Anthropic key rejected; parsing with the mock instead")
        return mock_parser.parse_preferences(text, days=days)
    except anthropic.BadRequestError as error:
        # Most likely the output schema was refused. Worth a loud log: it
        # means the real parser will never run until it is fixed.
        logger.error("Anthropic rejected the request (%s); using the mock", error)
        return mock_parser.parse_preferences(text, days=days)
    except anthropic.RateLimitError:
        logger.warning("Anthropic rate limited; parsing with the mock instead")
        return mock_parser.parse_preferences(text, days=days)
    except (anthropic.APIStatusError, anthropic.APIConnectionError) as error:
        logger.warning("Anthropic call failed (%s); parsing with the mock", error)
        return mock_parser.parse_preferences(text, days=days)

    if getattr(response, "stop_reason", None) == "refusal":
        logger.warning("Anthropic declined to parse the request; using the mock")
        return mock_parser.parse_preferences(text, days=days)

    parsed = getattr(response, "parsed_output", None)
    if parsed is None:
        logger.warning("Anthropic returned no parsed output; using the mock")
        return mock_parser.parse_preferences(text, days=days)

    try:
        return _to_preferences(parsed, days)
    except (ValidationError, ValueError, AttributeError, TypeError) as error:
        logger.warning("Parsed preferences failed validation (%s); using the mock", error)
        return mock_parser.parse_preferences(text, days=days)
