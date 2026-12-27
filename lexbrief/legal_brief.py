"""Legal impact brief — the 14-field labelled schema (R4, spec §8.7).

Every legal brief the system builds carries the fourteen fields of spec §8.7 in
order. Each field is a list of segments, and every segment has exactly one of five
labels so a reader can tell official text from extracted fact, generated
explanation, opinion and open question:

* ``official_text`` — verbatim text quoted from the source document;
* ``extracted_fact`` — a deterministic fact extracted from the source or the store;
* ``ai_explanation`` — a generated explanation (none is generated in R4: the brief is
  deterministic and $0, so this label appears only when something actually generates);
* ``editorial_opinion`` — an opinion (never manufactured here);
* ``unresolved_question`` — something the source does not establish.

The builder never invents content. Where a field cannot be filled from the recorded
material it says so with an ``unresolved_question`` segment and marks the field
``missing``. A legislative instrument without a verified commencement date is never
described as fully in force, and judicial briefs inherit the §8.5 language rules
(an appeal does not stay a judgment; a High Court judgment does not bind all India;
a reference to a larger Bench is not a final ruling; no judgment is called a landmark).
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from lexbrief.storage.migrations import deterministic_id
from lexbrief.studio.audit import record as audit_record
from lexbrief.sysinfo import utc_now

__all__ = [
    "BRIEF_FIELDS",
    "BRIEF_FIELD_KEYS",
    "SEGMENT_LABELS",
    "SEGMENT_LABEL_TEXT",
    "build_legal_brief",
    "get_legal_brief",
    "list_legal_briefs",
    "render_legal_brief",
    "set_brief_review",
    "validate_legal_brief_fields",
]

SEGMENT_LABELS: tuple[str, ...] = (
    "official_text",
    "extracted_fact",
    "ai_explanation",
    "editorial_opinion",
    "unresolved_question",
)

SEGMENT_LABEL_TEXT: dict[str, str] = {
    "official_text": "OFFICIAL TEXT",
    "extracted_fact": "EXTRACTED FACT",
    "ai_explanation": "AI EXPLANATION",
    "editorial_opinion": "EDITORIAL OPINION",
    "unresolved_question": "UNRESOLVED QUESTION",
}

#: The fourteen fields of spec §8.7, in order: (key, question).
BRIEF_FIELDS: tuple[tuple[str, str], ...] = (
    ("what_happened", "What happened?"),
    ("primary_source", "Primary source and exact link"),
    ("dates", "Decision/publication/assent/commencement dates as applicable"),
    ("status", "Instrument or case status"),
    ("relevant_law", "Relevant Acts, rules and sections"),
    ("earlier_position", "Earlier legal position, with source"),
    ("exact_change", "Exact change or clarification"),
    ("reasoning_and_effect", "Judicial reasoning and operative effect"),
    ("affected", "Persons/industries affected"),
    ("practical_implications", "Practical implications and compliance steps, where supported"),
    ("pending_and_unresolved", "Pending commencement, implementing rules, appeals or unresolved issues"),
    ("jurisdiction_and_limits", "Jurisdiction and precedential limitations"),
    ("citations", "Source citations and paragraph/page references"),
    ("verification_and_review", "Verification timestamp and human-review status"),
)

BRIEF_FIELD_KEYS: tuple[str, ...] = tuple(key for key, _ in BRIEF_FIELDS)

_LABELS = "official_text"
_DASH = {"official_text": "OFFICIAL TEXT", "extracted_fact": "EXTRACTED FACT"}
_BRIEF_STATUSES = ("draft", "needs_review", "ready", "withdrawn")
_REVIEW_STATUSES = ("unreviewed", "in_review", "reviewed", "approved", "rejected")
_LEGISLATIVE_TYPES = ("act", "bill", "ordinance", "rule", "regulation", "scheme")
_COMMENCEMENT_KINDS = ("commencement", "section_commencement")
_MISSING = "not extracted"


def _seg(label: str, text: str) -> dict[str, str]:
    if label not in SEGMENT_LABELS:
        raise ValueError(f"unknown segment label: {label!r}")
    return {"label": label, "text": str(text or "").strip()}


def _clip(text: str, limit: int = 600) -> str:
    value = " ".join(str(text or "").split())
    if len(value) <= limit:
        return value
    return value[: limit - 1].rstrip() + "…"


def _label(name: str) -> str:
    return str(name or "").replace("_", " ").title()


def _decode_brief(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    item = dict(row)
    item["fields"] = json.loads(item.pop("fields_json", "[]") or "[]")
    return item


def _provisions_for(connection: sqlite3.Connection, version_id: str) -> list[dict[str, Any]]:
    rows = connection.execute(
        "SELECT * FROM legal_provisions WHERE version_id = ? ORDER BY section_ref",
        (version_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def _document_url(connection: sqlite3.Connection, document_id: str) -> str:
    if not document_id:
        return ""
    try:
        row = connection.execute(
            "SELECT canonical_url FROM documents WHERE document_id = ?", (document_id,)
        ).fetchone()
    except sqlite3.Error:
        return ""
    return str(row["canonical_url"] or "") if row else ""


def _is_legislative(kind: str) -> bool:
    return kind in _LEGISLATIVE_TYPES


def _has_commencement(dates: list[dict[str, Any]]) -> bool:
    return any(str(d.get("date_kind")) in _COMMENCEMENT_KINDS for d in dates)


def _field(index: int, key: str, question: str, segments: list[dict[str, str]]) -> dict[str, Any]:
    clean = [seg for seg in segments if seg.get("text")]
    if not clean:
        clean = [
            _seg(
                "unresolved_question",
                "Not established from the recorded source; no value was extracted for this field.",
            )
        ]
    grounded = any(
        seg["label"] in ("official_text", "extracted_fact")
        for seg in clean
    )
    return {
        "index": index,
        "key": key,
        "question": question,
        "segments": clean,
        "missing": not grounded,
    }


def _build_fields(
    connection: sqlite3.Connection,
    instrument: dict[str, Any],
    *,
    dates: list[dict[str, Any]],
    events: list[dict[str, Any]],
    versions: list[dict[str, Any]],
    diffs: list[dict[str, Any]],
    judgment: dict[str, Any] | None,
    treatments: list[dict[str, Any]],
    significance: dict[str, Any] | None,
    event: dict[str, Any] | None,
    provisions: list[dict[str, Any]],
    stamp: str,
) -> list[dict[str, Any]]:
    from lexbrief import legal as legal_mod

    kind = str(instrument.get("instrument_type") or "other")
    kind_label = _label(kind)
    title = str(instrument.get("title") or "")
    verification = str(instrument.get("verification_status") or "UNVERIFIED")
    state = str(instrument.get("lifecycle_state") or "UNKNOWN")
    jurisdiction = str(instrument.get("jurisdiction") or "")
    court = str(instrument.get("court") or "")
    legislative = _is_legislative(kind)
    commencement_recorded = _has_commencement(dates)
    fields: list[dict[str, Any]] = []

    def add(key: str, segments: list[dict[str, str]]) -> None:
        index = len(fields) + 1
        question = dict(BRIEF_FIELDS)[key]
        fields.append(_field(index, key, question, segments))

    # 1. What happened?
    segs: list[dict[str, str]] = [_seg("extracted_fact", f"{kind_label}: {title}.")]
    if instrument.get("citation"):
        segs.append(_seg("extracted_fact", f"Citation: {instrument['citation']}."))
    if instrument.get("case_number"):
        segs.append(_seg("extracted_fact", f"Case number: {instrument['case_number']}."))
    selected = event
    if selected is None and events:
        selected = events[-1]
    if selected is not None:
        detail_bits = [
            _label(str(selected.get("event_type") or "")),
            f"on {selected.get('event_date')}" if selected.get("event_date") else "date not recorded",
        ]
        if selected.get("house"):
            detail_bits.append(f"by {selected['house']}")
        if selected.get("section_ref"):
            detail_bits.append(f"for section {selected['section_ref']}")
        detail_bits.append(
            f"(state {selected.get('state_before') or 'UNKNOWN'} -> {selected.get('state_after') or 'UNKNOWN'})"
        )
        segs.append(_seg("extracted_fact", "Lifecycle event: " + " ".join(detail_bits) + "."))
        if not int(selected.get("transition_valid") or 0):
            segs.append(
                _seg(
                    "unresolved_question",
                    f"The recorded transition was not valid: {selected.get('transition_note') or 'no reason recorded'}.",
                )
            )
    elif not events:
        segs.append(
            _seg("unresolved_question", "No lifecycle event has been recorded for this instrument.")
        )
    if state != "UNKNOWN":
        segs.append(_seg("extracted_fact", f"Current lifecycle state: {state}."))
    add("what_happened", segs)

    # 2. Primary source and exact link
    detail = instrument.get("detail") or {}
    url = str(detail.get("canonical_url") or "") or _document_url(
        connection, str(instrument.get("document_id") or "")
    )
    segs = []
    if url:
        segs.append(_seg("extracted_fact", f"Primary source link: {url}"))
    else:
        segs.append(
            _seg("unresolved_question", "No primary source URL was recorded for this instrument.")
        )
    if instrument.get("source_id"):
        segs.append(_seg("extracted_fact", f"Source registry id: {instrument['source_id']}."))
    if instrument.get("document_id"):
        segs.append(_seg("extracted_fact", f"Ingested document id: {instrument['document_id']}."))
    add("primary_source", segs)

    # 3. Dates (each kind kept separate)
    segs = []
    if dates:
        ordered = sorted(
            dates, key=lambda d: (str(d.get("date_kind") or ""), str(d.get("date_value") or ""))
        )
        for row in ordered:
            qualifiers = []
            if row.get("house"):
                qualifiers.append(f"house: {row['house']}")
            if row.get("section_ref"):
                qualifiers.append(f"section {row['section_ref']}")
            suffix = f" ({'; '.join(qualifiers)})" if qualifiers else ""
            segs.append(
                _seg(
                    "extracted_fact",
                    f"{_label(str(row.get('date_kind') or 'other'))}: {row.get('date_value')}"
                    f"{suffix} [{row.get('verification_status') or 'UNVERIFIED'}].",
                )
            )
    else:
        segs.append(_seg("unresolved_question", "No legal dates were extracted from the source."))
    add("dates", segs)

    # 4. Instrument or case status
    segs = [
        _seg(
            "extracted_fact",
            f"Instrument status: {state}; verification status: {verification}.",
        )
    ]
    if legislative:
        if kind == "bill":
            segs.append(
                _seg(
                    "extracted_fact",
                    "A Bill is not law until it is passed by the required Houses, assented to "
                    "and brought into force as recorded in the lifecycle events.",
                )
            )
        if not commencement_recorded and state in (
            "GAZETTE_PUBLISHED",
            "COMMENCEMENT_SPECIFIED",
            "PARTIALLY_IN_FORCE",
            "UNKNOWN",
        ) and kind != "bill":
            segs.append(
                _seg(
                    "unresolved_question",
                    "No commencement date is recorded from an official source; the instrument is "
                    "not represented as fully in force.",
                )
            )
        elif state == "PARTIALLY_IN_FORCE":
            segs.append(
                _seg(
                    "extracted_fact",
                    "The instrument is partially in force; commencement applies only to the "
                    "provisions recorded in the dates above.",
                )
            )
        elif state == "FULLY_IN_FORCE" and not commencement_recorded:
            segs.append(
                _seg(
                    "unresolved_question",
                    "The recorded state is FULLY_IN_FORCE but no commencement date is recorded; "
                    "the in-force status is unverified.",
                )
            )
    if judgment is not None and significance is not None:
        segs.append(
            _seg(
                "extracted_fact",
                f"Procedural stage: {judgment.get('procedural_stage')}; "
                f"case type: {judgment.get('case_type')}.",
            )
        )
        if significance.get("referred_to_larger_bench"):
            segs.append(
                _seg(
                    "unresolved_question",
                    "The matter is recorded as referred to a larger Bench; no final ruling on "
                    "the referred issue is extracted.",
                )
            )
    if verification == "UNVERIFIED":
        segs.append(
            _seg(
                "unresolved_question",
                "The instrument's verification status is UNVERIFIED; it awaits confirmation "
                "against a primary source.",
            )
        )
    add("status", segs)

    # 5. Relevant Acts, rules and sections
    segs = []
    if judgment is not None:
        for entry in judgment.get("statutes") or []:
            if isinstance(entry, dict):
                act = str(entry.get("act") or "").strip()
                sections = str(entry.get("sections") or "").strip()
                year = str(entry.get("year") or "").strip()
                text = f"Section {sections} of the {act}" if sections else f"The {act}"
                if year:
                    text += f", {year}"
                segs.append(_seg("extracted_fact", text + "."))
            elif str(entry).strip():
                segs.append(_seg("extracted_fact", str(entry).strip() + "."))
    if provisions:
        refs = ", ".join(str(p.get("section_ref")) for p in provisions)
        segs.append(
            _seg(
                "extracted_fact",
                f"Sections recorded in the latest version ({len(provisions)}): {refs}.",
            )
        )
    if not segs:
        segs.append(
            _seg(
                "unresolved_question",
                "No affected Acts, rules or sections were extracted from the source.",
            )
        )
    add("relevant_law", segs)

    # 6. Earlier legal position, with source
    segs = []
    if diffs:
        for diff in diffs:
            old_text = str(diff.get("old_text") or "").strip()
            head = (
                f"Previous text of section {diff.get('section_ref')} "
                f"(version {diff.get('from_version_id')}: "
                + (
                    "insertion — no previous text"
                    if diff.get("diff_class") == "insertion"
                    else _clip(old_text, 500)
                )
                + ")"
            )
            if old_text and diff.get("diff_class") != "insertion":
                segs.append(_seg("official_text", head))
            else:
                segs.append(_seg("extracted_fact", head))
    elif versions:
        first = versions[0]
        segs.append(
            _seg(
                "extracted_fact",
                f"No earlier version is held by LexBrief; the oldest recorded version is v"
                f"{first.get('version_number')} ({first.get('label')}), effective from "
                f"{first.get('effective_from') or 'not recorded'}.",
            )
        )
        segs.append(
            _seg(
                "unresolved_question",
                "The earlier legal position is not stated in the recorded source.",
            )
        )
    else:
        segs.append(
            _seg(
                "unresolved_question",
                "No earlier version is recorded; the earlier legal position is not established "
                "from the source.",
            )
        )
    add("earlier_position", segs)

    # 7. Exact change or clarification
    segs = []
    if diffs:
        for diff in diffs:
            segs.append(
                _seg(
                    "extracted_fact",
                    f"Section {diff.get('section_ref')}: {_label(str(diff.get('diff_class')))}"
                    f" — amendment source: {diff.get('amendment_source') or 'not stated'}; "
                    f"effective: {diff.get('effective_date') or 'not recorded'}; "
                    f"verification: {diff.get('verification_status')}.",
                )
            )
            if diff.get("old_text"):
                segs.append(_seg("official_text", f"Section {diff.get('section_ref')} previous text: {_clip(diff.get('old_text'), 600)}"))
            if diff.get("new_text"):
                segs.append(_seg("official_text", f"Section {diff.get('section_ref')} new text: {_clip(diff.get('new_text'), 600)}"))
    elif versions:
        latest = versions[-1]
        count = len(provisions)
        segs.append(
            _seg(
                "extracted_fact",
                f"First recorded version (v{latest.get('version_number')}, {latest.get('label')}) "
                f"with {count} section(s) extracted; no earlier version exists to diff against.",
            )
        )
    elif judgment is not None:
        segs.append(
            _seg(
                "extracted_fact",
                "This instrument is a judgment; the ruling or clarification is the holding and "
                "operative directions recorded under 'Judicial reasoning and operative effect'.",
            )
        )
    else:
        segs.append(
            _seg(
                "unresolved_question",
                "No textual change or clarification was extracted for this instrument.",
            )
        )
    add("exact_change", segs)

    # 8. Judicial reasoning and operative effect
    segs = []
    if judgment is not None:
        holding = str(judgment.get("holding") or _MISSING)
        if holding != _MISSING and holding.strip():
            segs.append(_seg("official_text", f"Holding: {_clip(holding, 700)}"))
            if judgment.get("holding_passage_id"):
                segs.append(
                    _seg(
                        "extracted_fact",
                        f"Holding passage: {judgment['holding_passage_id']} "
                        f"(chars {judgment.get('holding_char_start')}–{judgment.get('holding_char_end')}).",
                    )
                )
        else:
            segs.append(
                _seg("unresolved_question", "No holding passage was identified in the source text.")
            )
        obiter = str(judgment.get("obiter") or _MISSING)
        if obiter != _MISSING and obiter.strip():
            segs.append(_seg("official_text", f"Obiter: {_clip(obiter, 500)}"))
        operative = str(judgment.get("operative_directions") or _MISSING)
        if operative != _MISSING and operative.strip():
            segs.append(_seg("official_text", f"Operative directions: {_clip(operative, 600)}"))
        else:
            segs.append(
                _seg(
                    "unresolved_question",
                    "No operative directions passage was identified in the source text.",
                )
            )
        majority = judgment.get("majority") or []
        dissent = judgment.get("dissent") or []
        if majority:
            segs.append(_seg("extracted_fact", f"Majority / concurring markers: {', '.join(str(m) for m in majority)}."))
        if dissent:
            segs.append(_seg("extracted_fact", f"Dissenting passage references: {', '.join(str(d) for d in dissent)}."))
        else:
            segs.append(_seg("extracted_fact", "No dissenting opinion was extracted."))
    else:
        segs.append(
            _seg(
                "extracted_fact",
                f"This is a {kind_label.lower()}, not a judicial decision; no judicial reasoning "
                "applies. Its operative effect is recorded under 'Exact change or clarification' "
                "and 'Pending commencement, implementing rules, appeals or unresolved issues'.",
            )
        )
    add("reasoning_and_effect", segs)

    # 9. Persons/industries affected
    add(
        "affected",
        [
            _seg(
                "unresolved_question",
                "Persons and industries affected were not extracted deterministically, and no AI "
                "explanation was generated for this brief.",
            )
        ],
    )

    # 10. Practical implications and compliance steps, where supported
    segs = []
    compliance_dates = [
        d for d in dates if str(d.get("date_kind")) in ("commencement", "section_commencement", "repeal_effective")
    ]
    if compliance_dates:
        for row in compliance_dates:
            where = f" section {row.get('section_ref')}" if row.get("section_ref") else ""
            segs.append(
                _seg(
                    "extracted_fact",
                    f"Compliance date recorded — {_label(str(row.get('date_kind')))}{where}: "
                    f"{row.get('date_value')}.",
                )
            )
    segs.append(
        _seg(
            "unresolved_question",
            "Practical implications and compliance steps were not generated: this brief was built "
            "deterministically without a model call, and the source does not itself prescribe them.",
        )
    )
    add("practical_implications", segs)

    # 11. Pending commencement, implementing rules, appeals or unresolved issues
    segs = []
    if legislative:
        if kind == "bill" and state in (
            "BILL_INTRODUCED",
            "HOUSE_PASSED",
            "REQUIRED_HOUSES_PASSED",
            "ASSENT_PENDING",
            "RESERVED",
            "RETURNED",
        ):
            segs.append(
                _seg(
                    "extracted_fact",
                    f"Pending: the Bill is at {state}; it is not yet law and may lapse or be amended.",
                )
            )
        if kind != "bill":
            if not commencement_recorded:
                segs.append(
                    _seg(
                        "unresolved_question",
                        "Commencement: no commencement date is recorded; implementing rules or "
                        "notifications may still be pending.",
                    )
                )
            elif state == "PARTIALLY_IN_FORCE":
                segs.append(
                    _seg(
                        "unresolved_question",
                        "Partial commencement: further provisions await a separate commencement "
                        "notification.",
                    )
                )
    if judgment is not None and significance is not None:
        pending_any = False
        if significance.get("appeal_pending"):
            segs.append(_seg("extracted_fact", "A verified appeal or review is pending."))
            pending_any = True
        if significance.get("stayed"):
            segs.append(_seg("extracted_fact", "A verified stay is recorded for this judgment."))
            pending_any = True
        if significance.get("referred_to_larger_bench"):
            segs.append(
                _seg(
                    "unresolved_question",
                    "Reference to a larger Bench: the referred question remains unresolved and "
                    "the reference is not a final ruling.",
                )
            )
            pending_any = True
        if not pending_any:
            segs.append(
                _seg(
                    "extracted_fact",
                    "No pending appeal, review or stay is recorded from a verified source.",
                )
            )
        missing_fields = [str(m) for m in (judgment.get("missing_fields") or [])]
        if missing_fields:
            segs.append(
                _seg(
                    "unresolved_question",
                    "Judgment fields not extracted from the source: " + ", ".join(missing_fields) + ".",
                )
            )
    if not segs:
        segs.append(
            _seg(
                "extracted_fact",
                "No pending commencement, implementing rules, appeals or unresolved issues were "
                "identified in the recorded source.",
            )
        )
    add("pending_and_unresolved", segs)

    # 12. Jurisdiction and precedential limitations
    segs = []
    if jurisdiction:
        segs.append(
            _seg(
                "extracted_fact",
                f"Jurisdiction: {jurisdiction}" + (f"; court: {court}" if court else "") + ".",
            )
        )
    else:
        segs.append(_seg("unresolved_question", "Jurisdiction was not recorded for this instrument."))
    if judgment is not None and significance is not None:
        authority = str(significance.get("authority") or "unknown")
        if authority == "supreme_court":
            segs.append(
                _seg(
                    "extracted_fact",
                    "Supreme Court of India: binding on all courts in India; binding scope all_india.",
                )
            )
        elif authority == "high_court":
            segs.append(
                _seg(
                    "extracted_fact",
                    "High Court: binds courts within its territorial jurisdiction only; it does "
                    "not bind all India (binding scope: state_or_union_territory).",
                )
            )
        elif authority == "tribunal":
            segs.append(
                _seg(
                    "extracted_fact",
                    "Tribunal order: not binding precedent (binding scope: not_binding_precedent).",
                )
            )
        else:
            segs.append(
                _seg(
                    "unresolved_question",
                    "The court and its precedential weight could not be established from the source.",
                )
            )
        if significance.get("referred_to_larger_bench"):
            segs.append(
                _seg(
                    "unresolved_question",
                    "A reference to a larger Bench is not a final ruling on the referred issue.",
                )
            )
        if significance.get("appeal_pending"):
            segs.append(
                _seg(
                    "extracted_fact",
                    "An appeal or review is pending; an appeal does not by itself stay a judgment.",
                )
            )
        if not significance.get("bench_known"):
            segs.append(_seg("unresolved_question", "Bench strength was not extracted."))
        else:
            segs.append(
                _seg(
                    "extracted_fact",
                    f"Bench strength: {significance.get('bench_strength')} judge(s).",
                )
            )
        segs.append(
            _seg(
                "extracted_fact",
                f"Characterisation: {significance.get('landmark_claim')}.",
            )
        )
    else:
        segs.append(
            _seg(
                "extracted_fact",
                "No precedential limitation applies to a legislative instrument; its effect depends "
                "on the commencement recorded in the dates above.",
            )
        )
    add("jurisdiction_and_limits", segs)

    # 13. Source citations and paragraph/page references
    segs = []
    if judgment is not None:
        for label, key in (
            ("Case citation", "citation"),
            ("Case number", "case_number"),
            ("Court", "court"),
        ):
            value = str(judgment.get(key) or _MISSING)
            if value != _MISSING and value.strip():
                segs.append(_seg("extracted_fact", f"{label}: {value}."))
        if judgment.get("holding_passage_id"):
            segs.append(
                _seg(
                    "extracted_fact",
                    f"Holding paragraph reference: {judgment['holding_passage_id']} "
                    f"(chars {judgment.get('holding_char_start')}–{judgment.get('holding_char_end')}).",
                )
            )
        authorities = [str(a) for a in (judgment.get("earlier_authorities") or []) if str(a).strip()]
        if authorities:
            segs.append(
                _seg("extracted_fact", "Earlier authorities cited: " + "; ".join(authorities) + ".")
            )
    if versions:
        latest = versions[-1]
        segs.append(
            _seg(
                "extracted_fact",
                f"Statutory version: v{latest.get('version_number')} ({latest.get('version_id')}), "
                f"document {latest.get('document_id') or 'not recorded'}.",
            )
        )
        passage_refs = [
            f"section {p.get('section_ref')} passage {p.get('passage_id')} chars "
            f"{p.get('char_start')}–{p.get('char_end')}"
            for p in provisions
            if p.get("passage_id")
        ]
        if passage_refs:
            segs.append(
                _seg("extracted_fact", "Provision references: " + "; ".join(passage_refs) + ".")
            )
    if instrument.get("source_id") or instrument.get("document_id"):
        segs.append(
            _seg(
                "extracted_fact",
                f"Recorded from source {instrument.get('source_id') or 'not recorded'}, "
                f"document {instrument.get('document_id') or 'not recorded'}.",
            )
        )
    if not segs:
        segs.append(
            _seg(
                "unresolved_question",
                "No citation or paragraph reference was extracted for this instrument.",
            )
        )
    add("citations", segs)

    # 14. Verification timestamp and human-review status
    segs = [
        _seg("extracted_fact", f"Verification timestamp (this brief): {stamp}."),
        _seg("extracted_fact", f"Instrument verification status: {verification}."),
        _seg("extracted_fact", "Human review status: unreviewed."),
        _seg(
            "extracted_fact",
            "This brief is deterministic and unapproved; a person must review it before "
            "publication or reliance.",
        ),
    ]
    add("verification_and_review", segs)

    return fields


def validate_legal_brief_fields(fields: list[dict[str, Any]]) -> list[str]:
    """Return a list of contract violations for a brief's fields (empty = valid)."""
    problems: list[str] = []
    if len(fields) != len(BRIEF_FIELDS):
        problems.append(f"expected {len(BRIEF_FIELDS)} fields, found {len(fields)}")
    for position, (key, question) in enumerate(BRIEF_FIELDS):
        if position >= len(fields):
            break
        item = fields[position]
        if item.get("key") != key:
            problems.append(f"field {position + 1}: expected key {key!r}, found {item.get('key')!r}")
        if item.get("index") != position + 1:
            problems.append(f"field {position + 1}: index is {item.get('index')!r}")
        if not item.get("question"):
            problems.append(f"field {key}: missing question")
        segments = item.get("segments") or []
        if not segments:
            problems.append(f"field {key}: no segments")
        for segment in segments:
            label = segment.get("label")
            if label not in SEGMENT_LABELS:
                problems.append(f"field {key}: unknown label {label!r}")
            if not str(segment.get("text") or "").strip():
                problems.append(f"field {key}: empty segment text")
    return problems


