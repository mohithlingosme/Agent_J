"""R7: newsletter consent lifecycle and the DNS/domain change gate (FR-048, FR-050)."""

from __future__ import annotations

import hashlib
import json
import sqlite3

import pytest

from lexbrief import dns_gate, newsletter
from lexbrief.storage.schema import initialize_schema

NOW = "2026-12-18T02:00:00+00:00"
T1 = "2026-12-18T02:10:00+00:00"
T2 = "2026-12-18T02:20:00+00:00"
T3 = "2026-12-18T02:30:00+00:00"
T4 = "2026-12-18T02:40:00+00:00"


def _conn() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    initialize_schema(connection)
    return connection


def _row(connection: sqlite3.Connection, table: str, key: str, value: object) -> dict:
    row = connection.execute(f"SELECT * FROM {table} WHERE {key} = ?", (value,)).fetchone()
    assert row is not None, f"missing {table} row for {key}={value!r}"
    return dict(row)


def _events(connection: sqlite3.Connection, subscriber_id: str) -> list[str]:
    return [event["event"] for event in newsletter.subscriber_events(connection, subscriber_id)]


def _audit_actions(connection: sqlite3.Connection, **where: str) -> list[str]:
    sql = "SELECT action FROM audit_logs"
    params: list[str] = []
    if where:
        sql += " WHERE " + " AND ".join(f"{column} = ?" for column in where)
        params = list(where.values())
    sql += " ORDER BY seq ASC"
    return [str(row[0]) for row in connection.execute(sql, tuple(params)).fetchall()]


# ---------------------------------------------------------------------------
# Newsletter
# ---------------------------------------------------------------------------


def test_subscribe_validates_email_and_starts_pending_with_only_a_token_hash() -> None:
    connection = _conn()
    for bad in ("", "not-an-email", "a@b", "two words@example.com", "x" * 250 + "@example.com"):
        with pytest.raises(newsletter.NewsletterError):
            newsletter.subscribe(connection, bad, at=NOW)
    assert connection.execute("SELECT COUNT(*) FROM newsletter_subscribers").fetchone()[0] == 0

    result = newsletter.subscribe(
        connection,
        "  Reader@Example.COM ",
        consent_source="homepage-footer",
        consent_text_version="newsletter-consent-v1",
        at=NOW,
    )
    assert result["status"] == "pending"
    assert result["created"] is True
    assert result["confirmation_required"] is True
    assert result["confirmation_delivered"] is False
    assert "no mail provider is connected" in result["delivery_note"]
    token = result["confirmation_token"]
    assert len(token) >= 24
    assert result["subscriber_id"].startswith("sub_")

    row = _row(connection, "newsletter_subscribers", "subscriber_id", result["subscriber_id"])
    assert row["email"] == "reader@example.com"
    assert row["email_norm"] == "reader@example.com"
    assert row["status"] == "pending"
    assert row["consent_source"] == "homepage-footer"
    assert row["consent_text_version"] == "newsletter-consent-v1"
    assert row["consent_at"] == NOW
    assert row["token_hash"] == hashlib.sha256(token.encode("utf-8")).hexdigest()
    assert token not in json.dumps(row)
    assert row["confirmed_at"] == "" and row["unsubscribed_at"] == "" and row["deleted_at"] == ""

    assert newsletter.is_opted_in(connection, "READER@example.com") is False
    status = newsletter.subscriber_status(connection, "reader@example.com")
    assert status is not None and status["status"] == "pending"
    assert "token_hash" not in status
    listing = newsletter.list_subscribers(connection, status="pending")
    assert len(listing) == 1 and "token_hash" not in listing[0]
    assert newsletter.newsletter_counts(connection) == {
        "pending": 1,
        "confirmed": 0,
        "unsubscribed": 0,
        "deleted": 0,
    }
    assert _events(connection, result["subscriber_id"]) == ["consent"]
    assert _audit_actions(
        connection, entity_type="newsletter_subscriber", entity_id=result["subscriber_id"]
    ) == ["newsletter.subscriber.created"]
    assert newsletter.subscriber_status(connection, "nobody@example.com") is None
    with pytest.raises(newsletter.NewsletterError):
        newsletter.subscriber_status(connection, "not-an-email")


def test_mark_confirmation_sent_records_the_send_only_for_pending_subscribers() -> None:
    connection = _conn()
    with pytest.raises(newsletter.NewsletterError):
        newsletter.mark_confirmation_sent(connection, "sub_missing", at=T1)

    sub = newsletter.subscribe(connection, "reader@example.com", at=NOW)
    sent = newsletter.mark_confirmation_sent(connection, sub["subscriber_id"], at=T1)
    assert sent == {
        "subscriber_id": sub["subscriber_id"],
        "status": "pending",
        "opt_in_sent_at": T1,
    }
    events = newsletter.subscriber_events(connection, sub["subscriber_id"])
    assert [event["event"] for event in events] == ["consent", "opt_in_sent"]
    assert events[1]["created_at"] == T1
    assert events[1]["detail"] == {"actor": "system"}

    newsletter.confirm_subscription(connection, sub["confirmation_token"], at=T2)
    with pytest.raises(newsletter.NewsletterError, match="not pending"):
        newsletter.mark_confirmation_sent(connection, sub["subscriber_id"], at=T3)


