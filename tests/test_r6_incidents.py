"""R6: incident cases, append-only evidence, channel-scoped pause and forbidden agent actions.

All tests run against in-memory SQLite databases; nothing here reaches the network.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3

import pytest

from lexbrief import incidents
from lexbrief.content.items import ContentStore
from lexbrief.distribute import controls
from lexbrief.studio import agents as agent_registry
from lexbrief.storage.schema import initialize_schema

NOW = "2026-12-17T20:30:00+00:00"


def _connection() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    initialize_schema(conn)
    return conn


def _item(conn: sqlite3.Connection, item_id: str = "ci_inc", title: str = "Published article") -> str:
    store = ContentStore(conn)
    store.create(kind="brief", domain="legal", title=title, item_id=item_id)
    store.add_version(item_id, author="owner", headline="A headline", body="The first body text.")
    store.add_version(item_id, author="owner", headline="A corrected headline", body="The second body text.")
    return item_id


def _case(conn: sqlite3.Connection, **overrides: object) -> dict:
    payload: dict = {
        "category": "copyright_claim",
        "title": "Photograph used without a licence",
        "description": "A photographer says the lead image is theirs.",
        "channel": "youtube",
        "at": NOW,
    }
    payload.update(overrides)
    return incidents.create_case(conn, **payload)


# ---------------------------------------------------------------------------
# Case creation, categories and severity
# ---------------------------------------------------------------------------


def test_create_case_validates_inputs_and_is_idempotent() -> None:
    conn = _connection()
    try:
        with pytest.raises(incidents.IncidentError):
            incidents.create_case(conn, category="gossip", title="x", at=NOW)
        with pytest.raises(incidents.IncidentError):
            incidents.create_case(conn, category="factual_correction", title="   ", at=NOW)
        with pytest.raises(incidents.IncidentError):
            incidents.create_case(
                conn, category="factual_correction", title="x", item_id="ghost", at=NOW
            )
        with pytest.raises(incidents.IncidentError):
            incidents.create_case(
                conn, category="factual_correction", title="x", severity="extreme", at=NOW
            )

        first = _case(conn)
        assert first["created"] is True
        assert first["status"] == "open"
        assert first["category"] == "copyright_claim"
        assert first["severity"] == "high"  # the category default
        assert first["channel"] == "youtube"
        assert first["preserved_evidence_count"] == 0
        assert [a["action"] for a in first["actions"]] == ["created"]
        assert first["evidence"] == []

        again = _case(conn)
        assert again["created"] is False
        assert again["incident_id"] == first["incident_id"]
        assert len(again["actions"]) == 1
        assert len(incidents.list_cases(conn)) == 1
        assert incidents.get_case(conn, "ghost") is None

        actions = [
            row[0]
            for row in conn.execute(
                "SELECT action FROM audit_logs WHERE entity_id = ?",
                (first["incident_id"],),
            ).fetchall()
        ]
        assert "incident.created" in actions
    finally:
        conn.close()


def test_every_category_is_accepted_with_its_default_severity() -> None:
    conn = _connection()
    try:
        assert len(incidents.CATEGORIES) == 10
        for index, category in enumerate(incidents.CATEGORIES):
            case = incidents.create_case(
                conn,
                category=category,
                title=f"Case for {category}",
                at=f"2026-12-17T20:31:{index:02d}+00:00",
            )
            assert case["category"] == category
            assert case["severity"] == incidents.SEVERITY_BY_CATEGORY[category]
        summary = incidents.incident_summary(conn)
        assert summary["total"] == 10
        assert all(summary["by_category"][cat] == 1 for cat in incidents.CATEGORIES)
        assert summary["counts"]["open"] == 10
        assert len(incidents.list_cases(conn, category="defamation_complaint")) == 1
        assert len(incidents.list_cases(conn, severity="critical")) == 1
        with pytest.raises(incidents.IncidentError):
            incidents.list_cases(conn, status="nonsense")
        with pytest.raises(incidents.IncidentError):
            incidents.list_cases(conn, category="nonsense")
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Evidence: preserved, hashed, append-only, idempotent
# ---------------------------------------------------------------------------


def test_evidence_is_preserved_append_only_with_digest_and_idempotent() -> None:
    conn = _connection()
    try:
        case = _case(conn)
        incident_id = case["incident_id"]
        payload = {"text": "Original published body", "channel": "youtube"}

        first = incidents.preserve_evidence(
            conn,
            incident_id,
            kind="source_document",
            content=payload,
            label="source snapshot",
            source_ref="doc-1",
            at=NOW,
        )
        canonical = json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        assert first["created"] is True
        assert first["digest"] == hashlib.sha256(canonical).hexdigest()

        repeat = incidents.preserve_evidence(
            conn, incident_id, kind="source_document", content=payload,
            label="source snapshot", source_ref="doc-1", at=NOW,
        )
        assert repeat["created"] is False
        assert repeat["evidence_id"] == first["evidence_id"]

        second = incidents.preserve_evidence(
            conn, incident_id, kind="prompt_model_trace", content={"prompt_version": "v3"},
            label="model trace", at=NOW,
        )
        assert second["created"] is True
        assert second["evidence_id"] != first["evidence_id"]

        stored = incidents.get_case(conn, incident_id)
        assert stored["preserved_evidence_count"] == 2
        assert [a["action"] for a in stored["actions"]].count("evidence_preserved") == 2
        # get_case exposes evidence metadata without the content payload.
        assert all("content" not in entry for entry in stored["evidence"])
        full = incidents.case_evidence(conn, incident_id)
        assert len(full) == 2
        assert {entry["content"]["text"] for entry in full if entry["kind"] == "source_document"} == {
            "Original published body"
        }

        # Append-only: the database refuses to rewrite or destroy preserved evidence.
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE incident_evidence SET label = 'edited' WHERE evidence_id = ?",
                (first["evidence_id"],),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "DELETE FROM incident_evidence WHERE evidence_id = ?",
                (first["evidence_id"],),
            )
        conn.rollback()
        assert len(incidents.case_evidence(conn, incident_id)) == 2

        with pytest.raises(incidents.IncidentError):
            incidents.preserve_evidence(conn, incident_id, kind="napkin", content={}, at=NOW)
        with pytest.raises(incidents.IncidentError):
            incidents.preserve_evidence(conn, "ghost", kind="content", content={}, at=NOW)
    finally:
        conn.close()


def test_preserve_item_captures_content_versions_publications_approvals_and_timestamp() -> None:
    conn = _connection()
    try:
        item_id = _item(conn)
        conn.execute(
            "INSERT INTO campaigns(campaign_id, title, pillar_slug, state, risk_flags_json,"
            " detail_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "cmp_inc",
                "Campaign",
                "law-public-policy",
                "PUBLISHED",
                "[]",
                json.dumps({"content_refs": [{"item_id": item_id}]}),
                NOW,
                NOW,
            ),
        )
        conn.execute(
            "INSERT INTO publication_records(publication_id, campaign_id, platform,"
            " content_item_id, content_version, state, idempotency_key, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("pub_1", "cmp_inc", "youtube", item_id, 2, "published", "idem-1", NOW, NOW),
        )
        conn.execute(
            "INSERT INTO campaign_approvals(approval_id, campaign_id, approved_at,"
            " content_hash, created_at) VALUES (?, ?, ?, ?, ?)",
            ("apr_1", "cmp_inc", NOW, "hash-1", NOW),
        )
        conn.commit()

        case = _case(conn, item_id=item_id)
        incident_id = case["incident_id"]
        preserved = incidents.preserve_item(conn, incident_id, item_id, at=NOW)
        kinds = [entry["kind"] for entry in preserved]
        assert kinds.count("content") == 1
        assert kinds.count("version") == 2
        assert kinds.count("publication_record") == 1
        assert kinds.count("approval") == 1
        assert kinds.count("timestamp") == 1

        stored = incidents.get_case(conn, incident_id)
        assert stored["preserved_evidence_count"] == len(preserved)
        evidence = incidents.case_evidence(conn, incident_id)
        version_entries = [e for e in evidence if e["kind"] == "version"]
        assert sorted(e["content"]["version"] for e in version_entries) == [1, 2]
        publication = next(e for e in evidence if e["kind"] == "publication_record")
        assert publication["content"]["publication_id"] == "pub_1"
        approval = next(e for e in evidence if e["kind"] == "approval")
        assert approval["content"]["approval_id"] == "apr_1"
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Affected channel and the scoped pause
# ---------------------------------------------------------------------------


def test_pause_affected_pauses_only_the_affected_channel_and_locks_only_its_item() -> None:
    conn = _connection()
    try:
        item_id = _item(conn)
        case = _case(conn, channel="youtube", item_id=item_id)
        incident_id = case["incident_id"]

        updated = incidents.identify_channel(
            conn, incident_id, channel="youtube", response_deadline="2026-12-20T00:00:00+00:00",
            at=NOW,
        )
        assert updated["channel"] == "youtube"
        assert updated["response_deadline"] == "2026-12-20T00:00:00+00:00"

        assert controls.check(conn, "youtube")["allowed"] is True
        result = incidents.pause_affected(
            conn, incident_id, actor="owner", reason="takedown notice", at=NOW
        )
        assert result["paused_platform"] == "youtube"
        assert result["item_locked"] is True
        assert result["master_pause_untouched"] is True

        youtube = controls.check(conn, "youtube")
        assert youtube["allowed"] is False
        assert youtube["kind"] == "paused"
        assert "takedown notice" in youtube["why"]
        # Every other channel stays clear and the master pause is untouched.
        assert controls.check(conn, "linkedin")["allowed"] is True
        assert controls.check(conn, "instagram")["allowed"] is True
        assert controls.check(conn, "website")["allowed"] is True
        assert controls.is_paused(conn) is False
        item = ContentStore(conn).require(item_id)
        assert int(item["locked"]) == 1

        actions = [a["action"] for a in incidents.case_actions(conn, incident_id)]
        assert "channel_paused" in actions
        assert "item_locked" in actions
        audit_actions = [
            row[0]
            for row in conn.execute(
                "SELECT action FROM audit_logs WHERE entity_id = ?", (incident_id,)
            ).fetchall()
        ]
        assert "incident.paused" in audit_actions

        # A channel that is not a distribution platform locks the item and pauses nothing global.
        other = _case(
            conn, category="privacy_complaint", title="Mentioned on a forum", channel="forum",
            item_id=item_id, at="2026-12-17T20:32:00+00:00",
        )
        other_result = incidents.pause_affected(
            conn, other["incident_id"], actor="owner", at="2026-12-17T20:33:00+00:00"
        )
        assert other_result["paused_platform"] == ""
        assert other_result["item_locked"] is True
        assert controls.check(conn, "youtube")["kind"] == "paused"  # still only the first case
        assert controls.check(conn, "rss")["allowed"] is True
        assert controls.is_paused(conn) is False
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Owner notification, dossier, escalation, counsel routing, decision and closure
# ---------------------------------------------------------------------------


def test_notify_owner_and_prepare_dossier() -> None:
    conn = _connection()
    try:
        item_id = _item(conn)
        case = _case(conn, item_id=item_id)
        incident_id = case["incident_id"]
        incidents.preserve_item(conn, incident_id, item_id, at=NOW)

        notified = incidents.notify_owner(
            conn, incident_id, method="panel", note="shown on the morning screen", at=NOW
        )
        assert notified["owner_notified_at"] == NOW
        with_notice = incidents.notify_owner(
            conn, incident_id, method="panel", note="second reminder",
            at="2026-12-17T20:35:00+00:00",
        )
        assert with_notice["owner_notified_at"] == NOW  # first notice kept

        dossier = incidents.prepare_dossier(conn, incident_id, actor="owner", at=NOW)
        assert dossier["schema"] == "lexbrief-incident-dossier-v1"
        assert dossier["incident_id"] == incident_id
        assert len(dossier["digest"]) == 64
        assert dossier["case"]["incident_id"] == incident_id
        assert dossier["item"]["item_id"] == item_id
        assert len(dossier["versions"]) == 2
        assert dossier["timestamps"]["owner_notified_at"] == NOW
        assert dossier["timestamps"]["generated_at"] == NOW
        assert all("content" not in entry for entry in dossier["evidence"])
        assert any(entry["action"] == "incident.created" for entry in dossier["audit"])
        dossier_audit = [
            row[0]
            for row in conn.execute(
                "SELECT action FROM audit_logs WHERE entity_id = ?", (incident_id,)
            ).fetchall()
        ]
        assert "incident.dossier_prepared" in dossier_audit

        stored = incidents.get_case(conn, incident_id)
        assert any(entry["kind"] == "dossier" for entry in stored["evidence"])
        actions = [a["action"] for a in stored["actions"]]
        assert "dossier_prepared" in actions
        assert "owner_notified" in actions
    finally:
        conn.close()


def test_escalate_notifies_owner_and_route_to_counsel_only_records() -> None:
    conn = _connection()
    try:
        case = _case(conn, category="defamation_complaint", title="Complaint about a claim")
        incident_id = case["incident_id"]

        escalated = incidents.escalate(
            conn, incident_id, to="owner_and_counsel", note="legal notice received", at=NOW
        )
        assert escalated["status"] == "escalated"
        assert escalated["escalated_at"] == NOW
        assert escalated["escalated_to"] == "owner_and_counsel"
        assert escalated["owner_notified_at"] == NOW
        actions = [a["action"] for a in escalated["actions"]]
        assert "escalated" in actions
        assert "owner_notified" in actions

        routed = incidents.route_to_counsel(
            conn, incident_id, counsel="external_counsel", note="draft reply for review",
            at=NOW,
        )
        assert routed["status"] == "awaiting_owner"
        assert "routed_to_counsel" in [a["action"] for a in routed["actions"]]

        # Routing records state only: no legal reply, appeal or admission was sent or stored.
        action_names = set()
        rows = conn.execute("SELECT action FROM incident_actions").fetchall()
        action_names.update(str(row["action"]) for row in rows)
        assert action_names <= {
            "created", "evidence_preserved", "owner_notified", "dossier_prepared",
            "channel_paused", "item_locked", "escalated", "routed_to_counsel",
            "decision_recorded", "resolved", "action_refused",
        }
        assert not (
            action_names
            & {"admit_liability", "contact_complainant", "file_legal_reply", "submit_appeal"}
        )
    finally:
        conn.close()


def test_record_decision_and_resolve_case() -> None:
    conn = _connection()
    try:
        case = _case(conn, category="factual_correction", title="Wrong figure in the report")
        incident_id = case["incident_id"]
        with pytest.raises(incidents.IncidentError):
            incidents.record_decision(conn, incident_id, decision="  ", at=NOW)
        decided = incidents.record_decision(
            conn, incident_id, decision="publish a correction", note="figure was wrong", at=NOW
        )
        assert decided["decision"] == "publish a correction"
        assert decided["status"] == "open"

        with pytest.raises(incidents.IncidentError):
            incidents.resolve_case(conn, incident_id, resolution="  ", at=NOW)
        resolved = incidents.resolve_case(
            conn,
            incident_id,
            resolution="Correction published and the figure fixed in version 2.",
            decision="corrected",
            at=NOW,
        )
        assert resolved["status"] == "resolved"
        assert resolved["resolved_at"] == NOW
        assert resolved["resolution"].startswith("Correction published")
        assert resolved["decision"] == "corrected"
        actions = [a["action"] for a in resolved["actions"]]
        assert "decision_recorded" in actions
        assert "resolved" in actions
        audit_actions = [
            row[0]
            for row in conn.execute(
                "SELECT action FROM audit_logs WHERE entity_id = ?", (incident_id,)
            ).fetchall()
        ]
        assert "incident.decision_recorded" in audit_actions
        assert "incident.resolved" in audit_actions
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# FR-043: agents may never admit liability, contact complainants, file replies,
# submit appeals or destroy evidence
# ---------------------------------------------------------------------------


def test_forbidden_actions_are_refused_for_every_agent_and_recorded_for_the_owner() -> None:
    conn = _connection()
    try:
        agent_registry.ensure_agents(conn)
        keys = [spec["key"] for spec in agent_registry.AGENT_SPECS]
        assert len(keys) == 9

        for key in keys:
            for action in incidents.FORBIDDEN_AGENT_ACTIONS:
                verdict = incidents.check_agent_action(conn, key, action)
                assert verdict["allowed"] is False, (key, action)
                assert verdict["code"] == "forbidden_agent_action", (key, action)

        # Every other incident tool action needs an incidents.* scope that no agent holds.
        for action in incidents.ACTION_SCOPES:
            for key in keys:
                verdict = incidents.check_agent_action(conn, key, action)
                assert verdict["allowed"] is False, (key, action)
                assert verdict["code"] == "out_of_scope", (key, action)

        unknown = incidents.check_agent_action(conn, keys[0], "teleport")
        assert unknown["allowed"] is False
        assert unknown["code"] == "unknown_action"

        case = _case(conn, category="defamation_complaint", title="Notice received")
        incident_id = case["incident_id"]
        evidence_count = incident_case_evidence_count = conn.execute(
            "SELECT COUNT(*) FROM incident_evidence WHERE incident_id = ?", (incident_id,)
        ).fetchone()[0]
        assert evidence_count == incident_case_evidence_count == 0

        with pytest.raises(incidents.ForbiddenActionError) as excinfo:
            incidents.require_agent_action(
                conn, "editor", "admit_liability", incident_id=incident_id
            )
        assert excinfo.value.code == "forbidden_agent_action"

        stored = incidents.get_case(conn, incident_id)
        refused = [a for a in stored["actions"] if a["action"] == "action_refused"]
        assert len(refused) == 1
        assert refused[0]["detail"]["attempted_action"] == "admit_liability"
        assert refused[0]["detail"]["code"] == "forbidden_agent_action"
        audit_actions = [
            row[0]
            for row in conn.execute(
                "SELECT action FROM audit_logs WHERE entity_id = ?", (incident_id,)
            ).fetchall()
        ]
        assert "incident.agent_action_refused" in audit_actions

        # Refusal outside any case still raises and writes nothing.
        with pytest.raises(incidents.ForbiddenActionError) as excinfo:
            incidents.require_agent_action(conn, "editor", "destroy_evidence")
        assert excinfo.value.code == "forbidden_agent_action"
        # Evidence was not touched by any refused attempt.
        assert conn.execute("SELECT COUNT(*) FROM incident_evidence").fetchone()[0] == 0
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# FR-073: global pause, per-channel pause and incident escalation
# ---------------------------------------------------------------------------


def test_fr073_global_pause_per_channel_pause_and_incident_escalation() -> None:
    conn = _connection()
    try:
        item_id = _item(conn)
        assert controls.check(conn, "youtube")["allowed"] is True
        assert controls.check(conn, "linkedin")["allowed"] is True

        # Global pause stops every channel.
        controls.pause(conn, actor="owner", reason="weekend freeze", platform=controls.MASTER)
        assert controls.is_paused(conn) is True
        assert controls.check(conn, "youtube")["allowed"] is False
        assert controls.check(conn, "linkedin")["allowed"] is False
        controls.resume(conn, actor="owner", reason="freeze lifted", platform=controls.MASTER)
        assert controls.check(conn, "youtube")["allowed"] is True

        # Per-channel pause stops only that channel.
        controls.pause(conn, actor="owner", reason="channel review", platform="youtube")
        assert controls.check(conn, "youtube")["allowed"] is False
        assert controls.check(conn, "linkedin")["allowed"] is True
        assert controls.is_paused(conn) is False
        controls.resume(conn, actor="owner", reason="channel clear", platform="youtube")
        assert controls.check(conn, "youtube")["allowed"] is True

        # Incident escalation pauses only the affected channel, locks the item, and notifies.
        case = _case(conn, channel="youtube", item_id=item_id)
        paused = incidents.pause_affected(
            conn, case["incident_id"], actor="owner", reason="takedown", at=NOW
        )
        assert paused["paused_platform"] == "youtube"
        assert controls.check(conn, "youtube")["allowed"] is False
        assert controls.check(conn, "linkedin")["allowed"] is True
        assert controls.is_paused(conn) is False
        assert int(ContentStore(conn).require(item_id)["locked"]) == 1

        escalated = incidents.escalate(
            conn, case["incident_id"], to="owner", note="escalated after takedown", at=NOW
        )
        assert escalated["status"] == "escalated"
        assert escalated["owner_notified_at"] == NOW

        # The global pause still overrides everything, including the incident pause.
        controls.pause(conn, actor="owner", reason="global stop", platform=controls.MASTER)
        assert controls.check(conn, "linkedin")["allowed"] is False
        assert controls.check(conn, "youtube")["allowed"] is False
    finally:
        conn.close()
