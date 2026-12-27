"""Legal intelligence core: instruments, dates, lifecycle, versions, diffs, judgments (R4).

Implements spec §8.2–§8.6 and the deterministic half of §23.4:

* **Instruments** — ``register_instrument`` records one legal instrument (act, bill,
  ordinance, rule, regulation, notification, circular, order, scheme, judgment,
  tribunal order, other) with its own id; a document maps to at most one instrument.
* **Dates, never conflated** — ``record_date`` stores each kind of date separately
  (introduction, house passage with house name, assent, Gazette publication,
  commencement, section-specific commencement, repeal-effective, decision, filing,
  publication, upload, retrieval). Rows are append-only: a second value for the same
  kind is another row, never an overwrite (FR-022).
* **Lifecycle** — ``record_lifecycle_event`` validates the transition for the
  instrument type, appends a ``legal_lifecycle_events`` row (history is never
  overwritten) and advances ``legal_instruments.lifecycle_state`` only when the
  transition is valid. An invalid transition is stored with ``transition_valid = 0``
  and a note, and the state is left unchanged. An Act without a verified commencement
  date is never ``FULLY_IN_FORCE``.
* **Versions, provisions and section diffs** — ``save_instrument_version`` adds a
  version and its provisions (extracted from the document's passages or supplied);
  the previous active version is marked ``superseded`` and its text is kept.
  ``compute_section_diffs`` classifies each changed section (insertion, substitution,
  omission, repeal, definition change, schedule change, renumbering, consequential
  amendment, commencement-only change, corrigendum) with old text, new text, source
  and effective date.
* **Judgments** — ``extract_judgment`` is deterministic and never invents a field:
  anything not found is stored as ``not extracted`` / ``unknown`` / ``not stated`` and
  listed in ``missing_fields_json``. ``assess_precedential_significance`` encodes the
  language rules of §8.5 (an appeal does not stay a judgment; a High Court decision
  does not bind all India; a reference to a larger Bench is not a final ruling; a new
  judgment is not called a landmark).
* **Processing** — ``process_legal_instrument`` runs the §23.4 pipeline over one
  ingested document.
"""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any, Iterable

from lexbrief import ingest as ingest_mod
from lexbrief.storage.migrations import deterministic_id
from lexbrief.studio.audit import record as audit_record
from lexbrief.sysinfo import utc_now

__all__ = [
    "DATE_KINDS",
    "DIFF_CLASSES",
    "EVENT_TYPES",
    "INSTRUMENT_TYPES",
    "MISSING",
    "NOT_STATED",
    "TREATMENTS",
    "UNKNOWN",
    "VERIFICATION_STATUSES",
    "assess_precedential_significance",
    "classify_diff_class",
    "classify_instrument",
    "compute_section_diffs",
    "extract_dates_from_text",
    "extract_judgment",
    "extract_lifecycle_events",
    "extract_statute_sections",
    "get_instrument",
    "get_judgment_extraction",
    "list_dates",
    "list_instruments",
    "list_lifecycle_events",
    "list_treatments",
    "list_versions",
    "parse_date",
    "process_legal_instrument",
    "record_date",
    "record_lifecycle_event",
    "record_treatment",
    "register_instrument",
    "save_instrument_version",
    "validate_transition",
]

INSTRUMENT_TYPES: tuple[str, ...] = (
    "act",
    "bill",
    "ordinance",
    "rule",
    "regulation",
    "notification",
    "circular",
    "order",
    "scheme",
    "judgment",
    "tribunal_order",
    "other",
)

EVENT_TYPES: tuple[str, ...] = (
    "BILL_INTRODUCED",
    "HOUSE_PASSED",
    "REQUIRED_HOUSES_PASSED",
    "ASSENT_PENDING",
    "ASSENT_RECEIVED",
    "GAZETTE_PUBLISHED",
    "COMMENCEMENT_SPECIFIED",
    "PARTIALLY_IN_FORCE",
    "FULLY_IN_FORCE",
    "RESERVED",
    "RETURNED",
    "WITHDRAWN",
    "LAPSED",
    "AMENDED",
    "REPEALED",
    "SUPERSEDED",
    "CORRIGENDUM_ISSUED",
    "JUDGMENT_DELIVERED",
    "ORDER_PASSED",
    "STAYED",
    "REVIEW_PENDING",
    "APPEALED",
    "MODIFIED",
    "REVERSED",
    "FOLLOWED",
    "DISTINGUISHED",
    "OVERRULED",
    "REFERRED",
    "OTHER",
)

DATE_KINDS: tuple[str, ...] = (
    "introduction",
    "house_passed",
    "assent",
    "gazette_publication",
    "commencement",
    "section_commencement",
    "repeal_effective",
    "decision",
    "filing",
    "publication",
    "upload",
    "retrieval",
    "other",
)

DIFF_CLASSES: tuple[str, ...] = (
    "insertion",
    "substitution",
    "omission",
    "repeal",
    "definition_change",
    "schedule_change",
    "renumbering",
    "consequential_amendment",
    "commencement_only",
    "corrigendum",
    "unchanged",
)

TREATMENTS: tuple[str, ...] = (
    "followed",
    "distinguished",
    "overruled",
    "referred",
    "stayed",
    "review_pending",
    "appealed",
    "modified",
    "reversed",
    "affirmed",
    "considered",
    "other",
)

VERIFICATION_STATUSES: tuple[str, ...] = ("VERIFIED", "UNVERIFIED")

MISSING = "not extracted"
UNKNOWN = "unknown"
NOT_STATED = "not stated"

#: Events that record a consequence or interpretation but do not change the instrument's
#: own lifecycle state (spec §8.3: CORRIGENDUM_ISSUED is an outcome, not a new stage).
_NON_STATE_EVENTS = frozenset(
    {"CORRIGENDUM_ISSUED", "FOLLOWED", "DISTINGUISHED", "OVERRULED", "REFERRED", "OTHER"}
)

_BILL_PROGRESS = (
    "BILL_INTRODUCED",
    "HOUSE_PASSED",
    "REQUIRED_HOUSES_PASSED",
    "ASSENT_PENDING",
    "ASSENT_RECEIVED",
)

#: Allowed forward transitions of the legislative lifecycle (spec §8.3).
_LEGISLATIVE_TRANSITIONS: dict[str, frozenset[str]] = {
    "UNKNOWN": frozenset(EVENT_TYPES),
    "BILL_INTRODUCED": frozenset(
        {"HOUSE_PASSED", "WITHDRAWN", "LAPSED", "AMENDED"}
    ),
    "HOUSE_PASSED": frozenset(
        {"HOUSE_PASSED", "REQUIRED_HOUSES_PASSED", "ASSENT_PENDING",
         "ASSENT_RECEIVED", "RETURNED", "WITHDRAWN", "LAPSED", "AMENDED"}
    ),
    "REQUIRED_HOUSES_PASSED": frozenset(
        {"ASSENT_PENDING", "ASSENT_RECEIVED", "RETURNED", "WITHDRAWN", "LAPSED"}
    ),
    "ASSENT_PENDING": frozenset(
        {"ASSENT_RECEIVED", "RESERVED", "RETURNED", "WITHDRAWN", "LAPSED"}
    ),
    "ASSENT_RECEIVED": frozenset({"GAZETTE_PUBLISHED", "ASSENT_PENDING"}),
    "GAZETTE_PUBLISHED": frozenset(
        {"COMMENCEMENT_SPECIFIED", "PARTIALLY_IN_FORCE", "FULLY_IN_FORCE",
         "AMENDED", "REPEALED", "SUPERSEDED"}
    ),
    "COMMENCEMENT_SPECIFIED": frozenset(
        {"PARTIALLY_IN_FORCE", "FULLY_IN_FORCE", "AMENDED", "REPEALED",
         "SUPERSEDED"}
    ),
    "PARTIALLY_IN_FORCE": frozenset(
        {"PARTIALLY_IN_FORCE", "FULLY_IN_FORCE", "AMENDED", "REPEALED",
         "SUPERSEDED"}
    ),
    "FULLY_IN_FORCE": frozenset({"AMENDED", "REPEALED", "SUPERSEDED"}),
    "AMENDED": frozenset(
        {"AMENDED", "FULLY_IN_FORCE", "PARTIALLY_IN_FORCE", "REPEALED",
         "SUPERSEDED"}
    ),
    "RESERVED": frozenset({"ASSENT_RECEIVED", "RETURNED", "WITHDRAWN"}),
    "RETURNED": frozenset(
        {"HOUSE_PASSED", "REQUIRED_HOUSES_PASSED", "ASSENT_PENDING",
         "ASSENT_RECEIVED", "WITHDRAWN", "LAPSED"}
    ),
    "WITHDRAWN": frozenset(),
    "LAPSED": frozenset(),
    "REPEALED": frozenset(),
    "SUPERSEDED": frozenset(),
    "CORRIGENDUM_ISSUED": frozenset(),
}

