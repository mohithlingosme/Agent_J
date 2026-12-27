"""R4: the 14-field labelled legal brief and its review workflow.

All tests use in-memory SQLite databases.
"""

from __future__ import annotations

import sqlite3

import pytest

from lexbrief import legal, legal_brief
from lexbrief.storage.schema import initialize_schema


@pytest.fixture()
def conn() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    initialize_schema(connection)
    yield connection
    connection.close()


def _judgment_with_event(conn: sqlite3.Connection) -> dict:
    instrument = legal.register_instrument(
        conn,
        instrument_type="judgment",
        title="Kaveri v Union of India",
        jurisdiction="IN",
        court="Supreme Court of India",
        bench_strength=2,
        judges=["Justice A. Rao", "Justice B. Nair"],
        case_number="Civil Appeal No. 123 of 2026",
        citation="[2026] 5 SCC 123",
        verification_status="VERIFIED",
        now="2026-12-17T08:00:00+00:00",
    )
    legal.record_date(
        conn,
        instrument["instrument_id"],
        "decision",
        "2026-12-12",
        verification_status="VERIFIED",
        now="2026-12-17T08:01:00+00:00",
    )
    legal.record_lifecycle_event(
        conn,
        instrument["instrument_id"],
        "JUDGMENT_DELIVERED",
        event_date="2026-12-12",
        verification_status="VERIFIED",
        now="2026-12-17T08:02:00+00:00",
    )
    return instrument


def test_brief_has_all_fourteen_labelled_fields_and_validates(conn) -> None:
    instrument = _judgment_with_event(conn)
    brief = legal_brief.build_legal_brief(
        conn, instrument["instrument_id"], now="2026-12-17T08:05:00+00:00"
    )
    assert brief["created"] is True
    assert brief["status"] == "draft"
    assert brief["human_review_status"] == "unreviewed"
    fields = brief["fields"]
    assert [field["key"] for field in fields] == list(legal_brief.BRIEF_FIELD_KEYS)
    assert [field["index"] for field in fields] == list(range(1, 15))
    assert legal_brief.validate_legal_brief_fields(fields) == []

    seen_labels: set[str] = set()
    for field in fields:
        assert field["segments"], field["key"]
        for segment in field["segments"]:
            assert segment["label"] in legal_brief.SEGMENT_LABELS
            assert str(segment["text"]).strip()
            seen_labels.add(segment["label"])
    assert "extracted_fact" in seen_labels

    # Every field whose segments are only unresolved questions is marked missing.
    for field in fields:
        grounded = any(
            segment["label"] in ("official_text", "extracted_fact", "ai_explanation")
            for segment in field["segments"]
        )
        assert bool(field["missing"]) is (not grounded), field["key"]


def test_brief_is_idempotent_for_the_same_instrument_and_event(conn) -> None:
    instrument = _judgment_with_event(conn)
    first = legal_brief.build_legal_brief(
        conn, instrument["instrument_id"], now="2026-12-17T08:05:00+00:00"
    )
    second = legal_brief.build_legal_brief(
        conn, instrument["instrument_id"], now="2026-12-17T08:10:00+00:00"
    )
    assert second["brief_id"] == first["brief_id"]
    assert second["created"] is False
    listed = legal_brief.list_legal_briefs(conn, instrument_id=instrument["instrument_id"])
    assert len(listed) == 1

    events = legal.list_lifecycle_events(conn, instrument["instrument_id"])
    event_brief = legal_brief.build_legal_brief(
        conn, instrument["instrument_id"], event_id=events[-1]["event_id"], now="2026-12-17T08:11:00+00:00"
    )
    assert event_brief["event_id"] == events[-1]["event_id"]
    assert legal_brief.get_legal_brief(conn, event_brief["brief_id"]) is not None


