"""R5: EIC structured brief, parent content item, channel adaptations and the full pipeline.

All tests use in-memory SQLite databases and make no model or network call.
"""

from __future__ import annotations

import copy
import sqlite3

import pytest

from lexbrief import eic, experts
from lexbrief.content.items import ContentStore
from lexbrief.storage.schema import initialize_schema
from lexbrief.studio import formats, scripts

NOW = "2026-12-17T15:00:00+00:00"


@pytest.fixture()
def conn() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    initialize_schema(connection)
    yield connection
    connection.close()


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


def test_synthesize_brief_builds_structured_brief_and_parent_content_item(conn) -> None:
    brief = eic.synthesize_brief(
        conn,
        _motor_dossier(),
        audience="Indian policy readers",
        angle="Consumer compensation",
        desired_outcome="Explain income-linked compensation",
        now=NOW,
    )
    assert brief["created"] is True
    assert brief["brief_id"].startswith("ebrf_")
    assert brief["dossier_id"] == "tp_sc_motor_comp"
    assert brief["status"] == "draft"
    assert brief["audience"] == "Indian policy readers"
    assert brief["audience_basis"].startswith("Owner-supplied audience; basis:")
    assert brief["angle"] == "Consumer compensation"
    assert brief["thesis"] == ""
    assert brief["desired_outcome"] == "Explain income-linked compensation"
    assert brief["pillar_slug"] == "law-public-policy"
    assert brief["prompt_version"] == "eic-v1"
    assert brief["model_calls"] == 0
    assert brief["supersedes"] == ""
    assert brief["platform_requirements"] == list(eic.DEFAULT_PLATFORM_REQUIREMENTS)
    assert len(brief["expert_report_ids"]) == 3
    assert brief["conflict_ids"] == []
    assert set(brief["evidence_refs"]) == {
        "ev_sci_1",
        "ev_sci_2",
        "ev_sci_3",
        "ev_sci_4",
    }

    claims = brief["key_claims"]
    assert [c["claim_key"] for c in claims] == sorted(c["claim_key"] for c in claims)
    assert {c["claim_key"] for c in claims} == {
        "compensation_reflects_income",
        "statutory_basis",
        "quantum_capped_by_premium",
        "ev_battery_safety_norms",
    }
    for claim in claims:
        assert claim["status"] == "settled"
        assert claim["supporting_experts"]
        assert claim["opposing_experts"] == []
        assert claim["evidence_ids"]
        assert claim["report_ids"]
        assert 0.0 < claim["confidence"] <= 1.0
    assert "Whether future prospects apply to salaried victims" in brief["unresolved_issues"]
    assert brief["limitations"]

    store = ContentStore(conn)
    parent = store.get(brief["content_item_id"])
    assert parent is not None
    assert parent["kind"] == "brief"
    assert parent["state"] == "drafting"
    assert int(parent["current_version"]) == 1
    assert brief["content_version"] == 1
    versions = store.versions(brief["content_item_id"])
    assert len(versions) == 1
    version = versions[0]
    assert version["prompt_version"] == "eic-v1"
    assert version["source_article_ids"] == brief["evidence_refs"]
    assert version["caveats"] == brief["limitations"][:20]
    assert "[SETTLED] compensation_reflects_income" in version["body"]
    assert version["headline"] == brief["payload"]["text"]["headline"]
    assert version["key_points"] == brief["payload"]["text"]["key_points"]

    again = eic.synthesize_brief(
        conn,
        _motor_dossier(),
        audience="Indian policy readers",
        angle="Consumer compensation",
        desired_outcome="Explain income-linked compensation",
        now=NOW,
    )
    assert again["created"] is False
    assert again["brief_id"] == brief["brief_id"]
    assert len(store.versions(brief["content_item_id"])) == 1
    assert eic.get_brief(conn, brief["brief_id"])["claims"] == brief["key_claims"]
    assert len(eic.list_briefs(conn, "tp_sc_motor_comp")) == 1


