"""MohithBrief Studio pages: Newsroom home, Brand Studio, Settings & Integrations.

These pages sit behind the existing panel guard (localhost only, session, CSRF on every
POST). They follow the same rules as the rest of the panel:

* A GET writes nothing. The brand seed, the newsroom run and every settings change are
  POSTs backed by visible buttons; an empty database shows an empty state with the button
  that fills it.
* Every number shown is read from this database or from a live probe. There are no
  sample or demo figures on these pages; rows flagged ``is_demo`` say so.
* Secret values never reach a template. The Settings page shows masks from
  :mod:`lexbrief.studio.envsettings` and :mod:`lexbrief.studio.secrets`.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any
from urllib.parse import quote

from flask import Blueprint, Response, current_app, g, redirect, render_template, request, url_for

from lexbrief import budget
from lexbrief.actionlog import append_action
from lexbrief.analytics import store as analytics_store
from lexbrief.storage.repo import connect
from lexbrief.studio import (
    agents,
    audit,
    brand,
    campaigns,
    dossier,
    envsettings,
    experiments,
    formats,
    goals,
    knowledge,
    newsroom as newsroom_engine,
    performance,
    publishing,
    research,
    schedules,
    scoring,
    scripts,
    secrets,
    workflow,
)
from lexbrief.sysinfo import utc_now

studio_bp = Blueprint("studio_panel", __name__)

_FLASH_LEVELS = {"ok", "warn", "error"}


def _settings() -> Any:
    return current_app.extensions["lexbrief"]["settings"]


def env_path() -> Path:
    """The .env the Settings page edits. Tests override ``app.config["STUDIO_ENV_PATH"]``."""
    override = current_app.config.get("STUDIO_ENV_PATH")
    return Path(override) if override else envsettings.default_env_path()


def _open() -> sqlite3.Connection:
    return connect(_settings().database_file)


def _flash(endpoint: str, message: str, level: str = "ok", **values: Any) -> Any:
    base = url_for(endpoint, **values)
    separator = "&" if "?" in base else "?"
    return redirect(
        f"{base}{separator}msg={quote(str(message)[:400])}&level={quote(level)}"
    )


def _context(title: str, section: str, **extra: Any) -> dict[str, Any]:
    settings = _settings()
    session = getattr(g, "session", None)
    active_job = None
    try:
        jobs = current_app.extensions["lexbrief"].get("jobs")
        active_job = jobs.active() if jobs is not None else None
    except Exception:
        active_job = None
    pending = 0
    try:
        connection = _open()
        try:
            row = connection.execute(
                "SELECT COUNT(*) FROM briefs WHERE status = 'ok' AND publish_status = 'pending'"
            ).fetchone()
            pending = int(row[0]) if row else 0
        finally:
            connection.close()
    except Exception:
        pending = 0
    level = str(request.args.get("level", "ok"))
    context: dict[str, Any] = {
        "title": title,
        "section": section,
        "admin_id": session.admin_id if session else "",
        "csrf": session.csrf if session else "",
        "message": str(request.args.get("msg", ""))[:400],
        "level": level if level in _FLASH_LEVELS else "ok",
        "deploy_mode": settings.deploy_mode,
        "active_job": active_job,
        "pending_count": pending,
        "distribution": None,
    }
    context.update(extra)
    return context


def _mirror(action: str, detail: str = "") -> None:
    """Append the same event to logs/actions.jsonl after a module already chained it."""
    try:
        append_action(
            _settings(),
            action,
            actor=(g.session.admin_id if getattr(g, "session", None) else "owner"),
            status="ok",
            detail=str(detail)[:300],
            remote_addr=request.remote_addr or "",
        )
    except Exception:
        pass


# -- the newsroom snapshot --------------------------------------------------


def _scalar(connection: sqlite3.Connection, sql: str, params: tuple[Any, ...] = ()) -> int:
    row = connection.execute(sql, params).fetchone()
    return int(row[0]) if row and row[0] is not None else 0


def newsroom_snapshot(
    connection: sqlite3.Connection, settings: Any, env_path: Path | None = None
) -> dict[str, Any]:
    """Everything the Newsroom home shows, read live from the database and real probes."""
    today = utc_now()[:10]
    runs = workflow.list_runs(connection, limit=3)
    queued = workflow.queued_run(connection)
    latest = runs[0] if runs else None
    if queued is not None:
        status_label = "queued"
    elif latest is not None:
        status_label = str(latest.get("status") or "unknown")
    else:
        status_label = "idle"

    discovery_today = _scalar(
        connection,
        "SELECT COUNT(*) FROM discovered_topics WHERE created_at LIKE ?",
        (today + "%",),
    )
    topics_awaiting = _scalar(
        connection,
        "SELECT COUNT(*) FROM discovered_topics WHERE status = 'discovered'",
    )
    campaigns_in_production = _scalar(
        connection,
        "SELECT COUNT(*) FROM campaigns WHERE state NOT IN"
        " ('PUBLISHED','ARCHIVED','REJECTED','CANCELLED','DISCOVERED')",
    )
    campaigns_awaiting = _scalar(
        connection,
        "SELECT COUNT(*) FROM campaigns WHERE state = 'AWAITING_APPROVAL'",
    )
    scheduled_rows = [
        {
            "publication_id": str(row[0]),
            "platform": str(row[1]),
            "state": str(row[2]),
            "scheduled_at": str(row[3]),
        }
        for row in connection.execute(
            "SELECT publication_id, platform, state, scheduled_at FROM publications"
            " WHERE scheduled_at <> '' AND published_at = '' AND state NOT IN ('cancelled','failed')"
            " ORDER BY scheduled_at LIMIT 10"
        ).fetchall()
    ]
    recent_publications = [
        {
            "publication_id": str(row[0]),
            "platform": str(row[1]),
            "state": str(row[2]),
            "url": str(row[3] or ""),
            "published_at": str(row[4] or ""),
            "verified": bool(row[5]),
            "error": str(row[6] or ""),
            "updated_at": str(row[7] or ""),
        }
        for row in connection.execute(
            "SELECT publication_id, platform, state, url, published_at, verified, error,"
            " updated_at FROM publications ORDER BY updated_at DESC LIMIT 5"
        ).fetchall()
    ]

    spend = budget.month_spend(connection)
    budget_view = {
        "month": spend["month"],
        "spent_inr": round(spend["inr"], 4),
        "usd": round(spend["usd"], 4),
        "calls": spend["calls"],
        "budget_inr": budget.BUDGET_INR,
        "warn_inr": budget.WARN_INR,
        "automation_stop_inr": budget.AUTOMATION_STOP_INR,
        "owner_reserve_inr": budget.OWNER_RESERVE_INR,
        "hosting_inr": budget.HOSTING_INR,
        "over_warn": spend["inr"] >= budget.WARN_INR,
        "over_stop": spend["inr"] >= budget.AUTOMATION_STOP_INR,
    }

    goals = []
    for row in connection.execute(
        "SELECT goal_id, title, goal_type, metric, unit, baseline_value, current_value,"
        " target_value, deadline, measurement_source, status, is_demo"
        " FROM goals ORDER BY created_at DESC LIMIT 10"
    ).fetchall():
        baseline, current, target = row[5], row[6], row[7]
        progress = None
        if (
            baseline is not None
            and current is not None
            and target is not None
            and float(target) != float(baseline)
        ):
            progress = round((float(current) - float(baseline)) / (float(target) - float(baseline)) * 100.0, 1)
        goals.append(
            {
                "goal_id": str(row[0]),
                "title": str(row[1]),
                "goal_type": str(row[2]),
                "metric": str(row[3] or ""),
                "unit": str(row[4] or ""),
                "baseline_value": baseline,
                "current_value": current,
                "target_value": target,
                "deadline": str(row[8] or ""),
                "measurement_source": str(row[9] or ""),
                "status": str(row[10] or "unset"),
                "is_demo": bool(row[11]),
                "progress_pct": progress,
            }
        )

    failed_runs = [
        {
            "run_id": str(row[0]),
            "kind": str(row[1]),
            "error": str(row[2] or ""),
            "updated_at": str(row[3] or ""),
        }
        for row in connection.execute(
            "SELECT run_id, kind, error, updated_at FROM workflow_runs"
            " WHERE status = 'failed' ORDER BY updated_at DESC LIMIT 5"
        ).fetchall()
    ]
    failed_stages = [
        {
            "run_id": str(row[0]),
            "stage": str(row[1]),
            "attempts": int(row[2]),
            "error": str(row[3] or ""),
            "updated_at": str(row[4] or ""),
        }
        for row in connection.execute(
            "SELECT run_id, stage, attempts, error, updated_at FROM workflow_stages"
            " WHERE status = 'failed' ORDER BY updated_at DESC LIMIT 5"
        ).fetchall()
    ]

    checks = envsettings.connection_checks(settings, env_path=env_path)
    chain = audit.verify_chain(connection)
    return {
        "today": today,
        "status_label": status_label,
        "queued_run": queued,
        "latest_run": latest,
        "runs": runs,
        "discovery_today": discovery_today,
        "topics_awaiting": topics_awaiting,
        "campaigns_in_production": campaigns_in_production,
        "campaigns_awaiting_approval": campaigns_awaiting,
        "scheduled": scheduled_rows,
        "recent_publications": recent_publications,
        "budget": budget_view,
        "goals": goals,
        "failed_runs": failed_runs,
        "failed_stages": failed_stages,
        "health": checks,
        "audit_chain": chain,
        "audit_recent": audit.recent(connection, limit=10),
        "data_note": "Every figure on this page is read live from this database or a live probe. No sample or demo data is inserted.",
    }


# -- newsroom routes --------------------------------------------------------


@studio_bp.get("/studio/newsroom")
def newsroom() -> Any:
    settings = _settings()
    connection = _open()
    try:
        snapshot = newsroom_snapshot(connection, settings, env_path())
    finally:
        connection.close()
    return render_template(
        "studio_newsroom.html",
        **_context("Newsroom", "newsroom", snapshot=snapshot),
    )


@studio_bp.post("/studio/newsroom/run")
def newsroom_run() -> Any:
    settings = _settings()
    connection = _open()
    try:
        result = workflow.start_newsroom_run(
            connection,
            actor=g.session.admin_id,
            trigger="manual",
            settings=settings,
        )
    finally:
        connection.close()
    level = "ok" if result["created"] else "warn"
    return _flash("studio_panel.newsroom", result["message"], level)


# -- brand studio routes ----------------------------------------------------


@studio_bp.get("/studio/brand")
def brand_page() -> Any:
    connection = _open()
    try:
        data = brand.get_brand(connection)
    finally:
        connection.close()
    return render_template(
        "studio_brand.html",
        **_context("Brand Studio", "brand", brand_data=data),
    )


@studio_bp.post("/studio/brand/seed")
def brand_seed() -> Any:
    connection = _open()
    try:
        result = brand.seed_brand(connection, actor=g.session.admin_id)
    finally:
        connection.close()
    if result["changed"]:
        _mirror("brand.seed", "Initial MohithBrief brand loaded")
        return _flash("studio_panel.brand_page", "Initial MohithBrief brand loaded.", "ok")
    return _flash("studio_panel.brand_page", "The brand configuration already exists; nothing was overwritten.", "ok")


@studio_bp.post("/studio/brand/profile")
def brand_profile_save() -> Any:
    connection = _open()
    try:
        data = brand.get_brand(connection)
        if data is None:
            return _flash("studio_panel.brand_page", "Load the brand before editing it.", "error")
        profile_id = data["profile"]["profile_id"]
        changes: dict[str, Any] = {}
        for field in ("name", "tagline", "positioning", "mission"):
            if field in request.form:
                changes[field] = request.form.get(field, "")
        for field in ("voice", "visual"):
            raw = request.form.get(f"{field}_json")
            if raw is not None and raw.strip():
                try:
                    parsed = json.loads(raw)
                except ValueError:
                    return _flash("studio_panel.brand_page", f"{field.title()} must be valid JSON.", "error")
                if not isinstance(parsed, dict):
                    return _flash("studio_panel.brand_page", f"{field.title()} must be a JSON object.", "error")
                changes[field] = parsed
        try:
            brand.update_profile(connection, profile_id, actor=g.session.admin_id, **changes)
        except ValueError as exc:
            return _flash("studio_panel.brand_page", str(exc), "error")
    finally:
        connection.close()
    _mirror("brand.profile.updated", ", ".join(sorted(changes)))
    return _flash("studio_panel.brand_page", "Brand profile saved.", "ok")


@studio_bp.post("/studio/brand/pillar")
def brand_pillar_save() -> Any:
    connection = _open()
    try:
        data = brand.get_brand(connection)
        if data is None:
            return _flash("studio_panel.brand_page", "Load the brand before editing it.", "error")
        profile_id = data["profile"]["profile_id"]
        try:
            pct = float(request.form.get("allocation_pct") or 0)
        except ValueError:
            return _flash("studio_panel.brand_page", "Allocation must be a number.", "error")
        pillar_id = (request.form.get("pillar_id") or "").strip() or None
        try:
            saved = brand.save_pillar(
                connection,
                profile_id,
                pillar_id=pillar_id,
                name=request.form.get("name", ""),
                slug=(request.form.get("slug") or "").strip() or None,
                description=request.form.get("description", ""),
                allocation_pct=pct,
                allocation_soft=bool(request.form.get("allocation_soft")),
                active=bool(request.form.get("active")),
                actor=g.session.admin_id,
            )
        except ValueError as exc:
            return _flash("studio_panel.brand_page", str(exc), "error")
    finally:
        connection.close()
    _mirror("brand.pillar.saved", saved["slug"])
    return _flash("studio_panel.brand_page", f"Pillar “{saved['name']}” saved.", "ok")


@studio_bp.post("/studio/brand/rule")
def brand_rule_save() -> Any:
    connection = _open()
    try:
        data = brand.get_brand(connection)
        if data is None:
            return _flash("studio_panel.brand_page", "Load the brand before editing it.", "error")
        profile_id = data["profile"]["profile_id"]
        rule_id = (request.form.get("rule_id") or "").strip() or None
        try:
            saved = brand.save_rule(
                connection,
                profile_id,
                rule_id=rule_id,
                kind=(request.form.get("kind") or "voice").strip() or "voice",
                title=request.form.get("title", ""),
                body=request.form.get("body", ""),
                mandatory=bool(request.form.get("mandatory")),
                active=bool(request.form.get("active", "1")),
                actor=g.session.admin_id,
            )
        except ValueError as exc:
            return _flash("studio_panel.brand_page", str(exc), "error")
    finally:
        connection.close()
    _mirror("brand.rule.saved", saved["title"])
    return _flash("studio_panel.brand_page", "Editorial rule saved.", "ok")


@studio_bp.post("/studio/brand/rule/toggle")
def brand_rule_toggle() -> Any:
    connection = _open()
    try:
        rule_id = request.form.get("rule_id", "")
        active = request.form.get("active") == "1"
        try:
            brand.set_active(connection, "editorial_rules", "rule_id", rule_id, active, actor=g.session.admin_id)
        except ValueError as exc:
            return _flash("studio_panel.brand_page", str(exc), "error")
    finally:
        connection.close()
    _mirror("brand.rule.toggled", rule_id)
    return _flash("studio_panel.brand_page", "Rule " + ("enabled." if active else "disabled."), "ok")


@studio_bp.post("/studio/brand/audience")
def brand_audience_save() -> Any:
    connection = _open()
    try:
        data = brand.get_brand(connection)
        if data is None:
            return _flash("studio_panel.brand_page", "Load the brand before editing it.", "error")
        profile_id = data["profile"]["profile_id"]
        segment_id = (request.form.get("segment_id") or "").strip() or None
        platforms = [
            part.strip()
            for part in request.form.get("platforms", "").split(",")
            if part.strip()
        ]
        try:
            saved = brand.save_audience(
                connection,
                profile_id,
                segment_id=segment_id,
                name=request.form.get("name", ""),
                slug=(request.form.get("slug") or "").strip() or None,
                description=request.form.get("description", ""),
                platforms=platforms,
                active=request.form.get("active", "1") == "1",
                actor=g.session.admin_id,
            )
        except ValueError as exc:
            return _flash("studio_panel.brand_page", str(exc), "error")
    finally:
        connection.close()
    _mirror("brand.audience.saved", saved["slug"])
    return _flash("studio_panel.brand_page", "Audience segment saved.", "ok")


@studio_bp.post("/studio/brand/audience/toggle")
def brand_audience_toggle() -> Any:
    connection = _open()
    try:
        segment_id = request.form.get("segment_id", "")
        active = request.form.get("active") == "1"
        try:
            brand.set_active(
                connection, "audience_segments", "segment_id", segment_id, active, actor=g.session.admin_id
            )
        except ValueError as exc:
            return _flash("studio_panel.brand_page", str(exc), "error")
    finally:
        connection.close()
    _mirror("brand.audience.toggled", segment_id)
    return _flash("studio_panel.brand_page", "Audience " + ("enabled." if active else "disabled."), "ok")


# -- settings routes --------------------------------------------------------


@studio_bp.get("/studio/settings")
def settings_page() -> Any:
    settings = _settings()
    path = env_path()
    connection = _open()
    try:
        secret_rows = secrets.list_secrets(connection, settings)
    finally:
        connection.close()
    context = _context(
        "Settings & Integrations",
        "settings",
        env_path=str(path),
        env_rows=envsettings.masked_view(path),
        env_summary=envsettings.import_summary(path),
        checks=envsettings.connection_checks(settings, env_path=path),
        secret_rows=secret_rows,
    )
    return render_template("studio_settings.html", **context)


@studio_bp.post("/studio/settings/env")
def settings_env_save() -> Any:
    path = env_path()
    updates: dict[str, str] = {}
    for key in envsettings.KNOWN_KEYS:
        if key not in request.form:
            continue
        value = request.form.get(key, "")
        if key in envsettings.SECRET_KEYS and value == "":
            # An empty secret box means "keep the current value", never "erase it".
            continue
        updates[key] = value
    try:
        result = envsettings.update_env_file(path, updates, actor=g.session.admin_id)
    except ValueError as exc:
        return _flash("studio_panel.settings_page", str(exc), "error")
    if result["changed"]:
        _mirror("settings.env.updated", ",".join(result["written"] + result["removed"]))
        return _flash(
            "studio_panel.settings_page",
            f".env updated ({len(result['written'])} written, {len(result['removed'])} removed). {result['runtime_note']}",
            "ok",
        )
    return _flash("studio_panel.settings_page", "No .env change was needed.", "ok")


@studio_bp.post("/studio/settings/secret")
def settings_secret_set() -> Any:
    settings = _settings()
    connection = _open()
    try:
        try:
            view = secrets.set_secret(
                connection,
                settings,
                request.form.get("name", ""),
                request.form.get("value", ""),
                provider=request.form.get("provider", ""),
                purpose=request.form.get("purpose", ""),
                actor=g.session.admin_id,
            )
        except (ValueError, secrets.SecretVaultError) as exc:
            return _flash("studio_panel.settings_page", str(exc), "error")
    finally:
        connection.close()
    _mirror("secret.set", view["name"])
    return _flash("studio_panel.settings_page", f"Secret “{view['name']}” stored encrypted ({view['protection']}).", "ok")


@studio_bp.post("/studio/settings/secret/revoke")
def settings_secret_revoke() -> Any:
    settings = _settings()
    connection = _open()
    try:
        name = request.form.get("name", "")
        try:
            view = secrets.delete_secret(connection, settings, name, actor=g.session.admin_id)
        except secrets.SecretVaultError as exc:
            return _flash("studio_panel.settings_page", str(exc), "error")
    finally:
        connection.close()
    _mirror("secret.revoke", view["name"])
    return _flash("studio_panel.settings_page", f"Secret “{view['name']}” revoked and its ciphertext file removed.", "ok")


# -- research routes (MB2-01..05) --------------------------------------------

_RESEARCH_FILTER_KEYS = ("pillar", "status", "relevance", "quality", "date_from", "date_to")


def _research_filters() -> dict[str, str]:
    filters = {key: str(request.args.get(key, "")).strip() for key in _RESEARCH_FILTER_KEYS}
    try:
        float(filters["relevance"]) if filters["relevance"] else None
    except ValueError:
        filters["relevance"] = ""
    return filters


@studio_bp.get("/studio/research")
def research_page() -> Any:
    connection = _open()
    try:
        sources = research.list_sources(connection)
        filters = _research_filters()
        error = ""
        topics: list[dict[str, Any]] = []
        try:
            topics = research.list_topics(
                connection,
                pillar=filters["pillar"],
                status=filters["status"],
                min_relevance=float(filters["relevance"]) if filters["relevance"] else None,
                source_quality=filters["quality"],
                date_from=filters["date_from"],
                date_to=filters["date_to"],
            )
        except ValueError as exc:
            error = str(exc)
        pillars: set[str] = set(brand.PILLAR_SLUGS) if hasattr(brand, "PILLAR_SLUGS") else set()
        for source in sources:
            if source["pillar_slug"]:
                pillars.add(source["pillar_slug"])
        for topic in topics:
            if topic["pillar_slug"]:
                pillars.add(topic["pillar_slug"])
        for topic in topics:
            try:
                topic["dossier"] = dossier.build_dossier(connection, topic["topic_id"])
            except Exception:  # noqa: BLE001 - a dossier read must never blank the page
                topic["dossier"] = None
        if not pillars:
            try:
                brand_data = brand.get_brand(connection)
            except Exception:
                brand_data = None
            if brand_data:
                pillars = {p["slug"] for p in brand_data["pillars"] if p["active"]}
    finally:
        connection.close()
    context = _context(
        "Research & Intelligence",
        "research",
        sources=sources,
        topics=topics,
        filters=filters,
        filter_error=error,
        pillar_options=sorted(pillars),
        status_options=research.TOPIC_STATUSES,
        reliability_options=research.RELIABILITIES,
        kind_options=research.SOURCE_KINDS,
        document_type_options=[value for value in dossier.DOCUMENT_TYPES if value],
        weights=scoring.WEIGHTS,
    )
    return render_template("studio_research.html", **context)


@studio_bp.post("/studio/research/sources/seed")
def research_sources_seed() -> Any:
    connection = _open()
    try:
        result = research.seed_sources(connection, actor=g.session.admin_id)
    finally:
        connection.close()
    if result["changed"]:
        _mirror("research.sources.seeded", f"created {result['created']}")
        return _flash("studio_panel.research_page", f"Loaded {result['created']} default research sources.", "ok")
    return _flash("studio_panel.research_page", "Default research sources are already loaded.", "warn")


@studio_bp.post("/studio/research/source")
def research_source_save() -> Any:
    connection = _open()
    try:
        source = research.save_source(
            connection,
            source_id=(request.form.get("source_id") or "").strip() or None,
            name=request.form.get("name", ""),
            url=request.form.get("url", ""),
            kind=request.form.get("kind", "rss"),
            category=request.form.get("category", ""),
            pillar_slug=request.form.get("pillar_slug", ""),
            reliability=request.form.get("reliability", "unrated"),
            reliability_note=request.form.get("reliability_note", ""),
            active=bool(request.form.get("active")),
            actor=g.session.admin_id,
        )
    except ValueError as exc:
        return _flash("studio_panel.research_page", str(exc), "error")
    finally:
        connection.close()
    _mirror("research.source.saved", source["name"])
    return _flash("studio_panel.research_page", f"Source “{source['name']}” saved.", "ok")


@studio_bp.post("/studio/research/source/toggle")
def research_source_toggle() -> Any:
    connection = _open()
    try:
        source_id = request.form.get("source_id", "")
        active = request.form.get("active") == "1"
        try:
            source = research.set_source_active(connection, source_id, active, actor=g.session.admin_id)
        except ValueError as exc:
            return _flash("studio_panel.research_page", str(exc), "error")
    finally:
        connection.close()
    _mirror("research.source.toggled", f"{source['name']} active={source['active']}")
    state = "enabled" if source["active"] else "disabled"
    return _flash("studio_panel.research_page", f"Source “{source['name']}” {state}.", "ok")


@studio_bp.post("/studio/research/topic/action")
def research_topic_action() -> Any:
    connection = _open()
    try:
        topic_id = request.form.get("topic_id", "")
        action = request.form.get("action", "")
        try:
            topic = research.decide_topic(
                connection,
                topic_id,
                action,
                reason=request.form.get("reason", ""),
                actor=g.session.admin_id,
            )
        except ValueError as exc:
            return _flash("studio_panel.research_page", str(exc), "error")
    finally:
        connection.close()
    _mirror(f"research.topic.{action}", topic["title"][:200])
    return _flash(
        "studio_panel.research_page",
        f"Topic “{topic['title'][:80]}” marked {topic['status'].replace('_', ' ')}.",
        "ok",
    )


@studio_bp.post("/studio/research/topic/score")
def research_topic_score() -> Any:
    connection = _open()
    try:
        topic_id = request.form.get("topic_id", "")
        risk = (request.form.get("editorial_risk") or "").strip() or None
        risk_notes = request.form.get("risk_notes") if "risk_notes" in request.form else None
        try:
            score = scoring.score_topic(
                connection,
                topic_id,
                editorial_risk=risk,
                risk_notes=risk_notes,
                actor=g.session.admin_id,
            )
        except ValueError as exc:
            return _flash("studio_panel.research_page", str(exc), "error")
    finally:
        connection.close()
    _mirror("research.topic.scored", f"{topic_id} total={score['total']}")
    return _flash(
        "studio_panel.research_page",
        f"Topic scored {score['total']} (risk {score['editorial_risk']}, stored separately).",
        "ok",
    )


@studio_bp.post("/studio/research/topic/dossier")
def research_topic_dossier() -> Any:
    connection = _open()
    try:
        topic_id = request.form.get("topic_id", "")
        contradictions = [
            line.strip()
            for line in (request.form.get("contradictions") or "").splitlines()
            if line.strip()
        ]
        questions = [
            line.strip()
            for line in (request.form.get("unresolved_questions") or "").splitlines()
            if line.strip()
        ]
        document_type = (
            request.form.get("document_type")
            if "document_type" in request.form
            else None
        )
        try:
            updated = dossier.update_dossier(
                connection,
                topic_id,
                contradictions=contradictions,
                unresolved_questions=questions,
                document_type=document_type,
                notes=request.form.get("notes", ""),
                actor=g.session.admin_id,
            )
        except ValueError as exc:
            return _flash("studio_panel.research_page", str(exc), "error")
    finally:
        connection.close()
    _mirror("research.topic.dossier_updated", updated["title"][:200])
    return _flash(
        "studio_panel.research_page",
        f"Research dossier saved for “{updated['title'][:80]}”.",
        "ok",
    )


@studio_bp.post("/studio/research/source/fetch")
def research_source_fetch() -> Any:
    connection = _open()
    try:
        try:
            result = research.collect_from_source(
                connection, request.form.get("source_id", ""), actor=g.session.admin_id
            )
        except ValueError as exc:
            return _flash("studio_panel.research_page", str(exc), "error")
    finally:
        connection.close()
    _mirror("research.source.fetched", f"{result['source_id']} created={result['created']}")
    return _flash(
        "studio_panel.research_page",
        f"Fetched {result['items']} item(s): {result['created']} new, "
        f"{result['duplicates']} duplicate(s), {result['skipped']} skipped.",
        "ok",
    )


# -- Script Studio ------------------------------------------------------------


@studio_bp.get("/studio/scripts")
def scripts_page() -> Any:
    connection = _open()
    briefs: list[dict[str, Any]] = []
    script_list: list[dict[str, Any]] = []
    selected_brief = ""
    selected_topic = ""
    selected_campaign = ""
    selected: dict[str, Any] | None = None
    coverage: dict[str, Any] | None = None
    coverage_error = ""
    diff: dict[str, Any] | None = None
    diff_error = ""
    topics: list[dict[str, Any]] = []
    campaign_options: list[dict[str, Any]] = []
    try:
        briefs = scripts.list_briefs(connection)
        selected_brief = str(request.args.get("brief", "")).strip()
        if selected_brief and not any(b["brief_item_id"] == selected_brief for b in briefs):
            selected_brief = ""
        if not selected_brief and briefs:
            selected_brief = briefs[0]["brief_item_id"]
        selected_topic = str(request.args.get("topic", "")).strip()
        selected_campaign = str(request.args.get("campaign", "")).strip()
        if selected_brief:
            script_list = scripts.list_scripts(connection, brief_item_id=selected_brief)
        selected_id = str(request.args.get("item", "")).strip()
        if not selected_id and script_list:
            selected_id = script_list[0]["item_id"]
        if selected_id:
            try:
                selected = scripts.get_script(connection, selected_id)
            except scripts.ScriptError as exc:
                coverage_error = str(exc)
            if selected is not None:
                try:
                    coverage = scripts.claim_coverage(connection, selected_id)
                except scripts.ScriptError as exc:
                    coverage_error = str(exc)
                from_v = str(request.args.get("from_version", "")).strip()
                to_v = str(request.args.get("to_version", "")).strip()
                if from_v and to_v:
                    try:
                        diff = scripts.diff_versions(
                            connection, selected_id, int(from_v), int(to_v)
                        )
                    except (scripts.ScriptError, ValueError) as exc:
                        diff_error = str(exc)
        try:
            topics = research.list_topics(connection, limit=100)
        except Exception:  # noqa: BLE001 - a picker read must never blank the page
            topics = []
        try:
            campaign_options = campaigns.list_campaigns(connection, limit=100)
        except Exception:  # noqa: BLE001
            campaign_options = []
    finally:
        connection.close()
    existing_by_format = {row["format"]: row for row in script_list}
    context = _context(
        "Script Studio",
        "scripts",
        briefs=briefs,
        selected_brief=selected_brief,
        selected_topic=selected_topic,
        selected_campaign=selected_campaign,
        script_list=script_list,
        existing_by_format=existing_by_format,
        selected=selected,
        coverage=coverage,
        coverage_error=coverage_error,
        diff=diff,
        diff_error=diff_error,
        format_options=[
            (fmt, formats.FORMAT_LABELS.get(fmt, fmt), formats.PLATFORM_FOR_FORMAT.get(fmt, ""))
            for fmt in formats.FORMATS
        ],
        topics=topics,
        campaign_options=campaign_options,
    )
    return render_template("studio_scripts.html", **context)


@studio_bp.post("/studio/scripts/generate")
def scripts_generate() -> Any:
    brief_item_id = (request.form.get("brief_item_id") or "").strip()
    fmt = (request.form.get("format") or "").strip()
    topic_id = (request.form.get("topic_id") or "").strip()
    campaign_id = (request.form.get("campaign_id") or "").strip()
    brief_version = (request.form.get("brief_version") or "").strip() or None
    values = {"brief": brief_item_id, "topic": topic_id, "campaign": campaign_id}
    connection = _open()
    try:
        try:
            script = scripts.generate_script(
                connection,
                brief_item_id,
                fmt,
                brief_version=brief_version,
                topic_id=topic_id,
                campaign_id=campaign_id,
                actor=g.session.admin_id,
            )
        except scripts.ScriptError as exc:
            return _flash("studio_panel.scripts_page", str(exc), "error", **values)
    finally:
        connection.close()
    _mirror(
        "editorial.script.generated",
        f"{script['item_id']} {script['format']} v{script['current_version']}",
    )
    return _flash(
        "studio_panel.scripts_page",
        f"{script['format_label']} saved as version {script['current_version']}.",
        "ok",
        brief=brief_item_id,
        topic=topic_id,
        campaign=campaign_id,
        item=script["item_id"],
    )


@studio_bp.post("/studio/scripts/edit")
def scripts_edit() -> Any:
    item_id = (request.form.get("item_id") or "").strip()
    brief_item_id = (request.form.get("brief_item_id") or "").strip()
    text = request.form.get("text", "")
    note = request.form.get("note", "")
    values = {"brief": brief_item_id, "item": item_id}
    connection = _open()
    try:
        try:
            script = scripts.edit_script(
                connection, item_id, text, note=note, actor=g.session.admin_id
            )
        except scripts.ScriptError as exc:
            return _flash("studio_panel.scripts_page", str(exc), "error", **values)
    finally:
        connection.close()
    _mirror(
        "editorial.script.edited",
        f"{item_id} v{script['current_version']}",
    )
    return _flash(
        "studio_panel.scripts_page",
        f"Saved as version {script['current_version']}. Earlier versions are unchanged.",
        "ok",
        **values,
    )


# -- publishing and scheduling (Phase 6) -------------------------------------


@studio_bp.get("/studio/publishing")
def publishing_page() -> Any:
    """Publishing & Scheduling. A GET writes nothing and probes nothing."""
    connection = _open()
    try:
        matrix = publishing.capability_matrix(connection)
        controls = publishing.controls_state(connection)
        records = publishing.list_publications(connection, limit=100)
        counts = publishing.publication_counts(connection)
        upcoming = publishing.upcoming_publications(connection, limit=10)
        accounts = publishing.list_accounts(connection)
        selected_id = (request.args.get("pub") or "").strip()
        selected = publishing.get_publication(connection, selected_id) if selected_id else None
        package: dict[str, Any] | None = None
        package_error = ""
        if selected is not None:
            try:
                package = publishing.manual_package(connection, selected["publication_id"])
            except publishing.PublishingError as exc:
                package_error = str(exc)
    finally:
        connection.close()
    context = _context(
        "Publishing & Scheduling",
        "publishing",
        matrix=matrix,
        controls=controls,
        records=records,
        counts=counts,
        upcoming=upcoming,
        accounts=accounts,
        selected=selected,
        package=package,
        package_error=package_error,
        auto_platforms=[name for name in publishing.PLATFORMS if name != "mock"],
    )
    return render_template("studio_publishing.html", **context)


@studio_bp.get("/studio/publishing/publications/<publication_id>/package")
def publishing_package_download(publication_id: str) -> Any:
    connection = _open()
    try:
        try:
            package = publishing.manual_package(connection, publication_id)
        except publishing.PublishingError as exc:
            return _flash("studio_panel.publishing_page", str(exc), "error", pub=publication_id)
    finally:
        connection.close()
    safe_name = "".join(ch for ch in publication_id if ch.isalnum() or ch in "-_") or "package"
    response = Response(package["markdown"], mimetype="text/markdown; charset=utf-8")
    response.headers["Content-Disposition"] = f'attachment; filename="{safe_name}-package.md"'
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@studio_bp.post("/studio/publishing/controls/pause")
def publishing_control_pause() -> Any:
    platform = (request.form.get("platform") or "").strip()
    reason = request.form.get("reason", "")
    connection = _open()
    try:
        try:
            state = publishing.pause_control(
                connection, actor=g.session.admin_id, reason=reason, platform=platform
            )
        except publishing.PublishingError as exc:
            return _flash("studio_panel.publishing_page", str(exc), "error")
    finally:
        connection.close()
    _mirror("publishing.controls.paused", platform or "master")
    target = "the master pause" if not platform else f"{platform} hold"
    return _flash("studio_panel.publishing_page", f"{target} is now on.", "ok")


@studio_bp.post("/studio/publishing/controls/resume")
def publishing_control_resume() -> Any:
    platform = (request.form.get("platform") or "").strip()
    reason = request.form.get("reason", "")
    connection = _open()
    try:
        try:
            publishing.resume_control(
                connection, actor=g.session.admin_id, reason=reason, platform=platform
            )
        except publishing.PublishingError as exc:
            return _flash("studio_panel.publishing_page", str(exc), "error")
    finally:
        connection.close()
    _mirror("publishing.controls.resumed", platform or "master")
    target = "the master pause" if not platform else f"{platform} hold"
    return _flash("studio_panel.publishing_page", f"{target} is now off.", "ok")


@studio_bp.post("/studio/publishing/controls/automatic")
def publishing_control_automatic() -> Any:
    platform = (request.form.get("platform") or "").strip()
    enabled = request.form.get("enabled") == "1"
    confirm = request.form.get("confirm") == "on"
    reason = request.form.get("reason", "")
    connection = _open()
    try:
        try:
            publishing.set_automatic(
                connection,
                platform,
                enabled=enabled,
                actor=g.session.admin_id,
                confirm=confirm,
                reason=reason,
            )
        except publishing.PublishingError as exc:
            return _flash("studio_panel.publishing_page", str(exc), "error")
    finally:
        connection.close()
    _mirror("publishing.controls.automatic", f"{platform} {'on' if enabled else 'off'}")
    return _flash(
        "studio_panel.publishing_page",
        f"Unattended publishing on {platform} is now {'on' if enabled else 'off'}.",
        "ok",
    )


@studio_bp.post("/studio/publishing/publications/<publication_id>/mark-posted")
def publishing_mark_posted(publication_id: str) -> Any:
    external_id = request.form.get("external_id", "")
    url = request.form.get("url", "")
    note = request.form.get("note", "")
    connection = _open()
    try:
        try:
            record = publishing.mark_posted(
                connection,
                publication_id,
                actor=g.session.admin_id,
                external_id=external_id,
                url=url,
                note=note,
                settings=_settings(),
            )
        except publishing.PublishingError as exc:
            return _flash(
                "studio_panel.publishing_page", str(exc), "error", pub=publication_id
            )
    finally:
        connection.close()
    _mirror("publishing.publication.marked_posted", f"{publication_id} {record['platform']}")
    return _flash(
        "studio_panel.publishing_page",
        "Recorded as posted by you. It stays unverified against the platform until a status "
        "lookup confirms it.",
        "ok",
        pub=publication_id,
    )


@studio_bp.post("/studio/publishing/publications/<publication_id>/cancel")
def publishing_cancel(publication_id: str) -> Any:
    reason = request.form.get("reason", "")
    connection = _open()
    try:
        try:
            publishing.cancel_publication(
                connection, publication_id, actor=g.session.admin_id, reason=reason
            )
        except publishing.PublishingError as exc:
            return _flash(
                "studio_panel.publishing_page", str(exc), "error", pub=publication_id
            )
    finally:
        connection.close()
    _mirror("publishing.publication.cancelled", publication_id)
    return _flash(
        "studio_panel.publishing_page",
        "Publication cancelled. Nothing will be sent for it.",
        "ok",
        pub=publication_id,
    )


@studio_bp.post("/studio/publishing/publications/<publication_id>/verify")
def publishing_verify(publication_id: str) -> Any:
    connection = _open()
    try:
        try:
            result = publishing.verify_publication(
                connection, publication_id, actor=g.session.admin_id
            )
        except publishing.PublishingError as exc:
            return _flash(
                "studio_panel.publishing_page", str(exc), "error", pub=publication_id
            )
    finally:
        connection.close()
    _mirror("publishing.publication.verified", publication_id)
    if result["verified"]:
        message = "The platform status lookup confirmed this publication."
        return _flash("studio_panel.publishing_page", message, "ok", pub=publication_id)
    return _flash(
        "studio_panel.publishing_page",
        "Not verified: " + (result.get("why") or "the platform did not confirm it"),
        "warn",
        pub=publication_id,
    )


# -- goals, experiments and performance (Phase 7) ----------------------------

_GOAL_EDITABLE = (
    "title",
    "description",
    "goal_type",
    "scope",
    "owner",
    "metric",
    "unit",
    "baseline_value",
    "target_value",
    "deadline",
    "measurement_source",
)

_EXPERIMENT_EDITABLE = (
    "name",
    "hypothesis",
    "status",
    "pillar_slug",
    "format",
    "platform",
    "metric",
    "minimum_n",
    "variant_a",
    "variant_b",
    "started_at",
    "ended_at",
    "outcome",
    "conclusion",
)


@studio_bp.get("/studio/goals")
def goals_page() -> Any:
    """Goals & KPI plus the experiment registry. A GET writes nothing."""
    goal_type = (request.args.get("type") or "").strip().lower()
    status = (request.args.get("status") or "").strip().lower()
    include_demo = request.args.get("demo") != "0"
    selected_id = (request.args.get("goal") or "").strip()
    filter_error = ""
    connection = _open()
    try:
        try:
            rows = goals.list_goals(
                connection, goal_type=goal_type, status=status, include_demo=include_demo
            )
        except goals.GoalError as exc:
            filter_error = str(exc)
            goal_type, status = "", ""
            rows = goals.list_goals(connection, include_demo=include_demo)
        summary = goals.goal_summary(connection)
        selected = None
        if selected_id:
            try:
                selected = goals.get_goal(connection, selected_id)
            except goals.GoalError as exc:
                filter_error = str(exc)
        experiment_rows = experiments.list_experiments(connection)
    finally:
        connection.close()
    context = _context(
        "Goals & KPI",
        "goals",
        goals=rows,
        summary=summary,
        selected=selected,
        experiments=experiment_rows,
        experiment_statuses=experiments.STATUSES,
        experiment_status_labels=experiments.STATUS_LABELS,
        goal_types=goals.GOAL_TYPES,
        goal_type_labels=goals.GOAL_TYPE_LABELS,
        goal_type_meanings=goals.GOAL_TYPE_MEANINGS,
        scopes=goals.SCOPES,
        goal_statuses=goals.STATUSES,
        goal_status_labels=goals.STATUS_LABELS,
        methods=goals.METHODS,
        source_status_labels=goals.SOURCE_STATUS_LABELS,
        formats=formats.FORMATS,
        format_labels=formats.FORMAT_LABELS,
        platforms=publishing.PLATFORMS,
        metrics=analytics_store.metric_names(),
        filters={"type": goal_type, "status": status, "demo": include_demo},
        filter_error=filter_error,
    )
    return render_template("studio_goals.html", **context)


@studio_bp.get("/studio/performance")
def performance_page() -> Any:
    """Analytics & Performance. Compares stored observations; a GET writes nothing."""
    metric = (request.args.get("metric") or "").strip().lower()
    dimension = (request.args.get("dimension") or "format").strip().lower()
    platform = (request.args.get("platform") or "").strip().lower()
    source = (request.args.get("source") or "").strip().lower()
    day_from = (request.args.get("day_from") or "").strip()
    day_to = (request.args.get("day_to") or "").strip()
    minimum_raw = (request.args.get("minimum_n") or "").strip()
    error = ""
    minimum_n = performance.DEFAULT_MINIMUM_N
    if minimum_raw:
        try:
            minimum_n = int(minimum_raw)
        except ValueError:
            error = "minimum_n must be a whole number"
    connection = _open()
    try:
        try:
            data = performance.overview(
                connection,
                metric=metric,
                dimension=dimension or "format",
                platform=platform,
                source=source,
                day_from=day_from,
                day_to=day_to,
                minimum_n=minimum_n,
            )
        except performance.PerformanceError as exc:
            error = str(exc)
            data = performance.overview(connection)
    finally:
        connection.close()
    context = _context(
        "Analytics & Performance",
        "performance",
        overview=data,
        comparison=data["comparison"],
        filters={
            "metric": metric,
            "dimension": data["dimension"],
            "platform": platform,
            "source": source,
            "day_from": day_from,
            "day_to": day_to,
            "minimum_n": minimum_raw or str(performance.DEFAULT_MINIMUM_N),
        },
        error=error,
        dimension_labels=performance.DIMENSION_LABELS,
        platforms=analytics_store.PLATFORMS,
        sources=analytics_store.SOURCES,
    )
    return render_template("studio_performance.html", **context)


@studio_bp.post("/studio/goals/create")
def goals_create() -> Any:
    form = request.form
    connection = _open()
    try:
        try:
            goal = goals.create_goal(
                connection,
                title=form.get("title", ""),
                description=form.get("description", ""),
                goal_type=form.get("goal_type", "operational"),
                scope=form.get("scope", "brand"),
                owner=form.get("owner", "owner"),
                metric=form.get("metric", ""),
                unit=form.get("unit", ""),
                baseline_value=form.get("baseline_value", ""),
                target_value=form.get("target_value", ""),
                deadline=form.get("deadline", ""),
                measurement_source=form.get("measurement_source", ""),
                is_demo=form.get("is_demo") == "1",
                actor=g.session.admin_id,
            )
        except goals.GoalError as exc:
            return _flash("studio_panel.goals_page", str(exc), "error")
    finally:
        connection.close()
    _mirror("goals.goal.created", f"{goal['goal_id']} {goal['title']}")
    return _flash(
        "studio_panel.goals_page",
        "Goal created unset. It stays unset until a target or a measurement is recorded.",
        "ok",
        goal=goal["goal_id"],
    )


@studio_bp.post("/studio/goals/<goal_id>/update")
def goals_update(goal_id: str) -> Any:
    form = request.form
    fields = {name: form.get(name, "") for name in _GOAL_EDITABLE if name in form}
    if "is_demo_present" in form:
        fields["is_demo"] = form.get("is_demo") == "1"
    connection = _open()
    try:
        try:
            goals.update_goal(connection, goal_id, actor=g.session.admin_id, **fields)
        except goals.GoalError as exc:
            return _flash("studio_panel.goals_page", str(exc), "error", goal=goal_id)
    finally:
        connection.close()
    _mirror("goals.goal.updated", goal_id)
    return _flash("studio_panel.goals_page", "Goal updated.", "ok", goal=goal_id)


@studio_bp.post("/studio/goals/<goal_id>/delete")
def goals_delete(goal_id: str) -> Any:
    connection = _open()
    try:
        try:
            result = goals.delete_goal(connection, goal_id, actor=g.session.admin_id)
        except goals.GoalError as exc:
            return _flash("studio_panel.goals_page", str(exc), "error", goal=goal_id)
    finally:
        connection.close()
    _mirror("goals.goal.deleted", goal_id)
    return _flash(
        "studio_panel.goals_page",
        f"Goal deleted with {result['measurements_deleted']} measurement(s).",
        "ok",
    )


@studio_bp.post("/studio/goals/<goal_id>/measurements")
def goals_measurement(goal_id: str) -> Any:
    form = request.form
    connection = _open()
    try:
        try:
            result = goals.record_measurement(
                connection,
                goal_id,
                value=form.get("value", ""),
                method=form.get("method", "manual"),
                period_start=form.get("period_start", ""),
                period_end=form.get("period_end", ""),
                formula=form.get("formula", ""),
                source_ref=form.get("source_ref", ""),
                retrieved_at=form.get("retrieved_at", ""),
                notes=form.get("notes", ""),
                actor=g.session.admin_id,
            )
        except goals.GoalError as exc:
            return _flash("studio_panel.goals_page", str(exc), "error", goal=goal_id)
    finally:
        connection.close()
    _mirror(
        "goals.measurement.recorded",
        f"{goal_id} {result['measurement']['value']} ({result['measurement']['method']})",
    )
    return _flash(
        "studio_panel.goals_page",
        f"Measurement recorded by {result['measurement']['method']}. Current value is now "
        f"{result['goal']['current_value']}.",
        "ok",
        goal=goal_id,
    )


@studio_bp.post("/studio/goals/<goal_id>/measurements/from-analytics")
def goals_measurement_from_analytics(goal_id: str) -> Any:
    form = request.form
    connection = _open()
    try:
        try:
            result = goals.record_from_analytics(
                connection,
                goal_id,
                metric=form.get("metric", ""),
                platform=form.get("platform", ""),
                day_from=form.get("day_from", ""),
                day_to=form.get("day_to", ""),
                notes=form.get("notes", ""),
                actor=g.session.admin_id,
            )
        except goals.GoalError as exc:
            return _flash("studio_panel.goals_page", str(exc), "error", goal=goal_id)
    finally:
        connection.close()
    if not result.get("recorded"):
        return _flash(
            "studio_panel.goals_page",
            result.get("reason") or "Nothing was recorded; the goal's value stays missing.",
            "warn",
            goal=goal_id,
        )
    _mirror(
        "goals.measurement.recorded",
        f"{goal_id} from analytics: {result.get('metric') or form.get('metric', '')}",
    )
    return _flash(
        "studio_panel.goals_page",
        f"Recorded {result['measurement']['value']} as the {result.get('aggregation')} of "
        f"{result.get('n')} stored observation(s); the goal keeps that provenance.",
        "ok",
        goal=goal_id,
    )


@studio_bp.post("/studio/experiments/create")
def experiments_create() -> Any:
    form = request.form
    connection = _open()
    try:
        try:
            record = experiments.create_experiment(
                connection,
                name=form.get("name", ""),
                hypothesis=form.get("hypothesis", ""),
                status=form.get("status", "planned"),
                pillar_slug=form.get("pillar_slug", ""),
                format=form.get("format", ""),
                platform=form.get("platform", ""),
                metric=form.get("metric", ""),
                minimum_n=form.get("minimum_n", "5"),
                variant_a=form.get("variant_a", ""),
                variant_b=form.get("variant_b", ""),
                started_at=form.get("started_at", ""),
                ended_at=form.get("ended_at", ""),
                outcome=form.get("outcome", ""),
                conclusion=form.get("conclusion", ""),
                actor=g.session.admin_id,
            )
        except experiments.ExperimentError as exc:
            return _flash("studio_panel.goals_page", str(exc), "error")
    finally:
        connection.close()
    _mirror("experiments.experiment.created", f"{record['experiment_id']} {record['name']}")
    return _flash(
        "studio_panel.goals_page",
        f"Experiment recorded: {record['name']} ({record['status_label']}).",
        "ok",
    )


@studio_bp.post("/studio/experiments/<experiment_id>/update")
def experiments_update(experiment_id: str) -> Any:
    form = request.form
    fields = {name: form.get(name, "") for name in _EXPERIMENT_EDITABLE if name in form}
    connection = _open()
    try:
        try:
            experiments.update_experiment(
                connection, experiment_id, actor=g.session.admin_id, **fields
            )
        except experiments.ExperimentError as exc:
            return _flash("studio_panel.goals_page", str(exc), "error")
    finally:
        connection.close()
    _mirror("experiments.experiment.updated", experiment_id)
    return _flash("studio_panel.goals_page", "Experiment updated.", "ok")


@studio_bp.post("/studio/experiments/<experiment_id>/delete")
def experiments_delete(experiment_id: str) -> Any:
    connection = _open()
    try:
        try:
            experiments.delete_experiment(
                connection, experiment_id, actor=g.session.admin_id
            )
        except experiments.ExperimentError as exc:
            return _flash("studio_panel.goals_page", str(exc), "error")
    finally:
        connection.close()
    _mirror("experiments.experiment.deleted", experiment_id)
    return _flash("studio_panel.goals_page", "Experiment deleted.", "ok")


# -- Phase 8: newsroom executor, agent registry, knowledge base, schedules ----

_RUN_INPUT_FIELDS = (
    "topic_id",
    "title",
    "url",
    "publisher",
    "summary",
    "pillar_slug",
    "published_at",
)
_SCHEDULE_INPUT_FIELDS = (
    "topic_id",
    "title",
    "url",
    "publisher",
    "summary",
    "pillar_slug",
    "published_at",
    "event_date",
    "retrieved_at",
    "content",
)


def _phase8_actor() -> str:
    """The signed-in panel session is the single owner these modules are scoped to."""
    return "owner"


def _form_values(form: Any, names: tuple[str, ...]) -> dict[str, str]:
    values: dict[str, str] = {}
    for name in names:
        value = str(form.get(name, "") or "").strip()
        if value:
            values[name] = value
    return values


@studio_bp.get("/studio/operations")
def operations_page() -> Any:
    """Start Newsroom Run, the agent registry and the run schedules. A GET writes nothing."""
    selected_run_id = (request.args.get("run") or "").strip()
    connection = _open()
    try:
        runs = newsroom_engine.list_runs(connection, limit=10)
        selected_run = (
            newsroom_engine.get_run(connection, selected_run_id) if selected_run_id else None
        )
        agent_rows = agents.list_agents(connection)
        schedule_rows = schedules.list_schedules(connection, actor=_phase8_actor())
    finally:
        connection.close()
    return render_template(
        "studio_operations.html",
        **_context(
            "Operations",
            "operations",
            runs=runs,
            selected_run=selected_run,
            agents=agent_rows,
            registered=bool(agent_rows),
            agent_stages=dict(agents.AGENT_FOR_STAGE),
            protected_scopes=sorted(agents.PROTECTED_SCOPES),
            schedules=schedule_rows,
            schedule_tasks=list(schedules.TASKS),
            schedule_default_tz=schedules.DEFAULT_TZ,
            schedule_note=schedules.NO_SILENT_PUBLISH_NOTE,
            schedule_input_fields=_SCHEDULE_INPUT_FIELDS,
        ),
    )


@studio_bp.post("/studio/newsroom/execute")
def newsroom_execute() -> Any:
    """Start Newsroom Run through the Phase 8 workflow executor."""
    run_input = _form_values(request.form, _RUN_INPUT_FIELDS)
    connection = _open()
    try:
        try:
            result = newsroom_engine.start_newsroom_run(
                connection,
                actor=_phase8_actor(),
                trigger="manual",
                settings=_settings(),
                input=run_input,
            )
        except newsroom_engine.NewsroomError as exc:
            return _flash("studio_panel.operations_page", str(exc), "error")
    finally:
        connection.close()
    run = result.get("run") or {}
    run_id = str(run.get("run_id") or "")
    status = str(result.get("status") or run.get("status") or "")
    level = "ok" if result.get("created") else "warn"
    message = str(result.get("message") or f"Newsroom run is {status or 'queued'}.")
    _mirror("workflow.run.started", f"{run_id} {status}")
    values: dict[str, Any] = {"run": run_id} if run_id else {}
    return _flash("studio_panel.operations_page", message, level, **values)


@studio_bp.post("/studio/newsroom/runs/<run_id>/retry")
def newsroom_retry(run_id: str) -> Any:
    """Reopen the stopped stage of one run; ``force`` overrides the attempt limit."""
    force = request.form.get("force") == "1"
    connection = _open()
    try:
        try:
            result = newsroom_engine.retry_run(
                connection,
                run_id,
                settings=_settings(),
                actor=_phase8_actor(),
                force=force,
            )
        except newsroom_engine.NewsroomError as exc:
            return _flash("studio_panel.operations_page", str(exc), "error", run=run_id)
    finally:
        connection.close()
    status = str(result.get("status") or "")
    _mirror("workflow.run.retried", f"{run_id} {status} force={force}")
    level = "ok" if status not in ("failed", "blocked") else "warn"
    return _flash(
        "studio_panel.operations_page",
        f"Run retried: {status or 'queued'}.",
        level,
        run=run_id,
    )


@studio_bp.post("/studio/agents/register")
def agents_register() -> Any:
    """Register the nine newsroom agents when the registry is empty; never overwrites."""
    connection = _open()
    try:
        try:
            before = len(agents.list_agents(connection))
            after = agents.ensure_agents(connection, actor=_phase8_actor())
        except agents.AgentError as exc:
            return _flash("studio_panel.operations_page", str(exc), "error")
    finally:
        connection.close()
    created = len(after) - before
    if created:
        _mirror("agents.registered", f"created={created}")
        return _flash(
            "studio_panel.operations_page",
            f"Registered {created} agent(s); {len(after)} agents are now in the registry.",
            "ok",
        )
    return _flash(
        "studio_panel.operations_page",
        "All nine agents were already registered; existing settings were left untouched.",
        "warn",
    )


@studio_bp.post("/studio/agents/<agent>/toggle")
def agent_toggle(agent: str) -> Any:
    """Enable or disable one registered agent with a visible reason."""
    form = request.form
    enabled = form.get("enabled") == "1"
    reason = str(form.get("reason") or "").strip()[:300]
    connection = _open()
    try:
        try:
            updated = agents.set_enabled(
                connection, agent, enabled, actor=_phase8_actor(), reason=reason
            )
        except agents.AgentError as exc:
            return _flash("studio_panel.operations_page", str(exc), "error")
    finally:
        connection.close()
    name = str(updated.get("name") or agent)
    _mirror("agents.enabled" if enabled else "agents.disabled", f"{name} {reason}".strip())
    return _flash(
        "studio_panel.operations_page",
        f"{name} is now {'enabled' if enabled else 'disabled'}.",
        "ok",
    )


@studio_bp.get("/studio/knowledge")
def knowledge_page() -> Any:
    """Search the knowledge base and record owner notes. A GET writes nothing."""
    query = str(request.args.get("q") or "").strip()[:200]
    kind = str(request.args.get("kind") or "").strip().lower()
    campaign_id = str(request.args.get("campaign_id") or "").strip()[:80]
    topic_id = str(request.args.get("topic_id") or "").strip()[:80]
    filter_error = ""
    connection = _open()
    try:
        stats = knowledge.stats(connection, actor=_phase8_actor())
        try:
            found = knowledge.search(
                connection,
                query,
                actor=_phase8_actor(),
                kinds=[kind] if kind else None,
                campaign_id=campaign_id,
                topic_id=topic_id,
                limit=25,
            )
        except knowledge.KnowledgeError as exc:
            filter_error = str(exc)
            kind = ""
            found = knowledge.search(connection, query, actor=_phase8_actor(), limit=25)
    finally:
        connection.close()
    results = found.get("results") or []
    return render_template(
        "studio_knowledge.html",
        **_context(
            "Knowledge Base",
            "knowledge",
            stats=stats,
            results=results,
            result_count=len(results),
            search_note=str(found.get("note") or ""),
            used_fts=bool(found.get("fts")),
            kinds=list(knowledge.KINDS),
            filters={
                "q": query,
                "kind": kind,
                "campaign_id": campaign_id,
                "topic_id": topic_id,
            },
            filter_error=filter_error,
            max_body=knowledge.MAX_BODY,
        ),
    )


@studio_bp.post("/studio/knowledge/notes")
def knowledge_note_create() -> Any:
    """Save one owner note into the knowledge base (kind ``note``)."""
    form = request.form
    tags = [part.strip() for part in str(form.get("tags") or "").split(",") if part.strip()]
    connection = _open()
    try:
        try:
            entry = knowledge.upsert_entry(
                connection,
                kind="note",
                title=form.get("title", ""),
                body=form.get("body", ""),
                tags=tags,
                campaign_id=form.get("campaign_id", ""),
                topic_id=form.get("topic_id", ""),
                source_ref=form.get("source_ref", ""),
                evidence_ref=form.get("evidence_ref", ""),
                actor=_phase8_actor(),
            )
        except knowledge.KnowledgeError as exc:
            return _flash("studio_panel.knowledge_page", str(exc), "error")
    finally:
        connection.close()
    _mirror("knowledge.note.saved", f"{entry['entry_id']} {entry['title']}")
    return _flash("studio_panel.knowledge_page", f"Note saved: {entry['title']}.", "ok")


@studio_bp.post("/studio/knowledge/rebuild")
def knowledge_rebuild() -> Any:
    """Re-index every source into the knowledge base and resync the FTS index."""
    connection = _open()
    try:
        try:
            result = knowledge.rebuild_index(connection, actor=_phase8_actor())
        except knowledge.KnowledgeError as exc:
            return _flash("studio_panel.knowledge_page", str(exc), "error")
    finally:
        connection.close()
    pruned = sum(int(value or 0) for value in (result.get("removed") or {}).values())
    _mirror("knowledge.rebuilt", f"entries={result.get('entries', 0)} pruned={pruned}")
    return _flash(
        "studio_panel.knowledge_page",
        f"Knowledge index rebuilt: {result.get('entries', 0)} entries, {pruned} pruned.",
        "ok",
    )


@studio_bp.post("/studio/schedules/create")
def schedule_create() -> Any:
    """Create one daily schedule for discovery, research or production."""
    form = request.form
    connection = _open()
    try:
        try:
            result = schedules.create_schedule(
                connection,
                task=form.get("task", ""),
                at_local=form.get("at_local", ""),
                tz=form.get("tz", "") or schedules.DEFAULT_TZ,
                name=form.get("name", ""),
                input=_form_values(form, _SCHEDULE_INPUT_FIELDS) or None,
                enabled=form.get("enabled") == "1",
                actor=_phase8_actor(),
                settings=_settings(),
            )
        except schedules.ScheduleError as exc:
            return _flash("studio_panel.operations_page", str(exc), "error")
    finally:
        connection.close()
    if result.get("created"):
        _mirror("schedule.created", str((result.get("schedule") or {}).get("schedule_id", "")))
    level = "ok" if result.get("created") else "warn"
    return _flash(
        "studio_panel.operations_page",
        str(result.get("message") or "Schedule saved."),
        level,
    )


@studio_bp.post("/studio/schedules/<schedule_id>/toggle")
def schedule_toggle(schedule_id: str) -> Any:
    """Enable (re-arm) or disable one schedule."""
    enabled = request.form.get("enabled") == "1"
    connection = _open()
    try:
        try:
            updated = schedules.set_enabled(
                connection,
                schedule_id,
                enabled=enabled,
                actor=_phase8_actor(),
                settings=_settings(),
            )
        except schedules.ScheduleError as exc:
            return _flash("studio_panel.operations_page", str(exc), "error")
    finally:
        connection.close()
    name = str(updated.get("name") or schedule_id)
    next_at = str(updated.get("next_run_at") or "")
    _mirror("schedule.enabled" if enabled else "schedule.disabled", f"{schedule_id} {name}")
    if enabled and next_at:
        message = f"Schedule {name} enabled; next run at {next_at}."
    elif enabled:
        message = f"Schedule {name} enabled."
    else:
        message = f"Schedule {name} disabled."
    return _flash("studio_panel.operations_page", message, "ok")


@studio_bp.post("/studio/schedules/due")
def schedules_due() -> Any:
    """Run whichever schedules are due now, exactly like the scheduler tick."""
    connection = _open()
    try:
        try:
            result = schedules.run_due_schedules(connection, settings=_settings())
        except schedules.ScheduleError as exc:
            return _flash("studio_panel.operations_page", str(exc), "error")
    finally:
        connection.close()
    processed = int(result.get("processed") or 0)
    if not processed:
        return _flash(
            "studio_panel.operations_page", "No schedule is due. Nothing was started.", "warn"
        )
    outcomes = ", ".join(
        f"{item.get('schedule_id', '?')}: {item.get('outcome', '?')}"
        for item in (result.get("results") or [])
    )
    _mirror("schedule.tick", f"processed={processed}")
    note = str(result.get("note") or "")
    message = f"Processed {processed} due schedule(s): {outcomes}."
    if note:
        message = f"{message} {note}"
    return _flash("studio_panel.operations_page", message, "ok")