def test_double_opt_in_confirms_and_issues_a_separate_unsubscribe_token() -> None:
    connection = _conn()
    sub = newsletter.subscribe(connection, "reader@example.com", at=NOW)
    confirmed = newsletter.confirm_subscription(connection, sub["confirmation_token"], at=T1)
    assert confirmed["status"] == "confirmed"
    assert confirmed["email"] == "reader@example.com"
    assert confirmed["confirmed_at"] == T1
    unsubscribe_token = confirmed["unsubscribe_token"]
    assert unsubscribe_token and unsubscribe_token != sub["confirmation_token"]

    row = _row(connection, "newsletter_subscribers", "subscriber_id", sub["subscriber_id"])
    assert row["status"] == "confirmed"
    assert row["confirmed_at"] == T1
    assert row["token_hash"] == hashlib.sha256(unsubscribe_token.encode("utf-8")).hexdigest()
    assert newsletter.is_opted_in(connection, "Reader@Example.com") is True
    assert _events(connection, sub["subscriber_id"]) == ["consent", "confirmed"]
    assert newsletter.newsletter_counts(connection)["confirmed"] == 1

    # The confirmation token is no longer stored, so it cannot be replayed.
    with pytest.raises(newsletter.NewsletterError, match="invalid or expired confirmation token"):
        newsletter.confirm_subscription(connection, sub["confirmation_token"], at=T2)
    # Presenting the stored unsubscribe token as a confirmation token is refused and logged.
    with pytest.raises(newsletter.NewsletterError, match="confirmation refused"):
        newsletter.confirm_subscription(connection, unsubscribe_token, at=T2)
    events = newsletter.subscriber_events(connection, sub["subscriber_id"])
    assert [event["event"] for event in events] == [
        "consent",
        "confirmed",
        "confirm_refused",
    ]
    assert events[-1]["detail"] == {"status": "confirmed"}
    # The refused attempt did not disturb the confirmed state or rotate the token.
    assert newsletter.is_opted_in(connection, "reader@example.com") is True
    assert _row(connection, "newsletter_subscribers", "subscriber_id", sub["subscriber_id"])[
        "token_hash"
    ] == hashlib.sha256(unsubscribe_token.encode("utf-8")).hexdigest()


def test_blank_wrong_and_reordered_tokens_are_refused_without_side_effects() -> None:
    connection = _conn()
    sub = newsletter.subscribe(connection, "reader@example.com", at=NOW)
    with pytest.raises(newsletter.NewsletterError, match="confirmation token is required"):
        newsletter.confirm_subscription(connection, "   ", at=T1)
    with pytest.raises(newsletter.NewsletterError, match="invalid or expired confirmation token"):
        newsletter.confirm_subscription(connection, sub["confirmation_token"] + "x", at=T1)
    with pytest.raises(newsletter.NewsletterError, match="invalid or expired confirmation token"):
        newsletter.confirm_subscription(connection, "unknown-token", at=T1)
    with pytest.raises(newsletter.NewsletterError, match="unsubscribe token is required"):
        newsletter.unsubscribe_by_token(connection, "", at=T1)
    with pytest.raises(newsletter.NewsletterError, match="invalid or expired unsubscribe token"):
        newsletter.unsubscribe_by_token(connection, "unknown-token", at=T2)

    # None of those failed calls changed the pending subscriber or added events.
    row = _row(connection, "newsletter_subscribers", "subscriber_id", sub["subscriber_id"])
    assert row["status"] == "pending"
    assert row["token_hash"] == hashlib.sha256(
        sub["confirmation_token"].encode("utf-8")
    ).hexdigest()
    assert _events(connection, sub["subscriber_id"]) == ["consent"]
    assert newsletter.subscriber_events(connection, "sub_missing") == []

    # The untouched token still confirms normally afterwards.
    confirmed = newsletter.confirm_subscription(connection, sub["confirmation_token"], at=T3)
    assert confirmed["status"] == "confirmed"


def test_already_confirmed_address_is_not_duplicated_and_issues_no_new_token() -> None:
    connection = _conn()
    sub = newsletter.subscribe(connection, "reader@example.com", at=NOW)
    newsletter.confirm_subscription(connection, sub["confirmation_token"], at=T1)
    events_before = _events(connection, sub["subscriber_id"])
    hashes_before = _audit_actions(connection)

    again = newsletter.subscribe(connection, "READER@example.com", consent_source="other", at=T2)
    assert again["status"] == "confirmed"
    assert again["subscriber_id"] == sub["subscriber_id"]
    assert again["created"] is False
    assert again["confirmation_required"] is False
    assert again["confirmation_token"] == ""
    assert again["confirmation_delivered"] is False
    assert "already confirmed" in again["detail"]
    assert connection.execute("SELECT COUNT(*) FROM newsletter_subscribers").fetchone()[0] == 1
    assert _events(connection, sub["subscriber_id"]) == events_before
    assert _audit_actions(connection) == hashes_before
    row = _row(connection, "newsletter_subscribers", "subscriber_id", sub["subscriber_id"])
    assert row["consent_source"] == ""
    assert newsletter.is_opted_in(connection, "reader@example.com") is True


