"""R5 exit gate: deterministic, offline evaluation of the expert and editorial engine (spec §5.3–§5.4, §6.6, §9).

Runs the real modules against in-memory SQLite databases only: profile seeding and
versioning, relevance-based specialist selection, structured §5.4 reports over the
Supreme Court motor-vehicle-compensation example from §5.3, parallel execution and its
determinism, an unresolved disagreement and an authority-precedence resolution, the EIC
structured brief, channel-native adaptations sharing one parent content item, and
abstention when there is no evidence. No model call and no network call is made.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

from lexbrief import eic, experts
from lexbrief.content.items import ContentStore
from lexbrief.storage.schema import initialize_schema
from lexbrief.studio import formats, scripts

DEFAULT_NOW = "2026-12-17T15:00:00+00:00"

THRESHOLDS: dict[str, float] = {
    "expert_profile_accuracy": 1.0,
    "expert_selection_accuracy": 1.0,
    "report_schema_compliance": 1.0,
    "evidence_grounding": 1.0,
    "parallel_execution_accuracy": 1.0,
    "conflict_accuracy": 1.0,
    "eic_brief_accuracy": 1.0,
    "adaptation_accuracy": 1.0,
    "idempotency_accuracy": 1.0,
}

_CATEGORY_METRIC: dict[str, str] = {
    "profile": "expert_profile_accuracy",
    "selection": "expert_selection_accuracy",
    "report": "report_schema_compliance",
    "grounding": "evidence_grounding",
    "parallel": "parallel_execution_accuracy",
    "conflict": "conflict_accuracy",
    "brief": "eic_brief_accuracy",
    "adaptation": "adaptation_accuracy",
    "idempotency": "idempotency_accuracy",
    "abstain": "eic_brief_accuracy",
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


def _motor_dossier() -> dict[str, Any]:
    """The §5.3 example: an SC motor-vehicle compensation judgment with three lenses."""
    return {
        "topic_id": "tp_sc_motor_comp",
        "title": "Supreme Court raises motor vehicle accident compensation",
        "summary": (
            "The Supreme Court of India held that motor vehicle accident compensation must"
            " reflect the victim's income and that insurers cannot cap statutory"
            " compensation by policy premium."
        ),
        "publisher": "Supreme Court of India",
        "pillar_slug": "law-public-policy",
        "jurisdiction": "IN",
        "dates": {"published_at": "2026-12-14", "event_date": "2026-12-14"},
        "gaps": [],
        "unresolved_questions": ["Whether future prospects apply to salaried victims"],
        "contradictions": [],
        "evidence": [
            {
                "evidence_id": "ev_sci_1",
                "statement": "The Supreme Court held that compensation under the Motor Vehicles Act must reflect the victim's income.",
                "quote": "The Supreme Court held that compensation under the Motor Vehicles Act must reflect the victim's income.",
                "claim_key": "compensation_reflects_income",
                "authority_tier": "A",
                "source_name": "Supreme Court of India",
                "document_id": "doc_sci",
                "passage_id": "psg_sci_1",
                "section_ref": "para 12",
                "url": "https://sci.example/motor-compensation",
            },
            {
                "evidence_id": "ev_sci_2",
                "statement": "Section 166 of the Motor Vehicles Act governs claims for compensation before a claims tribunal.",
                "quote": "Section 166 of the Motor Vehicles Act governs claims for compensation before a claims tribunal.",
                "claim_key": "statutory_basis",
                "authority_tier": "A",
                "source_name": "Supreme Court of India",
                "document_id": "doc_sci",
                "passage_id": "psg_sci_2",
                "section_ref": "para 9",
                "url": "https://sci.example/motor-compensation",
            },
            {
                "evidence_id": "ev_sci_3",
                "statement": "The insurer argued that the policy premium should cap the compensation payable.",
                "quote": "The insurer argued that the policy premium should cap the compensation payable.",
                "claim_key": "quantum_capped_by_premium",
                "authority_tier": "B",
                "source_name": "Supreme Court of India",
                "document_id": "doc_sci",
                "passage_id": "psg_sci_3",
                "section_ref": "para 15",
                "url": "https://sci.example/motor-compensation",
            },
            {
                "evidence_id": "ev_sci_4",
                "statement": "Electric vehicle battery safety norms for two-wheeler manufacturers were notified with the motor vehicle rules.",
                "quote": "Electric vehicle battery safety norms for two-wheeler manufacturers were notified with the motor vehicle rules.",
                "claim_key": "ev_battery_safety_norms",
                "authority_tier": "B",
                "source_name": "Ministry of Road Transport",
                "document_id": "doc_morth",
                "passage_id": "psg_morth_1",
                "section_ref": "rule 4",
                "url": "https://morth.example/ev-norms",
            },
        ],
    }


def _unresolved_dossier() -> dict[str, Any]:
    return {
        "topic_id": "tp_conflict_unresolved",
        "title": "Supreme Court motor vehicle compensation and income evidence",
        "summary": "Supreme Court of India judgment on motor vehicle compensation and the victim's income.",
        "pillar_slug": "law-public-policy",
        "gaps": [],
        "unresolved_questions": [],
        "contradictions": [],
        "evidence": [
            {
                "evidence_id": "ev_conflict_1",
                "statement": "The Supreme Court held that the future income of the victim determines motor vehicle compensation.",
                "quote": "The Supreme Court held that the future income of the victim determines motor vehicle compensation.",
                "claim_key": "income_basis",
                "authority_tier": "B",
                "source_name": "Supreme Court of India",
                "document_id": "doc_conflict",
                "domains": ["indian_law_regulation", "finance_economics"],
                "stances": {
                    "indian_law_regulation": "supports",
                    "finance_economics": "opposes",
                    "technology_automobiles": "neutral",
                },
            }
        ],
    }


def _resolved_dossier() -> dict[str, Any]:
    return {
        "topic_id": "tp_conflict_resolved",
        "title": "Supreme Court motor vehicle compensation and insurance premium",
        "summary": "Supreme Court of India on motor vehicle accident compensation and insurer liability.",
        "pillar_slug": "law-public-policy",
        "gaps": [],
        "unresolved_questions": [],
        "contradictions": [],
        "evidence": [
            {
                "evidence_id": "ev_res_a",
                "statement": "The Supreme Court held that compensation is governed by the Motor Vehicles Act.",
                "quote": "The Supreme Court held that compensation is governed by the Motor Vehicles Act.",
                "claim_key": "quantum_basis",
                "authority_tier": "A",
                "source_name": "Supreme Court of India",
                "document_id": "doc_res",
                "domains": ["indian_law_regulation"],
            },
            {
                "evidence_id": "ev_res_b",
                "statement": "The insurer argued that the premium caps the compensation payable in a motor vehicle accident claim.",
                "quote": "The insurer argued that the premium caps the compensation payable in a motor vehicle accident claim.",
                "claim_key": "quantum_basis",
                "authority_tier": "C",
                "source_name": "Insurer filing",
                "document_id": "doc_res",
                "domains": ["finance_economics"],
                "stances": {
                    "finance_economics": "opposes",
                    "indian_law_regulation": "neutral",
                    "technology_automobiles": "neutral",
                },
            },
        ],
    }


def _empty_dossier() -> dict[str, Any]:
    return {
        "topic_id": "tp_empty_evidence",
        "title": "Supreme Court motor vehicle compensation note",
        "summary": "",
        "pillar_slug": "law-public-policy",
        "gaps": ["no summary has been recorded"],
        "unresolved_questions": [],
        "contradictions": [],
        "evidence": [],
    }


def _run(connection: sqlite3.Connection, write_evidence: str | Path | None) -> dict[str, Any]:
    checks = _Checks()

    # ------------------------------------------------------------------
    # Scenario 1: profiles seeded, versioned, history kept, audited
    # ------------------------------------------------------------------
    checks.start("profiles")
    seeded = experts.seed_profiles(connection, now=DEFAULT_NOW)
    seeded_again = experts.seed_profiles(connection, now=DEFAULT_NOW)
    active = experts.list_profiles(connection)
    keys = [str(p["profile_key"]) for p in active]
    checks.check(
        "profile",
        "seven_domains_seeded",
        sorted(keys)
        == sorted(
            [
                "indian_law_regulation",
                "finance_economics",
                "accounting_audit_taxation",
                "business_management",
                "technology_automobiles",
                "ai_ml",
                "software_engineering",
            ]
        )
        and len(seeded["created"]) == 7
        and seeded_again["created"] == []
        and len(seeded_again["existing"]) == 7,
        f"created={len(seeded['created'])} again={len(seeded_again['created'])}",
    )
    required_fields = (
        "domain",
        "subdomains",
        "purpose",
        "scope",
        "system_instruction_version",
        "languages",
        "source_tier_priorities",
        "source_exclusions",
        "rights_conditions",
        "temporal_filter",
        "jurisdiction_filter",
        "collections",
        "tools",
        "permissions",
        "output_schema",
        "risk_class",
        "model_policy",
        "token_budget",
        "cost_budget_inr",
        "eval_corpus",
        "release_threshold",
        "reviewer_requirements",
        "failure_taxonomy",
    )
    complete = all(
        all(field in profile for field in required_fields)
        and isinstance(profile.get("output_schema"), dict)
        and "required" in (profile.get("output_schema") or {})
        and int(profile.get("token_budget", -1)) >= 0
        and float(profile.get("cost_budget_inr", -1)) >= 0.0
        for profile in active
    )
    checks.check("profile", "spec_6_6_fields_present", complete, f"profiles={len(active)}")
    updated = experts.save_profile_version(
        connection,
        "finance_economics",
        {"purpose": "Read stored financial evidence and state recorded figures only.", "risk_class": "high"},
        actor="owner",
        change_note="tighten scope to recorded figures",
        now="2026-12-17T15:01:00+00:00",
    )
    history = experts.profile_history(connection, "finance_economics")
    checks.check(
        "profile",
        "versioned_with_history",
        int(updated["version"]) == 2
        and updated["status"] == "active"
        and [int(h["version"]) for h in history] == [1, 2]
        and history[0]["status"] == "superseded"
        and history[1]["status"] == "active"
        and history[1]["risk_class"] == "high"
        and history[0]["risk_class"] == "medium"
        and history[1]["change_note"] == "tighten scope to recorded figures",
        f"versions={[(h['version'], h['status']) for h in history]}",
    )
    audit_rows = int(
        connection.execute(
            "SELECT COUNT(*) FROM audit_logs WHERE action = 'experts.profile_versioned'"
        ).fetchone()[0]
    )
    checks.check(
        "profile",
        "version_change_audited",
        audit_rows == 1,
        f"audit_rows={audit_rows}",
    )
    try:
        experts.save_profile_version(connection, "finance_economics", {"not_a_field": 1})
        refused_unknown = False
    except experts.ExpertError:
        refused_unknown = True
    checks.check("profile", "unknown_field_refused", refused_unknown, "")

    # ------------------------------------------------------------------
    # Scenario 2: selection by topic relevance, never every expert
    # ------------------------------------------------------------------
    checks.start("selection")
    dossier = _motor_dossier()
    picks = experts.select_experts(dossier, experts.list_profiles(connection))
    picked_keys = [str(p["profile_key"]) for p in picks]
    checks.check(
        "selection",
        "motor_compensation_picks_law_finance_automobiles",
        sorted(picked_keys)
        == ["finance_economics", "indian_law_regulation", "technology_automobiles"]
        and "ai_ml" not in picked_keys
        and "software_engineering" not in picked_keys
        and "accounting_audit_taxation" not in picked_keys
        and "business_management" not in picked_keys,
        f"picked={picked_keys}",
    )
    checks.check(
        "selection",
        "never_all_experts",
        len(picked_keys) < len(experts.list_profiles(connection))
        and 0 < len(picked_keys) <= 3,
        f"picked={len(picked_keys)} of {len(experts.list_profiles(connection))}",
    )
    unrelated = {"topic_id": "tp_quantum", "title": "Quantum error correction milestone", "summary": "A new qubit experiment.", "evidence": []}
    unrelated_picks = experts.select_experts(unrelated, experts.list_profiles(connection))
    checks.check(
        "selection",
        "unrelated_topic_selects_no_specialist",
        unrelated_picks == [],
        f"picked={[p['profile_key'] for p in unrelated_picks]}",
    )

    # ------------------------------------------------------------------
    # Scenario 3: structured §5.4 reports and evidence grounding
    # ------------------------------------------------------------------
    checks.start("reports")
    analysis = experts.run_expert_analysis(connection, dossier, now=DEFAULT_NOW)
    reports = analysis["reports"]
    envelope_fields_ok = all(
        all(field in report.get("envelope", {}) for field in experts.ENVELOPE_FIELDS)
        for report in reports
    )
    response_fields_ok = all(
        all(field in report.get("response", {}) for field in experts.RESPONSE_FIELDS)
        and experts.validate_agent_response(report["response"]) == report["response"]
        for report in reports
    )
    checks.check(
        "report",
        "envelope_and_response_fields_present",
        len(reports) == 3
        and envelope_fields_ok
        and response_fields_ok
        and all(report["status"] == "ok" for report in reports),
        f"reports={[(r['profile_key'], r['status'], len(r['findings'])) for r in reports]}",
    )
    try:
        experts.validate_agent_response("The judgment is important because ...")
        prose_refused = False
    except experts.ExpertError:
        prose_refused = True
    bad_envelope = dict(reports[0]["envelope"])
    bad_envelope.pop("output_schema")
    try:
        experts.validate_envelope(bad_envelope)
        envelope_refused = False
    except experts.ExpertError:
        envelope_refused = True
    checks.check(
        "report",
        "prose_and_incomplete_envelope_refused",
        prose_refused and envelope_refused,
        f"prose_refused={prose_refused} envelope_refused={envelope_refused}",
    )
    known_evidence = {item["evidence_id"] for item in dossier["evidence"]}
    grounded = True
    for report in reports:
        for finding in report["findings"]:
            ids = finding.get("evidence_ids") or []
            if not ids or not set(ids) <= known_evidence:
                grounded = False
            if not set(ids) <= set(report["evidence_refs"]):
                grounded = False
        if float(report["confidence"]) < 0 or float(report["confidence"]) > 1:
            grounded = False
        if report["usage"].get("model_calls") != 0:
            grounded = False
    grounded = grounded and all(r["response"]["evidence_refs"] for r in reports)
    checks.check(
        "grounding",
        "findings_cite_dossier_evidence_only",
        grounded,
        f"evidence_refs={[len(r['evidence_refs']) for r in reports]}",
    )
    stored_reports = experts.list_reports(connection, analysis["dossier_id"])
    checks.check(
        "report",
        "reports_persisted_and_readable",
        len(stored_reports) == 3
        and all(r["report_id"] and r["response"] and r["envelope"] for r in stored_reports)
        and experts.get_report(connection, reports[0]["report_id"]) is not None,
        f"stored={len(stored_reports)}",
    )

    # ------------------------------------------------------------------
    # Scenario 4: parallel execution, determinism and idempotent persistence
    # ------------------------------------------------------------------
    checks.start("parallel")
    execution = analysis["execution"]
    checks.check(
        "parallel",
        "three_experts_run_in_parallel",
        execution.get("mode") == "parallel"
        and int(execution.get("workers") or 0) == 3
        and int(execution.get("expert_count") or 0) == 3
        and int(execution.get("created_reports") or 0) == 3,
        f"execution={execution}",
    )
    other = _new_connection()
    try:
        # Seed at the same profile version the first connection now has (finance v2).
        experts.seed_profiles(other, now=DEFAULT_NOW)
        experts.save_profile_version(
            other,
            "finance_economics",
            {"purpose": "Read stored financial evidence and state recorded figures only.", "risk_class": "high"},
            actor="owner",
            change_note="tighten scope to recorded figures",
            now="2026-12-17T15:01:00+00:00",
        )
        other_analysis = experts.run_expert_analysis(other, dossier, now=DEFAULT_NOW, max_workers=3)
        sig_first = [
            (r["profile_key"], r["report_id"], json.dumps(r["response"], sort_keys=True))
            for r in reports
        ]
        sig_other = [
            (r["profile_key"], r["report_id"], json.dumps(r["response"], sort_keys=True))
            for r in other_analysis["reports"]
        ]
        checks.check(
            "parallel",
            "deterministic_across_runs",
            sig_first == sig_other,
            f"equal={sig_first == sig_other}",
        )
    finally:
        other.close()
    repeat = experts.run_expert_analysis(connection, dossier, now="2026-12-17T15:05:00+00:00")
    checks.check(
        "idempotency",
        "rerun_reuses_reports",
        int(repeat["execution"].get("created_reports") or 0) == 0
        and int(repeat["execution"].get("reused_reports") or 0) == 3
        and [r["report_id"] for r in repeat["reports"]] == [r["report_id"] for r in reports]
        and len(experts.list_reports(connection, analysis["dossier_id"])) == 3,
        f"execution={repeat['execution']}",
    )

    # ------------------------------------------------------------------
    # Scenario 5: disagreement represented, unresolved vs authority-resolved
    # ------------------------------------------------------------------
    checks.start("conflict")
    unresolved_run = experts.run_expert_analysis(
        connection, _unresolved_dossier(), now="2026-12-17T15:06:00+00:00"
    )
    unresolved_conflicts = unresolved_run["conflicts"]
    checks.check(
        "conflict",
        "equal_tier_disagreement_unresolved",
        len(unresolved_conflicts) == 1
        and unresolved_conflicts[0]["claim_key"] == "income_basis"
        and unresolved_conflicts[0]["status"] == "unresolved"
        and bool(unresolved_conflicts[0]["requires_more_evidence"])
        and unresolved_conflicts[0]["resolution"] == ""
        and unresolved_conflicts[0]["severity"] == "medium"
        and {p["profile_key"] for p in unresolved_conflicts[0]["positions"]}
        == {"indian_law_regulation", "finance_economics"},
        f"conflicts={[(c['claim_key'], c['status'], c['severity']) for c in unresolved_conflicts]}",
    )
    unresolved_report_ids = sorted(
        cid for r in unresolved_run["reports"] for cid in r["unresolved_conflicts"]
    )
    checks.check(
        "conflict",
        "unresolved_conflict_attached_to_reports",
        sorted(unresolved_report_ids)
        == sorted(
            [unresolved_conflicts[0]["conflict_id"]] * 2
        )
        and experts.list_conflicts(connection, unresolved_run["dossier_id"], status="unresolved"),
        f"attached={unresolved_report_ids}",
    )
    resolved_run = experts.run_expert_analysis(
        connection, _resolved_dossier(), now="2026-12-17T15:07:00+00:00"
    )
    resolved_conflicts = resolved_run["conflicts"]
    checks.check(
        "conflict",
        "higher_authority_tier_resolves_by_precedence",
        len(resolved_conflicts) == 1
        and resolved_conflicts[0]["claim_key"] == "quantum_basis"
        and resolved_conflicts[0]["status"] == "resolved"
        and not resolved_conflicts[0]["requires_more_evidence"]
        and resolved_conflicts[0]["resolved_by"] == "rule:authority_precedence"
        and "Tier A" in resolved_conflicts[0]["resolution"]
        and resolved_conflicts[0]["severity"] == "high",
        f"conflicts={[(c['claim_key'], c['status'], c['resolved_by']) for c in resolved_conflicts]}",
    )
    checks.check(
        "conflict",
        "resolved_conflict_not_flagged_unresolved",
        resolved_run["unresolved_conflicts"] == []
        and all(r["unresolved_conflicts"] == [] for r in resolved_run["reports"]),
        f"unresolved={resolved_run['unresolved_conflicts']}",
    )

    # ------------------------------------------------------------------
    # Scenario 6: EIC structured brief and parent content item
    # ------------------------------------------------------------------
    checks.start("brief")
    pipeline = eic.run_editorial_pipeline(
        connection,
        dossier,
        audience="in-house counsel and policy readers",
        angle="What the judgment changes for accident victims",
        thesis="The Supreme Court tied motor vehicle compensation to the victim's income.",
        desired_outcome="Readers understand the compensation basis and its limits.",
        now="2026-12-17T15:08:00+00:00",
    )
    brief = pipeline["brief"]
    claim_keys = [c["claim_key"] for c in brief["claims"]]
    claims_grounded = all(
        c["evidence_ids"]
        and set(c["evidence_ids"]) <= known_evidence
        and c["report_ids"]
        and c["claim_key"]
        for c in brief["claims"]
    )
    checks.check(
        "brief",
        "structured_fields_present",
        brief["brief_id"].startswith("ebrf_")
        and brief["audience"] == "in-house counsel and policy readers"
        and "expert report" in brief["audience_basis"]
        and brief["angle"] == "What the judgment changes for accident victims"
        and brief["thesis"] == "The Supreme Court tied motor vehicle compensation to the victim's income."
        and brief["desired_outcome"] == "Readers understand the compensation basis and its limits."
        and brief["pillar_slug"] == "law-public-policy"
        and len(brief["expert_report_ids"]) == 3
        and len(brief["evidence_refs"]) >= 4
        and brief["limitations"]
        and len(brief["platform_requirements"]) == 3
        and brief["model_calls"] == 0
        and brief["status"] == "draft",
        f"brief={brief['brief_id']} claims={len(claim_keys)} reports={len(brief['expert_report_ids'])}",
    )
    checks.check(
        "brief",
        "claims_carry_evidence_and_reports",
        claims_grounded
        and sorted(claim_keys)
        == ["compensation_reflects_income", "ev_battery_safety_norms", "quantum_capped_by_premium", "statutory_basis"]
        and all(c["status"] == "settled" for c in brief["claims"])
        and any("future prospects" in str(item) for item in brief["unresolved_issues"]),
        f"claims={[(c['claim_key'], c['status']) for c in brief['claims']]}",
    )
    store = ContentStore(connection)
    parent_item = store.get(brief["content_item_id"])
    parent_version = store.current_version(brief["content_item_id"]) or {}
    checks.check(
        "brief",
        "parent_content_item_versioned",
        parent_item is not None
        and parent_item["kind"] == "brief"
        and int(brief["content_version"]) == 1
        and int(parent_item["current_version"]) == 1
        and parent_version.get("headline") == brief["text"]["headline"]
        and parent_version.get("prompt_version") == "eic-v1"
        and parent_version.get("source_article_ids") == brief["evidence_refs"]
        and list(parent_version.get("caveats") or []) == list(brief["limitations"])[:20],
        f"item={brief['content_item_id']} kind={parent_item['kind'] if parent_item else None}",
    )
    repeat_brief = eic.synthesize_brief(
        connection,
        dossier,
        audience="in-house counsel and policy readers",
        angle="What the judgment changes for accident victims",
        thesis="The Supreme Court tied motor vehicle compensation to the victim's income.",
        desired_outcome="Readers understand the compensation basis and its limits.",
        now="2026-12-17T15:09:00+00:00",
    )
    checks.check(
        "idempotency",
        "same_inputs_same_brief_no_new_version",
        repeat_brief["brief_id"] == brief["brief_id"]
        and repeat_brief.get("created") is False
        and int(repeat_brief["content_version"]) == 1
        and len(store.versions(brief["content_item_id"])) == 1,
        f"same={repeat_brief['brief_id'] == brief['brief_id']} created={repeat_brief.get('created')}",
    )
    changed = _motor_dossier()
    changed["evidence"][0] = dict(changed["evidence"][0])
    changed["evidence"][0]["statement"] = (
        "The Supreme Court held that compensation under the Motor Vehicles Act must reflect the victim's income and future prospects."
    )
    changed["evidence"][0]["quote"] = changed["evidence"][0]["statement"]
    regenerated = eic.synthesize_brief(
        connection,
        changed,
        audience="in-house counsel and policy readers",
        angle="What the judgment changes for accident victims",
        thesis="The Supreme Court tied motor vehicle compensation to the victim's income.",
        desired_outcome="Readers understand the compensation basis and its limits.",
        now="2026-12-17T15:10:00+00:00",
    )
    parent_versions = store.versions(brief["content_item_id"])
    checks.check(
        "brief",
        "regeneration_supersedes_and_keeps_history",
        regenerated["brief_id"] != brief["brief_id"]
        and regenerated["supersedes"] == brief["brief_id"]
        and regenerated["content_item_id"] == brief["content_item_id"]
        and int(regenerated["content_version"]) == 2
        and [int(v["version"]) for v in parent_versions] == [1, 2]
        and parent_versions[0]["body"] == parent_version["body"]
        and parent_versions[1]["body"] != parent_versions[0]["body"],
        f"new={regenerated['brief_id']} supersedes={regenerated['supersedes']} versions={[v['version'] for v in parent_versions]}",
    )

    # ------------------------------------------------------------------
    # Scenario 7: channel-native adaptations from one parent
    # ------------------------------------------------------------------
    checks.start("adaptations")
    adaptations_result = pipeline["adaptations"] or {}
    adaptations = adaptations_result.get("adaptations") or []
    by_format = {str(a["format"]): a for a in adaptations}
    checks.check(
        "adaptation",
        "three_channel_drafts_from_one_parent",
        sorted(by_format) == ["linkedin_post", "website_article", "x_thread"]
        and all(
            a["parent_item_id"] == brief["content_item_id"]
            and int(a["parent_version"]) == int(brief["content_version"])
            and int(a["version_number"]) == 1
            for a in adaptations
        ),
        f"formats={sorted(by_format)}",
    )
    valid_payloads = True
    envelopes_ok = True
    parent_links_ok = True
    for fmt, adaptation in by_format.items():
        stored = eic.get_adaptation(connection, adaptation["adaptation_id"]) or {}
        payload = (stored.get("payload") or {}).get("payload")
        try:
            formats.validate_draft(fmt, payload)
        except formats.FormatError:
            valid_payloads = False
        derivative_id = str(adaptation["derivative_item_id"])
        derivative = store.get(derivative_id)
        derivative_version = store.current_version(derivative_id) or {}
        if derivative is None or derivative["kind"] != scripts.KIND_FOR_FORMAT[fmt]:
            parent_links_ok = False
            continue
        try:
            envelope = json.loads(str(derivative_version.get("what_happened") or "{}"))
        except ValueError:
            envelope = {}
        generated_from = envelope.get("generated_from") or {}
        if not (
            envelope.get("format") == fmt
            and generated_from.get("brief_item_id") == brief["content_item_id"]
            and int(generated_from.get("brief_version") or 0) == int(brief["content_version"])
            and generated_from.get("brief_brief_id") == brief["brief_id"]
            and derivative_version.get("prompt_version") == scripts.PROMPT_PREFIX + fmt
        ):
            envelopes_ok = False
        if int(stored.get("chars") or 0) != len(str(derivative_version.get("body") or "")):
            envelopes_ok = False
    checks.check(
        "adaptation",
        "drafts_validate_against_format_contracts",
        valid_payloads and len(adaptations) == 3,
        f"valid={valid_payloads}",
    )
    checks.check(
        "adaptation",
        "derivatives_link_to_parent_and_envelope",
        envelopes_ok and parent_links_ok,
        f"envelopes={envelopes_ok} links={parent_links_ok}",
    )
    checks.check(
        "adaptation",
        "adaptations_carry_evidence_refs",
        all(
            list((eic.get_adaptation(connection, a["adaptation_id"]) or {}).get("evidence_refs") or [])
            == list(brief["evidence_refs"])
            for a in adaptations
        )
        and len(eic.list_adaptations(connection, brief["brief_id"])) == 3,
        f"rows={len(eic.list_adaptations(connection, brief['brief_id']))}",
    )
    repeat_pipeline = eic.run_editorial_pipeline(
        connection,
        dossier,
        audience="in-house counsel and policy readers",
        angle="What the judgment changes for accident victims",
        thesis="The Supreme Court tied motor vehicle compensation to the victim's income.",
        desired_outcome="Readers understand the compensation basis and its limits.",
        now="2026-12-17T15:11:00+00:00",
    )
    repeat_adaptations = (repeat_pipeline["adaptations"] or {}).get("adaptations") or []
    checks.check(
        "idempotency",
        "unchanged_brief_adds_no_adaptation_version",
        repeat_pipeline["brief"]["brief_id"] == brief["brief_id"]
        and all(int(a["version_number"]) == 1 for a in repeat_adaptations)
        and len(store.versions(by_format["website_article"]["derivative_item_id"])) == 1,
        f"versions={[a['version_number'] for a in repeat_adaptations]}",
    )
    regenerated_adaptations = eic.generate_adaptations(
        connection,
        regenerated["brief_id"],
        formats_list=["website_article", "linkedin_post", "x_thread"],
        dossier=changed,
        now="2026-12-17T15:12:00+00:00",
    )["adaptations"]
    new_article = next(a for a in regenerated_adaptations if a["format"] == "website_article")
    checks.check(
        "adaptation",
        "regenerated_brief_appends_derivative_version",
        new_article["derivative_item_id"] == by_format["website_article"]["derivative_item_id"]
        and int(new_article["version_number"]) == 2
        and len(store.versions(new_article["derivative_item_id"])) == 2
        and len(eic.list_adaptations(connection, regenerated["brief_id"])) == 3,
        f"version={new_article['version_number']}",
    )
    try:
        eic.generate_adaptations(connection, brief["brief_id"], formats_list=["not_a_format"])
        bad_format_refused = False
    except eic.EicError:
        bad_format_refused = True
    checks.check("adaptation", "unknown_format_refused", bad_format_refused, "")

    # ------------------------------------------------------------------
    # Scenario 8: disagreement shows in the brief; no evidence abstains
    # ------------------------------------------------------------------
    checks.start("abstain")
    unresolved_brief = eic.synthesize_brief(
        connection, _unresolved_dossier(), now="2026-12-17T15:13:00+00:00"
    )
    unresolved_claim = next(
        (c for c in unresolved_brief["claims"] if c["claim_key"] == "income_basis"), {}
    )
    checks.check(
        "brief",
        "unresolved_disagreement_surfaces_in_brief",
        unresolved_brief["status"] == "needs_review"
        and unresolved_claim.get("status") == "disputed"
        and unresolved_brief["conflict_ids"]
        and any("income_basis" in issue for issue in unresolved_brief["unresolved_issues"])
        and any("income_basis" in item for item in unresolved_brief["limitations"]),
        f"status={unresolved_brief['status']} claim={unresolved_claim.get('status')}",
    )
    resolved_brief = eic.synthesize_brief(
        connection, _resolved_dossier(), now="2026-12-17T15:14:00+00:00"
    )
    resolved_claim = next(
        (c for c in resolved_brief["claims"] if c["claim_key"] == "quantum_basis"), {}
    )
    checks.check(
        "brief",
        "resolved_disagreement_recorded_as_settled_with_rule",
        resolved_brief["status"] == "draft"
        and resolved_claim.get("status") == "settled"
        and resolved_claim.get("resolved_by") == "rule:authority_precedence"
        and "Tier A" in str(resolved_claim.get("resolution") or "")
        and not resolved_brief["unresolved_issues"],
        f"status={resolved_brief['status']} claim={resolved_claim.get('status')}",
    )
    empty_pipeline = eic.run_editorial_pipeline(
        connection, _empty_dossier(), now="2026-12-17T15:15:00+00:00"
    )
    empty_reports = empty_pipeline["experts"]["reports"]
    checks.check(
        "abstain",
        "no_evidence_reports_insufficient",
        bool(empty_reports)
        and all(r["status"] == "insufficient_evidence" and r["findings"] == [] for r in empty_reports)
        and all(float(r["confidence"]) == 0.0 for r in empty_reports)
        and len(empty_pipeline["brief"]["claims"]) == 0
        and empty_pipeline["adaptations"] is None
        and bool(empty_pipeline["adaptations_refused"]),
        f"reports={[r['status'] for r in empty_reports]} refused={bool(empty_pipeline['adaptations_refused'])}",
    )
    scoped = experts.run_expert_analysis(
        connection,
        dossier,
        selected=["software_engineering"],
        now="2026-12-17T15:16:00+00:00",
    )
    scoped_report = scoped["reports"][0] if scoped["reports"] else {}
    checks.check(
        "abstain",
        "out_of_scope_expert_abstains",
        scoped_report.get("status") == "abstained"
        and scoped_report.get("findings") == []
        and float(scoped_report.get("confidence") or 0.0) == 0.0
        and "specialist" in str(scoped_report.get("next_step") or "").lower(),
        f"status={scoped_report.get('status')}",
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
        "evaluation": "expert_and_editorial",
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
            "profiles": _count("expert_profiles"),
            "profiles_active": len(experts.list_profiles(connection)),
            "reports": _count("expert_reports"),
            "conflicts": _count("expert_conflicts"),
            "briefs": _count("editorial_briefs"),
            "adaptations": _count("editorial_adaptations"),
            "content_items": _count("content_items"),
            "content_versions": _count("content_versions"),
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
    """Run the deterministic expert/editorial evaluation and return the evidence dict."""
    connection = _new_connection()
    try:
        return _run(connection, write_evidence)
    finally:
        connection.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Deterministic expert and editorial evaluation (spec §5.3–§5.4, §6.6, §9)"
    )
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", help="write the evidence JSON to this path")
    args = parser.parse_args(argv)
    result = run_evaluation(write_evidence=args.out)
    if args.json:
        print(json.dumps(result, sort_keys=True, ensure_ascii=False))
    else:
        print("[r5-eval] expert and editorial evaluation")
        for name, value in sorted(result["metrics"].items()):
            floor = result["thresholds"].get(name, 0.0)
            mark = "ok" if value >= floor else "FAIL"
            print(f"  {name:30s} {value:8.4f} (floor {floor}) {mark}")
        for scenario in result["scenarios"]:
            mark = "ok" if scenario["passed"] else "FAIL"
            print(f"  scenario {scenario['id']:14s} {scenario['checks']:3d} checks {mark}")
        if result["failed_checks"]:
            print("  failed checks: " + ", ".join(result["failed_checks"]))
        print(f"  passed={result['passed']} failed_metrics={result['failed_metrics']}")
    return 0 if result["passed"] else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
