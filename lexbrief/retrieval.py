"""Hybrid retrieval with hard filters, point-in-time versions and a bounded evidence bundle.

Implements spec §6.4 steps 1–8 for the local knowledge store:

1. the query is parsed into tokens and (optionally) a phrase;
2. **hard filters run first** — document status, stream, doc_type, source access
   (``source_id`` / ``allowed_sources``), jurisdiction, minimum authority tier and, when a
   ``requested_date`` is given, the version whose effective interval covers that date;
3. lexical retrieval runs over the FTS5 index ``passage_fts`` (BM25) with a ``LIKE``
   fallback when FTS5 is unavailable;
4. optional semantic retrieval runs only when an ``embedder`` is injected (it is off by
   default: calling an embedding model is the caller's decision, never a hidden side
   effect of searching);
5. candidates are reranked with an explainable ``score_breakdown`` — lexical coverage,
   semantic similarity, source authority, temporal correctness and exactness;
6. duplicate/contained passages are merged while keeping every source id in
   ``also_found_in``;
7. results are packed into a bounded context bundle (``max_chars``) with passage ids,
   exact character offsets, SHA-256 hashes and timestamps;
8. the bundle carries an ``answer_policy`` telling the answering model to use only the
   evidence and to say when it is insufficient, and an explicit ``abstain`` flag when
   nothing matched.

Every search can be recorded in ``retrieval_traces`` so a later claim can point at the
trace it came from; :func:`validate_claims` checks that cited passage ids exist (and that
an optional quote is verbatim inside the passage), implementing step 10.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sqlite3
import sys
import time
import uuid
from typing import Any, Callable, Iterable

from lexbrief.sysinfo import utc_now

__all__ = [
    "ANSWER_POLICY",
    "DEFAULT_MAX_CONTEXT_CHARS",
    "authority_score",
    "build_context",
    "fts_available",
    "get_trace",
    "latest_traces",
    "main",
    "rebuild_fts",
    "search",
    "sync_fts",
    "validate_claims",
]

DEFAULT_MAX_CONTEXT_CHARS = 6000

ANSWER_POLICY = (
    "Answer only from the evidence passages below. Cite every material claim with the "
    "passage_id it came from. If the passages do not support an answer, say plainly that "
    "the evidence is insufficient; do not fill the gap from memory."
)

_STOPWORDS = {
    "the", "a", "an", "of", "and", "or", "in", "to", "on", "for", "is", "are", "was",
    "were", "by", "with", "what", "which", "who", "does", "do", "did", "under", "at",
    "as", "be", "from", "that", "this", "it", "its",
}
_TOKEN_RE = re.compile(r"[A-Za-z0-9]+")

EMBEDDER = Callable[[list[str]], list[list[float]]]


def _tokens(query: str) -> list[str]:
    raw = [token.lower() for token in _TOKEN_RE.findall(str(query or ""))]
    meaningful = [token for token in raw if token not in _STOPWORDS]
    return meaningful or raw


def _phrase(query: str) -> str:
    return " ".join(str(query or "").strip().strip('"').split()).lower()


def authority_score(tier: Any) -> float:
    """A official 1.0, B established publication 0.6, C discovery-only 0.2."""
    return {"A": 1.0, "B": 0.6, "C": 0.2}.get(str(tier or "").upper(), 0.2)


def fts_available(connection: sqlite3.Connection) -> bool:
    """Whether the ``passage_fts`` FTS5 table exists on this database."""
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'passage_fts'"
    ).fetchone()
    return row is not None


def _ensure_fts(connection: sqlite3.Connection) -> bool:
    try:
        connection.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS passage_fts USING fts5("
            "text, section_ref, title, passage_id UNINDEXED, document_id UNINDEXED, "
            "version_id UNINDEXED)"
        )
    except sqlite3.OperationalError:
        return False
    connection.commit()
    return True


def rebuild_fts(connection: sqlite3.Connection) -> int:
    """Drop and repopulate ``passage_fts`` from every stored passage. Returns row count."""
    if not _ensure_fts(connection):
        return 0
    connection.execute("DELETE FROM passage_fts")
    rows = connection.execute(
        """
        SELECT p.passage_id, p.document_id, p.version_id, p.text, p.section_ref,
               COALESCE(v.title, '') AS title
          FROM passages p
          LEFT JOIN document_versions v ON v.version_id = p.version_id
        """
    ).fetchall()
    connection.executemany(
        "INSERT INTO passage_fts(passage_id, document_id, version_id, text, section_ref,"
        " title) VALUES (?, ?, ?, ?, ?, ?)",
        [
            (
                row["passage_id"],
                row["document_id"],
                row["version_id"],
                row["text"],
                row["section_ref"],
                row["title"],
            )
            for row in rows
        ],
    )
    connection.commit()
    return len(rows)


def sync_fts(connection: sqlite3.Connection) -> int:
    """Insert passages missing from ``passage_fts``. Returns the number added (0 on no FTS)."""
    if not _ensure_fts(connection):
        return 0
    try:
        existing = {
            str(row[0])
            for row in connection.execute("SELECT passage_id FROM passage_fts").fetchall()
        }
    except sqlite3.OperationalError:
        existing = set()
    rows = connection.execute(
        """
        SELECT p.passage_id, p.document_id, p.version_id, p.text, p.section_ref,
               COALESCE(v.title, '') AS title
          FROM passages p
          LEFT JOIN document_versions v ON v.version_id = p.version_id
        """
    ).fetchall()
    missing = [row for row in rows if str(row["passage_id"]) not in existing]
    if not missing:
        return 0
    connection.executemany(
        "INSERT INTO passage_fts(passage_id, document_id, version_id, text, section_ref,"
        " title) VALUES (?, ?, ?, ?, ?, ?)",
        [
            (
                row["passage_id"],
                row["document_id"],
                row["version_id"],
                row["text"],
                row["section_ref"],
                row["title"],
            )
            for row in missing
        ],
    )
    connection.commit()
    return len(missing)


def _fts_query(tokens: list[str]) -> str:
    return " OR ".join('"' + token.replace('"', "") + '"' for token in tokens if token)


#: The projection every candidate carries back from SQL.
_SELECT = """
SELECT p.passage_id, p.document_id, p.version_id, p.ordinal, p.kind, p.section_ref,
       p.page_no, p.paragraph_no, p.char_start, p.char_end, p.char_count, p.text,
       p.text_sha256, p.token_count,
       v.version_number, v.sha256 AS document_sha256, v.canonical_url, v.retrieval_url,
       v.retrieved_at, v.published_at, v.effective_from, v.effective_to,
       d.title, d.doc_type, d.issuer, d.jurisdiction, d.language, d.stream, d.source_id,
       d.status AS document_status,
       COALESCE(s.name, '') AS source_name,
       COALESCE(s.authority_tier, 'C') AS authority_tier,
       COALESCE(s.primary_evidence, 0) AS primary_evidence,
       COALESCE(s.rights_status, 'unreviewed') AS rights_status
  FROM passages p
  JOIN document_versions v ON v.version_id = p.version_id
  JOIN documents d ON d.document_id = p.document_id
  LEFT JOIN source_registry s ON s.source_id = d.source_id
