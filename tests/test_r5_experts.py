"""R5: domain expert profiles, selection, §5.4 envelopes/responses, conflicts, parallel runs.

All tests use in-memory SQLite databases and make no model or network call.
"""

from __future__ import annotations

import sqlite3

import pytest

from lexbrief import experts
from lexbrief.experts import (
    ENVELOPE_FIELDS,
    RESPONSE_FIELDS,
    ExpertError,
    analyze_expert,
    build_job_envelope,
    detect_conflicts,
    dossier_from_retrieval,
    get_conflict,
    get_profile,
    get_report,
    list_conflicts,
    list_profiles,
    list_reports,
    profile_history,
    reconcile_conflicts,
    run_expert_analysis,
    save_profile_version,
    seed_profiles,
    select_experts,
    validate_agent_response,
    validate_envelope,
)
from lexbrief.storage.schema import initialize_schema


@pytest.fixture()
def conn() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    initialize_schema(connection)
    yield connection
    connection.close()


NOW = "2026-12-17T15:00:00+00:00"


def _motor_dossier() -> dict:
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


def _unresolved_dossier() -> dict:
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


def _resolved_dossier() -> dict:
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


def _empty_dossier() -> dict:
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


# ---------------------------------------------------------------------------
# Profiles: seeding, versioning, audit
# ---------------------------------------------------------------------------


def test_seed_profiles_creates_seven_domain_profiles_once(conn) -> None:
    first = seed_profiles(conn, now=NOW)
    assert len(first["created"]) == 7
    assert first["existing"] == []
    assert first["total"] == 7

    active = list_profiles(conn)
    assert len(active) == 7
    assert {p["profile_key"] for p in active} == {
        "indian_law_regulation",
        "finance_economics",
        "accounting_audit_taxation",
        "business_management",
        "technology_automobiles",
        "ai_ml",
        "software_engineering",
    }
    for profile in active:
        assert profile["version"] == 1
        assert profile["status"] == "active"
        assert profile["domain"]
        assert profile["purpose"]
        assert profile["scope"]
        assert profile["system_instruction_version"]
        assert profile["languages"]
        assert profile["source_tier_priorities"]
        assert profile["risk_class"] in ("low", "medium", "high")
        assert profile["reviewer_requirements"]
        assert profile["failure_taxonomy"]
        assert profile["output_schema"]

    again = seed_profiles(conn, now=NOW)
    assert again["created"] == []
    assert len(again["existing"]) == 7
    assert len(list_profiles(conn)) == 7
    seeded_audits = conn.execute(
        "SELECT COUNT(*) FROM audit_logs WHERE action = 'experts.profiles_seeded'"
    ).fetchone()[0]
    assert seeded_audits == 1


def test_profile_versioning_keeps_history_and_audits(conn) -> None:
    seed_profiles(conn, now=NOW)
    updated = save_profile_version(
        conn,
        "finance_economics",
        {"purpose": "Tightened scope to recorded figures", "risk_class": "high"},
        actor="owner",
        change_note="tighten scope to recorded figures",
        now="2026-12-17T15:01:00+00:00",
    )
    assert updated["version"] == 2
    assert updated["status"] == "active"
    assert updated["risk_class"] == "high"
    assert updated["change_note"] == "tighten scope to recorded figures"

    history = profile_history(conn, "finance_economics")
    assert [h["version"] for h in history] == [1, 2]
    assert [h["status"] for h in history] == ["superseded", "active"]
    assert history[0]["purpose"] != updated["purpose"]

    assert get_profile(conn, "finance_economics")["version"] == 2
    assert get_profile(conn, "finance_economics", version=1)["status"] == "superseded"
    assert len(list_profiles(conn)) == 7
    assert len(list_profiles(conn, include_superseded=True)) == 8

    audits = conn.execute(
        "SELECT detail_json FROM audit_logs WHERE action = 'experts.profile_versioned'"
    ).fetchall()
    assert len(audits) == 1

    with pytest.raises(ExpertError):
        save_profile_version(conn, "finance_economics", {"unknown_field": 1})
    with pytest.raises(ExpertError):
        save_profile_version(conn, "finance_economics", {"profile_key": "renamed"})
    with pytest.raises(ExpertError):
        save_profile_version(conn, "no_such_profile", {"purpose": "x"})
    with pytest.raises(ExpertError):
        save_profile_version(conn, "finance_economics", {"risk_class": "extreme"})
    # The refused calls left the active version at 2.
    assert get_profile(conn, "finance_economics")["version"] == 2


# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------