#: Judicial lifecycle: a judgment is delivered, then may be appealed / stayed / reviewed /
#: modified or reversed. Treatment events never change the judgment's own state.
_JUDICIAL_TRANSITIONS: dict[str, frozenset[str]] = {
    "UNKNOWN": frozenset({"JUDGMENT_DELIVERED", "ORDER_PASSED"}),
    "JUDGMENT_DELIVERED": frozenset(
        {"APPEALED", "STAYED", "REVIEW_PENDING", "MODIFIED", "REVERSED",
         "JUDGMENT_DELIVERED"}
    ),
    "ORDER_PASSED": frozenset(
        {"APPEALED", "STAYED", "REVIEW_PENDING", "MODIFIED", "REVERSED",
         "ORDER_PASSED"}
    ),
    "APPEALED": frozenset(
        {"STAYED", "REVIEW_PENDING", "MODIFIED", "REVERSED", "APPEALED"}
    ),
    "STAYED": frozenset({"MODIFIED", "REVERSED", "REVIEW_PENDING", "STAYED"}),
    "REVIEW_PENDING": frozenset({"MODIFIED", "REVERSED", "REVIEW_PENDING"}),
    "MODIFIED": frozenset({"REVERSED", "MODIFIED", "APPEALED"}),
    "REVERSED": frozenset({"REVERSED"}),
}

_JUDICIAL_TYPES = frozenset({"judgment", "tribunal_order"})

_HOUSES = (
    "Lok Sabha",
    "Rajya Sabha",
    "House of the People",
    "Council of States",
    "Legislative Assembly",
    "Legislative Council",
)


# ---------------------------------------------------------------------------
# Date parsing
# ---------------------------------------------------------------------------

_MONTHS = {
    "january": 1, "jan": 1,
    "february": 2, "feb": 2,
    "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "may": 5,
    "june": 6, "jun": 6,
    "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10,
    "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}

_DATE_TOKEN = (
    r"(\d{4}-\d{2}-\d{2}"
    r"|\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+\.?,?\s+\d{4}"
    r"|[A-Za-z]+\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4})"
)


def parse_date(text: str) -> str | None:
    """Parse an ISO or English date into ``YYYY-MM-DD``; return None if unparseable."""
    raw = str(text or "").strip().strip(",.;:")
    if not raw:
        return None
    match = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", raw)
    if match:
        year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
    else:
        match = re.fullmatch(
            r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+)\.?,?\s+(\d{4})", raw
        )
        if match:
            day = int(match.group(1))
            month = _MONTHS.get(match.group(2).lower())
            year = int(match.group(3))
        else:
            match = re.fullmatch(
                r"([A-Za-z]+)\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})", raw
            )
            if not match:
                return None
            month = _MONTHS.get(match.group(1).lower())
            day = int(match.group(2))
            year = int(match.group(3))
    if not month or not (1 <= day <= 31) or not (1900 <= year <= 2200):
        return None
    if day > 28:
        # Reject impossible calendar dates without a calendar import.
        days = [31, 29 if (year % 4 == 0 and (year % 100 != 0 or year % 400 == 0))
                else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
        if day > days[month - 1]:
            return None
    return f"{year:04d}-{month:02d}-{day:02d}"


_DATE_RULES: tuple[tuple[str, str], ...] = (
    (
        "assent",
        r"(?:assented\s+to|date\s+of\s+assent|president(?:'s)?\s+assent|"
        r"assent\s+(?:received|given)|assent\s+of\s+the\s+(?:president|governor))"
        r"[^.\n]{0,40}?(?:on|:)?\s*" + _DATE_TOKEN,
    ),
    (
        "gazette_publication",
        r"(?:published\s+in\s+the\s+(?:official\s+)?gazette|gazette\s+publication|"
        r"gazette\s+notification\s+dated)"
        r"[^.\n]{0,40}?(?:on|dated|:)?\s*" + _DATE_TOKEN,
    ),
    (
        "commencement",
        r"(?:(?:shall\s+)?come\s+into\s+(?:force|effect)|commencement(?:\s+date)?)"
        r"\s*(?:on|:)\s*" + _DATE_TOKEN,
    ),
    (
        "introduction",
        r"introduced\s+in\s+(?:the\s+)?[^.\n]{0,60}?\s+on\s+" + _DATE_TOKEN,
    ),
    (
        "house_passed",
        r"passed\s+by\s+(?:the\s+)?(" + "|".join(re.escape(h) for h in _HOUSES) + r")"
        r"[^.\n]{0,40}?\s+on\s+" + _DATE_TOKEN,
    ),
    (
        "decision",
        r"(?:date\s+of\s+(?:decision|judgment)|judgment\s+dated|decided\s+on|pronounced\s+on)"
        r"\s*(?:on|:)?\s*" + _DATE_TOKEN,
    ),
    (
        "upload",
        r"(?:date\s+of\s+upload|uploaded\s+on|upload\s+date)\s*(?:on|:)?\s*" + _DATE_TOKEN,
    ),
    (
        "filing",
        r"(?:date\s+of\s+filing|filed\s+on)\s*(?:on|:)?\s*" + _DATE_TOKEN,
    ),
    (
        "publication",
        r"(?:publication\s+date|published\s+on)\s*(?:on|:)?\s*" + _DATE_TOKEN,
    ),
)


def extract_dates_from_text(text: str) -> list[dict[str, Any]]:
    """Deterministically extract separate legal dates from instrument text.

    Returns rows of ``{date_kind, date_value, house, section_ref}``; unparseable matches
    are skipped, and duplicates are removed.
    """
    source = str(text or "")
    found: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, str]] = set()

    def add(kind: str, value: str | None, *, house: str = "", section_ref: str = "") -> None:
        if not value:
            return
        key = (kind, value, house, section_ref)
        if key in seen:
            return
        seen.add(key)
        found.append(
            {
                "date_kind": kind,
                "date_value": value,
                "house": house,
                "section_ref": section_ref,
            }
        )

    for kind, pattern in _DATE_RULES:
        for match in re.finditer(pattern, source, flags=re.IGNORECASE):
            if kind == "house_passed":
                house = match.group(1)
                value = parse_date(match.group(2))
                add(kind, value, house=house)
            else:
                add(kind, parse_date(match.group(1)))

    # Section-specific commencement: "Section 12 shall come into force on <date>".
    section_pattern = (
        r"section\s+(\d+[A-Za-z]?)[^.\n]{0,80}?(?:shall\s+come\s+into\s+force|comes\s+into\s+force)"
        r"\s*(?:on|:)\s*" + _DATE_TOKEN
    )
    for match in re.finditer(section_pattern, source, flags=re.IGNORECASE):
        add(
            "section_commencement",
            parse_date(match.group(2)),
            section_ref=str(match.group(1)).upper(),
        )
    return found


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------

_DOC_TYPE_MAP = {
    "act": "act",
    "statute": "act",
    "bill": "bill",
    "ordinance": "ordinance",
    "rule": "rule",
    "rules": "rule",
    "regulation": "regulation",
    "regulations": "regulation",
    "notification": "notification",
    "circular": "circular",
    "order": "order",
    "scheme": "scheme",
    "judgment": "judgment",
    "judgement": "judgment",
    "tribunal_order": "tribunal_order",
}


def classify_instrument(
    text: str,
    *,
    doc_type: str = "",
    title: str = "",
) -> str:
    """Classify an instrument type from metadata hints first, then deterministic text cues."""
    hint = str(doc_type or "").strip().lower().replace(" ", "_")
    if hint in _DOC_TYPE_MAP:
        return _DOC_TYPE_MAP[hint]
    sample = f"{title or ''}\n{str(text or '')[:4000]}"
    lower = sample.lower()
    if re.search(r"\b(judgment|judgement)\b", lower) and (
        "court" in lower or "petitioner" in lower or "respondent" in lower
    ):
        return "judgment"
    if re.search(r"\b(a\s+bill|bill\s+no\.?\s*\d+)\b", lower):
        return "bill"
    if re.search(r"\b(an\s+act|this\s+act\s+may\s+be\s+called|act\s+no\.?\s*\d+)\b", lower):
        return "act"
    if "ordinance" in lower:
        return "ordinance"
    if re.search(r"\b(notification|gazette\s+notification)\b", lower):
        return "notification"
    if "circular" in lower:
        return "circular"
    if re.search(r"\bregulations?\b", lower):
        return "regulation"
    if re.search(r"\brules?\b", lower) and "made" in lower:
        return "rule"
    if re.search(r"\b(order|tribunal)\b", lower) and "court" not in lower:
        return "tribunal_order"
    return "other"


# ---------------------------------------------------------------------------
# Instrument registry
# ---------------------------------------------------------------------------


def _instrument_row(connection: sqlite3.Connection, instrument_id: str) -> dict[str, Any] | None:
    row = connection.execute(
        "SELECT * FROM legal_instruments WHERE instrument_id = ?", (instrument_id,)
    ).fetchone()
    return dict(row) if row else None


def _decode_instrument(row: dict[str, Any]) -> dict[str, Any]:
    item = dict(row)
    item["judges"] = json.loads(item.pop("judges_json", "[]") or "[]")
    item["detail"] = json.loads(item.pop("detail_json", "{}") or "{}")
    return item