def test_unsubscribed_address_can_consent_again_and_a_deleted_one_starts_a_new_record() -> None:
    connection = _conn()
    sub = newsletter.subscribe(
        connection, "reader@example.com", consent_source="first", at=NOW
    )
    confirmed = newsletter.confirm_subscription(connection, sub["confirmation_token"], at=T1)
    unsubscribed = newsletter.unsubscribe_by_token(connection, confirmed["unsubscribe_token"], at=T2)
    assert unsubscribed == {
        "subscriber_id": sub["subscriber_id"],
        "status": "unsubscribed",
        "changed": True,
    }
    assert newsletter.is_opted_in(connection, "reader@example.com") is False

    reconsent = newsletter.subscribe(
        connection,
        "reader@example.com",
        consent_source="article-footer",
        consent_text_version="consent-v2",
        at=T3,
    )
    assert reconsent["subscriber_id"] == sub["subscriber_id"]
    assert reconsent["status"] == "pending"
    assert reconsent["created"] is False
    assert reconsent["confirmation_required"] is True
    assert reconsent["confirmation_token"] != sub["confirmation_token"]
    row = _row(connection, "newsletter_subscribers", "subscriber_id", sub["subscriber_id"])
    assert row["status"] == "pending"
    assert row["consent_source"] == "article-footer"
    assert row["consent_text_version"] == "consent-v2"
    assert row["consent_at"] == T3
    assert row["confirmed_at"] == "" and row["unsubscribed_at"] == "" and row["deleted_at"] == ""
    assert row["token_hash"] == hashlib.sha256(
        reconsent["confirmation_token"].encode("utf-8")
    ).hexdigest()
    events = newsletter.subscriber_events(connection, sub["subscriber_id"])
    assert [event["event"] for event in events] == ["consent", "confirmed", "unsubscribed", "consent"]
    assert events[-1]["detail"] == {
        "source": "article-footer",
        "text_version": "consent-v2",
        "reconsent": True,
    }
    assert "newsletter.subscriber.reconsented" in _audit_actions(
        connection, entity_type="newsletter_subscriber", entity_id=sub["subscriber_id"]
    )
    # The fresh token confirms the reconsented address.
    reconfirmed = newsletter.confirm_subscription(
        connection, reconsent["confirmation_token"], at=T4
    )
    assert reconfirmed["status"] == "confirmed"
    assert newsletter.is_opted_in(connection, "reader@example.com") is True
    assert connection.execute("SELECT COUNT(*) FROM newsletter_subscribers").fetchone()[0] == 1

    # Delete, then consent again: the tombstone stays, and a brand-new pending row is created.
    newsletter.delete_subscriber(connection, sub["subscriber_id"], at=T4)
    fresh = newsletter.subscribe(connection, "reader@example.com", consent_source="new-form", at=T4)
    assert fresh["created"] is True
    assert fresh["subscriber_id"] != sub["subscriber_id"]
    assert fresh["status"] == "pending"
    rows = connection.execute(
        "SELECT subscriber_id, status FROM newsletter_subscribers ORDER BY created_at, subscriber_id"
    ).fetchall()
    assert sorted((str(r["subscriber_id"]), str(r["status"])) for r in rows) == sorted(
        [(sub["subscriber_id"], "deleted"), (fresh["subscriber_id"], "pending")]
    )
    counts = newsletter.newsletter_counts(connection)
    assert counts == {"pending": 1, "confirmed": 0, "unsubscribed": 0, "deleted": 1}


def test_unsubscribe_by_email_is_idempotent_case_insensitive_and_reports_unknown() -> None:
    connection = _conn()
    with pytest.raises(newsletter.NewsletterError, match="no subscriber with that email"):
        newsletter.unsubscribe_by_email(connection, "missing@example.com", at=T1)
    with pytest.raises(newsletter.NewsletterError):
        newsletter.unsubscribe_by_email(connection, "not-an-email", at=T1)

    first = newsletter.subscribe(connection, "one@example.com", at=NOW)
    second = newsletter.subscribe(connection, "two@example.com", at=NOW)
    newsletter.confirm_subscription(connection, first["confirmation_token"], at=T1)

    # A confirmed subscriber can be unsubscribed by an owner handling an email request.
    changed = newsletter.unsubscribe_by_email(connection, "ONE@example.com", at=T2)
    assert changed == {
        "subscriber_id": first["subscriber_id"],
        "status": "unsubscribed",
        "changed": True,
    }
    row = _row(connection, "newsletter_subscribers", "subscriber_id", first["subscriber_id"])
    assert row["token_hash"] == ""
    assert row["unsubscribed_at"] == T2
    events = newsletter.subscriber_events(connection, first["subscriber_id"])
    assert [event["event"] for event in events] == ["consent", "confirmed", "unsubscribed"]
    assert events[-1]["detail"] == {"via": "email", "previous_status": "confirmed"}
    # The unsubscribe token issued at confirmation is no longer accepted.
    with pytest.raises(newsletter.NewsletterError, match="invalid or expired unsubscribe token"):
        newsletter.unsubscribe_by_token(connection, "anything", at=T3)

    # Repeating the email unsubscribe is a no-op, not an error and not a second event.
    repeated = newsletter.unsubscribe_by_email(connection, "one@example.com", at=T3)
    assert repeated == {
        "subscriber_id": first["subscriber_id"],
        "status": "unsubscribed",
        "changed": False,
    }
    assert _events(connection, first["subscriber_id"]) == [
        "consent",
        "confirmed",
        "unsubscribed",
    ]

    # A still-pending subscriber is unsubscribed the same way, recording the prior state.
    pending = newsletter.unsubscribe_by_email(connection, "Two@Example.com", at=T3)
    assert pending["changed"] is True and pending["status"] == "unsubscribed"
    events = newsletter.subscriber_events(connection, second["subscriber_id"])
    assert [event["event"] for event in events] == ["consent", "unsubscribed"]
    assert events[-1]["detail"] == {"via": "email", "previous_status": "pending"}
    audit = connection.execute(
        "SELECT action, actor, entity_id FROM audit_logs"
        " WHERE entity_type = 'newsletter_subscriber' ORDER BY seq"
    ).fetchall()
    assert [tuple(row) for row in audit] == [
        ("newsletter.subscriber.created", "visitor", first["subscriber_id"]),
        ("newsletter.subscriber.created", "visitor", second["subscriber_id"]),
        ("newsletter.subscriber.confirmed", "visitor", first["subscriber_id"]),
        ("newsletter.subscriber.unsubscribed", "visitor", first["subscriber_id"]),
        ("newsletter.subscriber.unsubscribed", "visitor", second["subscriber_id"]),
    ]


