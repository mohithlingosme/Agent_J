"""R4 exit gate: deterministic, offline legal-intelligence evaluation (spec §8).

Exercises the real ingest -> legal processor pipeline over scripted fetches and an
in-memory SQLite database: a new Supreme Court judgment, a High Court judgment,
appeals and stays, a larger-Bench reference, an Act amended between two versions,
a Bill progressing through both Houses, and an unverified Tier B source. No model
call and no network call is made; every check is deterministic.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import tempfile
from pathlib import Path
from typing import Any

from lexbrief import legal, legal_brief, watchlists
from lexbrief import source_registry as sr
from lexbrief.ingest import FetchResponse, ingest_url
from lexbrief.storage.schema import initialize_schema

DEFAULT_NOW = "2026-12-17T09:00:00+00:00"

THRESHOLDS: dict[str, float] = {
    "judgment_field_accuracy": 1.0,
    "legal_state_accuracy": 1.0,
    "alert_accuracy": 1.0,
    "dedupe_accuracy": 1.0,
    "brief_schema_compliance": 1.0,
    "brief_label_compliance": 1.0,
}

_CATEGORY_METRIC: dict[str, str] = {
    "judgment_field": "judgment_field_accuracy",
    "legal_state": "legal_state_accuracy",
    "alert": "alert_accuracy",
    "dedupe": "dedupe_accuracy",
    "brief_schema": "brief_schema_compliance",
    "brief_label": "brief_label_compliance",
}

JUDGMENT_URL = "https://sci.example/kaveri"
HIGH_COURT_URL = "https://ecourts.example/kaveri-power"
LARGER_BENCH_URL = "https://sci.example/sample-reference"
ACT_URL = "https://egazette.example/sample-regulation-act"
FULL_ACT_URL = "https://egazette.example/complete-commencement-act"
BILL_URL = "https://sansad.example/sample-governance-bill"
PRIVATE_BILL_URL = "https://livelaw.example/private-members-data-bill"

JUDGMENT_TEXT = """Supreme Court of India
Kaveri v Union of India
Civil Appeal No. 123 of 2026
[2026] 5 SCC 123
Coram: Justice A. Rao, Justice B. Nair
Date of decision: 12 December 2026
Upload date: 15 December 2026

The appellant challenged the order of the High Court of Bombay.

Section 12 of the Data Protection Act, 2023 was considered.

We hold that an appeal does not automatically stay a judgment and a High Court decision does not bind all India.

The appeal is dismissed.
"""

HIGH_COURT_TEXT = """High Court of Delhi
Kaveri Power Ltd v State
W.P. (C) No. 456 of 2026
Coram: Justice C. Menon
Date of decision: 10 December 2026

The petitioner challenged the order of the authority.

We hold that the petitioner is entitled to a hearing.

The petition is dismissed.
"""

LARGER_BENCH_TEXT = """Supreme Court of India
Union of India v Sample Reference
Civil Appeal No. 77 of 2026
Coram: Justice A. Rao, Justice B. Nair, Justice D. Iyer
Date of decision: 5 December 2026

We hold that the question requires authoritative determination.

The matter is referred to a larger Bench for an authoritative ruling.
"""

ACT_V1_TEXT = """The Sample Regulation Act, 2026
Received the assent of the President on 1 November 2026.
Published in the Gazette of India on 5 November 2026.

1. Short title
This Act may be called the Sample Regulation Act, 2026.

2. Definitions
Board means the Sample Board.

3. Penalty
Whoever contravenes section 2 shall be liable to a penalty.
"""

ACT_V2_TEXT = """The Sample Regulation Act, 2026
Notification dated 1 December 2026.
In exercise of its powers, the Central Government directs that section 2 shall come into force on 1 January 2027.

1. Short title
This Act may be called the Sample Regulation Act, 2026.

2. Definitions
Board means the Sample Regulatory Board.

4. Appeals
An appeal shall lie to the Appellate Authority.
"""

FULL_ACT_TEXT = """The Complete Commencement Act, 2026
Received the assent of the President on 1 February 2026.
Published in the Gazette of India on 3 February 2026.
It shall come into force on 1 April 2027.

1. Short title
This Act may be called the Complete Commencement Act, 2026.
"""

BILL_V1_TEXT = """The Sample Governance Bill, 2026
A Bill to provide for governance.
Introduced in the Lok Sabha on 2 December 2026.
Passed by the Lok Sabha on 10 December 2026.

1. Short title
This Bill may be called the Sample Governance Bill, 2026.
"""

BILL_V2_TEXT = """The Sample Governance Bill, 2026
A Bill to provide for governance.
Introduced in the Lok Sabha on 2 December 2026.
Passed by the Lok Sabha on 10 December 2026.
Passed by the Rajya Sabha on 16 December 2026.

1. Short title
This Bill may be called the Sample Governance Bill, 2026.
"""

PRIVATE_BILL_TEXT = """The Private Members Data Bill, 2026
Introduced in the Lok Sabha on 3 December 2026.