def test_selection_uses_topic_relevance_and_never_runs_every_expert(conn) -> None:
    seed_profiles(conn, now=NOW)
    profiles = list_profiles(conn)

    picks = select_experts(_motor_dossier(), profiles)
    assert {p["profile_key"] for p in picks} == {
        "finance_economics",
        "indian_law_regulation",
        "technology_automobiles",
    }
    assert len(picks) < len(profiles)
    for pick in picks:
        assert pick["relevance_score"] >= 1
        assert pick["matched_keywords"]

    unrelated = select_experts(
        {"title": "Quantum error correction milestone", "summary": "", "evidence": []},
        profiles,
    )
    assert unrelated == []

    limited = select_experts(_motor_dossier(), profiles, max_experts=1)
    assert len(limited) == 1


# ---------------------------------------------------------------------------
# §5.4 job envelope and structured agent response
# ---------------------------------------------------------------------------


def test_job_envelope_has_all_28_fields_and_validation_rejects_prose(conn) -> None:
    seed_profiles(conn, now=NOW)
    profile = get_profile(conn, "indian_law_regulation")
    envelope = build_job_envelope(
        _motor_dossier(),
        profile,
        dossier_id="tp_sc_motor_comp",
        input_digest="d" * 64,
        job_id="job_1",
        task_id="tsk_1",
        trace_id="trc_1",
        actor="owner",
        now=NOW,
    )
    assert len(ENVELOPE_FIELDS) == 28
    assert set(envelope) == set(ENVELOPE_FIELDS)
    assert envelope["task_type"] == "expert.analysis"
    assert "indian_law_regulation" not in envelope["task_type"]
    assert envelope["output_schema"]
    assert envelope["evidence_refs"] == ["ev_sci_1", "ev_sci_2", "ev_sci_3", "ev_sci_4"]
    assert validate_envelope(envelope) == envelope

    missing = dict(envelope)
    missing.pop("output_schema")
    with pytest.raises(ExpertError):
        validate_envelope(missing)
    extra = dict(envelope, extra_field="x")
    with pytest.raises(ExpertError):
        validate_envelope(extra)
    with pytest.raises(ExpertError):
        validate_envelope("free-form text")

    with pytest.raises(ExpertError) as excinfo:
        validate_agent_response("The expert thinks this is probably fine.")
    assert "free-form" in str(excinfo.value)
    with pytest.raises(ExpertError):
        validate_agent_response({"status": "ok"})
    bad = {
        "status": "ok",
        "result": {},
        "evidence_refs": [],
        "assumptions": [],
        "limitations": [],
        "confidence": 1.5,
        "warnings": [],
        "unresolved_conflicts": [],
        "usage": {},
        "next_step": "",
        "trace_ids": [],
    }
    with pytest.raises(ExpertError):
        validate_agent_response(bad)
    bad["confidence"] = 0.5
    bad["status"] = "done"
    with pytest.raises(ExpertError):
        validate_agent_response(bad)


# ---------------------------------------------------------------------------
# Expert analysis
# ---------------------------------------------------------------------------


def test_analyze_expert_returns_structured_response_grounded_in_evidence(conn) -> None:
    seed_profiles(conn, now=NOW)
    profile = get_profile(conn, "indian_law_regulation")
    dossier = _motor_dossier()
    envelope = build_job_envelope(
        dossier,
        profile,
        dossier_id="tp_sc_motor_comp",
        input_digest="d" * 64,
        job_id="job_1",
        task_id="tsk_1",
        trace_id="trc_1",
        now=NOW,
    )
    response = analyze_expert(dossier, profile, envelope)
    assert set(RESPONSE_FIELDS) <= set(response)
    assert response["status"] == "ok"
    assert response["confidence"] > 0
    assert response["usage"]["model_calls"] == 0
    assert response["usage"]["cost_inr"] == 0.0
    assert response["trace_ids"] == ["trc_1"]
    findings = response["result"]["findings"]
    assert findings
    dossier_ids = {item["evidence_id"] for item in dossier["evidence"]}
    for finding in findings:
        assert finding["evidence_ids"]
        assert set(finding["evidence_ids"]) <= dossier_ids
        assert finding["profile_key"] == "indian_law_regulation"
        assert finding["stance"] in ("supports", "opposes", "neutral")
    assert set(response["evidence_refs"]) <= dossier_ids
    assert validate_agent_response(response) == response

    empty = analyze_expert(_empty_dossier(), profile, envelope)
    assert empty["status"] == "insufficient_evidence"
    assert empty["confidence"] == 0.0
    assert empty["result"]["findings"] == []

    software = get_profile(conn, "software_engineering")
    abstained = analyze_expert(dossier, software, envelope)
    assert abstained["status"] == "abstained"
    assert abstained["confidence"] == 0.0
    assert abstained["result"]["findings"] == []
    assert "specialist" in abstained["next_step"]


