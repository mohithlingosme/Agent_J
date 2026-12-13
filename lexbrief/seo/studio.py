"""The SEO studio: build records, store them, and say what is and is not measured.

This is the only module in :mod:`lexbrief.seo` that touches the database. :mod:`~lexbrief.seo.onpage`
produces a record from a dict, :mod:`~lexbrief.seo.structured` renders artefacts, and
:mod:`~lexbrief.seo.audit` reads files; this one decides *which* pieces get records, keeps them in
``seo_records``, and answers the questions the owner actually asks — what is not ready, what
overlaps, what should link to what.

**The honest half of the table.** ``seo_records`` carries ``keyword_data`` and ``ranking_data``,
both defaulting to ``'not_connected'``, and ``measured_with = 'local-deterministic'``. Nothing in
this module can set them to anything else, because there is no Search Console, no keyword tool and
no rank checker on this machine. §14 of the brief is explicit — *never fabricate keyword volumes or
ranking positions* — so the rule here is structural rather than a warning comment: the only writer
of those columns hardcodes them, and :func:`summary` prints the phrase
"not connected — no volume or rank figure exists on this machine" wherever a dashboard would
otherwise be tempted to draw a chart. If a number ever appears in a LexBrief SEO screen, it came
from a file the owner imported, and the import path will say so.

**Nothing here publishes or gates.** The evidence gate in :mod:`lexbrief.evidence.report` is the
only thing allowed to refuse an approval. An SEO score of 12 is a to-do list, not a veto; a page
can be accurate, well-sourced and badly titled, and it is still the owner's call to publish it.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from lexbrief.content import lifecycle
from lexbrief.content.items import ContentStore, slugify
from lexbrief.seo import audit, onpage, structured

#: Where a stored record says its numbers came from. One value, because there is one source.
MEASURED_WITH = "local-deterministic"
NOT_CONNECTED = "not_connected"

HONEST_NOTE = (
    "Keyword demand and ranking positions are not connected on this machine. The fields above"
    " count occurrences inside this page, which is a fact about this text — not search volume,"
    " not difficulty, and not a rank."
)

_TABLE_COLUMNS = (
    "item_id",
    "slug",
    "title_tag",
    "meta_description",
    "focus_terms_json",
    "headings_json",
    "internal_links_json",
    "outbound_links_json",
    "score",
    "checks_json",
    "measured_with",
    "keyword_data",
    "ranking_data",
    "updated_at",
)


class SeoError(ValueError):
    """A requested SEO operation that cannot be performed on the data as it stands."""


def _one(conn: sqlite3.Connection, sql: str, params: Sequence[Any] = ()) -> sqlite3.Row | None:
    return conn.execute(sql, tuple(params)).fetchone()


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=False)


def _loads(text: object, fallback: Any) -> Any:
    try:
        parsed = json.loads(str(text or ""))
    except (json.JSONDecodeError, TypeError):
        return fallback
    return parsed if parsed is not None else fallback


# -- reading the piece ------------------------------------------------------


def brief_for_item(conn: sqlite3.Connection, item_id: str) -> dict[str, Any] | None:
    """The text an SEO record describes, from the brief when there is one.

    Falls back to the item's current version when the piece exists without a brief row (a future
    content kind), because the item is the unit this table keys on.
    """
    row = _one(
        conn,
        """
        SELECT b.*, i.item_id AS seo_item_id, i.slug AS item_slug, i.kind AS item_kind,
               i.domain AS item_domain, i.state AS item_state
        FROM content_items i
        JOIN briefs b ON b.brief_id = i.brief_id
        WHERE i.item_id = ?
        """,
        (item_id,),
    )
    if row is not None:
        return dict(row)
    item = _one(conn, "SELECT * FROM content_items WHERE item_id = ?", (item_id,))
    if item is None:
        return None
    version = _one(
        conn,
        "SELECT * FROM content_versions WHERE item_id = ? AND version = ?",
        (item_id, int(item["current_version"] or 0)),
    )
    if version is None:
        return dict(item)
    out = dict(version)
    out.update(
        {
            "seo_item_id": item["item_id"],
            "item_slug": item["slug"],
            "item_kind": item["kind"],
            "item_domain": item["domain"],
            "item_state": item["state"],
            "event_id": item["event_id"],
            "brief_id": item["brief_id"],
            "domain": item["domain"],
        }
    )
    return out


def export_file_for(
    exports_dir: Path | str, brief_id: str, event_date: str = ""
) -> tuple[Path, str] | None:
    """Locate the exported Markdown for a brief and return ``(path, text)``.

    Matched on ``brief_id``, which the filename always carries — the slug in the name is derived
    from the headline and changes when a piece is retitled, so matching on it would lose the file
    it is supposed to describe.
    """
    root = Path(exports_dir)
    if not brief_id or not root.is_dir():
        return None
    for path in sorted(root.glob("*.md")):
        if path.name.startswith("index"):
            continue
        if brief_id not in path.name:
            continue
        try:
            return path, path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
    return None


def sources_for_brief(conn: sqlite3.Connection, event_id: str) -> list[dict[str, Any]]:
    if not event_id:
        return []
    rows = conn.execute(
        """
        SELECT s.url, s.source, s.title, a.published_at
        FROM event_sources s
        LEFT JOIN articles a ON a.article_id = s.article_id
        WHERE s.event_id = ?
        ORDER BY a.published_at DESC, s.url
        """,
        (event_id,),
    ).fetchall()
    return [dict(row) for row in rows]


# -- build / store ----------------------------------------------------------


def build_for_item(
    conn: sqlite3.Connection,
    item_id: str,
    *,
    base_url: str = "",
    exports_dir: Path | str | None = None,
    now: str = "",
) -> dict[str, Any]:
    """Produce the record for one content item, reading the export when it exists.

    When ``exports_dir`` is given and the file is there, headings, links and alt text are taken
    from the file rather than the row, so what gets stored describes the page a crawler receives.
    Without it the record still carries every field that exists before an export is written.
    """
    brief = brief_for_item(conn, item_id)
    if brief is None:
        raise SeoError(f"no content item {item_id}")
    markdown = ""
    filename = ""
    if exports_dir is not None:
        found = export_file_for(exports_dir, str(brief.get("brief_id") or ""))
        if found is not None:
            path, markdown = found
            filename = path.name
    slug = str(brief.get("item_slug") or "") or slugify(
        str(brief.get("headline") or brief.get("title") or ""), limit=onpage.SLUG_BUDGET_CHARS
    ) or "brief"
    record = onpage.build(
        item_id=item_id,
        brief_id=str(brief.get("brief_id") or ""),
        brief={**brief, "slug": slug},
        base_url=base_url,
        sources=sources_for_brief(conn, str(brief.get("event_id") or "")),
        markdown=markdown,
        filename=filename,
        now=now,
    )
    record["item_state"] = str(brief.get("item_state") or "")
    record["domain"] = str(brief.get("domain") or brief.get("item_domain") or "")
    record["headline"] = str(brief.get("headline") or brief.get("title") or "")
    record["jsonld"] = structured.news_article(
        brief,
        base_url=base_url,
        filename=filename,
        url=record.get("canonical_url") or "",
        sources=record.get("outbound_links") or (),
        seo=record,
    )
    return record


def store(conn: sqlite3.Connection, record: Mapping[str, Any], *, now: str = "") -> str:
    """Upsert one record. Returns ``"created"`` or ``"unchanged"``/``"updated"``.

    ``keyword_data`` and ``ranking_data`` are literals here, not parameters. That is the design:
    a caller cannot pass a number into them even by accident, so a fabricated volume cannot enter
    the table through this function's signature.
    """
    stamp = str(record.get("updated_at") or now or "")
    item_id = str(record.get("item_id") or "")
    if not item_id:
        raise SeoError("an SEO record needs an item_id; seo_records is keyed on content items")
    existing = _one(
        conn,
        "SELECT slug, title_tag, meta_description, score, checks_json FROM seo_records"
        " WHERE item_id = ?",
        (item_id,),
    )
    payload = (
        item_id,
        str(record.get("slug") or ""),
        str((record.get("title_tag") or {}).get("text") or ""),
        str((record.get("meta_description") or {}).get("text") or ""),
        _dumps(record.get("focus_terms") or []),
        _dumps(record.get("headings") or []),
        _dumps(record.get("internal_links") or []),
        _dumps(record.get("outbound_links") or []),
        int(record.get("score") or 0),
        _dumps(record.get("checks") or []),
        str(record.get("measured_with") or MEASURED_WITH),
        NOT_CONNECTED,
        NOT_CONNECTED,
        stamp,
    )
    if existing is not None:
        same = (
            str(existing["slug"]) == payload[1]
            and str(existing["title_tag"]) == payload[2]
            and str(existing["meta_description"]) == payload[3]
            and int(existing["score"] or 0) == payload[8]
            and str(existing["checks_json"]) == payload[9]
        )
        if same:
            return "unchanged"
    conn.execute(
        f"""
        INSERT INTO seo_records ({', '.join(_TABLE_COLUMNS)})
        VALUES ({', '.join('?' for _ in _TABLE_COLUMNS)})
        ON CONFLICT(item_id) DO UPDATE SET
            slug = excluded.slug,
            title_tag = excluded.title_tag,
            meta_description = excluded.meta_description,
            focus_terms_json = excluded.focus_terms_json,
            headings_json = excluded.headings_json,
            internal_links_json = excluded.internal_links_json,
            outbound_links_json = excluded.outbound_links_json,
            score = excluded.score,
            checks_json = excluded.checks_json,
            measured_with = excluded.measured_with,
            keyword_data = excluded.keyword_data,
            ranking_data = excluded.ranking_data,
            updated_at = excluded.updated_at
        """,
        payload,
    )
    return "updated" if existing is not None else "created"


def load(conn: sqlite3.Connection, item_id: str) -> dict[str, Any] | None:
    """Read a stored record back into the shape :func:`build_for_item` produced.

    No canonical URL: ``seo_records`` stores the logical slug, while today's published page is
    addressed by its dated export filename, and a URL assembled from the slug would be a guess
    about where the page lives. :func:`build_for_item` finds the real file and reports its URL.
    """
    row = _one(
        conn,
        """
        SELECT s.*, i.brief_id, i.event_id, i.domain, i.state AS item_state, i.title
        FROM seo_records s
        JOIN content_items i ON i.item_id = s.item_id
        WHERE s.item_id = ?
        """,
        (item_id,),
    )
    if row is None:
        return None
    return _hydrate(dict(row))


def _hydrate(row: dict[str, Any]) -> dict[str, Any]:
    checks = _loads(row.get("checks_json"), [])
    title = str(row.get("title_tag") or "")
    description = str(row.get("meta_description") or "")
    record = {
        "item_id": row.get("item_id"),
        "brief_id": row.get("brief_id") or "",
        "event_id": row.get("event_id") or "",
        "domain": row.get("domain") or "",
        "item_state": row.get("item_state") or "",
        "headline": row.get("title") or "",
        "slug": row.get("slug") or "",
        "title_tag": {
            "text": title,
            **onpage.measure(title, budget=onpage.TITLE_BUDGET_CHARS),
        },
        "meta_description": {
            "text": description,
            **onpage.measure(description, budget=onpage.DESCRIPTION_BUDGET_CHARS),
        },
        "focus_terms": _loads(row.get("focus_terms_json"), []),
        "headings": _loads(row.get("headings_json"), []),
        "internal_links": _loads(row.get("internal_links_json"), []),
        "outbound_links": _loads(row.get("outbound_links_json"), []),
        "checks": checks if isinstance(checks, list) else [],
        "score": int(row.get("score") or 0),
        "measured_with": row.get("measured_with") or MEASURED_WITH,
        "keyword_data": row.get("keyword_data") or NOT_CONNECTED,
        "ranking_data": row.get("ranking_data") or NOT_CONNECTED,
        "updated_at": row.get("updated_at") or "",
        "stored": True,
    }
    record["counts"] = {
        "blockers": sum(1 for f in record["checks"] if f.get("severity") == audit.SEVERITY_BLOCKER),
        "warnings": sum(1 for f in record["checks"] if f.get("severity") == audit.SEVERITY_WARNING),
        "info": sum(1 for f in record["checks"] if f.get("severity") == audit.SEVERITY_INFO),
        "by_code": onpage.findings_by_code(record["checks"]),
    }
    return record


def items_without_record(
    conn: sqlite3.Connection, *, published_only: bool = False
) -> list[dict[str, Any]]:
    """Content items that have no SEO record yet — the queue ``seo build`` works through."""
    where = "WHERE s.item_id IS NULL"
    if published_only:
        where += " AND i.state IN ('published','approval','scheduled')"
    rows = conn.execute(
        f"""
        SELECT i.item_id, i.brief_id, i.title, i.state, i.domain
        FROM content_items i
        LEFT JOIN seo_records s ON s.item_id = i.item_id
        {where}
        ORDER BY i.updated_at DESC
        """
    ).fetchall()
    return [dict(row) for row in rows]


def build_all(
    conn: sqlite3.Connection,
    *,
    base_url: str = "",
    exports_dir: Path | str | None = None,
    limit: int = 0,
    dry_run: bool = False,
    only_missing: bool = False,
    now: str = "",
) -> dict[str, Any]:
    """Build (and by default store) a record for every content item.

    ``only_missing`` skips pieces that already have one, which is what makes a nightly run cheap.
    A piece with no item row is reported rather than silently passed over: it needs
    ``content.py backfill`` first, and inventing a record keyed on a made-up item id would break
    the one relationship this table has.
    """
    if only_missing:
        wanted = [row["item_id"] for row in items_without_record(conn)]
    else:
        wanted = [
            str(row["item_id"])
            for row in conn.execute(
                "SELECT item_id FROM content_items ORDER BY updated_at DESC"
            ).fetchall()
        ]
    if limit:
        wanted = wanted[:limit]
    if not now:
        # ``updated_at`` is bookkeeping, not an input to any check, so stamping it here keeps the
        # record deterministic while still telling a reader when the row was last recomputed.
        from datetime import datetime, timezone

        now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    outcome: dict[str, Any] = {
        "items": len(wanted),
        "created": 0,
        "updated": 0,
        "unchanged": 0,
        "planned": 0,
        "skipped": 0,
        "failed": 0,
        "dry_run": bool(dry_run),
        "blockers": 0,
        "warnings": 0,
        "notes": [],
    }
    for item_id in wanted:
        try:
            record = build_for_item(
                conn, item_id, base_url=base_url, exports_dir=exports_dir, now=now
            )
        except (SeoError, sqlite3.Error) as exc:
            outcome["failed"] += 1
            outcome["notes"].append(f"{item_id}: {exc}")
            continue
        outcome["blockers"] += sum(
            1 for f in record["checks"] if f.get("severity") == audit.SEVERITY_BLOCKER
        )
        outcome["warnings"] += sum(
            1 for f in record["checks"] if f.get("severity") == audit.SEVERITY_WARNING
        )
        if dry_run:
            outcome["planned"] += 1
            continue
        result = store(conn, record, now=now)
        outcome[result] = outcome.get(result, 0) + 1
    if not dry_run:
        conn.commit()
    outcome["duplicates"] = duplicate_report(conn)
    return outcome


# -- questions the owner asks ----------------------------------------------


def stored_rows(conn: sqlite3.Connection, *, limit: int = 0) -> list[dict[str, Any]]:
    sql = "SELECT * FROM seo_records ORDER BY updated_at DESC"
    if limit:
        sql += f" LIMIT {int(limit)}"
    return [dict(row) for row in conn.execute(sql).fetchall()]


def duplicate_report(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Slug collisions across stored records — the same-page-twice problem.

    Excludes an empty slug, because an item that never got a title is a missing field, not a
    competition between two pages for one keyword.
    """
    rows = [dict(row) for row in conn.execute(
        "SELECT item_id, slug FROM seo_records WHERE slug <> ''"
    ).fetchall()]
    return audit.duplicate_slugs(rows)


