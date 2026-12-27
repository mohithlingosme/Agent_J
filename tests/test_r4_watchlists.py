"""R4: watchlists, priority classification and deduplicated legal alerts.

All tests use in-memory SQLite databases.
"""

from __future__ import annotations

import sqlite3

import pytest

from lexbrief import legal, watchlists
from lexbrief.storage.schema import initialize_schema


@pytest.fixture()
def conn() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    initialize_schema(connection)
    yield connection
    connection.close()


# ---------------------------------------------------------------------------
# Watchlist CRUD and matching
# ---------------------------------------------------------------------------


def test_create_watchlist_is_idempotent_and_validates_inputs(conn) -> None:
    first = watchlists.create_watchlist(
        conn,
        name="Privacy watch",
        keywords=["Data Protection", "privacy"],
        jurisdictions=["IN"],
        streams=["L", "T"],
        min_priority="High",
        now="2026-12-17T08:00:00+00:00",
    )
    assert first["created"] is True
    assert first["watchlist_id"].startswith("wl_")
    assert first["keywords"] == ["Data Protection", "privacy"]
    assert first["jurisdictions"] == ["IN"]
    assert first["streams"] == ["L", "T"]
    assert first["min_priority"] == "High"

    again = watchlists.create_watchlist(
        conn, name="Privacy watch", keywords=["Other"], now="2026-12-17T08:05:00+00:00"
    )
    assert again["created"] is False
    assert again["watchlist_id"] == first["watchlist_id"]
    assert again["keywords"] == ["Data Protection", "privacy"]

    with pytest.raises(ValueError):
        watchlists.create_watchlist(conn, name="Bad priority", min_priority="Urgent")
    with pytest.raises(ValueError):
        watchlists.create_watchlist(conn, name="", keywords=["x"])
    with pytest.raises(ValueError):
        watchlists.create_watchlist(conn, name="Bad stream", streams=["Z"])


def test_update_watchlist_changes_filters_and_active_flag(conn) -> None:
    created = watchlists.create_watchlist(
        conn,
        name="Updatable",
        keywords=["old keyword"],
        min_priority="Normal",
        now="2026-12-17T08:00:00+00:00",
    )
    updated = watchlists.update_watchlist(
        conn,
        created["watchlist_id"],
        keywords=["new keyword"],
        min_priority="Critical",
        active=False,
        now="2026-12-17T08:10:00+00:00",
    )
    assert updated["keywords"] == ["new keyword"]
    assert updated["min_priority"] == "Critical"
    assert not updated["active"]
    assert watchlists.list_watchlists(conn, active_only=True) == []


def test_match_watchlists_honours_stream_jurisdiction_keyword_and_active(conn) -> None:
    watchlists.create_watchlist(
        conn,
        name="Privacy IN",
        keywords=["privacy"],
        jurisdictions=["IN"],
        streams=["L"],
        now="2026-12-17T08:00:00+00:00",
    )
    watchlists.create_watchlist(
        conn,
        name="Privacy T",
        keywords=["privacy"],
        jurisdictions=["IN"],
        streams=["T"],
        now="2026-12-17T08:00:00+00:00",
    )
    watchlists.create_watchlist(
        conn,
        name="Inactive",
        keywords=["privacy"],
        jurisdictions=["IN"],
        streams=["L"],
        active=False,
        now="2026-12-17T08:00:00+00:00",
    )

    instrument = legal.register_instrument(
        conn,
        instrument_type="judgment",
        title="Kaveri v Union on privacy",
        jurisdiction="IN",
        now="2026-12-17T08:01:00+00:00",
    )
    # Stream defaults to 'L' for a newly registered instrument.
    matched = {item["name"] for item in watchlists.match_watchlists(conn, instrument)}
    assert matched == {"Privacy IN"}

    other = legal.register_instrument(
        conn,
        instrument_type="judgment",
        title="Unrelated tax ruling",
        jurisdiction="IN",
        now="2026-12-17T08:02:00+00:00",
    )
    assert watchlists.match_watchlists(conn, other) == []


# ---------------------------------------------------------------------------
# Priority classification (spec §8.8)
# ---------------------------------------------------------------------------


def test_classify_priority_never_escalates_unverified_events() -> None:
    instrument = {"instrument_type": "judgment", "court": "Supreme Court of India"}
    for event_type in ("COMMENCEMENT_SPECIFIED", "REPEALED", "JUDGMENT_DELIVERED"):
        priority = watchlists.classify_priority(
            instrument,
            {"event_type": event_type, "verification_status": "UNVERIFIED"},
        )
        assert priority == "Informational"