1. Short title
This Bill may be called the Private Members Data Bill, 2026.
"""


class _ScriptedFetcher:
    """Fetches from a dict of scripted responses; records every call (no sockets)."""

    def __init__(self) -> None:
        self.responses: dict[str, dict[str, Any]] = {}
        self.calls: list[dict[str, Any]] = []

    def script(
        self,
        url: str,
        body: str | bytes = "",
        *,
        status: int = 200,
        content_type: str = "text/plain; charset=utf-8",
        headers: dict[str, str] | None = None,
        error: str = "",
    ) -> None:
        payload = body.encode("utf-8") if isinstance(body, str) else bytes(body)
        merged = {"Content-Type": content_type}
        merged.update(headers or {})
        self.responses[url] = {
            "status": status,
            "body": payload,
            "headers": merged,
            "error": error,
        }

    def __call__(self, url: str, headers: dict[str, str]) -> FetchResponse:
        self.calls.append({"url": url, "headers": dict(headers)})
        item = self.responses.get(url)
        if item is None:
            return FetchResponse(status_code=404, error="not scripted")
        return FetchResponse(
            status_code=item["status"],
            body=item["body"],
            headers=item["headers"],
            error=item["error"],
        )


class _Checks:
    """Collects named, categorised boolean checks and per-scenario tallies."""

    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []
        self.seen: set[str] = set()
        self.scenario = ""
        self.scenario_order: list[str] = []
        self.scenario_failures: dict[str, list[str]] = {}

    def start(self, scenario_id: str) -> None:
        self.scenario = scenario_id
        if scenario_id not in self.scenario_order:
            self.scenario_order.append(scenario_id)
            self.scenario_failures[scenario_id] = []

    def check(self, category: str, name: str, condition: Any, detail: str = "") -> bool:
        if category not in _CATEGORY_METRIC:
            raise ValueError(f"unknown metric category: {category!r}")
        full = f"{category}.{name}"
        if full in self.seen:
            raise ValueError(f"duplicate check: {full}")
        self.seen.add(full)
        passed = bool(condition)
        self.entries.append(
            {
                "check": full,
                "category": category,
                "name": name,
                "scenario": self.scenario,
                "passed": passed,
                "detail": str(detail)[:400],
            }
        )
        if not passed:
            self.scenario_failures.setdefault(self.scenario, []).append(full)
        return passed


def _field_by_key(brief: dict[str, Any], key: str) -> dict[str, Any]:
    for field in brief.get("fields") or []:
        if field.get("key") == key:
            return field
    return {}


def _field_text(brief: dict[str, Any], key: str) -> str:
    field = _field_by_key(brief, key)
    return "\n".join(str(seg.get("text") or "") for seg in field.get("segments") or [])


def _field_segments(brief: dict[str, Any], key: str, label: str) -> list[str]:
    field = _field_by_key(brief, key)
    return [
        str(seg.get("text") or "")
        for seg in field.get("segments") or []
        if seg.get("label") == label
    ]


def _ingest(
    connection: sqlite3.Connection,
    raw_root: Path,
    fetcher: _ScriptedFetcher,
    *,
    source_id: str,
    url: str,
    body: str,
    now: str,
    title: str,
    doc_type: str,
    jurisdiction: str = "IN",
    stream: str = "L",
) -> dict[str, Any]:
    fetcher.script(url, body)
    outcome = ingest_url(
        connection,
        source_id=source_id,
        url=url,
        fetcher=fetcher,
        raw_root=raw_root,
        now=now,
        stream=stream,
        title=title,
        doc_type=doc_type,
        jurisdiction=jurisdiction,
    )
    if outcome.get("status") not in ("new", "changed"):
        raise RuntimeError(f"ingest of {url} returned {outcome.get('status')!r}")
    return outcome


def _prepare_sources(connection: sqlite3.Connection) -> None:
    sr.sync_registry(connection, now=DEFAULT_NOW)
    for source_id in ("supreme_court_india", "ecourts", "egazette", "sansad", "livelaw"):
        sr.ensure_source(connection, source_id, now=DEFAULT_NOW)
        sr.set_rights(
            connection,
            source_id,
            "permitted",
            robots_status="allowed",
            retrieval_method="document",
            now=DEFAULT_NOW,
        )


def _date_map(rows: list[dict[str, Any]]) -> dict[tuple[str, str], str]:
    return {
        (str(r.get("date_kind")), str(r.get("section_ref") or "")): str(r.get("date_value"))
        for r in rows
    }


def _run(
    connection: sqlite3.Connection,
    raw_root: Path,
    write_evidence: str | Path | None,
) -> dict[str, Any]:
    fetcher = _ScriptedFetcher()
    checks = _Checks()
    _prepare_sources(connection)

    wl_judgments = watchlists.create_watchlist(
        connection,
        name="Judgment watch",
        keywords=["Kaveri"],
        streams=["L"],
        jurisdictions=["IN"],
        min_priority="Normal",
        now=DEFAULT_NOW,
    )
    wl_legislation = watchlists.create_watchlist(
        connection,
        name="Legislation watch",
        keywords=["Sample Regulation Act"],
        streams=["L"],
        min_priority="Informational",
        now=DEFAULT_NOW,
    )
    wl_governance = watchlists.create_watchlist(
        connection,
        name="Governance Bill watch",
        keywords=["Governance Bill"],
        streams=["L"],
        min_priority="Informational",
        now=DEFAULT_NOW,
    )
    wl_private = watchlists.create_watchlist(
        connection,
        name="Private Bill watch",
        keywords=["Private Members"],
        streams=["L"],
        min_priority="Informational",
        now=DEFAULT_NOW,
    )

    # ------------------------------------------------------------------
    # Scenario 1: new Supreme Court judgment
    # ------------------------------------------------------------------
    checks.start("new_judgment")
    sci_out = _ingest(
        connection,
        raw_root,
        fetcher,
        source_id="supreme_court_india",
        url=JUDGMENT_URL,
        body=JUDGMENT_TEXT,
        now="2026-12-16T08:00:00+00:00",
        title="Kaveri v Union of India",
        doc_type="judgment",
    )
    sci = legal.process_legal_instrument(
        connection,
        sci_out["document_id"],
        upload_date="2026-12-15",
        now="2026-12-16T08:01:00+00:00",
    )
    judgment = sci.get("judgment") or {}
    significance = sci.get("significance") or {}
    judges = [str(j) for j in (judgment.get("judges") or [])]
    statutes = judgment.get("statutes") or []
    dates_by_key = _date_map(sci.get("dates") or [])

    checks.check(
        "judgment_field",
        "classification",
        sci.get("instrument_type") == "judgment",
        f"type={sci.get('instrument_type')}",
    )
    checks.check(
        "judgment_field",
        "verification",
        sci.get("verification_status") == "VERIFIED",
        f"verification={sci.get('verification_status')}",
    )
    checks.check(
        "judgment_field",
        "court",
        judgment.get("court") == "Supreme Court of India",
        f"court={judgment.get('court')}",
    )
    checks.check(
        "judgment_field",
        "citation",
        judgment.get("citation") == "[2026] 5 SCC 123",
        f"citation={judgment.get('citation')}",
    )
    checks.check(
        "judgment_field",
        "case_number",
        "Civil Appeal No. 123 of 2026" in str(judgment.get("case_number") or ""),
        f"case_number={judgment.get('case_number')}",
    )
    checks.check(
        "judgment_field",
        "bench_strength",
        judgment.get("bench_strength") == 2 and len(judges) == 2,
        f"bench={judgment.get('bench_strength')} judges={judges}",
    )
    checks.check(
        "judgment_field",
        "judges_with_initials",
        any("Justice A. Rao" in j for j in judges)
        and any("Justice B. Nair" in j for j in judges),
        f"judges={judges}",
    )
    checks.check(
        "judgment_field",
        "decision_date",
        judgment.get("decision_date") == "2026-12-12",
        f"decision={judgment.get('decision_date')}",
    )
    checks.check(
        "judgment_field",
        "upload_date",
        judgment.get("upload_date") == "2026-12-15",
        f"upload={judgment.get('upload_date')}",
    )
    checks.check(
        "judgment_field",
        "decision_upload_separate",
        dates_by_key.get(("decision", "")) == "2026-12-12"
        and dates_by_key.get(("upload", "")) == "2026-12-15"
        and judgment.get("decision_date") != judgment.get("upload_date"),
        f"dates={dates_by_key}",
    )
    checks.check(
        "judgment_field",
        "holding",
        "We hold" in str(judgment.get("holding") or ""),
        f"holding={str(judgment.get('holding') or '')[:80]}",
    )
    checks.check(
        "judgment_field",
        "operative",
        "appeal is dismissed" in str(judgment.get("operative_directions") or ""),
        f"operative={str(judgment.get('operative_directions') or '')[:80]}",
    )
    checks.check(
        "judgment_field",
        "statute_reference",
        any(
            "Data Protection Act" in str(s.get("act") or "")
            and "12" in str(s.get("sections") or "")
            and str(s.get("year") or "") == "2023"
            for s in statutes
            if isinstance(s, dict)
        ),
        f"statutes={statutes}",
    )
    checks.check(
        "judgment_field",
        "authority_supreme_court",
        significance.get("authority") == "supreme_court"
        and significance.get("binding_scope") == "all_india"
        and significance.get("binds_nationwide") is True
        and significance.get("is_final") is True
        and significance.get("appeal_pending") is False
        and significance.get("stayed") is False,
        f"significance={ {k: significance.get(k) for k in ('authority', 'binding_scope', 'binds_nationwide', 'is_final', 'appeal_pending', 'stayed')} }",
    )
    checks.check(
        "judgment_field",
        "no_landmark_claim",
        significance.get("landmark_claim") == "not characterized as landmark by this system",
        f"landmark_claim={significance.get('landmark_claim')}",
    )
    checks.check(
        "judgment_field",
        "doctrinal_flags",
        significance.get("appeal_does_not_stay") is True
        and significance.get("reference_to_larger_bench_is_not_final_ruling") is True,
        f"flags={ {k: significance.get(k) for k in ('appeal_does_not_stay', 'reference_to_larger_bench_is_not_final_ruling')} }",
    )

    sci_alerts = sci.get("alerts") or []
    checks.check(
        "alert",
        "sci_exactly_one",
        len(sci_alerts) == 1,
        f"alerts={len(sci_alerts)}",
    )
    if sci_alerts:
        first_alert = sci_alerts[0]
        checks.check(
            "alert",
            "sci_priority_high",
            first_alert.get("priority") == "High",
            f"priority={first_alert.get('priority')}",
        )
        checks.check(
            "alert",
            "sci_kind_new",
            first_alert.get("kind") == "new" and not first_alert.get("update_of"),
            f"kind={first_alert.get('kind')} update_of={first_alert.get('update_of')}",
        )
        checks.check(
            "alert",
            "sci_watchlist_match",
            first_alert.get("watchlist_id") == wl_judgments["watchlist_id"]
            and "Kaveri" in str(first_alert.get("title") or ""),
            f"title={first_alert.get('title')}",
        )
    else:
        checks.check("alert", "sci_priority_high", False, "no alert")
        checks.check("alert", "sci_kind_new", False, "no alert")
        checks.check("alert", "sci_watchlist_match", False, "no alert")

    sci_brief = sci.get("brief") or {}
    sci_fields = sci_brief.get("fields") or []
    checks.check(
        "brief_schema",
        "sci_brief_built",
        bool(sci_brief) and sci_brief.get("created") is True,
        f"brief_id={sci_brief.get('brief_id')}",
    )
    checks.check(
        "brief_schema",
        "sci_fourteen_fields",
        len(sci_fields) == len(legal_brief.BRIEF_FIELDS) == 14,
        f"fields={len(sci_fields)}",
    )
    checks.check(
        "brief_schema",
        "sci_fields_valid",
        legal_brief.validate_legal_brief_fields(sci_fields) == [],
        "; ".join(legal_brief.validate_legal_brief_fields(sci_fields)),
    )
    checks.check(
        "brief_schema",
        "sci_field_keys_order",
        [f.get("key") for f in sci_fields] == list(legal_brief.BRIEF_FIELD_KEYS),
        f"keys={[f.get('key') for f in sci_fields]}",
    )
    missing_fields = [f.get("key") for f in sci_fields if f.get("missing")]
    checks.check(
        "brief_schema",
        "sci_honest_missing_fields",
        missing_fields == ["earlier_position", "affected", "practical_implications"]
        and all(
            all(
                seg.get("label") == "unresolved_question"
                for seg in (f.get("segments") or [])
            )
            for f in sci_fields
            if f.get("missing")
        ),
        f"missing={missing_fields}",
    )
    checks.check(
        "brief_schema",
        "sci_draft_unreviewed",
        sci_brief.get("status") == "draft"
        and sci_brief.get("human_review_status") == "unreviewed"
        and bool(sci_brief.get("verification_timestamp")),
        f"status={sci_brief.get('status')} review={sci_brief.get('human_review_status')}",
    )

    rendered = legal_brief.render_legal_brief(sci_brief) if sci_brief else ""
    segment_lines = [
        f"- **[{legal_brief.SEGMENT_LABEL_TEXT[str(seg.get('label'))]}]** {seg.get('text')}"
        for field in sci_fields
        for seg in field.get("segments") or []
    ]
    checks.check(
        "brief_label",
        "sci_segment_labels_valid",
        bool(sci_fields)
        and all(
            str(seg.get("label")) in legal_brief.SEGMENT_LABELS
            for field in sci_fields
            for seg in field.get("segments") or []
        ),
        "labels checked",
    )
    checks.check(
        "brief_label",
        "sci_render_labels_every_segment",
        bool(segment_lines) and all(line in rendered for line in segment_lines),
        f"segments={len(segment_lines)}",
    )
    checks.check(
        "brief_label",
        "sci_render_legend_all_five",
        all(
            f"[{legal_brief.SEGMENT_LABEL_TEXT[label]}]" in rendered
            for label in legal_brief.SEGMENT_LABELS
        ),
        "legend checked",
    )
    checks.check(
        "brief_label",
        "sci_uses_official_text_and_unresolved",
        bool(_field_segments(sci_brief, "reasoning_and_effect", "official_text"))
        and bool(_field_segments(sci_brief, "practical_implications", "unresolved_question")),
        "segment mix checked",
    )
    checks.check(
        "brief_label",
        "sci_jurisdiction_binding_all_india",
        "binding on all courts in India" in _field_text(sci_brief, "jurisdiction_and_limits")
        and "not characterized as landmark" in _field_text(sci_brief, "jurisdiction_and_limits"),
        _field_text(sci_brief, "jurisdiction_and_limits")[:160],
    )
    checks.check(
        "brief_label",
        "sci_human_review_not_auto",
        "Human review status: unreviewed" in _field_text(sci_brief, "verification_and_review"),
        _field_text(sci_brief, "verification_and_review")[:160],
    )

    # ------------------------------------------------------------------
    # Scenario 2: unchanged re-ingest and idempotent reprocessing
    # ------------------------------------------------------------------
    checks.start("judgment_idempotency")
    fetcher.script(JUDGMENT_URL, JUDGMENT_TEXT)
    reingest = ingest_url(
        connection,
        source_id="supreme_court_india",
        url=JUDGMENT_URL,
        fetcher=fetcher,
        raw_root=raw_root,
        now="2026-12-17T08:30:00+00:00",
        stream="L",
        title="Kaveri v Union of India",
        doc_type="judgment",
        jurisdiction="IN",
    )
    checks.check(
        "dedupe",
        "unchanged_reingest",
        reingest.get("status") == "unchanged",
        f"status={reingest.get('status')}",
    )
    sci_again = legal.process_legal_instrument(
        connection,
        sci_out["document_id"],
        upload_date="2026-12-15",
        now="2026-12-17T08:31:00+00:00",
    )
    checks.check(
        "dedupe",
        "reprocess_no_new_events",
        sci_again.get("new_events") == 0,
        f"new_events={sci_again.get('new_events')}",
    )
    checks.check(
        "dedupe",
        "reprocess_no_new_alerts",
        sci_again.get("alerts") == [],
        f"alerts={len(sci_again.get('alerts') or [])}",
    )
    checks.check(
        "dedupe",
        "reprocess_no_new_brief",
        sci_again.get("brief") is None,
        f"brief={bool(sci_again.get('brief'))}",
    )
    checks.check(
        "dedupe",
        "reprocess_not_material",
        sci_again.get("material") is False,
        f"material={sci_again.get('material')}",
    )
    sci_instruments = connection.execute(
        "SELECT COUNT(*) FROM legal_instruments WHERE title = ?", ("Kaveri v Union of India",)
    ).fetchone()[0]
    sci_alert_rows = connection.execute(
        "SELECT COUNT(*) FROM legal_alerts WHERE instrument_id = ?", (sci["instrument_id"],)
    ).fetchone()[0]
    sci_brief_rows = connection.execute(
        "SELECT COUNT(*) FROM legal_briefs WHERE instrument_id = ?", (sci["instrument_id"],)
    ).fetchone()[0]
    checks.check(
        "dedupe",
        "no_duplicate_instrument",
        sci_instruments == 1,
        f"instruments={sci_instruments}",
    )
    checks.check(
        "dedupe",
        "alert_count_stable",
        sci_alert_rows == 1,
        f"alerts={sci_alert_rows}",
    )
    checks.check(
        "dedupe",
        "brief_count_stable",
        sci_brief_rows == 1,
        f"briefs={sci_brief_rows}",
    )

    # ------------------------------------------------------------------
    # Scenario 3: High Court judgment does not bind all India
    # ------------------------------------------------------------------
    checks.start("high_court")
    hc_out = _ingest(
        connection,
        raw_root,
        fetcher,
        source_id="ecourts",
        url=HIGH_COURT_URL,
        body=HIGH_COURT_TEXT,
        now="2026-12-16T08:10:00+00:00",
        title="Kaveri Power Ltd v State",
        doc_type="judgment",
    )
    hc = legal.process_legal_instrument(
        connection, hc_out["document_id"], now="2026-12-16T08:11:00+00:00"
    )
    hc_judgment = hc.get("judgment") or {}
    hc_sig = hc.get("significance") or {}
    checks.check(
        "judgment_field",
        "hc_court",
        hc_judgment.get("court") == "High Court of Delhi",
        f"court={hc_judgment.get('court')}",
    )
    checks.check(
        "judgment_field",
        "hc_jurisdiction",
        hc_judgment.get("jurisdiction") == "IN-DELHI"
        and hc.get("instrument_type") == "judgment"
        and hc_judgment.get("case_type") == "writ",
        f"jurisdiction={hc_judgment.get('jurisdiction')} case_type={hc_judgment.get('case_type')}",
    )
    checks.check(
        "judgment_field",
        "hc_does_not_bind_nationwide",
        hc_sig.get("authority") == "high_court"
        and hc_sig.get("binding_scope") == "state_or_union_territory"
        and hc_sig.get("binds_nationwide") is False
        and hc_sig.get("bench_strength") == 1,
        f"significance={ {k: hc_sig.get(k) for k in ('authority', 'binding_scope', 'binds_nationwide', 'bench_strength')} }",
    )
    hc_alerts = hc.get("alerts") or []
    checks.check(
        "alert",
        "hc_priority_normal",
        len(hc_alerts) == 1
        and hc_alerts[0].get("priority") == "Normal"
        and hc_alerts[0].get("kind") == "new"
        and hc_alerts[0].get("watchlist_id") == wl_judgments["watchlist_id"],
        f"alerts={[(a.get('priority'), a.get('kind')) for a in hc_alerts]}",
    )
    hc_brief = hc.get("brief") or {}
    checks.check(
        "brief_label",
        "hc_brief_scope_wording",
        "does not bind all India" in _field_text(hc_brief, "jurisdiction_and_limits")
        and "state_or_union_territory" in _field_text(hc_brief, "jurisdiction_and_limits"),
        _field_text(hc_brief, "jurisdiction_and_limits")[:200],
    )

    # ------------------------------------------------------------------
    # Scenario 4: an appeal does not by itself stay a judgment
    # ------------------------------------------------------------------
    checks.start("appeal_and_stay")
    legal.record_treatment(
        connection,
        sci["instrument_id"],
        treatment="appealed",
        status="VERIFIED",
        authority_citation="(2027) 1 SCC 3",
        note="SLP filed and pending",
        now="2026-12-16T11:00:00+00:00",
    )
    sci_judgment_now = legal.get_judgment_extraction(connection, sci["instrument_id"]) or {}
    sig_appealed = legal.assess_precedential_significance(
        sci_judgment_now,
        treatments=legal.list_treatments(connection, sci["instrument_id"]),
    )
    checks.check(
        "judgment_field",
        "appeal_pending_not_final",
        sig_appealed.get("appeal_pending") is True
        and sig_appealed.get("is_final") is False
        and sig_appealed.get("stayed") is False
        and sig_appealed.get("appeal_does_not_stay") is True,
        f"sig={ {k: sig_appealed.get(k) for k in ('appeal_pending', 'is_final', 'stayed', 'appeal_does_not_stay')} }",
    )
    legal.record_treatment(
        connection,
        sci["instrument_id"],
        treatment="stayed",
        status="UNVERIFIED",
        authority_citation="(2027) 1 SCC 9",
        note="unverified stay claim",
        now="2026-12-16T11:05:00+00:00",
    )
    sig_unverified_stay = legal.assess_precedential_significance(
        sci_judgment_now,
        treatments=legal.list_treatments(connection, sci["instrument_id"]),
    )
    checks.check(
        "judgment_field",
        "unverified_stay_not_counted",
        sig_unverified_stay.get("stayed") is False
        and sig_unverified_stay.get("appeal_pending") is True,
        f"stayed={sig_unverified_stay.get('stayed')}",
    )
    appeal_brief = legal_brief.build_legal_brief(
        connection,
        sci["instrument_id"],
        event_id="",
        now="2026-12-16T11:10:00+00:00",
    )
    checks.check(
        "brief_schema",
        "appeal_brief_created",
        appeal_brief.get("created") is True
        and legal_brief.validate_legal_brief_fields(appeal_brief.get("fields") or []) == [],
        f"brief_id={appeal_brief.get('brief_id')}",
    )
    checks.check(
        "brief_label",
        "appeal_brief_wording",
        "An appeal or review is pending; an appeal does not by itself stay a judgment."
        in _field_text(appeal_brief, "jurisdiction_and_limits")
        and "A verified appeal or review is pending."
        in _field_text(appeal_brief, "pending_and_unresolved")
        and "No pending appeal" not in _field_text(appeal_brief, "pending_and_unresolved"),
        _field_text(appeal_brief, "pending_and_unresolved")[:200],
    )
    legal.record_treatment(
        connection,
        sci["instrument_id"],
        treatment="stayed",
        status="VERIFIED",
        authority_citation="(2027) 1 SCC 11",
        note="stay ordered by verified order",
        now="2026-12-16T11:20:00+00:00",
    )
    sig_stayed = legal.assess_precedential_significance(
        sci_judgment_now,
        treatments=legal.list_treatments(connection, sci["instrument_id"]),
    )
    checks.check(
        "judgment_field",
        "verified_stay_counted",
        sig_stayed.get("stayed") is True and sig_stayed.get("appeal_pending") is True,
        f"stayed={sig_stayed.get('stayed')}",
    )
    stay_brief = legal_brief.build_legal_brief(
        connection,
        sci["instrument_id"],
        event_id="treat-stay-verified",
        now="2026-12-16T11:21:00+00:00",
    )
    checks.check(
        "brief_label",
        "stay_brief_wording",
        "A verified stay is recorded for this judgment."
        in _field_text(stay_brief, "pending_and_unresolved")
        and "An appeal or review is pending; an appeal does not by itself stay a judgment."
        in _field_text(stay_brief, "jurisdiction_and_limits"),
        _field_text(stay_brief, "pending_and_unresolved")[:200],
    )

    # ------------------------------------------------------------------
    # Scenario 5: reference to a larger Bench is not a final ruling
    # ------------------------------------------------------------------
    checks.start("larger_bench_reference")
    lb_out = _ingest(
        connection,
        raw_root,
        fetcher,
        source_id="supreme_court_india",
        url=LARGER_BENCH_URL,
        body=LARGER_BENCH_TEXT,
        now="2026-12-16T08:20:00+00:00",
        title="Union of India v Sample Reference",
        doc_type="judgment",
    )
    lb = legal.process_legal_instrument(
        connection, lb_out["document_id"], now="2026-12-16T08:21:00+00:00"
    )
    lb_judgment = lb.get("judgment") or {}
    lb_sig = lb.get("significance") or {}
    checks.check(
        "judgment_field",
        "lb_procedural_stage",
        lb_judgment.get("procedural_stage") == "referred_to_larger_bench"
        and lb_sig.get("referred_to_larger_bench") is True
        and lb_sig.get("is_final") is False
        and lb_sig.get("reference_to_larger_bench_is_not_final_ruling") is True,
        f"stage={lb_judgment.get('procedural_stage')} sig={ {k: lb_sig.get(k) for k in ('referred_to_larger_bench', 'is_final')} }",
    )
    lb_brief = lb.get("brief") or {}
    checks.check(
        "brief_label",
        "lb_brief_not_final_wording",
        "A reference to a larger Bench is not a final ruling on the referred issue."
        in _field_text(lb_brief, "jurisdiction_and_limits")
        and "not a final ruling" in _field_text(lb_brief, "pending_and_unresolved"),
        _field_text(lb_brief, "pending_and_unresolved")[:200],
    )
    checks.check(
        "alert",
        "lb_not_matched_by_watchlist",
        lb.get("alerts") == [],
        f"alerts={len(lb.get('alerts') or [])}",
    )

    # ------------------------------------------------------------------
    # Scenario 6: legislative change across two versions
    # ------------------------------------------------------------------
    checks.start("legislative_change")
    act_v1_out = _ingest(
        connection,
        raw_root,
        fetcher,
        source_id="egazette",
        url=ACT_URL,
        body=ACT_V1_TEXT,
        now="2026-12-16T09:00:00+00:00",
        title="The Sample Regulation Act, 2026",
        doc_type="statute",
    )
    act_v1 = legal.process_legal_instrument(
        connection, act_v1_out["document_id"], now="2026-12-16T09:01:00+00:00"
    )
    act_v1_inst = legal.get_instrument(connection, act_v1["instrument_id"]) or {}
    act_v1_dates = _date_map(act_v1.get("dates") or [])
    act_v1_events = [str(e.get("event_type")) for e in act_v1.get("events") or []]
    checks.check(
        "legal_state",
        "v1_classified_act",
        act_v1.get("instrument_type") == "act"
        and act_v1.get("verification_status") == "VERIFIED",
        f"type={act_v1.get('instrument_type')} verification={act_v1.get('verification_status')}",
    )
    checks.check(
        "legal_state",
        "v1_gazette_published_only",
        act_v1_inst.get("lifecycle_state") == "GAZETTE_PUBLISHED"
        and "FULLY_IN_FORCE" not in act_v1_events
        and "PARTIALLY_IN_FORCE" not in act_v1_events,
        f"state={act_v1_inst.get('lifecycle_state')} events={act_v1_events}",
    )
    checks.check(
        "legal_state",
        "v1_assent_and_gazette_dates",
        act_v1_dates.get(("assent", "")) == "2026-11-01"
        and act_v1_dates.get(("gazette_publication", "")) == "2026-11-05",
        f"dates={act_v1_dates}",
    )
    v1_version = act_v1.get("version") or {}
    checks.check(
        "legal_state",
        "v1_original_version",
        v1_version.get("version_number") == 1
        and v1_version.get("label") == "original"
        and v1_version.get("provision_count") == 3,
        f"version={v1_version.get('version_number')} label={v1_version.get('label')} provisions={v1_version.get('provision_count')}",
    )
    act_v1_alerts = act_v1.get("alerts") or []
    v1_alert_ids = {str(a.get("alert_id")) for a in act_v1_alerts}
    checks.check(
        "alert",
        "v1_alerts_normal_new",
        len(act_v1_alerts) == 2
        and all(
            a.get("priority") == "Normal"
            and a.get("kind") == "new"
            and a.get("watchlist_id") == wl_legislation["watchlist_id"]
            for a in act_v1_alerts
        ),
        f"alerts={[(a.get('priority'), a.get('kind')) for a in act_v1_alerts]}",
    )
    act_v1_brief = act_v1.get("brief") or {}
    checks.check(
        "brief_label",
        "v1_no_commencement_unresolved",
        "No commencement date is recorded from an official source"
        in _field_text(act_v1_brief, "status")
        and "not represented as fully in force" in _field_text(act_v1_brief, "status"),
        _field_text(act_v1_brief, "status")[:220],
    )

    act_v2_out = _ingest(
        connection,
        raw_root,
        fetcher,
        source_id="egazette",
        url=ACT_URL,
        body=ACT_V2_TEXT,
        now="2026-12-16T10:00:00+00:00",
        title="The Sample Regulation Act, 2026",
        doc_type="statute",
    )
    act_v2 = legal.process_legal_instrument(
        connection, act_v2_out["document_id"], now="2026-12-16T10:01:00+00:00"
    )
    act_v2_inst = legal.get_instrument(connection, act_v2["instrument_id"]) or {}
    v2_version = act_v2.get("version") or {}
    v2_diffs = act_v2.get("diffs") or []
    diffs_by_ref = {str(d.get("section_ref")): d for d in v2_diffs}
    checks.check(
        "legal_state",
        "v2_same_instrument",
        act_v2["instrument_id"] == act_v1["instrument_id"],
        f"v1={act_v1['instrument_id']} v2={act_v2['instrument_id']}",
    )
    checks.check(
        "legal_state",
        "v2_partially_in_force",
        act_v2_inst.get("lifecycle_state") == "PARTIALLY_IN_FORCE",
        f"state={act_v2_inst.get('lifecycle_state')}",
    )
    checks.check(
        "legal_state",
        "v2_second_version",
        v2_version.get("version_number") == 2 and v2_version.get("label") == "amendment",
        f"version={v2_version.get('version_number')} label={v2_version.get('label')}",
    )
    checks.check(
        "legal_state",
        "v2_section_diffs_exact",
        set(diffs_by_ref) == {"2", "3", "4"}
        and diffs_by_ref["2"].get("diff_class") == "definition_change"
        and "Sample Board" in str(diffs_by_ref["2"].get("old_text") or "")
        and "Sample Regulatory Board" in str(diffs_by_ref["2"].get("new_text") or "")
        and diffs_by_ref["3"].get("diff_class") == "omission"
        and "liable to a penalty" in str(diffs_by_ref["3"].get("old_text") or "")
        and not str(diffs_by_ref["3"].get("new_text") or "").strip()
        and diffs_by_ref["4"].get("diff_class") == "insertion"
        and not str(diffs_by_ref["4"].get("old_text") or "").strip()
        and "Appellate Authority" in str(diffs_by_ref["4"].get("new_text") or ""),
        f"diffs={[(r, d.get('diff_class')) for r, d in sorted(diffs_by_ref.items())]}",
    )
    v1_rows = {
        str(row[0]): str(row[1])
        for row in connection.execute(
            "SELECT section_ref, text FROM legal_provisions WHERE version_id = ?",
            (str(v1_version.get("version_id") or ""),),
        ).fetchall()
    }
    checks.check(
        "legal_state",
        "v1_text_preserved",
        "Sample Board" in v1_rows.get("2", "")
        and "Sample Regulatory Board" not in v1_rows.get("2", "")
        and "liable to a penalty" in v1_rows.get("3", ""),
        f"v1_sections={sorted(v1_rows)}",
    )
    act_v2_dates = _date_map(act_v2.get("dates") or [])
    act_v2_events = act_v2.get("events") or []
    checks.check(
        "legal_state",
        "v2_section_commencement_date",
        act_v2_dates.get(("section_commencement", "2")) == "2027-01-01",
        f"dates={act_v2_dates}",
    )
    commencement_events = [
        e
        for e in act_v2_events
        if e.get("event_type") in ("COMMENCEMENT_SPECIFIED", "PARTIALLY_IN_FORCE")
    ]
    checks.check(
        "legal_state",
        "v2_commencement_events_valid",
        len(commencement_events) == 2
        and all(
            e.get("section_ref") == "2"
            and int(e.get("transition_valid") or 0) == 1
            and e.get("event_date") == "2027-01-01"
            for e in commencement_events
        )
        and any(e.get("state_after") == "PARTIALLY_IN_FORCE" for e in commencement_events),
        f"events={[(e.get('event_type'), e.get('section_ref'), e.get('transition_valid'), e.get('state_after')) for e in commencement_events]}",
    )
    act_v2_alerts = act_v2.get("alerts") or []
    checks.check(
        "alert",
        "v2_alerts_critical_update",
        len(act_v2_alerts) == 2
        and all(
            a.get("priority") == "Critical"
            and a.get("kind") == "update"
            and str(a.get("update_of") or "") in v1_alert_ids
            and a.get("watchlist_id") == wl_legislation["watchlist_id"]
            for a in act_v2_alerts
        ),
        f"alerts={[(a.get('priority'), a.get('kind'), a.get('update_of')) for a in act_v2_alerts]}",
    )
    act_v2_brief = act_v2.get("brief") or {}
    v2_earlier_official = _field_segments(act_v2_brief, "earlier_position", "official_text")
    v2_exact_official = _field_segments(act_v2_brief, "exact_change", "official_text")
    checks.check(
        "brief_label",
        "v2_brief_quotes_old_and_new",
        any("Sample Board" in t for t in v2_earlier_official)
        and any("Sample Board" in t for t in v2_exact_official)
        and any("Sample Regulatory Board" in t for t in v2_exact_official)
        and any("liable to a penalty" in t for t in v2_exact_official)
        and any("Appellate Authority" in t for t in v2_exact_official),
        f"earlier={len(v2_earlier_official)} exact={len(v2_exact_official)}",
    )
    checks.check(
        "brief_schema",
        "v2_brief_valid",
        bool(act_v2_brief)
        and legal_brief.validate_legal_brief_fields(act_v2_brief.get("fields") or []) == [],
        f"brief_id={act_v2_brief.get('brief_id')}",
    )

    # ------------------------------------------------------------------
    # Scenario 7: an Act brought fully into force by a commencement date
    # ------------------------------------------------------------------
    checks.start("full_commencement")
    full_out = _ingest(
        connection,
        raw_root,
        fetcher,
        source_id="egazette",
        url=FULL_ACT_URL,
        body=FULL_ACT_TEXT,
        now="2026-12-16T09:30:00+00:00",
        title="The Complete Commencement Act, 2026",
        doc_type="statute",
    )
    full = legal.process_legal_instrument(
        connection, full_out["document_id"], now="2026-12-16T09:31:00+00:00"
    )
    full_inst = legal.get_instrument(connection, full["instrument_id"]) or {}
    full_dates = _date_map(full.get("dates") or [])
    full_events = full.get("events") or []
    checks.check(
        "legal_state",
        "full_fully_in_force",
        full_inst.get("lifecycle_state") == "FULLY_IN_FORCE"
        and full_dates.get(("commencement", "")) == "2027-04-01"
        and any(
            e.get("event_type") == "FULLY_IN_FORCE"
            and int(e.get("transition_valid") or 0) == 1
            for e in full_events
        ),
        f"state={full_inst.get('lifecycle_state')} dates={full_dates}",
    )
    full_brief = full.get("brief") or {}
    checks.check(
        "brief_label",
        "full_brief_no_missing_commencement_warning",
        "No commencement date is recorded from an official source"
        not in _field_text(full_brief, "status"),
        _field_text(full_brief, "status")[:200],
    )

    # ------------------------------------------------------------------
    # Scenario 8: Bill progressing through both Houses
    # ------------------------------------------------------------------
    checks.start("bill_lifecycle")
    bill_v1_out = _ingest(
        connection,
        raw_root,
        fetcher,
        source_id="sansad",
        url=BILL_URL,
        body=BILL_V1_TEXT,
        now="2026-12-16T09:40:00+00:00",
        title="The Sample Governance Bill, 2026",
        doc_type="bill",
    )
    bill_v1 = legal.process_legal_instrument(
        connection, bill_v1_out["document_id"], now="2026-12-16T09:41:00+00:00"
    )
    bill_v1_inst = legal.get_instrument(connection, bill_v1["instrument_id"]) or {}
    bill_v1_events = bill_v1.get("events") or []
    bill_v1_alerts = bill_v1.get("alerts") or []
    bill_v1_alert_ids = {str(a.get("alert_id")) for a in bill_v1_alerts}
    checks.check(
        "legal_state",
        "bill_v1_introduced_and_passed_lok_sabha",
        bill_v1.get("instrument_type") == "bill"
        and bill_v1.get("verification_status") == "VERIFIED"
        and bill_v1_inst.get("lifecycle_state") == "HOUSE_PASSED"
        and any(e.get("event_type") == "BILL_INTRODUCED" for e in bill_v1_events)
        and any(
            e.get("event_type") == "HOUSE_PASSED"
            and str(e.get("house") or "").lower() == "lok sabha"
            and int(e.get("transition_valid") or 0) == 1
            for e in bill_v1_events
        ),
        f"state={bill_v1_inst.get('lifecycle_state')} events={[(e.get('event_type'), e.get('house'), e.get('transition_valid'), e.get('state_after')) for e in bill_v1_events]}",
    )
    checks.check(
        "alert",
        "bill_v1_alerts_informational_new",
        len(bill_v1_alerts) == 2
        and all(
            a.get("priority") == "Informational"
            and a.get("kind") == "new"
            and a.get("watchlist_id") == wl_governance["watchlist_id"]
            for a in bill_v1_alerts
        ),
        f"alerts={[(a.get('priority'), a.get('kind')) for a in bill_v1_alerts]}",
    )
    bill_v1_brief = bill_v1.get("brief") or {}
    checks.check(
        "brief_label",
        "bill_v1_not_law_wording",
        "A Bill is not law until it is passed by the required Houses"
        in _field_text(bill_v1_brief, "status"),
        _field_text(bill_v1_brief, "status")[:200],
    )

    bill_v2_out = _ingest(
        connection,
        raw_root,
        fetcher,
        source_id="sansad",
        url=BILL_URL,
        body=BILL_V2_TEXT,
        now="2026-12-16T10:40:00+00:00",
        title="The Sample Governance Bill, 2026",
        doc_type="bill",
    )
    bill_v2 = legal.process_legal_instrument(
        connection, bill_v2_out["document_id"], now="2026-12-16T10:41:00+00:00"
    )
    bill_v2_inst = legal.get_instrument(connection, bill_v2["instrument_id"]) or {}
    bill_v2_events = bill_v2.get("events") or []
    bill_v2_alerts = bill_v2.get("alerts") or []
    new_house_events = [
        e
        for e in bill_v2_events
        if e.get("event_type") == "HOUSE_PASSED"
        and str(e.get("house") or "").lower() == "rajya sabha"
    ]
    checks.check(
        "legal_state",
        "bill_v2_second_house_completes_required_houses",
        bill_v2.get("new_events") == 1
        and bill_v2_inst.get("lifecycle_state") == "REQUIRED_HOUSES_PASSED"
        and len(new_house_events) == 1
        and new_house_events[0].get("state_before") == "HOUSE_PASSED"
        and new_house_events[0].get("state_after") == "REQUIRED_HOUSES_PASSED"
        and int(new_house_events[0].get("transition_valid") or 0) == 1,
        f"new_events={bill_v2.get('new_events')} state={bill_v2_inst.get('lifecycle_state')} events={[(e.get('event_type'), e.get('house'), e.get('state_before'), e.get('state_after'), e.get('transition_valid')) for e in bill_v2_events]}",
    )
    checks.check(
        "alert",
        "bill_v2_alert_update_chained",
        len(bill_v2_alerts) == 1
        and bill_v2_alerts[0].get("kind") == "update"
        and bill_v2_alerts[0].get("priority") == "Informational"
        and str(bill_v2_alerts[0].get("update_of") or "") in bill_v1_alert_ids,
        f"alerts={[(a.get('priority'), a.get('kind'), a.get('update_of')) for a in bill_v2_alerts]}",
    )
    bill_v2_again = legal.process_legal_instrument(
        connection, bill_v2_out["document_id"], now="2026-12-16T10:45:00+00:00"
    )
    checks.check(
        "dedupe",
        "bill_reprocess_no_new_events_or_alerts",
        bill_v2_again.get("new_events") == 0
        and bill_v2_again.get("alerts") == []
        and bill_v2_again.get("brief") is None,
        f"new_events={bill_v2_again.get('new_events')} alerts={len(bill_v2_again.get('alerts') or [])}",
    )

    invalid_bill = legal.register_instrument(
        connection,
        instrument_type="bill",
        title="Invalid Transition Test Bill, 2026",
        jurisdiction="IN",
        verification_status="VERIFIED",
        now="2026-12-16T10:50:00+00:00",
    )
    first_pass = legal.record_lifecycle_event(
        connection,
        invalid_bill["instrument_id"],
        "HOUSE_PASSED",
        event_date="2026-12-10",
        house="Lok Sabha",
        now="2026-12-16T10:51:00+00:00",
    )
    duplicate_pass = legal.record_lifecycle_event(
        connection,
        invalid_bill["instrument_id"],
        "HOUSE_PASSED",
        event_date="2026-12-11",
        house="Lok Sabha",
        now="2026-12-16T10:52:00+00:00",
    )
    invalid_inst = legal.get_instrument(connection, invalid_bill["instrument_id"]) or {}
    checks.check(
        "legal_state",
        "duplicate_house_passage_rejected",
        int(first_pass.get("transition_valid") or 0) == 1
        and int(duplicate_pass.get("transition_valid") or 0) == 0
        and duplicate_pass.get("state_before") == "HOUSE_PASSED"
        and duplicate_pass.get("state_after") == "HOUSE_PASSED"
        and invalid_inst.get("lifecycle_state") == "HOUSE_PASSED",
        f"valid={duplicate_pass.get('transition_valid')} before={duplicate_pass.get('state_before')} after={duplicate_pass.get('state_after')} state={invalid_inst.get('lifecycle_state')}",
    )

    # ------------------------------------------------------------------
    # Scenario 9: unverified Tier B source stays honest
    # ------------------------------------------------------------------
    checks.start("unverified_tier_b")
    private_out = _ingest(
        connection,
        raw_root,
        fetcher,
        source_id="livelaw",
        url=PRIVATE_BILL_URL,
        body=PRIVATE_BILL_TEXT,
        now="2026-12-16T11:30:00+00:00",
        title="The Private Members Data Bill, 2026",
        doc_type="bill",
    )
    private = legal.process_legal_instrument(
        connection, private_out["document_id"], now="2026-12-16T11:31:00+00:00"
    )
    private_inst = legal.get_instrument(connection, private["instrument_id"]) or {}
    private_alerts = private.get("alerts") or []
    checks.check(
        "legal_state",
        "tier_b_unverified",
        private.get("verification_status") == "UNVERIFIED"
        and private_inst.get("lifecycle_state") == "BILL_INTRODUCED",
        f"verification={private.get('verification_status')} state={private_inst.get('lifecycle_state')}",
    )
    checks.check(
        "alert",
        "unverified_alert_informational",
        len(private_alerts) == 1
        and private_alerts[0].get("priority") == "Informational"
        and private_alerts[0].get("watchlist_id") == wl_private["watchlist_id"],
        f"alerts={[(a.get('priority'), a.get('watchlist_id')) for a in private_alerts]}",
    )
    private_brief = private.get("brief") or {}
    checks.check(
        "brief_label",
        "unverified_brief_says_unverified",
        "The instrument's verification status is UNVERIFIED; it awaits confirmation against a primary source."
        in _field_text(private_brief, "status")
        and "Instrument verification status: UNVERIFIED."
        in _field_text(private_brief, "verification_and_review"),
        _field_text(private_brief, "status")[:220],
    )

    # ------------------------------------------------------------------
    # Metrics, scenarios and evidence
    # ------------------------------------------------------------------
    totals: dict[str, list[int]] = {name: [0, 0] for name in THRESHOLDS}
    for entry in checks.entries:
        bucket = totals[_CATEGORY_METRIC[entry["category"]]]
        bucket[1] += 1
        if entry["passed"]:
            bucket[0] += 1
    metrics = {
        name: round(passed / total, 4) if total else 0.0
        for name, (passed, total) in totals.items()
    }
    failed_metrics = sorted(
        name for name, value in metrics.items() if value < THRESHOLDS[name]
    )
    failed_checks = [entry["check"] for entry in checks.entries if not entry["passed"]]
    scenarios = [
        {
            "id": scenario_id,
            "checks": sum(1 for e in checks.entries if e["scenario"] == scenario_id),
            "passed": not checks.scenario_failures.get(scenario_id),
            "failed_checks": sorted(checks.scenario_failures.get(scenario_id) or []),
        }
        for scenario_id in checks.scenario_order
    ]
    passed = not failed_metrics and not failed_checks and all(
        scenario["passed"] for scenario in scenarios
    )

    def _count(table: str) -> int:
        return int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])

    db_check = str(connection.execute("PRAGMA quick_check").fetchone()[0])
    result: dict[str, Any] = {
        "generated_at": DEFAULT_NOW,
        "evaluation": "legal_intelligence",
        "passed": passed,
        "failed_metrics": failed_metrics,
        "failed_checks": failed_checks,
        "metrics": metrics,
        "thresholds": THRESHOLDS,
        "checks": {entry["check"]: entry["passed"] for entry in checks.entries},
        "check_details": [
            {k: entry[k] for k in ("check", "scenario", "passed", "detail")}
            for entry in checks.entries
            if not entry["passed"]
        ],
        "scenarios": scenarios,
        "corpus": {
            "instruments": _count("legal_instruments"),
            "dates": _count("legal_dates"),
            "lifecycle_events": _count("legal_lifecycle_events"),
            "versions": _count("legal_instrument_versions"),
            "provisions": _count("legal_provisions"),
            "section_diffs": _count("section_diffs"),
            "judgment_extractions": _count("judgment_extractions"),
            "treatments": _count("precedent_treatments"),
            "watchlists": _count("watchlists"),
            "alerts": _count("legal_alerts"),
            "briefs": _count("legal_briefs"),
        },
        "alert_counts": watchlists.alert_counts(connection),
        "model_calls": 0,
        "network_calls": 0,
        "fetcher_calls": len(fetcher.calls),
        "db_quick_check": db_check,
    }
    if write_evidence is not None:
        path = Path(write_evidence)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    return result


def run_evaluation(*, write_evidence: str | Path | None = None) -> dict[str, Any]:
    """Run the deterministic legal-intelligence evaluation and return the evidence dict."""
    with tempfile.TemporaryDirectory(prefix="lexbrief-r4-eval-") as tmp:
        raw_root = Path(tmp) / "raw"
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        initialize_schema(connection)
        try:
            return _run(connection, raw_root, write_evidence)
        finally:
            connection.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Deterministic legal-intelligence evaluation (spec §8)"
    )
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", help="write the evidence JSON to this path")
    args = parser.parse_args(argv)
    result = run_evaluation(write_evidence=args.out)
    if args.json:
        print(json.dumps(result, sort_keys=True, ensure_ascii=False))
    else:
        print("[r4-eval] legal intelligence evaluation")
        for name, value in sorted(result["metrics"].items()):
            floor = result["thresholds"].get(name, 0.0)
            mark = "ok" if value >= floor else "FAIL"
            print(f"  {name:28s} {value:8.4f} (floor {floor}) {mark}")
        for scenario in result["scenarios"]:
            mark = "ok" if scenario["passed"] else "FAIL"
            print(
                f"  scenario {scenario['id']:24s} {scenario['checks']:3d} checks {mark}"
            )
        if result["failed_checks"]:
            print("  failed checks: " + ", ".join(result["failed_checks"]))
        print(f"  passed={result['passed']} failed_metrics={result['failed_metrics']}")
    return 0 if result["passed"] else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
