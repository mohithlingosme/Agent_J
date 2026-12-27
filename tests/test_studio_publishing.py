"""Phase 6: publishing and scheduling — MB6-01..MB6-06.

Covers:

* MB6-01: ``publication_records`` schema v8 (tested further in ``test_migrations_v8.py``) and
  planning: a publication captures the frozen approval, content version, disclosures, media,
  schedule in UTC + timezone, a unique idempotency key and a validation report.
* MB6-02: the capability matrix computes six statuses from real rows only —
  not_configured, connected, permission_missing, publishing_unavailable, error, disabled —
  and a placeholder account is never connected. Real platforms have no verified adapter in
  this build and say publishing_unavailable.
* MB6-03: the mock adapter accepts, times out after accepting, loses a post, errors, refuses
  or accepts without an id, and answers status lookups.
* MB6-04: dispatch reconciles a timed-out/5xx attempt through the platform lookup before any
  retry; an accepted-then-timeout post is reconciled with exactly one send, and a failed
  lookup never resends.
* MB6-05: the scheduler enqueues due publications with a timezone-aware schedule, stops on
  the master pause, respects per-platform holds and only runs unattended for channels the
  owner opted in to with confirmation and a reason; the queue worker dispatches jobs.
* MB6-06: manual fallback — the package (text, disclosures, media, instructions, Markdown),
  mark-as-posted with the actor recorded and the record left unverified, and platform
  adapter entries behind recorded official docs links and scopes.
* The JSON API and the ``/studio/publishing`` page: auth, CSRF, validation, read-only GETs.
"""

from __future__ import annotations

import itertools
import re
import sqlite3
from pathlib import Path

import pytest

from lexbrief.admin import auth
from lexbrief.admin.panel import SESSION_COOKIE, create_app
from lexbrief.config import Settings
from lexbrief.content.items import ContentStore
from lexbrief.jobs import JobStore
from lexbrief.storage.migrations import deterministic_id
from lexbrief.storage.repo import connect
from lexbrief.studio import approval, audit, campaigns, publishing, secrets

PASSWORD = "correct horse battery"
HEADLINE = "Supreme Court hearing on environmental penalties"
LEAD = "The court examined how much industry owes when it crosses pollution limits."
HAPPENED = "A bench of two judges heard argument for four hours on how a penalty is calculated."
BODY = "The written order is expected within two weeks and will be watched by every regulated plant."
MATTERS = "The formula decides what the next set of cases will be ordered to pay."
DISCLOSURE = "AI-assisted drafting; reviewed and approved by the editor before publishing."
UTC_AWAITING_CHAIN = (
    "SCORED",
    "RESEARCHING",
    "RESEARCH_VERIFIED",
    "EDITORIAL_READY",
    "DRAFTING",
    "CONTENT_GENERATED",
    "MEDIA_PRODUCTION",
    "QUALITY_CHECK",
    "CAMPAIGN_READY",
    "AWAITING_CAMPAIGN_APPROVAL",
)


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


# -- material --------------------------------------------------------------


_ITEM_SEQ = itertools.count(1)


def _approved_campaign(
    conn,
    *,
    targets=("mock",),
    disclosures=(DISCLOSURE,),
    media_refs=None,
    schedule_at="",
    schedule_tz="",
) -> tuple[str, str, dict]:
    store = ContentStore(conn)
    seq = next(_ITEM_SEQ)
    brief = store.create(
        kind="brief",
        title=HEADLINE,
        domain="law",
        item_id=f"itm_pubtest{seq:04d}",
    )
    store.add_version(
        brief["item_id"],
        headline=HEADLINE,
        lead=LEAD,
        what_happened=HAPPENED,
        body=BODY,
        why_it_matters=MATTERS,
        key_points_json=["Penalties are assessed per violation cycle."],
        caveats_json=["Implementation dates may be extended"],
        author="agent",
    )
    campaign = campaigns.create_campaign(conn, title=f"Environmental penalties hearing {seq}")
    campaign_id = campaign["campaign_id"]
    for target in UTC_AWAITING_CHAIN:
        campaigns.transition_campaign(conn, campaign_id, target)
    frozen = approval.freeze_campaign(
        conn,
        campaign_id,
        content_refs=[{"item_id": brief["item_id"], "version": 1}],
        platform_targets=list(targets),
        disclosures=list(disclosures),
        media_refs=list(media_refs or []),
        schedule_at=schedule_at,
        schedule_tz=schedule_tz,
        actor="owner",
    )
    return campaign_id, str(brief["item_id"]), frozen


def _mock_account(conn, settings, *, name="Mock channel", scopes=("mock.publish",), secret_name="mock_token"):
    if conn.execute("SELECT 1 FROM secret_refs WHERE name = ?", (secret_name,)).fetchone() is None:
        secrets.set_secret(conn, settings, secret_name, "mock-secret-value-123456")
    return publishing.register_account(
        conn,
        platform="mock",
        account_name=name,
        external_account_id="mock-ext-1",
        secret_ref=secret_name,
        scopes=list(scopes),
        actor="owner",
    )


def _planned_mock(env, db, *, schedule_at="2026-12-17T09:30", schedule_tz="Asia/Kolkata", **kwargs):
    campaign_id, item_id, frozen = _approved_campaign(
        db, schedule_at=schedule_at, schedule_tz=schedule_tz, **kwargs
    )
    account = _mock_account(db, env)
    planned = publishing.plan_publication(
        db, campaign_id, platform="mock", schedule_tz=schedule_tz, actor="owner"
    )
    return campaign_id, item_id, account, planned["publication"]


def _audit_actions(conn) -> list[str]:
    return [str(row[0]) for row in conn.execute("SELECT action FROM audit_logs ORDER BY seq")]


# -- MB6-01: planning, frozen package, idempotency ---------------------------


def test_plan_captures_frozen_package_and_is_idempotent(env, db):
    campaign_id, item_id, frozen = _approved_campaign(db, schedule_at="2026-12-17T09:30", schedule_tz="Asia/Kolkata")
    account = _mock_account(db, env)
    planned = publishing.plan_publication(db, campaign_id, platform="mock", actor="owner")
    assert planned["created"] is True
    record = planned["publication"]
    assert record["state"] == "ready"
    assert record["validation_status"] == "valid"
    assert record["campaign_id"] == campaign_id
    assert record["content_item_id"] == item_id and record["content_version"] == 1
    assert record["account_id"] == account["account"]["account_id"]
    assert record["approval_id"] == frozen["approval"]["approval_id"]
    assert record["approval_hash"] == frozen["approval"]["content_hash"]
    assert record["disclosures"] == [DISCLOSURE]
    # Frozen local time 09:30 Asia/Kolkata is 04:00 UTC.
    assert record["schedule_at"] == "2026-12-17T04:00:00+00:00"
    assert record["schedule_tz"] == "Asia/Kolkata"
    assert record["schedule_local"] == "2026-12-17T09:30"
    assert "09:30" in record["schedule_display"]
    assert record["idempotency_key"] == deterministic_id("idem", campaign_id, "mock", item_id, 1)
    assert record["external_id"] == "" and record["url"] == "" and record["attempts"] == 0
    assert any(c["id"] == "channel" and c["ok"] for c in record["validation"]["checks"])

    again = publishing.plan_publication(db, campaign_id, platform="mock", actor="owner")
    assert again["created"] is False
    assert again["publication"]["publication_id"] == record["publication_id"]
    assert len(publishing.list_publications(db)) == 1
    assert "publishing.publication.planned" in _audit_actions(db)

    # A custom idempotency key is validated and a second key is a second row.
    with pytest.raises(publishing.PublishingError) as short:
        publishing.plan_publication(db, campaign_id, platform="mock", idempotency_key="short")
    assert short.value.code == "validation"
    second = publishing.plan_publication(
        db, campaign_id, platform="mock", idempotency_key="manual:mock:second-0001"
    )
    assert second["created"] is True
    assert second["publication"]["publication_id"] != record["publication_id"]
    assert len(publishing.list_publications(db)) == 2


