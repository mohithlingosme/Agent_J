"""Newsletter consent, double opt-in, unsubscribe and deletion (spec §12.3, FR-048).

The newsletter stores the consent record, not a mail provider. Subscribing creates a
``pending`` subscriber and a single-use confirmation token; only
:func:`confirm_subscription` with that token moves the subscriber to ``confirmed``
(double opt-in). No email is sent by this module — there is no mail provider connected —
so the caller is told plainly that the token must be delivered through a channel the
owner trusts.

Unsubscribing (by token or email) moves the subscriber to ``unsubscribed``. Deletion
keeps a tombstone row (status ``deleted``, deleted_at recorded) and removes the email
address from the row, so the consent and event history remains as evidence without
retaining the personal identifier. Every state change appends a ``newsletter_events``
row; tokens are stored only as sha256 hashes.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3
from typing import Any

from lexbrief.storage.migrations import deterministic_id
from lexbrief.studio import audit
from lexbrief.sysinfo import utc_now

__all__ = [
    "NewsletterError",
    "STATUSES",
    "EVENTS",
    "normalize_email",
    "subscribe",
    "mark_confirmation_sent",
    "confirm_subscription",
    "unsubscribe_by_token",
    "unsubscribe_by_email",
    "delete_subscriber",
    "delete_by_email",
    "is_opted_in",
    "subscriber_status",
    "list_subscribers",
    "subscriber_events",
    "newsletter_counts",
]

STATUSES: tuple[str, ...] = ("pending", "confirmed", "unsubscribed", "deleted")

EVENTS: tuple[str, ...] = (
    "consent",
    "opt_in_sent",
    "confirmed",
    "confirm_refused",
    "unsubscribed",
    "deleted",
)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

DELIVERY_NOTE = (
    "no mail provider is connected: the confirmation token is returned once to the caller"
    " and must be delivered by the owner through a trusted channel"
)


class NewsletterError(ValueError):
    """A newsletter request that cannot be carried out as asked."""


def normalize_email(email: object) -> str:
    text = str(email or "").strip().lower()
    if len(text) > 254 or not _EMAIL_RE.match(text):
        raise NewsletterError(f"invalid email address: {email!r}")
    return text


def _hash_token(token: object) -> str:
    return hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()


def _new_token() -> str:
    return secrets.token_urlsafe(24)


def _rows(cursor: sqlite3.Cursor) -> list[dict[str, Any]]:
    columns = [str(col[0]) for col in (cursor.description or [])]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def _row(conn: sqlite3.Connection, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
    rows = _rows(conn.execute(sql, params))
    return rows[0] if rows else None


def _event(
    conn: sqlite3.Connection,
    subscriber_id: str,
    event: str,
    *,
    at: str,
    detail: dict[str, Any] | None = None,
) -> None:
    import json

    conn.execute(
        "INSERT INTO newsletter_events (subscriber_id, event, detail_json, created_at)"
        " VALUES (?, ?, ?, ?)",
        (subscriber_id, event, json.dumps(detail or {}, sort_keys=True), at),
    )


def _public(row: dict[str, Any]) -> dict[str, Any]:
    """A subscriber row without the token hash."""
    return {key: value for key, value in row.items() if key != "token_hash"}


def subscribe(
    conn: sqlite3.Connection,
    email: str,
    *,
    consent_source: str = "",
    consent_text_version: str = "",
    actor: str = "visitor",
    at: str = "",
) -> dict[str, Any]:
    """Record a consent request and return a single-use double opt-in token.

    A confirmed address is never duplicated: subscribing again returns the existing
    confirmed state without a new token. An unsubscribed or deleted address can consent
    again and starts a fresh ``pending`` state.
    """
    address = normalize_email(email)
    stamp = at or utc_now()
    source = str(consent_source or "").strip()
    version = str(consent_text_version or "").strip()
    row = _row(conn, "SELECT * FROM newsletter_subscribers WHERE email_norm = ?", (address,))

    if row is not None and row["status"] == "confirmed":
        return {
            "subscriber_id": row["subscriber_id"],
            "status": "confirmed",
            "created": False,
            "confirmation_required": False,
            "confirmation_token": "",
            "confirmation_delivered": False,
            "detail": "address is already confirmed; nothing changed",
        }

    token = _new_token()
    token_hash = _hash_token(token)
    created = row is None
    if row is None:
        count = int(conn.execute("SELECT COUNT(*) FROM newsletter_subscribers").fetchone()[0])
        subscriber_id = deterministic_id("sub", address, stamp, str(count))
        conn.execute(
            """
            INSERT INTO newsletter_subscribers (
                subscriber_id, email, email_norm, status, consent_source,
                consent_text_version, consent_at, token_hash, created_at, updated_at
            ) VALUES (?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?)
            """,
            (subscriber_id, address, address, source, version, stamp, token_hash, stamp, stamp),
        )
        detail: dict[str, Any] = {"source": source, "text_version": version}
    else:
        subscriber_id = str(row["subscriber_id"])
        reconsent = row["status"] in ("unsubscribed", "deleted")
        conn.execute(
            """
            UPDATE newsletter_subscribers
               SET email = ?, email_norm = ?, status = 'pending',
                   consent_source = ?, consent_text_version = ?, consent_at = ?,
                   token_hash = ?, confirmed_at = '', unsubscribed_at = '',
                   deleted_at = '', updated_at = ?
             WHERE subscriber_id = ?
            """,
            (address, address, source, version, stamp, token_hash, stamp, subscriber_id),
        )
        detail = {"source": source, "text_version": version, "reconsent": reconsent}
    _event(conn, subscriber_id, "consent", at=stamp, detail=detail)
    audit.record(
        conn,
        "newsletter.subscriber.created" if created else "newsletter.subscriber.reconsented",
        actor=actor,
        entity_type="newsletter_subscriber",
        entity_id=subscriber_id,
        detail={"consent_source": source, "consent_text_version": version},
        created_at=stamp,
    )
    conn.commit()
    return {
        "subscriber_id": subscriber_id,
        "status": "pending",
        "created": created,
        "confirmation_required": True,
        "confirmation_token": token,
        "confirmation_delivered": False,
        "delivery_note": DELIVERY_NOTE,
    }


def mark_confirmation_sent(
    conn: sqlite3.Connection, subscriber_id: str, *, actor: str = "system", at: str = ""
) -> dict[str, Any]:
    """Record that the confirmation email actually left the building (only after a send)."""
    row = _row(
        conn, "SELECT * FROM newsletter_subscribers WHERE subscriber_id = ?", (subscriber_id,)
    )
    if row is None:
        raise NewsletterError(f"no subscriber with id {subscriber_id!r}")
    if row["status"] != "pending":
        raise NewsletterError(f"subscriber is {row['status']!r}, not pending")
    stamp = at or utc_now()
    _event(conn, subscriber_id, "opt_in_sent", at=stamp, detail={"actor": actor})
    conn.commit()
    return {"subscriber_id": subscriber_id, "status": "pending", "opt_in_sent_at": stamp}


def confirm_subscription(conn: sqlite3.Connection, token: str, *, at: str = "") -> dict[str, Any]:
    """Double opt-in: confirm a pending subscriber with their single-use token.

    A token that belongs to a subscriber in any other state is refused and recorded as a
    ``confirm_refused`` event. A confirmed subscriber receives a fresh unsubscribe token.
    """
    token_hash = _hash_token(token)
    if not str(token or "").strip():
        raise NewsletterError("a confirmation token is required")
    stamp = at or utc_now()
    row = _row(
        conn,
        "SELECT * FROM newsletter_subscribers WHERE token_hash = ? AND token_hash <> ''",
        (token_hash,),
    )
    if row is None:
        raise NewsletterError("invalid or expired confirmation token")
    if row["status"] != "pending":
        _event(
            conn,
            str(row["subscriber_id"]),
            "confirm_refused",
            at=stamp,
            detail={"status": row["status"]},
        )
        conn.commit()
        raise NewsletterError(
            f"confirmation refused: subscriber is {row['status']!r}, not pending"
        )
    unsubscribe_token = _new_token()
    conn.execute(
        """
        UPDATE newsletter_subscribers
           SET status = 'confirmed', confirmed_at = ?, token_hash = ?, updated_at = ?
         WHERE subscriber_id = ?
        """,
        (stamp, _hash_token(unsubscribe_token), stamp, row["subscriber_id"]),
    )
    _event(conn, str(row["subscriber_id"]), "confirmed", at=stamp, detail={})
    audit.record(
        conn,
        "newsletter.subscriber.confirmed",
        actor="visitor",
        entity_type="newsletter_subscriber",
        entity_id=str(row["subscriber_id"]),
        detail={},
        created_at=stamp,
    )
    conn.commit()
    return {
        "subscriber_id": str(row["subscriber_id"]),
        "status": "confirmed",
        "email": str(row["email"]),
        "confirmed_at": stamp,
        "unsubscribe_token": unsubscribe_token,
    }


def _unsubscribe_row(
    conn: sqlite3.Connection, row: dict[str, Any], *, via: str, at: str
) -> dict[str, Any]:
    subscriber_id = str(row["subscriber_id"])
    if row["status"] == "unsubscribed":
        return {"subscriber_id": subscriber_id, "status": "unsubscribed", "changed": False}
    if row["status"] == "deleted":
        raise NewsletterError("this subscriber was deleted; nothing to unsubscribe")
    previous = row["status"]
    conn.execute(
        """
        UPDATE newsletter_subscribers
           SET status = 'unsubscribed', unsubscribed_at = ?, token_hash = '', updated_at = ?
         WHERE subscriber_id = ?
        """,
        (at, at, subscriber_id),
    )
    _event(
        conn,
        subscriber_id,
        "unsubscribed",
        at=at,
        detail={"via": via, "previous_status": previous},
    )
    audit.record(
        conn,
        "newsletter.subscriber.unsubscribed",
        actor="visitor",
        entity_type="newsletter_subscriber",
        entity_id=subscriber_id,
        detail={"via": via},
        created_at=at,
    )
    conn.commit()
    return {"subscriber_id": subscriber_id, "status": "unsubscribed", "changed": True}


def unsubscribe_by_token(conn: sqlite3.Connection, token: str, *, at: str = "") -> dict[str, Any]:
    """Unsubscribe with the token issued at confirmation (no email needed)."""
    token_hash = _hash_token(token)
    if not str(token or "").strip():
        raise NewsletterError("an unsubscribe token is required")
    stamp = at or utc_now()
    row = _row(
        conn,
        "SELECT * FROM newsletter_subscribers WHERE token_hash = ? AND token_hash <> ''",
        (token_hash,),
    )
    if row is None:
        raise NewsletterError("invalid or expired unsubscribe token")
    return _unsubscribe_row(conn, row, via="token", at=stamp)


def unsubscribe_by_email(conn: sqlite3.Connection, email: str, *, at: str = "") -> dict[str, Any]:
    """Unsubscribe by address (for an owner-handled request)."""
    address = normalize_email(email)
    stamp = at or utc_now()
    row = _row(conn, "SELECT * FROM newsletter_subscribers WHERE email_norm = ?", (address,))
    if row is None:
        raise NewsletterError("no subscriber with that email")
    return _unsubscribe_row(conn, row, via="email", at=stamp)


def delete_subscriber(
    conn: sqlite3.Connection, subscriber_id: str, *, actor: str = "owner", at: str = ""
) -> dict[str, Any]:
    """Delete a subscriber: tombstone kept, email address and token removed, event appended."""
    row = _row(
        conn, "SELECT * FROM newsletter_subscribers WHERE subscriber_id = ?", (subscriber_id,)
    )
    if row is None:
        raise NewsletterError(f"no subscriber with id {subscriber_id!r}")
    if row["status"] == "deleted":
        return {"subscriber_id": subscriber_id, "status": "deleted", "email_removed": True}
    stamp = at or utc_now()
    previous = row["status"]
    conn.execute(
        """
        UPDATE newsletter_subscribers
           SET status = 'deleted', deleted_at = ?, email = '', email_norm = NULL,
               token_hash = '', consent_source = '', updated_at = ?
         WHERE subscriber_id = ?
        """,
        (stamp, stamp, subscriber_id),
    )
    _event(conn, subscriber_id, "deleted", at=stamp, detail={"previous_status": previous})
    audit.record(
        conn,
        "newsletter.subscriber.deleted",
        actor=actor,
        entity_type="newsletter_subscriber",
        entity_id=subscriber_id,
        detail={"previous_status": previous},
        created_at=stamp,
    )
    conn.commit()
    return {"subscriber_id": subscriber_id, "status": "deleted", "email_removed": True}


def delete_by_email(
    conn: sqlite3.Connection, email: str, *, actor: str = "owner", at: str = ""
) -> dict[str, Any]:
    address = normalize_email(email)
    row = _row(conn, "SELECT * FROM newsletter_subscribers WHERE email_norm = ?", (address,))
    if row is None:
        # A deleted address has no email_norm any more: report that too rather than fail mysteriously.
        raise NewsletterError("no subscriber with that email")
    return delete_subscriber(conn, str(row["subscriber_id"]), actor=actor, at=at)


def is_opted_in(conn: sqlite3.Connection, email: str) -> bool:
    try:
        address = normalize_email(email)
    except NewsletterError:
        return False
    row = _row(
        conn,
        "SELECT status FROM newsletter_subscribers WHERE email_norm = ?",
        (address,),
    )
    return bool(row is not None and row["status"] == "confirmed")


def subscriber_status(conn: sqlite3.Connection, email: str) -> dict[str, Any] | None:
    address = normalize_email(email)
    row = _row(conn, "SELECT * FROM newsletter_subscribers WHERE email_norm = ?", (address,))
    return _public(row) if row is not None else None


def list_subscribers(conn: sqlite3.Connection, *, status: str = "") -> list[dict[str, Any]]:
    sql = "SELECT * FROM newsletter_subscribers"
    params: list[Any] = []
    if status:
        sql += " WHERE status = ?"
        params.append(status)
    sql += " ORDER BY created_at ASC, subscriber_id ASC"
    return [_public(row) for row in _rows(conn.execute(sql, tuple(params)))]


def subscriber_events(conn: sqlite3.Connection, subscriber_id: str) -> list[dict[str, Any]]:
    rows = _rows(
        conn.execute(
            "SELECT event_id, subscriber_id, event, detail_json, created_at"
            " FROM newsletter_events WHERE subscriber_id = ? ORDER BY event_id ASC",
            (subscriber_id,),
        )
    )
    import json

    for row in rows:
        try:
            row["detail"] = json.loads(str(row.pop("detail_json") or "{}"))
        except ValueError:
            row["detail"] = {}
    return rows


def newsletter_counts(conn: sqlite3.Connection) -> dict[str, int]:
    counts = {status: 0 for status in STATUSES}
    for row in conn.execute(
        "SELECT status, COUNT(*) FROM newsletter_subscribers GROUP BY status"
    ).fetchall():
        key = str(row[0])
        if key in counts:
            counts[key] = int(row[1])
    return counts