def test_delete_scrubs_the_email_keeps_a_tombstone_and_is_idempotent() -> None:
    connection = _conn()
    with pytest.raises(newsletter.NewsletterError, match="no subscriber with id"):
        newsletter.delete_subscriber(connection, "sub_missing", at=T1)
    with pytest.raises(newsletter.NewsletterError, match="no subscriber with that email"):
        newsletter.delete_by_email(connection, "missing@example.com", at=T1)

    sub = newsletter.subscribe(
        connection,
        "reader@example.com",
        consent_source="homepage",
        consent_text_version="v1",
        at=NOW,
    )
    confirmed = newsletter.confirm_subscription(connection, sub["confirmation_token"], at=T1)
    token = confirmed["unsubscribe_token"]

    deleted = newsletter.delete_subscriber(connection, sub["subscriber_id"], actor="owner", at=T2)
    assert deleted == {
        "subscriber_id": sub["subscriber_id"],
        "status": "deleted",
        "email_removed": True,
    }
    row = _row(connection, "newsletter_subscribers", "subscriber_id", sub["subscriber_id"])
    assert row["status"] == "deleted"
    assert row["deleted_at"] == T2
    assert row["email"] == ""
    assert row["email_norm"] is None
    assert row["token_hash"] == ""
    assert row["consent_source"] == ""
    assert row["consent_text_version"] == "v1"
    assert row["confirmed_at"] == T1
    assert "reader@example.com" not in json.dumps(row)
    assert token not in json.dumps(row)
    # The address is gone from the whole table, so it cannot be looked up or unsubscribed.
    dump = json.dumps([dict(r) for r in connection.execute("SELECT * FROM newsletter_subscribers")])
    assert "reader@example.com" not in dump
    assert newsletter.subscriber_status(connection, "reader@example.com") is None
    assert newsletter.is_opted_in(connection, "reader@example.com") is False
    with pytest.raises(newsletter.NewsletterError, match="no subscriber with that email"):
        newsletter.unsubscribe_by_email(connection, "reader@example.com", at=T3)
    with pytest.raises(newsletter.NewsletterError, match="no subscriber with that email"):
        newsletter.delete_by_email(connection, "reader@example.com", at=T3)
    with pytest.raises(newsletter.NewsletterError, match="invalid or expired unsubscribe token"):
        newsletter.unsubscribe_by_token(connection, token, at=T3)
    events = newsletter.subscriber_events(connection, sub["subscriber_id"])
    assert [event["event"] for event in events] == ["consent", "confirmed", "deleted"]
    assert events[-1]["detail"] == {"previous_status": "confirmed"}
    assert newsletter.newsletter_counts(connection) == {
        "pending": 0,
        "confirmed": 0,
        "unsubscribed": 0,
        "deleted": 1,
    }

    # Deleting again is idempotent: same answer, no new event, no new audit row.
    again = newsletter.delete_subscriber(connection, sub["subscriber_id"], at=T3)
    assert again == deleted
    assert _events(connection, sub["subscriber_id"]) == ["consent", "confirmed", "deleted"]
    assert _audit_actions(
        connection, entity_type="newsletter_subscriber", entity_id=sub["subscriber_id"]
    ) == [
        "newsletter.subscriber.created",
        "newsletter.subscriber.confirmed",
        "newsletter.subscriber.deleted",
    ]
    detail = json.loads(
        connection.execute(
            "SELECT detail_json FROM audit_logs WHERE action = 'newsletter.subscriber.deleted'"
        ).fetchone()[0]
    )
    assert detail == {"previous_status": "confirmed"}

    # delete_by_email resolves the live row case-insensitively and records the prior status.
    other = newsletter.subscribe(connection, "other@example.com", at=NOW)
    by_email = newsletter.delete_by_email(connection, "OTHER@example.com", actor="owner", at=T4)
    assert by_email == {
        "subscriber_id": other["subscriber_id"],
        "status": "deleted",
        "email_removed": True,
    }
    other_row = _row(connection, "newsletter_subscribers", "subscriber_id", other["subscriber_id"])
    assert other_row["email_norm"] is None and other_row["deleted_at"] == T4
    last = newsletter.subscriber_events(connection, other["subscriber_id"])[-1]
    assert last["event"] == "deleted" and last["detail"] == {"previous_status": "pending"}


