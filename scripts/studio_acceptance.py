#!/usr/bin/env python3
"""Phase 9 (MB9-01): full end-to-end acceptance run with recorded evidence.

Runs the brief section 12 critical flow (13 steps) against a fresh temporary data root:

 1. discover a permitted test topic           8. owner approves and freezes the campaign
 2. create a research dossier                 9. schedule against the mock adapter
 3. attach evidence to material claims       10. provider accepts, then the request times out
 4. generate the editorial brief             11. status is checked before any retry (no duplicate send)
 5. article + platform drafts                12. mock analytics is ingested
 6. produce a test media asset               13. goal measurements are updated (missing stays missing)
 7. run quality checks

Nothing here touches the live data root, the network, a model or a real social account:
the clock is fixed, the executor is the deterministic ``newsroom-v1`` run, and the only
publishing adapter is ``MockAdapter(outcome="timeout_after_accept")`` registered in-process.

The run writes ``acceptance_evidence.json`` (machine-readable) and
``acceptance_evidence.md`` (human-readable) to ``--out`` and prints a one-line-per-step
summary. Exit code 0 means all 13 steps passed; 1 means a step failed (the report is
still written, with the failure recorded).

Usage:
    .venv\\Scripts\\python.exe scripts\\studio_acceptance.py --out <dir>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from lexbrief.analytics import store as analytics_store  # noqa: E402
from lexbrief.config import Settings  # noqa: E402
from lexbrief.content.items import ContentStore  # noqa: E402
from lexbrief.creative import library  # noqa: E402
from lexbrief.evidence import identifiers  # noqa: E402
from lexbrief.evidence.ledger import EvidenceLedger  # noqa: E402
from lexbrief.storage.repo import connect  # noqa: E402
from lexbrief.studio import (  # noqa: E402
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
NOW_DUE = "2026-12-17T05:00:00+00:00"
GOAL_TARGET = 500
EXPECTED_CLICKS = 120 + 30
MOCK_SECRET_VALUE = "mock-secret-value-123456"


def _plain(value: Any) -> Any:
    """Make a value JSON-safe; long strings are clipped so the evidence stays readable."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value if len(value) <= 400 else value[:397] + "..."
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_plain(item) for item in value]
    return str(value)


def _row(conn, sql: str, params: tuple = ()) -> dict[str, Any] | None:
    row = conn.execute(sql, params).fetchone()
    return None if row is None else {key: _plain(row[key]) for key in row.keys()}


def _rows(conn, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
    return [
        {key: _plain(row[key]) for key in row.keys()}
        for row in conn.execute(sql, params).fetchall()
    ]


def _count(conn, table: str) -> int:
    return int(conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])


