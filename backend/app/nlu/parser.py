"""The NLU entry point the pipeline calls.

One function, one contract: free text in, a validated `Preferences` out.
Which parser produced it is not the pipeline's business — the real Claude
parser when a key is configured, the rule-based mock otherwise, and the mock
again whenever the real one cannot deliver.
"""

from typing import Optional, Tuple

from app.models.preferences import Preferences
from app.llm import gateway
from app.nlu import claude_parser, mock_parser

MODE_GATEWAY = "llm_gateway"
MODE_CLAUDE = "claude"
MODE_MOCK = "mock"


def active_mode() -> str:
    """Which parser a request would use right now."""
    if gateway.is_configured():
        return MODE_GATEWAY
    return MODE_CLAUDE if claude_parser.is_available() else MODE_MOCK


def parse_preferences(text: str, days: Optional[int] = None) -> Preferences:
    return parse_with_source(text, days)[0]


def parse_with_source(
    text: str, days: Optional[int] = None
) -> Tuple[Preferences, str]:
    """Preferences plus the parser that produced them: "llm_gateway" (a model
    reached through the LLM gateway), "claude" (Claude directly), "mock"
    (nothing configured), "mock_fallback" (the model call failed) or "none"
    (no text, so nothing to parse).

    Blank text skips the parsers entirely: the trip is being set through
    menus and chips, and a Claude call on nothing would fail and be
    reported as a fallback.
    """
    if not text.strip():
        return mock_parser.parse_preferences("", days=days), claude_parser.SOURCE_NONE
    if claude_parser.is_available():
        return claude_parser.parse_with_source(text, days=days)
    return mock_parser.parse_preferences(text, days=days), claude_parser.SOURCE_MOCK
