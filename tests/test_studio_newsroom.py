"""Phase 8: the newsroom run executor (MB8-02) — Start Newsroom Run, stage by stage, honestly.

Covers:

* ``start_newsroom_run`` runs all twelve stages up to the owner's approval: every stage row
  records a real outcome, agent-run rows are written for the agent-owned stages with zero cost,
  and an AI-budget decision is recorded before each model-capable stage.
* The approval stage waits (``waiting`` / ``awaiting_approval``) and never freezes an approval
  on the owner's behalf; resuming re-verifies the frozen approval before scheduling.
* Publishing goes through the existing publishing gate: not due yet, no automatic opt-in and
  the master pause each stop the run as ``blocked`` with the reason and nothing is sent.
* A disabled agent or an agent without the stage scope is refused by the registry.
* Failed stages are retried up to ``max_attempts``; beyond that ``retry_run`` refuses with
  ``attempts_exhausted`` unless the owner forces it.
* The §12 acceptance matrix runs as one end-to-end test against ``MockAdapter`` with
  ``timeout_after_accept``: the provider accepts and times out, the publication is reconciled
  through exactly one status lookup before any retry (one send, one check), mock analytics is
  ingested, and the goal measurement is updated from the stored observations.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lexbrief import budget
from lexbrief.analytics import store as analytics_store
from lexbrief.config import Settings
from lexbrief.content.items import ContentStore
from lexbrief.creative import library
from lexbrief.evidence import identifiers
from lexbrief.evidence.ledger import EvidenceLedger
from lexbrief.storage.repo import connect
from lexbrief.studio import (
    agents,
    approval,
    audit,
    campaigns,
    goals,
    newsroom,
    publishing,
    secrets,
)

TOPIC_INPUT = {
    "title": "Supreme Court hearing on environmental penalties",
    "url": "https://example.test/news/environmental-penalties-hearing",
    "publisher": "Example Law Reporter",
    "summary": (
        "The Supreme Court heard argument on how environmental penalties are calculated under"
        " the statute. The written order is expected within two weeks."
    ),
    "pillar_slug": "law-public-policy",
    "published_at": "2026-12-15",
}
DISCLOSURE = "AI-assisted drafting; reviewed and approved by the editor before publishing."
SCHEDULE_AT = "2026-12-17T09:30"
SCHEDULE_TZ = "Asia/Kolkata"
NOW_START = "2026-12-17T02:00:00+00:00"
NOW_BEFORE_DUE = "2026-12-17T03:00:00+00:00"
NOW_DUE = "2026-12-17T05:00:00+00:00"


@pytest.fixture(autouse=True)
def _fresh_adapters():
    publishing.reset_adapters()
    try:
        yield
    finally:
        publishing.reset_adapters()


@pytest.fixture()
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(tmp_path / "test.db"))
    monkeypatch.setenv("LEXBRIEF_MEDIA_ROOT", str(tmp_path / "media"))
    monkeypatch.setenv("LEXBRIEF_LOGS_ROOT", str(tmp_path / "logs"))
    monkeypatch.setenv("LEXBRIEF_REPORTS_ROOT", str(tmp_path / "reports"))
    monkeypatch.setenv("LEXBRIEF_EXPORTS_ROOT", str(tmp_path / "exports"))
    monkeypatch.setenv("LEXBRIEF_SOCIAL_ROOT", str(tmp_path / "social"))
    monkeypatch.setenv("LEXBRIEF_BACKUPS_ROOT", str(tmp_path / "backups"))
    monkeypatch.setenv("LEXBRIEF_ADMIN_ROOT", str(tmp_path / "admin"))
    monkeypatch.setenv("LEXBRIEF_DEPLOY_MODE", "none")
    return Settings.from_env()


@pytest.fixture()
def db(env):
    connection = connect(env.database_file)
    try:
        yield connection
    finally:
        connection.close()


# -- helpers ---------------------------------------------------------------


def _run_to_approval(db, settings, *, before_stage=None, input=None, **kwargs):
    return newsroom.start_newsroom_run(
        db,
        settings=settings,
        input=dict(input or TOPIC_INPUT),
        now=NOW_START,
        before_stage=before_stage,
        **kwargs,
    )


def _context(run: dict) -> dict:
    return (run.get("detail") or {}).get("context") or {}


def _stages(run: dict) -> dict:
    return {stage["stage"]: stage for stage in run["stages"]}


def _freeze(db, context: dict) -> dict:
    refs = [{"item_id": context["brief_item_id"], "version": 1}] + [
        {"item_id": sid, "version": 1} for sid in context["script_item_ids"]
    ]
    return approval.freeze_campaign(
        db,
        context["campaign_id"],
        content_refs=refs,
        platform_targets=["mock"],
        disclosures=[DISCLOSURE],
        media_refs=list(context["media_asset_ids"]),
        schedule_at=SCHEDULE_AT,
        schedule_tz=SCHEDULE_TZ,
        actor="owner",
    )


def _mock_channel(db, settings, *, opt_in=True) -> dict:
    secrets.set_secret(db, settings, "mock_token", "mock-secret-value-123456")
    account = publishing.register_account(
        db,
        platform="mock",
        account_name="Mock channel",
        external_account_id="mock-ext-1",
        secret_ref="mock_token",
        scopes=["mock.publish"],
        actor="owner",
    )
    if opt_in:
        publishing.set_automatic(
            db, "mock", enabled=True, actor="owner", confirm=True, reason="E2E test channel"
        )
    return account


# -- MB8-02: executor -------------------------------------------------------


def test_start_run_executes_to_owner_approval_and_records_every_stage(env, db):
    result = _run_to_approval(db, env)
    run = result["run"]
    assert result["created"] is True
    assert run["status"] == "awaiting_approval"
    assert result["waiting"] is True
    assert result["executed"] == [
        "discover",
        "score",
        "research",
        "verify",
        "ideate",
        "draft",
        "media",
        "quality_check",
        "approval",
    ]
    stages = _stages(run)
    for key in ("discover", "score", "research", "verify", "ideate", "draft", "media", "quality_check"):
        assert stages[key]["status"] == "done", key
        assert stages[key]["attempts"] == 1
        assert stages[key]["started_at"] and stages[key]["finished_at"]
    assert stages["approval"]["status"] == "waiting"
    assert stages["approval"]["output"]["waiting_for"] == "owner"
    for key in ("schedule", "publish", "analytics"):
        assert stages[key]["status"] == "pending"
        assert stages[key]["attempts"] == 0
    assert run["stage_summary"] == {"done": 8, "waiting": 1, "pending": 3}

    context = _context(run)
    assert context["topic_id"]
    assert context["campaign_id"]
    assert context["brief_item_id"]
    assert len(context["script_item_ids"]) == 3
    assert len(context["media_asset_ids"]) == 1
    assert len(context["claim_ids"]) >= 1
    assert campaigns.get_campaign(db, context["campaign_id"])["state"] == "AWAITING_CAMPAIGN_APPROVAL"

    store = ContentStore(db)
    assert store.get(context["dossier_item_id"])["kind"] == "analysis"
    assert store.get(context["brief_item_id"])["kind"] == "brief"
    for sid in context["script_item_ids"]:
        assert store.get(sid) is not None

    asset = library.get_asset(db, context["media_asset_ids"][0])
    assert asset["status"] == "ready"
    assert asset["provider"] == "local"
    assert (int(asset["width"]), int(asset["height"])) == (1200, 630)
    path = Path(asset["path"])
    assert path.is_file()
    assert path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

    ledger = EvidenceLedger(db)
    claims = ledger.claims_for(context["dossier_item_id"])
    assert len(claims) == len(context["claim_ids"])
    assert all(claim["status"] for claim in claims)

    rows = db.execute(
        "SELECT stage, agent, status, cost_inr FROM agent_runs ORDER BY agent_run_id"
    ).fetchall()
    assert [row["stage"] for row in rows] == [
        "discover",
        "score",
        "research",
        "verify",
        "ideate",
        "draft",
        "media",
        "quality_check",
    ]
    assert {row["status"] for row in rows} == {"ok"}
    assert {float(row["cost_inr"]) for row in rows} == {0.0}
    assert [row["agent"] for row in rows] == [
        "Researcher",
        "Strategist",
        "Researcher",
        "Verifier",
        "Strategist",
        "Writer",
        "Designer",
        "Editor",
    ]

    budget_log = run["detail"]["budget"]
    assert [entry["stage"] for entry in budget_log] == ["research", "verify", "ideate", "draft"]
    assert all(entry["allowed"] for entry in budget_log)
    assert all(entry["estimated_inr"] == 0.0 for entry in budget_log)
    assert audit.verify_chain(db)["ok"] is True


def test_second_press_returns_the_active_run_instead_of_stacking(env, db):
    first = _run_to_approval(db, env)
    second = newsroom.start_newsroom_run(db, settings=env, input=dict(TOPIC_INPUT))
    assert second["created"] is False
    assert second["run"]["run_id"] == first["run"]["run_id"]
    assert second["executed"] == []
    assert db.execute("SELECT COUNT(*) FROM workflow_runs").fetchone()[0] == 1
    created = newsroom.create_run(db, input=dict(TOPIC_INPUT))
    assert created["created"] is False and created["run"]["run_id"] == first["run"]["run_id"]


def test_approval_stage_waits_and_never_approves_for_the_owner(env, db):
    first = _run_to_approval(db, env)
    run_id = first["run"]["run_id"]
    again = newsroom.execute_run(db, run_id, settings=env, now="2026-12-17T02:10:00+00:00")
    assert again["status"] == "awaiting_approval"
    assert again["executed"] == ["approval"]
    stages = _stages(again["run"])
    assert stages["approval"]["status"] == "waiting"
    assert stages["approval"]["attempts"] == 2
    context = _context(again["run"])
    assert approval.verify_approval(db, context["campaign_id"])["valid"] is False
    assert campaigns.get_campaign(db, context["campaign_id"])["state"] == "AWAITING_CAMPAIGN_APPROVAL"
    assert publishing.list_publications(db) == []

    _freeze(db, context)
    resumed = newsroom.execute_run(db, run_id, settings=env, now=NOW_BEFORE_DUE)
    stages = _stages(resumed["run"])
    assert stages["approval"]["status"] == "done"
    assert stages["approval"]["output"]["verified"] is True
    assert stages["schedule"]["status"] == "done"
    assert stages["publish"]["status"] == "blocked"
    assert "not due" in stages["publish"]["error"]
    assert resumed["status"] == "blocked"
    assert publishing.list_publications(db)[0]["state"] == "scheduled"


def test_publish_blocks_until_due_opted_in_and_unpaused(env, db):
    first = _run_to_approval(db, env, max_attempts=5)
    run_id = first["run"]["run_id"]
    context = _context(first["run"])
    _freeze(db, context)
    _mock_channel(db, env, opt_in=False)
    adapter = publishing.MockAdapter(outcome="accepted")
    publishing.register_adapter("mock", adapter)

    blocked = newsroom.execute_run(db, run_id, settings=env, now=NOW_BEFORE_DUE, adapter=adapter)
    publish_stage = _stages(blocked["run"])["publish"]
    assert blocked["status"] == "blocked"
    assert publish_stage["status"] == "blocked"
    assert "not due" in publish_stage["error"]
    assert len(adapter.sent) == 0

    second = newsroom.retry_run(db, run_id, settings=env, now=NOW_DUE, adapter=adapter)
    publish_stage = _stages(second["run"])["publish"]
    assert second["status"] == "blocked"
    assert publish_stage["status"] == "blocked"
    assert "not opted in" in publish_stage["error"]
    assert len(adapter.sent) == 0
    assert publishing.list_publications(db)[0]["state"] == "scheduled"

    publishing.set_automatic(db, "mock", enabled=True, actor="owner", confirm=True, reason="test")
    publishing.pause_control(db, actor="owner", reason="hold everything")
    third = newsroom.retry_run(db, run_id, settings=env, now=NOW_DUE, adapter=adapter)
    publish_stage = _stages(third["run"])["publish"]
    assert third["status"] == "blocked"
    assert publish_stage["status"] == "blocked"
    assert "master pause" in publish_stage["error"]
    assert len(adapter.sent) == 0

    publishing.resume_control(db, actor="owner", reason="release")
    final = newsroom.retry_run(db, run_id, settings=env, now=NOW_DUE, adapter=adapter)
    stages = _stages(final["run"])
    assert final["status"] == "completed"
    assert stages["publish"]["status"] == "done"
    assert stages["publish"]["output"]["outcome"] == "published"
    assert stages["publish"]["output"]["verified"] is True
    assert len(adapter.sent) == 1
    assert stages["analytics"]["status"] == "done"
    analytics_out = stages["analytics"]["output"]
    assert analytics_out["observations"] == 0
    assert analytics_out["missing"] is True
    assert "missing, not zero" in analytics_out["note"]
    assert campaigns.get_campaign(db, context["campaign_id"])["state"] == "COMPLETED"


def test_scheduled_trigger_is_recorded_on_the_run(env, db):
    result = newsroom.start_newsroom_run(
        db, settings=env, input=dict(TOPIC_INPUT), trigger="schedule", now=NOW_START
    )
    assert result["created"] is True
    assert result["run"]["trigger"] == "schedule"
    assert result["run"]["status"] == "awaiting_approval"


# -- MB8-01 enforcement inside the executor --------------------------------


def test_disabled_agent_refuses_its_stage_and_retry_runs_after_reenable(env, db):
    agents.ensure_agents(db)
    agents.set_enabled(db, "Writer", False, actor="owner", reason="test")
    first = _run_to_approval(db, env)
    run = first["run"]
    assert run["status"] == "failed"
    stages = _stages(run)
    assert stages["ideate"]["status"] == "done"
    assert stages["draft"]["status"] == "failed"
    assert "Writer is disabled" in stages["draft"]["error"]
    assert stages["draft"]["attempts"] == 1
    assert stages["media"]["status"] == "pending"
    row = db.execute(
        "SELECT status, error, cost_inr FROM agent_runs WHERE stage = 'draft'"
    ).fetchone()
    assert row["status"] == "error"
    assert "disabled" in row["error"]
    assert float(row["cost_inr"]) == 0.0
    assert campaigns.get_campaign(db, _context(run)["campaign_id"])["state"] == "EDITORIAL_READY"

    agents.set_enabled(db, "Writer", True, actor="owner", reason="back on")
    second = newsroom.retry_run(db, run["run_id"], settings=env, now="2026-12-17T02:30:00+00:00")
    stages = _stages(second["run"])
    assert second["status"] == "awaiting_approval"
    assert stages["draft"]["status"] == "done"
    assert stages["draft"]["attempts"] == 2
    assert agents.get_agent(db, "Writer")["stats"]["runs"] >= 2


def test_agent_without_the_stage_scope_is_refused(env, db):
    agents.ensure_agents(db)
    agents.update_agent(db, "Writer", actor="owner", scopes=["ideas.propose"])
    result = _run_to_approval(db, env)
    run = result["run"]
    stages = _stages(run)
    assert run["status"] == "failed"
    assert stages["draft"]["status"] == "failed"
    assert "Writer may not call content.draft" in stages["draft"]["error"]
    assert agents.get_agent(db, "Writer")["scopes"] == ["ideas.propose"]


def test_budget_hard_stop_blocks_before_a_model_stage(env, db, monkeypatch):
    original = newsroom.budget.decide

    def refused(connection, *, estimated_inr=0.0, actor="automation", month=None):
        real = original(connection, estimated_inr=estimated_inr, actor=actor, month=month)
        return budget.Decision(
            False,
            "refuse",
            actor,
            real.spent_inr,
            real.projected_inr,
            real.ceiling_inr,
            0.0,
            "INR 800.00 would reach the automation stop of INR 800",
        )

    monkeypatch.setattr(newsroom.budget, "decide", refused)
    result = _run_to_approval(db, env)
    run = result["run"]
    assert run["status"] == "blocked"
    stages = _stages(run)
    assert stages["discover"]["status"] == "done"
    assert stages["score"]["status"] == "done"
    assert stages["research"]["status"] == "blocked"
    assert stages["research"]["error"].startswith("AI budget refuses automation before research")
    assert stages["research"]["output"]["budget"]["allowed"] is False
    assert run["detail"]["budget"][-1]["stage"] == "research"
    assert run["detail"]["budget"][-1]["allowed"] is False
    assert db.execute("SELECT COUNT(*) FROM content_items WHERE kind = 'analysis'").fetchone()[0] == 0

    monkeypatch.setattr(newsroom.budget, "decide", original)
    resumed = newsroom.retry_run(db, run["run_id"], settings=env, now="2026-12-17T02:30:00+00:00")
    stages = _stages(resumed["run"])
    assert resumed["status"] == "awaiting_approval"
    assert stages["research"]["status"] == "done"
    assert stages["research"]["attempts"] == 2


def test_unknown_topic_fails_the_discover_stage_honestly(env, db):
    result = newsroom.start_newsroom_run(
        db, settings=env, input={"topic_id": "top_missing"}, now=NOW_START
    )
    run = result["run"]
    assert run["status"] == "failed"
    stages = _stages(run)
    assert stages["discover"]["status"] == "failed"
    assert "no topic top_missing" in stages["discover"]["error"]
    assert stages["score"]["status"] == "pending"
    assert stages["score"]["attempts"] == 0
    assert db.execute("SELECT COUNT(*) FROM workflow_runs WHERE status = 'failed'").fetchone()[0] == 1


def test_failed_stage_retries_are_capped_and_force_is_an_owner_override(env, db):
    calls = {"n": 0}

    def flaky(conn, context, stage):
        if stage == "quality_check":
            calls["n"] += 1
            if calls["n"] <= 3:
                raise RuntimeError("transient quality checklist outage")

    first = _run_to_approval(db, env, before_stage=flaky, max_attempts=3)
    run_id = first["run"]["run_id"]
    assert first["status"] == "failed"
    stages = _stages(first["run"])
    assert stages["quality_check"]["status"] == "failed"
    assert "transient quality checklist outage" in stages["quality_check"]["error"]

    second = newsroom.retry_run(
        db, run_id, settings=env, now="2026-12-17T02:30:00+00:00", before_stage=flaky
    )
    stages = _stages(second["run"])
    assert second["status"] == "failed"
    assert stages["quality_check"]["attempts"] == 2

    third = newsroom.retry_run(
        db, run_id, settings=env, now="2026-12-17T02:30:00+00:00", before_stage=flaky
    )
    stages = _stages(third["run"])
    assert third["status"] == "failed"
    assert stages["quality_check"]["attempts"] == 3

    with pytest.raises(newsroom.NewsroomError) as caught:
        newsroom.retry_run(
            db, run_id, settings=env, now="2026-12-17T02:30:00+00:00", before_stage=flaky
        )
    assert caught.value.code == "attempts_exhausted"
    assert "3 of 3 attempts" in str(caught.value)

    forced = newsroom.retry_run(
        db,
        run_id,
        settings=env,
        now="2026-12-17T02:30:00+00:00",
        before_stage=flaky,
        force=True,
    )
    stages = _stages(forced["run"])
    assert forced["status"] == "awaiting_approval"
    assert stages["quality_check"]["status"] == "done"
    assert stages["quality_check"]["attempts"] == 4
    assert audit.verify_chain(db)["ok"] is True


# -- MB8-02: the §12 acceptance matrix, one end-to-end run ------------------


def test_e2e_matrix_13_steps_with_mock_adapter_timeout_after_accept(env, db):
    ledger = EvidenceLedger(db)
    steps: dict[str, object] = {}

    def attach_evidence(conn, context, stage):
        if stage != "quality_check":
            return
        # Pick a material claim with no legal identifier in its wording: the dossier item
        # has no stored event_sources corpus yet, so an identifier could only be
        # "unchecked" there. A verbatim, quote-checked citation then decides the status.
        claim_id = ""
        text = ""
        for candidate in context["claim_ids"]:
            claim = ledger.claim(str(candidate)) or {}
            wording = str(claim.get("text") or "")
            if wording and not identifiers.extract(wording):
                claim_id, text = str(candidate), wording
                break
        assert claim_id and text
        citation = ledger.add_citation(
            "https://example.test/judgment/environmental-penalties",
            title="Judgment on environmental penalties",
            source="Example Law Reporter",
            quote=text,
            locator="para 4",
            source_text="Court record. " + text + " End of record.",
        )
        link = ledger.link(
            claim_id=claim_id,
            citation_id=str(citation["citation_id"]),
            support="supports",
            quote=text,
            locator="para 4",
            method="exact-text-match",
        )
        outcome = ledger.verify_claim(claim_id)
        steps["evidence"] = {
            "claim_id": claim_id,
            "citation_id": str(citation["citation_id"]),
            "linked": bool(link),
            "status": outcome.get("status"),
        }

    # steps 1, 2, 4, 5, 6, 7 — and step 3 via the hook before the quality check
    first = _run_to_approval(db, env, before_stage=attach_evidence)
    run = first["run"]
    assert run["status"] == "awaiting_approval"
    context = _context(run)
    stages = _stages(run)

    # step 1: discover a permitted test topic
    assert stages["discover"]["output"]["created"] is True
    assert stages["discover"]["output"]["topic_id"] == context["topic_id"]
    # step 2: research dossier
    assert ContentStore(db).get(context["dossier_item_id"])["kind"] == "analysis"
    # step 3: evidence attached to a material claim and verified
    assert steps["evidence"]["status"] == "verified"
    claims = ledger.claims_for(context["dossier_item_id"])
    verified = [claim for claim in claims if claim["status"] == "verified"]
    assert len(verified) >= 1
    assert ledger.links_for(verified[0]["claim_id"])
    assert stages["quality_check"]["output"]["checks"]["claims_verified"] >= 1
    # step 4: editorial brief; step 5: article + platform drafts
    draft_out = stages["draft"]["output"]
    assert draft_out["brief_item_id"] == context["brief_item_id"]
    assert [row["format"] for row in draft_out["scripts"]] == [
        "website_article",
        "linkedin_post",
        "x_thread",
    ]
    # step 6: test media asset
    asset = library.get_asset(db, context["media_asset_ids"][0])
    assert asset["status"] == "ready"
    assert Path(asset["path"]).is_file()
    # step 7: quality checks
    checks = stages["quality_check"]["output"]["checks"]
    assert checks["brief_ready"] is True
    assert checks["scripts"] == 3
    assert checks["media_assets"] == 1
    assert checks["disclosure_required"] is True

    # step 8: the owner approves and freezes the campaign
    frozen = _freeze(db, context)
    assert frozen["campaign"]["state"] == "APPROVED"
    assert campaigns.get_campaign(db, context["campaign_id"])["state"] == "APPROVED"

    # step 9: mock channel opted in, adapter accepts then times out after accepting
    _mock_channel(db, env, opt_in=True)
    adapter = publishing.MockAdapter(outcome="timeout_after_accept")
    publishing.register_adapter("mock", adapter)

    # step 13 setup: a measurable goal and one that has no stored observations
    goal = goals.create_goal(
        db,
        title="Brief clicks this week",
        measurement_source="analytics: website and LinkedIn",
        metric="clicks",
        unit="count",
        goal_type="operational",
        target_value=500,
        actor="owner",
    )
    untouched = goals.create_goal(
        db,
        title="Impressions with no stored data",
        measurement_source="analytics: website",
        metric="impressions",
        unit="count",
        goal_type="operational",
        target_value=500,
        actor="owner",
    )
    assert goal["current_value"] is None
    assert untouched["current_value"] is None

    # step 12 setup: mock analytics arrives before the analytics stage reads the store
    def ingest(conn, ctx, stage):
        if stage != "analytics":
            return
        analytics_store.record(
            db,
            day="2026-12-17",
            metric="clicks",
            value=120,
            source="manual",
            platform="website",
            item_id=ctx["brief_item_id"],
            unit="count",
        )
        analytics_store.record(
            db,
            day="2026-12-17",
            metric="clicks",
            value=30,
            source="manual",
            platform="linkedin",
            item_id=ctx["script_item_ids"][1],
            unit="count",
        )
        steps["ingested"] = True

    resumed = newsroom.execute_run(
        db, run["run_id"], settings=env, adapter=adapter, now=NOW_DUE, before_stage=ingest
    )
    run = resumed["run"]
    stages = _stages(run)
    assert run["status"] == "completed"
    assert resumed["executed"] == ["approval", "schedule", "publish", "analytics"]

    # step 9: scheduled against the mock adapter
    sched = stages["schedule"]["output"]
    assert sched["platform"] == "mock"
    assert sched["state"] == "scheduled"
    assert sched["schedule_tz"] == SCHEDULE_TZ
    assert "04:00:00" in sched["schedule_at"]

    # steps 10-11: accepted then timed out; reconciled through one status lookup, one send
    pub_out = stages["publish"]["output"]
    assert pub_out["outcome"] == "reconciled"
    assert pub_out["sent"] is True
    assert pub_out["verified"] is True
    assert pub_out["attempts"] == 1
    assert len(adapter.sent) == 1
    assert len(adapter.checks) == 1
    publications = publishing.list_publications(db)
    assert len(publications) == 1
    pub = publications[0]
    assert pub["state"] == "published"
    assert pub["verified"] is True
    assert pub["attempts"] == 1
    assert "mock.example.test" in pub["url"]

    # step 12: analytics ingested and read; the stage does not invent numbers
    analytics_out = stages["analytics"]["output"]
    assert steps.get("ingested") is True
    assert analytics_out["observations"] == 2
    assert analytics_out["missing"] is False

    # step 13: the goal measurement is updated from stored observations; the unmeasured
    # goal stays missing, not zero
    assert analytics_out["measurements_recorded"] == 1
    measured = goals.get_goal(db, str(goal["goal_id"]))
    assert measured["current_value"] == 150
    assert len(measured.get("history") or []) >= 1
    still_missing = goals.get_goal(db, str(untouched["goal_id"]))
    assert still_missing["current_value"] is None
    missing_row = [
        row for row in analytics_out["goals"] if row["goal_id"] == str(untouched["goal_id"])
    ][0]
    assert missing_row["recorded"] is False
    assert missing_row["missing"] is True
    assert campaigns.get_campaign(db, context["campaign_id"])["state"] == "COMPLETED"
    assert audit.verify_chain(db)["ok"] is True
