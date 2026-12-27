"""Agent registry (MB8-01): nine agents, narrow scopes, refusals that hold."""

from __future__ import annotations

import sqlite3

import pytest

from lexbrief.storage.repo import connect
from lexbrief.studio import agents, audit


def _db(tmp_path) -> sqlite3.Connection:
    return connect(tmp_path / "agents.db")


def test_ensure_agents_seeds_nine_with_narrow_scopes(tmp_path):
    conn = _db(tmp_path)
    seeded = agents.ensure_agents(conn)
    assert [row["name"] for row in seeded] == list(agents.AGENT_NAMES)
    assert agents.AGENT_NAMES == (
        "Researcher",
        "Verifier",
        "Strategist",
        "Editor",
        "Writer",
        "Designer",
        "Video Producer",
        "Publisher",
        "Analyst",
    )
    for row in seeded:
        assert row["role"]
        assert row["enabled"] is True
        assert row["provider"] == "ollama"
        assert row["model"] == "deepseek-r1:latest"
        assert row["prompt_version"]
        assert row["tools"]
        assert row["scopes"]
        assert row["evaluation"] == {"status": "not_evaluated"}
        assert row["stats"]["runs"] == 0
        assert row["stats"]["success_rate"] is None
        assert set(row["scopes"]) <= set(agents.KNOWN_SCOPES)
        assert not (set(row["scopes"]) & set(agents.PROTECTED_SCOPES))
        # No agent holds everything: scopes are strictly narrower than the whole set.
        assert set(row["scopes"]) < set(agents.KNOWN_SCOPES)
    writer = agents.get_agent(conn, "Writer")
    assert writer["scopes"] == ["content.draft"]
    publisher = agents.get_agent(conn, "Publisher")
    assert sorted(publisher["scopes"]) == ["publish.dispatch", "publish.schedule"]
    assert connection_actions(conn) == [("agents.registered", "agent_registry")]