def test_plan_refuses_unapproved_campaign_and_flags_wrong_target(env, db):
    campaign_id, _item, _frozen = _approved_campaign(db, targets=("mock",))
    # Plan for a platform the approval did not freeze: stored as needs_correction.
    wrong = publishing.plan_publication(db, campaign_id, platform="linkedin")
    assert wrong["publication"]["state"] == "needs_correction"
    assert wrong["publication"]["validation_status"] == "needs_correction"
    assert any("not in the approved platform targets" in err for err in wrong["validation"]["errors"])

    # A campaign that has not been approved cannot have publications planned.
    other = campaigns.create_campaign(db, title="Unapproved campaign")
    with pytest.raises(publishing.PublishingError) as refused:
        publishing.plan_publication(db, other["campaign_id"], platform="mock")
    assert refused.value.code == "invalid_state"
    with pytest.raises(publishing.PublishingError) as missing:
        publishing.plan_publication(db, "cmp_missing", platform="mock")
    assert missing.value.code == "not_found"


def test_plan_rejects_changed_disclosures_media_and_missing_assets(env, db):
    campaign_id, _item, _frozen = _approved_campaign(db, media_refs=[])
    changed = publishing.plan_publication(
        db, campaign_id, platform="mock", disclosures=["Something else entirely"],
        idempotency_key="changed-disclosures-0001",
    )
    assert changed["publication"]["state"] == "needs_correction"
    assert any("disclosures differ" in err for err in changed["validation"]["errors"])

    media = publishing.plan_publication(
        db, campaign_id, platform="mock", media_refs=[{"asset_id": "ast_not_here"}],
        idempotency_key="changed-media-refs-0001",
    )
    errors = " | ".join(media["validation"]["errors"])
    assert "media references differ" in errors
    assert "ast_not_here" in errors


def test_validation_rejects_missing_schedule_format(env, db):
    campaign_id, _item, _frozen = _approved_campaign(db)
    bad = publishing.plan_publication(
        db, campaign_id, platform="mock", schedule_at="2026-12-17T09:30", schedule_tz="Mars/Olympus",
        idempotency_key="bad-timezone-key-0001",
    )
    assert bad["publication"]["state"] == "needs_correction"
    assert any("schedule could not be read" in err for err in bad["validation"]["errors"])


# -- MB6-02: capability matrix -----------------------------------------------


def test_capability_matrix_six_statuses_and_placeholder_never_connected(env, db):
    # 1. not_configured: no account at all.
    matrix = publishing.capability_matrix(db)
    assert len(matrix["platforms"]) == 8
    assert matrix["connected"] == [] and matrix["any_connected"] is False
    assert all(info["status"] == "not_configured" for info in matrix["platforms"].values())
    assert matrix["counts"]["not_configured"] == 8
    assert matrix["master_paused"] is False

    # Placeholder account (no credential reference) is never connected.
    placeholder = publishing.register_account(
        db, platform="linkedin", account_name="Placeholder page", actor="owner"
    )
    assert placeholder["account"]["status"] == "not_configured"
    assert placeholder["capability"]["status"] == "not_configured"
    assert any("no credential reference" in r for r in placeholder["capability"]["reasons"])

    secrets.set_secret(db, env, "linkedin_token", "linkedin-secret-value-123456")

    # 2. permission_missing: active secret, missing scopes.
    partial = publishing.register_account(
        db,
        platform="linkedin",
        account_name="LinkedIn member",
        secret_ref="linkedin_token",
        scopes=["openid"],
        actor="owner",
    )
    assert partial["capability"]["status"] == "permission_missing"
    assert partial["capability"]["missing_scopes"] == ["w_member_social"]

    # 3. publishing_unavailable: active secret and every scope, but no verified adapter.
    linkedin = publishing.register_account(
        db,
        platform="linkedin",
        account_name="LinkedIn member",
        secret_ref="linkedin_token",
        scopes=["w_member_social", "openid"],
        actor="owner",
    )
    assert linkedin["capability"]["status"] == "publishing_unavailable"
    assert linkedin["capability"]["adapter_implemented"] is False
    assert linkedin["capability"]["docs_url"].startswith("https://learn.microsoft.com/")

    # 4. connected: only the mock platform, with active secret, scope and a passing probe.
    mock = _mock_account(db, env)
    assert mock["capability"]["status"] == "connected"
    matrix = publishing.capability_matrix(db)
    assert matrix["connected"] == ["mock"]
    assert matrix["any_connected"] is True
    assert matrix["platforms"]["linkedin"]["status"] == "publishing_unavailable"
    assert matrix["platforms"]["mock"]["adapter_implemented"] is True

    # 5. error: the adapter's own probe reports a failure, stored on the row.
    publishing.register_adapter(
        "mock", publishing.MockAdapter(probe_error="mock probe refused the credential")
    )
    failed = publishing.refresh_capability(db, "mock", actor="owner")
    assert failed["status"] == "error"
    assert any("mock probe refused" in r for r in failed["reasons"])
    stored = publishing.capability_matrix(db)
    assert stored["platforms"]["mock"]["status"] == "error"
    publishing.reset_adapters()
    # The stored failure stays visible until a real check clears it.
    assert publishing.capability_matrix(db)["platforms"]["mock"]["status"] == "error"
    recovered = publishing.refresh_capability(db, "mock", actor="owner")
    assert recovered["status"] == "connected"

    # 6. disabled: owner disables the account; capability says Disabled.
    mock_id = mock["account"]["account_id"]
    disabled = publishing.disable_account(db, mock_id, actor="owner", reason="channel under review")
    assert disabled["status"] == "disabled"
    matrix = publishing.capability_matrix(db)
    assert matrix["platforms"]["mock"]["status"] == "disabled"
    assert "disabled by owner" in matrix["platforms"]["mock"]["reasons"][0]
    assert "channel under review" in matrix["platforms"]["mock"]["reasons"][0]
    # Re-registration cannot silently undo a disable.
    publishing.register_account(
        db, platform="mock", account_name="Mock channel", external_account_id="mock-ext-1",
        secret_ref="mock_token", scopes=["mock.publish"], actor="owner",
    )
    assert publishing.capability_matrix(db)["platforms"]["mock"]["status"] == "disabled"
    enabled = publishing.enable_account(db, mock_id, actor="owner")
    assert enabled["capability"]["status"] == "connected"
    assert publishing.capability_matrix(db)["platforms"]["mock"]["status"] == "connected"

    # Every one of the six statuses was observed in this test.
    assert set(publishing.CAPABILITY_STATUSES) == {
        "not_configured", "connected", "permission_missing",
        "publishing_unavailable", "error", "disabled",
    }
    assert set(publishing.STATUS_LABELS) == set(publishing.CAPABILITY_STATUSES)


def test_matrix_read_only_and_revoked_secret_shows_without_writing(env, db):
    campaign_id, _item, _frozen = _approved_campaign(db)
    account = _mock_account(db, env)
    assert account["capability"]["status"] == "connected"
    before_audit = db.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0]
    before_rows = db.execute("SELECT COUNT(*) FROM social_accounts").fetchone()[0]
    matrix = publishing.capability_matrix(db)
    assert matrix["refreshed"] is False
    assert db.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0] == before_audit
    assert db.execute("SELECT COUNT(*) FROM social_accounts").fetchone()[0] == before_rows

    secrets.delete_secret(db, env, "mock_token", actor="owner")
    read_only = publishing.capability_matrix(db)
    assert read_only["platforms"]["mock"]["status"] == "not_configured"
    assert read_only["platforms"]["mock"]["secret_state"] == "revoked"
    assert db.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0] == before_audit + 1  # revoke only

    refreshed = publishing.capability_matrix(db, refresh=True, actor="owner")
    assert refreshed["refreshed"] is True
    assert "publishing.capability.checked" in _audit_actions(db)


