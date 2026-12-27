"""Date normalisation shared by every scraper.

Feeds emit RFC-822, JSON-LD emits ISO-8601, and listing pages emit human dates
with or without a weekday. Everything is normalised to an aware UTC ISO string so
the merge sort in ``raw_store`` is stable and the AI stage sees one format.

Numeric day-first dates (``05/11/2026``) are deliberately not parsed: whether that
is 5 November or 11 May depends on the publisher, and a silent wrong month is
worse than an empty field.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

_MONTHS = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

_MONTH_DAY_YEAR = re.compile(
    r"(?P<month>[A-Za-z]{3,9})\.?\s+"
    r"(?P<day>\d{1,2})(?:st|nd|rd|th)?,?\s+"
    r"(?P<year>\d{4})"
    r"(?:\s+(?P<hour>\d{1,2}):(?P<minute>\d{2})(?::(?P<second>\d{2}))?)?"
)
_DAY_MONTH_YEAR = re.compile(
    r"(?P<day>\d{1,2})(?:st|nd|rd|th)?\s+"
    r"(?P<month>[A-Za-z]{3,9})\.?,?\s+"
    r"(?P<year>\d{4})"
    r"(?:\s+(?P<hour>\d{1,2}):(?P<minute>\d{2})(?::(?P<second>\d{2}))?)?"
)


def _from_match(match: re.Match[str]) -> datetime | None:
    month = _MONTHS.get(match.group("month").lower())
    if not month:
        return None
    try:
        return datetime(
            int(match.group("year")),
            month,
            int(match.group("day")),
            int(match.group("hour") or 0),
            int(match.group("minute") or 0),
            int(match.group("second") or 0),
            tzinfo=timezone.utc,
        )
    except ValueError:
        return None


def parse_date(value: object) -> datetime | None:
    """Parse an ISO, RFC-822 or common human date; ``None`` when unparseable."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value).strip()
    if not text:
        return None
    text = re.sub(r"^(?:published|updated|date)\s*[:\-]\s*", "", text, flags=re.I)
    text = re.sub(r"^on\s+", "", text, flags=re.I).strip()

    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        pass

    try:
        parsed = parsedate_to_datetime(text)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        pass

    for pattern in (_MONTH_DAY_YEAR, _DAY_MONTH_YEAR):
        match = pattern.search(text)
        if match:
            parsed = _from_match(match)
            if parsed is not None:
                return parsed
    return None


def to_iso(value: object) -> str:
    """A UTC ISO-8601 timestamp, or ``""`` when the value cannot be parsed."""
    parsed = parse_date(value)
    if parsed is None:
        return ""
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
