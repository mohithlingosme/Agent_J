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

from lexbrief.storage.schema import initialize_schema


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path: Path | str) -> sqlite3.Connection:
    """Open (and initialise) the database. The parent directory is created here."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(target), timeout=30.0, isolation_level=None)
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
        """Events with articles but no successful brief, newest event first."""
        rows = self.conn.execute(
            """
            SELECT e.* FROM events e
            WHERE e.article_count > 0
              AND NOT EXISTS (
                  SELECT 1 FROM briefs b
                  WHERE b.event_id = e.event_id AND b.status = 'ok'
              )
            ORDER BY COALESCE(e.event_date, '') DESC, e.created_at ASC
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
                body, why_it_matters, key_points_json, caveats_json, word_count,
                context_json, raw_output, error, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(event_id) DO UPDATE SET
                brief_id = excluded.brief_id,
                model = excluded.model,
                prompt_version = excluded.prompt_version,
                status = excluded.status,
                headline = excluded.headline,
                lead = excluded.lead,
                body = excluded.body,
                why_it_matters = excluded.why_it_matters,
                key_points_json = excluded.key_points_json,
                caveats_json = excluded.caveats_json,
                word_count = excluded.word_count,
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
                brief.get("body") or "",
                brief.get("why_it_matters") or "",
                json.dumps(brief.get("key_points") or [], ensure_ascii=False),
                json.dumps(brief.get("caveats") or [], ensure_ascii=False),
                int(brief.get("word_count") or 0),
                json.dumps(brief.get("context") or {}, ensure_ascii=False),
                brief.get("raw_output") or "",
                brief.get("error") or "",
                brief["created_at"],
                brief["updated_at"],
            ),
        )
        return cursor.rowcount == 1

    def list_briefs(
        self, *, limit: int = 20, status: str | None = "ok"
    ) -> list[dict[str, Any]]:
        query = """
            SELECT b.*, e.domain, e.event_date, e.article_count
            FROM briefs b JOIN events e ON e.event_id = b.event_id
        """
        params: list[Any] = []
        if status:
            query += " WHERE b.status = ?"
            params.append(status)
        query += " ORDER BY b.updated_at DESC, b.brief_id LIMIT ?"
        params.append(max(1, int(limit)))
        rows = self.conn.execute(query, params).fetchall()
        return [dict(row) for row in rows]

    def brief_count(self, *, status: str | None = None) -> int:
        if status:
            row = self.conn.execute(
                "SELECT COUNT(*) FROM briefs WHERE status = ?", (status,)
            ).fetchone()
        else:
            row = self.conn.execute("SELECT COUNT(*) FROM briefs").fetchone()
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