# -- owner controls ----------------------------------------------------------


def test_controls_pause_resume_and_automatic_opt_in(env, db):
    with pytest.raises(publishing.PublishingError) as no_actor:
        publishing.pause_control(db, actor="")
    assert no_actor.value.code == "missing_actor"

    state = publishing.pause_control(db, actor="owner", reason="breaking news check")
    assert state["paused"] is True and state["reason"] == "breaking news check"
    assert "master pause is on" in state["summary"]
    gate = publishing.check_gate(db, "mock")
    assert gate["allowed"] is False and gate["kind"] == "paused" and gate["master"] is True
    assert "breaking news check" in gate["why"]
    row = db.execute("SELECT paused FROM publish_controls WHERE platform = '*'").fetchone()
    assert int(row[0]) == 1

    # Per-platform hold while the master is clear.
    publishing.resume_control(db, actor="owner", reason="checked")
    state = publishing.pause_control(db, platform="linkedin", actor="owner", reason="review")
    assert state["paused"] is False
    assert "linkedin" in state["blocked_platforms"]
    assert publishing.check_gate(db, "linkedin")["allowed"] is False
    assert publishing.check_gate(db, "mock")["allowed"] is True
    publishing.resume_control(db, platform="linkedin", actor="owner", reason="clear")

    # Unattended opt-in needs confirmation and a written reason.
    with pytest.raises(publishing.PublishingError) as no_confirm:
        publishing.set_automatic(db, "mock", enabled=True, actor="owner", reason="want it")
    assert no_confirm.value.code == "needs_confirmation"
    with pytest.raises(publishing.PublishingError) as no_reason:
        publishing.set_automatic(db, "mock", enabled=True, actor="owner", confirm=True)
    assert no_reason.value.code == "needs_reason"
    assert publishing.wants_automatic(db, "mock") is False

    state = publishing.set_automatic(
        db, "mock", enabled=True, actor="owner", confirm=True,
        reason="owner approves unattended mock runs",
    )
    assert state["platforms"]["mock"]["automatic"] is True
    assert "mock" in state["automatic_platforms"]
    assert publishing.wants_automatic(db, "mock") is True
    # Pausing a platform keeps its automatic flag; resuming keeps it too.
    state = publishing.pause_control(db, platform="mock", actor="owner", reason="hold")
    assert state["platforms"]["mock"]["automatic"] is True
    state = publishing.resume_control(db, platform="mock", actor="owner", reason="release")
    assert state["platforms"]["mock"]["automatic"] is True
    state = publishing.set_automatic(db, "mock", enabled=False, actor="owner", reason="opt out")
    assert state["platforms"]["mock"]["automatic"] is False
    actions = _audit_actions(db)
    # Two successful changes (opt in, opt out); the refused attempts never audit.
    assert actions.count("publishing.controls.automatic") == 2
    assert "publishing.controls.paused" in actions and "publishing.controls.resumed" in actions


# -- MB6-03/04: mock adapter and reconciliation ------------------------------


def test_dispatch_accept_publishes_with_platform_id(env, db):
    campaign_id, _item, account, record = _planned_mock(env, db)
    adapter = publishing.get_adapter("mock")
    result = publishing.dispatch_publication(db, record["publication_id"], actor="owner")
    assert result["outcome"] == "published" and result["sent"] is True
    pub = result["publication"]
    assert pub["state"] == "published"
    assert pub["verified"] is True and pub["attempts"] == 1
    assert pub["external_id"] == adapter.posts[pub["idempotency_key"]]["external_id"]
    assert pub["url"].startswith("https://mock.example.test/posts/")
    assert pub["error"] == "" and pub["recovery"] == ""
    assert len(adapter.sent) == 1
    sent = adapter.sent[0]
    assert sent["headline"] == HEADLINE and sent["body"] == BODY
    assert sent["disclosures"] == [DISCLOSURE]
    assert sent["approval_id"] == pub["approval_id"]
    assert campaigns.get_campaign(db, campaign_id)["state"] == "PUBLISHED"
    assert "publishing.publication.published" in _audit_actions(db)
    assert audit.verify_chain(db)["ok"] is True

    # Dispatching again never resends.
    again = publishing.dispatch_publication(db, record["publication_id"], actor="owner")
    assert again["outcome"] == "already_published" and again["sent"] is False
    assert len(adapter.sent) == 1


def test_timeout_after_accept_reconciles_without_second_send(env, db):
    campaign_id, _item, _account, record = _planned_mock(env, db)
    adapter = publishing.MockAdapter(outcome="timeout_after_accept")
    publishing.register_adapter("mock", adapter)
    result = publishing.dispatch_publication(db, record["publication_id"], actor="owner")
    assert result["outcome"] == "reconciled" and result["sent"] is True
    pub = result["publication"]
    assert pub["state"] == "published" and pub["verified"] is True
    assert pub["attempts"] == 1
    assert pub["external_id"] == adapter.posts[pub["idempotency_key"]]["external_id"]
    assert "status lookup found" in pub["verify_detail"]
    assert len(adapter.sent) == 1
    assert len(adapter.checks) == 1
    assert campaigns.get_campaign(db, campaign_id)["state"] == "PUBLISHED"
    actions = _audit_actions(db)
    assert actions.count("publishing.publication.attempt") == 1
    assert "publishing.publication.reconciled" in actions
    assert "publishing.publication.published" not in actions


def test_timeout_lost_fails_then_retry_looks_up_and_sends_once_more(env, db):
    _campaign, _item, _account, record = _planned_mock(env, db)
    adapter = publishing.MockAdapter(outcome="timeout_lost")
    publishing.register_adapter("mock", adapter)
    first = publishing.dispatch_publication(db, record["publication_id"], actor="owner")
    assert first["outcome"] == "timeout_unresolved" and first["sent"] is True
    pub = first["publication"]
    assert pub["state"] == "failed" and pub["attempts"] == 1
    assert pub["external_id"] == "" and pub["verified"] is False
    assert pub["recovery"] == publishing.RECOVERY_TIMEOUT
    assert "no retry was attempted" in pub["error"]
    assert len(adapter.sent) == 1 and len(adapter.checks) == 1

    # A second dispatch asks the platform first (not found), then sends again.
    adapter.outcome = "accepted"
    second = publishing.dispatch_publication(db, record["publication_id"], actor="owner")
    assert second["outcome"] == "published" and second["sent"] is True
    pub = second["publication"]
    assert pub["state"] == "published" and pub["attempts"] == 2
    assert pub["external_id"] and pub["verified"] is True
    assert len(adapter.sent) == 2
    assert len(adapter.checks) == 2


def test_failed_status_lookup_never_resends_and_recovers_later(env, db):
    _campaign, _item, _account, record = _planned_mock(env, db)
    adapter = publishing.MockAdapter(outcome="timeout_after_accept")
    publishing.register_adapter("mock", adapter)
    adapter.check_error = "status endpoint timed out"
    first = publishing.dispatch_publication(db, record["publication_id"], actor="owner")
    assert first["outcome"] == "check_failed" and first["sent"] is True
    pub = first["publication"]
    assert pub["state"] == "failed" and pub["external_id"] == ""
    assert "status lookup failed" in pub["verify_detail"]
    assert len(adapter.sent) == 1

    # The lookup now answers; the earlier accepted post is reconciled, nothing resent.
    adapter.check_error = ""
    second = publishing.dispatch_publication(db, record["publication_id"], actor="owner")
    assert second["outcome"] == "reconciled" and second["sent"] is False
    pub = second["publication"]
    assert pub["state"] == "published" and pub["verified"] is True
    assert pub["external_id"] == adapter.posts[pub["idempotency_key"]]["external_id"]
    assert pub["attempts"] == 1
    assert len(adapter.sent) == 1