def overlaps(
    conn: sqlite3.Connection,
    *,
    min_shared: int = 3,
    limit: int = 25,
) -> list[dict[str, Any]]:
    """Cannibalisation candidates: two pieces competing for the same terms.

    Comparison is on the *stored* focus terms plus headline tokens, so the pairs it reports are
    pairs the site genuinely publishes side by side. It is a candidate list, not a verdict: two
    articles about the same case three weeks apart are supposed to share terms, and the owner
    decides whether that is coverage or duplication.

    Deliberately does not use a similarity threshold tuned to a target number of results. The
    shared-token count is shown, so the ordering can be argued with.
    """
    rows = conn.execute(
        """
        SELECT s.item_id, s.slug, s.focus_terms_json, i.title, i.domain, i.state
        FROM seo_records s JOIN content_items i ON i.item_id = s.item_id
        ORDER BY s.item_id
        """
    ).fetchall()
    loaded: list[dict[str, Any]] = []
    for row in rows:
        terms = {
            str(item.get("term"))
            for item in (_loads(row["focus_terms_json"], []) or [])
            if isinstance(item, dict) and item.get("term")
        }
        terms |= {t for t in onpage.tokens(row["title"]) if len(t) >= onpage.MIN_TERM_LEN}
        loaded.append(
            {
                "item_id": row["item_id"],
                "title": row["title"],
                "domain": row["domain"],
                "state": row["state"],
                "slug": row["slug"],
                "terms": terms,
            }
        )
    found: list[dict[str, Any]] = []
    for index, first in enumerate(loaded):
        for second in loaded[index + 1 :]:
            shared = first["terms"] & second["terms"]
            if len(shared) < min_shared:
                continue
            union = first["terms"] | second["terms"]
            found.append(
                {
                    "first": {k: first[k] for k in ("item_id", "title", "slug", "domain", "state")},
                    "second": {
                        k: second[k] for k in ("item_id", "title", "slug", "domain", "state")
                    },
                    "shared_terms": sorted(shared),
                    "shared": len(shared),
                    "jaccard": round(len(shared) / len(union), 3) if union else 0.0,
                }
            )
    found.sort(key=lambda row: (-row["shared"], row["first"]["item_id"]))
    return found[:limit]