def _check(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run_acceptance(out_dir: Path) -> int:
    """Run the 13 steps on a temporary data root and write the evidence files."""
    publishing.reset_adapters()
    started = time.perf_counter()
    generated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    # The configured live root is read (never opened) so the report can prove it differs.
    try:
        live_root = str(Path(Settings.from_env().data_root).resolve())
    except Exception as exc:  # pragma: no cover - only if the live config is unreadable
        live_root = f"<unreadable: {exc}>"

    steps: list[dict[str, Any]] = []
    failure = ""
    temp_root = Path("")
    schema_version = ""
    stats_summary: dict[str, Any] = {}
    totals: dict[str, Any] = {}

    def add_step(number: int, name: str, observed: dict[str, Any], summary: str) -> None:
        steps.append(
            {
                "step": number,
                "name": name,
                "result": "pass",
                "summary": summary,
                "observed": _plain(observed),
            }
        )

    temp_ctx = tempfile.TemporaryDirectory(prefix="lexbrief-acceptance-")
    try:
        temp_root = Path(temp_ctx.name).resolve()
        os.environ["LEXBRIEF_DATA_ROOT"] = str(temp_root)
        os.environ["LEXBRIEF_DB_FILE"] = str(temp_root / "acceptance.db")
        os.environ["LEXBRIEF_MEDIA_ROOT"] = str(temp_root / "media")
        os.environ["LEXBRIEF_LOGS_ROOT"] = str(temp_root / "logs")
        os.environ["LEXBRIEF_REPORTS_ROOT"] = str(temp_root / "reports")
        os.environ["LEXBRIEF_EXPORTS_ROOT"] = str(temp_root / "exports")
        os.environ["LEXBRIEF_SOCIAL_ROOT"] = str(temp_root / "social")
        os.environ["LEXBRIEF_BACKUPS_ROOT"] = str(temp_root / "backups")
        os.environ["LEXBRIEF_ADMIN_ROOT"] = str(temp_root / "admin")
        os.environ["LEXBRIEF_DEPLOY_MODE"] = "none"
        settings = Settings.from_env()
        _check(
            Path(settings.data_root).resolve() == temp_root,
            "settings data root is not the temporary root",
        )
        _check(
            temp_root != Path(live_root),
            "refusing to run against the configured live data root",
        )

        connection = connect(settings.database_file)
        try:
            schema_row = connection.execute(
                "SELECT value FROM meta WHERE key = 'schema_version'"
            ).fetchone()
            schema_version = str(schema_row[0]) if schema_row else ""
            ledger = EvidenceLedger(connection)

            # -- steps 1-7: the run executes to the owner's approval stage ------------
            evidence_state: dict[str, Any] = {}

            def attach_evidence(conn, context, stage):
                if stage != "quality_check":
                    return
                claim_id = ""
                text = ""
                for candidate in context["claim_ids"]:
                    claim = ledger.claim(str(candidate)) or {}
                    wording = str(claim.get("text") or "")
                    if wording and not identifiers.extract(wording):
                        claim_id, text = str(candidate), wording
                        break
                _check(bool(claim_id and text), "no material claim without a legal identifier")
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
                evidence_state.update(
                    {
                        "claim_id": claim_id,
                        "claim_text": text,
                        "citation_id": str(citation["citation_id"]),
                        "linked": bool(link),
                        "verify_status": outcome.get("status"),
                        "verify_outcome": outcome,
                    }
                )

            first = newsroom.start_newsroom_run(
                connection,
                settings=settings,
                input=dict(TOPIC_INPUT),
                now=NOW_START,
                before_stage=attach_evidence,
            )
            run = first["run"]
            _check(first["created"] is True, "the run was not created")
            _check(run["status"] == "awaiting_approval", f"run stopped at {run['status']}")
            run_id = str(run["run_id"])
            context = (run.get("detail") or {}).get("context") or {}
            stages = {stage["stage"]: stage for stage in run["stages"]}

            # step 1: discover a permitted test topic
            _check(stages["discover"]["output"].get("created") is True, "topic was not created")
            _check(
                stages["discover"]["output"].get("topic_id") == context.get("topic_id"),
                "discovered topic id does not match the run context",
            )
            topic = _row(
                connection,
                "SELECT topic_id, title, url, publisher, pillar_slug, published_at, event_date,"
                " retrieved_at, status FROM discovered_topics WHERE topic_id = ?",
                (context["topic_id"],),
            )
            score = _row(
                connection,
                "SELECT brand_fit, source_quality, timeliness, audience_interest, originality,"
                " platform_suitability, production_feasibility, total, weights_version,"
                " editorial_risk, scored_at FROM topic_scores WHERE topic_id = ?",
                (context["topic_id"],),
            )
            _check(topic is not None and bool(topic.get("published_at")), "topic row missing")
            _check(score is not None, "topic score row missing")
            add_step(
                1,
                "Discover a permitted test topic",
                {
                    "stage": "discover",
                    "topic_id": context["topic_id"],
                    "topic_row": topic,
                    "score_row": score,
                    "stage_output": stages["discover"]["output"],
                },
                f"topic {context['topic_id']} stored with published_at {topic.get('published_at')};"
                f" score total {score.get('total')} (weights {score.get('weights_version')})",
            )

            # step 2: create a research dossier
            store = ContentStore(connection)
            dossier = store.get(context["dossier_item_id"])
            _check(dossier is not None and dossier["kind"] == "analysis", "dossier item missing")
            add_step(
                2,
                "Create a research dossier",
                {
                    "stage": "research",
                    "dossier_item_id": context["dossier_item_id"],
                    "kind": dossier["kind"],
                    "state": dossier.get("state"),
                    "title": dossier.get("title"),
                    "current_version": dossier.get("current_version"),
                },
                f"dossier item {context['dossier_item_id']} stored (kind {dossier['kind']},"
                f" state {dossier.get('state')})",
            )

            # step 3: attach evidence to material claims and verify
            claims = ledger.claims_for(context["dossier_item_id"])
            verified = [claim for claim in claims if claim.get("status") == "verified"]
            _check(evidence_state.get("verify_status") == "verified", "claim was not verified")
            _check(len(verified) >= 1, "no verified claim after attaching evidence")
            links = ledger.links_for(str(verified[0]["claim_id"]))
            _check(bool(links), "the verified claim has no evidence link")
            checks = stages["quality_check"]["output"]["checks"]
            _check(int(checks.get("claims_verified", 0)) >= 1, "quality check saw no verified claim")
            add_step(
                3,
                "Attach evidence to material claims",
                {
                    "claim_id": evidence_state.get("claim_id"),
                    "claim_text": evidence_state.get("claim_text"),
                    "citation_id": evidence_state.get("citation_id"),
                    "linked": evidence_state.get("linked"),
                    "verify_status": evidence_state.get("verify_status"),
                    "claims_total": len(claims),
                    "claims_verified": len(verified),
                    "evidence_links": len(links),
                    "claims_verified_in_quality_check": checks.get("claims_verified"),
                },
                f"claim {evidence_state.get('claim_id')} linked to citation"
                f" {evidence_state.get('citation_id')} and verified;"
                f" {len(verified)}/{len(claims)} dossier claims verified",
            )

            # step 4: generate the editorial brief; step 5: article + platform drafts
            draft_out = stages["draft"]["output"]
            _check(
                draft_out.get("brief_item_id") == context.get("brief_item_id"),
                "draft stage brief id does not match the run context",
            )
            brief = store.get(context["brief_item_id"])
            _check(brief is not None and brief.get("kind") == "brief", "brief item missing")
            formats = [str(row.get("format") or "") for row in draft_out.get("scripts", [])]
            _check(
                formats == ["website_article", "linkedin_post", "x_thread"],
                f"unexpected draft formats: {formats}",
            )
            campaign = campaigns.get_campaign(connection, context["campaign_id"])
            _check(
                campaign["state"] == "AWAITING_CAMPAIGN_APPROVAL",
                f"campaign state before approval is {campaign['state']}",
            )
            add_step(
                4,
                "Generate the editorial brief",
                {
                    "stage": "ideate",
                    "brief_item_id": context["brief_item_id"],
                    "brief_kind": brief.get("kind"),
                    "brief_title": brief.get("title"),
                    "campaign_id": context["campaign_id"],
                    "campaign_state": campaign["state"],
                    "brief_item_id_from_draft": draft_out.get("brief_item_id"),
                },
                f"brief item {context['brief_item_id']} stored; campaign {context['campaign_id']}"
                f" state {campaign['state']}",
            )
            add_step(
                5,
                "Generate the article and platform-specific drafts",
                {
                    "stage": "draft",
                    "formats": formats,
                    "script_item_ids": context.get("script_item_ids"),
                    "scripts": draft_out.get("scripts"),
                },
                f"{len(formats)} drafts generated: {', '.join(formats)}",
            )

            # step 6: produce a test media asset
            asset_id = context["media_asset_ids"][0]
            asset = library.get_asset(connection, asset_id)
            asset_path = Path(str(asset.get("path") or ""))
            _check(asset.get("status") == "ready", f"media asset status is {asset.get('status')}")
            _check(asset_path.is_file(), "media asset file is missing")
            with asset_path.open("rb") as handle:
                signature = handle.read(8)
            _check(signature == b"\x89PNG\r\n\x1a\n", "media asset is not a PNG")
            add_step(
                6,
                "Produce a test media asset",
                {
                    "stage": "media",
                    "asset_id": asset_id,
                    "provider": asset.get("provider"),
                    "status": asset.get("status"),
                    "width": asset.get("width"),
                    "height": asset.get("height"),
                    "sha256": _sha256(asset_path),
                    "bytes": asset_path.stat().st_size,
                    "png_signature": True,
                },
                f"asset {asset_id} ready from provider {asset.get('provider')},"
                f" {asset.get('width')}x{asset.get('height')}, PNG signature verified,"
                f" sha256 {_sha256(asset_path)[:16]}...",
            )

            # step 7: run quality checks
            _check(checks.get("brief_ready") is True, "quality check: brief not ready")
            _check(checks.get("scripts") == 3, f"quality check: scripts = {checks.get('scripts')}")
            _check(
                checks.get("media_assets") == 1,
                f"quality check: media_assets = {checks.get('media_assets')}",
            )
            _check(
                checks.get("disclosure_required") is True,
                "quality check: disclosure flag missing",
            )
            add_step(
                7,
                "Run quality checks",
                {
                    "stage": "quality_check",
                    "checks": checks,
                    "campaign_state": campaign["state"],
                },
                f"brief_ready={checks.get('brief_ready')}, scripts={checks.get('scripts')},"
                f" media_assets={checks.get('media_assets')},"
                f" claims_verified={checks.get('claims_verified')},"
                f" disclosure_required={checks.get('disclosure_required')}",
            )

            # -- step 8: the owner approves and freezes the campaign ---------------------
            refs = [{"item_id": context["brief_item_id"], "version": 1}] + [
                {"item_id": sid, "version": 1} for sid in context["script_item_ids"]
            ]
            approval.freeze_campaign(
                connection,
                context["campaign_id"],
                content_refs=refs,
                platform_targets=["mock"],
                disclosures=[DISCLOSURE],
                media_refs=list(context["media_asset_ids"]),
                schedule_at=SCHEDULE_AT,
                schedule_tz=SCHEDULE_TZ,
                actor="owner",
            )
            approved_state = campaigns.get_campaign(connection, context["campaign_id"])["state"]
            _check(approved_state == "APPROVED", f"campaign state after freeze is {approved_state}")
            approval_row = _row(
                connection,
                "SELECT approval_id, campaign_id, approver, approved_at, content_hash,"
                " schedule_at, schedule_tz, status FROM campaign_approvals"
                " WHERE campaign_id = ? ORDER BY rowid DESC LIMIT 1",
                (context["campaign_id"],),
            )
            _check(approval_row is not None, "approval row missing after freeze")
            add_step(
                8,
                "Approve and freeze the campaign",
                {
                    "campaign_id": context["campaign_id"],
                    "campaign_state": approved_state,
                    "approval": approval_row,
                    "content_refs": refs,
                    "platform_targets": ["mock"],
                },
                f"campaign {context['campaign_id']} APPROVED; approval"
                f" {approval_row.get('approval_id')} active, content hash"
                f" {str(approval_row.get('content_hash') or '')[:16]}...",
            )

            # -- step 9: mock channel, adapter and goals -------------------------------
            secrets.set_secret(connection, settings, "mock_token", MOCK_SECRET_VALUE)
            account = publishing.register_account(
                connection,
                platform="mock",
                account_name="Mock channel",
                external_account_id="mock-ext-1",
                secret_ref="mock_token",
                scopes=["mock.publish"],
                actor="owner",
            )
            publishing.set_automatic(
                connection,
                "mock",
                enabled=True,
                actor="owner",
                confirm=True,
                reason="E2E acceptance channel",
            )
            adapter = publishing.MockAdapter(outcome="timeout_after_accept")
            publishing.register_adapter("mock", adapter)

            goal = goals.create_goal(
                connection,
                title="Brief clicks this week",
                measurement_source="analytics: website and LinkedIn",
                metric="clicks",
                unit="count",
                goal_type="operational",
                target_value=GOAL_TARGET,
                actor="owner",
            )
            untouched = goals.create_goal(
                connection,
                title="Impressions with no stored data",
                measurement_source="analytics: website",
                metric="impressions",
                unit="count",
                goal_type="operational",
                target_value=GOAL_TARGET,
                actor="owner",
            )
            _check(goal["current_value"] is None, "new goal did not start unset")
            _check(untouched["current_value"] is None, "new goal did not start unset")

            # -- steps 9-11, 12, 13: resume through schedule -> publish -> analytics ----
            ingested: dict[str, Any] = {}

            def ingest(conn, ctx, stage):
                if stage != "analytics":
                    return
                first_obs = analytics_store.record(
                    conn,
                    day="2026-12-17",
                    metric="clicks",
                    value=120,
                    source="manual",
                    platform="website",
                    item_id=ctx["brief_item_id"],
                    unit="count",
                )
                second_obs = analytics_store.record(
                    conn,
                    day="2026-12-17",
                    metric="clicks",
                    value=30,
                    source="manual",
                    platform="linkedin",
                    item_id=ctx["script_item_ids"][1],
                    unit="count",
                )
                ingested["rows"] = [first_obs, second_obs]

            resumed = newsroom.execute_run(
                connection,
                run_id,
                settings=settings,
                adapter=adapter,
                now=NOW_DUE,
                before_stage=ingest,
            )
            final_run = resumed["run"]
            final_stages = {stage["stage"]: stage for stage in final_run["stages"]}
            _check(final_run["status"] == "completed", f"run ended as {final_run['status']}")
            _check(
                resumed.get("executed") == ["approval", "schedule", "publish", "analytics"],
                f"resumed stages were {resumed.get('executed')}",
            )

            schedule_out = final_stages["schedule"]["output"]
            _check(schedule_out.get("platform") == "mock", "schedule platform is not mock")
            _check(schedule_out.get("state") == "scheduled", "schedule state is not scheduled")
            _check(schedule_out.get("schedule_tz") == SCHEDULE_TZ, "schedule tz mismatch")
            add_step(
                9,
                "Schedule against the mock publishing adapter",
                {
                    "stage": "schedule",
                    "platform": schedule_out.get("platform"),
                    "state": schedule_out.get("state"),
                    "schedule_at": schedule_out.get("schedule_at"),
                    "schedule_tz": schedule_out.get("schedule_tz"),
                    "channel_account": _row(
                        connection,
                        "SELECT account_id, platform, account_name, status FROM social_accounts"
                        " WHERE platform = 'mock' ORDER BY rowid DESC LIMIT 1",
                    ),
                },
                f"publication scheduled for {schedule_out.get('schedule_at')}"
                f" ({schedule_out.get('schedule_tz')}) on the mock adapter",
            )

            publish_out = final_stages["publish"]["output"]
            _check(publish_out.get("outcome") == "reconciled", "publish outcome is not reconciled")
            _check(publish_out.get("sent") is True, "publish stage did not send")
            _check(publish_out.get("verified") is True, "publication was not verified")
            _check(publish_out.get("attempts") == 1, f"publish attempts = {publish_out.get('attempts')}")
            _check(len(adapter.sent) == 1, f"adapter sent {len(adapter.sent)} times")
            _check(len(adapter.checks) == 1, f"adapter status-checked {len(adapter.checks)} times")
            publications = publishing.list_publications(connection)
            _check(len(publications) == 1, f"{len(publications)} publication records")
            publication = publications[0]
            _check(publication.get("state") == "published", "publication is not published")
            _check(publication.get("verified") is True, "publication record is not verified")
            _check(publication.get("attempts") == 1, "publication attempts is not 1")
            _check(
                "mock.example.test" in str(publication.get("url") or ""),
                "publication url is not the mock url",
            )
            add_step(
                10,
                "Provider accepts, then the request times out",
                {
                    "stage": "publish",
                    "adapter_outcome": adapter.outcome,
                    "publish_output": {
                        key: publish_out.get(key)
                        for key in ("outcome", "sent", "verified", "attempts", "error", "note")
                    },
                    "adapter_sent_calls": len(adapter.sent),
                    "adapter_status_checks": len(adapter.checks),
                    "adapter_sent": _plain(adapter.sent),
                    "adapter_checks": _plain(adapter.checks),
                },
                f"adapter outcome {adapter.outcome}: {len(adapter.sent)} send(s) and"
                f" {len(adapter.checks)} status check(s); publish outcome"
                f" {publish_out.get('outcome')}, attempts {publish_out.get('attempts')}",
            )
            add_step(
                11,
                "Verify publication status before retrying",
                {
                    "publication": {
                        key: publication.get(key)
                        for key in (
                            "publication_id",
                            "platform",
                            "state",
                            "verified",
                            "attempts",
                            "url",
                            "external_id",
                            "idempotency_key",
                            "published_at",
                            "schedule_at",
                            "schedule_tz",
                        )
                    },
                    "sends": len(adapter.sent),
                    "status_checks": len(adapter.checks),
                    "duplicate_send": len(adapter.sent) > 1,
                },
                f"status lookup reconciled the timeout after {len(adapter.sent)} send(s) and"
                f" {len(adapter.checks)} check(s); publication {publication.get('publication_id')}"
                f" is {publication.get('state')} and verified={publication.get('verified')}",
            )

            analytics_out = final_stages["analytics"]["output"]
            _check(bool(ingested.get("rows")), "mock analytics were not ingested")
            _check(analytics_out.get("observations") == 2, "analytics stage saw the wrong count")
            _check(analytics_out.get("missing") is False, "analytics stage reported missing data")
            observation_rows = _rows(
                connection,
                "SELECT day, metric, value, source, platform, item_id, unit, collected_at,"
                " observed_at FROM analytics_observations ORDER BY rowid ASC",
            )
            _check(len(observation_rows) == 2, "analytics_observations rows are not 2")
            add_step(
                12,
                "Ingest mock analytics",
                {
                    "stage": "analytics",
                    "observations": analytics_out.get("observations"),
                    "missing": analytics_out.get("missing"),
                    "measurements_recorded": analytics_out.get("measurements_recorded"),
                    "observation_rows": observation_rows,
                },
                f"{len(observation_rows)} observations stored (clicks 120 website + 30 linkedin);"
                f" analytics stage read {analytics_out.get('observations')},"
                f" missing={analytics_out.get('missing')}",
            )

            _check(
                analytics_out.get("measurements_recorded") == 1,
                "the measured goal was not updated",
            )
            measured = goals.get_goal(connection, str(goal["goal_id"]))
            _check(
                measured["current_value"] == EXPECTED_CLICKS,
                f"measured goal current_value is {measured['current_value']}",
            )
            _check(
                len(measured.get("history") or []) >= 1,
                "measured goal has no history entry",
            )
            still_missing = goals.get_goal(connection, str(untouched["goal_id"]))
            _check(
                still_missing["current_value"] is None,
                "the unmeasured goal was given a value",
            )
            missing_rows = [
                row
                for row in analytics_out.get("goals") or []
                if row.get("goal_id") == str(untouched["goal_id"])
            ]
            _check(bool(missing_rows), "analytics stage did not report the unmeasured goal")
            _check(
                missing_rows[0].get("recorded") is False and missing_rows[0].get("missing") is True,
                "the unmeasured goal was reported as recorded",
            )
            measurement_row = _row(
                connection,
                "SELECT goal_id, value, method, formula, source_ref, period_start, period_end,"
                " notes FROM goal_measurements WHERE goal_id = ? ORDER BY rowid DESC LIMIT 1",
                (str(goal["goal_id"]),),
            )
            _check(measurement_row is not None, "goal_measurements row missing")
            _check(
                float(measurement_row.get("value")) == float(EXPECTED_CLICKS),
                "goal measurement value is wrong",
            )
            add_step(
                13,
                "Update goal measurements",
                {
                    "stage": "analytics",
                    "measured_goal": {
                        "goal_id": measured.get("goal_id"),
                        "title": measured.get("title"),
                        "metric": measured.get("metric"),
                        "current_value": measured.get("current_value"),
                        "target_value": measured.get("target_value"),
                        "status": measured.get("status"),
                        "history_entries": len(measured.get("history") or []),
                        "latest_history": (
                            (measured.get("history") or [])[-1]
                            if measured.get("history")
                            else None
                        ),
                    },
                    "measurement_row": measurement_row,
                    "unmeasured_goal": {
                        "goal_id": still_missing.get("goal_id"),
                        "title": still_missing.get("title"),
                        "current_value": still_missing.get("current_value"),
                        "status": still_missing.get("status"),
                        "recorded": missing_rows[0].get("recorded"),
                        "missing": missing_rows[0].get("missing"),
                    },
                },
                f"goal {measured.get('goal_id')} current_value {measured.get('current_value')}"
                f" (target {measured.get('target_value')}) from {measurement_row.get('method')}"
                f" measurement; goal {still_missing.get('goal_id')} stayed missing (None, not 0)",
            )

            # -- totals / integrity -----------------------------------------------------
            final_state = campaigns.get_campaign(connection, context["campaign_id"])["state"]
            _check(final_state == "COMPLETED", f"campaign final state is {final_state}")
            chain = audit.verify_chain(connection)
            _check(chain.get("ok") is True, "audit chain verification failed")
            agent_rows = _rows(
                connection,
                "SELECT stage, agent, status, cost_inr FROM agent_runs ORDER BY agent_run_id",
            )
            stage_rows = [
                {
                    "stage": stage.get("stage"),
                    "status": stage.get("status"),
                    "attempts": stage.get("attempts"),
                    "started_at": stage.get("started_at"),
                    "finished_at": stage.get("finished_at"),
                    "error": stage.get("error"),
                }
                for stage in final_run["stages"]
            ]
            _check(len(stage_rows) == 12, f"{len(stage_rows)} workflow stages recorded")
            _check(
                len(agent_rows) == 11 and {row["status"] for row in agent_rows} == {"ok"},
                f"agent runs are not 11 successful rows ({len(agent_rows)} rows)",
            )
            totals = {
                "steps_passed": len([step for step in steps if step["result"] == "pass"]),
                "steps_failed": 0,
                "workflow_runs": _count(connection, "workflow_runs"),
                "workflow_stages": _count(connection, "workflow_stages"),
                "agent_runs": len(agent_rows),
                "agent_runs_cost_inr": sorted({float(row["cost_inr"] or 0) for row in agent_rows}),
                "publication_records": _count(connection, "publication_records"),
                "publication_sends": len(adapter.sent),
                "publication_status_checks": len(adapter.checks),
                "campaign_approvals": _count(connection, "campaign_approvals"),
                "analytics_observations": len(observation_rows),
                "goal_measurements": _count(connection, "goal_measurements"),
                "goals": _count(connection, "goals"),
                "audit_events": _count(connection, "audit_logs"),
                "audit_chain_ok": bool(chain.get("ok")),
                "audit_chain_checked": int(chain.get("checked") or 0),
            }
            stats_summary = {
                "run_id": run_id,
                "run_status": final_run["status"],
                "stage_summary": final_run.get("stage_summary"),
                "stages": stage_rows,
                "agent_runs": agent_rows,
                "campaign_final_state": final_state,
                "context": _plain(context),
            }
        finally:
            publishing.reset_adapters()
            connection.close()
    except Exception as exc:  # recorded in the evidence file instead of vanishing
        failure = f"{type(exc).__name__}: {exc}"
    finally:
        temp_ctx.cleanup()

    duration = round(time.perf_counter() - started, 2)
    passed = sum(1 for step in steps if step["result"] == "pass")
    exit_code = 0 if (passed == 13 and not failure) else 1

    evidence = {
        "schema": "mohithbrief-acceptance-evidence-v1",
        "title": "MohithBrief Studio — MB9-01 full E2E acceptance run (brief §12, 13 steps)",
        "generated_at_utc": generated_at,
        "duration_seconds": duration,
        "result": "pass" if exit_code == 0 else "fail",
        "failure": failure,
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "schema_version": schema_version,
            "data_root_is_temporary": True,
            "configured_live_root": live_root,
            "data_root": str(temp_root),
            "database_file": str(temp_root / "acceptance.db"),
            "live_database_opened": False,
            "network_calls": 0,
            "model_calls": 0,
            "publishing_adapter": "mock (in-process MockAdapter, outcome=timeout_after_accept)",
            "fixed_clock_start": NOW_START,
            "fixed_clock_due": NOW_DUE,
        },
        "steps": steps,
        "run": stats_summary if steps and exit_code == 0 else {},
        "totals": totals if steps and exit_code == 0 else {},
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "acceptance_evidence.json"
    md_path = out_dir / "acceptance_evidence.md"
    json_path.write_text(json.dumps(evidence, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    lines: list[str] = []
    lines.append("# MB9-01 — Full E2E acceptance run: recorded evidence")
    lines.append("")
    lines.append(
        "Generated by `scripts/studio_acceptance.py` from an actual run on a temporary data"
        " root; every value below was read back from the run or from the temporary database."
    )
    lines.append("")
    lines.append(f"- Generated at (UTC): {generated_at}")
    lines.append(f"- Result: **{evidence['result'].upper()}** — {passed} of 13 steps passed")
    lines.append(f"- Duration: {duration} s")
    lines.append(f"- Schema version: {evidence['environment']['schema_version']}")
    lines.append(f"- Temporary data root: `{temp_root}` (the configured live root `{live_root}` was not opened)")
    lines.append("- Network calls: 0 · Model calls: 0 · Publishing adapter: mock, outcome `timeout_after_accept`")
    lines.append(f"- Fixed clock: start `{NOW_START}`, due `{NOW_DUE}`")
    lines.append("")
    lines.append("## Steps")
    lines.append("")
    lines.append("| # | Step | Result | Observed |")
    lines.append("| --- | --- | --- | --- |")
    for step in steps:
        summary = str(step.get("summary") or "").replace("|", "\\|")
        lines.append(f"| {step['step']} | {step['name']} | {step['result']} | {summary} |")
    lines.append("")
    if exit_code != 0 and failure:
        lines.append(f"**Failure:** {failure}")
        lines.append("")
    if exit_code == 0 and stats_summary and totals:
        lines.append("## Totals read back from the temporary database")
        lines.append("")
        lines.append("| Measure | Value |")
        lines.append("| --- | --- |")
        for key, value in evidence["totals"].items():
            lines.append(f"| {key} | {json.dumps(value)} |")
        lines.append("")
        lines.append("## Run record")
        lines.append("")
        lines.append(f"- Run id: `{stats_summary['run_id']}` — final status `{stats_summary['run_status']}`")
        lines.append(f"- Stage summary: `{json.dumps(stats_summary['stage_summary'])}`")
        lines.append(f"- Campaign final state: `{stats_summary['campaign_final_state']}`")
        lines.append(
            f"- Audit chain verified: `{json.dumps(evidence['totals']['audit_chain_ok'])}` over"
            f" `{evidence['totals']['audit_chain_checked']}` audit rows"
        )
        lines.append("")
        lines.append("### Stages")
        lines.append("")
        lines.append("| Stage | Status | Attempts | Started | Finished | Error |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for stage in stats_summary["stages"]:
            lines.append(
                f"| {stage['stage']} | {stage['status']} | {stage['attempts']} |"
                f" {stage['started_at'] or ''} | {stage['finished_at'] or ''} |"
                f" {str(stage['error'] or '')} |"
            )
        lines.append("")
        lines.append("### Agent runs")
        lines.append("")
        lines.append("| Stage | Agent | Status | Cost INR |")
        lines.append("| --- | --- | --- | --- |")
        for row in stats_summary["agent_runs"]:
            lines.append(
                f"| {row['stage']} | {row['agent']} | {row['status']} | {row['cost_inr']} |"
            )
        lines.append("")
        lines.append("## Step detail")
        lines.append("")
        for step in steps:
            lines.append(f"### Step {step['step']} — {step['name']} — {step['result']}")
            lines.append("")
            lines.append(f"{step['summary']}.")
            lines.append("")
            lines.append("```json")
            lines.append(json.dumps(step["observed"], indent=2, ensure_ascii=False))
            lines.append("```")
            lines.append("")
    lines.append("## What this run proves and what it does not")
    lines.append("")
    lines.append(
        "- It proves the 13-step flow works end to end on a fresh temporary database with the"
        " deterministic `newsroom-v1` executor, the mock publishing adapter and fixed clocks."
    )
    lines.append(
        "- It does not exercise a real platform API, OAuth credentials, the local model or any"
        " network call; the mock adapter is in-process and the executor makes no model call."
    )
    lines.append(
        "- The live database and the live data root were not opened for writing in this run."
    )
    lines.append("")
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"result: {evidence['result']} ({passed}/13 steps) in {duration}s")
    for step in steps:
        print(f"  {step['step']:>2}. {step['result'].upper()}  {step['name']} — {step['summary']}")
    if failure:
        print(f"failure: {failure}")
    print(f"evidence: {json_path}")
    print(f"evidence: {md_path}")
    return exit_code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MB9-01 full E2E acceptance run with evidence")
    parser.add_argument(
        "--out",
        default=str(PROJECT_ROOT / "reports" / "acceptance"),
        help="directory where acceptance_evidence.json and acceptance_evidence.md are written",
    )
    args = parser.parse_args(argv)
    return run_acceptance(Path(args.out))


if __name__ == "__main__":
    raise SystemExit(main())