def test_regeneration_supersedes_without_rewriting_version_history(conn) -> None:
    first = eic.synthesize_brief(conn, _motor_dossier(), now=NOW)
    store = ContentStore(conn)
    parent_id = first["content_item_id"]
    v1 = store.versions(parent_id)[0]

    changed = copy.deepcopy(_motor_dossier())
    changed["evidence"].append(
        {
            "evidence_id": "ev_sci_5",
            "statement": "The court directed that interest on delayed accident compensation follow the statutory rate for insurers.",
            "quote": "The court directed that interest on delayed accident compensation follow the statutory rate for insurers.",
            "claim_key": "interest_on_delay",
            "authority_tier": "A",
            "source_name": "Supreme Court of India",
            "document_id": "doc_sci",
            "passage_id": "psg_sci_5",
            "section_ref": "para 21",
            "url": "https://sci.example/motor-compensation",
        }
    )
    second = eic.synthesize_brief(conn, changed, now="2026-12-17T15:02:00+00:00")
    assert second["created"] is True
    assert second["brief_id"] != first["brief_id"]
    assert second["supersedes"] == first["brief_id"]
    assert second["content_item_id"] == parent_id
    assert second["content_version"] == 2
    versions = store.versions(parent_id)
    assert [int(v["version"]) for v in versions] == [1, 2]
    # The earlier version's text is untouched by the regeneration.
    assert versions[0]["body"] == v1["body"]
    assert versions[0]["headline"] == v1["headline"]
    assert len(eic.list_briefs(conn, "tp_sc_motor_comp")) == 2


def test_unresolved_conflict_marks_brief_needs_review_and_claim_disputed(conn) -> None:
    brief = eic.synthesize_brief(
        conn,
        _unresolved_dossier(),
        audience="Legal affairs desk",
        thesis="The scope of income evidence remains contested.",
        now=NOW,
    )
    assert brief["status"] == "needs_review"
    assert len(brief["conflict_ids"]) == 1
    claims = brief["key_claims"]
    assert len(claims) == 1
    claim = claims[0]
    assert claim["claim_key"] == "income_basis"
    assert claim["status"] == "disputed"
    assert claim["supporting_experts"] == ["indian_law_regulation"]
    assert claim["opposing_experts"] == ["finance_economics"]
    assert claim["conflict_id"] == brief["conflict_ids"][0]
    assert any("income_basis" in text for text in brief["unresolved_issues"])
    assert any("income_basis" in text for text in brief["limitations"])
    assert brief["payload"]["text"]["lead"] == "The scope of income evidence remains contested."


def test_generate_adaptations_produces_valid_channel_drafts_sharing_one_parent(conn) -> None:
    brief = eic.synthesize_brief(conn, _motor_dossier(), now=NOW)
    brief_id = brief["brief_id"]
    result = eic.generate_adaptations(conn, brief_id, now=NOW)
    assert result["brief_id"] == brief_id
    assert result["parent_item_id"] == brief["content_item_id"]
    assert result["parent_version"] == 1
    assert result["model_calls"] == 0
    assert result["network_calls"] == 0
    adaptations = result["adaptations"]
    assert {a["format"] for a in adaptations} == {
        "website_article",
        "linkedin_post",
        "x_thread",
    }
    assert len(adaptations) == 3

    store = ContentStore(conn)
    for adaptation in adaptations:
        fmt = adaptation["format"]
        assert adaptation["adaptation_id"].startswith("xadp_")
        assert adaptation["derivative_item_id"] == scripts.script_item_id(
            brief["content_item_id"], fmt
        )
        assert adaptation["status"] == "draft"
        assert adaptation["version_number"] == 1
        assert adaptation["chars"] > 0
        assert adaptation["words"] > 0
        assert adaptation["evidence_refs"] == brief["evidence_refs"]
        payload = adaptation["payload"]
        assert payload["format"] == fmt
        assert formats.validate_draft(fmt, payload["payload"])
        generated_from = payload["generated_from"]
        assert generated_from["brief_item_id"] == brief["content_item_id"]
        assert generated_from["brief_version"] == 1
        assert generated_from["brief_brief_id"] == brief_id
        assert generated_from["editorial_brief_id"] == brief_id

        derivative = store.get(adaptation["derivative_item_id"])
        assert derivative is not None
        assert derivative["kind"] == scripts.KIND_FOR_FORMAT[fmt]
        versions = store.versions(adaptation["derivative_item_id"])
        assert len(versions) == 1
        assert versions[0]["prompt_version"] == scripts.PROMPT_PREFIX + fmt

    assert len(eic.list_adaptations(conn, brief_id)) == 3
    stored = eic.get_adaptation(conn, adaptations[0]["adaptation_id"])
    assert stored["payload"] == adaptations[0]["payload"]

    # Re-running against the unchanged brief reuses the drafts and adds no version.
    repeated = eic.generate_adaptations(conn, brief_id, now=NOW)
    assert len(repeated["adaptations"]) == 3
    for adaptation in repeated["adaptations"]:
        assert len(store.versions(adaptation["derivative_item_id"])) == 1
        assert adaptation["version_number"] == 1

    # A regenerated brief replaces the same derivative items at version 2.
    changed = copy.deepcopy(_motor_dossier())
    changed["evidence"].append(
        {
            "evidence_id": "ev_sci_5",
            "statement": "The court directed that interest on delayed accident compensation follow the statutory rate for insurers.",
            "quote": "The court directed that interest on delayed accident compensation follow the statutory rate for insurers.",
            "claim_key": "interest_on_delay",
            "authority_tier": "A",
            "source_name": "Supreme Court of India",
            "document_id": "doc_sci",
            "passage_id": "psg_sci_5",
            "section_ref": "para 21",
            "url": "https://sci.example/motor-compensation",
        }
    )
    second_brief = eic.synthesize_brief(conn, changed, now="2026-12-17T15:03:00+00:00")
    regenerated = eic.generate_adaptations(
        conn, second_brief["brief_id"], dossier=changed, now="2026-12-17T15:03:00+00:00"
    )
    assert regenerated["parent_item_id"] == brief["content_item_id"]
    assert regenerated["parent_version"] == 2
    assert len(regenerated["adaptations"]) == 3
    for adaptation in regenerated["adaptations"]:
        assert adaptation["version_number"] == 2
        assert len(store.versions(adaptation["derivative_item_id"])) == 2
    assert len(eic.list_adaptations(conn, second_brief["brief_id"])) == 3

    with pytest.raises(eic.EicError):
        eic.generate_adaptations(conn, brief_id, formats_list=["no_such_format"], now=NOW)
    with pytest.raises(eic.EicError):
        eic.generate_adaptations(conn, "ebrf_missing", now=NOW)