def link_suggestions(
    conn: sqlite3.Connection,
    item_id: str,
    *,
    limit: int = 5,
    min_shared: int = 2,
) -> list[dict[str, Any]]:
    """Internal-link candidates, and the reason each one is a candidate.

    Two signals, both from data already stored: a shared source article (the same reporting
    underlies both pieces — the strongest case for a link) and shared focus terms. Each suggestion
    carries ``why`` with the count or the article, because a list of links with no reason is a
    list nobody follows.
    """
    mine = _one(
        conn,
        """
        SELECT i.item_id, i.event_id, s.focus_terms_json
        FROM content_items i LEFT JOIN seo_records s ON s.item_id = i.item_id
        WHERE i.item_id = ?
        """,
        (item_id,),
    )
    if mine is None:
        raise SeoError(f"no content item {item_id}")
    my_terms = {
        str(row.get("term"))
        for row in (_loads(mine["focus_terms_json"], []) or [])
        if isinstance(row, dict) and row.get("term")
    }
    my_event = str(mine["event_id"] or "")
    my_articles = {
        str(row["article_id"])
        for row in conn.execute(
            "SELECT article_id FROM event_sources WHERE event_id = ? AND article_id IS NOT NULL",
            (my_event,),
        ).fetchall()
    } if my_event else set()

    candidates = conn.execute(
        """
        SELECT i.item_id, i.title, i.domain, i.event_id, i.state, s.slug, s.focus_terms_json
        FROM content_items i
        LEFT JOIN seo_records s ON s.item_id = i.item_id
        WHERE i.item_id <> ? AND i.state NOT IN ('rejected','cancelled','archived')
        """,
        (item_id,),
    ).fetchall()

    out: list[dict[str, Any]] = []
    for row in candidates:
        reasons: list[str] = []
        shared_articles = 0
        if my_articles and row["event_id"]:
            theirs = {
                str(other["article_id"])
                for other in conn.execute(
                    "SELECT article_id FROM event_sources WHERE event_id = ?"
                    " AND article_id IS NOT NULL",
                    (row["event_id"],),
                ).fetchall()
            }
            shared_articles = len(my_articles & theirs)
            if shared_articles:
                reasons.append(f"{shared_articles} shared source article(s)")
        their_terms = {
            str(item.get("term"))
            for item in (_loads(row["focus_terms_json"], []) or [])
            if isinstance(item, dict) and item.get("term")
        }
        shared = sorted(my_terms & their_terms)
        if len(shared) >= min_shared:
            reasons.append(f"{len(shared)} shared focus term(s): " + ", ".join(shared[:4]))
        if not reasons:
            continue
        out.append(
            {
                "item_id": row["item_id"],
                "title": row["title"],
                "domain": row["domain"],
                "state": row["state"],
                "slug": row["slug"] or "",
                "shared_terms": shared,
                "shared_articles": shared_articles,
                "why": "; ".join(reasons),
            }
        )
    out.sort(key=lambda row: (-row["shared_articles"], -len(row["shared_terms"]), row["item_id"]))
    return out[:limit]


