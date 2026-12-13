"""The claim-level evidence ledger: what the piece asserts, what supports it, how sure we are.

Six statuses, straight from the project brief, and they are *derived* rather than asserted:

``unverified``
    No citation is linked, or nothing was checked. This is where every claim starts.
``partially_verified``
    Something supports it and the support is imperfect — a near-verbatim quote, one party of a
    cause title, the number without the provision word.
``verified``
    At least one supporting link whose text is present verbatim in a stored source, and nothing
    contradicts it.
``conflicting``
    The ledger holds both a supporting and a contradicting link. The disagreement *is* the
    finding; settling it is a human decision.
``outdated``
    Explicitly marked, because the material is old. Nothing here decides that on its own — an
    event date is not proof that a claim stopped being true.
``requires_human_review``
    A legal identifier inside the claim could not be found in the sources, or the owner put it
    on hold. Automation may enter this state; only the owner may leave it.

The two rules the rest of the module protects:

1. **A claim may only be as strong as the check that supports it.** :func:`derive_status` is
   pure and weighs the worst evidence, so a status can never be lifted by wishing.
2. **The owner's word outranks the machine.** A rationale beginning ``owner:`` marks a manual
   decision; recomputation reports that it left that claim alone instead of overwriting it.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any, Iterable, Mapping

from lexbrief.evidence import identifiers
from lexbrief.evidence.text import fold, overlap, tokens

KIND_FACTUAL = "factual"
KIND_NUMERIC = "numeric"
KIND_QUOTE = "quote"
KIND_LEGAL = "legal"
KIND_UNCERTAIN = "uncertain"
KIND_ANALYSIS = "analysis"
KIND_ALLEGATION = "allegation"
KINDS = (
    KIND_FACTUAL,
    KIND_NUMERIC,
    KIND_QUOTE,
    KIND_LEGAL,
    KIND_UNCERTAIN,
    KIND_ANALYSIS,
    KIND_ALLEGATION,
)

STATUS_UNVERIFIED = "unverified"
STATUS_PARTIALLY_VERIFIED = "partially_verified"
STATUS_VERIFIED = "verified"
STATUS_CONFLICTING = "conflicting"
STATUS_OUTDATED = "outdated"
STATUS_REQUIRES_HUMAN_REVIEW = "requires_human_review"
CLAIM_STATUSES = (
    STATUS_UNVERIFIED,
    STATUS_PARTIALLY_VERIFIED,
    STATUS_VERIFIED,
    STATUS_CONFLICTING,
    STATUS_OUTDATED,
    STATUS_REQUIRES_HUMAN_REVIEW,
)

#: Weaker first. Only :func:`derive_status` moves a claim along this axis automatically.
_STRENGTH = {
    STATUS_UNVERIFIED: 0,
    STATUS_PARTIALLY_VERIFIED: 1,
    STATUS_VERIFIED: 2,
}

#: Exception states outrank the strength axis: they are instructions to a person, not scores.
_OVERRIDE_STATUSES = (STATUS_CONFLICTING, STATUS_REQUIRES_HUMAN_REVIEW, STATUS_OUTDATED)

#: Every status that means "a person should look at this claim" -- which is to say, all of them but
#: ``verified``. Derived rather than spelled so a future status arrives weak: an unrecognised state
#: shows up on the reviewer's list instead of quietly counting as settled. :meth:`EvidenceLedger
#: .weak_claims` filters on this set and the panel tallies on it, which is the only reason the
#: number on a card and the rows under it mean the same thing.
WEAK_STATUSES: tuple[str, ...] = tuple(s for s in CLAIM_STATUSES if s != STATUS_VERIFIED)

#: Every ``verification_status`` a citation row may carry.
CITATION_UNVERIFIED = "unverified"
CITATION_VERIFIED = "verified"
CITATION_PARTIAL = "partial"
CITATION_NOT_FOUND = "not_found"
CITATION_STATUSES = (
    CITATION_UNVERIFIED,
    CITATION_VERIFIED,
    CITATION_PARTIAL,
    CITATION_NOT_FOUND,
)

SUPPORTS = "supports"
CONTRADICTS = "contradicts"
CONTEXT = "context"
SUPPORTS_SET = (SUPPORTS, CONTRADICTS, CONTEXT)

#: Methods that count as verbatim. A status of ``verified`` has to come from one of these.
EXACT_METHODS = frozenset({"exact-text-match", "exact-text", "provision-phrase", "stored-url"})

#: The prefix that makes a rationale the owner's, not the ledger's.
OWNER_PREFIX = "owner:"

_MAX_TEXT = 2000


class EvidenceError(RuntimeError):
    """A ledger operation that would write something this build cannot justify."""


# -- the quote-level check -------------------------------------------------


def verify_quote(quote: str, source_text: str) -> dict[str, Any]:
    """Are these words actually in that source?

    ``verified`` is the only answer that lets a quotation keep its quotation marks.
    ``partial`` means the sense is there and the wording is not, which is a fix-the-quote
    problem rather than a kill-the-story problem.
    """
    needle = fold(quote)
    haystack = fold(source_text)
    if not needle or not haystack:
        return {"status": CITATION_UNVERIFIED, "method": "", "share": 0.0, "snippet": ""}
    if needle in haystack:
        return {
            "status": CITATION_VERIFIED,
            "method": "exact-text-match",
            "share": 1.0,
            "snippet": window(haystack, needle),
        }
    share = overlap(quote, source_text)
    if share >= 0.75:
        return {
            "status": CITATION_PARTIAL,
            "method": "token-overlap",
            "share": round(share, 3),
            "snippet": window(haystack, " ".join(tokens(quote)[:6])),
        }
    return {
        "status": CITATION_NOT_FOUND,
        "method": "absent",
        "share": round(share, 3),
        "snippet": "",
    }


def window(haystack: str, needle: str, *, radius: int = 90) -> str:
    """A slice of the folded source around the match, so a reader can see it without opening
    the article."""
    index = haystack.find(needle)
    if index < 0:
        return ""
    start = max(0, index - radius)
    end = min(len(haystack), index + len(needle) + radius)
    return f"…{haystack[start:end].strip()}…"


def match_sources(
    sources: Iterable[Mapping[str, Any]], text: str
) -> list[dict[str, Any]]:
    """Which stored sources carry this claim's words, and how exactly.

    Split out of the writer so a dry run can answer "what status would this claim get?" without
    touching the database. Matching is against title + summary + body, because an extraction
    stage often quotes a headline; the citation row still stores the article body as its
    ``source_text``, so a headline-only match reads as ``exact-text-match`` here and as a partial
    quote there. That is the honest reading: the words are in the record, not necessarily in the
    paragraph.
    """
    needle = fold(text)
    matches: list[dict[str, Any]] = []
    if not needle:
        return matches
    for source in sources:
        haystack = fold(
            " ".join(
                str(source.get(key) or "") for key in ("title", "summary", "cleaned_text")
            )
        )
        if not haystack:
            continue
        if needle in haystack:
            method = "exact-text-match"
        elif overlap(text, haystack) >= 0.85:
            method = "token-overlap"
        else:
            continue
        source_text = str(source.get("cleaned_text") or "")
        matches.append(
            {
                "article_id": str(source.get("article_id") or ""),
                "url": str(source.get("url") or ""),
                "title": str(source.get("title") or ""),
                "source": str(source.get("source") or ""),
                "domain": str(source.get("domain") or ""),
                "published_at": str(source.get("published_at") or ""),
                "retrieved_at": str(source.get("fetched_at") or ""),
                "source_text": source_text,
                "method": method,
                "locator": _first_locator(needle, haystack),
                "quote_status": verify_quote(text, source_text)["status"],
            }
        )
    return matches


def derive_status(
    claim_kind: str,
    links: Iterable[Mapping[str, Any]],
    *,
    identifier_findings: Iterable[Mapping[str, Any]] = (),
    current: str = STATUS_UNVERIFIED,
    corpus_empty: bool = False,
) -> tuple[str, str]:
    """The strongest status the evidence supports, plus the one-line reason for the record.

    Pure on purpose: the same links and findings must give the same answer next month, so a
    stored report can be re-read and still mean what it said.

    ``corpus_empty`` keeps the two kinds of "nothing found" apart. With no stored text to
    compare against, absence is ignorance and the claim stays ``unverified``; with material on
    hand that does not contain the quoted words, absence is evidence, and a quote nobody sourced
    is the one thing this pipeline must not publish on the model's word alone.
    """
    rows = [dict(link) for link in links]
    findings = [dict(finding) for finding in identifier_findings]
    supporting = [row for row in rows if str(row.get("support")) == SUPPORTS]
    contradicting = [row for row in rows if str(row.get("support")) == CONTRADICTS]

    unmatched = [
        row
        for row in findings
        if row.get("status") == identifiers.STATUS_UNMATCHED
        and row.get("severity", "fabrication_risk") == "fabrication_risk"
    ]
    weak = [
        row
        for row in findings
        if row.get("status") in {identifiers.STATUS_WEAK, identifiers.STATUS_UNCHECKED}
    ]

    if contradicting and supporting:
        return (
            STATUS_CONFLICTING,
            f"{len(supporting)} supporting and {len(contradicting)} contradicting citation(s) "
            "are recorded; the disagreement stands until a person settles it",
        )
    quoted_words_missing = claim_kind == KIND_QUOTE and any(
        row.get("status") == identifiers.STATUS_UNMATCHED for row in findings
    )
    if unmatched or quoted_words_missing:
        names = ", ".join(sorted({str(row.get("kind")) for row in unmatched}) or ["quoted words"])
        return (
            STATUS_REQUIRES_HUMAN_REVIEW,
            f"this {claim_kind} claim rests on something not present in the stored sources "
            f"({names})",
        )

    if not supporting:
        if current in _OVERRIDE_STATUSES:
            return current, "held as recorded; no supporting citation was added or removed"
        if claim_kind == KIND_QUOTE and not corpus_empty:
            return (
                STATUS_REQUIRES_HUMAN_REVIEW,
                "no stored source contains these quoted words, so the attribution rests on the "
                "model rather than on the article",
            )
        return STATUS_UNVERIFIED, "no citation supports this claim yet"

    exact = [row for row in supporting if _is_exact(row)]
    if exact and not weak:
        return (
            STATUS_VERIFIED,
            f"present verbatim in {len(exact)} stored source(s)"
            + (", identifiers all grounded" if findings else ", no identifiers to check"),
        )
    if exact:
        return (
            STATUS_PARTIALLY_VERIFIED,
            "the text is present verbatim, but "
            f"{len(weak)} identifier(s) matched only loosely or had nothing to match against",
        )
    return (
        STATUS_PARTIALLY_VERIFIED,
        f"supported by {len(supporting)} citation(s) at a partial match, not a verbatim one",
    )


def strength(status: str) -> int:
    """Weaker first. Exception states rank below every ordinary one: they need a person.

    Used to order what a report shows first, so the owner reads the held claims before the
    merely unverified ones.
    """
    if status in _OVERRIDE_STATUSES:
        return -1
    return _STRENGTH.get(status, 0)


def _is_exact(link: Mapping[str, Any]) -> bool:
    return str(link.get("method") or "") in EXACT_METHODS or str(
        link.get("citation_verification_status") or ""
    ) == CITATION_VERIFIED


def claim_id_for(item_id: str, kind: str, text: str) -> str:
    """Stable id for one claim, so a second pass cannot invent a duplicate."""
    digest = hashlib.sha256(
        "|".join((str(item_id), str(kind), fold(text)[:_MAX_TEXT])).encode("utf-8")
    ).hexdigest()
    return f"clm_{digest[:16]}"


def citation_id_for(url: str) -> str:
    digest = hashlib.sha256(identifiers.normalise_url(url).encode("utf-8")).hexdigest()
    return f"cit_{digest[:16]}"


# -- the ledger ------------------------------------------------------------


class EvidenceLedger:
    """The only writer for ``evidence_claims``, ``citations`` and ``evidence_links``."""

    def __init__(self, connection: sqlite3.Connection, *, now: str = "") -> None:
        self.conn = connection
        self._now = str(now or "")
        #: Rows this instance actually created, counted at the insert rather than inferred
        #: from a total that other writers may have touched.
        self.tally: dict[str, int] = {"claims": 0, "citations": 0, "links": 0}

    # -- plumbing ----------------------------------------------------------

    def timestamp(self) -> str:
        if self._now:
            return self._now
        from lexbrief.storage.repo import utc_now

        return utc_now()

    def _fetch(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        return [dict(row) for row in self.conn.execute(sql, tuple(params)).fetchall()]

    def _one(self, sql: str, params: Iterable[Any] = ()) -> dict[str, Any] | None:
        return next(iter(self._fetch(sql, params)), None)

    # -- citations ---------------------------------------------------------

    def add_citation(
        self,
        url: str,
        *,
        article_id: str = "",
        title: str = "",
        source: str = "",
        domain: str = "",
        publisher: str = "",
        published_at: str = "",
        quote: str = "",
        locator: str = "",
        source_text: str = "",
        retrieved_at: str = "",
        notes: str = "",
    ) -> dict[str, Any]:
        """Insert or update one citation, with the quote-level check already applied.

        A citation is a source record, not prose: ``verification_status`` is the outcome of
        comparing ``quote`` against text this machine stores for that source. With no quote to
        compare it stays ``unverified`` rather than defaulting to something flattering.
        """
        normalised = identifiers.normalise_url(url)
        if not normalised:
            raise EvidenceError("a citation needs a URL to be identifiable")
        if quote:
            check = verify_quote(quote, source_text)
        else:
            check = {"status": CITATION_UNVERIFIED, "method": "", "share": 0.0, "snippet": ""}
        now = self.timestamp()
        existing = self._one("SELECT citation_id FROM citations WHERE url = ?", (normalised,))
        if existing is not None:
            self.conn.execute(
                """
                UPDATE citations
                   SET article_id = COALESCE(NULLIF(?, ''), article_id),
                       title = CASE WHEN ? <> '' THEN ? ELSE title END,
                       source = CASE WHEN ? <> '' THEN ? ELSE source END,
                       domain = CASE WHEN ? <> '' THEN ? ELSE domain END,
                       publisher = CASE WHEN ? <> '' THEN ? ELSE publisher END,
                       published_at = CASE WHEN ? <> '' THEN ? ELSE published_at END,
                       quote = CASE WHEN ? <> '' THEN ? ELSE quote END,
                       locator = CASE WHEN ? <> '' THEN ? ELSE locator END,
                       retrieved_at = CASE WHEN ? <> '' THEN ? ELSE retrieved_at END,
                       verification_status = ?,
                       notes = CASE WHEN ? <> '' THEN ? ELSE notes END
                 WHERE url = ?
                """,
                (
                    article_id,
                    title, title,
                    source, source,
                    domain, domain,
                    publisher, publisher,
                    published_at, published_at,
                    quote[:_MAX_TEXT], quote[:_MAX_TEXT],
                    locator, locator,
                    retrieved_at, retrieved_at,
                    check["status"],
                    notes, notes,
                    normalised,
                ),
            )
            created = False
        else:
            citation_id = citation_id_for(normalised)
            self.conn.execute(
                """
                INSERT INTO citations (
                    citation_id, url, source, domain, title, publisher, published_at,
                    article_id, locator, quote, retrieved_at, verification_status, notes,
                    created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    citation_id, normalised, source, domain, title, publisher, published_at,
                    article_id or None, locator, quote[:_MAX_TEXT], retrieved_at,
                    check["status"], notes, now,
                ),
            )
            self.tally["citations"] += 1
            created = True
        return {
            "citation_id": citation_id_for(normalised),
            "url": normalised,
            "verification_status": check["status"],
            "method": check["method"],
            "created": created,
        }

    def citation_for_url(self, url: str) -> dict[str, Any] | None:
        normalised = identifiers.normalise_url(url)
        if not normalised:
            return None
        return self._one("SELECT * FROM citations WHERE url = ?", (normalised,))

    def citations_for_item(self, item_id: str) -> list[dict[str, Any]]:
        """Citations this item's claims actually point at."""
        return self._fetch(
            """
            SELECT DISTINCT c.* FROM citations c
              JOIN evidence_links l ON l.citation_id = c.citation_id
              JOIN evidence_claims k ON k.claim_id = l.claim_id
             WHERE k.item_id = ?
            ORDER BY c.url
            """,
            (item_id,),
        )

    # -- claims ------------------------------------------------------------

    def claim(self, claim_id: str) -> dict[str, Any] | None:
        return self._one("SELECT * FROM evidence_claims WHERE claim_id = ?", (claim_id,))

    def require(self, claim_id: str) -> dict[str, Any]:
        row = self.claim(claim_id)
        if row is None:
            raise EvidenceError(f"no claim {claim_id}")
        return row

    def claims_for(self, item_id: str = "", *, status: str = "") -> list[dict[str, Any]]:
        clauses = []
        params: list[Any] = []
        if item_id:
            clauses.append("item_id = ?")
            params.append(item_id)
        if status:
            clauses.append("status = ?")
            params.append(status)
        sql = "SELECT * FROM evidence_claims"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        return self._fetch(sql + " ORDER BY created_at, claim_id", params)

    def add_claim(
        self,
        *,
        item_id: str,
        text: str,
        kind: str = KIND_FACTUAL,
        dossier_id: str = "",
        status: str = "",
        rationale: str = "",
        confidence: float | None = None,
        created_at: str = "",
    ) -> dict[str, Any]:
        """Insert one claim, or return the existing row for the same wording.

        Idempotent through :func:`claim_id_for`, so a backfill over a database someone is
        actively using cannot double the ledger.
        """
        statement = str(text or "").strip()
        if not statement:
            raise EvidenceError("a claim needs text")
        if kind not in KINDS:
            raise EvidenceError(f"unknown claim kind {kind!r}")
        final_status = status or STATUS_UNVERIFIED
        if final_status not in CLAIM_STATUSES:
            raise EvidenceError(f"unknown claim status {final_status!r}")
        item = self._one("SELECT item_id FROM content_items WHERE item_id = ?", (item_id,))
        if item is None:
            raise EvidenceError(f"no content item {item_id} to attach a claim to")
        claim_id = claim_id_for(item_id, kind, statement)
        existing = self.claim(claim_id)
        if existing is not None:
            return {"claim_id": claim_id, "created": False, "status": str(existing["status"])}
        now = self.timestamp()
        self.conn.execute(
            """
            INSERT INTO evidence_claims (
                claim_id, item_id, dossier_id, text, kind, status, confidence, rationale,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                claim_id, item_id, dossier_id or None, statement[:_MAX_TEXT], kind,
                final_status, 0.0 if confidence is None else float(confidence), rationale,
                created_at or now, now,
            ),
        )
        self.tally["claims"] += 1
        return {"claim_id": claim_id, "created": True, "status": final_status}

    def set_status(
        self, claim_id: str, status: str, *, reason: str, actor: str = "owner"
    ) -> dict[str, Any]:
        """A manual status change. Needs a reason, and records who made it."""
        if status not in CLAIM_STATUSES:
            raise EvidenceError(f"unknown claim status {status!r}")
        if not str(reason or "").strip():
            raise EvidenceError(
                "a manual status change needs a reason: the ledger has to say why"
            )
        self.require(claim_id)
        # One marker, always at the front: :meth:`is_manual` reads the prefix, and a reason the
        # owner typed starting with the word "owner:" would otherwise stack markers
        # ("owner: owner: owner: …") until the record looked like a mistake, which it was.
        text = str(reason).strip()
        while text.lower().startswith(OWNER_PREFIX):
            text = text[len(OWNER_PREFIX) :].strip()
        note = f"{OWNER_PREFIX} {text} — recorded by {actor}"
        self.conn.execute(
            "UPDATE evidence_claims SET status = ?, rationale = ?, updated_at = ?"
            " WHERE claim_id = ?",
            (status, note[:_MAX_TEXT], self.timestamp(), claim_id),
        )
        return {"claim_id": claim_id, "status": status, "manual": True}

    def is_manual(self, claim_id: str) -> bool:
        row = self.claim(claim_id)
        return bool(row) and str(row.get("rationale") or "").startswith(OWNER_PREFIX)

    def set_outdated(self, claim_id: str, *, reason: str, actor: str = "owner") -> dict[str, Any]:
        """The one ``outdated`` path: an explicit human judgement, never a date heuristic."""
        return self.set_status(claim_id, STATUS_OUTDATED, reason=reason, actor=actor)

    # -- links -------------------------------------------------------------

    def link(
        self,
        *,
        claim_id: str,
        citation_id: str,
        support: str = SUPPORTS,
        quote: str = "",
        locator: str = "",
        method: str = "",
    ) -> dict[str, Any]:
        """Attach a citation to a claim, recording how the match was made.

        ``method`` is not decoration: ``exact-text-match`` and ``token-overlap`` mean different
        things to a reader deciding whether to publish, and a status derived later has to be
        able to tell them apart.
        """
        if support not in SUPPORTS_SET:
            raise EvidenceError(f"unknown support kind {support!r}")
        self.require(claim_id)
        citation = self._one(
            "SELECT citation_id, verification_status FROM citations WHERE citation_id = ?",
            (citation_id,),
        )
        if citation is None:
            raise EvidenceError(f"no citation {citation_id} to link")
        now = self.timestamp()
        row = self._one(
            "SELECT link_id FROM evidence_links"
            " WHERE claim_id = ? AND citation_id = ? AND locator = ?",
            (claim_id, citation_id, locator),
        )
        if row is not None:
            self.conn.execute(
                "UPDATE evidence_links SET support = ?, quote = ?, method = ? WHERE link_id = ?",
                (support, quote[:_MAX_TEXT], method, row["link_id"]),
            )
            return {
                "link_id": row["link_id"],
                "created": False,
                "support": support,
                "citation_verification_status": str(citation["verification_status"]),
            }
        cursor = self.conn.execute(
            """
            INSERT INTO evidence_links (
                claim_id, citation_id, support, quote, locator, method, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (claim_id, citation_id, support, quote[:_MAX_TEXT], locator, method, now),
        )
        self.tally["links"] += 1
        return {
            "link_id": cursor.lastrowid,
            "created": True,
            "support": support,
            "citation_verification_status": str(citation["verification_status"]),
        }

    def links_for(self, claim_id: str) -> list[dict[str, Any]]:
        """A claim's links with their citation status, for :func:`derive_status`."""
        return self._fetch(
            """
            SELECT l.*, c.verification_status AS citation_verification_status, c.url
              FROM evidence_links l
              JOIN citations c ON c.citation_id = l.citation_id
             WHERE l.claim_id = ?
             ORDER BY c.url
            """,
            (claim_id,),
        )

    # -- verification ------------------------------------------------------

    def sources_for_item(self, item_id: str) -> list[dict[str, Any]]:
        """The stored articles behind an item, with the text the checks compare against."""
        return self._fetch(
            """
            SELECT a.article_id, a.url, a.canonical_url, a.title, a.summary, a.source,
                   a.domain, a.published_at, a.cleaned_text, a.fetched_at
              FROM content_items i
              JOIN event_sources es ON es.event_id = i.event_id
              JOIN articles a ON a.article_id = es.article_id
             WHERE i.item_id = ?
             ORDER BY a.article_id
            """,
            (item_id,),
        )

    def verify_claim(self, claim_id: str, *, create_links: bool = True) -> dict[str, Any]:
        """Re-check one claim against its item's stored sources and recompute its status.

        Two halves, and both have to hold for ``verified``: does the claim's own wording appear
        in a source, and are the legal identifiers inside it findable there? A claim can
        paraphrase stored text perfectly and still name a section nobody wrote — that is exactly
        the case this exists to catch.
        """
        claim = self.require(claim_id)
        item_id = str(claim["item_id"] or "")
        kind = str(claim["kind"] or KIND_FACTUAL)
        text = str(claim["text"] or "")
        sources = self.sources_for_item(item_id)
        citations = self.citations_for_articles(
            [str(source["article_id"]) for source in sources]
        )
        corpus = identifiers.build_corpus(sources, citations)
        report = identifiers.check_fields({"claim": text}, corpus=corpus)
        outcome: dict[str, Any] = {
            "claim_id": claim_id,
            "kind": kind,
            "status_before": str(claim["status"]),
            "corpus": corpus.summary(),
            "identifier_verdict": report["verdict"],
            "identifiers": report,
            "linked": [],
            "skipped": "",
        }
        if create_links and not corpus.empty:
            outcome["linked"] = self._auto_link(claim_id, kind, item_id, sources, text)
        status, reason = derive_status(
            kind,
            self.links_for(claim_id),
            identifier_findings=report["findings"],
            current=str(claim["status"]),
            corpus_empty=corpus.empty,
        )
        outcome["derived_status"] = status
        outcome["reason"] = reason
        if self.is_manual(claim_id):
            outcome["skipped"] = "owner decision recorded; status left alone"
            outcome["status"] = str(claim["status"])
            return outcome
        self.conn.execute(
            "UPDATE evidence_claims SET status = ?, rationale = ?, confidence = ?,"
            " updated_at = ? WHERE claim_id = ?",
            (status, reason[:_MAX_TEXT], _confidence(status, report), self.timestamp(), claim_id),
        )
        outcome["status"] = status
        return outcome

    def citations_for_articles(self, article_ids: list[str]) -> list[dict[str, Any]]:
        """Citation rows already recorded for these articles."""
        if not article_ids:
            return []
        placeholders = ",".join("?" * len(article_ids))
        return self._fetch(
            f"SELECT * FROM citations WHERE article_id IN ({placeholders})", article_ids
        )

    def _auto_link(
        self,
        claim_id: str,
        kind: str,
        item_id: str,
        sources: list[dict[str, Any]],
        text: str,
    ) -> list[dict[str, Any]]:
        """Link the claim to whichever stored source actually contains its words."""
        del kind, item_id
        linked: list[dict[str, Any]] = []
        for match in match_sources(sources, text):
            citation = self.add_citation(
                match["url"],
                article_id=match["article_id"],
                title=match["title"],
                source=match["source"],
                domain=match["domain"],
                publisher=match["source"],
                published_at=match["published_at"],
                retrieved_at=match["retrieved_at"],
                quote=text,
                locator=match["locator"],
                source_text=match["source_text"],
            )
            linked.append(
                self.link(
                    claim_id=claim_id,
                    citation_id=str(citation["citation_id"]),
                    support=SUPPORTS,
                    quote=text,
                    locator=match["locator"],
                    method=match["method"],
                )
            )
        return linked

    def preview(
        self,
        *,
        kind: str,
        text: str,
        sources: list[dict[str, Any]],
        current: str = STATUS_UNVERIFIED,
    ) -> dict[str, Any]:
        """What :meth:`verify_claim` would decide for a claim that has not been written yet.

        Nothing is stored: the links come from :func:`match_sources` in memory. A dry run that
        skipped this would report every claim as ``unverified`` simply because the ledger was
        empty while it was reading it — a report whose numbers change depending on whether it is
        a report.
        """
        citations = self.citations_for_articles(
            [str(source.get("article_id") or "") for source in sources]
        )
        corpus = identifiers.build_corpus(sources, citations)
        report = identifiers.check_fields({"claim": text}, corpus=corpus)
        matches = [] if corpus.empty else match_sources(sources, text)
        links = [
            {
                "support": SUPPORTS,
                "method": match["method"],
                "citation_verification_status": match["quote_status"],
                "url": match["url"],
            }
            for match in matches
        ]
        status, reason = derive_status(
            kind, links, identifier_findings=report["findings"], current=current,
            corpus_empty=corpus.empty,
        )
        return {
            "kind": kind,
            "status": status,
            "reason": reason,
            "links": links,
            "identifier_verdict": report["verdict"],
            "corpus": corpus.summary(),
            "findings": report,
        }

    def recompute(self, *, item_id: str = "", claim_ids: Iterable[str] = ()) -> dict[str, Any]:
        """Re-derive statuses across an item (or named claims) and report what moved."""
        targets = (
            [str(row["claim_id"]) for row in self.claims_for(item_id)]
            if not claim_ids
            else [str(claim_id) for claim_id in claim_ids]
        )
        moved: dict[str, int] = {}
        held: list[str] = []
        for claim_id in targets:
            outcome = self.verify_claim(claim_id)
            if outcome["skipped"]:
                held.append(claim_id)
            elif outcome["status_before"] != outcome["status"]:
                key = f"{outcome['status_before']} → {outcome['status']}"
                moved[key] = moved.get(key, 0) + 1
        return {
            "claims": len(targets),
            "moved": moved,
            "held_for_owner": held,
            "totals": self.counts(item_id),
        }

    def counts(self, item_id: str = "") -> dict[str, int]:
        sql = "SELECT status, COUNT(*) AS n FROM evidence_claims"
        params: list[Any] = []
        if item_id:
            sql += " WHERE item_id = ?"
            params.append(item_id)
        return {
            str(row["status"]): int(row["n"]) for row in self._fetch(sql + " GROUP BY status", params)
        }

    def material_claims(self, item_id: str) -> list[dict[str, Any]]:
        """Claims that would mislead a reader if wrong — the ones an approval answers for.

        ``uncertain`` claims are the piece admitting what it does not know, so leaving one
        unverified is honesty rather than a gap. Everything else is being stated as fact.
        """
        return [row for row in self.claims_for(item_id) if str(row["kind"]) != KIND_UNCERTAIN]

    def weak_claims(self, item_id: str) -> list[dict[str, Any]]:
        """The claims on this piece that are not settled, weakest first.

        ``outdated`` is in here with ``conflicting`` and ``requires_human_review``: all three are
        :data:`_OVERRIDE_STATUSES`, and :func:`strength` ranks each of them *below* ``unverified``
        precisely because a stale quote is worse than a bare one -- the piece still asserts it.
        Leaving it out made the reviewer's list shorter than the count printed above it.
        """
        return sorted(
            (
                row
                for row in self.claims_for(item_id)
                if str(row["status"]) in WEAK_STATUSES
            ),
            key=lambda row: (strength(str(row["status"])), str(row["text"])[:80]),
        )

    def summary(self, item_id: str) -> dict[str, Any]:
        claims = self.claims_for(item_id)
        material = [row for row in claims if str(row["kind"]) != KIND_UNCERTAIN]
        return {
            "claims": len(claims),
            "material": len(material),
            "by_status": self.counts(item_id),
            "by_kind": _tally(str(row["kind"]) for row in claims),
            "verified": sum(1 for row in claims if row["status"] == STATUS_VERIFIED),
            "unverified_material": sum(
                1 for row in material if row["status"] == STATUS_UNVERIFIED
            ),
            "requires_human_review": sum(
                1 for row in claims if row["status"] == STATUS_REQUIRES_HUMAN_REVIEW
            ),
            "conflicting": sum(1 for row in claims if row["status"] == STATUS_CONFLICTING),
            "citations": len(self.citations_for_item(item_id)),
            "links": sum(1 for row in claims for _ in self.links_for(str(row["claim_id"]))),
        }


def _confidence(status: str, report: Mapping[str, Any]) -> float:
    """A number the ledger can defend: the share of identifiers that were grounded."""
    findings = list(report.get("findings") or [])
    if not findings:
        return {
            STATUS_VERIFIED: 0.9,
            STATUS_PARTIALLY_VERIFIED: 0.6,
            STATUS_UNVERIFIED: 0.2,
        }.get(status, 0.3)
    grounded = sum(1 for row in findings if row.get("status") == identifiers.STATUS_GROUNDED)
    return round(grounded / len(findings), 3)


def _tally(values: Iterable[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for value in values:
        out[value] = out.get(value, 0) + 1
    return out


def _first_locator(needle: str, haystack: str, *, radius: int = 70) -> str:
    """Where in the source the match sits — stored as the link's locator."""
    index = haystack.find(needle[:40])
    if index < 0:
        for probe in (needle[:24], " ".join(tokens(needle)[:5])):
            index = haystack.find(probe)
            if index >= 0:
                break
    if index < 0:
        return ""
    return " ".join(haystack[max(0, index - radius) : index + radius].split())[:400]


# -- backfill --------------------------------------------------------------

#: The keys ``context_json`` carries, and the claim kind each becomes. Same mapping the v5
#: migration used, so rows written before this module existed still describe themselves.
CONTEXT_KEYS: tuple[tuple[str, str], ...] = (
    (KIND_FACTUAL, "facts"),
    (KIND_NUMERIC, "numbers"),
    (KIND_QUOTE, "quotes"),
    (KIND_LEGAL, "legal_or_policy_points"),
    (KIND_UNCERTAIN, "uncertainties"),
)


def claim_text_from_entry(entry: Any) -> str:
    """The sentence a ``context_json`` entry is actually claiming.

    ``quotes`` arrives as ``{"text": …, "speaker": …}``, not as a string. ``str()`` on that dict
    used to store the Python repr as the claim — so the ledger held
    ``{'text': 'Increased profitability…', 'speaker': 'LG Electronics India Ltd'}`` as the
    "quote", the quote check then looked for the word ``text`` inside the article, and every one
    of those 69 claims failed a test they could not pass. The claim is what a source either
    contains or does not; the attribution is metadata, kept by :func:`claim_speaker_from_entry`.
    """
    if isinstance(entry, Mapping):
        for key in ("text", "quote", "statement", "claim", "point"):
            value = str(entry.get(key) or "").strip()
            if value:
                return value
        return ""
    return str(entry or "").strip()


def claim_speaker_from_entry(entry: Any) -> str:
    """Who a quoted claim is attributed to, when the extraction stage recorded it."""
    if isinstance(entry, Mapping):
        return str(entry.get("speaker") or entry.get("attribution") or "").strip()
    return ""


def backfill_claims_from_context(
    conn: sqlite3.Connection,
    items: Iterable[Mapping[str, Any]],
    *,
    dry_run: bool = False,
    verify: bool = True,
) -> dict[str, Any]:
    """The one implementation of "lift stored context into the ledger".

    ``items`` are ``{item_id, context_json, label, created_at}`` rows — a caller that has briefs
    in front of it and a caller that was handed context directly both end up here, so a claim
    cannot be seeded one way by the migration and another way by the CLI. The status a claim
    receives is derived from the sources its item actually has, in both modes.
    """
    ledger = EvidenceLedger(conn)
    rows = [dict(item) for item in items]
    report: dict[str, Any] = {
        "items_seen": len(rows),
        "items_with_claims": 0,
        "claims_created": 0,
        "citations_created": 0,
        "links_created": 0,
        "predicted_status": {},
        "notes": [],
        "dry_run": dry_run,
    }
    predicted: dict[str, int] = {}
    predicted_links = 0
    predicted_urls: set[str] = set()

    for row in rows:
        label = str(row.get("label") or row.get("item_id") or "?")
        item_id = str(row.get("item_id") or "")
        try:
            context = json.loads(str(row.get("context_json") or "{}"))
        except (TypeError, ValueError):
            context = {}
        if not isinstance(context, dict):
            report["notes"].append(f"{label}: context_json is not an object, skipped")
            continue
        if not item_id:
            report["notes"].append(f"{label}: no content item to attach claims to, skipped")
            continue
        sources = ledger.sources_for_item(item_id)
        if not sources:
            report["notes"].append(
                f"{label}: no stored articles, so claims would stay unverified"
            )
        created_here = 0
        for kind, key in CONTEXT_KEYS:
            for entry in context.get(key) or []:
                statement = claim_text_from_entry(entry)
                if not statement:
                    if isinstance(entry, Mapping):
                        report["notes"].append(
                            f"{label}: a {key} entry had no text, skipped"
                        )
                    continue
                speaker = claim_speaker_from_entry(entry)
                if dry_run:
                    exists = ledger.claim(claim_id_for(item_id, kind, statement)) is not None
                    created_here += int(not exists)
                    outcome = (
                        ledger.preview(kind=kind, text=statement, sources=sources)
                        if verify and sources
                        else None
                    )
                    if outcome is None:
                        predicted[STATUS_UNVERIFIED] = (
                            predicted.get(STATUS_UNVERIFIED, 0) + 1
                        )
                    else:
                        status = str(outcome["status"])
                        predicted[status] = predicted.get(status, 0) + 1
                        predicted_links += len(outcome["links"])
                        predicted_urls.update(
                            str(link.get("url"))
                            for link in outcome["links"]
                            if link.get("url")
                        )
                    continue
                rationale = f"lifted from the extraction stage of {label} by the evidence backfill"
                if speaker:
                    rationale += f"; attributed to {speaker}"
                result = ledger.add_claim(
                    item_id=item_id,
                    text=statement,
                    kind=kind,
                    created_at=str(row.get("created_at") or ""),
                    rationale=rationale,
                )
                created_here += int(result["created"])
        report["claims_created"] += created_here
        if created_here:
            report["items_with_claims"] += 1
        if dry_run or not verify:
            continue
        for claim in ledger.claims_for(item_id):
            outcome = ledger.verify_claim(str(claim["claim_id"]))
            status = str(outcome["status"])
            predicted[status] = predicted.get(status, 0) + 1

    report["predicted_status"] = predicted
    if dry_run:
        report["citations_created"] = len(predicted_urls)
        report["links_created"] = predicted_links
        report["note"] = (
            "dry run: nothing was written. Statuses are what the same checks are expected to "
            "derive on the real pass, computed in memory from the stored articles."
        )
    else:
        report["citations_created"] = ledger.tally["citations"]
        report["links_created"] = ledger.tally["links"]
        if not verify:
            # Nothing was checked, so the honest status tally is the one the rows carry.
            predicted = ledger.counts()
        report["totals"] = ledger_totals(conn)
    return report


def backfill_claims_from_briefs(
    conn: sqlite3.Connection,
    *,
    dry_run: bool = False,
    limit: int = 0,
    verify: bool = True,
) -> dict[str, Any]:
    """Lift ``briefs.context_json`` into the ledger and ground what was lifted.

    Reads ``briefs``, ``content_items``, ``event_sources``, ``articles`` and ``citations``;
    writes only ``citations``, ``evidence_claims`` and ``evidence_links``. A brief is never
    modified, and no claim is given a status the stored text does not support.

    Only ``status = 'ok'`` briefs are read. A failed generation has no extraction context worth
    grounding, and claiming otherwise would put a fake ledger entry next to a real brief.
    """
    sql = """
        SELECT b.brief_id, b.event_id, b.context_json, b.created_at, i.item_id
        FROM briefs b
        JOIN content_items i ON i.brief_id = b.brief_id
        WHERE b.status = 'ok'
        ORDER BY b.created_at, b.brief_id
    """
    if limit:
        sql += f" LIMIT {max(1, int(limit))}"
    rows = [dict(row) for row in conn.execute(sql).fetchall()]
    items = [
        {
            "item_id": row.get("item_id"),
            "context_json": row.get("context_json"),
            "created_at": row.get("created_at"),
            "label": f"brief {row.get('brief_id')}",
        }
        for row in rows
    ]
    report = backfill_claims_from_context(conn, items, dry_run=dry_run, verify=verify)
    report["briefs_seen"] = report.pop("items_seen")
    report["briefs_with_claims"] = report.pop("items_with_claims")
    if dry_run:
        unlinked = conn.execute(
            """
            SELECT COUNT(*) FROM briefs b
             LEFT JOIN content_items i ON i.brief_id = b.brief_id
             WHERE b.status = 'ok' AND i.item_id IS NULL
            """
        ).fetchone()[0]
        if int(unlinked or 0):
            report["notes"].append(
                f"{unlinked} 'ok' brief(s) have no content item yet; run "
                "`scripts\\content.cmd sync` before backfilling them"
            )
    return report


def ledger_totals(conn: sqlite3.Connection) -> dict[str, int]:
    return {
        "claims": int(conn.execute("SELECT COUNT(*) FROM evidence_claims").fetchone()[0]),
        "citations": int(conn.execute("SELECT COUNT(*) FROM citations").fetchone()[0]),
        "links": int(conn.execute("SELECT COUNT(*) FROM evidence_links").fetchone()[0]),
    }