"""


def _filter_clause(
    *,
    requested_date: str | None,
    jurisdiction: str | None,
    min_tier: str | None,
    stream: str | None,
    doc_type: str | None,
    source_id: str | None,
    allowed_sources: Iterable[str] | None,
    status: str | None,
) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    wanted_status = (status or "active").lower()
    clauses.append("d.status = ?")
    params.append(wanted_status)
    if requested_date:
        clauses.append("(v.effective_from = '' OR v.effective_from <= ?)")
        params.append(str(requested_date))
        clauses.append("(v.effective_to = '' OR v.effective_to >= ?)")
        params.append(str(requested_date))
        clauses.append(
            "v.version_number = ("
            "  SELECT MAX(v2.version_number) FROM document_versions v2"
            "   WHERE v2.document_id = d.document_id"
            "     AND (v2.effective_from = '' OR v2.effective_from <= ?)"
            "     AND (v2.effective_to = '' OR v2.effective_to >= ?))"
        )
        params.extend([str(requested_date), str(requested_date)])
    else:
        clauses.append("d.current_version_id = p.version_id")
    if jurisdiction:
        clauses.append("LOWER(d.jurisdiction) = ?")
        params.append(str(jurisdiction).strip().lower())
    if min_tier:
        allowed_tiers = {"A": ("A",), "B": ("A", "B"), "C": ("A", "B", "C")}.get(
            str(min_tier).upper()
        )
        if allowed_tiers is None:
            raise ValueError("min_tier must be one of A, B, C")
        clauses.append(
            "COALESCE(s.authority_tier, 'C') IN (%s)" % ", ".join("?" for _ in allowed_tiers)
        )
        params.extend(allowed_tiers)
    if stream:
        clauses.append("d.stream = ?")
        params.append(str(stream).upper())
    if doc_type:
        clauses.append("LOWER(d.doc_type) = ?")
        params.append(str(doc_type).strip().lower())
    if source_id:
        clauses.append("d.source_id = ?")
        params.append(str(source_id))
    if allowed_sources is not None:
        allowed = [str(item) for item in allowed_sources]
        if not allowed:
            clauses.append("1 = 0")
        else:
            clauses.append("d.source_id IN (%s)" % ", ".join("?" for _ in allowed))
            params.extend(allowed)
    return " WHERE " + " AND ".join(clauses), params


def _coverage(
    tokens: list[str], text: str, section_ref: str, title: str
) -> tuple[float, float, int]:
    """Token coverage of the passage body, plus a separate document-title coverage.

    The title is kept separate so every passage of a document does not inherit full
    coverage from the document title; a title match is only a small lexical bonus.
    """
    haystack = f"{text}\n{section_ref}".lower()
    title_lower = str(title or "").lower()
    matched = sum(1 for token in tokens if token in haystack)
    title_matched = sum(1 for token in tokens if token in title_lower)
    if not tokens:
        return 0.0, 0.0, 0
    return matched / len(tokens), title_matched / len(tokens), matched


def _cosine(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    na = math.sqrt(sum(a * a for a in left))
    nb = math.sqrt(sum(b * b for b in right))
    if na <= 0 or nb <= 0:
        return 0.0
    return max(0.0, min(1.0, dot / (na * nb)))


def _lexical_candidates(
    connection: sqlite3.Connection,
    tokens: list[str],
    where: str,
    params: list[Any],
    *,
    use_fts: bool,
    pool: int,
) -> tuple[list[dict[str, Any]], dict[str, float]]:
    """Return candidate rows plus a ``passage_id -> bm25 score`` map (empty in LIKE mode)."""
    ranks: dict[str, float] = {}
    if use_fts:
        expression = _fts_query(tokens)
        try:
            ranked = connection.execute(
                "SELECT passage_id, bm25(passage_fts) AS score FROM passage_fts"
                " WHERE passage_fts MATCH ? ORDER BY score ASC LIMIT ?",
                (expression, max(pool * 4, 200)),
            ).fetchall()
        except sqlite3.OperationalError:
            ranked = []
        ids = [str(row[0]) for row in ranked]
        if ids:
            best = max((-float(row[1]) for row in ranked), default=1.0) or 1.0
            for row in ranked:
                ranks[str(row[0])] = max(0.0, min(1.0, (-float(row[1])) / best))
            marks = ", ".join("?" for _ in ids)
            rows = connection.execute(
                f"{_SELECT}{where} AND p.passage_id IN ({marks}) LIMIT ?",
                params + ids + [max(pool * 4, 200)],
            ).fetchall()
            return [dict(row) for row in rows], ranks
        # FTS returned nothing (index stale or no token match): fall through to LIKE.
    like_clauses: list[str] = []
    like_params: list[Any] = []
    for token in tokens:
        like_clauses.append("(LOWER(p.text) LIKE ? OR LOWER(p.section_ref) LIKE ?)")
        like_params.extend([f"%{token.lower()}%", f"%{token.lower()}%"])
    if not like_clauses:
        return [], ranks
    sql = f"{_SELECT}{where} AND ({' OR '.join(like_clauses)}) LIMIT ?"
    rows = connection.execute(sql, params + like_params + [max(pool * 4, 200)]).fetchall()
    return [dict(row) for row in rows], ranks


def _semantic_candidates(
    connection: sqlite3.Connection,
    embedder: EMBEDDER,
    query: str,
    where: str,
    params: list[Any],
) -> tuple[list[dict[str, Any]], dict[str, float]]:
    """Brute-force cosine over eligible passages using the injected embedder."""
    rows = connection.execute(f"{_SELECT}{where} LIMIT 1000", params).fetchall()
    if not rows:
        return [], {}
    candidates = [dict(row) for row in rows]
    try:
        vectors = embedder([query] + [row["text"] for row in candidates])
    except Exception:
        return candidates, {}
    if not vectors or len(vectors) != len(candidates) + 1:
        return candidates, {}
    query_vector = vectors[0]
    scores: dict[str, float] = {}
    for row, vector in zip(candidates, vectors[1:]):
        scores[str(row["passage_id"])] = _cosine(query_vector, vector)
    return candidates, scores


def _dedup(ranked: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge identical/contained passages, keeping every source id in ``also_found_in``."""
    kept: list[dict[str, Any]] = []
    for candidate in ranked:
        text_lower = " ".join(str(candidate["text"]).split()).lower()
        duplicate_of: dict[str, Any] | None = None
        for existing in kept:
            if candidate["text_sha256"] == existing["text_sha256"]:
                duplicate_of = existing
                break
            other_lower = " ".join(str(existing["text"]).split()).lower()
            if not text_lower or not other_lower:
                continue
            shorter, longer = (
                (text_lower, other_lower)
                if len(text_lower) <= len(other_lower)
                else (other_lower, text_lower)
            )
            if len(shorter) >= 80 and len(shorter) >= 0.8 * len(longer) and shorter in longer:
                duplicate_of = existing
                break
        if duplicate_of is None:
            candidate = dict(candidate)
            candidate["also_found_in"] = []
            kept.append(candidate)
        else:
            duplicate_of["also_found_in"].append(
                {
                    "document_id": candidate["document_id"],
                    "version_id": candidate["version_id"],
                    "passage_id": candidate["passage_id"],
                    "source_id": candidate["source_id"],
                    "authority_tier": candidate["authority_tier"],
                    "score": candidate["score"],
                }
            )
    return kept