def summary(conn: sqlite3.Connection, *, base_url: str = "", limit: int = 6) -> dict[str, Any]:
    """The one-screen answer: how many records, how clean, and what is missing."""
    rows = [dict(row) for row in conn.execute("SELECT * FROM seo_records").fetchall()]
    records = [_hydrate({**row, "title": ""}) for row in rows]
    # ``seo_records`` has no title of its own, and six rows that all read ``brief`` are one row
    # repeated as far as a reviewer is concerned. The item's title is what tells them apart.
    titles = {
        str(row["item_id"]): str(row["title"] or "").strip()
        for row in conn.execute("SELECT item_id, title FROM content_items").fetchall()
    }
    all_findings = [f for record in records for f in record["checks"]]
    scores = [int(record["score"]) for record in records]
    items = conn.execute("SELECT COUNT(*) FROM content_items").fetchone()[0]
    lowest = sorted(records, key=lambda r: (r["score"], str(r.get("item_id"))))[:limit]
    return {
        "records": len(records),
        "content_items": int(items),
        "missing": max(0, int(items) - len(records)),
        "score_total": sum(scores),
        "score_average": round(sum(scores) / len(scores), 1) if scores else 0,
        "findings": {
            "blockers": sum(1 for f in all_findings if f.get("severity") == audit.SEVERITY_BLOCKER),
            "warnings": sum(1 for f in all_findings if f.get("severity") == audit.SEVERITY_WARNING),
            "info": sum(1 for f in all_findings if f.get("severity") == audit.SEVERITY_INFO),
            "by_code": onpage.findings_by_code(all_findings),
        },
        "duplicates": duplicate_report(conn),
        "lowest": [
            {
                "item_id": record["item_id"],
                "title": titles.get(str(record["item_id"]), ""),
                "score": record["score"],
                "blockers": record["counts"]["blockers"],
                "warnings": record["counts"]["warnings"],
                "slug": record["slug"],
            }
            for record in lowest
        ],
        "not_connected": {
            "keyword_data": NOT_CONNECTED,
            "ranking_data": NOT_CONNECTED,
            "note": HONEST_NOTE,
        },
        "base_url": base_url,
    }