def test_brief_for_an_empty_instrument_is_honest_about_missing_fields(conn) -> None:
    instrument = legal.register_instrument(
        conn,
        instrument_type="other",
        title="Unexamined document",
        now="2026-12-17T08:00:00+00:00",
    )
    brief = legal_brief.build_legal_brief(
        conn, instrument["instrument_id"], now="2026-12-17T08:05:00+00:00"
    )
    assert legal_brief.validate_legal_brief_fields(brief["fields"]) == []
    missing_keys = {field["key"] for field in brief["fields"] if field["missing"]}
    assert missing_keys == {
        "primary_source",
        "dates",
        "relevant_law",
        "earlier_position",
        "exact_change",
        "affected",
        "practical_implications",
        "citations",
    }
    for field in brief["fields"]:
        if field["missing"]:
            assert all(seg["label"] == "unresolved_question" for seg in field["segments"]), field["key"]
    # The verification/review field still records the timestamp and review state.
    review_field = next(f for f in brief["fields"] if f["key"] == "verification_and_review")
    assert any("unreviewed" in seg["text"] for seg in review_field["segments"])


def test_render_marks_every_segment_with_its_bracketed_label(conn) -> None:
    instrument = _judgment_with_event(conn)
    brief = legal_brief.build_legal_brief(
        conn, instrument["instrument_id"], now="2026-12-17T08:05:00+00:00"
    )
    rendered = legal_brief.render_legal_brief(brief)
    assert rendered.startswith("# Legal impact brief")
    assert "Segment labels:" in rendered
    for marker in legal_brief.SEGMENT_LABEL_TEXT.values():
        assert f"[{marker}]" in rendered
    for field in brief["fields"]:
        assert f"## {field['index']}. {field['question']}" in rendered
    for field in brief["fields"]:
        for segment in field["segments"]:
            marker = legal_brief.SEGMENT_LABEL_TEXT[segment["label"]]
            assert f"- **[{marker}]** {segment['text']}" in rendered


def test_brief_review_moves_status_and_never_auto_approves(conn) -> None:
    instrument = _judgment_with_event(conn)
    brief = legal_brief.build_legal_brief(
        conn, instrument["instrument_id"], now="2026-12-17T08:05:00+00:00"
    )
    brief_id = brief["brief_id"]

    in_review = legal_brief.set_brief_review(
        conn, brief_id, human_review_status="in_review", now="2026-12-17T08:10:00+00:00"
    )
    assert in_review["status"] == "needs_review"
    assert in_review["human_review_status"] == "in_review"

    approved = legal_brief.set_brief_review(
        conn, brief_id, human_review_status="approved", now="2026-12-17T08:15:00+00:00"
    )
    assert approved["human_review_status"] == "approved"
    assert approved["status"] == "ready"

    rejected = legal_brief.set_brief_review(
        conn, brief_id, human_review_status="rejected", now="2026-12-17T08:20:00+00:00"
    )
    assert rejected["status"] == "draft"

    with pytest.raises(ValueError):
        legal_brief.set_brief_review(conn, brief_id, human_review_status="published")
    with pytest.raises(ValueError):
        legal_brief.set_brief_review(
            conn, brief_id, human_review_status="approved", status="live"
        )
    with pytest.raises(LookupError):
        legal_brief.set_brief_review(
            conn, "lbrf_missing", human_review_status="in_review"
        )

    audit_actions = [
        str(row[0])
        for row in conn.execute(
            "SELECT action FROM audit_logs WHERE action = 'legal.brief_review'"
        ).fetchall()
    ]
    assert len(audit_actions) == 3


def test_validate_rejects_a_malformed_brief() -> None:
    problems = legal_brief.validate_legal_brief_fields([])
    assert problems and "expected 14 fields" in problems[0]
    bad = [
        {
            "index": 1,
            "key": "wrong_key",
            "question": "",
            "segments": [{"label": "made_up", "text": "x"}],
        }
    ]
    problems = legal_brief.validate_legal_brief_fields(bad)
    assert len(problems) >= 3
