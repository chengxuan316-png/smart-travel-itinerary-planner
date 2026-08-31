"""Opening hours as times the scheduler can reason about.

Phase 1 carried `opening_hours` as a display-only string. Time-window
routing needs real numbers, so this turns "09:00-17:00" and "24/7" into
minutes from midnight.

Minutes-from-midnight rather than `datetime.time` because the solver works
in integers, and because a venue closing at "24:00" has no valid `time`
representation.
"""

import re
from dataclasses import dataclass

MINUTES_PER_DAY = 24 * 60

ALWAYS_OPEN_TEXT = "24/7"

_TIME_RANGE = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*$")


@dataclass(frozen=True)
class OpeningWindow:
    """When a place is open, in minutes from midnight.

    `closes_minute` may exceed MINUTES_PER_DAY for somewhere open past
    midnight, so that a window is always a simple interval rather than two
    disjoint pieces.
    """

    opens_minute: int
    closes_minute: int
    always_open: bool = False

    def overlaps(self, start_minute: int, end_minute: int) -> bool:
        """Whether any of this window falls inside the given span."""
        return self.opens_minute < end_minute and start_minute < self.closes_minute

    def clipped_to(self, start_minute: int, end_minute: int) -> "OpeningWindow":
        """This window narrowed to the part inside the given span."""
        return OpeningWindow(
            opens_minute=max(self.opens_minute, start_minute),
            closes_minute=min(self.closes_minute, end_minute),
            always_open=self.always_open,
        )


ALWAYS_OPEN = OpeningWindow(0, MINUTES_PER_DAY, always_open=True)


def parse_time_minutes(text: str) -> int:
    """"09:30" -> 570. Accepts "24:00" for a place open until midnight."""
    match = re.match(r"^(\d{1,2}):(\d{2})$", text.strip())
    if not match:
        raise ValueError(f"cannot read a time from {text!r}")

    hours, minutes = int(match.group(1)), int(match.group(2))
    if minutes > 59 or hours > 24 or (hours == 24 and minutes > 0):
        raise ValueError(f"{text!r} is not a valid time")

    return hours * 60 + minutes


def parse_opening_hours(text: str) -> OpeningWindow:
    """Read a dataset `opening_hours` string.

    Understands "24/7" and "HH:MM-HH:MM". A closing time at or before the
    opening time is read as spanning midnight, so "18:00-02:00" closes at
    26:00 rather than describing an empty window.

    Raises on anything else, so a typo in the dataset fails at load rather
    than silently scheduling a stop at a place that is shut.
    """
    cleaned = text.strip()
    if cleaned.lower() in (ALWAYS_OPEN_TEXT, "24/7", "24 hours", "always"):
        return ALWAYS_OPEN

    match = _TIME_RANGE.match(cleaned)
    if not match:
        raise ValueError(
            f"cannot read opening hours from {text!r}; "
            'expected "HH:MM-HH:MM" or "24/7"'
        )

    opens = parse_time_minutes(f"{match.group(1)}:{match.group(2)}")
    closes = parse_time_minutes(f"{match.group(3)}:{match.group(4)}")

    if closes <= opens:
        closes += MINUTES_PER_DAY

    return OpeningWindow(opens_minute=opens, closes_minute=closes)


def format_minutes(minute: int) -> str:
    """570 -> "09:30". Wraps past midnight for readability."""
    minute %= MINUTES_PER_DAY
    return f"{minute // 60:02d}:{minute % 60:02d}"