# -- moving an item ---------------------------------------------------------


def mark_ready(
    conn: sqlite3.Connection,
    item_id: str,
    *,
    reason: str = "",
    actor: str = "owner",
    now: str = "",
) -> dict[str, Any]:
    """Walk the lifecycle to ``seo_ready`` — or report why it cannot.

    Only ever forward, only ever through the machine: :func:`lifecycle.route` is asked for the
    path and each hop is a legal edge. A published or approved item has no forward route to
    ``seo_ready``, and this returns ``moved: False`` with that sentence instead of rewriting
    history, because an item's state log is an editorial record and a tool that invents entries in
    it is worse than a tool that does nothing.
    """
    items = ContentStore(conn)
    item = items.require(item_id)
    current = str(item.get("state") or lifecycle.IDEA)
    if current == lifecycle.SEO_READY:
        return {"item_id": item_id, "moved": False, "from": current, "reason": "already seo_ready"}
    path = lifecycle.route(current, lifecycle.SEO_READY)
    if not path:
        return {
            "item_id": item_id,
            "moved": False,
            "from": current,
            "reason": f"no forward route from {current} to {lifecycle.SEO_READY}",
        }
    record = build_for_item(conn, item_id, now=now)
    if any(f["severity"] == audit.SEVERITY_BLOCKER for f in record["checks"]):
        return {
            "item_id": item_id,
            "moved": False,
            "from": current,
            "reason": "the record still has blocker(s); fix them before marking SEO ready",
            "blockers": [
                f for f in record["checks"] if f["severity"] == audit.SEVERITY_BLOCKER
            ],
        }
    steps = []
    for state in path:
        result = items.transition(
            item_id,
            state,
            reason=reason or f"seo: {lifecycle.meaning(lifecycle.SEO_READY)}",
            actor=actor,
        )
        steps.append({"from": result.get("from", ""), "to": state, "changed": result["changed"]})
    return {
        "item_id": item_id,
        "moved": True,
        "from": current,
        "to": lifecycle.SEO_READY,
        "steps": steps,
        "score": record["score"],
    }