def build_context(
    connection: sqlite3.Connection,
    query: str,
    *,
    requested_date: str | None = None,
    jurisdiction: str | None = None,
    min_tier: str | None = None,
    stream: str | None = None,
    doc_type: str | None = None,
    source_id: str | None = None,
    allowed_sources: Iterable[str] | None = None,
    status: str | None = None,
    k: int = 8,
    max_chars: int = DEFAULT_MAX_CONTEXT_CHARS,
    embedder: EMBEDDER | None = None,
    pool: int = 40,
    trace: bool = True,
    trace_id: str | None = None,
    now: str | None = None,
) -> dict[str, Any]:
    """Run hybrid retrieval and return the bounded context bundle (spec §6.4)."""
    started = time.perf_counter()
    stamp = now or utc_now()
    clean_query = str(query or "").strip()
    tokens = _tokens(clean_query)
    phrase = _phrase(clean_query)
    top_k = max(1, int(k))
    limit_chars = max(200, int(max_chars))
    pool_size = max(top_k * 4, int(pool))

    where, params = _filter_clause(
        requested_date=requested_date,
        jurisdiction=jurisdiction,
        min_tier=min_tier,
        stream=stream,
        doc_type=doc_type,
        source_id=source_id,
        allowed_sources=allowed_sources,
        status=status,
    )

    use_fts = _ensure_fts(connection)
    if use_fts:
        try:
            sync_fts(connection)
        except sqlite3.OperationalError:
            use_fts = False

    lexical_rows: list[dict[str, Any]] = []
    ranks: dict[str, float] = {}
    if tokens:
        lexical_rows, ranks = _lexical_candidates(
            connection, tokens, where, params, use_fts=use_fts, pool=pool_size
        )

    semantic_scores: dict[str, float] = {}
    semantic_enabled = embedder is not None and bool(tokens)
    by_id: dict[str, dict[str, Any]] = {
        str(row["passage_id"]): row for row in lexical_rows
    }
    if semantic_enabled:
        sem_rows, semantic_scores = _semantic_candidates(
            connection, embedder, clean_query, where, params
        )
        for row in sem_rows:
            by_id.setdefault(str(row["passage_id"]), row)
        sem_ids = sorted(
            semantic_scores, key=lambda pid: semantic_scores.get(pid, 0.0), reverse=True
        )[:pool_size]
        for pid in sem_ids:
            if semantic_scores.get(pid, 0.0) <= 0.0:
                break
            if pid not in by_id:
                extra = connection.execute(
                    f"{_SELECT} WHERE p.passage_id = ?", (pid,)
                ).fetchone()
                if extra is not None:
                    by_id[pid] = dict(extra)

    scored: list[dict[str, Any]] = []
    for pid, row in by_id.items():
        coverage, title_coverage, matched = _coverage(
            tokens, row["text"], row["section_ref"], row["title"]
        )
        semantic = max(0.0, min(1.0, semantic_scores.get(pid, 0.0))) if semantic_enabled else 0.0
        if coverage <= 0.0 and title_coverage <= 0.0 and semantic <= 0.0:
            continue
        haystack = f"{row['text']}\n{row['section_ref']}".lower()
        if phrase and phrase in haystack:
            exactness = 1.0
        elif coverage >= 1.0:
            exactness = 0.6
        else:
            exactness = 0.2 * coverage
        authority = authority_score(row.get("authority_tier"))
        temporal = 1.0 if requested_date else 0.5
        lexical = min(1.0, coverage + 0.15 * title_coverage + 0.1 * ranks.get(pid, 0.0))
        if coverage <= 0.0 and semantic <= 0.0:
            lexical = min(lexical, 0.15 * title_coverage + 0.1 * ranks.get(pid, 0.0))
        score = (
            0.45 * lexical
            + 0.15 * semantic
            + 0.20 * authority
            + 0.10 * temporal
            + 0.10 * exactness
        )
        row = dict(row)
        row["score"] = round(score, 6)
        row["score_breakdown"] = {
            "lexical": round(lexical, 4),
            "semantic": round(semantic, 4),
            "authority": authority,
            "temporal": temporal,
            "exactness": round(exactness, 4),
            "matched_tokens": matched,
            "query_tokens": len(tokens),
            "title_coverage": round(title_coverage, 4),
            "bm25": round(ranks.get(pid, 0.0), 4),
        }
        scored.append(row)

    scored.sort(
        key=lambda item: (
            -float(item["score"]),
            {"A": 0, "B": 1, "C": 2}.get(str(item.get("authority_tier")), 3),
            str(item["document_id"]),
            int(item["ordinal"]),
        )
    )
    deduped = _dedup(scored[: max(pool_size, top_k * 4)])
    selected = deduped[:top_k]

    used_chars = 0
    results: list[dict[str, Any]] = []
    context_truncated = False
    omitted = 0
    for index, item in enumerate(selected):
        text = str(item["text"])
        remaining = limit_chars - used_chars
        if len(text) > remaining:
            if remaining < 120:
                context_truncated = True
                omitted = len(selected) - index
                break
            context_truncated = True
            snippet = text[:remaining].rstrip()
        else:
            snippet = text
        used_chars += len(snippet)
        source_label = item.get("source_name") or item.get("source_id") or ""
        ref = item.get("section_ref") or ""
        citation = (
            f"{source_label} | {item.get('title') or item.get('canonical_url') or ''}"
            f"{' | ' + ref if ref else ''} | chars {item['char_start']}-{item['char_end']}"
            f" | sha256:{str(item['text_sha256'])[:12]}"
        )
        results.append(
            {
                "passage_id": item["passage_id"],
                "document_id": item["document_id"],
                "version_id": item["version_id"],
                "version_number": item["version_number"],
                "document_sha256": item["document_sha256"],
                "source_id": item["source_id"],
                "source_name": item["source_name"],
                "authority_tier": item["authority_tier"],
                "primary_evidence": bool(item["primary_evidence"]),
                "rights_status": item["rights_status"],
                "title": item["title"],
                "doc_type": item["doc_type"],
                "issuer": item["issuer"],
                "jurisdiction": item["jurisdiction"],
                "language": item["language"],
                "stream": item["stream"],
                "kind": item["kind"],
                "section_ref": item["section_ref"],
                "page_no": item["page_no"],
                "paragraph_no": item["paragraph_no"],
                "char_start": item["char_start"],
                "char_end": item["char_end"],
                "char_count": item["char_count"],
                "text_sha256": item["text_sha256"],
                "text": snippet,
                "truncated": snippet != text,
                "canonical_url": item["canonical_url"],
                "retrieval_url": item["retrieval_url"],
                "retrieved_at": item["retrieved_at"],
                "published_at": item["published_at"],
                "effective_from": item["effective_from"],
                "effective_to": item["effective_to"],
                "score": item["score"],
                "score_breakdown": item["score_breakdown"],
                "also_found_in": item.get("also_found_in", []),
                "citation": citation,
            }
        )

    trace_id = trace_id or ("rtv_" + uuid.uuid4().hex[:16])
    duration_ms = round((time.perf_counter() - started) * 1000.0, 3)
    filters = {
        "requested_date": requested_date,
        "jurisdiction": jurisdiction,
        "min_tier": min_tier,
        "stream": stream,
        "doc_type": doc_type,
        "source_id": source_id,
        "allowed_sources": list(allowed_sources) if allowed_sources is not None else None,
        "status": status or "active",
        "k": top_k,
        "max_chars": limit_chars,
    }
    evidence_sufficient = bool(results)
    bundle: dict[str, Any] = {
        "query": clean_query,
        "filters": filters,
        "results": results,
        "result_count": len(results),
        "lexical_count": len(lexical_rows),
        "semantic": bool(semantic_enabled),
        "evidence_sufficient": evidence_sufficient,
        "abstain": not evidence_sufficient,
        "insufficient_reason": (
            ""
            if evidence_sufficient
            else "no passage matched the query under the applied hard filters"
        ),
        "context_chars": used_chars,
        "max_context_chars": limit_chars,
        "context_truncated": context_truncated,
        "omitted_results": omitted,
        "answer_policy": ANSWER_POLICY,
        "trace_id": trace_id,
        "created_at": stamp,
        "duration_ms": duration_ms,
    }
    if trace:
        connection.execute(
            """
            INSERT INTO retrieval_traces(
                trace_id, query, filters_json, result_ids_json, result_count,
                lexical_count, semantic, duration_ms, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                trace_id,
                clean_query,
                json.dumps(filters, sort_keys=True),
                json.dumps([item["passage_id"] for item in results]),
                len(results),
                len(lexical_rows),
                1 if semantic_enabled else 0,
                duration_ms,
                stamp,
            ),
        )
        connection.commit()
    return bundle


def search(connection: sqlite3.Connection, query: str, **kwargs: Any) -> dict[str, Any]:
    """Alias of :func:`build_context` (the public search entry point)."""
    return build_context(connection, query, **kwargs)


def get_trace(connection: sqlite3.Connection, trace_id: str) -> dict[str, Any] | None:
    """Return one stored retrieval trace or ``None``."""
    row = connection.execute(
        "SELECT * FROM retrieval_traces WHERE trace_id = ?", (str(trace_id or ""),)
    ).fetchone()
    if row is None:
        return None
    data = dict(row)
    try:
        data["filters"] = json.loads(data.pop("filters_json", "{}") or "{}")
    except ValueError:
        data["filters"] = {}
    try:
        data["result_ids"] = json.loads(data.pop("result_ids_json", "[]") or "[]")
    except ValueError:
        data["result_ids"] = []
    data["semantic"] = bool(data.get("semantic"))
    return data


def latest_traces(connection: sqlite3.Connection, limit: int = 20) -> list[dict[str, Any]]:
    """Most recent traces, newest first."""
    rows = connection.execute(
        "SELECT trace_id FROM retrieval_traces ORDER BY created_at DESC, trace_id DESC LIMIT ?",
        (int(limit),),
    ).fetchall()
    return [trace for trace in (get_trace(connection, row[0]) for row in rows) if trace]


def validate_claims(
    connection: sqlite3.Connection,
    claims: Iterable[dict[str, Any]],
) -> dict[str, Any]:
    """Check that every claim maps to existing passages (and optionally a verbatim quote).

    Each claim is ``{"claim": str, "passage_ids": [...], "quote": str (optional),
    "trace_id": str (optional)}``. A claim is supported when it names at least one
    passage that exists; when ``trace_id`` is given the passage must also be one of that
    trace's returned results; when ``quote`` is given it must appear verbatim (whitespace
    normalised) inside one of the named passages.
    """
    checked = 0
    supported = 0
    unsupported: list[dict[str, Any]] = []
    results: list[dict[str, Any]] = []
    for raw in claims or []:
        checked += 1
        claim_text = str(raw.get("claim", "") or "")
        passage_ids = [str(pid) for pid in (raw.get("passage_ids") or []) if str(pid)]
        quote = str(raw.get("quote", "") or "")
        trace_id = str(raw.get("trace_id", "") or "")
        reasons: list[str] = []
        matched_passages: list[dict[str, Any]] = []
        if not passage_ids:
            reasons.append("no passage referenced")
        allowed_ids: set[str] | None = None
        if trace_id:
            trace = get_trace(connection, trace_id)
            if trace is None:
                reasons.append(f"unknown trace {trace_id}")
            else:
                allowed_ids = set(trace["result_ids"])
        for pid in passage_ids:
            row = connection.execute(
                "SELECT passage_id, document_id, version_id, text, text_sha256"
                " FROM passages WHERE passage_id = ?",
                (pid,),
            ).fetchone()
            if row is None:
                reasons.append(f"unknown passage {pid}")
                continue
            if allowed_ids is not None and pid not in allowed_ids:
                reasons.append(f"passage {pid} was not returned by trace {trace_id}")
                continue
            if quote:
                normalized_quote = " ".join(quote.split()).lower()
                normalized_text = " ".join(str(row["text"]).split()).lower()
                if normalized_quote not in normalized_text:
                    reasons.append(f"quote not found verbatim in passage {pid}")
                    continue
            matched_passages.append(dict(row))
        ok = not reasons and bool(matched_passages)
        if ok:
            supported += 1
        else:
            unsupported.append({"claim": claim_text, "reasons": reasons})
        results.append(
            {
                "claim": claim_text,
                "supported": ok,
                "passage_ids": [item["passage_id"] for item in matched_passages],
                "reasons": reasons,
            }
        )
    return {
        "valid": not unsupported,
        "checked": checked,
        "supported": supported,
        "unsupported": unsupported,
        "unsupported_rate": round(
            (len(unsupported) / checked) if checked else 0.0, 4
        ),
        "claims": results,
    }


def _print_human(bundle: dict[str, Any]) -> None:
    print(f"[retrieval] query={bundle['query']!r} results={bundle['result_count']}")
    if bundle["abstain"]:
        print(f"  abstain: {bundle['insufficient_reason']}")
    for item in bundle["results"]:
        print(
            f"  {item['score']:.3f} {item['citation']}\n"
            f"    {item['text'][:160]!r}"
        )


def main(argv: list[str] | None = None) -> int:
    from lexbrief.config import Settings
    from lexbrief.storage.repo import connect
    from lexbrief.storage.schema import initialize_schema

    parser = argparse.ArgumentParser(description="Hybrid passage retrieval (spec §6.4)")
    parser.add_argument("--query", required=True)
    parser.add_argument("--requested-date", dest="requested_date")
    parser.add_argument("--jurisdiction")
    parser.add_argument("--min-tier", dest="min_tier")
    parser.add_argument("--stream")
    parser.add_argument("--doc-type", dest="doc_type")
    parser.add_argument("--source")
    parser.add_argument("--k", type=int, default=8)
    parser.add_argument("--max-chars", dest="max_chars", type=int, default=6000)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    connection = connect(settings.database_file)
    try:
        initialize_schema(connection)
        bundle = search(
            connection,
            args.query,
            requested_date=args.requested_date,
            jurisdiction=args.jurisdiction,
            min_tier=args.min_tier,
            stream=args.stream,
            doc_type=args.doc_type,
            source_id=args.source,
            k=args.k,
            max_chars=args.max_chars,
        )
    finally:
        connection.close()
    if args.json:
        print(json.dumps(bundle, sort_keys=True, ensure_ascii=False))
    else:
        _print_human(bundle)
    return 0 if not bundle["abstain"] else 3


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
