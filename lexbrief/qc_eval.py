"""R6 exit gate: deterministic, offline evaluation of QC, risk routing, review queue and incidents.

Runs the real modules against in-memory SQLite databases only: the five independent QC
gates, the hard-fail override of every numeric score (FR-040), risk classes and the human
review queue, the publishing precheck codes, versioned calibrated policies, the incident
process with append-only evidence and the forbidden agent actions (FR-043), and global,
per-channel and incident pause controls (FR-073). No model call and no network call is made.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

from lexbrief import incidents, qc
from lexbrief.content.items import ContentStore
from lexbrief.distribute import controls
from lexbrief.evidence.ledger import (
    CONTRADICTS,
    KIND_ALLEGATION,
    KIND_FACTUAL,
    KIND_LEGAL,
    STATUS_CONFLICTING,
    STATUS_UNVERIFIED,
    STATUS_VERIFIED,
    SUPPORTS,
    EvidenceLedger,
)
from lexbrief.storage.schema import initialize_schema
from lexbrief.studio import agents as agent_registry

DEFAULT_NOW = "2026-12-17T20:40:00+00:00"

THRESHOLDS: dict[str, float] = {
    "gate_independence_accuracy": 1.0,
    "hard_fail_override_accuracy": 1.0,
    "risk_routing_accuracy": 1.0,
    "review_queue_accuracy": 1.0,
    "publish_precheck_accuracy": 1.0,
    "policy_calibration_accuracy": 1.0,
    "incident_process_accuracy": 1.0,
    "evidence_preservation_accuracy": 1.0,
    "agent_guardrail_accuracy": 1.0,
    "pause_control_accuracy": 1.0,
}

_CATEGORY_METRIC: dict[str, str] = {
    "gates": "gate_independence_accuracy",
    "hard_fail": "hard_fail_override_accuracy",
    "risk": "risk_routing_accuracy",
    "queue": "review_queue_accuracy",
    "precheck": "publish_precheck_accuracy",
    "policy": "policy_calibration_accuracy",
    "incident": "incident_process_accuracy",
    "evidence": "evidence_preservation_accuracy",
    "agent": "agent_guardrail_accuracy",
    "pause": "pause_control_accuracy",
}

CLAIM_FACT = (
    "The Supreme Court held that motor accident compensation must reflect the victim's income."
)
CLAIM_LEGAL = (
    "Section 166 of the Motor Vehicles Act governs claims for compensation before a"
    " claims tribunal."
)
SOURCE_FACT = (
    CLAIM_FACT
    + " The court also held that an insurer cannot rely on a policy premium to cap the"
    " amount payable."
)
URL_FACT = "https://www.sci.gov.in/judgment-motor-compensation"
URL_LEGAL = "https://www.indiacode.nic.in/motor-vehicles-act-166"

DRAFT: dict[str, object] = {
    "headline": "Supreme Court explains motor accident compensation",
    "lead": CLAIM_FACT,
    "body": (
        "The ruling concerns claims decided by a motor accident claims tribunal under"
        " Section 166 of the Motor Vehicles Act. It says compensation should follow the"
        " injured person's income. The court also held that an insurer cannot rely on a"
        " policy premium to cap the amount payable."
    ),
    "why_it_matters": (
        "The decision changes how tribunals calculate compensation for accident victims."
    ),
    "key_points_json": [
        "Compensation must reflect the victim's income.",
        "Insurers cannot cap compensation by premium.",
    ],
    "caveats_json": ["The ruling concerns claims filed after the Act amendment."],
}

LONG_DRAFT: dict[str, object] = {
    "headline": "Supreme Court explains motor accident compensation",
    "lead": (
        "The Supreme Court held that motor accident compensation must reflect the victim's"
        " income and that tribunals should apply that principle to every pending claim."
    ),
    "body": (
        "The ruling concerns claims decided by a motor accident claims tribunal under"
        " Section 166 of the Motor Vehicles Act and it explains how compensation should be"
        " calculated in each case. It says compensation should follow the injured person's"
        " income and the court also held that an insurer cannot rely on a policy premium to"
        " cap the amount that is payable to the family."
    ),
    "why_it_matters": (
        "The decision changes how tribunals calculate compensation for accident victims"
        " because every pending claim must now follow the same income based approach"
        " across the country."
    ),
    "key_points_json": [
        "Compensation must reflect the victim's income and the tribunal should record the"
        " basis for the figure it adopts in the award it passes.",
        "An insurer cannot cap compensation by pointing to the policy premium because the"
        " Act sets the measure of compensation and the premium is not that measure.",
    ],
    "caveats_json": [
        "The ruling concerns claims filed after the Act amendment and it does not decide"
        " whether claims filed before that date will follow the older approach."
    ],
}


class _Checks:
    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []
        self.scenario = ""
        self.scenario_order: list[str] = []
        self.scenario_failures: dict[str, list[str]] = {}

    def start(self, scenario_id: str) -> None:
        self.scenario = scenario_id
        if scenario_id not in self.scenario_order:
            self.scenario_order.append(scenario_id)
            self.scenario_failures[scenario_id] = []

    def check(self, category: str, name: str, condition: Any, detail: str = "") -> bool:
        passed = bool(condition)
        full = f"{self.scenario}.{name}"
        self.entries.append(
            {
                "check": full,
                "scenario": self.scenario,
                "category": category,
                "passed": passed,
                "detail": str(detail)[:500],
            }
        )
        if not passed:
            self.scenario_failures.setdefault(self.scenario, []).append(full)
        return passed


def _new_connection() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    initialize_schema(connection)
    return connection


def _citation(
    ledger: EvidenceLedger,
    url: str,
    quote: str,
    source_text: str,
    *,
    source: str = "Supreme Court of India",
    domain: str = "sci.gov.in",
) -> str:
    result = ledger.add_citation(
        url, source=source, domain=domain, quote=quote, source_text=source_text
    )
    return str(result["citation_id"])


def _clean_item(
    conn: sqlite3.Connection,
    item_id: str = "ci_clean",
    *,
    title: str = "Motor accident compensation ruling explained",
    draft: dict[str, object] | None = None,
    contradiction: bool = False,
    extra_claims: list[dict[str, object]] | None = None,
) -> str:
    store = ContentStore(conn)
    store.create(kind="brief", domain="legal", title=title, item_id=item_id)
    fields = dict(DRAFT if draft is None else draft)
    store.add_version(item_id, author="owner", **fields)

    ledger = EvidenceLedger(conn)
    fact_cit = _citation(ledger, URL_FACT, CLAIM_FACT, SOURCE_FACT)
    legal_cit = _citation(
        ledger,
        URL_LEGAL,
        CLAIM_LEGAL,
        CLAIM_LEGAL + " A claims tribunal decides such claims.",
        source="India Code",
        domain="indiacode.nic.in",
    )
    fact_claim = ledger.add_claim(
        item_id=item_id, text=CLAIM_FACT, kind=KIND_FACTUAL, status=STATUS_VERIFIED
    )["claim_id"]
    legal_claim = ledger.add_claim(
        item_id=item_id, text=CLAIM_LEGAL, kind=KIND_LEGAL, status=STATUS_VERIFIED
    )["claim_id"]
    ledger.link(
        claim_id=fact_claim,
        citation_id=fact_cit,
        support=CONTRADICTS if contradiction else SUPPORTS,
        quote=CLAIM_FACT,
        method="exact-text-match",
    )
    ledger.link(
        claim_id=legal_claim,
        citation_id=legal_cit,
        support=SUPPORTS,
        quote=CLAIM_LEGAL,
        locator="para 9",
        method="exact-text-match",
    )
    for extra in extra_claims or []:
        ledger.add_claim(
            item_id=item_id,
            text=str(extra["text"]),
            kind=str(extra.get("kind") or KIND_FACTUAL),
            status=str(extra.get("status") or STATUS_UNVERIFIED),
        )
    conn.commit()
    return item_id


def _statuses(run: dict[str, Any]) -> dict[str, str]:
    return {gate["gate"]: gate["status"] for gate in run["gates"]}


def _run(connection: sqlite3.Connection, write_evidence: str | Path | None) -> dict[str, Any]:
    checks = _Checks()

    # ------------------------------------------------------------------
    # 1. Five independent gates, each stored separately (FR-039)
    # ------------------------------------------------------------------
    checks.start("gates")
    clean = _clean_item(connection, "ci_clean")
    run = qc.run_qc(connection, clean, at=DEFAULT_NOW)
    checks.check(
        "gates",
        "clean_draft_passes_all_five_gates",
        run["decision"] == "pass"
        and run["risk_class"] == "low"
        and run["hard_fail"] is False
        and run["autopilot_eligible"] is True
        and run["model_calls"] == 0
        and [gate["gate"] for gate in run["gates"]] == list(qc.GATES)
        and all(gate["status"] == "pass" and gate["checks_run"] >= 1 for gate in run["gates"]),
        f"decision={run['decision']} risk={run['risk_class']} gates={_statuses(run)}",
    )
    checks.check(
        "gates",
        "eight_independent_scores_all_stored",
        set(run["scores"]) == set(qc.SCORE_METRICS)
        and len(run["scores"]) == 8
        and all(entry["passed"] and entry["score"] == 1.0 for entry in run["scores"].values())
        and connection.execute("SELECT COUNT(*) FROM qc_gates").fetchone()[0] == 5
        and connection.execute("SELECT COUNT(*) FROM qc_scores").fetchone()[0] == 8,
        f"scores={len(run['scores'])}",
    )
    repeat = qc.run_qc(connection, clean, at=DEFAULT_NOW)
    checks.check(
        "gates",
        "unchanged_content_returns_the_stored_run",
        repeat["created"] is False
        and repeat["qc_run_id"] == run["qc_run_id"]
        and connection.execute("SELECT COUNT(*) FROM qc_runs").fetchone()[0] == 1,
        f"created={repeat['created']}",
    )
    placeholder_item = _clean_item(
        connection,
        "ci_placeholder",
        title="Placeholder draft",
        draft={**DRAFT, "body": str(DRAFT["body"]) + " TODO finish this paragraph."},
    )
    placeholder_run = qc.run_qc(connection, placeholder_item, at=DEFAULT_NOW)
    checks.check(
        "gates",
        "technical_failure_leaves_the_other_four_gates_passing",
        _statuses(placeholder_run)
        == {
            "factual": "pass",
            "citation": "pass",
            "editorial": "pass",
            "technical": "fail",
            "rights": "pass",
        }
        and placeholder_run["decision"] == "human_review"
        and placeholder_run["hard_fail"] is False,
        f"gates={_statuses(placeholder_run)} decision={placeholder_run['decision']}",
    )
    synthetic_run = qc.run_qc(
        connection, placeholder_item, risk_flags=["synthetic_media"], at=DEFAULT_NOW
    )
    rights = next(g for g in synthetic_run["gates"] if g["gate"] == "rights")
    checks.check(
        "gates",
        "rights_hard_failure_blocks_only_through_its_own_gate",
        _statuses(synthetic_run)["rights"] == "fail"
        and rights["hard_fail"] is True
        and synthetic_run["decision"] == "blocked"
        and synthetic_run["risk_class"] == "blocked",
        f"gates={_statuses(synthetic_run)} decision={synthetic_run['decision']}",
    )

    # ------------------------------------------------------------------
    # 2. FR-040: a hard failure overrides every numeric score
    # ------------------------------------------------------------------
    checks.start("hard_fail")
    contra = _clean_item(connection, "ci_contra", title="Contradicted citation", contradiction=True)
    qc.register_policy(
        connection,
        "qc-policy-lenient",
        {metric: 0.0 for metric in qc.SCORE_METRICS},
        calibration_samples=12,
        calibrated_against="12 reviewed samples; permissive evaluation policy",
    )
    contra_run = qc.run_qc(connection, contra, policy_version="qc-policy-lenient", at=DEFAULT_NOW)
    scores = contra_run["scores"]
    mean = sum(entry["score"] for entry in scores.values()) / 8
    citation_gate = next(g for g in contra_run["gates"] if g["gate"] == "citation")
    checks.check(
        "hard_fail",
        "every_score_passes_yet_the_hard_failure_blocks",
        all(entry["passed"] is True for entry in scores.values())
        and mean >= 0.75
        and contra_run["hard_fail"] is True
        and contra_run["decision"] == "blocked"
        and contra_run["risk_class"] == "blocked"
        and contra_run["autopilot_eligible"] is False
        and citation_gate["hard_fail"] is True
        and "citation_contradicts_claim"
        in {finding["code"] for finding in citation_gate["findings"]},
        f"mean={mean:.4f} decision={contra_run['decision']} gates={_statuses(contra_run)}",
    )
    refused = False
    refused_code = ""
    try:
        qc.require_publishable(connection, contra)
    except qc.QCPublishBlocked as exc:
        refused = True
        refused_code = exc.code
    checks.check(
        "hard_fail",
        "blocked_draft_is_refused_by_require_publishable",
        refused and refused_code == "qc_blocked",
        f"refused={refused} code={refused_code}",
    )

    # ------------------------------------------------------------------
    # 3. Risk routing (§10.2)
    # ------------------------------------------------------------------
    checks.start("risk")
    medium = _clean_item(
        connection,
        "ci_medium",
        title="Medium risk item",
        draft={
            **DRAFT,
            "caveats_json": ["Reports conflict on the exact amount awarded in the case."],
        },
        extra_claims=[
            {
                "text": "Reports dispute the exact amount awarded in the case.",
                "kind": KIND_FACTUAL,
                "status": STATUS_CONFLICTING,
            }
        ],
    )
    medium_run = qc.run_qc(connection, medium, at=DEFAULT_NOW)
    medium_entry = qc.review_decision(connection, medium_run["qc_run_id"]) or {}
    checks.check(
        "risk",
        "conflicting_claim_is_medium_and_goes_to_human_review",
        medium_run["risk_class"] == "medium"
        and medium_run["decision"] == "human_review"
        and medium_run["hard_fail"] is False
        and "claim:conflicting" in medium_run["risk_signals"]
        and medium_entry.get("priority") == 50
        and qc.publish_precheck(connection, medium)["code"] == "review_required"
        and qc.publish_precheck(connection, medium)["allowed"] is False,
        f"risk={medium_run['risk_class']} decision={medium_run['decision']}",
    )
    high = _clean_item(connection, "ci_high", title="High risk item")
    high_run = qc.run_qc(connection, high, risk_flags=["legal"], at=DEFAULT_NOW)
    high_entry = qc.review_decision(connection, high_run["qc_run_id"]) or {}
    checks.check(
        "risk",
        "risk_flag_is_high_queued_at_priority_80_and_refused",
        high_run["risk_class"] == "high"
        and high_run["decision"] == "human_review"
        and "risk_flag:legal" in high_run["risk_signals"]
        and high_entry.get("priority") == 80
        and qc.publish_precheck(connection, high)["allowed"] is False
        and qc.publish_precheck(connection, high)["code"] == "high_risk_review_required",
        f"risk={high_run['risk_class']} priority={high_entry.get('priority')}",
    )
    checks.check(
        "risk",
        "low_risk_clean_draft_is_autopilot_eligible",
        run["decision"] == "pass"
        and run["risk_class"] == "low"
        and qc.publish_precheck(connection, clean)["allowed"] is True
        and qc.publish_precheck(connection, clean)["code"] == "qc_pass",
        f"risk={run['risk_class']}",
    )

    # ------------------------------------------------------------------
    # 4. Human review queue
    # ------------------------------------------------------------------
    checks.start("queue")
    queue_id = str(high_entry.get("queue_id") or "")
    claimed = qc.claim_review(connection, queue_id, reviewer="owner", at=DEFAULT_NOW)
    checks.check(
        "queue",
        "waiting_entry_is_claimed_by_the_owner",
        claimed["status"] == "claimed" and claimed["claimed_by"] == "owner",
        f"status={claimed['status']}",
    )
    double_claim_refused = False
    try:
        qc.claim_review(connection, queue_id, reviewer="other", at=DEFAULT_NOW)
    except qc.QCError:
        double_claim_refused = True
    checks.check(
        "queue",
        "double_claim_is_refused",
        double_claim_refused,
        f"refused={double_claim_refused}",
    )
    approved = qc.resolve_review(
        connection, queue_id, "approved", actor="owner", note="facts checked", at=DEFAULT_NOW
    )
    precheck = qc.publish_precheck(connection, high)
    checks.check(
        "queue",
        "approved_review_lets_the_high_risk_draft_publish",
        approved["status"] == "approved"
        and precheck["allowed"] is True
        and precheck["code"] == "review_approved"
        and precheck["risk_class"] == "high",
        f"status={approved['status']} precheck={precheck['code']}",
    )
    reject_item = _clean_item(connection, "ci_reject", title="Rejected high risk item")
    reject_run = qc.run_qc(connection, reject_item, risk_flags=["breaking"], at=DEFAULT_NOW)
    reject_entry = qc.review_decision(connection, reject_run["qc_run_id"]) or {}
    note_required = False
    try:
        qc.resolve_review(
            connection, str(reject_entry.get("queue_id")), "rejected",
            actor="owner", note="  ", at=DEFAULT_NOW,
        )
    except qc.QCError:
        note_required = True
    rejected = qc.resolve_review(
        connection, str(reject_entry.get("queue_id")), "rejected", actor="owner",
        note="needs update stamp", at=DEFAULT_NOW,
    )
    reject_precheck = qc.publish_precheck(connection, reject_item)
    checks.check(
        "queue",
        "rejection_needs_a_note_and_keeps_the_draft_refused",
        note_required
        and rejected["status"] == "rejected"
        and reject_precheck["allowed"] is False
        and reject_precheck["code"] == "high_risk_review_required"
        and "rejected" in reject_precheck["reason"],
        f"note_required={note_required} status={rejected['status']} code={reject_precheck['code']}",
    )
    queue = qc.review_queue(connection, status="waiting")
    summary = qc.queue_summary(connection)
    checks.check(
        "queue",
        "queue_is_ordered_by_priority_and_summarised",
        # Still waiting at this point: ci_placeholder's synthetic-media run (blocked, 100),
        # ci_contra (blocked, 100), ci_medium (medium, 50) and ci_placeholder's first run
        # (soft technical failure, low, 30). Equal priority keeps insertion order.
        [entry["item_id"] for entry in queue]
        == ["ci_placeholder", "ci_contra", "ci_medium", "ci_placeholder"]
        and [entry["priority"] for entry in queue] == [100, 100, 50, 30]
        and summary["waiting_total"] == 4
        and summary["next"]["item_id"] == "ci_placeholder"
        and summary["next"]["priority"] == 100,
        f"waiting={[entry['item_id'] for entry in queue]}",
    )

    # ------------------------------------------------------------------
    # 5. Publishing precheck codes
    # ------------------------------------------------------------------
    checks.start("precheck")
    store = ContentStore(connection)
    unknown_code = qc.publish_precheck(connection, "ghost")["code"]
    store.create(kind="brief", title="Empty item", item_id="ci_empty")
    empty_code = qc.publish_precheck(connection, "ci_empty")["code"]
    store.add_version("ci_empty", author="owner", **DRAFT)
    no_qc = qc.publish_precheck(connection, "ci_empty")
    checks.check(
        "precheck",
        "missing_item_missing_content_and_missing_qc_have_distinct_codes",
        unknown_code == "unknown_item"
        and empty_code == "no_content"
        and no_qc["allowed"] is False
        and no_qc["code"] == "qc_required",
        f"unknown={unknown_code} empty={empty_code} no_qc={no_qc['code']}",
    )
    blocked_item = _clean_item(
        connection,
        "ci_blocked",
        title="Blocked draft",
        extra_claims=[
            {
                "text": "The officer took a bribe in the contract.",
                "kind": KIND_ALLEGATION,
                "status": STATUS_UNVERIFIED,
            }
        ],
    )
    blocked_run = qc.run_qc(connection, blocked_item, at=DEFAULT_NOW)
    checks.check(
        "precheck",
        "unverified_allegation_blocks_the_draft_and_the_precheck",
        blocked_run["decision"] == "blocked"
        and blocked_run["risk_class"] == "blocked"
        and qc.publish_precheck(connection, blocked_item)["code"] == "qc_blocked",
        f"decision={blocked_run['decision']}",
    )
    connection.execute(
        "UPDATE qc_runs SET decision = 'pass', requires_human_review = 0"
        " WHERE qc_run_id = ?",
        (high_run["qc_run_id"],),
    )
    connection.commit()
    defensive = qc.publish_precheck(connection, high)
    checks.check(
        "precheck",
        "high_risk_run_marked_pass_is_still_refused",
        defensive["allowed"] is False and defensive["code"] == "high_risk_review_required",
        f"code={defensive['code']}",
    )
    connection.execute(
        "UPDATE qc_runs SET decision = 'human_review', requires_human_review = 1,"
        " autopilot_eligible = 0 WHERE qc_run_id = ?",
        (high_run["qc_run_id"],),
    )
    connection.commit()

    # ------------------------------------------------------------------
    # 6. Versioned, calibrated policy
    # ------------------------------------------------------------------
    checks.start("policy")
    errors = 0
    for bad in (
        {"version": "p0", "thresholds": {}, "calibration_samples": 0, "calibrated_against": "x"},
        {"version": "p1", "thresholds": {}, "calibration_samples": 3, "calibrated_against": " "},
        {
            "version": "p2",
            "thresholds": {"not_a_metric": 0.5},
            "calibration_samples": 3,
            "calibrated_against": "x",
        },
        {
            "version": "p3",
            "thresholds": {"clarity": 1.5},
            "calibration_samples": 3,
            "calibrated_against": "x",
        },
    ):
        try:
            qc.register_policy(connection, **bad)
        except qc.QCError:
            errors += 1
    checks.check(
        "policy",
        "registration_requires_samples_basis_and_valid_thresholds",
        errors == 4,
        f"errors={errors}",
    )
    second = qc.register_policy(
        connection,
        "qc-policy-v2",
        {"clarity": 0.9},
        calibration_samples=20,
        calibrated_against="20 reviewed samples, batch 2026-12",
    )
    third = qc.register_policy(
        connection,
        "qc-policy-v3",
        {"originality": 0.95},
        calibration_samples=25,
        calibrated_against="25 reviewed samples, batch 2026-12-17",
    )
    active_rows = connection.execute(
        "SELECT version, active FROM qc_policies WHERE version LIKE 'qc-policy-v%'"
        " ORDER BY version"
    ).fetchall()
    checks.check(
        "policy",
        "registering_a_new_policy_deactivates_the_previous_one",
        second["active"] is True
        and third["active"] is True
        and qc.active_policy(connection)["version"] == "qc-policy-v3"
        and qc.active_policy(connection, version="qc-policy-v2")["thresholds"]["clarity"] == 0.9
        and [(row["version"], row["active"]) for row in active_rows]
        == [("qc-policy-v2", 0), ("qc-policy-v3", 1)],
        f"active_rows={[(r['version'], r['active']) for r in active_rows]}",
    )
    long_item = _clean_item(connection, "ci_long", title="Long form draft", draft=LONG_DRAFT)
    default_run = qc.run_qc(connection, long_item, policy_version="", at=DEFAULT_NOW)
    qc.register_policy(
        connection,
        "qc-policy-clarity-100",
        {"clarity": 1.0},
        calibration_samples=30,
        calibrated_against="30 reviewed long-form samples",
    )
    strict_run = qc.run_qc(connection, long_item, at=DEFAULT_NOW)
    checks.check(
        "policy",
        "calibrated_threshold_changes_the_route_for_the_same_content",
        # The active policy (qc-policy-v3) leaves clarity at its default 0.6 threshold, so a
        # 0.7 clarity still passes; once a clarity-1.0 policy is registered the same content
        # is routed to human review by a new run against the new policy version.
        default_run["policy_version"] == "qc-policy-v3"
        and default_run["scores"]["clarity"]["score"] == 0.7
        and default_run["scores"]["clarity"]["threshold"] == 0.6
        and default_run["scores"]["clarity"]["passed"] is True
        and strict_run["policy_version"] == "qc-policy-clarity-100"
        and strict_run["qc_run_id"] != default_run["qc_run_id"]
        and strict_run["scores"]["clarity"]["passed"] is False
        and strict_run["decision"] == "human_review"
        and "below threshold: clarity" in strict_run["reason"],
        f"default={default_run['decision']} strict={strict_run['decision']}",
    )

    # ------------------------------------------------------------------
    # 7. Incident process and append-only evidence
    # ------------------------------------------------------------------
    checks.start("incident")
    start_total = connection.execute("SELECT COUNT(*) FROM incident_cases").fetchone()[0]
    categories_ok = True
    for index, category in enumerate(incidents.CATEGORIES):
        case = incidents.create_case(
            connection,
            category=category,
            title=f"Evaluation case for {category}",
            at=f"2026-12-17T20:41:{index:02d}+00:00",
        )
        if case["severity"] != incidents.SEVERITY_BY_CATEGORY[category]:
            categories_ok = False
    summary = incidents.incident_summary(connection)
    checks.check(
        "incident",
        "ten_categories_are_accepted_with_their_default_severity",
        len(incidents.CATEGORIES) == 10
        and categories_ok
        and summary["total"] == start_total + 10
        and all(summary["by_category"][category] >= 1 for category in incidents.CATEGORIES),
        f"total={summary['total']} ok={categories_ok}",
    )
    bad_category = False
    try:
        incidents.create_case(connection, category="gossip", title="x", at=DEFAULT_NOW)
    except incidents.IncidentError:
        bad_category = True
    checks.check(
        "incident",
        "unknown_category_is_refused",
        bad_category,
        f"refused={bad_category}",
    )
    item_id = _clean_item(connection, "ci_incident", title="Published article")
    case = incidents.create_case(
        connection,
        category="copyright_claim",
        title="Photograph used without a licence",
        channel="youtube",
        item_id=item_id,
        at=DEFAULT_NOW,
    )
    incident_id = case["incident_id"]
    again = incidents.create_case(
        connection,
        category="copyright_claim",
        title="Photograph used without a licence",
        channel="youtube",
        item_id=item_id,
        at=DEFAULT_NOW,
    )
    preserved = incidents.preserve_item(connection, incident_id, item_id, at=DEFAULT_NOW)
    kinds = [entry["kind"] for entry in preserved]
    stored = incidents.get_case(connection, incident_id) or {}
    checks.check(
        "incident",
        "case_is_idempotent_and_preserves_item_versions_publications_and_timestamp",
        case["created"] is True
        and again["created"] is False
        and again["incident_id"] == incident_id
        and kinds.count("content") == 1
        and kinds.count("version") >= 1
        and kinds.count("timestamp") == 1
        and stored.get("preserved_evidence_count") == len(preserved),
        f"kinds={sorted(set(kinds))} count={stored.get('preserved_evidence_count')}",
    )
    incidents.notify_owner(connection, incident_id, method="panel", at=DEFAULT_NOW)
    dossier = incidents.prepare_dossier(connection, incident_id, actor="owner", at=DEFAULT_NOW)
    checks.check(
        "incident",
        "owner_is_notified_and_the_dossier_is_complete_and_preserved",
        dossier["schema"] == "lexbrief-incident-dossier-v1"
        and len(dossier["digest"]) == 64
        and dossier["case"]["incident_id"] == incident_id
        and dossier["item"]["item_id"] == item_id
        and len(dossier["versions"]) >= 1
        and isinstance(dossier.get("audit"), list),
        f"schema={dossier['schema']} evidence={len(dossier['evidence'])}",
    )
    dossier_stored = incidents.get_case(connection, incident_id) or {}
    checks.check(
        "incident",
        "dossier_is_stored_as_incident_evidence",
        any(
            entry["kind"] == "dossier" and entry["source_ref"] == dossier["digest"]
            for entry in dossier_stored.get("evidence", [])
        )
        and any(entry["action"] == "dossier_prepared" for entry in dossier_stored.get("actions", [])),
        f"digest={dossier['digest'][:12]}",
    )
    escalated = incidents.escalate(
        connection, incident_id, to="owner_and_counsel", note="takedown received", at=DEFAULT_NOW
    )
    routed = incidents.route_to_counsel(
        connection, incident_id, counsel="external_counsel", at=DEFAULT_NOW
    )
    decision = incidents.record_decision(
        connection, incident_id, decision="remove the image and publish a correction",
        at=DEFAULT_NOW,
    )
    resolved = incidents.resolve_case(
        connection, incident_id,
        resolution="Image removed; correction published in version 2.",
        decision="corrected", at=DEFAULT_NOW,
    )
    checks.check(
        "incident",
        "escalation_counsel_routing_decision_and_resolution_are_recorded",
        escalated["status"] == "escalated"
        and escalated["escalated_to"] == "owner_and_counsel"
        and bool(escalated["owner_notified_at"])
        and routed["status"] == "awaiting_owner"
        and decision["decision"].startswith("remove the image")
        and resolved["status"] == "resolved"
        and bool(resolved["resolved_at"])
        and "routed_to_counsel" in [a["action"] for a in routed["actions"]]
        and "resolved" in [a["action"] for a in resolved["actions"]],
        f"status={resolved['status']}",
    )

    # ------------------------------------------------------------------
    # 8. Evidence preservation is hashed, idempotent and append-only
    # ------------------------------------------------------------------
    checks.start("evidence")
    payload = {"text": "Original published body", "channel": "youtube"}
    first = incidents.preserve_evidence(
        connection, incident_id, kind="source_document", content=payload,
        label="source snapshot", source_ref="doc-1", at=DEFAULT_NOW,
    )
    repeat_evidence = incidents.preserve_evidence(
        connection, incident_id, kind="source_document", content=payload,
        label="source snapshot", source_ref="doc-1", at=DEFAULT_NOW,
    )
    checks.check(
        "evidence",
        "evidence_is_digested_and_idempotent",
        first["created"] is True
        and len(first["digest"]) == 64
        and repeat_evidence["created"] is False
        and repeat_evidence["evidence_id"] == first["evidence_id"],
        f"digest={first['digest'][:12]}",
    )
    blocked_update = False
    blocked_delete = False
    try:
        connection.execute(
            "UPDATE incident_evidence SET label = 'edited' WHERE evidence_id = ?",
            (first["evidence_id"],),
        )
    except sqlite3.IntegrityError:
        blocked_update = True
    connection.rollback()
    try:
        connection.execute(
            "DELETE FROM incident_evidence WHERE evidence_id = ?", (first["evidence_id"],)
        )
    except sqlite3.IntegrityError:
        blocked_delete = True
    connection.rollback()
    checks.check(
        "evidence",
        "database_refuses_to_rewrite_or_destroy_preserved_evidence",
        blocked_update and blocked_delete,
        f"update_blocked={blocked_update} delete_blocked={blocked_delete}",
    )

    # ------------------------------------------------------------------
    # 9. FR-043: forbidden agent actions for every agent
    # ------------------------------------------------------------------
    checks.start("agent")
    agent_registry.ensure_agents(connection)
    keys = [str(spec["key"]) for spec in agent_registry.AGENT_SPECS]
    forbidden_ok = True
    for key in keys:
        for action in incidents.FORBIDDEN_AGENT_ACTIONS:
            verdict = incidents.check_agent_action(connection, key, action)
            if verdict["allowed"] or verdict["code"] != "forbidden_agent_action":
                forbidden_ok = False
    checks.check(
        "agent",
        "every_agent_is_refused_every_forbidden_legal_action",
        forbidden_ok
        and len(keys) == 9
        and len(incidents.FORBIDDEN_AGENT_ACTIONS) >= 5,
        f"agents={len(keys)} forbidden={len(incidents.FORBIDDEN_AGENT_ACTIONS)}",
    )
    scope_ok = True
    for key in keys:
        for action in incidents.ACTION_SCOPES:
            verdict = incidents.check_agent_action(connection, key, action)
            if verdict["allowed"] or verdict["code"] != "out_of_scope":
                scope_ok = False
    checks.check(
        "agent",
        "no_agent_holds_an_incident_response_scope",
        scope_ok,
        f"ok={scope_ok}",
    )
    refused_action = False
    refused_code = ""
    try:
        incidents.require_agent_action(
            connection, "editor", "admit_liability", incident_id=incident_id
        )
    except incidents.ForbiddenActionError as exc:
        refused_action = True
        refused_code = exc.code
    trail = incidents.case_actions(connection, incident_id)
    refused_rows = [row for row in trail if row["action"] == "action_refused"]
    checks.check(
        "agent",
        "refused_agent_attempt_is_written_into_the_case_trail",
        refused_action
        and refused_code == "forbidden_agent_action"
        and len(refused_rows) == 1
        and refused_rows[0]["detail"].get("attempted_action") == "admit_liability"
        and refused_rows[0]["detail"].get("code") == "forbidden_agent_action",
        f"refused={refused_action} rows={len(refused_rows)}",
    )
    checks.check(
        "agent",
        "refusal_does_not_touch_preserved_evidence",
        connection.execute(
            "SELECT COUNT(*) FROM incident_evidence WHERE incident_id = ?", (incident_id,)
        ).fetchone()[0]
        == len(incidents.case_evidence(connection, incident_id))
        and len(incidents.case_evidence(connection, incident_id)) >= 1,
        f"evidence={len(incidents.case_evidence(connection, incident_id))}",
    )

    # ------------------------------------------------------------------
    # 10. FR-073: global pause, per-channel pause, incident pause
    # ------------------------------------------------------------------
    checks.start("pause")
    controls.pause(connection, actor="owner", reason="evaluation freeze", platform=controls.MASTER)
    global_blocked = (
        controls.is_paused(connection)
        and controls.check(connection, "youtube")["allowed"] is False
        and controls.check(connection, "linkedin")["allowed"] is False
    )
    controls.resume(connection, actor="owner", reason="freeze lifted", platform=controls.MASTER)
    checks.check(
        "pause",
        "global_pause_stops_every_channel_and_resumes",
        global_blocked and controls.check(connection, "youtube")["allowed"] is True,
        f"global_blocked={global_blocked}",
    )
    controls.pause(connection, actor="owner", reason="channel review", platform="youtube")
    per_channel = (
        controls.check(connection, "youtube")["allowed"] is False
        and controls.check(connection, "linkedin")["allowed"] is True
        and not controls.is_paused(connection)
    )
    controls.resume(connection, actor="owner", reason="channel clear", platform="youtube")
    checks.check(
        "pause",
        "per_channel_pause_stops_only_that_channel",
        per_channel,
        f"ok={per_channel}",
    )
    incident_paused = incidents.pause_affected(
        connection, incident_id, actor="owner", reason="takedown notice", at=DEFAULT_NOW
    )
    checks.check(
        "pause",
        "incident_pause_stops_only_the_affected_channel_and_locks_the_item",
        incident_paused["paused_platform"] == "youtube"
        and incident_paused["item_locked"] is True
        and incident_paused["master_pause_untouched"] is True
        and controls.check(connection, "youtube")["allowed"] is False
        and controls.check(connection, "linkedin")["allowed"] is True
        and not controls.is_paused(connection)
        and int(ContentStore(connection).require(item_id)["locked"]) == 1,
        f"paused={incident_paused['paused_platform']} locked={incident_paused['item_locked']}",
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
        "evaluation": "qc_risk_incidents",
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
            "qc_runs": _count("qc_runs"),
            "qc_gates": _count("qc_gates"),
            "qc_scores": _count("qc_scores"),
            "qc_policies": _count("qc_policies"),
            "review_queue": _count("review_queue"),
            "incident_cases": _count("incident_cases"),
            "incident_evidence": _count("incident_evidence"),
            "incident_actions": _count("incident_actions"),
        },
        "model_calls": 0,
        "network_calls": 0,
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
    """Run the deterministic QC/risk/incident evaluation and return the evidence dict."""
    connection = _new_connection()
    try:
        return _run(connection, write_evidence)
    finally:
        connection.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Deterministic QC, risk routing, review queue and incident evaluation (R6)"
    )
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", help="write the evidence JSON to this path")
    args = parser.parse_args(argv)
    result = run_evaluation(write_evidence=args.out)
    if args.json:
        print(json.dumps(result, sort_keys=True, ensure_ascii=False))
    else:
        print("[r6-eval] QC, risk routing, review queue and incidents")
        for name, value in sorted(result["metrics"].items()):
            floor = result["thresholds"].get(name, 0.0)
            mark = "ok" if value >= floor else "FAIL"
            print(f"  {name:34s} {value:8.4f} (floor {floor}) {mark}")
        for scenario in result["scenarios"]:
            mark = "ok" if scenario["passed"] else "FAIL"
            print(f"  scenario {scenario['id']:12s} {scenario['checks']:3d} checks {mark}")
        if result["failed_checks"]:
            print("  failed checks: " + ", ".join(result["failed_checks"]))
        print(f"  passed={result['passed']} failed_metrics={result['failed_metrics']}")
    return 0 if result["passed"] else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