# -- rendering -------------------------------------------------------------


def render_markdown(record: Mapping[str, Any]) -> str:
    """One piece, as a reviewer reads it: metadata first, then the findings, then the note."""
    title = record.get("title_tag") or {}
    description = record.get("meta_description") or {}
    counts = record.get("counts") or {}
    lines = [
        f"# SEO record — {record.get('headline') or record.get('item_id') or ''}".rstrip(" —"),
        "",
        f"- Item: `{record.get('item_id', '')}` · Brief: `{record.get('brief_id', '') or '—'}`",
        f"- Slug: `{record.get('slug', '')}`",
        f"- Score: **{record.get('score', 0)}/100** (a review ordering, not a grade)"
        f" · blockers {counts.get('blockers', 0)} · warnings {counts.get('warnings', 0)}",
        "",
        f"**Title tag** ({title.get('chars', 0)}/{title.get('budget_chars', 0)} characters,"
        f" {title.get('basis', 'character proxy')})",
        "",
        f"> {title.get('text') or '—'}",
        "",
        f"**Meta description** ({description.get('chars', 0)}/"
        f"{description.get('budget_chars', 0)} characters,"
        f" from `{description.get('from', record.get('meta_description', {}).get('from', '—'))}`)",
        "",
        f"> {description.get('text') or '—'}",
        "",
        "**Focus terms** (counted in this page)",
        "",
    ]
    terms = list(record.get("focus_terms") or [])
    if terms:
        lines += ["| Term | Occurrences | In headline |", "| --- | ---: | --- |"]
        lines += [
            f"| {row.get('term')} | {row.get('occurrences')} |"
            f" {'yes' if row.get('in_headline') else 'no'} |"
            for row in terms
        ]
    else:
        lines.append("- none above the length and stop-word filter")
    headings = list(record.get("headings") or [])
    if headings:
        lines += ["", "**Headings**", ""]
        lines += [f"{'  ' * (int(h.get('level') or 1) - 1)}- H{h.get('level')}: {h.get('text')}"
                  for h in headings]
    findings = list(record.get("checks") or [])
    lines += ["", f"## Findings ({len(findings)})", ""]
    if not findings:
        lines.append("None. Every deterministic check this module owns passed.")
    for finding in findings:
        lines.append(
            f"- **{finding.get('severity')}** · `{finding.get('code')}` — {finding.get('message')}"
        )
    lines += ["", f"## Not measured", "", HONEST_NOTE, ""]
    lines.append(
        f"- keyword_data: `{record.get('keyword_data', NOT_CONNECTED)}`"
        f" · ranking_data: `{record.get('ranking_data', NOT_CONNECTED)}`"
        f" · measured_with: `{record.get('measured_with', MEASURED_WITH)}`"
    )
    return "\n".join(lines).rstrip() + "\n"