def connection_actions(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    rows = conn.execute(
        "SELECT action, entity_type FROM audit_logs ORDER BY seq"
    ).fetchall()
    return [(str(row[0]), str(row[1])) for row in rows]


def test_ensure_agents_is_idempotent_and_keeps_owner_edits(tmp_path):
    conn = _db(tmp_path)
    agents.ensure_agents(conn)
    agents.update_agent(conn, "Writer", model="other-model", prompt_version="writer-v2")
    again = agents.ensure_agents(conn)
    assert len(again) == 9
    assert conn.execute("SELECT COUNT(*) FROM agents").fetchone()[0] == 9
    writer = agents.get_agent(conn, "Writer")
    assert writer["model"] == "other-model"
    assert writer["prompt_version"] == "writer-v2"
    assert agents.get_agent(conn, "agt_missing") is None


def test_scope_holder_is_allowed_and_outsider_is_refused(tmp_path):
    conn = _db(tmp_path)
    agents.ensure_agents(conn)
    allowed = agents.require_scope(conn, "Writer", "content.draft")
    assert allowed["name"] == "Writer"
    verdict = agents.check_scope(conn, "Writer", "publish.dispatch")
    assert verdict["allowed"] is False
    assert verdict["code"] == "out_of_scope"
    assert "Writer may not call publish.dispatch" in verdict["reason"]
    with pytest.raises(agents.AgentError) as caught:
        agents.require_scope(conn, "Writer", "publish.dispatch")
    assert caught.value.code == "out_of_scope"
    # The publisher cannot approve; nobody holds approval.approve.
    with pytest.raises(agents.AgentError) as caught:
        agents.require_scope(conn, "Publisher", "approval.approve")
    assert caught.value.code == "out_of_scope"
    with pytest.raises(agents.AgentError) as caught:
        agents.require_scope(conn, "Analyst", "agents.manage")
    assert caught.value.code == "out_of_scope"


def test_disabled_agent_refuses_even_its_own_scope(tmp_path):
    conn = _db(tmp_path)
    agents.ensure_agents(conn)
    updated = agents.set_enabled(conn, "Analyst", False, reason="owner paused it")
    assert updated["enabled"] is False
    verdict = agents.check_scope(conn, "Analyst", "analytics.read")
    assert verdict["allowed"] is False
    assert verdict["code"] == "disabled"
    assert verdict["reason"] == "Analyst is disabled"
    with pytest.raises(agents.AgentError) as caught:
        agents.require_scope(conn, "Analyst", "analytics.read")
    assert caught.value.code == "disabled"
    agents.set_enabled(conn, "Analyst", True)
    assert agents.require_scope(conn, "Analyst", "analytics.read")["name"] == "Analyst"
    actions = [row[0] for row in conn.execute("SELECT action FROM audit_logs ORDER BY seq").fetchall()]
    assert "agents.disabled" in actions and "agents.enabled" in actions


def test_an_agent_cannot_change_the_registry_or_grant_itself_permissions(tmp_path):
    conn = _db(tmp_path)
    agents.ensure_agents(conn)
    with pytest.raises(agents.AgentError) as caught:
        agents.update_agent(conn, "Writer", actor="Writer", scopes=["content.draft", "publish.dispatch"])
    assert caught.value.code == "forbidden_actor"
    with pytest.raises(agents.AgentError) as caught:
        agents.set_enabled(conn, "Writer", False, actor="Writer")
    assert caught.value.code == "forbidden_actor"
    with pytest.raises(agents.AgentError) as caught:
        agents.record_evaluation(conn, "Writer", status="good", actor="Writer")
    assert caught.value.code == "forbidden_actor"
    writer = agents.get_agent(conn, "Writer")
    assert writer["enabled"] is True
    assert writer["scopes"] == ["content.draft"]


def test_protected_and_unknown_scopes_are_refused_even_for_the_owner(tmp_path):
    conn = _db(tmp_path)
    agents.ensure_agents(conn)
    with pytest.raises(agents.AgentError) as caught:
        agents.update_agent(conn, "Writer", scopes=["content.draft", "approval.approve"])
    assert caught.value.code == "protected_scope"
    with pytest.raises(agents.AgentError) as caught:
        agents.update_agent(conn, "Publisher", scopes=["publishing.bypass_gate"])
    assert caught.value.code == "protected_scope"
    with pytest.raises(agents.AgentError) as caught:
        agents.update_agent(conn, "Writer", scopes=["everything"])
    assert caught.value.code == "unknown_scope"
    assert agents.get_agent(conn, "Writer")["scopes"] == ["content.draft"]
    changed = agents.update_agent(
        conn, "Writer", scopes=["content.draft"], description="Drafts only, still."
    )
    assert changed["description"] == "Drafts only, still."
    actions = [row[0] for row in conn.execute("SELECT action FROM audit_logs ORDER BY seq").fetchall()]
    assert actions.count("agents.updated") == 1


def test_stats_are_summed_from_agent_runs_not_guessed(tmp_path):
    conn = _db(tmp_path)
    agents.ensure_agents(conn)
    for status, tokens_in, tokens_out, seconds in (("ok", 100, 40, 1.5), ("error", 30, 0, 0.5)):
        conn.execute(
            "INSERT INTO agent_runs (stage, agent, model, prompt_version, status, tokens_in,"
            " tokens_out, seconds, cost_inr, created_at) VALUES ('draft', 'Writer',"
            " 'deepseek-r1:latest', 'writer-v1', ?, ?, ?, ?, 0, '2026-12-16T09:00:00+00:00')",
            (status, tokens_in, tokens_out, seconds),
        )
    stats = agents.get_agent(conn, "Writer")["stats"]
    assert stats["runs"] == 2
    assert stats["succeeded"] == 1
    assert stats["failed"] == 1
    assert stats["success_rate"] == 0.5
    assert stats["tokens_in"] == 130
    assert stats["tokens_out"] == 40
    assert stats["seconds"] == 2.0
    assert stats["cost_inr"] == 0.0
    assert stats["last_run_at"] == "2026-12-16T09:00:00+00:00"
    assert len(stats["recent"]) == 2
    assert stats["recent"][0]["status"] == "error"
    analyst = agents.get_agent(conn, "Analyst")["stats"]
    assert analyst["runs"] == 0 and analyst["recent"] == []


def test_evaluation_is_recorded_by_the_owner(tmp_path):
    conn = _db(tmp_path)
    agents.ensure_agents(conn)
    stored = agents.record_evaluation(
        conn, "Researcher", status="passed", score=0.85, notes="dossier coverage ok"
    )
    assert stored["status"] == "passed" and stored["score"] == 0.85
    loaded = agents.get_agent(conn, "Researcher")["evaluation"]
    assert loaded["status"] == "passed"
    assert loaded["score"] == 0.85
    assert loaded["evaluator"] == "owner"


def test_stage_agents_hold_the_scope_their_stage_needs(tmp_path):
    conn = _db(tmp_path)
    agents.ensure_agents(conn)
    assert set(agents.SCOPE_FOR_STAGE) == {
        "discover",
        "score",
        "research",
        "verify",
        "ideate",
        "draft",
        "media",
        "quality_check",
        "schedule",
        "publish",
        "analytics",
    }
    assert "approval" not in agents.AGENT_FOR_STAGE
    assert "approval" not in agents.SCOPE_FOR_STAGE
    for stage, agent_name in agents.AGENT_FOR_STAGE.items():
        holder = agents.get_agent(conn, agent_name)
        assert holder is not None
        assert agents.SCOPE_FOR_STAGE[stage] in holder["scopes"]
    assert audit.verify_chain(conn)["ok"] is True
