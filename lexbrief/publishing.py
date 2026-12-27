"""Approve, reject and publish briefs.

Approval is the only path that makes a brief public:

1. run the verification gate and store its report,
2. take a database backup,
3. mark the brief published,
4. write its Markdown file and rebuild the index/feed from every published brief,
5. run the configured deploy command,
6. keep it published only when the deploy succeeded,
7. hand the brief to :mod:`lexbrief.distribute.ship` for the channels.

Step 1 can refuse. A brief whose material claims the ledger cannot tie to a source, or whose
prose names an identifier the stored sources do not carry, needs an ``override_reason`` — a
sentence from the owner, written into the action log next to the report it answered to.

Step 7 is the distribution hook, and its own docstring is where the rules live. What belongs here is
why it cannot undo steps 3 to 6: the brief is published and the deploy has run before it is called, so
a LinkedIn deck that would not assemble must not turn a working approval red. The hook catches every
exception, files what it learned in the ``publications`` ledger, and returns a report that rides along
under ``"ship"`` — which is how the panel shows "approved, and here is each channel's answer" without
the publish path owning any of those answers. It sends only to a channel that is configured, opted in
and declared automatic; the master pause and each adapter's own gate still apply on top of that.

Rejection deletes the brief, its exported Markdown, its social packs and
tombstones the event so the next unattended run cannot generate it again. Its mirror step removes the
ledger rows, because a publication pointing at a brief that no longer exists counts towards a total
nobody can open.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import quote

from lexbrief.actionlog import append_action
from lexbrief.backup import backup_database
from lexbrief.config import Settings
from lexbrief.deploy import DeployResult, run_deploy
from lexbrief.distribute import ship
from lexbrief.evidence.report import report_for_brief
from lexbrief.feed import render_feed
from lexbrief.pipeline_cli import (
    _brief_filename,
    _period_key,
    _render_brief_markdown,
    _render_index,
    _sitemap_document,
    _split_brief,
)
from lexbrief.runlog import append_log
from lexbrief.storage.repo import Repository, utc_now


class PublishError(RuntimeError):
    """A publish or reject action that cannot be completed.

    ``kind`` says *why*, in code rather than in prose, so a caller can record the right thing
    without pattern-matching an error message. The distinction that matters is
    ``verification_blocked``: that one is the pre-approval gate refusing, which is the system
    working, and it has already written its own action-log entry carrying the report id. A caller
    that files it as ``failed`` would put a red row on the dashboard for a decision the owner
    asked the code to make.
    """

    kind = "publish_failed"

    def __init__(self, message: str, *, kind: str = "") -> None:
        super().__init__(message)
        if kind:
            self.kind = kind


def _export_root(settings: Settings) -> Path:
    return (settings.exports_root / "briefs").resolve()


def _view(row: dict[str, Any]) -> dict[str, Any]:
    item = dict(row)
    item["display_status"] = "published"
    return item


def export_published(
    settings: Settings,
    repo: Repository,
    *,
    include: dict[str, Any] | None = None,
    output: Path | None = None,
    index_mode: str = "daily",
    feed_url: str | None = None,
    exported_at: str | None = None,
    force: bool = True,
) -> dict[str, Any]:
    """Write every published brief, then rebuild indexes and the RSS feed."""
    output = (output or _export_root(settings)).resolve()
    exported_at = exported_at or utc_now()
    base_url = (feed_url or settings.feed_url).rstrip("/")
    rows = repo.list_published(limit=100000)
    if include is not None and all(
        row["brief_id"] != include["brief_id"] for row in rows
    ):
        rows.append(include)
    rows = [_view(row) for row in rows]
    rows.sort(key=lambda row: str(row.get("published_at") or ""), reverse=True)

    files: list[str] = []
    skipped: list[str] = []
    indexes: list[str] = []
    feed_items: list[dict[str, Any]] = []
    output.mkdir(parents=True, exist_ok=True)
    for row in rows:
        sources = repo.brief_sources(str(row["event_id"]))
        path = output / _brief_filename(row)
        if path.exists() and not force:
            skipped.append(str(path))
        else:
            path.write_text(
                _render_brief_markdown(
                    row, sources, exported_at=exported_at, base_url=base_url
                ),
                encoding="utf-8",
            )
            files.append(str(path))
        lead, _, _ = _split_brief(row)
        feed_items.append(
            {
                "title": row.get("headline") or "Untitled brief",
                "link": f"{base_url}/brief/{quote(path.name)}",
                "guid": row["brief_id"],
                "pub_date": row.get("published_at")
                or row.get("created_at")
                or row.get("event_date"),
                "description": lead or row.get("headline") or "",
                "domain": row.get("domain") or "",
                "source_count": int(row.get("source_count") or len(sources)),
                "sources": sources,
            }
        )

    feed_path = output / "feed.xml"
    feed_path.write_text(
        render_feed(feed_items, base_url=base_url, generated_at=exported_at),
        encoding="utf-8",
    )
    # Same list, same run: the sitemap and the feed can never disagree about which pages exist.
    sitemap_path = output / "sitemap.xml"
    sitemap_path.write_text(_sitemap_document(feed_items), encoding="utf-8")

    written_names: set[str] = set()
    if rows and index_mode != "none":
        groups: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            groups.setdefault(_period_key(row, index_mode), []).append(row)
        for period in sorted(groups):
            text = _render_index(
                groups[period],
                period,
                index_mode,
                generated_at=exported_at,
                selection="published",
            )
            name = f"index-{period}.md"
            path = output / name
            path.write_text(text, encoding="utf-8")
            indexes.append(str(path))
            written_names.add(name)
        latest_path = output / "index.md"
        latest_path.write_text(
            (output / sorted(written_names)[-1]).read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        indexes.append(str(latest_path))
    else:
        (output / "index.md").write_text(
            "# LexBrief\n\n_No published briefs yet._\n", encoding="utf-8"
        )

    for stale in output.glob("index-*.md"):
        if stale.name not in written_names:
            try:
                stale.unlink()
            except OSError:
                pass

    return {
        "status": "ok",
        "output": str(output),
        "exported": len(files),
        "skipped": len(skipped),
        "files": files,
        "skipped_files": skipped,
        "indexes": indexes,
        "latest_index": str(output / "index.md"),
        "feed": str(feed_path),
        "sitemap": str(sitemap_path),
        "feed_url": base_url,
    }


def _backup(settings: Settings, reason: str) -> dict[str, Any]:
    try:
        path = backup_database(settings, reason=reason)
        return {"ok": True, "path": str(path)}
    except Exception as exc:  # backup must not hide the main action
        return {"ok": False, "error": str(exc)}


def _verification_gate(
    settings: Settings,
    repo: Repository,
    *,
    brief_id: str,
    event_id: str,
    actor: str,
    remote_addr: str,
    override_reason: str,
) -> dict[str, Any]:
    """Check the piece against its own sources, and apply the pre-approval rule.

    The report is generated and stored **before** the brief changes state, so the record shows
    what was in front of the owner at the moment of approval rather than what the ledger says
    afterwards.

    Two ways this refuses to publish, both needing a written ``override_reason``:

    * an identifier the stored sources do not contain — the fabrication case;
    * a material claim the ledger cannot tie to a source — §11's "approval on an unverified
      material claim requires an explicit override that is logged".

    A report that cannot be built is recorded as failed and does **not** block. That is a
    deliberate asymmetry: this module gates publishing, and a defect in a checker must not wedge
    the owner's ability to publish their own work. The failure is written to the action log and
    returned to the caller, so it is visible rather than silently passed.
    """
    try:
        from lexbrief.studio.claims_auto import ensure_brief_claims

        ensure_brief_claims(repo.conn, brief_id)
    except Exception as exc:  # noqa: BLE001 - recorded; the report still shows the ledger
        append_action(
            settings,
            "publish",
            actor=actor,
            brief_id=brief_id,
            event_id=event_id,
            status="claim_backfill_failed",
            detail=f"claim backfill failed before verification: {exc}",
            remote_addr=remote_addr,
        )
    try:
        report = report_for_brief(repo.conn, brief_id)
    except Exception as exc:
        # Deliberately broad, and for the reason in the docstring: this catches whatever a
        # checker can throw — a sqlite error, an EvidenceError, a MemoryError on an 8 GB host,
        # a TypeError from a field three briefs ago left null. Narrowing it to the exceptions I
        # thought of would turn an unexpected bug into a traceback in front of an owner trying
        # to publish, which is the one outcome this function was designed to avoid. The panel
        # routes (`/verify`, `/report.md`) make the same choice. Every failure here is logged
        # and returned, so being broad costs visibility nothing.
        append_action(
            settings,
            "publish",
            actor=actor,
            brief_id=brief_id,
            event_id=event_id,
            status="verification_failed",
            detail=f"verification report could not be built: {exc}",
            remote_addr=remote_addr,
        )
        return {
            "status": "failed",
            "error": str(exc),
            "ready_for_approval": True,
            "override_for": "",
            "reason": "the verification report could not be built, so nothing was checked",
            "blockers": 0,
            "warnings": 0,
            "overridden": bool(override_reason),
        }

    summary = {
        "status": "ok",
        "report_id": report["report_id"],
        "verdict": report["verdict"],
        "ready_for_approval": bool(report["ready_for_approval"]),
        "override_for": str(report.get("override_for") or ""),
        "reason": report["reason"],
        "blockers": len(report["blockers"]),
        "warnings": len(report["warnings"]),
        "claims": int((report.get("ledger") or {}).get("claims") or 0),
        "stored": bool((report.get("stored") or {}).get("created")),
        "overridden": False,
    }
    if summary["ready_for_approval"]:
        return summary

    reason = str(override_reason or "").strip()
    if not reason:
        append_action(
            settings,
            "publish",
            actor=actor,
            brief_id=brief_id,
            event_id=event_id,
            status="verification_blocked",
            detail=summary["reason"],
            verification=summary,
            remote_addr=remote_addr,
        )
        raise PublishError(
            f"verification blocks this approval: {summary['reason']} "
            f"(report {summary['report_id']}). Read it with "
            "`scripts\\evidence.cmd report --brief "
            f"{brief_id}`; approve anyway with --override-reason \"...\".",
            kind="verification_blocked",
        )
    append_action(
        settings,
        "publish",
        actor=actor,
        brief_id=brief_id,
        event_id=event_id,
        status="verification_overridden",
        detail=reason,
        verification=summary,
        remote_addr=remote_addr,
    )
    summary["overridden"] = True
    summary["override_reason"] = reason
    return summary


def approve_brief(
    settings: Settings,
    repo: Repository,
    identifier: str,
    *,
    actor: str = "cli",
    remote_addr: str = "",
    deploy: bool = True,
    deploy_mode: str | None = None,
    override_reason: str = "",
    distribute: bool = True,
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Publish one brief, deploy, and roll back the status if deploy fails.

    Nothing is written until :func:`_verification_gate` has produced and stored a report; an
    approval that the report does not clear needs ``override_reason``, and the reason is logged
    against the brief with the report id it answered to.

    ``distribute=False`` skips step 7, which is what a test or a rehearsal of the publish path itself
    wants: no packages get built and no channel is reached, and nothing about the publication is
    recorded. ``environ`` overrides the credential view for this call only — the deploy already reads
    :data:`lexbrief.config.Settings`, and the distribution layer reads the same values through it, so a
    caller that changes one without the other would get a site deployed to one host and a card URL
    pointed at another.
    """
    row = repo.resolve_brief(identifier)
    if row is None:
        raise PublishError(f"no brief for {identifier}")
    if row.get("status") != "ok":
        raise PublishError("only successfully generated briefs can be published")
    if row.get("publish_status") == "published":
        raise PublishError("brief is already published")
    brief_id = str(row["brief_id"])
    event_id = str(row["event_id"])
    verification = _verification_gate(
        settings,
        repo,
        brief_id=brief_id,
        event_id=event_id,
        actor=actor,
        remote_addr=remote_addr,
        override_reason=override_reason,
    )
    backup = _backup(settings, f"approve {brief_id}")
    published_at = utc_now()

    repo.set_publish_status(brief_id, "published", now=published_at)
    try:
        manifest = export_published(
            settings,
            repo,
            exported_at=published_at,
            force=True,
        )
    except OSError as exc:
        repo.set_publish_status(brief_id, "pending")
        append_action(
            settings,
            "publish",
            actor=actor,
            brief_id=brief_id,
            event_id=event_id,
            status="export_failed",
            detail=str(exc),
            remote_addr=remote_addr,
        )
        raise PublishError(f"cannot write the export: {exc}") from exc

    if deploy:
        result = run_deploy(settings, brief_id=brief_id, mode=deploy_mode)
    else:
        result = DeployResult(ok=True, mode="skipped", command="", output="deploy skipped")
    if not result.ok:
        repo.set_publish_status(brief_id, "pending")
        _remove_export_files(settings, brief_id)
        try:
            export_published(settings, repo, exported_at=utc_now(), force=True)
        except OSError:
            pass
        append_action(
            settings,
            "publish",
            actor=actor,
            brief_id=brief_id,
            event_id=event_id,
            status="deploy_failed",
            detail=result.error or "deploy failed",
            deploy={"mode": result.mode, "output": result.output},
            remote_addr=remote_addr,
        )
        return {
            "status": "deploy_failed",
            "brief_id": brief_id,
            "event_id": event_id,
            "deploy": result.as_dict(),
            "export": manifest,
            "backup": backup,
            "verification": verification,
            # Deliberately None rather than a hook call: the brief is pending again and its export is
            # gone, so there is no piece to ship and :func:`lexbrief.distribute.pieces.load` would
            # refuse it. The rollback's own record is the ``deploy_failed`` action row above; the
            # publications ledger is for a channel that had something to send.
            "ship": None,
        }

    append_log(
        settings,
        "pipeline",
        f"published {brief_id} event={event_id} deploy={result.mode}",
    )
    append_action(
        settings,
        "publish",
        actor=actor,
        brief_id=brief_id,
        event_id=event_id,
        status="published",
        detail=str(row.get("headline") or ""),
        deploy={"mode": result.mode, "seconds": round(result.seconds, 2)},
        remote_addr=remote_addr,
    )
    distribution = _distribute(
        settings,
        repo,
        brief_id=brief_id,
        event_id=event_id,
        actor=actor,
        remote_addr=remote_addr,
        deploy=result.as_dict(),
        environ=environ,
        enabled=distribute,
    )
    return {
        "status": "published",
        "brief_id": brief_id,
        "event_id": event_id,
        "headline": row.get("headline") or "",
        "published_at": published_at,
        "deploy": result.as_dict(),
        "export": manifest,
        "backup": backup,
        "verification": verification,
        "ship": distribution,
    }