def test_server_error_paths_and_rejected_outcomes(env, db):
    # server_error after accept reconciles.
    _campaign, _item, _account, record = _planned_mock(env, db)
    adapter = publishing.MockAdapter(outcome="server_error_after_accept")
    publishing.register_adapter("mock", adapter)
    result = publishing.dispatch_publication(db, record["publication_id"], actor="owner")
    assert result["outcome"] == "reconciled" and result["publication"]["state"] == "published"
    assert len(adapter.sent) == 1 and result["publication"]["verified"] is True

    # Rejected: failed with recovery text, nothing published.
    other_campaign, _i, _f = _approved_campaign(db)
    other = publishing.plan_publication(
        db, other_campaign, platform="mock", idempotency_key="rejected-case-0001"
    )["publication"]
    rejecting = publishing.MockAdapter(outcome="rejected")
    publishing.register_adapter("mock", rejecting)
    rejected = publishing.dispatch_publication(db, other["publication_id"], actor="owner")
    assert rejected["outcome"] == "failed" and rejected["sent"] is True
    pub = rejected["publication"]
    assert pub["state"] == "failed"
    assert "platform rejected" in pub["error"]
    assert pub["recovery"] == publishing.RECOVERY_REJECTED
    assert pub["external_id"] == ""

    # Accepted without an id is never recorded as published.
    third_campaign, _i2, _f2 = _approved_campaign(db)
    third = publishing.plan_publication(
        db, third_campaign, platform="mock", idempotency_key="no-id-case-0001"
    )["publication"]
    no_id = publishing.MockAdapter(outcome="rejected_no_id")
    publishing.register_adapter("mock", no_id)
    lost = publishing.dispatch_publication(db, third["publication_id"], actor="owner")
    assert lost["outcome"] == "failed" and lost["sent"] is True
    pub = lost["publication"]
    assert pub["state"] == "failed" and pub["verified"] is False
    assert pub["external_id"] == ""
    assert pub["recovery"] == publishing.RECOVERY_NO_ID
    assert "without a publication id" in pub["error"]


def test_approval_invalidation_blocks_dispatch_schedule_and_mark_posted(env, db):
    campaign_id, _item, _account, record = _planned_mock(env, db)
    adapter = publishing.get_adapter("mock")
    approval.invalidate_active(db, campaign_id, reason="content edited after approval", actor="owner")

    blocked = publishing.dispatch_publication(db, record["publication_id"], actor="owner")
    assert blocked["outcome"] == "blocked" and blocked["sent"] is False
    pub = blocked["publication"]
    assert pub["state"] == "needs_correction"
    assert pub["recovery"] == publishing.RECOVERY_APPROVAL
    assert "approval is no longer valid" in pub["error"]
    assert "publishing.publication.blocked" in _audit_actions(db)
    assert adapter.sent == []

    with pytest.raises(publishing.PublishingError) as no_approval:
        publishing.schedule_publication(
            db, record["publication_id"], schedule_at="2026-12-17T09:30", schedule_tz="Asia/Kolkata"
        )
    assert no_approval.value.code == "approval_required"
    with pytest.raises(publishing.PublishingError) as manual_blocked:
        publishing.mark_posted(
            db, record["publication_id"], actor="owner", url="https://example.test/post"
        )
    assert manual_blocked.value.code == "approval_required"
    with pytest.raises(publishing.PublishingError) as no_package:
        publishing.manual_package(db, record["publication_id"])
    assert no_package.value.code == "approval_required"


# -- scheduling --------------------------------------------------------------


def test_schedule_converts_timezone_and_advances_campaign(env, db):
    campaign_id, _item, _account, planned = _planned_mock(env, db, schedule_at="", schedule_tz="")
    pub_id = planned["publication_id"]
    assert planned["state"] == "ready" and planned["schedule_at"] == ""

    with pytest.raises(publishing.PublishingError) as naive:
        publishing.schedule_publication(db, pub_id, schedule_at="2026-12-17T09:30")
    assert naive.value.code == "validation" and "timezone" in str(naive.value)
    with pytest.raises(publishing.PublishingError) as missing_time:
        publishing.schedule_publication(db, pub_id)
    assert missing_time.value.code == "validation"
    with pytest.raises(publishing.PublishingError) as bad_tz:
        publishing.schedule_publication(
            db, pub_id, schedule_at="2026-12-17T09:30", schedule_tz="Mars/Olympus"
        )
    assert bad_tz.value.code == "validation"

    scheduled = publishing.schedule_publication(
        db, pub_id, schedule_at="2026-12-17T09:30", schedule_tz="Asia/Kolkata", actor="owner"
    )
    assert scheduled["state"] == "scheduled"
    assert scheduled["schedule_at"] == "2026-12-17T04:00:00+00:00"
    assert scheduled["schedule_tz"] == "Asia/Kolkata"
    assert scheduled["schedule_local"] == "2026-12-17T09:30"
    assert campaigns.get_campaign(db, campaign_id)["state"] == "SCHEDULED"
    assert "publishing.publication.scheduled" in _audit_actions(db)
    assert "_campaign_move" not in str(scheduled)


def test_schedule_refuses_a_time_that_differs_from_the_frozen_one(env, db):
    campaign_id, _item, _account, planned = _planned_mock(
        env, db, schedule_at="2026-12-17T09:30", schedule_tz="Asia/Kolkata"
    )
    assert planned["schedule_at"] == "2026-12-17T04:00:00+00:00"
    with pytest.raises(publishing.PublishingError) as moved:
        publishing.schedule_publication(
            db, planned["publication_id"], schedule_at="2026-12-18T09:30",
            schedule_tz="Asia/Kolkata",
        )
    assert moved.value.code == "needs_correction"
    assert any("differs from the time frozen" in e for e in moved.value.errors)
    after = publishing.get_publication(db, planned["publication_id"])
    assert after["state"] == "needs_correction"

    # The frozen time itself schedules cleanly.
    campaign_b, _i, _a, planned_b = _planned_mock(
        env, db, schedule_at="2026-12-17T09:30", schedule_tz="Asia/Kolkata"
    )
    scheduled = publishing.schedule_publication(
        db, planned_b["publication_id"], schedule_at="2026-12-17T09:30",
        schedule_tz="Asia/Kolkata",
    )
    assert scheduled["state"] == "scheduled"
    assert campaigns.get_campaign(db, campaign_b)["state"] == "SCHEDULED"


def test_cancel_requires_reason_and_stops_dispatch(env, db):
    _campaign, _item, _account, planned = _planned_mock(env, db)
    with pytest.raises(publishing.PublishingError) as no_reason:
        publishing.cancel_publication(db, planned["publication_id"], actor="owner")
    assert no_reason.value.code == "validation"
    cancelled = publishing.cancel_publication(
        db, planned["publication_id"], actor="owner", reason="source story changed"
    )
    assert cancelled["state"] == "cancelled"
    assert cancelled["detail"]["cancelled"]["actor"] == "owner"
    assert "source story changed" in cancelled["detail"]["cancelled"]["reason"]
    with pytest.raises(publishing.PublishingError) as again:
        publishing.cancel_publication(db, planned["publication_id"], actor="owner", reason="x")
    assert again.value.code == "invalid_state"
    with pytest.raises(publishing.PublishingError) as dispatch_refused:
        publishing.dispatch_publication(db, planned["publication_id"], actor="owner")
    assert dispatch_refused.value.code == "invalid_state"
    assert publishing.get_adapter("mock").sent == []


# -- MB6-05: scheduler and queue ---------------------------------------------


DUE_AFTER = "2026-12-17T04:00:01+00:00"
BEFORE_DUE = "2026-12-17T03:59:00+00:00"