def build_legal_brief(
    connection: sqlite3.Connection,
    instrument_id: str,
    *,
    event_id: str = "",
    now: str | None = None,
    actor: str = "owner",
) -> dict[str, Any]:
    """Build (idempotently) the 14-field labelled legal brief for one instrument."""
    from lexbrief import legal as legal_mod

    instrument = legal_mod.get_instrument(connection, instrument_id)
    if not instrument:
        raise LookupError(f"unknown legal instrument: {instrument_id}")
    stamp = now or utc_now()
    brief_id = deterministic_id("lbrf", instrument_id, event_id)
    existing = connection.execute(
        "SELECT * FROM legal_briefs WHERE brief_id = ?", (brief_id,)
    ).fetchone()
    if existing:
        item = _decode_brief(existing)
        item["created"] = False
        return item

    dates = legal_mod.list_dates(connection, instrument_id)
    events = legal_mod.list_lifecycle_events(connection, instrument_id)
    versions = legal_mod.list_versions(connection, instrument_id)
    diffs = legal_mod.list_section_diffs(connection, instrument_id)
    judgment = legal_mod.get_judgment_extraction(connection, instrument_id)
    treatments = legal_mod.list_treatments(connection, instrument_id)
    significance = (
        legal_mod.assess_precedential_significance(judgment, treatments=treatments)
        if judgment is not None
        else None
    )
    event: dict[str, Any] | None = None
    if event_id:
        event = next((e for e in events if e.get("event_id") == event_id), None)
    if event is None and events:
        event = events[-1]
    provisions: list[dict[str, Any]] = []
    if versions:
        provisions = _provisions_for(connection, str(versions[-1].get("version_id") or ""))

    fields = _build_fields(
        connection,
        instrument,
        dates=dates,
        events=events,
        versions=versions,
        diffs=diffs,
        judgment=judgment,
        treatments=treatments,
        significance=significance,
        event=event,
        provisions=provisions,
        stamp=stamp,
    )
    problems = validate_legal_brief_fields(fields)
    if problems:
        raise ValueError("legal brief failed its schema: " + "; ".join(problems))
    title = f"Legal impact brief — {instrument.get('title') or instrument_id}"
    connection.execute(
        """
        INSERT INTO legal_briefs(
            brief_id, instrument_id, event_id, title, fields_json, status,
            human_review_status, verification_timestamp, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, 'draft', 'unreviewed', ?, ?, ?)
        """,
        (
            brief_id,
            instrument_id,
            str(event_id or ""),
            title,
            json.dumps(fields, ensure_ascii=False),
            stamp,
            stamp,
            stamp,
        ),
    )
    audit_record(
        connection,
        "legal.brief_built",
        actor=actor,
        entity_type="legal_brief",
        entity_id=brief_id,
        detail={
            "instrument_id": instrument_id,
            "event_id": str(event_id or ""),
            "fields": len(fields),
            "missing_fields": sum(1 for f in fields if f.get("missing")),
            "status": "draft",
        },
        source="legal",
        created_at=stamp,
    )
    connection.commit()
    item = _decode_brief(
        connection.execute(
            "SELECT * FROM legal_briefs WHERE brief_id = ?", (brief_id,)
        ).fetchone()
    )
    item["created"] = True
    return item


