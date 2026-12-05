"""The NLU entry point the pipeline calls.

One function, one contract: free text in, a validated `Preferences` out.
Which parser produced it is not the pipeline's business — the real Claude
parser when a key is configured, the rule-based mock otherwise, and the mock
again whenever the real one cannot deliver.
"""

from typing import Optional, Tuple

from app.models.preferences import Preferences
from app.nlu import claude_parser, mock_parser

MODE_CLAUDE = "claude"
MODE_MOCK = "mock"


def active_mode() -> str:
    """Which parser a request would use right now."""
    return MODE_CLAUDE if claude_parser.is_available() else MODE_MOCK


def parse_preferences(text: str, days: Optional[int] = None) -> Preferences:
    return parse_with_source(text, days)[0]


def parse_with_source(
    text: str, days: Optional[int] = None
) -> Tuple[Preferences, str]:
    """Preferences plus the parser that produced them: "claude", "mock"
    (no key configured) or "mock_fallback" (the Claude call failed)."""
    if claude_parser.is_available():
        return claude_parser.parse_with_source(text, days=days)
    return mock_parser.parse_preferences(text, days=days), claude_parser.SOURCE_MOCK