def test_scheduler_master_pause_opt_in_and_queue_with_fake_clock(env, db):
    campaign_id, _item, _account, planned = _planned_mock(env, db)
    pub_id = planned["publication_id"]
    publishing.schedule_publication(db, pub_id, actor="owner")
    assert publishing.due_publications(db, now=BEFORE_DUE) == []
    assert [p["publication_id"] for p in publishing.due_publications(db, now=DUE_AFTER)] == [pub_id]
    assert [p["publication_id"] for p in publishing.upcoming_publications(db, now=BEFORE_DUE)] == [pub_id]

    # Master pause stops the scheduler before anything is due-checked.
    publishing.pause_control(db, actor="owner", reason="morning review")
    paused = publishing.run_scheduler(db, now=DUE_AFTER, actor="system")
    assert paused["paused"] is True and paused["enqueued"] == [] and paused["due"] == 0
    assert "master pause is on" in paused["summary"]
    assert JobStore(db).list(kind=publishing.PUBLISH_JOB_KIND) == []

    # Master clear, but the channel is not opted in: skipped, nothing queued.
    publishing.resume_control(db, actor="owner", reason="clear")
    skipped = publishing.run_scheduler(db, now=DUE_AFTER, actor="system")
    assert skipped["paused"] is False and skipped["due"] == 1
    assert skipped["enqueued"] == []
    assert skipped["skipped"][0]["kind"] == "not_opted_in"
    assert JobStore(db).list(kind=publishing.PUBLISH_JOB_KIND) == []

    # Per-platform hold skips with platform_paused.
    publishing.set_automatic(
        db, "mock", enabled=True, actor="owner", confirm=True, reason="owner approved mock runs"
    )
    publishing.pause_control(db, platform="mock", actor="owner", reason="hold mock")
    held = publishing.run_scheduler(db, now=DUE_AFTER, actor="system")
    assert held["skipped"][0]["kind"] == "platform_paused"
    publishing.resume_control(db, platform="mock", actor="owner", reason="release mock")

    # Opted in: enqueues exactly one deterministic job, and a second pass sees it queued.
    enqueued = publishing.run_scheduler(db, now=DUE_AFTER, actor="system")
    assert enqueued["paused"] is False
    assert len(enqueued["enqueued"]) == 1
    job_id = enqueued["enqueued"][0]["job_id"]
    assert job_id == deterministic_id("jobpub", pub_id)
    job = JobStore(db).get(job_id)
    assert job["kind"] == publishing.PUBLISH_JOB_KIND and job["status"] == "queued"
    assert job["payload"]["publication_id"] == pub_id
    record = publishing.get_publication(db, pub_id)
    assert record["detail"]["job_id"] == job_id
    again = publishing.run_scheduler(db, now=DUE_AFTER, actor="system")
    assert again["already_queued"] == [pub_id] and again["enqueued"] == []
    assert "publishing.publication.enqueued" in _audit_actions(db)

    # The queue worker dispatches the job with the mock adapter.
    drained = publishing.run_publish_queue(db, now=DUE_AFTER, actor="system")
    assert drained["processed"] == 1
    assert drained["outcomes"] == {"published": 1}
    done_job = JobStore(db).get(job_id)
    assert done_job["status"] == "ok"
    assert done_job["result"]["outcome"] == "published"
    record = publishing.get_publication(db, pub_id)
    assert record["state"] == "published" and record["verified"] is True
    assert campaigns.get_campaign(db, campaign_id)["state"] == "PUBLISHED"
    assert len(publishing.get_adapter("mock").sent) == 1


def test_scheduler_skips_a_channel_without_a_verified_adapter(env, db):
    campaign_id, _item, _frozen = _approved_campaign(
        db, targets=("linkedin",), schedule_at="2026-12-18T10:00", schedule_tz="Asia/Kolkata"
    )
    secrets.set_secret(db, env, "linkedin_token", "linkedin-secret-value-123456")
    publishing.register_account(
        db, platform="linkedin", account_name="LinkedIn member", secret_ref="linkedin_token",
        scopes=["w_member_social"], actor="owner",
    )
    planned = publishing.plan_publication(db, campaign_id, platform="linkedin", actor="owner")
    assert planned["publication"]["validation_status"] == "valid"
    channel_check = [c for c in planned["publication"]["validation"]["checks"] if c["id"] == "channel"]
    assert channel_check and channel_check[0]["ok"] is False and channel_check[0]["level"] == "warning"
    assert "manual fallback" in planned["publication"]["validation"]["warnings"][0]
    pub_id = planned["publication"]["publication_id"]
    publishing.schedule_publication(db, pub_id, actor="owner")
    publishing.set_automatic(
        db, "linkedin", enabled=True, actor="owner", confirm=True, reason="owner requested it"
    )
    result = publishing.run_scheduler(db, now="2026-12-18T05:00:00+00:00", actor="system")
    assert result["enqueued"] == []
    assert result["skipped"][0]["kind"] == "channel_not_connected"
    assert "Publishing unavailable" in result["skipped"][0]["reason"]
    assert JobStore(db).list(kind=publishing.PUBLISH_JOB_KIND) == []


def test_enqueue_dispatch_pause_defers_job_until_master_resumes(env, db):
    _campaign, _item, _account, planned = _planned_mock(env, db)
    pub_id = planned["publication_id"]

    publishing.pause_control(db, actor="owner", reason="stop")
    with pytest.raises(publishing.PublishingError) as paused:
        publishing.enqueue_dispatch(db, pub_id, actor="owner")
    assert paused.value.code == "paused"
    publishing.resume_control(db, actor="owner", reason="go")

    first = publishing.enqueue_dispatch(
        db, pub_id, actor="owner", now="2026-12-17T04:00:00+00:00"
    )
    assert first["created"] is True and first["job"]["kind"] == publishing.PUBLISH_JOB_KIND
    second = publishing.enqueue_dispatch(
        db, pub_id, actor="owner", now="2026-12-17T04:00:00+00:00"
    )
    assert second["created"] is False
    assert second["job"]["job_id"] == first["job"]["job_id"]
    job_id = first["job"]["job_id"]
    assert job_id == deterministic_id("jobpub", pub_id)

    # The master pause turns on after enqueue: the worker defers instead of sending.
    publishing.pause_control(db, actor="owner", reason="hold everything")
    deferred = publishing.run_publish_queue(db, now="2026-12-17T04:05:00+00:00", actor="system")
    assert deferred["processed"] == 1 and deferred["outcomes"] == {"paused": 1}
    job = JobStore(db).get(job_id)
    assert job["status"] == "deferred"
    assert publishing.get_publication(db, pub_id)["state"] == "ready"
    assert publishing.get_adapter("mock").sent == []

    # After the master resumes, a later queue pass dispatches the deferred job.
    publishing.resume_control(db, actor="owner", reason="resume")
    later = publishing.run_publish_queue(db, now="2027-01-01T00:00:00+00:00", actor="system")
    assert later["processed"] == 1 and later["outcomes"] == {"published": 1}
    assert JobStore(db).get(job_id)["status"] == "ok"
    assert publishing.get_publication(db, pub_id)["state"] == "published"
    assert len(publishing.get_adapter("mock").sent) == 1


# -- MB6-06: manual fallback and verification --------------------------------


