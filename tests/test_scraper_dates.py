"""Date normalisation contract used by every source."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from lexbrief.scraper.dates import parse_date, to_iso


@pytest.mark.parametrize(
    "value",
    [
        "2026-11-04T10:00:00Z",
        "2026-11-04T10:00:00+00:00",
        "Wed, 04 Nov 2026 10:00:00 GMT",
        "November 4, 2026",
        "November 4, 2026 10:00",
        "4 November 2026",
        "on 27 May, 2026",
        "published: 2026-11-04T10:00:00Z",
    ],
)
def test_known_formats_parse(value):
    parsed = parse_date(value)
    assert parsed is not None
    assert parsed.tzinfo is not None


def test_iso_is_normalised_to_utc():
    assert to_iso("2026-11-04T15:30:00+05:30") == "2026-11-04T10:00:00+00:00"


def test_human_date_is_midnight_utc():
    parsed = parse_date("November 4, 2026")
    assert parsed == datetime(2026, 11, 4, tzinfo=timezone.utc)


def test_ambiguous_numeric_date_is_rejected():
    # 05/11/2026 could be 5 November or 11 May; a silent wrong month is worse.
    assert parse_date("05/11/2026") is None


@pytest.mark.parametrize("value", [None, "", "   ", "not a date", 12345])
def test_unusable_values_return_none_or_empty(value):
    if value == 12345:
        # A numeric epoch is not a supported date string.
        assert parse_date(value) is None
    else:
        assert parse_date(value) is None
    assert to_iso(value) == ""
