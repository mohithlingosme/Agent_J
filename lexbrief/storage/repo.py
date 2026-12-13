"""Repository helpers around the LexBrief SQLite schema.

The repository is deliberately thin: SQL lives here, policy lives in the
processing and AI stages. Connections use autocommit mode so a long single-threaded
run never holds a write transaction open while the CPU model is generating.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from lexbrief.content.sync import retire_item, sync_brief
from lexbrief.storage.schema import initialize_schema

REVIEW_STATUSES = ("draft", "reviewed", "approved")
PUBLISH_STATUSES = ("pending", "published")

#: How many recent content-sync outcomes a repository keeps in memory. Enough for the
#: orchestrator to report on, small enough that a long run cannot grow it without bound.
CONTENT_SYNC_HISTORY = 20


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path: Path | str, *, shared: bool = False) -> sqlite3.Connection:
    """Open (and initialise) the database. The parent directory is created here.

    ``shared=True`` is for a connection that outlives one thread, such as the
    panel's persistent job store. SQLite's default would raise when a worker
    thread touches it; the panel serialises its own writes instead.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(
        str(target),
        timeout=30.0,
        isolation_level=None,
        check_same_thread=not shared,
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    if str(target) != ":memory:":
        connection.execute("PRAGMA journal_mode = WAL")
    initialize_schema(connection)
    return connection


@contextmanager
def session(path: Path | str) -> Iterator[sqlite3.Connection]:
    connection = connect(path)
    try:
        yield connection
    finally:
        connection.close()


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


class Repository:
    """The only place that reads or writes pipeline tables."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.conn = connection
        self.content_sync: list[dict[str, Any]] = []

    # -- content mirror ----------------------------------------------------

    def _sync_content(
        self, brief_id: str, *, actor: str = "pipeline", reason: str = ""
    ) -> dict[str, Any]:
        """Mirror a brief into its content item, and never let the mirror break the brief.

        Every caller of this has already committed the brief row. From that point a content
        failure can only leave the editorial record one write stale, which
        ``scripts\\content.py backfill`` repairs; a brief that failed to save because a newer
        table misbehaved cannot be recovered by anyone. So the exception is caught, recorded
        where the caller can see it, and not raised — deliberately a broad catch, because the
        thing being protected against is precisely an unexpected one.

        The outcome lands in :attr:`content_sync` so a run can report ``sync problems``
        instead of the mirror failing invisibly.
        """
        try:
            report = sync_brief(self.conn, brief_id, actor=actor, reason=reason)
        except Exception as exc:  # noqa: BLE001 - a stale mirror beats a lost brief
            report = {
                "brief_id": brief_id,
                "found": False,
                "error": f"{type(exc).__name__}: {exc}",
                "note": f"sync failed: {type(exc).__name__}: {exc}",
            }
        self.content_sync.append(report)
        del self.content_sync[:-CONTENT_SYNC_HISTORY]
        return report

    # -- articles ---------------------------------------------------------

    def find_existing(
        self, *, url: str | None = None, content_hash: str | None = None
    ) -> dict[str, Any] | None:
        clauses: list[str] = []
        params: list[str] = []
        if url:
            clauses.append("url = ?")
            params.append(url)
        if content_hash:
            clauses.append("content_hash = ?")
            params.append(content_hash)
        if not clauses:
            return None
        row = self.conn.execute(
            f"SELECT article_id, url, content_hash FROM articles WHERE {' OR '.join(clauses)} LIMIT 1",
            params,
        ).fetchone()
        return _row_to_dict(row)

    def insert_article(self, record: dict[str, Any]) -> bool:
        cursor = self.conn.execute(
            """
            INSERT OR IGNORE INTO articles (
                article_id, source, domain, url, canonical_url, title, author,
                published_at, summary, cleaned_text, content_hash, content_chars,
                fetched_at, ingested_at, raw_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record["article_id"],
                record["source"],
                record["domain"],
                record["url"],
                record.get("canonical_url") or record["url"],
                record["title"],
                record.get("author") or "",
                record.get("published_at") or None,
                record.get("summary") or "",
                record["cleaned_text"],
                record["content_hash"],
                int(record.get("content_chars") or len(record["cleaned_text"])),
                record.get("fetched_at") or "",
                record["ingested_at"],
                record.get("raw_json") or "{}",
            ),
        )
        return cursor.rowcount == 1

    def article_count(self) -> int:
        return int(self.conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0])

    def unclustered_articles(self) -> list[dict[str, Any]]:
        """Articles that were ingested but never attached to an event.

        Clustering them again makes a crashed or interrupted run recoverable
        without re-reading the raw corpus.
        """
        rows = self.conn.execute(
            """
            SELECT a.* FROM articles a
            LEFT JOIN event_sources es ON es.article_id = a.article_id
            WHERE es.article_id IS NULL
            ORDER BY COALESCE(a.published_at, '') ASC, a.article_id
            """
        ).fetchall()
        return [dict(row) for row in rows]

    # -- events -----------------------------------------------------------

    def event_candidates(self) -> list[dict[str, Any]]:
        """Every event with the titles and dates of its member articles."""
        rows = self.conn.execute(
            """
            SELECT e.event_id, e.domain, e.event_date, e.title AS event_title,
                   a.article_id, a.title AS article_title, a.published_at
            FROM events e
            LEFT JOIN event_sources es ON es.event_id = e.event_id
            LEFT JOIN articles a ON a.article_id = es.article_id
            ORDER BY e.created_at, e.event_id
            """
        ).fetchall()
        grouped: dict[str, dict[str, Any]] = {}
        for row in rows:
            entry = grouped.get(row["event_id"])
            if entry is None:
                entry = {
                    "event_id": row["event_id"],
                    "domain": row["domain"],
                    "event_date": row["event_date"],
                    "event_title": row["event_title"],
                    "titles": [],
                    "dates": [],
                }
                grouped[row["event_id"]] = entry
            if row["article_title"]:
                entry["titles"].append(row["article_title"])
            if row["published_at"]:
                entry["dates"].append(row["published_at"])
        return list(grouped.values())

    def create_event(
        self,
        *,
        event_id: str,
        domain: str,
        title: str,
        event_date: str | None,
        now: str,
    ) -> None:
        self.conn.execute(
            """
            INSERT OR IGNORE INTO events
                (event_id, domain, title, event_date, article_count, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, 0, 'pending', ?, ?)
            """,
            (event_id, domain, title, event_date, now, now),
        )

    def attach_article(
        self,
        *,
        event_id: str,
        article: dict[str, Any],
        similarity: float,
        now: str,
    ) -> bool:
        cursor = self.conn.execute(
            """
            INSERT OR IGNORE INTO event_sources
                (event_id, article_id, url, source, title, similarity, added_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                article["article_id"],
                article["url"],
                article["source"],
                article["title"],
                float(similarity),
                now,
            ),
        )
        if cursor.rowcount == 1:
            self.conn.execute(
                """
                UPDATE events
                SET article_count = (
                        SELECT COUNT(*) FROM event_sources WHERE event_id = ?
                    ),
                    event_date = CASE
                        WHEN ? = '' THEN event_date
                        WHEN event_date IS NULL OR event_date < ? THEN ?
                        ELSE event_date
                    END,
                    updated_at = ?
                WHERE event_id = ?
                """,
                (
                    event_id,
                    article.get("published_at") or "",
                    article.get("published_at") or "",
                    article.get("published_at") or "",
                    now,
                    event_id,
                ),
            )
        return cursor.rowcount == 1

    def get_event(self, event_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM events WHERE event_id = ?", (event_id,)
        ).fetchone()
        return _row_to_dict(row)

    def event_sources(self, event_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM event_sources WHERE event_id = ? ORDER BY added_at", (event_id,)
        ).fetchall()
        return [dict(row) for row in rows]

    def event_articles(self, event_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT a.* FROM articles a
            JOIN event_sources es ON es.article_id = a.article_id
            WHERE es.event_id = ?
            ORDER BY COALESCE(a.published_at, '') DESC, a.article_id
            """,
            (event_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def pending_events(self, limit: int) -> list[dict[str, Any]]:
        """Events with articles but no successful brief.

        Clusters with the most distinct publishers come first, then the largest
        clusters, then the newest event. This is what makes a cycle prefer a
        multi-source event while one is waiting.
        """
        rows = self.conn.execute(
            """
            SELECT e.*,
                   (SELECT COUNT(DISTINCT s.source)
                      FROM event_sources s
                     WHERE s.event_id = e.event_id) AS publisher_count
            FROM events e
            WHERE e.article_count > 0
              AND e.status <> 'rejected'
              AND NOT EXISTS (
                  SELECT 1 FROM briefs b
                  WHERE b.event_id = e.event_id AND b.status = 'ok'
              )
            ORDER BY publisher_count DESC, e.article_count DESC,
                     COALESCE(e.event_date, '') DESC, e.created_at ASC
            LIMIT ?
            """,
            (max(1, int(limit)),),
        ).fetchall()
        return [dict(row) for row in rows]

    def mark_event(self, event_id: str, status: str, *, now: str) -> None:
        self.conn.execute(
            "UPDATE events SET status = ?, updated_at = ? WHERE event_id = ?",
            (status, now, event_id),
        )

    def event_count(self) -> int:
        return int(self.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0])

    # -- briefs -----------------------------------------------------------

    def successful_brief(self, event_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM briefs WHERE event_id = ? AND status = 'ok'", (event_id,)
        ).fetchone()
        return _row_to_dict(row)

    def brief_for_event(self, event_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM briefs WHERE event_id = ?", (event_id,)
        ).fetchone()
        return _row_to_dict(row)

    def upsert_brief(self, brief: dict[str, Any]) -> bool:
        """Insert a brief, or replace a failed one. A successful brief is immutable."""
        cursor = self.conn.execute(
            """
            INSERT INTO briefs (
                brief_id, event_id, model, prompt_version, status, headline, lead,
                what_happened, body, why_it_matters, key_points_json, caveats_json,
                word_count, source_count, context_json, raw_output, error,
                publish_status, published_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', '', ?, ?)
            ON CONFLICT(event_id) DO UPDATE SET
                brief_id = excluded.brief_id,
                model = excluded.model,
                prompt_version = excluded.prompt_version,
                status = excluded.status,
                headline = excluded.headline,
                lead = excluded.lead,
                what_happened = excluded.what_happened,
                body = excluded.body,
                why_it_matters = excluded.why_it_matters,
                key_points_json = excluded.key_points_json,
                caveats_json = excluded.caveats_json,
                word_count = excluded.word_count,
                source_count = excluded.source_count,
                context_json = excluded.context_json,
                raw_output = excluded.raw_output,
                error = excluded.error,
                updated_at = excluded.updated_at
            WHERE briefs.status <> 'ok'
            """,
            (
                brief["brief_id"],
                brief["event_id"],
                brief["model"],
                brief["prompt_version"],
                brief["status"],
                brief.get("headline") or "",
                brief.get("lead") or "",
                brief.get("what_happened") or "",
                brief.get("body") or "",
                brief.get("why_it_matters") or "",
                json.dumps(brief.get("key_points") or [], ensure_ascii=False),
                json.dumps(brief.get("caveats") or [], ensure_ascii=False),
                int(brief.get("word_count") or 0),
                int(brief.get("source_count") or 0),
                json.dumps(brief.get("context") or {}, ensure_ascii=False),
                brief.get("raw_output") or "",
                brief.get("error") or "",
                brief["created_at"],
                brief["updated_at"],
            ),
        )
        if cursor.rowcount != 1:
            # Either nothing was written, or a successful brief refused to be replaced. Both
            # mean the brief row is unchanged, so there is nothing for the mirror to catch up
            # with — and appending a version here would be exactly the silent overwrite the
            # immutability rule exists to prevent.
            return False
        self._sync_content(
            str(brief["brief_id"]),
            actor="pipeline",
            reason="brief written by the pipeline",
        )
        return True

    def get_brief(self, brief_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM briefs WHERE brief_id = ?", (brief_id,)
        ).fetchone()
        return _row_to_dict(row)

    def resolve_brief(self, identifier: str) -> dict[str, Any] | None:
        """Find a brief by ``brief_id`` or by its one-to-one ``event_id``."""
        row = self.conn.execute(
            "SELECT * FROM briefs WHERE brief_id = ? OR event_id = ? LIMIT 1",
            (identifier, identifier),
        ).fetchone()
        return _row_to_dict(row)

    def set_review_status(
        self, identifier: str, status: str, *, now: str | None = None
    ) -> dict[str, Any] | None:
        """Move a successful brief between draft, reviewed and approved."""
        if status not in REVIEW_STATUSES:
            raise ValueError(f"unknown review status: {status}")
        row = self.resolve_brief(identifier)
        if row is None:
            return None
        if row["status"] != "ok":
            raise ValueError("only successful briefs can be reviewed")
        reviewed_at = (now or utc_now()) if status != "draft" else ""
        self.conn.execute(
            "UPDATE briefs SET review_status = ?, reviewed_at = ? WHERE brief_id = ?",
            (status, reviewed_at, row["brief_id"]),
        )
        self._sync_content(
            str(row["brief_id"]),
            actor="owner",
            reason=f"review set to {status}",
        )
        return self.get_brief(str(row["brief_id"]))

    def set_publish_status(
        self,
        identifier: str,
        status: str,
        *,
        now: str | None = None,
    ) -> dict[str, Any] | None:
        """Move a successful brief between ``pending`` and ``published``."""
        if status not in PUBLISH_STATUSES:
            raise ValueError(f"unknown publish status: {status}")
        row = self.resolve_brief(identifier)
        if row is None:
            return None
        if row["status"] != "ok":
            raise ValueError("only successful briefs can be published")
        published_at = (now or utc_now()) if status == "published" else ""
        self.conn.execute(
            "UPDATE briefs SET publish_status = ?, published_at = ? "
            "WHERE brief_id = ?",
            (status, published_at, row["brief_id"]),
        )
        self._sync_content(
            str(row["brief_id"]),
            actor="pipeline",
            reason=f"publish status set to {status}",
        )
        return self.get_brief(str(row["brief_id"]))

    def delete_brief(self, brief_id: str, *, reason: str = "") -> dict[str, Any] | None:
        """Permanently remove a brief row and return the row that was deleted.

        The content item survives on purpose. Deleting a brief is the owner's answer to
        "publish this?", not "did this ever exist?" — the item, its versions and its history
        are the only record left once the row is gone, and a rejection that erases its own
        trail cannot be audited. ``content_items.brief_id`` is declared
        ``ON DELETE SET NULL``, so the dangling reference clears itself and ``event_id`` keeps
        the item tied to the story it was written from.
        """
        row = self.get_brief(brief_id)
        if row is None:
            return None
        item = self.conn.execute(
            "SELECT item_id FROM content_items WHERE brief_id = ?", (brief_id,)
        ).fetchone()
        self.conn.execute("DELETE FROM briefs WHERE brief_id = ?", (brief_id,))
        if item is not None:
            try:
                outcome = retire_item(
                    self.conn,
                    str(item["item_id"]),
                    reason=reason or f"brief {brief_id} permanently deleted",
                )
            except Exception as exc:  # noqa: BLE001 - the deletion is already done
                outcome = {"item_id": str(item["item_id"]), "moved": False,
                           "note": f"retire failed: {type(exc).__name__}: {exc}"}
            self.content_sync.append(outcome)
            del self.content_sync[:-CONTENT_SYNC_HISTORY]
        return row

    def list_pending(self, limit: int = 100) -> list[dict[str, Any]]:
        return self.list_briefs(
            limit=limit, status="ok", publish_status="pending"
        )

    def list_published(
        self, *, limit: int = 100, since: str | None = None
    ) -> list[dict[str, Any]]:
        return self.list_briefs(
            limit=limit, status="ok", publish_status="published", since=since
        )

    def pending_publication_count(self) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) FROM briefs "
            "WHERE status = 'ok' AND publish_status = 'pending'"
        ).fetchone()
        return int(row[0])

    def brief_sources(self, event_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT a.article_id, a.source, a.title, a.url, a.published_at
            FROM articles a
            JOIN event_sources es ON es.article_id = a.article_id
            WHERE es.event_id = ?
            ORDER BY COALESCE(a.published_at, '') DESC, a.article_id
            """,
            (event_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def list_briefs(
        self,
        *,
        limit: int = 20,
        status: str | None = "ok",
        review_status: str | None = None,
        publish_status: str | None = None,
        since: str | None = None,
    ) -> list[dict[str, Any]]:
        query = """
            SELECT b.*, e.domain, e.event_date, e.article_count
            FROM briefs b JOIN events e ON e.event_id = b.event_id
        """
        clauses: list[str] = []
        params: list[Any] = []
        if status:
            clauses.append("b.status = ?")
            params.append(status)
        if review_status and review_status != "all":
            clauses.append("b.review_status = ?")
            params.append(review_status)
        if publish_status and publish_status != "all":
            clauses.append("b.publish_status = ?")
            params.append(publish_status)
        if since:
            clauses.append(
                "COALESCE(NULLIF(substr(e.event_date, 1, 10), ''), "
                "substr(b.created_at, 1, 10)) >= ?"
            )
            params.append(since)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY b.updated_at DESC, b.brief_id LIMIT ?"
        params.append(max(1, int(limit)))
        rows = self.conn.execute(query, params).fetchall()
        results = []
        for row in rows:
            item = dict(row)
            count = int(item.get("source_count") or item.get("article_count") or 0)
            item["source_count"] = count
            item["multi_source"] = count > 1
            results.append(item)
        return results

    def brief_count(
        self,
        *,
        status: str | None = None,
        review_status: str | None = None,
        publish_status: str | None = None,
    ) -> int:
        clauses: list[str] = []
        params: list[Any] = []
        if status:
            clauses.append("status = ?")
            params.append(status)
        if review_status:
            clauses.append("review_status = ?")
            params.append(review_status)
        if publish_status:
            clauses.append("publish_status = ?")
            params.append(publish_status)
        query = "SELECT COUNT(*) FROM briefs"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        row = self.conn.execute(query, params).fetchone()
        return int(row[0])

    def briefs_generated_on(self, day: str, *, status: str | None = "ok") -> int:
        query = "SELECT COUNT(*) FROM briefs WHERE substr(created_at, 1, 10) = ?"
        params: list[Any] = [day]
        if status:
            query += " AND status = ?"
            params.append(status)
        return int(self.conn.execute(query, params).fetchone()[0])

    def pending_event_count(self) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) FROM events WHERE status = 'pending'"
        ).fetchone()
        return int(row[0])

    # -- runs -------------------------------------------------------------

    def start_run(self, run_id: str, command: str, started_at: str) -> None:
        self.conn.execute(
            """
            INSERT OR REPLACE INTO runs (run_id, command, started_at, status)
            VALUES (?, ?, ?, 'running')
            """,
            (run_id, command, started_at),
        )

    def finish_run(
        self,
        run_id: str,
        *,
        status: str,
        stats: dict[str, Any],
        error: str = "",
        finished_at: str | None = None,
    ) -> None:
        self.conn.execute(
            """
            UPDATE runs
            SET status = ?, stats_json = ?, error = ?, finished_at = ?
            WHERE run_id = ?
            """,
            (
                status,
                json.dumps(stats, ensure_ascii=False),
                error,
                finished_at or utc_now(),
                run_id,
            ),
        )

    def recent_runs(self, limit: int = 10) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM runs ORDER BY started_at DESC LIMIT ?", (max(1, limit),)
        ).fetchall()
        return [dict(row) for row in rows]