def render_summary(data: Mapping[str, Any]) -> str:
    findings = data.get("findings") or {}
    lines = [
        "# SEO summary",
        "",
        f"- Stored records: {data.get('records', 0)} of {data.get('content_items', 0)} content"
        f" item(s) ({data.get('missing', 0)} without one)",
        f"- Average score: {data.get('score_average', 0)}/100 — a review ordering, not a grade",
        f"- Findings: {findings.get('blockers', 0)} blocker(s),"
        f" {findings.get('warnings', 0)} warning(s), {findings.get('info', 0)} info",
        f"- By code: {json.dumps(findings.get('by_code') or {}, sort_keys=True)}",
        f"- Duplicate slugs: {len(data.get('duplicates') or [])}",
        "",
        "## Lowest scores",
        "",
    ]
    lowest = list(data.get("lowest") or [])
    if lowest:
        lines += [
            "| Score | Blockers | Warnings | Piece | Slug |",
            "| ---: | ---: | ---: | --- | --- |",
        ]
        for row in lowest:
            # A pipe would end the cell early, and an untitled piece still has to be findable, so
            # the item id stands in for the headline rather than the shared fallback slug.
            piece = (str(row.get("title") or "").strip() or f"`{row['item_id']}`")
            piece = piece.replace("|", "\\|")
            if len(piece) > 62:
                piece = piece[:59].rstrip() + "..."
            lines.append(
                f"| {row['score']} | {row['blockers']} | {row['warnings']} | {piece}"
                f" | `{row['slug']}` |"
            )
    else:
        lines.append("- nothing stored yet: run `seo build --write`.")
    lines += ["", "## Not measured", "", HONEST_NOTE, ""]
    return "\n".join(lines).rstrip() + "\n"


def render_export(data: Mapping[str, Any], *, limit: int = 12) -> str:
    """The overlaps + suggestions screen, as Markdown for a reviewer."""
    lines = ["## Cannibalisation candidates", ""]
    pairs = list(data.get("overlaps") or [])
    if not pairs:
        lines.append("- No two stored pieces share enough focus terms to be worth a look.")
    for pair in pairs[:limit]:
        lines.append(
            f"- {pair['first']['title']!r} ↔ {pair['second']['title']!r} —"
            f" {pair['shared']} shared term(s), jaccard {pair['jaccard']}"
        )
        lines.append(f"  - {', '.join(pair['shared_terms'][:8])}")
    lines += ["", "## Internal link suggestions", ""]
    suggestions = list(data.get("suggestions") or [])
    if not suggestions:
        lines.append("- None, because no stored record shares terms or sources with another.")
    for row in suggestions[:limit]:
        lines.append(f"- `{row.get('from')}` → {row.get('title')!r} — {row.get('why')}")
    return "\n".join(lines).rstrip() + "\n"