def test_conflict_representation_routes_unresolved_and_resolves_by_precedence(conn) -> None:
    seed_profiles(conn, now=NOW)

    unresolved_run = run_expert_analysis(conn, _unresolved_dossier(), now=NOW)
    conflicts = unresolved_run["conflicts"]
    assert len(conflicts) == 1
    conflict = conflicts[0]
    assert conflict["claim_key"] == "income_basis"
    assert conflict["status"] == "unresolved"
    assert conflict["requires_more_evidence"] == 1
    assert conflict["severity"] == "medium"
    assert {p["profile_key"] for p in conflict["positions"]} == {
        "finance_economics",
        "indian_law_regulation",
    }
    conflict_id = conflict["conflict_id"]
    assert unresolved_run["unresolved_conflicts"] == [conflict_id]
    attached = [r for r in unresolved_run["reports"] if conflict_id in r["unresolved_conflicts"]]
    assert len(attached) == 2

    stored = get_conflict(conn, conflict_id)
    assert stored is not None
    assert stored["status"] == "unresolved"
    assert stored["requires_more_evidence"] is True
    assert len(list_conflicts(conn, _unresolved_dossier()["topic_id"], status="unresolved")) == 1

    resolved_run = run_expert_analysis(conn, _resolved_dossier(), now=NOW)
    resolved = [
        c for c in resolved_run["conflicts"] if c["claim_key"] == "quantum_basis"
    ]
    assert len(resolved) == 1
    assert resolved[0]["status"] == "resolved"
    assert resolved[0]["resolved_by"] == "rule:authority_precedence"
    assert "Tier A" in resolved[0]["resolution"]
    assert resolved_run["unresolved_conflicts"] == []

    # A disagreement over the same single-tier evidence item cannot be resolved by
    # authority precedence and must stay unresolved.
    raw = detect_conflicts(
        [
            {
                "profile_key": "a",
                "expert": "A",
                "response": {
                    "result": {
                        "profile_key": "a",
                        "findings": [
                            {
                                "claim_key": "k",
                                "stance": "supports",
                                "evidence_ids": ["e1"],
                                "best_tier": "B",
                                "confidence": 0.7,
                            }
                        ],
                    }
                },
            },
            {
                "profile_key": "b",
                "expert": "B",
                "response": {
                    "result": {
                        "profile_key": "b",
                        "findings": [
                            {
                                "claim_key": "k",
                                "stance": "opposes",
                                "evidence_ids": ["e1"],
                                "best_tier": "B",
                                "confidence": 0.7,
                            }
                        ],
                    }
                },
            },
        ],
        dossier_id="d1",
        topic_id="t1",
    )
    assert len(raw) == 1
    reconciled = reconcile_conflicts(raw)
    assert reconciled[0]["status"] == "unresolved"
    assert reconciled[0]["requires_more_evidence"] == 1


def test_run_expert_analysis_is_parallel_deterministic_and_idempotent(conn) -> None:
    first = run_expert_analysis(conn, _motor_dossier(), now=NOW)
    assert first["model_calls"] == 0
    assert first["network_calls"] == 0
    assert set(first["selected"]) == {
        "finance_economics",
        "indian_law_regulation",
        "technology_automobiles",
    }
    assert first["execution"]["mode"] == "parallel"
    assert first["execution"]["workers"] == 3
    assert first["execution"]["expert_count"] == 3
    assert first["execution"]["created_reports"] == 3
    assert len(first["reports"]) == 3
    for report in first["reports"]:
        assert report["status"] == "ok"
        assert report["findings"]
        assert report["envelope"]["task_type"] == "expert.analysis"
        assert report["evidence_refs"]

    stored = get_report(conn, first["reports"][0]["report_id"])
    assert stored is not None
    assert stored["findings"] == first["reports"][0]["findings"]
    assert len(list_reports(conn, "tp_sc_motor_comp")) == 3

    second = run_expert_analysis(conn, _motor_dossier(), now=NOW)
    assert second["execution"]["created_reports"] == 0
    assert second["execution"]["reused_reports"] == 3
    assert [r["report_id"] for r in second["reports"]] == [
        r["report_id"] for r in first["reports"]
    ]
    assert len(list_reports(conn, "tp_sc_motor_comp")) == 3

    sequential = run_expert_analysis(
        conn, _motor_dossier(), selected=["indian_law_regulation"], parallel=True, now=NOW
    )
    assert sequential["execution"]["mode"] == "sequential"
    assert sequential["execution"]["workers"] == 1
    assert sequential["execution"]["expert_count"] == 1
    assert sequential["execution"]["reused_reports"] == 1

    with pytest.raises(ExpertError):
        run_expert_analysis(conn, _motor_dossier(), selected=["no_such_expert"], now=NOW)


def test_dossier_from_retrieval_on_empty_database_reports_a_gap(conn) -> None:
    dossier = dossier_from_retrieval(conn, "motor vehicle compensation", now=NOW)
    assert dossier["dossier_id"].startswith("dsr_")
    assert dossier["title"] == "motor vehicle compensation"
    assert dossier["evidence"] == []
    assert dossier["gaps"] == ["retrieval returned no passage to analyse"]