def test_adaptations_are_refused_without_evidenced_claims_or_thesis(conn) -> None:
    brief = eic.synthesize_brief(conn, _empty_dossier(), now=NOW)
    assert brief["key_claims"] == []
    assert brief["thesis"] == ""
    assert brief["status"] == "draft"
    with pytest.raises(eic.EicError) as excinfo:
        eic.generate_adaptations(conn, brief["brief_id"], now=NOW)
    assert "refusing" in str(excinfo.value)

    pipeline = eic.run_editorial_pipeline(conn, _empty_dossier(), now=NOW)
    assert pipeline["adaptations"] is None
    assert pipeline["adaptations_refused"]
    for report in pipeline["experts"]["reports"]:
        assert report["status"] == "insufficient_evidence"
        assert report["findings"] == []


def test_run_editorial_pipeline_connects_experts_brief_and_adaptations(conn) -> None:
    pipeline = eic.run_editorial_pipeline(
        conn,
        _motor_dossier(),
        audience="Policy readers",
        angle="Victim compensation",
        desired_outcome="Clarify how compensation is computed",
        now=NOW,
    )
    assert set(pipeline) >= {
        "experts",
        "brief",
        "adaptations",
        "adaptations_refused",
        "model_calls",
        "network_calls",
    }
    assert pipeline["model_calls"] == 0
    assert pipeline["network_calls"] == 0
    assert pipeline["adaptations_refused"] == ""
    analysis = pipeline["experts"]
    assert analysis["execution"]["mode"] == "parallel"
    assert len(analysis["reports"]) == 3
    assert analysis["conflicts"] == []
    brief = pipeline["brief"]
    assert brief["created"] is True
    assert brief["status"] == "draft"
    assert brief["audience"] == "Policy readers"
    assert set(brief["expert_report_ids"]) == {r["report_id"] for r in analysis["reports"]}
    adaptations = pipeline["adaptations"]
    assert adaptations is not None
    assert adaptations["parent_item_id"] == brief["content_item_id"]
    assert len(adaptations["adaptations"]) == 3

    audit_actions = {
        row[0]
        for row in conn.execute("SELECT DISTINCT action FROM audit_logs").fetchall()
    }
    assert "editorial.brief_synthesized" in audit_actions
    assert "editorial.adaptations_generated" in audit_actions
    assert "experts.analysis.completed" in audit_actions

    # Second full pass is idempotent: same brief, reused reports, no new versions.
    again = eic.run_editorial_pipeline(
        conn,
        _motor_dossier(),
        audience="Policy readers",
        angle="Victim compensation",
        desired_outcome="Clarify how compensation is computed",
        now=NOW,
    )
    assert again["brief"]["created"] is False
    assert again["brief"]["brief_id"] == brief["brief_id"]
    assert again["experts"]["execution"]["created_reports"] == 0
    store = ContentStore(conn)
    assert len(store.versions(brief["content_item_id"])) == 1
    for adaptation in again["adaptations"]["adaptations"]:
        assert len(store.versions(adaptation["derivative_item_id"])) == 1