# ---------------------------------------------------------------------------
# DNS gate
# ---------------------------------------------------------------------------


def test_dns_request_starts_blocked_with_clear_blockers_and_validates_input() -> None:
    connection = _conn()
    row = dns_gate.request_change(
        connection,
        zone=" Example.COM. ",
        record_type="a",
        record_name="@",
        current_value="192.0.2.10",
        proposed_value="192.0.2.20",
        reason="move the site to the new host",
        requested_by="owner",
        at=NOW,
    )
    assert row["request_id"].startswith("dnsreq_")
    assert row["zone"] == "example.com"
    assert row["record_type"] == "A"
    assert row["record_name"] == "@"
    assert row["current_value"] == "192.0.2.10"
    assert row["proposed_value"] == "192.0.2.20"
    assert row["reason"] == "move the site to the new host"
    assert row["status"] == "blocked_no_backup"
    assert row["backup_id"] == "" and row["approval_ref"] == "" and row["approved_by"] == ""
    assert row["approved_at"] == "" and row["applied_at"] == ""
    assert row["requested_by"] == "owner"
    assert row["created_at"] == NOW and row["updated_at"] == NOW
    assert dns_gate.get_change(connection, row["request_id"]) == row

    assessment = dns_gate.assess_request(connection, row["request_id"])
    assert assessment == {
        "request_id": row["request_id"],
        "zone": "example.com",
        "record_type": "A",
        "status": "blocked_no_backup",
        "ready_to_apply": False,
        "blockers": [
            "no DNS zone backup exists for example.com",
            "no owner approval reference recorded",
        ],
        "latest_backup_id": "",
        "mail_record": False,
    }

    for kwargs in (
        {"record_type": "PTR", "record_name": "@", "proposed_value": "x"},
        {"record_type": "", "record_name": "@", "proposed_value": "x"},
        {"record_type": "A", "record_name": "  ", "proposed_value": "x"},
        {"record_type": "A", "record_name": "@", "proposed_value": "  "},
        {
            "record_type": "A",
            "record_name": "@",
            "current_value": "192.0.2.20",
            "proposed_value": "192.0.2.20",
        },
        {"record_type": "A", "record_name": "@", "proposed_value": "x", "zone": " "},
        {"record_type": "A", "record_name": "@", "proposed_value": "x", "zone": "bad zone"},
        {"record_type": "A", "record_name": "@", "proposed_value": "x", "zone": "a/b.example"},
    ):
        arguments = {
            "zone": "example.com",
            "record_type": "A",
            "record_name": "@",
            "proposed_value": "192.0.2.30",
            **kwargs,
        }
        with pytest.raises(dns_gate.DnsGateError):
            dns_gate.request_change(connection, at=NOW, **arguments)
    assert connection.execute("SELECT COUNT(*) FROM dns_change_requests").fetchone()[0] == 1

    assert dns_gate.get_change(connection, "dnsreq_missing") is None
    with pytest.raises(dns_gate.DnsGateError, match="no DNS change request with id"):
        dns_gate.assess_request(connection, "dnsreq_missing")
    assert _audit_actions(connection) == ["dns.change.requested"]


def test_zone_backup_is_content_addressed_idempotent_and_refuses_empty_input() -> None:
    connection = _conn()
    with pytest.raises(dns_gate.DnsGateError, match="at least one record"):
        dns_gate.backup_zone(connection, zone="example.com", records=[], at=NOW)
    with pytest.raises(dns_gate.DnsGateError, match="at least one record"):
        dns_gate.backup_zone(connection, zone="example.com", records=(), at=NOW)
    with pytest.raises(dns_gate.DnsGateError, match="invalid zone name"):
        dns_gate.backup_zone(
            connection, zone="  ", records=[{"type": "A", "name": "@", "value": "192.0.2.1"}], at=NOW
        )
    assert connection.execute("SELECT COUNT(*) FROM dns_zone_backups").fetchone()[0] == 0

    records = [
        {"type": "A", "name": "@", "value": "192.0.2.10"},
        {"type": "TXT", "name": "@", "value": "v=spf1 -all"},
        {"type": "MX", "name": "@", "value": "10 mail.example.com."},
    ]
    first = dns_gate.backup_zone(
        connection, zone="Example.COM.", records=records, actor="owner", at=NOW
    )
    assert first["created"] is True
    assert first["backup_id"].startswith("dnsbak_")
    assert first["zone"] == "example.com"
    assert first["record_count"] == 3
    assert len(first["digest"]) == 64
    assert first["digest"] == hashlib.sha256(first["records_json"].encode("utf-8")).hexdigest()
    assert first["taken_at"] == NOW and first["taken_by"] == "owner"
    stored = json.loads(first["records_json"])
    assert stored == sorted(records, key=lambda item: json.dumps(item, sort_keys=True))

    # Same records, different order and key order: the same content-addressed backup comes back.
    reordered = [
        {"value": "10 mail.example.com.", "name": "@", "type": "MX"},
        {"value": "v=spf1 -all", "type": "TXT", "name": "@"},
        {"name": "@", "value": "192.0.2.10", "type": "A"},
    ]
    again = dns_gate.backup_zone(
        connection, zone="example.com", records=reordered, actor="editor", at=T1
    )
    assert again["created"] is False
    assert again["backup_id"] == first["backup_id"]
    assert again["digest"] == first["digest"]
    assert connection.execute("SELECT COUNT(*) FROM dns_zone_backups").fetchone()[0] == 1

    # One changed record produces a different backup id and becomes the latest for the zone.
    changed_records = [
        {"type": "A", "name": "@", "value": "192.0.2.11"},
        {"type": "TXT", "name": "@", "value": "v=spf1 -all"},
        {"type": "MX", "name": "@", "value": "10 mail.example.com."},
    ]
    second = dns_gate.backup_zone(
        connection, zone="example.com", records=changed_records, at=T1
    )
    assert second["created"] is True
    assert second["backup_id"] != first["backup_id"]
    assert second["digest"] != first["digest"]
    assert dns_gate.latest_backup(connection, "EXAMPLE.com")["backup_id"] == second["backup_id"]
    assert [b["backup_id"] for b in dns_gate.list_backups(connection, zone="example.com")] == [
        first["backup_id"],
        second["backup_id"],
    ]
    other = dns_gate.backup_zone(
        connection,
        zone="other.example",
        records=[{"type": "A", "name": "www", "value": "192.0.2.40"}],
        at=T1,
    )
    assert [b["backup_id"] for b in dns_gate.list_backups(connection, zone="example.com")] == [
        first["backup_id"],
        second["backup_id"],
    ]
    assert len(dns_gate.list_backups(connection)) == 3
    assert dns_gate.latest_backup(connection, "other.example")["backup_id"] == other["backup_id"]
    assert dns_gate.latest_backup(connection, "missing.example") is None
    assert _audit_actions(connection) == [
        "dns.backup.taken",
        "dns.backup.taken",
        "dns.backup.taken",
    ]