def _distribute(
    settings: Settings,
    repo: Repository,
    *,
    brief_id: str,
    event_id: str,
    actor: str,
    remote_addr: str = "",
    deploy: Mapping[str, Any] | None = None,
    environ: Mapping[str, str] | None = None,
    enabled: bool = True,
) -> dict[str, Any] | None:
    """Step 7, and the reason it is a function rather than a line: a skipped hook must be sayable.

    Returning ``None`` is what ``distribute=False`` reports, rather than an empty report that a panel
    would render as "five channels, nothing happened". Everything else is
    :func:`lexbrief.distribute.ship.after_approval`'s business; this wrapper only supplies the action
    log line, because the ship report is written to the ledger and the ledger is not an audit trail.
    """
    if not enabled:
        return None
    return ship.after_approval(
        settings,
        repo.conn,
        brief_id,
        actor=actor,
        deploy=deploy,
        environ=environ,
        log=lambda action, detail: append_action(
            settings,
            action,
            actor=actor,
            brief_id=brief_id,
            event_id=event_id,
            status="recorded",
            detail=detail,
            remote_addr=remote_addr,
        ),
    )


def reject_brief(
    settings: Settings,
    repo: Repository,
    identifier: str,
    *,
    actor: str = "cli",
    remote_addr: str = "",
    reason: str = "",
) -> dict[str, Any]:
    """Permanently delete a brief and everything generated from it.

    The ledger goes too. :func:`lexbrief.distribute.ship.after_rejection` removes the publication rows
    after the files are gone, cannot raise, and returns the platforms it cleared so the action log can
    say how many rows a deletion cost — a row that outlives its brief is a number on a dashboard for a
    piece nobody can open.
    """
    row = repo.resolve_brief(identifier)
    if row is None:
        raise PublishError(f"no brief for {identifier}")
    brief_id = str(row["brief_id"])
    event_id = str(row["event_id"])
    backup = _backup(settings, f"reject {brief_id}")

    removed = _remove_export_files(settings, brief_id)
    removed += _remove_social_files(settings, brief_id)
    repo.delete_brief(brief_id, reason=reason or "rejected by the owner")
    repo.mark_event(event_id, "rejected", now=utc_now())
    ledger = ship.after_rejection(
        settings, repo.conn, brief_id, actor=actor, reason=reason
    )
    try:
        export_published(settings, repo, exported_at=utc_now(), force=True)
    except OSError as exc:
        append_action(
            settings,
            "reject",
            actor=actor,
            brief_id=brief_id,
            event_id=event_id,
            status="index_failed",
            detail=str(exc),
            remote_addr=remote_addr,
        )

    append_log(
        settings,
        "pipeline",
        f"rejected {brief_id} event={event_id} files={len(removed)} "
        f"ledger_rows={len(ledger.get('removed_rows') or [])}",
    )
    append_action(
        settings,
        "reject",
        actor=actor,
        brief_id=brief_id,
        event_id=event_id,
        status="deleted",
        detail=reason or f"removed {len(removed)} file(s)",
        ledger=ledger,
        remote_addr=remote_addr,
    )
    return {
        "status": "rejected",
        "brief_id": brief_id,
        "event_id": event_id,
        "removed_files": removed,
        "backup": backup,
        "ledger": ledger,
    }