def register_instrument(
    connection: sqlite3.Connection,
    *,
    instrument_type: str,
    title: str,
    jurisdiction: str = "IN",
    court: str = "",
    bench_strength: int = 0,
    judges: Iterable[str] | None = None,
    case_number: str = "",
    citation: str = "",
    short_title: str = "",
    source_id: str = "",
    document_id: str = "",
    verification_status: str = "UNVERIFIED",
    detail: dict[str, Any] | None = None,
    now: str | None = None,
    actor: str = "owner",
) -> dict[str, Any]:
    """Register (or return the existing) legal instrument for a natural key."""
    kind = str(instrument_type or "").strip()
    if kind not in INSTRUMENT_TYPES:
        raise ValueError(f"unknown instrument_type: {instrument_type!r}")
    if verification_status not in VERIFICATION_STATUSES:
        raise ValueError(f"unknown verification_status: {verification_status!r}")
    clean_title = str(title or "").strip()
    if not clean_title:
        raise ValueError("an instrument needs a title")
    stamp = now or utc_now()
    instrument_id = deterministic_id(
        "lin", kind, clean_title.lower(), str(jurisdiction or "").lower(), str(case_number or "").lower()
    )
    existing = _instrument_row(connection, instrument_id)
    if existing:
        changed = False
        updates: dict[str, str] = {}
        if document_id and not existing.get("document_id"):
            updates["document_id"] = document_id
            changed = True
        if source_id and not existing.get("source_id"):
            updates["source_id"] = source_id
            changed = True
        if citation and not existing.get("citation"):
            updates["citation"] = citation
            changed = True
        if verification_status == "VERIFIED" and existing.get("verification_status") != "VERIFIED":
            updates["verification_status"] = "VERIFIED"
            changed = True
        if changed:
            assignments = ", ".join(f"{column} = ?" for column in updates)
            connection.execute(
                f"UPDATE legal_instruments SET {assignments}, updated_at = ? WHERE instrument_id = ?",
                (*updates.values(), stamp, instrument_id),
            )
            connection.commit()
        result = _decode_instrument(_instrument_row(connection, instrument_id) or {})
        result["created"] = False
        return result

    connection.execute(
        """
        INSERT INTO legal_instruments(
            instrument_id, instrument_type, title, short_title, stream, jurisdiction,
            court, bench_strength, judges_json, case_number, citation, source_id,
            document_id, lifecycle_state, verification_status, detail_json,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, 'L', ?, ?, ?, ?, ?, ?, ?, ?, 'UNKNOWN', ?, ?, ?, ?)
        """,
        (
            instrument_id,
            kind,
            clean_title,
            str(short_title or ""),
            str(jurisdiction or ""),
            str(court or ""),
            int(bench_strength or 0),
            json.dumps(list(judges or []), ensure_ascii=False),
            str(case_number or ""),
            str(citation or ""),
            str(source_id or ""),
            str(document_id or ""),
            verification_status,
            json.dumps(detail or {}, sort_keys=True, ensure_ascii=False),
            stamp,
            stamp,
        ),
    )
    audit_record(
        connection,
        "legal.instrument_registered",
        actor=actor,
        entity_type="legal_instrument",
        entity_id=instrument_id,
        detail={"instrument_type": kind, "title": clean_title, "jurisdiction": jurisdiction, "document_id": document_id},
        source="legal",
        created_at=stamp,
    )
    connection.commit()
    result = _decode_instrument(_instrument_row(connection, instrument_id) or {})
    result["created"] = True
    return result


def get_instrument(connection: sqlite3.Connection, instrument_id: str) -> dict[str, Any] | None:
    row = _instrument_row(connection, instrument_id)
    return _decode_instrument(row) if row else None