def test_approval_needs_the_owner_a_reference_and_a_matching_zone_backup() -> None:
    connection = _conn()
    change = dns_gate.request_change(
        connection,
        zone="example.com",
        record_type="A",
        record_name="@",
        current_value="192.0.2.10",
        proposed_value="192.0.2.20",
        at=NOW,
    )
    request_id = change["request_id"]

    with pytest.raises(dns_gate.DnsGateError, match="no DNS change request with id"):
        dns_gate.approve_change(connection, "dnsreq_missing", approval_ref="REF", at=T1)
    with pytest.raises(dns_gate.DnsGateError, match="only the owner can approve"):
        dns_gate.approve_change(
            connection, request_id, approved_by="editor", approval_ref="REF", at=T1
        )
    with pytest.raises(dns_gate.DnsGateError, match="non-empty approval_ref"):
        dns_gate.approve_change(
            connection, request_id, approved_by="owner", approval_ref="   ", at=T1
        )
    # No backup exists yet: the change stays blocked and the refusal says why.
    with pytest.raises(dns_gate.DnsGateError, match="no DNS zone backup exists for example.com"):
        dns_gate.approve_change(
            connection, request_id, approved_by="owner", approval_ref="OWNER-DNS-1", at=T1
        )
    blocked = dns_gate.get_change(connection, request_id)
    assert blocked["status"] == "blocked_no_backup"
    assert blocked["approval_ref"] == "" and blocked["approved_by"] == ""
    assert blocked["updated_at"] == T1
    assert "dns.change.approved" not in _audit_actions(connection)

    with pytest.raises(dns_gate.DnsGateError, match="no zone backup with id"):
        dns_gate.approve_change(
            connection,
            request_id,
            approved_by="owner",
            approval_ref="OWNER-DNS-1",
            backup_id="dnsbak_missing",
            at=T1,
        )
    other_backup = dns_gate.backup_zone(
        connection,
        zone="other.example",
        records=[{"type": "A", "name": "@", "value": "192.0.2.40"}],
        at=T1,
    )
    with pytest.raises(dns_gate.DnsGateError, match="different zone"):
        dns_gate.approve_change(
            connection,
            request_id,
            approved_by="owner",
            approval_ref="OWNER-DNS-1",
            backup_id=other_backup["backup_id"],
            at=T1,
        )
    assert dns_gate.get_change(connection, request_id)["status"] == "blocked_no_backup"

    backup = dns_gate.backup_zone(
        connection,
        zone="example.com",
        records=[{"type": "A", "name": "@", "value": "192.0.2.10"}],
        at=T1,
    )
    approved = dns_gate.approve_change(
        connection, request_id, approved_by="owner", approval_ref="OWNER-DNS-1", at=T2
    )
    assert approved["status"] == "approved"
    assert approved["backup_id"] == backup["backup_id"]
    assert approved["approval_ref"] == "OWNER-DNS-1"
    assert approved["approved_by"] == "owner"
    assert approved["approved_at"] == T2 and approved["updated_at"] == T2
    assessment = dns_gate.assess_request(connection, request_id)
    assert assessment["ready_to_apply"] is True
    assert assessment["blockers"] == []
    assert assessment["latest_backup_id"] == backup["backup_id"]
    assert assessment["mail_record"] is False
    audit = connection.execute(
        "SELECT action, actor, entity_id FROM audit_logs"
        " WHERE entity_type = 'dns_change_request' ORDER BY seq"
    ).fetchall()
    assert [tuple(row) for row in audit] == [
        ("dns.change.requested", "owner", request_id),
        ("dns.change.approved", "owner", request_id),
    ]
    approved_detail = json.loads(
        connection.execute(
            "SELECT detail_json FROM audit_logs WHERE action = 'dns.change.approved'"
        ).fetchone()[0]
    )
    assert approved_detail == {
        "zone": "example.com",
        "approval_ref": "OWNER-DNS-1",
        "backup_id": backup["backup_id"],
    }