def test_manual_fallback_package_mark_posted_and_unverified_verify(env, db):
    campaign_id, _item, _frozen = _approved_campaign(db, targets=("linkedin",), disclosures=(DISCLOSURE,))
    secrets.set_secret(db, env, "linkedin_token", "linkedin-secret-value-123456")
    account = publishing.register_account(
        db, platform="linkedin", account_name="LinkedIn member", secret_ref="linkedin_token",
        scopes=["w_member_social"], actor="owner",
    )
    planned = publishing.plan_publication(db, campaign_id, platform="linkedin", actor="owner")
    pub_id = planned["publication"]["publication_id"]
    assert planned["publication"]["state"] == "ready"
    assert account["capability"]["status"] == "publishing_unavailable"

    # No verified adapter exists: dispatch refuses honestly and points at the manual fallback.
    unavailable = publishing.dispatch_publication(db, pub_id, actor="owner")
    assert unavailable["outcome"] == "unavailable" and unavailable["sent"] is False
    assert unavailable.get("manual_fallback") is True
    assert "Publishing unavailable" in unavailable["why"]
    assert publishing.get_publication(db, pub_id)["state"] == "ready"
    assert "publishing.publication.attempt" not in _audit_actions(db)

    package = publishing.manual_package(db, pub_id)
    assert package["platform_label"] == "LinkedIn"
    assert package["headline"] == HEADLINE and package["body"] == BODY
    assert package["disclosures"] == [DISCLOSURE]
    assert "No verified publishing adapter" in package["instructions"]
    assert package["approval_is_active"] is True
    markdown = package["markdown"]
    assert markdown.startswith(f"# {HEADLINE}")
    assert "## Required disclosures" in markdown and DISCLOSURE in markdown
    assert "## How to post this manually" in markdown
    assert "platform: LinkedIn" in markdown
    with pytest.raises(publishing.PublishingError) as bad_render:
        publishing.render_manual_package("not a package")
    assert bad_render.value.code == "invalid_request"

    # Mark as posted: actor, reference and URL shape are all required.
    with pytest.raises(publishing.PublishingError) as no_actor:
        publishing.mark_posted(db, pub_id, actor="", url="https://www.linkedin.com/posts/1")
    assert no_actor.value.code == "missing_actor"
    with pytest.raises(publishing.PublishingError) as no_ref:
        publishing.mark_posted(db, pub_id, actor="owner")
    assert no_ref.value.code == "validation"
    with pytest.raises(publishing.PublishingError) as bad_url:
        publishing.mark_posted(db, pub_id, actor="owner", url="ftp://example.test/post")
    assert bad_url.value.code == "validation"

    marked = publishing.mark_posted(
        db, pub_id, actor="owner", url="https://www.linkedin.com/posts/mohithbrief-123",
        note="posted from the phone", now="2026-12-17T05:00:00+00:00",
    )
    assert marked["state"] == "published"
    assert marked["verified"] is False
    assert marked["external_id"] == ""
    assert marked["url"] == "https://www.linkedin.com/posts/mohithbrief-123"
    assert "marked as posted by owner" in marked["verify_detail"]
    assert marked["detail"]["manual"]["actor"] == "owner"
    assert marked["detail"]["manual"]["note"] == "posted from the phone"
    assert campaigns.get_campaign(db, campaign_id)["state"] == "PUBLISHED"
    assert "publishing.publication.marked_posted" in _audit_actions(db)

    # Verify without an adapter never flips a manual record to verified.
    verdict = publishing.verify_publication(db, pub_id, actor="owner")
    assert verdict["checked"] is False and verdict["verified"] is False
    assert "no verified publishing adapter" in verdict["why"]
    assert publishing.get_publication(db, pub_id)["verified"] is False

    with pytest.raises(publishing.PublishingError) as already:
        publishing.mark_posted(db, pub_id, actor="owner", url="https://www.linkedin.com/posts/x")
    assert already.value.code == "invalid_state"


def test_verify_against_mock_lookup_marks_manual_record_verified(env, db):
    _campaign, _item, _account, planned = _planned_mock(env, db)
    pub_id = planned["publication_id"]
    marked = publishing.mark_posted(
        db, pub_id, actor="owner", url="https://mock.example.test/posts/manual-1",
        external_id="mock_manual_1",
    )
    assert marked["state"] == "published" and marked["verified"] is False
    adapter = publishing.get_adapter("mock")
    not_found = publishing.verify_publication(db, pub_id, actor="owner")
    assert not_found["checked"] is True and not_found["verified"] is False
    assert "did not find" in not_found["why"]
    assert publishing.get_publication(db, pub_id)["verified"] is False

    adapter.posts[planned["idempotency_key"]] = {
        "external_id": "mock_manual_1",
        "url": "https://mock.example.test/posts/mock_manual_1",
    }
    found = publishing.verify_publication(db, pub_id, actor="owner")
    assert found["checked"] is True and found["verified"] is True
    assert found["publication"]["verified"] is True
    assert found["publication"]["external_id"] == "mock_manual_1"
    assert "confirmed publication id" in found["detail"]
    assert "publishing.publication.verified" in _audit_actions(db)

    # A failed lookup clears verified rather than keeping a stale tick.
    adapter.check_error = "lookup down"
    failed = publishing.verify_publication(db, pub_id, actor="owner")
    assert failed["checked"] is True and failed["verified"] is False
    assert "status lookup failed" in failed["why"]
    assert publishing.get_publication(db, pub_id)["verified"] is False


def test_platform_catalog_records_docs_and_scopes_without_real_adapters(env, db):
    for name in ("youtube", "linkedin", "instagram", "facebook", "x", "threads", "website"):
        entry = publishing.PLATFORM_CATALOG[name]
        assert entry["docs_url"].startswith("https://")
        assert entry["adapter_implemented"] is False
        assert entry["adapter_note"]
        assert publishing.get_adapter(name) is None
        assert isinstance(entry["required_scopes"], tuple)
    assert publishing.PLATFORM_CATALOG["linkedin"]["required_scopes"] == ("w_member_social",)
    assert "content-publishing" in publishing.PLATFORM_CATALOG["instagram"]["docs_url"]
    assert publishing.PLATFORM_CATALOG["mock"]["adapter_implemented"] is True
    matrix = publishing.capability_matrix(db)
    assert "not been exercised against a live developer app" in matrix["catalog_note"]
    assert matrix["legend"] == publishing.STATUS_LABELS


# -- panel, page and JSON API ------------------------------------------------


def _client(settings: Settings):
    app = create_app(settings)
    app.testing = True
    app.config["STUDIO_ENV_PATH"] = str(Path(settings.data_root) / "studio.env")
    client = app.test_client()
    client.environ_base["REMOTE_ADDR"] = "127.0.0.1"
    return client


def _token(html: str) -> str:
    match = re.search(r'name="csrf" value="([^"]+)"', html)
    assert match, "csrf token missing"
    return match.group(1)


def _login(client, settings: Settings) -> None:
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    page = client.get("/login")
    response = client.post(
        "/login",
        data={"csrf": _token(page.text), "admin_id": "editor", "password": PASSWORD},
    )
    assert response.status_code == 302
    assert client.get_cookie(SESSION_COOKIE) is not None


def _logged_in(monkeypatch, tmp_path):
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
    settings = Settings.from_env()
    client = _client(settings)
    _login(client, settings)
    return settings, client


def _seed_approved(settings: Settings, *, targets=("mock",), schedule_at="2026-12-17T09:30", schedule_tz="Asia/Kolkata"):
    connection = connect(settings.database_file)
    try:
        campaign_id, item_id, frozen = _approved_campaign(
            connection, targets=targets, schedule_at=schedule_at, schedule_tz=schedule_tz
        )
        return campaign_id, item_id, frozen
    finally:
        connection.close()


def _table_counts(settings: Settings) -> dict[str, int]:
    connection = sqlite3.connect(settings.database_file)
    try:
        tables = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        return {
            table: connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            for table in tables
        }
    finally:
        connection.close()


