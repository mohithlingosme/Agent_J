"""R6: quality control gates, risk routing, human review queue and the publishing precheck.

All tests run against in-memory SQLite databases; nothing here calls a model or the network.
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from lexbrief import qc
from lexbrief.content.items import ContentStore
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

NOW = "2026-12-17T20:00:00+00:00"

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

#: The same draft as a hydrated content version (parsed list columns, no ``_json`` keys).
DRAFT_VERSION: dict[str, object] = {
    **{key: value for key, value in DRAFT.items() if not key.endswith("_json")},
    "key_points": list(DRAFT["key_points_json"]),
    "caveats": list(DRAFT["caveats_json"]),
}

#: A draft whose sentences average more than 25 words, so clarity scores 0.7 (not 1.0)
#: while every gate still passes. Used to show a calibrated threshold changing the route.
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


def _connection() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    initialize_schema(conn)
    return conn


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
        url,
        source=source,
        domain=domain,
        quote=quote,
        source_text=source_text,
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
    """One content item with a clean draft and two verified, cited claims."""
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
        claim_row = ledger.add_claim(
            item_id=item_id,
            text=str(extra["text"]),
            kind=str(extra.get("kind") or KIND_FACTUAL),
            status=str(extra.get("status") or STATUS_UNVERIFIED),
        )
        if extra.get("citation_id"):
            ledger.link(
                claim_id=str(claim_row["claim_id"]),
                citation_id=str(extra["citation_id"]),
                support=str(extra.get("support") or SUPPORTS),
                quote=str(extra.get("text")),
                locator=str(extra.get("locator") or ""),
                method="exact-text-match",
            )
    conn.commit()
    return item_id


# ---------------------------------------------------------------------------
# Clean draft: every gate passes, eight independent scores, low risk
# ---------------------------------------------------------------------------


def test_clean_draft_passes_all_five_gates_with_eight_independent_scores() -> None:
    conn = _connection()
    try:
        item_id = _clean_item(conn)
        run = qc.run_qc(conn, item_id, at=NOW)
        assert run["created"] is True
        assert run["decision"] == "pass"
        assert run["risk_class"] == "low"
        assert run["hard_fail"] is False
        assert run["requires_human_review"] is False
        assert run["autopilot_eligible"] is True
        assert run["model_calls"] == 0
        assert run["queue_id"] == ""
        assert run["review_status"] == ""

        gates = run["gates"]
        assert [gate["gate"] for gate in gates] == list(qc.GATES)
        assert len(gates) == 5
        for gate in gates:
            assert gate["status"] == "pass", gate
            assert gate["hard_fail"] is False
            assert gate["checks_run"] >= 1
            assert gate["findings"] == []

        scores = run["scores"]
        assert set(scores) == set(qc.SCORE_METRICS)
        assert len(scores) == 8
        for metric, entry in scores.items():
            assert entry["passed"] is True, metric
            assert entry["score"] == 1.0, metric
            assert entry["threshold"] == qc.DEFAULT_THRESHOLDS[metric]

        # Stored rows: five gate rows and eight score rows for this one run.
        assert conn.execute("SELECT COUNT(*) FROM qc_gates").fetchone()[0] == 5
        assert conn.execute("SELECT COUNT(*) FROM qc_scores").fetchone()[0] == 8
        assert qc.review_queue(conn) == []

        precheck = qc.publish_precheck(conn, item_id)
        assert precheck["allowed"] is True
        assert precheck["code"] == "qc_pass"
        assert precheck["risk_class"] == "low"
        assert precheck["autopilot_eligible"] is True
        assert qc.require_publishable(conn, item_id)["code"] == "qc_pass"

        actions = [
            row[0]
            for row in conn.execute(
                "SELECT action FROM audit_logs WHERE entity_id = ?", (item_id,)
            ).fetchall()
        ]
        assert "qc.run.completed" in actions
        assert "qc.review.queued" not in actions
    finally:
        conn.close()


def test_run_qc_is_idempotent_for_unchanged_content() -> None:
    conn = _connection()
    try:
        item_id = _clean_item(conn)
        first = qc.run_qc(conn, item_id, at=NOW)
        second = qc.run_qc(conn, item_id, at=NOW)
        assert first["created"] is True
        assert second["created"] is False
        assert second["qc_run_id"] == first["qc_run_id"]
        assert conn.execute("SELECT COUNT(*) FROM qc_runs").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM qc_gates").fetchone()[0] == 5
        assert conn.execute("SELECT COUNT(*) FROM qc_scores").fetchone()[0] == 8
    finally:
        conn.close()


def test_run_qc_rejects_unknown_item_and_unknown_flag() -> None:
    conn = _connection()
    try:
        with pytest.raises(qc.QCError):
            qc.run_qc(conn, "no_such_item", at=NOW)
        item_id = _clean_item(conn)
        with pytest.raises(qc.QCError):
            qc.run_qc(conn, item_id, risk_flags=["not_a_flag"], at=NOW)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# FR-039: five independent gates, each stored in its own row
# ---------------------------------------------------------------------------


def test_five_gates_are_independent_rows_and_one_failure_does_not_taint_the_others() -> None:
    conn = _connection()
    try:
        item_id = _clean_item(
            conn,
            draft={
                **DRAFT,
                "body": str(DRAFT["body"]) + " TODO finish this paragraph.",
            },
        )
        run = qc.run_qc(conn, item_id, at=NOW)
        statuses = {gate["gate"]: gate["status"] for gate in run["gates"]}
        assert statuses == {
            "factual": "pass",
            "citation": "pass",
            "editorial": "pass",
            "technical": "fail",
            "rights": "pass",
        }
        technical = next(g for g in run["gates"] if g["gate"] == "technical")
        assert [f["code"] for f in technical["findings"]] == ["placeholder_content"]
        assert technical["hard_fail"] is False
        # A soft technical failure needs a human, but does not block.
        assert run["decision"] == "human_review"
        assert run["risk_class"] == "low"
        assert run["hard_fail"] is False

        stored = conn.execute(
            "SELECT gate, status FROM qc_gates WHERE qc_run_id = ? ORDER BY gate",
            (run["qc_run_id"],),
        ).fetchall()
        assert len(stored) == 5
        assert {row["gate"]: row["status"] for row in stored} == statuses
    finally:
        conn.close()


def test_synthetic_media_flag_fails_only_the_rights_gate_and_blocks() -> None:
    conn = _connection()
    try:
        item_id = _clean_item(conn)
        run = qc.run_qc(conn, item_id, risk_flags=["synthetic_media"], at=NOW)
        statuses = {gate["gate"]: gate["status"] for gate in run["gates"]}
        assert statuses == {
            "factual": "pass",
            "citation": "pass",
            "editorial": "pass",
            "technical": "pass",
            "rights": "fail",
        }
        rights = next(g for g in run["gates"] if g["gate"] == "rights")
        assert rights["hard_fail"] is True
        codes = {f["code"] for f in rights["findings"]}
        assert "missing_synthetic_media_disclosure" in codes
        assert run["decision"] == "blocked"
        assert run["risk_class"] == "blocked"
        assert run["hard_fail"] is True
        assert qc.publish_precheck(conn, item_id)["code"] == "qc_blocked"
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# FR-040: a hard failure overrides every numeric score
# ---------------------------------------------------------------------------


def test_hard_fail_overrides_every_numeric_score_even_when_all_pass() -> None:
    conn = _connection()
    try:
        item_id = _clean_item(conn, contradiction=True)
        # A lenient calibrated policy: every threshold is 0.0, so every score "passes".
        qc.register_policy(
            conn,
            "qc-policy-lenient",
            {metric: 0.0 for metric in qc.SCORE_METRICS},
            calibration_samples=12,
            calibrated_against="12 reviewed samples; deliberately permissive test policy",
        )
        run = qc.run_qc(conn, item_id, policy_version="qc-policy-lenient", at=NOW)
        assert run["policy_version"] == "qc-policy-lenient"

        scores = run["scores"]
        assert len(scores) == 8
        assert all(entry["passed"] is True for entry in scores.values()), scores
        assert scores["factual_support"]["score"] == 1.0
        assert scores["citation_accuracy"]["score"] == 0.5
        assert scores["clarity"]["score"] == 1.0
        assert scores["originality"]["score"] == 1.0
        assert scores["brand_fit"]["score"] == 1.0
        assert scores["format_compliance"]["score"] == 1.0
        mean = sum(entry["score"] for entry in scores.values()) / 8
        assert mean == pytest.approx(0.8125)

        # Yet the contradicted citation is a hard failure and the draft is blocked.
        citation_gate = next(g for g in run["gates"] if g["gate"] == "citation")
        assert citation_gate["status"] == "fail"
        assert citation_gate["hard_fail"] is True
        codes = {f["code"] for f in citation_gate["findings"]}
        assert "citation_contradicts_claim" in codes
        assert run["hard_fail"] is True
        assert run["decision"] == "blocked"
        assert run["risk_class"] == "blocked"
        assert run["requires_human_review"] is True
        assert run["autopilot_eligible"] is False
        assert "hard failure present" in run["reason"]

        with pytest.raises(qc.QCPublishBlocked) as excinfo:
            qc.require_publishable(conn, item_id)
        assert excinfo.value.code == "qc_blocked"
        assert qc.publish_precheck(conn, item_id)["allowed"] is False
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# §10.2 risk routing and the review queue
# ---------------------------------------------------------------------------


def test_medium_risk_conflicting_claim_routes_to_human_review() -> None:
    conn = _connection()
    try:
        conflict_text = "Reports dispute the exact amount awarded in the case."
        item_id = _clean_item(
            conn,
            draft={
                **DRAFT,
                "caveats_json": [
                    "Reports conflict on the exact amount awarded in the case."
                ],
            },
            extra_claims=[
                {
                    "text": conflict_text,
                    "kind": KIND_FACTUAL,
                    "status": STATUS_CONFLICTING,
                }
            ],
        )
        run = qc.run_qc(conn, item_id, at=NOW)
        assert run["risk_class"] == "medium"
        assert run["decision"] == "human_review"
        assert run["hard_fail"] is False
        assert "claim:conflicting" in run["risk_signals"]
        assert run["autopilot_eligible"] is False
        factual = next(g for g in run["gates"] if g["gate"] == "factual")
        # The conflicting claim was surfaced in the caveats, so the factual gate passes it.
        assert not any(
            f["code"] == "conflicting_claim_not_surfaced" for f in factual["findings"]
        )

        entry = qc.review_decision(conn, run["qc_run_id"])
        assert entry is not None
        assert entry["status"] == "waiting"
        assert entry["risk_class"] == "medium"
        assert entry["priority"] == 50
        precheck = qc.publish_precheck(conn, item_id)
        assert precheck["allowed"] is False
        assert precheck["code"] == "review_required"
        assert precheck["queue_id"] == entry["queue_id"]
    finally:
        conn.close()


def test_conflicting_claim_not_surfaced_is_a_soft_factual_failure() -> None:
    conn = _connection()
    try:
        item_id = _clean_item(conn)
        ledger = EvidenceLedger(conn)
        ledger.add_claim(
            item_id=item_id,
            text="Reports dispute the exact amount awarded in the case.",
            kind=KIND_FACTUAL,
            status=STATUS_CONFLICTING,
        )
        conn.commit()
        run = qc.run_qc(conn, item_id, at=NOW)
        factual = next(g for g in run["gates"] if g["gate"] == "factual")
        codes = {f["code"] for f in factual["findings"]}
        assert "conflicting_claim_not_surfaced" in codes
        assert factual["hard_fail"] is False
        assert run["risk_class"] == "medium"
        assert run["decision"] == "human_review"
    finally:
        conn.close()


def test_high_risk_flag_routes_to_queue_and_needs_an_approved_review_to_publish() -> None:
    conn = _connection()
    try:
        item_id = _clean_item(conn)
        run = qc.run_qc(conn, item_id, risk_flags=["legal"], at=NOW)
        assert run["risk_class"] == "high"
        assert run["decision"] == "human_review"
        assert "risk_flag:legal" in run["risk_signals"]
        assert run["scores"]["risk"]["score"] == 0.3
        assert run["scores"]["risk"]["passed"] is False
        entry = qc.review_decision(conn, run["qc_run_id"])
        assert entry is not None and entry["priority"] == 80 and entry["status"] == "waiting"

        refused = qc.publish_precheck(conn, item_id)
        assert refused["allowed"] is False
        assert refused["code"] == "high_risk_review_required"
        with pytest.raises(qc.QCPublishBlocked) as excinfo:
            qc.require_publishable(conn, item_id)
        assert excinfo.value.code == "high_risk_review_required"

        claimed = qc.claim_review(conn, entry["queue_id"], reviewer="owner", at=NOW)
        assert claimed["status"] == "claimed"
        assert claimed["claimed_by"] == "owner"
        with pytest.raises(qc.QCError):
            qc.claim_review(conn, entry["queue_id"], reviewer="other", at=NOW)

        resolved = qc.resolve_review(
            conn, entry["queue_id"], "approved", actor="owner", note="facts checked", at=NOW
        )
        assert resolved["status"] == "approved"
        assert resolved["resolved_by"] == "owner"

        allowed = qc.publish_precheck(conn, item_id)
        assert allowed["allowed"] is True
        assert allowed["code"] == "review_approved"
        assert allowed["risk_class"] == "high"
        assert qc.require_publishable(conn, item_id)["code"] == "review_approved"

        with pytest.raises(qc.QCError):
            qc.resolve_review(conn, entry["queue_id"], "rejected", note="late", at=NOW)
    finally:
        conn.close()


def test_rejection_needs_a_note_and_keeps_the_draft_refused() -> None:
    conn = _connection()
    try:
        item_id = _clean_item(conn)
        run = qc.run_qc(conn, item_id, risk_flags=["breaking"], at=NOW)
        assert run["decision"] == "human_review"
        entry = qc.review_decision(conn, run["qc_run_id"])
        assert entry is not None
        with pytest.raises(qc.QCError):
            qc.resolve_review(conn, entry["queue_id"], "rejected", actor="owner", note="  ")
        with pytest.raises(qc.QCError):
            qc.resolve_review(conn, entry["queue_id"], "maybe", actor="owner", note="x")
        rejected = qc.resolve_review(
            conn, entry["queue_id"], "rejected", actor="owner", note="needs update stamp"
        )
        assert rejected["status"] == "rejected"
        assert rejected["resolution_note"] == "needs update stamp"
        precheck = qc.publish_precheck(conn, item_id)
        assert precheck["allowed"] is False
        assert precheck["code"] == "high_risk_review_required"
        assert "rejected" in precheck["reason"]
        audit_rows = [
            row[0]
            for row in conn.execute(
                "SELECT action FROM audit_logs WHERE entity_id = ?", (entry["queue_id"],)
            ).fetchall()
        ]
        assert "qc.review.resolved" in audit_rows
    finally:
        conn.close()


def test_queue_orders_by_priority_and_summary_names_the_next_item() -> None:
    conn = _connection()
    try:
        medium_item = _clean_item(
            conn,
            item_id="ci_medium",
            title="Medium risk item",
            extra_claims=[
                {
                    "text": "Reports dispute the exact amount awarded in the case.",
                    "kind": "uncertain",
                }
            ],
        )
        high_item = _clean_item(conn, item_id="ci_high", title="High risk item")
        medium_run = qc.run_qc(conn, medium_item, at=NOW)
        high_run = qc.run_qc(conn, high_item, risk_flags=["financial"], at=NOW)
        assert medium_run["decision"] == "human_review"
        assert high_run["decision"] == "human_review"

        queue = qc.review_queue(conn, status="waiting")
        assert [entry["item_id"] for entry in queue] == ["ci_high", "ci_medium"]
        summary = qc.queue_summary(conn)
        assert summary["waiting_total"] == 2
        assert summary["counts"]["waiting"] == 2
        assert summary["next"]["item_id"] == "ci_high"
    finally:
        conn.close()


def test_campaign_risk_flags_reach_the_qc_run() -> None:
    conn = _connection()
    try:
        item_id = _clean_item(conn)
        conn.execute(
            "INSERT INTO campaigns(campaign_id, title, pillar_slug, state, risk_flags_json,"
            " detail_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "cmp_r6",
                "Compensation campaign",
                "law-public-policy",
                "DRAFT",
                json.dumps(["legal"]),
                json.dumps({"content_refs": [{"item_id": item_id}]}),
                NOW,
                NOW,
            ),
        )
        conn.commit()
        run = qc.run_qc(conn, item_id, at=NOW)
        assert run["risk_class"] == "high"
        assert "risk_flag:legal" in run["risk_signals"]
        assert run["decision"] == "human_review"
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Versioned, calibrated policy
# ---------------------------------------------------------------------------


def test_policy_registration_requires_calibration_and_valid_thresholds() -> None:
    conn = _connection()
    try:
        with pytest.raises(qc.QCError):
            qc.register_policy(
                conn, "p-zero", {}, calibration_samples=0, calibrated_against="samples"
            )
        with pytest.raises(qc.QCError):
            qc.register_policy(
                conn, "p-basis", {}, calibration_samples=3, calibrated_against="   "
            )
        with pytest.raises(qc.QCError):
            qc.register_policy(
                conn, "p-key", {"not_a_metric": 0.5}, calibration_samples=3,
                calibrated_against="samples",
            )
        with pytest.raises(qc.QCError):
            qc.register_policy(
                conn, "p-range", {"clarity": 1.5}, calibration_samples=3,
                calibrated_against="samples",
            )
        with pytest.raises(qc.QCError):
            qc.register_policy(
                conn, "  ", {}, calibration_samples=3, calibrated_against="samples"
            )

        # With nothing registered the built-in defaults are reported, uncalibrated.
        default = qc.active_policy(conn)
        assert default["version"] == qc.DEFAULT_POLICY_VERSION
        assert default["active"] is False
        assert default["thresholds"] == qc.DEFAULT_THRESHOLDS

        first = qc.register_policy(
            conn,
            "qc-policy-v2",
            {"clarity": 0.9},
            calibration_samples=20,
            calibrated_against="20 reviewed samples, batch 2026-12",
        )
        assert first["active"] is True
        assert first["calibration_samples"] == 20
        assert first["thresholds"]["clarity"] == 0.9
        assert first["thresholds"]["factual_support"] == qc.DEFAULT_THRESHOLDS["factual_support"]

        third = qc.register_policy(
            conn,
            "qc-policy-v3",
            {"originality": 0.95},
            calibration_samples=25,
            calibrated_against="25 reviewed samples, batch 2026-12-17",
        )
        assert third["active"] is True
        assert qc.active_policy(conn)["version"] == "qc-policy-v3"
        assert qc.active_policy(conn, version="qc-policy-v2")["thresholds"]["clarity"] == 0.9
        rows = conn.execute(
            "SELECT version, active FROM qc_policies ORDER BY version"
        ).fetchall()
        assert [(row["version"], row["active"]) for row in rows] == [
            ("qc-policy-v2", 0),
            ("qc-policy-v3", 1),
        ]

        # Re-registering an existing version returns the stored policy unchanged.
        again = qc.register_policy(
            conn,
            "qc-policy-v2",
            {"clarity": 0.1},
            calibration_samples=1,
            calibrated_against="different",
        )
        assert again["thresholds"]["clarity"] == 0.9
        assert again["calibration_samples"] == 20

        with pytest.raises(qc.QCError):
            qc.active_policy(conn, version="qc-policy-nope")
    finally:
        conn.close()


def test_calibrated_threshold_changes_the_decision_for_the_same_content() -> None:
    conn = _connection()
    try:
        item_id = _clean_item(conn, draft=LONG_DRAFT)
        default_run = qc.run_qc(conn, item_id, at=NOW)
        assert default_run["decision"] == "pass", default_run["reason"]
        assert default_run["scores"]["clarity"]["score"] == 0.7
        assert default_run["scores"]["clarity"]["threshold"] == 0.6
        assert default_run["scores"]["clarity"]["passed"] is True
        assert default_run["policy_version"] == qc.DEFAULT_POLICY_VERSION

        qc.register_policy(
            conn,
            "qc-policy-clarity-100",
            {"clarity": 1.0},
            calibration_samples=30,
            calibrated_against="30 reviewed long-form samples",
        )
        strict_run = qc.run_qc(conn, item_id, at=NOW)
        assert strict_run["policy_version"] == "qc-policy-clarity-100"
        assert strict_run["qc_run_id"] != default_run["qc_run_id"]
        assert strict_run["scores"]["clarity"]["passed"] is False
        assert strict_run["scores"]["clarity"]["threshold"] == 1.0
        assert strict_run["decision"] == "human_review"
        assert "below threshold: clarity" in strict_run["reason"]
        assert strict_run["hard_fail"] is False
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Publishing precheck codes
# ---------------------------------------------------------------------------


def test_publish_precheck_reports_a_stable_code_for_every_state() -> None:
    conn = _connection()
    try:
        store = ContentStore(conn)
        assert qc.publish_precheck(conn, "ghost")["code"] == "unknown_item"

        store.create(kind="brief", title="Empty item", item_id="ci_empty")
        assert qc.publish_precheck(conn, "ci_empty")["code"] == "no_content"

        store.add_version("ci_empty", author="owner", **DRAFT)
        before = qc.publish_precheck(conn, "ci_empty")
        assert before["allowed"] is False
        assert before["code"] == "qc_required"
        with pytest.raises(qc.QCPublishBlocked) as excinfo:
            qc.require_publishable(conn, "ci_empty")
        assert excinfo.value.code == "qc_required"

        item_id = _clean_item(conn)
        qc.run_qc(conn, item_id, at=NOW)
        assert qc.publish_precheck(conn, item_id)["code"] == "qc_pass"

        # Defensive: even if a buggy writer marked a high-risk run "pass", the precheck
        # refuses to let a high-risk draft bypass human review.
        high_item = _clean_item(conn, item_id="ci_high_defensive", title="Another item")
        high_run = qc.run_qc(conn, high_item, risk_flags=["legal"], at=NOW)
        assert high_run["decision"] == "human_review"
        conn.execute(
            "UPDATE qc_runs SET decision = 'pass', requires_human_review = 0"
            " WHERE qc_run_id = ?",
            (high_run["qc_run_id"],),
        )
        conn.commit()
        defensive = qc.publish_precheck(conn, high_item)
        assert defensive["allowed"] is False
        assert defensive["code"] == "high_risk_review_required"
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Direct gate units
# ---------------------------------------------------------------------------


def test_factual_gate_requires_a_primary_source_for_a_legal_proposition() -> None:
    claim = {"claim_id": "c1", "kind": KIND_LEGAL, "status": STATUS_VERIFIED}
    link = {"citation_id": "cit1", "support": SUPPORTS, "locator": "para 4"}
    citations = {
        "cit1": {
            "citation_id": "cit1",
            "source": "Legal Commentary Blog",
            "verification_status": "verified",
            "quote": "some quote",
        }
    }
    gate = qc.gate_factual(DRAFT, [claim], {"c1": [link]}, citations)
    codes = {f["code"]: f["hard"] for f in gate["findings"]}
    assert codes.get("primary_source_required") is True
    assert gate["status"] == "fail"

    citations["cit1"]["source"] = "Supreme Court of India"
    clean = qc.gate_factual(DRAFT, [claim], {"c1": [link]}, citations)
    assert clean["status"] == "pass"

    no_locator = qc.gate_factual(
        DRAFT, [claim], {"c1": [{**link, "locator": ""}]}, citations
    )
    assert "legal_proposition_without_locator" in {
        f["code"] for f in no_locator["findings"]
    }


def test_citation_gate_requires_a_supporting_link_a_verified_source_and_a_quote() -> None:
    claim = {"claim_id": "c1", "kind": KIND_FACTUAL, "status": STATUS_VERIFIED}
    citations = {
        "cit1": {
            "citation_id": "cit1",
            "verification_status": "verified",
            "quote": "",
        }
    }
    unlinked = qc.gate_citation([claim], {"c1": []}, citations)
    assert "claim_without_supporting_citation" in {
        f["code"] for f in unlinked["findings"]
    }
    no_quote = qc.gate_citation(
        [claim],
        {"c1": [{"citation_id": "cit1", "support": SUPPORTS, "quote": ""}]},
        citations,
    )
    assert "citation_quote_missing" in {f["code"] for f in no_quote["findings"]}
    assert no_quote["hard_fail"] is False

    citations["cit1"]["verification_status"] = "not_found"
    with_quote = qc.gate_citation(
        [claim],
        {"c1": [{"citation_id": "cit1", "support": SUPPORTS, "quote": "a quote"}]},
        citations,
    )
    detail = {f["code"]: f["hard"] for f in with_quote["findings"]}
    assert detail.get("citation_not_found") is True
    assert with_quote["hard_fail"] is True


def test_editorial_gate_flags_sensational_headline_certainty_and_unlabelled_analysis() -> None:
    version = {
        **DRAFT,
        "headline": "SHOCKING ruling proves everything!",
        "body": str(DRAFT["body"]) + " This proves the claim conclusively.",
    }
    claims = [
        {"claim_id": "c1", "kind": KIND_FACTUAL, "status": STATUS_UNVERIFIED},
        {"claim_id": "c2", "kind": "analysis", "status": STATUS_UNVERIFIED},
    ]
    gate = qc.gate_editorial(version, claims)
    codes = {f["code"] for f in gate["findings"]}
    assert "sensational_headline" in codes
    assert "unsupported_certainty" in codes
    assert "analysis_not_labelled" in codes
    assert gate["hard_fail"] is False

    clean = qc.gate_editorial(DRAFT, [])
    assert clean["status"] == "pass"


def test_technical_gate_enforces_format_limits_placeholders_and_website_slug() -> None:
    long_post = {
        **DRAFT_VERSION,
        "body": str(DRAFT_VERSION["body"]) + " " + "word " * 80,
    }
    gate = qc.gate_technical(long_post, {"slug": "slug"}, format="x_thread")
    assert "exceeds_format_limit" in {f["code"] for f in gate["findings"]}

    placeholder = {
        **DRAFT_VERSION,
        "body": str(DRAFT_VERSION["body"]) + " lorem ipsum dolor sit amet",
    }
    gate = qc.gate_technical(placeholder, {"slug": "slug"})
    assert "placeholder_content" in {f["code"] for f in gate["findings"]}

    bad_link = {
        **DRAFT_VERSION,
        "body": str(DRAFT_VERSION["body"]) + " See https://localhost for details.",
    }
    gate = qc.gate_technical(bad_link, {"slug": "slug"})
    assert "malformed_link" in {f["code"] for f in gate["findings"]}

    no_slug = qc.gate_technical(DRAFT_VERSION, {"slug": ""}, platform="website")
    assert "missing_slug" in {f["code"] for f in no_slug["findings"]}

    unknown = qc.gate_technical(DRAFT_VERSION, {"slug": "slug"}, format="hologram")
    assert "unknown_format" in {f["code"] for f in unknown["findings"]}

    clean = qc.gate_technical(DRAFT_VERSION, {"slug": "slug"}, format="linkedin_post")
    assert clean["status"] == "pass"


def test_rights_gate_blocks_unverified_allegations_and_personal_identifiers() -> None:
    allegation = {
        "claim_id": "c1",
        "kind": KIND_ALLEGATION,
        "status": STATUS_UNVERIFIED,
        "text": "The officer took a bribe.",
    }
    gate = qc.gate_rights(DRAFT, [allegation], [])
    detail = {f["code"]: f["hard"] for f in gate["findings"]}
    assert detail.get("unsupported_allegation") is True
    assert detail.get("allegation_not_framed") is True
    assert gate["hard_fail"] is True

    framed = {
        **DRAFT,
        "body": str(DRAFT["body"]) + " The complainant alleged that the officer took a bribe.",
    }
    gate = qc.gate_rights(framed, [allegation], [])
    assert "unsupported_allegation" in {f["code"] for f in gate["findings"]}
    assert "allegation_not_framed" not in {f["code"] for f in gate["findings"]}

    with_aadhaar = {
        **DRAFT,
        "body": str(DRAFT["body"]) + " The form lists 1234 5678 9012 as the number.",
    }
    gate = qc.gate_rights(with_aadhaar, [], [])
    identifiers = {f["code"]: f["hard"] for f in gate["findings"]}
    assert identifiers.get("personal_identifier_detected") is True

    financial = qc.gate_rights(DRAFT, [], ["financial"])
    assert "missing_financial_disclosure" in {f["code"] for f in financial["findings"]}
    disclosed = {
        **DRAFT,
        "body": str(DRAFT["body"]) + " This is not investment advice.",
    }
    assert qc.gate_rights(disclosed, [], ["financial"])["status"] == "pass"