def test_apply_cancel_and_listing_follow_the_gate_states() -> None:
    connection = _conn()
    first = dns_gate.request_change(
        connection,
        zone="example.com",
        record_type="CNAME",
        record_name="www",
        current_value="old.example.com",
        proposed_value="new.example.com",
        at=NOW,
    )
    second = dns_gate.request_change(
        connection,
        zone="example.com",
        record_type="TXT",
        record_name="@",
        proposed_value="verification=abc123",
        at=T1,
    )
    # Identical request re-submitted with the same timestamp is the same row, not a duplicate.
    repeat = dns_gate.request_change(
        connection,
        zone="example.com",
        record_type="CNAME",
        record_name="www",
        current_value="old.example.com",
        proposed_value="new.example.com",
        at=NOW,
    )
    assert repeat["request_id"] == first["request_id"]
    assert connection.execute("SELECT COUNT(*) FROM dns_change_requests").fetchone()[0] == 2

    for request_id in (first["request_id"], second["request_id"]):
        with pytest.raises(dns_gate.DnsGateError, match="only an approved change"):
            dns_gate.record_applied(connection, request_id, at=T2)
    with pytest.raises(dns_gate.DnsGateError, match="no DNS change request with id"):
        dns_gate.record_applied(connection, "dnsreq_missing", at=T2)

    dns_gate.backup_zone(
        connection,
        zone="example.com",
        records=[{"type": "CNAME", "name": "www", "value": "old.example.com"}],
        at=T1,
    )
    dns_gate.approve_change(
        connection, first["request_id"], approval_ref="OWNER-DNS-2", at=T2
    )
    applied = dns_gate.record_applied(
        connection, first["request_id"], detail="updated in the registrar panel", at=T3
    )
    assert applied["status"] == "applied"
    assert applied["applied_at"] == T3 and applied["updated_at"] == T3
    assert applied["apply_detail"] == "updated in the registrar panel"
    with pytest.raises(dns_gate.DnsGateError, match="an applied change cannot be cancelled"):
        dns_gate.cancel_change(connection, first["request_id"], at=T3)
    with pytest.raises(dns_gate.DnsGateError, match="already 'applied'"):
        dns_gate.approve_change(
            connection, first["request_id"], approval_ref="OWNER-DNS-3", at=T3
        )
    assessment = dns_gate.assess_request(connection, first["request_id"])
    assert assessment["status"] == "applied"
    assert assessment["ready_to_apply"] is False
    assert assessment["blockers"] == []

    cancelled = dns_gate.cancel_change(
        connection, second["request_id"], actor="owner", reason="no longer needed", at=T2
    )
    assert cancelled["status"] == "cancelled" and cancelled["updated_at"] == T2
    assessment = dns_gate.assess_request(connection, second["request_id"])
    assert assessment["status"] == "cancelled"
    assert assessment["ready_to_apply"] is False
    assert assessment["blockers"] == []
    with pytest.raises(dns_gate.DnsGateError, match="already 'cancelled'"):
        dns_gate.approve_change(
            connection, second["request_id"], approval_ref="OWNER-DNS-4", at=T3
        )
    with pytest.raises(dns_gate.DnsGateError, match="change is 'cancelled'"):
        dns_gate.record_applied(connection, second["request_id"], at=T3)
    with pytest.raises(dns_gate.DnsGateError, match="no DNS change request with id"):
        dns_gate.cancel_change(connection, "dnsreq_missing", at=T3)

    assert [row["request_id"] for row in dns_gate.list_changes(connection)] == [
        first["request_id"],
        second["request_id"],
    ]
    assert [row["request_id"] for row in dns_gate.list_changes(connection, status="applied")] == [
        first["request_id"]
    ]
    assert [row["request_id"] for row in dns_gate.list_changes(connection, status="approved")] == []
    assert [row["request_id"] for row in dns_gate.list_changes(connection, status="cancelled")] == [
        second["request_id"]
    ]
    actions = connection.execute(
        "SELECT action, entity_id FROM audit_logs WHERE entity_type = 'dns_change_request'"
        " ORDER BY seq"
    ).fetchall()
    assert [tuple(row) for row in actions] == [
        ("dns.change.requested", first["request_id"]),
        ("dns.change.requested", second["request_id"]),
        ("dns.change.approved", first["request_id"]),
        ("dns.change.applied", first["request_id"]),
        ("dns.change.cancelled", second["request_id"]),
    ]
    cancelled_detail = json.loads(
        connection.execute(
            "SELECT detail_json FROM audit_logs WHERE action = 'dns.change.cancelled'"
        ).fetchone()[0]
    )
    assert cancelled_detail == {"reason": "no longer needed"}
    applied_detail = json.loads(
        connection.execute(
            "SELECT detail_json FROM audit_logs WHERE action = 'dns.change.applied'"
        ).fetchone()[0]
    )
    assert applied_detail == {
        "zone": "example.com",
        "approval_ref": "OWNER-DNS-2",
        "note": "updated in the registrar panel",
    }