def get_legal_brief(connection: sqlite3.Connection, brief_id: str) -> dict[str, Any] | None:
    row = connection.execute(
        "SELECT * FROM legal_briefs WHERE brief_id = ?", (brief_id,)
    ).fetchone()
    return _decode_brief(row) if row else None


def list_legal_briefs(
    connection: sqlite3.Connection, *, instrument_id: str | None = None
) -> list[dict[str, Any]]:
    if instrument_id:
        rows = connection.execute(
            "SELECT * FROM legal_briefs WHERE instrument_id = ? ORDER BY created_at, brief_id",
            (instrument_id,),
        ).fetchall()
    else:
        rows = connection.execute(
            "SELECT * FROM legal_briefs ORDER BY created_at, brief_id"
        ).fetchall()
    return [_decode_brief(row) for row in rows]


def set_brief_review(
    connection: sqlite3.Connection,
    brief_id: str,
    *,
    human_review_status: str,
    status: str | None = None,
    now: str | None = None,
    actor: str = "owner",
) -> dict[str, Any]:
    """Record a human review decision on a legal brief (never auto-approves)."""
    if human_review_status not in _REVIEW_STATUSES:
        raise ValueError(f"unknown human_review_status: {human_review_status!r}")
    if status is not None and status not in _BRIEF_STATUSES:
        raise ValueError(f"unknown brief status: {status!r}")
    existing = connection.execute(
        "SELECT * FROM legal_briefs WHERE brief_id = ?", (brief_id,)
    ).fetchone()
    if not existing:
        raise LookupError(f"unknown legal brief: {brief_id}")
    if status is None:
        status = {
            "unreviewed": "draft",
            "in_review": "needs_review",
            "reviewed": "ready",
            "approved": "ready",
            "rejected": "draft",
        }[human_review_status]
    stamp = now or utc_now()
    connection.execute(
        "UPDATE legal_briefs SET status = ?, human_review_status = ?, updated_at = ? WHERE brief_id = ?",
        (status, human_review_status, stamp, brief_id),
    )
    audit_record(
        connection,
        "legal.brief_review",
        actor=actor,
        entity_type="legal_brief",
        entity_id=brief_id,
        detail={
            "human_review_status": human_review_status,
            "status": status,
            "previous_review": existing["human_review_status"],
        },
        source="legal",
        created_at=stamp,
    )
    connection.commit()
    return _decode_brief(
        connection.execute(
            "SELECT * FROM legal_briefs WHERE brief_id = ?", (brief_id,)
        ).fetchone()
    )


def render_legal_brief(brief: dict[str, Any]) -> str:
    """Render a brief as Markdown with an explicit bracketed label on every segment."""
    lines: list[str] = [f"# {brief.get('title') or 'Legal impact brief'}", ""]
    lines.append(
        f"Brief: {brief.get('brief_id')} | Status: {brief.get('status')} | "
        f"Human review: {brief.get('human_review_status')} | "
        f"Verification timestamp: {brief.get('verification_timestamp')}"
    )
    lines.append("")
    lines.append(
        "Segment labels: "
        + "; ".join(
            f"[{SEGMENT_LABEL_TEXT[label]}]" for label in SEGMENT_LABELS
        )
        + "."
    )
    lines.append("")
    for field in brief.get("fields") or []:
        lines.append(f"## {field.get('index')}. {field.get('question')}")
        lines.append("")
        for segment in field.get("segments") or []:
            label = str(segment.get("label"))
            marker = SEGMENT_LABEL_TEXT.get(label, label.upper())
            lines.append(f"- **[{marker}]** {segment.get('text')}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