def list_instruments(
    connection: sqlite3.Connection,
    *,
    instrument_type: str | None = None,
    jurisdiction: str | None = None,
    lifecycle_state: str | None = None,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if instrument_type:
        clauses.append("instrument_type = ?")
        params.append(instrument_type)
    if jurisdiction:
        clauses.append("jurisdiction = ?")
        params.append(jurisdiction)
    if lifecycle_state:
        clauses.append("lifecycle_state = ?")
        params.append(lifecycle_state)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = connection.execute(
        f"SELECT * FROM legal_instruments{where} ORDER BY created_at, instrument_id", params
    ).fetchall()
    return [_decode_instrument(dict(row)) for row in rows]


# ---------------------------------------------------------------------------
# Dates (append-only, never conflated)
# ---------------------------------------------------------------------------


def _require_instrument(connection: sqlite3.Connection, instrument_id: str) -> dict[str, Any]:
    row = _instrument_row(connection, instrument_id)
    if not row:
        raise LookupError(f"unknown legal instrument: {instrument_id}")
    return row


def record_date(
    connection: sqlite3.Connection,
    instrument_id: str,
    date_kind: str,
    date_value: str,
    *,
    section_ref: str = "",
    house: str = "",
    source_document_id: str = "",
    verification_status: str = "UNVERIFIED",
    note: str = "",
    now: str | None = None,
    actor: str = "owner",
) -> dict[str, Any]:
    """Append one legal date. The same (kind, value, section, house) returns the existing row."""
    _require_instrument(connection, instrument_id)
    kind = str(date_kind or "").strip()
    if kind not in DATE_KINDS:
        raise ValueError(f"unknown date_kind: {date_kind!r}")
    parsed = parse_date(str(date_value or ""))
    if not parsed:
        raise ValueError(f"invalid date value: {date_value!r}")
    if verification_status not in VERIFICATION_STATUSES:
        raise ValueError(f"unknown verification_status: {verification_status!r}")
    stamp = now or utc_now()
    date_id = deterministic_id("ldt", instrument_id, kind, parsed, section_ref, house)
    existing = connection.execute(
        "SELECT * FROM legal_dates WHERE date_id = ?", (date_id,)
    ).fetchone()
    if existing:
        item = dict(existing)
        item["created"] = False
        return item
    connection.execute(
        """
        INSERT INTO legal_dates(
            date_id, instrument_id, date_kind, date_value, section_ref, house,
            source_document_id, verification_status, note, recorded_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            date_id,
            instrument_id,
            kind,
            parsed,
            str(section_ref or ""),
            str(house or ""),
            str(source_document_id or ""),
            verification_status,
            str(note or ""),
            stamp,
        ),
    )
    audit_record(
        connection,
        "legal.date_recorded",
        actor=actor,
        entity_type="legal_instrument",
        entity_id=instrument_id,
        detail={"date_kind": kind, "date_value": parsed, "house": house, "section_ref": section_ref},
        source="legal",
        created_at=stamp,
    )
    connection.commit()
    item = dict(connection.execute("SELECT * FROM legal_dates WHERE date_id = ?", (date_id,)).fetchone())
    item["created"] = True
    return item


def list_dates(
    connection: sqlite3.Connection, instrument_id: str, *, kind: str | None = None
) -> list[dict[str, Any]]:
    if kind:
        rows = connection.execute(
            "SELECT * FROM legal_dates WHERE instrument_id = ? AND date_kind = ? "
            "ORDER BY date_value, date_id",
            (instrument_id, kind),
        ).fetchall()
    else:
        rows = connection.execute(
            "SELECT * FROM legal_dates WHERE instrument_id = ? ORDER BY date_kind, date_value, date_id",
            (instrument_id,),
        ).fetchall()
    return [dict(row) for row in rows]


# ---------------------------------------------------------------------------
# Lifecycle transitions
# ---------------------------------------------------------------------------


def validate_transition(
    state: str,
    event_type: str,
    *,
    instrument_type: str = "act",
    house: str = "",
    prior_houses: Iterable[str] = (),
) -> tuple[bool, str, str]:
    """Return ``(valid, state_after, note)`` for one lifecycle event (spec §8.3).

    An invalid transition leaves the state unchanged and explains why.
    """
    before = str(state or "UNKNOWN") or "UNKNOWN"
    event = str(event_type or "").strip()
    if event not in EVENT_TYPES:
        raise ValueError(f"unknown event_type: {event_type!r}")
    if event in _NON_STATE_EVENTS:
        return True, before, f"{event} does not change the lifecycle state"

    if instrument_type in _JUDICIAL_TYPES:
        allowed = _JUDICIAL_TRANSITIONS.get(before, frozenset())
        if event in allowed:
            return True, event, f"{before} -> {event}"
        return (
            False,
            before,
            f"invalid judicial transition: {event} is not allowed from {before}",
        )

    allowed = _LEGISLATIVE_TRANSITIONS.get(before, frozenset())
    if before == "UNKNOWN":
        # A record may start at any point the source documents; no history is assumed.
        return True, event, f"initial state recorded as {event}"

    if event == "HOUSE_PASSED" and before == "HOUSE_PASSED":
        seen = {str(h).strip().lower() for h in prior_houses if str(h).strip()}
        current = str(house or "").strip().lower()
        if current and current not in seen and seen:
            # Second House passage is a distinct event and completes the required houses.
            return True, "REQUIRED_HOUSES_PASSED", (
                f"second House passage ({house}) recorded after {sorted(prior_houses)}"
            )
        if current and not seen:
            return True, "HOUSE_PASSED", "first House passage recorded"
        return (
            False,
            before,
            f"duplicate HOUSE_PASSED from {before} (house {house!r} already recorded)",
        )

    if event in allowed:
        return True, event, f"{before} -> {event}"
    return (
        False,
        before,
        f"invalid transition: {event} is not allowed from {before}",
    )


def record_lifecycle_event(
    connection: sqlite3.Connection,
    instrument_id: str,
    event_type: str,
    *,
    event_date: str = "",
    house: str = "",
    section_ref: str = "",
    material: bool = True,
    verification_status: str = "UNVERIFIED",
    source_document_id: str = "",
    source_version_id: str = "",
    passage_id: str = "",
    char_start: int = 0,
    char_end: int = 0,
    detail: dict[str, Any] | None = None,
    now: str | None = None,
    actor: str = "owner",
) -> dict[str, Any]:
    """Append a lifecycle event (never overwrites history) and advance state if valid."""
    instrument = _require_instrument(connection, instrument_id)
    event = str(event_type or "").strip()
    if event not in EVENT_TYPES:
        raise ValueError(f"unknown event_type: {event_type!r}")
    if verification_status not in VERIFICATION_STATUSES:
        raise ValueError(f"unknown verification_status: {verification_status!r}")
    date_value = ""
    if str(event_date or "").strip():
        parsed = parse_date(str(event_date))
        if not parsed:
            raise ValueError(f"invalid event_date: {event_date!r}")
        date_value = parsed
    stamp = now or utc_now()
    dedupe_key = deterministic_id(
        "lkey", instrument_id, event, date_value, house, section_ref
    )
    existing = connection.execute(
        "SELECT * FROM legal_lifecycle_events WHERE dedupe_key = ?", (dedupe_key,)
    ).fetchone()
    if existing:
        item = dict(existing)
        item["created"] = False
        return item

    kind = str(instrument.get("instrument_type") or "act")
    before = str(instrument.get("lifecycle_state") or "UNKNOWN")
    prior = [
        str(row[0])
        for row in connection.execute(
            "SELECT house FROM legal_lifecycle_events WHERE instrument_id = ? "
            "AND event_type = 'HOUSE_PASSED' AND house != ''",
            (instrument_id,),
        ).fetchall()
    ]
    valid, after, note = validate_transition(
        before, event, instrument_type=kind, house=house, prior_houses=prior
    )
    event_id = deterministic_id(
        "levt", instrument_id, event, date_value, house, section_ref
    )
    connection.execute(
        """
        INSERT INTO legal_lifecycle_events(
            event_id, instrument_id, event_type, event_date, house, section_ref,
            state_before, state_after, transition_valid, transition_note, material,
            verification_status, source_document_id, source_version_id, passage_id,
            char_start, char_end, detail_json, dedupe_key, recorded_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            event_id,
            instrument_id,
            event,
            date_value,
            str(house or ""),
            str(section_ref or ""),
            before,
            after,
            1 if valid else 0,
            note,
            1 if material else 0,
            verification_status,
            str(source_document_id or ""),
            str(source_version_id or ""),
            str(passage_id or ""),
            int(char_start or 0),
            int(char_end or 0),
            json.dumps(detail or {}, sort_keys=True, ensure_ascii=False),
            dedupe_key,
            stamp,
        ),
    )
    if valid and after != before:
        connection.execute(
            "UPDATE legal_instruments SET lifecycle_state = ?, updated_at = ? WHERE instrument_id = ?",
            (after, stamp, instrument_id),
        )
    audit_record(
        connection,
        "legal.lifecycle_event",
        actor=actor,
        entity_type="legal_instrument",
        entity_id=instrument_id,
        detail={
            "event_id": event_id,
            "event_type": event,
            "event_date": date_value,
            "house": house,
            "state_before": before,
            "state_after": after,
            "transition_valid": valid,
            "note": note,
        },
        source="legal",
        created_at=stamp,
    )
    connection.commit()
    item = dict(
        connection.execute(
            "SELECT * FROM legal_lifecycle_events WHERE event_id = ?", (event_id,)
        ).fetchone()
    )
    item["created"] = True
    return item


def list_lifecycle_events(
    connection: sqlite3.Connection, instrument_id: str
) -> list[dict[str, Any]]:
    rows = connection.execute(
        "SELECT * FROM legal_lifecycle_events WHERE instrument_id = ? "
        "ORDER BY recorded_at, event_id",
        (instrument_id,),
    ).fetchall()
    items = []
    for row in rows:
        item = dict(row)
        item["detail"] = json.loads(item.pop("detail_json", "{}") or "{}")
        items.append(item)
    return items


def extract_lifecycle_events(
    text: str,
    instrument_type: str,
    *,
    dates: Iterable[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Derive lifecycle events from extracted dates (deterministic, no guessing).

    An Act without a commencement date yields no in-force event: Gazette publication
    alone leaves it at ``GAZETTE_PUBLISHED`` (spec §8.3).
    """
    rows = list(dates) if dates is not None else extract_dates_from_text(text)
    source = str(text or "").lower()
    events: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, str]] = set()

    def add(
        event_type: str,
        date_value: str,
        *,
        house: str = "",
        section_ref: str = "",
        material: bool = True,
    ) -> None:
        key = (event_type, date_value, house, section_ref)
        if key in seen:
            return
        seen.add(key)
        events.append(
            {
                "event_type": event_type,
                "event_date": date_value,
                "house": house,
                "section_ref": section_ref,
                "material": material,
            }
        )

    if instrument_type in _JUDICIAL_TYPES:
        for row in rows:
            if row["date_kind"] == "decision":
                add("JUDGMENT_DELIVERED" if instrument_type == "judgment" else "ORDER_PASSED", row["date_value"])
        return events

    ordered = sorted(rows, key=lambda r: (r["date_value"], r["date_kind"]))
    houses_seen: set[str] = set()
    partial_section = any(r["date_kind"] == "section_commencement" for r in ordered)
    for row in ordered:
        kind = row["date_kind"]
        value = row["date_value"]
        if kind == "introduction":
            add("BILL_INTRODUCED", value)
        elif kind == "house_passed":
            house = row.get("house", "")
            houses_seen.add(house.lower())
            add("HOUSE_PASSED", value, house=house)
        elif kind == "assent":
            before = list_lifecycle_states(events)
            if "ASSENT_PENDING" not in before:
                add("ASSENT_PENDING", value, material=False)
            add("ASSENT_RECEIVED", value)
        elif kind == "gazette_publication":
            add("GAZETTE_PUBLISHED", value)
        elif kind == "commencement":
            if partial_section and any(
                r["date_kind"] == "section_commencement" and r["date_value"] == value
                for r in ordered
            ):
                # The same date is already carried by the section-specific rows below.
                continue
            add("COMMENCEMENT_SPECIFIED", value)
            if partial_section or "partly" in source or "in part" in source or "in stages" in source:
                add("PARTIALLY_IN_FORCE", value)
            elif instrument_type in ("act", "ordinance", "rule", "regulation", "scheme"):
                add("FULLY_IN_FORCE", value)
        elif kind == "section_commencement":
            add("COMMENCEMENT_SPECIFIED", value, section_ref=row.get("section_ref", ""))
            add("PARTIALLY_IN_FORCE", value, section_ref=row.get("section_ref", ""))
        elif kind == "repeal_effective":
            add("REPEALED", value)
    return events


def list_lifecycle_states(events: Iterable[dict[str, Any]]) -> list[str]:
    """The event types present in a list of derived events (small helper)."""
    return [str(e.get("event_type")) for e in events]


# ---------------------------------------------------------------------------
# Versions, provisions and section diffs
# ---------------------------------------------------------------------------

_SECTION_HEADING_RE = re.compile(
    r"^(?:section\s+)?(\d+[A-Za-z]?)[\.\)\s]+(.{0,80})$", flags=re.IGNORECASE
)


def extract_statute_sections(connection: sqlite3.Connection, version_id: str) -> list[dict[str, Any]]:
    """Group a document version's passages into statute sections.

    A heading line such as "12. Definitions" or "Section 12. Definitions" starts a
    section; the text that follows it (lines in the same passage and later
    paragraphs) belongs to it until the next heading. Headings may arrive either as
    their own ``section`` passage or as the first line of a ``paragraph`` passage
    (a heading directly followed by its body). Offsets and the passage id of the
    heading are carried so every provision points back to the source text.
    """
    passages = ingest_mod.list_passages(connection, version_id)
    sections: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for passage in passages:
        text = str(passage.get("text") or "")
        stripped = text.strip()
        lines = [line.strip() for line in stripped.split("\n") if line.strip()]
        if not lines:
            continue
        first = lines[0]
        kind = str(passage.get("kind") or "paragraph")
        heading_match = _SECTION_HEADING_RE.match(first)
        if heading_match and first.lower().startswith("chapter"):
            heading_match = None
        remainder = "\n".join(lines[1:]).strip()
        if heading_match is not None and kind == "section":
            ref = heading_match.group(1).upper()
            current = {
                "section_ref": ref,
                "heading": first,
                "text": remainder,
                "passage_id": str(passage.get("passage_id") or ""),
                "char_start": int(passage.get("char_start") or 0),
                "char_end": int(passage.get("char_end") or 0),
            }
            sections.append(current)
            continue
        if heading_match is not None and kind == "paragraph" and len(first) <= 90:
            ref = heading_match.group(1).upper()
            current = {
                "section_ref": ref,
                "heading": first,
                "text": remainder,
                "passage_id": str(passage.get("passage_id") or ""),
                "char_start": int(passage.get("char_start") or 0),
                "char_end": int(passage.get("char_end") or 0),
            }
            sections.append(current)
            continue
        if kind == "section":
            # A structural heading (Chapter, Part, an Article label) is not a section.
            current = None
            continue
        if current is None:
            continue
        body = f"{current['text']}\n\n{stripped}" if current["text"] else stripped
        current["text"] = body
        current["char_end"] = int(passage.get("char_end") or current["char_end"])
    cleaned = []
    for section in sections:
        item = dict(section)
        item["text"] = item["text"].strip()
        if item["text"]:
            cleaned.append(item)
    return cleaned


def list_versions(connection: sqlite3.Connection, instrument_id: str) -> list[dict[str, Any]]:
    rows = connection.execute(
        "SELECT * FROM legal_instrument_versions WHERE instrument_id = ? ORDER BY version_number",
        (instrument_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def _provision_rows(connection: sqlite3.Connection, version_id: str) -> dict[str, dict[str, Any]]:
    rows = connection.execute(
        "SELECT * FROM legal_provisions WHERE version_id = ? ORDER BY section_ref",
        (version_id,),
    ).fetchall()
    return {str(row["section_ref"]): dict(row) for row in rows}


def save_instrument_version(
    connection: sqlite3.Connection,
    instrument_id: str,
    *,
    label: str = "",
    document_id: str = "",
    document_version_id: str = "",
    source_id: str = "",
    amendment_source: str = "",
    effective_from: str = "",
    effective_to: str = "",
    verification_status: str = "UNVERIFIED",
    provisions: Iterable[dict[str, Any]] | None = None,
    now: str | None = None,
    actor: str = "owner",
) -> dict[str, Any]:
    """Add a new version of an Act/instrument with its provisions (never overwrites)."""
    _require_instrument(connection, instrument_id)
    if verification_status not in VERIFICATION_STATUSES:
        raise ValueError(f"unknown verification_status: {verification_status!r}")
    stamp = now or utc_now()
    if effective_from and not parse_date(effective_from):
        raise ValueError(f"invalid effective_from: {effective_from!r}")
    existing = list_versions(connection, instrument_id)
    number = (max(int(v["version_number"]) for v in existing) + 1) if existing else 1
    version_id = deterministic_id("lver", instrument_id, number)
    provision_list = list(provisions) if provisions is not None else (
        extract_statute_sections(connection, document_version_id) if document_version_id else []
    )
    if existing:
        previous = existing[-1]
        connection.execute(
            "UPDATE legal_instrument_versions SET status = 'superseded', effective_to = ? "
            "WHERE version_id = ? AND status = 'active' AND effective_to = ''",
            (effective_from, previous["version_id"]),
        )
    connection.execute(
        """
        INSERT INTO legal_instrument_versions(
            version_id, instrument_id, version_number, label, document_id,
            document_version_id, source_id, amendment_source, effective_from,
            effective_to, verification_status, status, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?)
        """,
        (
            version_id,
            instrument_id,
            number,
            str(label or f"version {number}"),
            str(document_id or ""),
            str(document_version_id or ""),
            str(source_id or ""),
            str(amendment_source or ""),
            str(effective_from or ""),
            str(effective_to or ""),
            verification_status,
            stamp,
        ),
    )
    for provision in provision_list:
        ref = str(provision.get("section_ref") or "").strip()
        if not ref:
            continue
        provision_id = deterministic_id("lprv", version_id, ref)
        connection.execute(
            """
            INSERT OR IGNORE INTO legal_provisions(
                provision_id, instrument_id, version_id, section_ref, heading, text,
                passage_id, document_id, version_ref, char_start, char_end, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                provision_id,
                instrument_id,
                version_id,
                ref,
                str(provision.get("heading") or ""),
                str(provision.get("text") or ""),
                str(provision.get("passage_id") or ""),
                str(provision.get("document_id") or document_id or ""),
                str(provision.get("document_version_id") or document_version_id or ""),
                int(provision.get("char_start") or 0),
                int(provision.get("char_end") or 0),
                stamp,
            ),
        )
    audit_record(
        connection,
        "legal.version_added",
        actor=actor,
        entity_type="legal_instrument",
        entity_id=instrument_id,
        detail={
            "version_id": version_id,
            "version_number": number,
            "label": label,
            "amendment_source": amendment_source,
            "effective_from": effective_from,
            "provisions": len([p for p in provision_list if str(p.get("section_ref") or "").strip()]),
        },
        source="legal",
        created_at=stamp,
    )
    connection.commit()
    result = dict(
        connection.execute(
            "SELECT * FROM legal_instrument_versions WHERE version_id = ?", (version_id,)
        ).fetchone()
    )
    result["provision_count"] = len(_provision_rows(connection, version_id))
    return result


def classify_diff_class(
    section_ref: str,
    heading: str,
    old_text: str,
    new_text: str,
    *,
    explicit: str | None = None,
) -> str:
    """Classify a section change deterministically (spec §8.6)."""
    if explicit and explicit in DIFF_CLASSES:
        return explicit
    old = str(old_text or "").strip()
    new = str(new_text or "").strip()
    if not old and new:
        return "insertion"
    if old and not new:
        return "omission"
    if old == new:
        return "unchanged"
    low_new = new.lower()
    low_ref = f"{section_ref} {heading}".lower()
    if low_new in {"omitted", "[omitted]", "deleted"} or low_new.startswith("omitted by"):
        return "omission"
    if "schedule" in low_ref:
        return "schedule_change"
    if "definition" in low_ref or (" means " in f" {old.lower()} " and " means " in f" {new.lower()} "):
        return "definition_change"
    if low_new.startswith("renumbered") or (old and "renumbered" in low_new):
        return "renumbering"
    if "corrigendum" in low_new or "corrected" in low_new:
        return "corrigendum"
    if "consequential" in low_new:
        return "consequential_amendment"
    if "repealed" in low_new and len(new) < 60:
        return "repeal"
    return "substitution"


def compute_section_diffs(
    connection: sqlite3.Connection,
    instrument_id: str,
    from_version_id: str,
    to_version_id: str,
    *,
    effective_date: str = "",
    amendment_source: str = "",
    verification_status: str = "UNVERIFIED",
    now: str | None = None,
    actor: str = "owner",
) -> list[dict[str, Any]]:
    """Compute and store section-level diffs between two versions of an instrument."""
    _require_instrument(connection, instrument_id)
    if verification_status not in VERIFICATION_STATUSES:
        raise ValueError(f"unknown verification_status: {verification_status!r}")
    if effective_date and not parse_date(effective_date):
        raise ValueError(f"invalid effective_date: {effective_date!r}")
    stamp = now or utc_now()
    old = _provision_rows(connection, from_version_id)
    new = _provision_rows(connection, to_version_id)
    refs = sorted(set(old) | set(new))
    results: list[dict[str, Any]] = []
    for ref in refs:
        old_row = old.get(ref)
        new_row = new.get(ref)
        old_text = str(old_row["text"]) if old_row else ""
        new_text = str(new_row["text"]) if new_row else ""
        heading = str((new_row or old_row or {}).get("heading") or "")
        diff_class = classify_diff_class(ref, heading, old_text, new_text)
        if diff_class == "unchanged":
            continue
        diff_id = deterministic_id("sdiff", instrument_id, from_version_id, to_version_id, ref)
        existing = connection.execute(
            "SELECT * FROM section_diffs WHERE diff_id = ?", (diff_id,)
        ).fetchone()
        if existing:
            item = dict(existing)
            item["created"] = False
            results.append(item)
            continue
        connection.execute(
            """
            INSERT INTO section_diffs(
                diff_id, instrument_id, from_version_id, to_version_id, section_ref,
                diff_class, old_text, new_text, amendment_source, effective_date,
                verification_status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                diff_id,
                instrument_id,
                from_version_id,
                to_version_id,
                ref,
                diff_class,
                old_text,
                new_text,
                str(amendment_source or ""),
                str(effective_date or ""),
                verification_status,
                stamp,
            ),
        )
        audit_record(
            connection,
            "legal.section_diff",
            actor=actor,
            entity_type="legal_instrument",
            entity_id=instrument_id,
            detail={
                "diff_id": diff_id,
                "section_ref": ref,
                "diff_class": diff_class,
                "from_version_id": from_version_id,
                "to_version_id": to_version_id,
                "effective_date": effective_date,
            },
            source="legal",
            created_at=stamp,
        )
        item = dict(
            connection.execute("SELECT * FROM section_diffs WHERE diff_id = ?", (diff_id,)).fetchone()
        )
        item["created"] = True
        results.append(item)
    connection.commit()
    return results


def list_section_diffs(
    connection: sqlite3.Connection, instrument_id: str, *, to_version_id: str | None = None
) -> list[dict[str, Any]]:
    if to_version_id:
        rows = connection.execute(
            "SELECT * FROM section_diffs WHERE instrument_id = ? AND to_version_id = ? "
            "ORDER BY section_ref",
            (instrument_id, to_version_id),
        ).fetchall()
    else:
        rows = connection.execute(
            "SELECT * FROM section_diffs WHERE instrument_id = ? ORDER BY effective_date, section_ref",
            (instrument_id,),
        ).fetchall()
    return [dict(row) for row in rows]


# ---------------------------------------------------------------------------
# Judgment extraction (deterministic, never invents a field)
# ---------------------------------------------------------------------------

_CASE_NUMBER_RE = re.compile(
    r"\b((?:Civil\s+Appeal|Criminal\s+Appeal|Civil|Criminal|Writ\s+Petition|"
    r"Special\s+Leave\s+Petition|SLP|Appeal|"
    r"C\.?\s*A\.?|Crl\.?\s*A\.?|W\.?\s*P\.?|Diary)\s*(?:\([A-Za-z]+\))?\s*"
    r"No\.?\s*\d+(?:\s*(?:of|/)\s*\d{4})?)\b",
    flags=re.IGNORECASE,
)
_CITATION_RE = re.compile(
    r"(\[\d{4}\]\s+\d+\s+[A-Z][A-Za-z\.]*\s+\d+|\(\d{4}\)\s+\d+\s+[A-Z][A-Za-z\.]*\s+\d+|AIR\s+\d{4}\s+[A-Z]+\s+\d+)"
)
_HC_STATES = (
    r"(?:Andhra\s+Pradesh|Arunachal\s+Pradesh|Himachal\s+Pradesh|Madhya\s+Pradesh|"
    r"Jammu\s+and\s+Kashmir(?:\s+and\s+Ladakh)?|Punjab\s+and\s+Haryana|Uttar\s+Pradesh|"
    r"Tamil\s+Nadu|West\s+Bengal|Delhi|Bombay|Madras|Calcutta|Karnataka|Kerala|Gujarat|"
    r"Telangana|Rajasthan|Bihar|Jharkhand|Chhattisgarh|Odisha|Orissa|Uttarakhand|Assam|"
    r"Meghalaya|Manipur|Tripura|Sikkim|Gauhati|Patna|Allahabad|Goa|Mumbai|Nagpur)"
)
_COURT_RE = re.compile(
    r"(?i:Supreme\s+Court\s+of\s+India|National\s+Company\s+Law\s+Tribunal|Appellate\s+Tribunal)"
    r"|(?-i:High\s+Court\s+of\s+(?:Judicature\s+at\s+)?" + _HC_STATES + r")"
    r"|(?-i:High\s+Court\s+of\s+[A-Z][A-Za-z]+)"
    r"|(?-i:(?!The\b)[A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+){0,3}\s+Tribunal)",
)
_STATUTE_RE = re.compile(
    r"(?:Section|Sections|Sec\.?)\s+([0-9A-Za-z(),\s]{1,30}?)\s+of\s+the\s+"
    r"([A-Z][A-Za-z\s]{2,60}?(?:Act|Code|Rules|Constitution|Regulations))"
    r"(?:,?\s*(\d{4}))?",
)
_JUDGE_RE = re.compile(r"(?:Coram|Bench)\s*[:\-]\s*([^\n]+)", flags=re.IGNORECASE)


def _find_field_passage(passages: list[dict[str, Any]], keywords: tuple[str, ...]) -> dict[str, Any] | None:
    for keyword in keywords:
        for passage in passages:
            if keyword in str(passage.get("text") or "").lower():
                return passage
    return None


def extract_judgment(
    connection: sqlite3.Connection,
    instrument_id: str,
    *,
    document_id: str = "",
    document_version_id: str = "",
    title: str = "",
    text: str | None = None,
    passages: list[dict[str, Any]] | None = None,
    upload_date: str = "",
    now: str | None = None,
    actor: str = "owner",
) -> dict[str, Any]:
    """Extract the §8.4 judgment fields deterministically; missing fields stay missing."""
    _require_instrument(connection, instrument_id)
    stamp = now or utc_now()
    if passages is None and document_version_id:
        passages = ingest_mod.list_passages(connection, document_version_id)
    passages = passages or []
    body = str(text or "")
    if not body and passages:
        body = "\n\n".join(str(p.get("text") or "") for p in passages)
    fields: dict[str, Any] = {
        "case_title": str(title or "").strip() or MISSING,
        "case_number": MISSING,
        "citation": MISSING,
        "court": MISSING,
        "jurisdiction": MISSING,
        "bench_strength": 0,
        "decision_date": MISSING,
        "upload_date": str(upload_date or "").strip() or MISSING,
        "case_type": MISSING,
        "procedural_stage": MISSING,
        "holding": MISSING,
        "obiter": MISSING,
        "operative_directions": MISSING,
    }
    judges: list[str] = []
    statutes: list[dict[str, str]] = []
    authorities: list[str] = []
    majority: list[str] = []
    dissent: list[str] = []

    case_match = _CASE_NUMBER_RE.search(body)
    if case_match:
        fields["case_number"] = case_match.group(1).strip()
    cite_match = _CITATION_RE.search(body)
    if cite_match:
        fields["citation"] = cite_match.group(1).strip()
    court_match = _COURT_RE.search(f"{title}\n{body[:1500]}")
    if court_match:
        court = re.sub(r"\s+", " ", court_match.group(0)).strip()
        fields["court"] = court
        if "supreme court" in court.lower():
            fields["jurisdiction"] = "IN"
        elif "high court" in court.lower():
            state = court.lower().split("high court of", 1)[-1].strip()
            state = re.sub(r"^judicature\s+at\s+", "", state)
            fields["jurisdiction"] = f"IN-{state.upper().replace(' ', '_')}" if state else "IN"
        else:
            fields["jurisdiction"] = UNKNOWN
    judge_match = _JUDGE_RE.search(body)
    if judge_match:
        raw = judge_match.group(1)
        raw = re.split(r"\b(?:Date|Judgment|Order)\b", raw)[0].strip().rstrip(".")
        judges = [part.strip().rstrip(".") for part in re.split(r",|\band\b", raw) if part.strip().rstrip(".")]
        fields["bench_strength"] = len(judges)
    decision_match = re.search(
        r"(?:date\s+of\s+(?:decision|judgment)|judgment\s+dated|decided\s+on|pronounced\s+on)"
        r"\s*(?:on|:)?\s*" + _DATE_TOKEN,
        body,
        flags=re.IGNORECASE,
    )
    if decision_match:
        parsed = parse_date(decision_match.group(1))
        if parsed:
            fields["decision_date"] = parsed
    if re.search(r"\b(appeal|appellant)\b", f"{title}\n{body[:800]}", flags=re.IGNORECASE):
        fields["case_type"] = "appeal"
    elif re.search(r"\b(writ\s+petition|petitioner)\b", f"{title}\n{body[:800]}", flags=re.IGNORECASE):
        fields["case_type"] = "writ"
    elif re.search(r"\b(special\s+leave\s+petition|SLP)\b", f"{title}\n{body[:800]}", flags=re.IGNORECASE):
        fields["case_type"] = "special_leave_petition"
    if re.search(r"\b(reference\s+to\s+(?:a\s+)?larger\s+bench|referred\s+to\s+(?:a\s+)?larger\s+bench)\b", body, flags=re.IGNORECASE):
        fields["procedural_stage"] = "referred_to_larger_bench"
    elif re.search(r"\b(interim|ad-?interim)\s+(?:order|relief)\b", body, flags=re.IGNORECASE):
        fields["procedural_stage"] = "interim"
    elif fields["case_type"] != MISSING:
        fields["procedural_stage"] = "final"

    for match in _STATUTE_RE.finditer(body):
        entry = {
            "sections": re.sub(r"\s+", " ", match.group(1)).strip(" ,"),
            "act": re.sub(r"\s+", " ", match.group(2)).strip(),
        }
        if match.group(3):
            entry["year"] = match.group(3)
        if entry not in statutes:
            statutes.append(entry)
    for match in _CITATION_RE.finditer(body):
        value = match.group(1).strip()
        if value != fields["citation"] and value not in authorities:
            authorities.append(value)
    if statutes and fields["case_type"] == MISSING:
        fields["case_type"] = "statutory_interpretation"

    holding_passage = _find_field_passage(passages, ("we hold", "held that", "in our view", "it is held"))
    if holding_passage:
        fields["holding"] = str(holding_passage.get("text") or "")
    obiter_passage = _find_field_passage(passages, ("obiter", "by way of aside", "aside, we note"))
    if obiter_passage:
        fields["obiter"] = str(obiter_passage.get("text") or "")
    operative_passage = _find_field_passage(passages, ("directed", "directions", "disposed of", "writ is allowed", "appeal is dismissed"))
    if operative_passage:
        fields["operative_directions"] = str(operative_passage.get("text") or "")
    for passage in passages:
        low = str(passage.get("text") or "").lower()
        if "dissent" in low or "respectfully disagree" in low:
            dissent.append(str(passage.get("passage_id") or ""))
        elif "concurring" in low or "agree with" in low:
            majority.append(str(passage.get("passage_id") or ""))
    for judge in judges:
        if "dissent" not in judge.lower():
            majority.append(judge)
    if dissent and not fields["holding"]:
        fields["holding"] = MISSING

    missing = [key for key in fields if fields[key] == MISSING]
    present = len(fields) - len(missing)
    confidence = round(present / len(fields), 4)
    extraction_id = deterministic_id("jex", instrument_id)
    payload = (
        extraction_id,
        instrument_id,
        document_id,
        document_version_id,
        fields["case_title"],
        fields["case_number"],
        fields["citation"],
        fields["court"],
        fields["jurisdiction"],
        int(fields["bench_strength"]),
        json.dumps(judges, ensure_ascii=False),
        fields["decision_date"],
        fields["upload_date"],
        fields["case_type"],
        fields["procedural_stage"],
        fields["holding"],
        str((holding_passage or {}).get("passage_id") or ""),
        int((holding_passage or {}).get("char_start") or 0),
        int((holding_passage or {}).get("char_end") or 0),
        fields["obiter"],
        fields["operative_directions"],
        json.dumps(majority, ensure_ascii=False),
        json.dumps(dissent, ensure_ascii=False),
        json.dumps(statutes, ensure_ascii=False),
        json.dumps(authorities, ensure_ascii=False),
        json.dumps(missing, ensure_ascii=False),
        "deterministic",
        confidence,
        stamp,
    )
    connection.execute(
        """
        INSERT INTO judgment_extractions(
            extraction_id, instrument_id, document_id, document_version_id, case_title,
            case_number, citation, court, jurisdiction, bench_strength, judges_json,
            decision_date, upload_date, case_type, procedural_stage, holding,
            holding_passage_id, holding_char_start, holding_char_end, obiter,
            operative_directions, majority_json, dissent_json, statutes_json,
            earlier_authorities_json, missing_fields_json, extraction_method,
            confidence, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(instrument_id) DO UPDATE SET
            document_id = excluded.document_id,
            document_version_id = excluded.document_version_id,
            case_title = excluded.case_title,
            case_number = excluded.case_number,
            citation = excluded.citation,
            court = excluded.court,
            jurisdiction = excluded.jurisdiction,
            bench_strength = excluded.bench_strength,
            judges_json = excluded.judges_json,
            decision_date = excluded.decision_date,
            upload_date = excluded.upload_date,
            case_type = excluded.case_type,
            procedural_stage = excluded.procedural_stage,
            holding = excluded.holding,
            holding_passage_id = excluded.holding_passage_id,
            holding_char_start = excluded.holding_char_start,
            holding_char_end = excluded.holding_char_end,
            obiter = excluded.obiter,
            operative_directions = excluded.operative_directions,
            majority_json = excluded.majority_json,
            dissent_json = excluded.dissent_json,
            statutes_json = excluded.statutes_json,
            earlier_authorities_json = excluded.earlier_authorities_json,
            missing_fields_json = excluded.missing_fields_json,
            extraction_method = excluded.extraction_method,
            confidence = excluded.confidence,
            created_at = excluded.created_at
        """,
        payload,
    )
    audit_record(
        connection,
        "legal.judgment_extracted",
        actor=actor,
        entity_type="legal_instrument",
        entity_id=instrument_id,
        detail={
            "extraction_id": extraction_id,
            "confidence": confidence,
            "missing_count": len(missing),
            "decision_date": fields["decision_date"],
            "upload_date": fields["upload_date"],
        },
        source="legal",
        created_at=stamp,
    )
    connection.commit()
    result = get_judgment_extraction(connection, instrument_id)
    return result or {}


def _decode_extraction(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    item = dict(row)
    for column in (
        "judges_json",
        "majority_json",
        "dissent_json",
        "statutes_json",
        "earlier_authorities_json",
        "missing_fields_json",
    ):
        key = column.replace("_json", "")
        item[key] = json.loads(item.pop(column, "[]") or "[]")
    return item


def get_judgment_extraction(
    connection: sqlite3.Connection, instrument_id: str
) -> dict[str, Any] | None:
    row = connection.execute(
        "SELECT * FROM judgment_extractions WHERE instrument_id = ?", (instrument_id,)
    ).fetchone()
    return _decode_extraction(row) if row else None


# ---------------------------------------------------------------------------
# Precedential significance and treatments (spec §8.5)
# ---------------------------------------------------------------------------


def record_treatment(
    connection: sqlite3.Connection,
    instrument_id: str,
    *,
    treatment: str,
    authority_instrument_id: str = "",
    authority_citation: str = "",
    authority_title: str = "",
    status: str = "UNVERIFIED",
    effective_date: str = "",
    note: str = "",
    source_document_id: str = "",
    now: str | None = None,
    actor: str = "owner",
) -> dict[str, Any]:
    """Record a subsequent treatment of a judgment; verified stays are explicit rows."""
    _require_instrument(connection, instrument_id)
    kind = str(treatment or "").strip()
    if kind not in TREATMENTS:
        raise ValueError(f"unknown treatment: {treatment!r}")
    if status not in VERIFICATION_STATUSES:
        raise ValueError(f"unknown status: {status!r}")
    if effective_date and not parse_date(effective_date):
        raise ValueError(f"invalid effective_date: {effective_date!r}")
    stamp = now or utc_now()
    treatment_id = deterministic_id(
        "ptx", instrument_id, authority_instrument_id, authority_citation, kind
    )
    existing = connection.execute(
        "SELECT * FROM precedent_treatments WHERE treatment_id = ?", (treatment_id,)
    ).fetchone()
    if existing:
        item = dict(existing)
        item["created"] = False
        return item
    connection.execute(
        """
        INSERT INTO precedent_treatments(
            treatment_id, instrument_id, authority_instrument_id, authority_citation,
            authority_title, treatment, status, verified_at, effective_date, note,
            source_document_id, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            treatment_id,
            instrument_id,
            str(authority_instrument_id or ""),
            str(authority_citation or ""),
            str(authority_title or ""),
            kind,
            status,
            stamp if status == "VERIFIED" else "",
            str(effective_date or ""),
            str(note or ""),
            str(source_document_id or ""),
            stamp,
        ),
    )
    audit_record(
        connection,
        "legal.treatment_recorded",
        actor=actor,
        entity_type="legal_instrument",
        entity_id=instrument_id,
        detail={"treatment_id": treatment_id, "treatment": kind, "status": status},
        source="legal",
        created_at=stamp,
    )
    connection.commit()
    item = dict(
        connection.execute(
            "SELECT * FROM precedent_treatments WHERE treatment_id = ?", (treatment_id,)
        ).fetchone()
    )
    item["created"] = True
    return item


def list_treatments(connection: sqlite3.Connection, instrument_id: str) -> list[dict[str, Any]]:
    rows = connection.execute(
        "SELECT * FROM precedent_treatments WHERE instrument_id = ? ORDER BY created_at, treatment_id",
        (instrument_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def assess_precedential_significance(
    extraction: dict[str, Any],
    *,
    treatments: Iterable[dict[str, Any]] = (),
) -> dict[str, Any]:
    """Encode the §8.5 language rules as structured, explainable flags."""
    court = str(extraction.get("court") or "").lower()
    bench = int(extraction.get("bench_strength") or 0)
    stage = str(extraction.get("procedural_stage") or "").lower()
    dissent_passages = list(extraction.get("dissent") or [])
    judge_list = list(extraction.get("judges") or [])

    if "supreme court" in court:
        authority = "supreme_court"
        binding_scope = "all_india"
        binds_nationwide = True
    elif "high court" in court:
        authority = "high_court"
        binding_scope = "state_or_union_territory"
        binds_nationwide = False
    elif "tribunal" in court:
        authority = "tribunal"
        binding_scope = "not_binding_precedent"
        binds_nationwide = False
    else:
        authority = "unknown"
        binding_scope = "unknown"
        binds_nationwide = False

    verified = [t for t in treatments if str(t.get("status")) == "VERIFIED"]
    is_stayed = any(t.get("treatment") == "stayed" for t in verified)
    appeal_pending = any(t.get("treatment") in ("appealed", "review_pending") for t in verified)
    reversed_flag = any(t.get("treatment") == "reversed" for t in verified)
    referred_to_larger_bench = stage == "referred_to_larger_bench"
    is_final = stage == "final" and not appeal_pending
    majority_vs_dissent = "dissent_recorded" if dissent_passages else "unanimous_or_not_stated"

    return {
        "authority": authority,
        "binding_scope": binding_scope,
        "binds_nationwide": binds_nationwide,
        "bench_strength": bench,
        "bench_known": bench > 0,
        "is_final": is_final,
        "procedural_stage": stage or UNKNOWN,
        "majority_vs_dissent": majority_vs_dissent,
        "dissent_passages": dissent_passages,
        "judges": judge_list,
        "stayed": is_stayed,
        "appeal_pending": appeal_pending,
        "reversed": reversed_flag,
        "appeal_does_not_stay": True,
        "reference_to_larger_bench_is_not_final_ruling": True,
        "referred_to_larger_bench": referred_to_larger_bench,
        "landmark_claim": "not characterized as landmark by this system",
        "notes": [
            "an appeal does not by itself stay a judgment; a stay is recorded only when a "
            "verified 'stayed' treatment row exists",
            "a High Court judgment does not bind courts outside its jurisdiction",
            "a reference to a larger Bench is not a final ruling on the referred issue",
            "a new judgment is not described as a landmark without a verified basis",
        ],
    }


# ---------------------------------------------------------------------------
# Processing pipeline (spec §23.4)
# ---------------------------------------------------------------------------


def _document_context(
    connection: sqlite3.Connection, document_id: str
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    document = ingest_mod.get_document(connection, document_id)
    if not document:
        raise LookupError(f"unknown document: {document_id}")
    version_id = str(document.get("current_version_id") or "")
    version_rows = ingest_mod.list_versions(connection, document_id)
    version = next((v for v in version_rows if v.get("version_id") == version_id), None)
    if version is None and version_rows:
        version = version_rows[-1]
    passages = ingest_mod.list_passages(connection, str((version or {}).get("version_id") or "")) if version else []
    return document, version or {}, passages


def _source_verification(connection: sqlite3.Connection, source_id: str) -> str:
    row = connection.execute(
        "SELECT authority_tier, primary_evidence, rights_status FROM source_registry WHERE source_id = ?",
        (source_id,),
    ).fetchone()
    if not row:
        return "UNVERIFIED"
    if str(row["authority_tier"]) == "A" and int(row["primary_evidence"] or 0) == 1:
        return "VERIFIED"
    return "UNVERIFIED"


def process_legal_instrument(
    connection: sqlite3.Connection,
    document_id: str,
    *,
    instrument_type: str | None = None,
    title: str | None = None,
    jurisdiction: str | None = None,
    court: str | None = None,
    upload_date: str = "",
    with_watchlists: bool = True,
    with_brief: bool = True,
    now: str | None = None,
    actor: str = "owner",
) -> dict[str, Any]:
    """Run the §23.4 legal processor over one ingested document.

    Deterministic and offline: classification, separate dates, lifecycle events with
    validated transitions, act versions with section diffs, or judgment extraction.
    Nothing is extracted that the text does not state; missing fields are recorded as
    such. Optionally emits watchlist alerts and builds a labelled legal brief.
    """
    stamp = now or utc_now()
    document, version, passages = _document_context(connection, document_id)
    text = "\n\n".join(str(p.get("text") or "") for p in passages)
    if not text and version:
        text = str(version.get("title") or "")
    kind = (instrument_type or classify_instrument(
        text,
        doc_type=str(document.get("doc_type") or ""),
        title=str(title or document.get("title") or ""),
    ))
    if kind not in INSTRUMENT_TYPES:
        raise ValueError(f"unknown instrument_type: {instrument_type!r}")
    source_id = str(document.get("source_id") or "")
    verification = _source_verification(connection, source_id)
    instrument = register_instrument(
        connection,
        instrument_type=kind,
        title=str(title or document.get("title") or "").strip() or f"{kind} {document_id}",
        jurisdiction=str(jurisdiction if jurisdiction is not None else (document.get("jurisdiction") or "IN")),
        court=str(court or ""),
        source_id=source_id,
        document_id=document_id,
        verification_status=verification,
        detail={"canonical_url": document.get("canonical_url", ""), "doc_type": document.get("doc_type", "")},
        now=stamp,
        actor=actor,
    )
    instrument_id = str(instrument["instrument_id"])
    version_id = str((version or {}).get("version_id") or "")

    dates = extract_dates_from_text(text)
    recorded_dates: list[dict[str, Any]] = []
    for row in dates:
        recorded_dates.append(
            record_date(
                connection,
                instrument_id,
                row["date_kind"],
                row["date_value"],
                section_ref=row.get("section_ref", ""),
                house=row.get("house", ""),
                source_document_id=document_id,
                verification_status=verification,
                now=stamp,
                actor=actor,
            )
        )
    # A document without a parseable decision date still records upload/retrieval separately.
    if upload_date and parse_date(upload_date):
        recorded_dates.append(
            record_date(
                connection,
                instrument_id,
                "upload",
                upload_date,
                source_document_id=document_id,
                verification_status=verification,
                now=stamp,
                actor=actor,
            )
        )
    if document.get("retrieved_at"):
        pass  # retrieval date is carried on the document version, not a legal date

    derived_events = extract_lifecycle_events(text, kind, dates=sorted(
        [d for d in dates], key=lambda r: (r["date_value"], r["date_kind"])
    ))
    recorded_events: list[dict[str, Any]] = []
    new_events = 0
    for event in derived_events:
        row = record_lifecycle_event(
            connection,
            instrument_id,
            event["event_type"],
            event_date=event["event_date"],
            house=event.get("house", ""),
            section_ref=event.get("section_ref", ""),
            material=bool(event.get("material", True)),
            verification_status=verification,
            source_document_id=document_id,
            source_version_id=version_id,
            now=stamp,
            actor=actor,
        )
        if row.get("created"):
            new_events += 1
        recorded_events.append(row)

    version_result: dict[str, Any] | None = None
    diffs: list[dict[str, Any]] = []
    judgment: dict[str, Any] | None = None
    significance: dict[str, Any] | None = None

    if kind in _JUDICIAL_TYPES:
        judgment = extract_judgment(
            connection,
            instrument_id,
            document_id=document_id,
            document_version_id=version_id,
            title=str(title or document.get("title") or ""),
            text=text,
            passages=passages,
            upload_date=upload_date,
            now=stamp,
            actor=actor,
        )
        significance = assess_precedential_significance(
            judgment, treatments=list_treatments(connection, instrument_id)
        )
        # Carry the extracted court metadata onto the instrument so watchlist priority
        # and brief wording can rely on it (only fills fields that are still empty).
        metadata_updates: dict[str, Any] = {}
        if judgment.get("court") and judgment["court"] != MISSING and not instrument.get("court"):
            metadata_updates["court"] = judgment["court"]
        if judgment.get("bench_strength") and not int(instrument.get("bench_strength") or 0):
            metadata_updates["bench_strength"] = int(judgment["bench_strength"])
        if judgment.get("judges") and not (instrument.get("judges") or []):
            metadata_updates["judges_json"] = json.dumps(judgment["judges"], ensure_ascii=False)
        if (
            judgment.get("case_number")
            and judgment["case_number"] != MISSING
            and not instrument.get("case_number")
        ):
            metadata_updates["case_number"] = judgment["case_number"]
        if (
            judgment.get("citation")
            and judgment["citation"] != MISSING
            and not instrument.get("citation")
        ):
            metadata_updates["citation"] = judgment["citation"]
        if metadata_updates:
            assignments = ", ".join(f"{column} = ?" for column in metadata_updates)
            connection.execute(
                f"UPDATE legal_instruments SET {assignments}, updated_at = ? WHERE instrument_id = ?",
                (*metadata_updates.values(), stamp, instrument_id),
            )
            connection.commit()
        # The extraction contract keeps decision and upload dates separate.
        if judgment.get("decision_date") and judgment["decision_date"] != MISSING:
            record_date(
                connection, instrument_id, "decision", judgment["decision_date"],
                source_document_id=document_id, verification_status=verification,
                now=stamp, actor=actor,
            )
        if judgment.get("upload_date") and judgment["upload_date"] != MISSING:
            record_date(
                connection, instrument_id, "upload", judgment["upload_date"],
                source_document_id=document_id, verification_status=verification,
                now=stamp, actor=actor,
            )
    elif kind in ("act", "bill", "ordinance", "rule", "regulation", "scheme"):
        prior_versions = list_versions(connection, instrument_id)
        provision_source = extract_statute_sections(connection, version_id) if version_id else []
        # Only create a new version when there is text to store and it differs from the last.
        if provision_source:
            last = prior_versions[-1] if prior_versions else None
            last_provisions = _provision_rows(connection, last["version_id"]) if last else {}
            last_texts = {ref: str(p.get("text") or "") for ref, p in last_provisions.items()}
            new_texts = {p["section_ref"]: str(p.get("text") or "") for p in provision_source}
            if last is None or last_texts != new_texts:
                effective = next(
                    (d["date_value"] for d in sorted(dates, key=lambda r: r["date_value"])
                     if d["date_kind"] in ("commencement", "gazette_publication", "assent")),
                    "",
                )
                version_result = save_instrument_version(
                    connection,
                    instrument_id,
                    label="amendment" if last else "original",
                    document_id=document_id,
                    document_version_id=version_id,
                    source_id=source_id,
                    amendment_source=str(document.get("title") or "") if last else "",
                    effective_from=effective,
                    verification_status=verification,
                    provisions=provision_source,
                    now=stamp,
                    actor=actor,
                )
                if last is not None:
                    diffs = compute_section_diffs(
                        connection,
                        instrument_id,
                        last["version_id"],
                        version_result["version_id"],
                        effective_date=effective,
                        amendment_source=str(document.get("title") or ""),
                        verification_status=verification,
                        now=stamp,
                        actor=actor,
                    )
    material = bool(new_events or diffs or (version_result is not None and
                    (version_result.get("version_number") or 0) <= 1) or
                    (judgment is not None and (instrument.get("created"))))

    alerts: list[dict[str, Any]] = []
    brief: dict[str, Any] | None = None
    if material and with_watchlists:
        from lexbrief import watchlists as watchlists_mod

        alerts = watchlists_mod.emit_alerts_for_instrument(
            connection,
            instrument_id,
            events=[row for row in recorded_events if row.get("created")],
            now=stamp,
            actor=actor,
        )
    if (material or new_events) and with_brief:
        from lexbrief import legal_brief as legal_brief_mod

        brief = legal_brief_mod.build_legal_brief(
            connection,
            instrument_id,
            event_id=str(recorded_events[-1]["event_id"]) if recorded_events else "",
            now=stamp,
            actor=actor,
        )

    audit_record(
        connection,
        "legal.processed",
        actor=actor,
        entity_type="legal_instrument",
        entity_id=instrument_id,
        detail={
            "document_id": document_id,
            "instrument_type": kind,
            "dates_recorded": len(recorded_dates),
            "events_new": new_events,
            "version_id": (version_result or {}).get("version_id", ""),
            "diffs": len(diffs),
            "judgment": judgment is not None,
            "alerts": len(alerts),
            "brief_id": (brief or {}).get("brief_id", ""),
            "material": material,
        },
        source="legal",
        created_at=stamp,
    )
    connection.commit()
    return {
        "instrument_id": instrument_id,
        "instrument_type": kind,
        "verification_status": verification,
        "dates": recorded_dates,
        "events": recorded_events,
        "new_events": new_events,
        "version": version_result,
        "diffs": diffs,
        "judgment": judgment,
        "significance": significance,
        "alerts": alerts,
        "brief": brief,
        "material": material,
        "model_calls": 0,
    }