def test_explicit_backup_selection_and_mail_records_are_flagged_for_owner_approval() -> None:
    connection = _conn()
    first_backup = dns_gate.backup_zone(
        connection,
        zone="example.com",
        records=[{"type": "MX", "name": "@", "value": "10 mail1.example.com."}],
        at=NOW,
    )
    second_backup = dns_gate.backup_zone(
        connection,
        zone="example.com",
        records=[{"type": "MX", "name": "@", "value": "10 mail2.example.com."}],
        at=T1,
    )
    assert first_backup["backup_id"] != second_backup["backup_id"]

    mail_types = {"MX": "mail.example.com.", "SPF": "v=spf1 include:_spf.example.com ~all"}
    mail_types.update({"DKIM": "v=DKIM1; k=rsa; p=MIIBIjANBg", "DMARC": "v=DMARC1; p=quarantine"})
    assert dns_gate.MAIL_RECORD_TYPES == ("MX", "SPF", "DKIM", "DMARC")
    assert set(dns_gate.MAIL_RECORD_TYPES) <= set(dns_gate.RECORD_TYPES)
    assert dns_gate.STATUSES == (
        "blocked_no_backup",
        "blocked_no_approval",
        "approved",
        "applied",
        "cancelled",
    )
    assert issubclass(dns_gate.DnsGateError, ValueError)
    assert issubclass(newsletter.NewsletterError, ValueError)

    # Every mail record type needs the same gate as any other DNS change.
    mail_ids: dict[str, str] = {}
    for index, (kind, value) in enumerate(sorted(mail_types.items())):
        row = dns_gate.request_change(
            connection,
            zone="example.com",
            record_type=kind.lower(),
            record_name="@" if kind != "DKIM" else "selector._domainkey",
            proposed_value=value,
            reason="mail authentication",
            at=T2,
        )
        assert row["record_type"] == kind
        assert row["status"] == "blocked_no_backup"
        assessment = dns_gate.assess_request(connection, row["request_id"])
        assert assessment["mail_record"] is True
        assert assessment["ready_to_apply"] is False
        mail_ids[kind] = row["request_id"]
    non_mail = dns_gate.request_change(
        connection,
        zone="example.com",
        record_type="A",
        record_name="www",
        proposed_value="192.0.2.50",
        at=T2,
    )
    assert dns_gate.assess_request(connection, non_mail["request_id"])["mail_record"] is False
    for kind in ("AAAA", "CNAME", "TXT", "NS", "CAA", "SRV"):
        probe = dns_gate.request_change(
            connection,
            zone="example.com",
            record_type=kind,
            record_name=f"probe-{kind.lower()}",
            proposed_value="value",
            at=T2,
        )
        assert probe["record_type"] == kind
        assert dns_gate.assess_request(connection, probe["request_id"])["mail_record"] is False

    # An MX change is still refused without a backup when pointed at a fresh zone.
    fresh_zone_request = dns_gate.request_change(
        connection,
        zone="fresh.example",
        record_type="MX",
        record_name="@",
        proposed_value="10 mail.fresh.example.",
        at=T2,
    )
    with pytest.raises(dns_gate.DnsGateError, match="no DNS zone backup exists for fresh.example"):
        dns_gate.approve_change(
            connection, fresh_zone_request["request_id"], approval_ref="OWNER-MX-0", at=T3
        )

    # Approving the DMARC change against the explicitly chosen (older) backup records that id.
    dmarc_approved = dns_gate.approve_change(
        connection,
        mail_ids["DMARC"],
        approved_by="owner",
        approval_ref="OWNER-MAIL-DMARC",
        backup_id=first_backup["backup_id"],
        at=T3,
    )
    assert dmarc_approved["status"] == "approved"
    assert dmarc_approved["backup_id"] == first_backup["backup_id"]
    assert dmarc_approved["approval_ref"] == "OWNER-MAIL-DMARC"
    assert dns_gate.assess_request(connection, mail_ids["DMARC"])["ready_to_apply"] is True

    # Approving without a backup_id records the latest backup for the zone.
    mx_approved = dns_gate.approve_change(
        connection, mail_ids["MX"], approved_by="owner", approval_ref="OWNER-MAIL-MX", at=T3
    )
    assert mx_approved["status"] == "approved"
    assert mx_approved["backup_id"] == second_backup["backup_id"]
    assert dns_gate.assess_request(connection, mail_ids["MX"])["latest_backup_id"] == (
        second_backup["backup_id"]
    )

    # The non-mail A record goes through the same approval step.
    with pytest.raises(dns_gate.DnsGateError, match="non-empty approval_ref"):
        dns_gate.approve_change(
            connection, non_mail["request_id"], approved_by="owner", approval_ref="", at=T3
        )
    a_approved = dns_gate.approve_change(
        connection, non_mail["request_id"], approved_by="owner", approval_ref="OWNER-A-1", at=T3
    )
    assert a_approved["status"] == "approved"
    assert a_approved["backup_id"] == second_backup["backup_id"]
    assert _audit_actions(connection).count("dns.change.approved") == 3