def test_publishing_page_requires_login_and_get_writes_nothing(monkeypatch, tmp_path):
    from html.parser import HTMLParser

    settings, client = _logged_in(monkeypatch, tmp_path)
    anon = _client(settings)
    anonymous = anon.get("/studio/publishing")
    assert anonymous.status_code == 302 and "/login" in anonymous.headers["Location"]

    campaign_id, _item, _frozen = _seed_approved(settings)
    connection = connect(settings.database_file)
    try:
        _mock_account(connection, settings)
        planned = publishing.plan_publication(connection, campaign_id, platform="mock")
        pub_id = planned["publication"]["publication_id"]
    finally:
        connection.close()

    before = _table_counts(settings)
    page = client.get("/studio/publishing")
    assert page.status_code == 200
    assert _table_counts(settings) == before
    text = page.text
    assert "Publishing &amp; Scheduling" in text
    assert "Channel capability" in text
    assert "Mock platform (tests and E2E only)" in text
    assert "Connected" in text and "Not configured" in text
    assert "Publication records" in text
    assert HEADLINE in text
    assert "Publishing" in text  # nav link
    assert "style=" not in text and "<script>" not in text

    class Auditor(HTMLParser):
        def __init__(self):
            super().__init__()
            self.label_for = set()
            self.controls = []
            self.stack = []
            self.positive_tabindex = []

        def handle_starttag(self, tag, attrs):
            values = dict(attrs)
            if tag == "label" and values.get("for"):
                self.label_for.add(values["for"])
            if tag in {"input", "select", "textarea"} and values.get("type") not in {
                "hidden", "submit", "button",
            }:
                self.controls.append(
                    (tag, values.get("id", ""), values.get("aria-label", ""), "label" in self.stack)
                )
            if "tabindex" in values and int(values["tabindex"]) > 0:
                self.positive_tabindex.append(tag)
            if tag not in {"input", "br", "img", "hr", "meta", "link"}:
                self.stack.append(tag)

        def handle_endtag(self, tag):
            for index in range(len(self.stack) - 1, -1, -1):
                if self.stack[index] == tag:
                    del self.stack[index:]
                    break

    auditor = Auditor()
    auditor.feed(page.text)
    assert auditor.positive_tabindex == []
    unlabeled = [
        control for control in auditor.controls
        if not control[2] and not (control[1] and control[1] in auditor.label_for) and not control[3]
    ]
    assert unlabeled == []

    selected = client.get(f"/studio/publishing?pub={pub_id}")
    assert selected.status_code == 200
    assert "Manual package" in selected.text
    assert "Mark as posted" in selected.text
    assert "Download package" in selected.text
    assert "How to post this manually" in selected.text
    assert DISCLOSURE in selected.text

    before = _table_counts(settings)
    download = client.get(f"/studio/publishing/publications/{pub_id}/package")
    assert download.status_code == 200
    assert _table_counts(settings) == before
    assert download.mimetype == "text/markdown"
    assert "attachment" in download.headers["Content-Disposition"]
    assert HEADLINE in download.get_data(as_text=True)
    assert download.headers["X-Content-Type-Options"] == "nosniff"