def test_classify_priority_matrix_for_verified_events() -> None:
    assert (
        watchlists.classify_priority(
            {"instrument_type": "act"},
            {"event_type": "COMMENCEMENT_SPECIFIED", "verification_status": "VERIFIED"},
        )
        == "Critical"
    )
    assert (
        watchlists.classify_priority(
            {"instrument_type": "act"},
            {"event_type": "PARTIALLY_IN_FORCE", "verification_status": "VERIFIED"},
        )
        == "Critical"
    )
    assert (
        watchlists.classify_priority(
            {"instrument_type": "bill"},
            {"event_type": "ASSENT_RECEIVED", "verification_status": "VERIFIED"},
        )
        == "Normal"
    )
    assert (
        watchlists.classify_priority(
            {"instrument_type": "bill"},
            {"event_type": "HOUSE_PASSED", "verification_status": "VERIFIED"},
        )
        == "Informational"
    )
    assert (
        watchlists.classify_priority(
            {"instrument_type": "judgment", "court": "Supreme Court of India"},
            {"event_type": "JUDGMENT_DELIVERED", "verification_status": "VERIFIED"},
        )
        == "High"
    )
    assert (
        watchlists.classify_priority(
            {"instrument_type": "judgment", "court": "High Court of Delhi"},
            {"event_type": "JUDGMENT_DELIVERED", "verification_status": "VERIFIED"},
        )
        == "Normal"
    )
    assert (
        watchlists.classify_priority(
            {"instrument_type": "judgment", "court": "High Court of Delhi"},
            {"event_type": "STAYED", "verification_status": "VERIFIED"},
        )
        == "Critical"
    )
    assert (
        watchlists.classify_priority(
            {"instrument_type": "act"},
            {"event_type": "REPEALED", "event_date": "2026-12-01", "verification_status": "VERIFIED"},
        )
        == "Critical"
    )
    assert (
        watchlists.classify_priority(
            {"instrument_type": "act"},
            {"event_type": "REPEALED", "event_date": "", "verification_status": "VERIFIED"},
        )
        == "High"
    )
    assert (
        watchlists.classify_priority(
            {"instrument_type": "judgment"},
            {"event_type": "FOLLOWED", "verification_status": "VERIFIED"},
        )
        == "Informational"
    )


# ---------------------------------------------------------------------------
# Alert emission, dedupe, acknowledgement
# ---------------------------------------------------------------------------


def _judgment_instrument(conn: sqlite3.Connection) -> dict:
    return legal.register_instrument(
        conn,
        instrument_type="judgment",
        title="Kaveri v Union of India",
        jurisdiction="IN",
        court="Supreme Court of India",
        now="2026-12-17T08:00:00+00:00",
    )


def _emit(conn, instrument_id, event_type, when, **kwargs):
    event = legal.record_lifecycle_event(
        conn,
        instrument_id,
        event_type,
        event_date="2026-12-12",
        verification_status="VERIFIED",
        now=when,
        **kwargs,
    )
    alerts = watchlists.emit_alerts_for_instrument(
        conn, instrument_id, events=[event], now=when
    )
    return event, alerts


def test_alerts_start_new_then_update_and_dedupe_is_stable(conn) -> None:
    watchlists.create_watchlist(
        conn,
        name="Supreme Court watch",
        keywords=["Kaveri"],
        jurisdictions=["IN"],
        min_priority="Informational",
        now="2026-12-17T07:00:00+00:00",
    )
    instrument = _judgment_instrument(conn)
    _, first = _emit(conn, instrument["instrument_id"], "JUDGMENT_DELIVERED", "2026-12-17T08:01:00+00:00")
    assert len(first) == 1
    alert = first[0]
    assert alert["priority"] == "High"
    assert alert["kind"] == "new"
    assert alert["update_of"] == ""
    assert alert["status"] == "new"

    # Same event again must not create a second alert.
    duplicate = watchlists.emit_alerts_for_instrument(conn, instrument["instrument_id"])
    assert duplicate == []

    # A later event in a fresh call is an update pointing at the pre-existing alert.
    _, second = _emit(conn, instrument["instrument_id"], "STAYED", "2026-12-17T08:10:00+00:00")
    assert len(second) == 1
    assert second[0]["priority"] == "Critical"
    assert second[0]["kind"] == "update"
    assert second[0]["update_of"] == alert["alert_id"]
    assert second[0]["alert_id"] != alert["alert_id"]

    # Two events in one call share the same prior but never chain to each other.
    event_a = legal.record_lifecycle_event(
        conn,
        instrument["instrument_id"],
        "REVIEW_PENDING",
        event_date="2026-12-13",
        verification_status="VERIFIED",
        now="2026-12-17T08:20:00+00:00",
    )
    event_b = legal.record_lifecycle_event(
        conn,
        instrument["instrument_id"],
        "MODIFIED",
        event_date="2026-12-14",
        verification_status="VERIFIED",
        now="2026-12-17T08:20:00+00:00",
    )
    batch = watchlists.emit_alerts_for_instrument(
        conn, instrument["instrument_id"], events=[event_a, event_b], now="2026-12-17T08:20:00+00:00"
    )
    assert len(batch) == 2
    assert {item["kind"] for item in batch} == {"update"}
    assert {item["update_of"] for item in batch} == {second[0]["alert_id"]}

    all_alerts = watchlists.list_alerts(conn, instrument_id=instrument["instrument_id"])
    assert len(all_alerts) == 4
    counts = watchlists.alert_counts(conn)
    assert counts["total"] == 4
    assert counts["open"] == 4
    assert counts["by_priority"]["Critical"] == 1
    assert counts["by_priority"]["High"] == 3