def _remove_export_files(settings: Settings, brief_id: str) -> list[str]:
    removed: list[str] = []
    root = Path(settings.exports_root)
    if not root.exists():
        return removed
    for path in root.rglob(f"*-{brief_id}.md"):
        try:
            path.unlink()
            removed.append(str(path))
        except OSError:
            pass
    return removed


def _remove_social_files(settings: Settings, brief_id: str) -> list[str]:
    removed: list[str] = []
    instagram = Path(settings.social_root) / "instagram" / brief_id
    if instagram.exists():
        shutil.rmtree(instagram, ignore_errors=True)
        removed.append(str(instagram))
    # Phase 6 gave a brief a second place its words live on disk — the ready-to-post deck that
    # ``packages.ensure_packages`` builds — and this cleanup predates it, so rejecting a brief used to
    # leave that folder behind with the rejected text inside it (#105 found it). The folder is taken from
    # the same helper that writes it, because a slug rule repeated here is a rule that can drift. The two
    # guards are for the worst case of that drift: a helper that answered with the root would otherwise
    # delete every brief's package, so the path must sit directly inside the LinkedIn root to be removed.
    deck: Path | None = None
    try:
        from lexbrief.distribute import packages

        root = packages.linkedin_root(settings)
        candidate = packages.deck_directory(settings, brief_id)
        if candidate.parent == root and candidate != root:
            deck = candidate
    except Exception:  # noqa: BLE001 - a package this module cannot locate must not block a reject
        deck = None
    if deck is not None and deck.exists():
        shutil.rmtree(deck, ignore_errors=True)
        removed.append(str(deck))
    youtube = Path(settings.social_root) / "youtube"
    if youtube.exists():
        for pack in youtube.glob("*/pack.json"):
            try:
                data = json.loads(pack.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            sources = data.get("source_brief_ids") or []
            if brief_id in sources:
                shutil.rmtree(pack.parent, ignore_errors=True)
                removed.append(str(pack.parent))
    return removed