def test_publishing_page_controls_and_mark_posted_actions(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    campaign_id, _item, _frozen = _seed_approved(settings)
    connection = connect(settings.database_file)
    try:
        _mock_account(connection, settings)
        planned = publishing.plan_publication(connection, campaign_id, platform="mock")
        pub_id = planned["publication"]["publication_id"]
    finally:
        connection.close()
    csrf = _token(client.get("/studio/publishing").text)

    paused = client.post(
        "/studio/publishing/controls/pause", data={"csrf": csrf, "reason": "owner review"}
    )
    assert paused.status_code == 302 and "level=ok" in paused.headers["Location"]
    connection = connect(settings.database_file)
    try:
        assert publishing.controls_state(connection)["paused"] is True
    finally:
        connection.close()
    resumed = client.post(
        "/studio/publishing/controls/resume", data={"csrf": csrf, "reason": "done"}
    )
    assert resumed.status_code == 302 and "level=ok" in resumed.headers["Location"]
    connection = connect(settings.database_file)
    try:
        assert publishing.controls_state(connection)["paused"] is False
    finally:
        connection.close()

    refused = client.post(
        "/studio/publishing/controls/automatic",
        data={"csrf": csrf, "platform": "mock", "enabled": "1", "reason": "try"},
    )
    assert refused.status_code == 302 and "level=error" in refused.headers["Location"]
    opted_in = client.post(
        "/studio/publishing/controls/automatic",
        data={"csrf": csrf, "platform": "mock", "enabled": "1", "confirm": "on", "reason": "reviewed"},
    )
    assert opted_in.status_code == 302 and "level=ok" in opted_in.headers["Location"]
    connection = connect(settings.database_file)
    try:
        assert publishing.wants_automatic(connection, "mock") is True
    finally:
        connection.close()

    # Mark as posted without a reference flashes an error and writes nothing.
    bad = client.post(
        f"/studio/publishing/publications/{pub_id}/mark-posted",
        data={"csrf": csrf, "url": "", "external_id": "", "note": ""},
    )
    assert bad.status_code == 302 and "level=error" in bad.headers["Location"]
    connection = connect(settings.database_file)
    try:
        assert publishing.get_publication(connection, pub_id)["state"] == "ready"
    finally:
        connection.close()

    marked = client.post(
        f"/studio/publishing/publications/{pub_id}/mark-posted",
        data={
            "csrf": csrf,
            "url": "https://mock.example.test/posts/from-page",
            "external_id": "",
            "note": "posted by hand",
        },
    )
    assert marked.status_code == 302 and "level=ok" in marked.headers["Location"]
    connection = connect(settings.database_file)
    try:
        record = publishing.get_publication(connection, pub_id)
        assert record["state"] == "published" and record["verified"] is False
        assert record["detail"]["manual"]["actor"] == "editor"
        assert campaigns.get_campaign(connection, campaign_id)["state"] == "PUBLISHED"
    finally:
        connection.close()

    # Verify from the page: mock has no record for this key, so it stays unverified.
    checked = client.post(
        f"/studio/publishing/publications/{pub_id}/verify", data={"csrf": csrf}
    )
    assert checked.status_code == 302 and "level=warn" in checked.headers["Location"]


def test_publishing_api_auth_csrf_validation_and_flow(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    anon = _client(settings)
    anonymous = anon.get("/studio/api/publishing/capabilities")
    assert anonymous.status_code in (302, 401)

    campaign_id, _item, _frozen = _seed_approved(settings)
    csrf = _token(client.get("/studio/newsroom").text)
    headers = {"X-CSRF-Token": csrf}

    no_csrf = client.post("/studio/api/publishing/controls/pause", json={"reason": "x"})
    assert no_csrf.status_code == 400

    capabilities = client.get("/studio/api/publishing/capabilities").get_json()
    assert capabilities["ok"] is True
    data = capabilities["data"]
    assert len(data["platforms"]) == 8
    assert data["any_connected"] is False
    assert data["platforms"]["mock"]["status"] == "not_configured"
    assert data["master_paused"] is False

    connection = connect(settings.database_file)
    try:
        secrets.set_secret(connection, settings, "mock_token", "mock-secret-value-123456")
    finally:
        connection.close()

    # Placeholder registration: never connected.
    placeholder = client.post(
        "/studio/api/publishing/accounts",
        json={"platform": "mock", "account_name": "Mock placeholder"},
        headers=headers,
    )
    assert placeholder.status_code == 201
    assert placeholder.get_json()["data"]["capability"]["status"] == "not_configured"

    registered = client.post(
        "/studio/api/publishing/accounts",
        json={
            "platform": "mock",
            "account_name": "Mock channel",
            "external_account_id": "mock-ext-1",
            "secret_ref": "mock_token",
            "scopes": ["mock.publish"],
        },
        headers=headers,
    )
    assert registered.status_code == 201
    account = registered.get_json()["data"]["account"]
    assert account["status"] == "connected"
    assert "mock-secret-value-123456" not in registered.get_data(as_text=True)
    account_id = account["account_id"]

    bad_field = client.post(
        "/studio/api/publishing/accounts",
        json={"platform": "mock", "account_name": "x", "extra": 1},
        headers=headers,
    )
    assert bad_field.status_code == 422
    unknown_platform = client.post(
        "/studio/api/publishing/accounts",
        json={"platform": "carrier_pigeon", "account_name": "x"},
        headers=headers,
    )
    assert unknown_platform.status_code == 400

    accounts = client.get("/studio/api/publishing/accounts?platform=mock").get_json()["data"]
    assert accounts["count"] == 2

    disabled = client.post(
        f"/studio/api/publishing/accounts/{account_id}/disable",
        json={"reason": "review"},
        headers=headers,
    )
    assert disabled.status_code == 200
    assert disabled.get_json()["data"]["account"]["status"] == "disabled"
    enabled = client.post(
        f"/studio/api/publishing/accounts/{account_id}/enable", json={}, headers=headers
    )
    assert enabled.status_code == 200
    assert enabled.get_json()["data"]["capability"]["status"] == "connected"

    refreshed = client.post(
        "/studio/api/publishing/capabilities/refresh", json={"platform": "mock"}, headers=headers
    )
    assert refreshed.status_code == 200
    assert refreshed.get_json()["data"]["capability"]["status"] == "connected"
    assert refreshed.get_json()["data"]["matrix"]["connected"] == ["mock"]

    paused = client.post(
        "/studio/api/publishing/controls/pause", json={"reason": "review"}, headers=headers
    )
    assert paused.status_code == 200 and paused.get_json()["data"]["paused"] is True
    assert client.get("/studio/api/publishing/controls").get_json()["data"]["paused"] is True
    resumed = client.post(
        "/studio/api/publishing/controls/resume", json={"reason": "clear"}, headers=headers
    )
    assert resumed.status_code == 200 and resumed.get_json()["data"]["paused"] is False

    no_confirm = client.post(
        "/studio/api/publishing/controls/automatic",
        json={"platform": "mock", "enabled": True, "reason": "want it"},
        headers=headers,
    )
    assert no_confirm.status_code == 422
    assert no_confirm.get_json()["error"]["code"] == "needs_confirmation"
    automatic = client.post(
        "/studio/api/publishing/controls/automatic",
        json={"platform": "mock", "enabled": True, "confirm": True, "reason": "reviewed"},
        headers=headers,
    )
    assert automatic.status_code == 200
    assert "mock" in automatic.get_json()["data"]["automatic_platforms"]

    plan_payload = {"campaign_id": campaign_id, "platform": "mock"}
    planned = client.post("/studio/api/publishing/publications", json=plan_payload, headers=headers)
    assert planned.status_code == 201
    pub = planned.get_json()["data"]["publication"]
    pub_id = pub["publication_id"]
    assert pub["state"] == "ready"
    assert pub["schedule_at"] == "2026-12-17T04:00:00+00:00"
    repeated = client.post("/studio/api/publishing/publications", json=plan_payload, headers=headers)
    assert repeated.status_code == 200
    assert repeated.get_json()["data"]["created"] is False

    invalid = client.post(
        "/studio/api/publishing/publications", json={**plan_payload, "extra": 1}, headers=headers
    )
    assert invalid.status_code == 422
    missing = client.post(
        "/studio/api/publishing/publications",
        json={"campaign_id": "cmp_missing", "platform": "mock"},
        headers=headers,
    )
    assert missing.status_code == 404
    assert client.get("/studio/api/publishing/publications/pub_missing").status_code == 404

    listed = client.get(f"/studio/api/publishing/publications?campaign_id={campaign_id}")
    assert listed.status_code == 200
    assert listed.get_json()["data"]["count"] == 1
    one = client.get(f"/studio/api/publishing/publications/{pub_id}")
    assert one.get_json()["data"]["publication"]["publication_id"] == pub_id
    assert client.get("/studio/api/publishing/publications?limit=x").status_code == 400

    package = client.get(f"/studio/api/publishing/publications/{pub_id}/manual-package")
    assert package.status_code == 200
    assert HEADLINE in package.get_json()["data"]["markdown"]

    scheduled = client.post(
        f"/studio/api/publishing/publications/{pub_id}/schedule", json={}, headers=headers
    )
    assert scheduled.status_code == 200
    assert scheduled.get_json()["data"]["publication"]["state"] == "scheduled"

    upcoming = client.get(
        "/studio/api/publishing/upcoming?now=2026-12-17T03:00:00%2B00:00"
    ).get_json()["data"]
    assert upcoming["count"] == 1

    dispatched = client.post(
        f"/studio/api/publishing/publications/{pub_id}/dispatch", json={}, headers=headers
    )
    assert dispatched.status_code == 200
    outcome = dispatched.get_json()["data"]
    assert outcome["outcome"] == "published"
    assert outcome["publication"]["verified"] is True
    assert outcome["publication"]["external_id"]

    counts = client.get("/studio/api/publishing/counts").get_json()["data"]
    assert counts["counts"]["published"] == 1 and counts["master_paused"] is False

    verified = client.post(
        f"/studio/api/publishing/publications/{pub_id}/verify", json={}, headers=headers
    )
    assert verified.status_code == 200
    assert verified.get_json()["data"]["verified"] is True

    # A second publication is marked posted through the API, then cancelled path is checked.
    manual_plan = client.post(
        "/studio/api/publishing/publications",
        json={"campaign_id": campaign_id, "platform": "mock", "idempotency_key": "api-manual-post-0001"},
        headers=headers,
    )
    assert manual_plan.status_code == 201
    manual_id = manual_plan.get_json()["data"]["publication"]["publication_id"]
    missing_ref = client.post(
        f"/studio/api/publishing/publications/{manual_id}/mark-posted", json={}, headers=headers
    )
    assert missing_ref.status_code == 400
    marked = client.post(
        f"/studio/api/publishing/publications/{manual_id}/mark-posted",
        json={"url": "https://mock.example.test/posts/api-manual", "note": "posted by hand"},
        headers=headers,
    )
    assert marked.status_code == 200
    assert marked.get_json()["data"]["publication"]["verified"] is False
    assert marked.get_json()["data"]["publication"]["detail"]["manual"]["actor"] == "editor"

    cancel_no_reason = client.post(
        f"/studio/api/publishing/publications/{manual_id}/cancel", json={}, headers=headers
    )
    assert cancel_no_reason.status_code == 422

    third_plan = client.post(
        "/studio/api/publishing/publications",
        json={
            "campaign_id": campaign_id,
            "platform": "mock",
            "idempotency_key": "api-cancel-me-0001",
            "disclosures": ["wrong"],
        },
        headers=headers,
    )
    assert third_plan.status_code == 201
    third = third_plan.get_json()["data"]["publication"]
    assert third["state"] == "needs_correction"
    cancel_ok = client.post(
        f"/studio/api/publishing/publications/{third['publication_id']}/cancel",
        json={"reason": "superseded"},
        headers=headers,
    )
    assert cancel_ok.status_code == 200
    assert cancel_ok.get_json()["data"]["publication"]["state"] == "cancelled"
    gone = client.post(
        f"/studio/api/publishing/publications/{third['publication_id']}/dispatch",
        json={}, headers=headers,
    )
    assert gone.status_code == 409
    assert gone.get_json()["error"]["code"] == "invalid_state"

    scheduler = client.post(
        "/studio/api/publishing/scheduler/run",
        json={"now": "2026-12-17T04:05:00+00:00"},
        headers=headers,
    )
    assert scheduler.status_code == 200
    assert scheduler.get_json()["data"]["paused"] is False
    queue = client.post(
        "/studio/api/publishing/queue/run",
        json={"now": "2026-12-17T04:05:00+00:00"},
        headers=headers,
    )
    assert queue.status_code == 200
    assert queue.get_json()["data"]["processed"] == 0