def test_min_priority_filter_skips_low_priority_events(conn) -> None:
    watchlists.create_watchlist(
        conn,
        name="Critical only",
        keywords=["Kaveri"],
        min_priority="Critical",
        now="2026-12-17T07:00:00+00:00",
    )
    instrument = _judgment_instrument(conn)
    _, delivered = _emit(
        conn, instrument["instrument_id"], "JUDGMENT_DELIVERED", "2026-12-17T08:01:00+00:00"
    )
    assert delivered == []
    _, stayed = _emit(conn, instrument["instrument_id"], "STAYED", "2026-12-17T08:10:00+00:00")
    assert len(stayed) == 1
    assert stayed[0]["priority"] == "Critical"
    assert stayed[0]["kind"] == "new"


def test_invalid_transition_and_immaterial_events_do_not_alert(conn) -> None:
    watchlists.create_watchlist(
        conn,
        name="All Kaveri",
        keywords=["Kaveri"],
        now="2026-12-17T07:00:00+00:00",
    )
    instrument = _judgment_instrument(conn)
    # A judicial instrument can never receive ASSENT_RECEIVED: the row is stored invalid.
    invalid = legal.record_lifecycle_event(
        conn,
        instrument["instrument_id"],
        "ASSENT_RECEIVED",
        verification_status="VERIFIED",
        now="2026-12-17T08:01:00+00:00",
    )
    assert int(invalid["transition_valid"]) == 0
    assert watchlists.emit_alerts_for_instrument(conn, instrument["instrument_id"]) == []

    # An immaterial event (material=0) is stored but never alerts.
    immaterial = legal.record_lifecycle_event(
        conn,
        instrument["instrument_id"],
        "JUDGMENT_DELIVERED",
        material=False,
        verification_status="VERIFIED",
        now="2026-12-17T08:02:00+00:00",
    )
    assert int(immaterial["material"]) == 0
    assert watchlists.emit_alerts_for_instrument(conn, instrument["instrument_id"]) == []


def test_acknowledge_and_close_alert_with_audit(conn) -> None:
    watchlists.create_watchlist(
        conn, name="Ack watch", keywords=["Kaveri"], now="2026-12-17T07:00:00+00:00"
    )
    instrument = _judgment_instrument(conn)
    _, alerts = _emit(
        conn, instrument["instrument_id"], "JUDGMENT_DELIVERED", "2026-12-17T08:01:00+00:00"
    )
    alert_id = alerts[0]["alert_id"]

    acknowledged = watchlists.acknowledge_alert(
        conn, alert_id, status="acknowledged", now="2026-12-17T08:05:00+00:00"
    )
    assert acknowledged["status"] == "acknowledged"
    assert watchlists.list_alerts(conn, status="acknowledged")[0]["alert_id"] == alert_id

    closed = watchlists.acknowledge_alert(
        conn, alert_id, status="closed", now="2026-12-17T08:06:00+00:00"
    )
    assert closed["status"] == "closed"
    counts = watchlists.alert_counts(conn)
    assert counts["open"] == 0
    assert counts["by_status"]["closed"] == 1

    with pytest.raises(ValueError):
        watchlists.acknowledge_alert(conn, alert_id, status="bogus")
    with pytest.raises(LookupError):
        watchlists.acknowledge_alert(conn, "lalt_missing", status="acknowledged")

    audit_actions = [
        str(row[0])
        for row in conn.execute(
            "SELECT action FROM audit_logs WHERE action = 'legal.alert_acknowledged'"
        ).fetchall()
    ]
    assert len(audit_actions) == 2
