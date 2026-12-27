"""Newsroom run executor (Phase 8, MB8-02): **Start Newsroom Run**, one stage at a time.

``start_newsroom_run`` is the single primary action. It creates a ``workflow_runs`` row with the
same twelve stages the Phase 1 contract fixed and then executes them in order, recording a real
outcome on every stage row:

* ``done``     — the handler returned a result; the result is in ``output_json``.
* ``waiting``  — the owner's approval stage. The run pauses at ``awaiting_approval`` and never
  approves on the owner's behalf; resuming re-checks the frozen approval and continues.
* ``blocked``  — a gate said no (master pause, no automatic opt-in, publication not yet due, an
  unverified budget stop). The stage names the reason; nothing was sent.
* ``failed``   — a handler raised, a disabled agent or an out-of-scope agent refused, or the
  platform did not confirm. Attempts are counted; ``retry_run`` reopens the stage up to
  ``max_attempts`` and refuses after that unless the owner forces it.

What the executor does not do is pretend: every stage calls the studio modules that own that
step (research, scoring, dossier, evidence ledger, ideation, scripts, media library, approval,
publishing, analytics, goals). It makes no model call in this version — the stages are
deterministic — and still records the AI-budget decision before every model-capable stage so the
hard stop would refuse the run the day those stages do call a model.

Each agent-owned stage is gated by the agent registry: the named agent must be enabled and must
hold the stage's scope. An agent cannot widen its own scope; agents never change the workflow
state themselves — the executor calls the state machine.
"""

from __future__ import annotations

import json
import re
import sqlite3
import struct
import time
import zlib
from typing import Any, Callable

from lexbrief import budget
from lexbrief.analytics import store as analytics_store
from lexbrief.content.items import ContentStore
from lexbrief.creative import library
from lexbrief.evidence.ledger import EvidenceLedger
from lexbrief.storage.migrations import deterministic_id
from lexbrief.studio import (
    agents,
    approval,
    audit,
    campaigns,
    dossier as dossier_module,
    formats,
    goals,
    ideation,
    publishing,
    research,
    scoring,
    scripts,
    workflow,
)
from lexbrief.sysinfo import utc_now

__all__ = [
    "DEFAULT_FORMATS",
    "DEFAULT_MAX_ATTEMPTS",
    "EXECUTOR_VERSION",
    "MODEL_CAPABLE_STAGES",
    "NewsroomError",
    "RUN_STATUSES",
    "STAGE_STATUSES",
    "StageBlocked",
    "StageFailed",
    "create_run",
    "execute_run",
    "retry_run",
    "start_newsroom_run",
]

EXECUTOR_VERSION = "newsroom-v1"
STAGE_STATUSES = ("pending", "running", "done", "failed", "blocked", "waiting")
RUN_STATUSES = ("queued", "running", "awaiting_approval", "blocked", "failed", "completed")
MODEL_CAPABLE_STAGES = ("research", "verify", "ideate", "draft")
DEFAULT_FORMATS = ("website_article", "linkedin_post", "x_thread")
DEFAULT_MAX_ATTEMPTS = 3

_ACTIVE_RUN_STATUSES = ("queued", "running", "awaiting_approval")
_OPEN_STAGE_STATUSES = ("pending", "waiting")
_APPROVAL_STATE = "AWAITING_CAMPAIGN_APPROVAL"
_DETAIL_NOTE = (
    "Deterministic offline executor: every stage calls the studio module that owns the step and"
    " makes no model call in this version. The AI-budget decision is still recorded before every"
    " model-capable stage."
)

#: The campaign state machine's main line, in order. The executor walks it forwards only.
_STATE_CHAIN: tuple[str, ...] = (
    "DISCOVERED",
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
    "APPROVED",
    "SCHEDULED",
    "PUBLISHING",
    "PUBLISHED",
    "ANALYTICS_COLLECTION",
    "COMPLETED",
)


class NewsroomError(ValueError):
    """A run-level refusal (unknown run, attempts exhausted, bad input). Carries a stable code."""

    def __init__(self, message: str, *, code: str = "newsroom_error") -> None:
        super().__init__(message)
        self.code = code


class StageBlocked(Exception):
    """A gate refused the stage. The run stops as ``blocked`` with the reason recorded."""

    def __init__(self, message: str, *, code: str = "blocked", output: dict | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.output = dict(output or {})


class StageFailed(Exception):
    """The stage did not complete. The run stops as ``failed`` and the attempt is counted."""

    def __init__(self, message: str, *, code: str = "failed", output: dict | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.output = dict(output or {})


class _StageWaiting(Exception):
    """The stage is waiting on the owner (approval). Not a failure, not a block."""

    def __init__(self, output: dict[str, Any]) -> None:
        super().__init__("waiting for the owner")
        self.output = dict(output)


# --------------------------------------------------------------------------- helpers


def _loads(text: Any, fallback: Any) -> Any:
    try:
        value = json.loads(str(text or "") or "null")
    except (TypeError, ValueError):
        return fallback
    return fallback if value is None else value


def _stamp(now: Any = "") -> str:
    return publishing._now(now)  # noqa: SLF001 - the publishing module's own clock normaliser


def _sentences(text: Any) -> list[str]:
    return [part.strip() for part in re.split(r"(?<=[.!?])\s+", str(text or "")) if part.strip()]


def _clip(value: Any, limit: int) -> str:
    text = str(value or "").strip()
    return text if len(text) <= limit else text[: max(0, limit - 1)].rstrip() + "…"


def _audit(
    conn: sqlite3.Connection,
    settings: Any,
    action: str,
    *,
    actor: str,
    run_id: str,
    detail: dict[str, Any],
    status: str = "",
) -> None:
    if settings is not None:
        audit.record_and_mirror(
            settings,
            conn,
            action,
            actor=actor,
            entity_type="workflow_run",
            entity_id=run_id,
            detail=detail,
            status=status or "info",
        )
    else:
        audit.record(
            conn,
            action,
            actor=actor,
            entity_type="workflow_run",
            entity_id=run_id,
            detail=detail,
        )


def _save_detail(
    conn: sqlite3.Connection, run_id: str, detail: dict[str, Any], stamp: str
) -> None:
    conn.execute(
        "UPDATE workflow_runs SET detail_json = ?, updated_at = ? WHERE run_id = ?",
        (json.dumps(detail, ensure_ascii=False, sort_keys=True, default=str), stamp, run_id),
    )


def _advance(
    conn: sqlite3.Connection,
    campaign_id: str,
    target: str,
    *,
    actor: str,
    reason: str,
) -> tuple[str, list[str]]:
    """Walk the campaign state machine forward to ``target``; a no-op when already there."""
    if target not in _STATE_CHAIN:
        raise NewsroomError(f"unknown campaign state {target!r}")
    campaign = campaigns.get_campaign(conn, campaign_id)
    if campaign is None:
        raise StageFailed(f"no campaign {campaign_id}")
    state = str(campaign.get("state") or "")
    if state not in _STATE_CHAIN:
        raise StageFailed(f"campaign {campaign_id} is in an unknown state {state!r}")
    steps: list[str] = []
    while state != target:
        current = _STATE_CHAIN.index(state)
        wanted = _STATE_CHAIN.index(target)
        if current > wanted:
            break  # already past the target: never walk backwards
        nxt = _STATE_CHAIN[current + 1]
        campaigns.transition_campaign(
            conn,
            campaign_id,
            nxt,
            actor=actor,
            reason=reason or f"newsroom run: {nxt.lower()}",
        )
        steps.append(nxt)
        state = nxt
    return state, steps


def _agent_item(stage: str, context: dict[str, Any]) -> str:
    if stage in ("discover", "score", "research"):
        return str(context.get("topic_id") or "")
    if stage == "verify":
        return str(context.get("dossier_item_id") or "")
    if stage == "ideate":
        return str(context.get("campaign_id") or context.get("topic_id") or "")
    return str(context.get("campaign_id") or context.get("brief_item_id") or "")


def _record_agent_run(
    conn: sqlite3.Connection,
    *,
    stage: str,
    agent_name: str,
    model: str,
    prompt_version: str,
    status: str,
    seconds: float,
    error: str,
    item_id: str,
    stamp: str,
) -> None:
    conn.execute(
        """
        INSERT INTO agent_runs (
            item_id, stage, agent, model, prompt_version, status, attempts, repairs,
            tokens_in, tokens_out, seconds, cost_inr, error, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, 1, 0, 0, 0, ?, 0, ?, ?)
        """,
        (
            item_id,
            stage,
            agent_name,
            model,
            prompt_version,
            status,
            round(max(0.0, float(seconds)), 4),
            _clip(error, 500),
            stamp,
        ),
    )


# --------------------------------------------------------------------------- run lifecycle


def get_run(conn: sqlite3.Connection, run_id: str) -> dict[str, Any] | None:
    return workflow.get_run(conn, run_id)


def list_runs(conn: sqlite3.Connection, limit: int = 10) -> list[dict[str, Any]]:
    return workflow.list_runs(conn, limit=limit)


def _active_run(conn: sqlite3.Connection, kind: str) -> dict[str, Any] | None:
    placeholders = ",".join("?" * len(_ACTIVE_RUN_STATUSES))
    row = conn.execute(
        f"SELECT run_id FROM workflow_runs WHERE kind = ? AND status IN ({placeholders})"
        " ORDER BY created_at DESC, rowid DESC LIMIT 1",
        (kind, *_ACTIVE_RUN_STATUSES),
    ).fetchone()
    return workflow.get_run(conn, str(row[0])) if row is not None else None


def create_run(
    conn: sqlite3.Connection,
    *,
    actor: str = "owner",
    trigger: str = "manual",
    settings: Any = None,
    input: dict[str, Any] | None = None,
    kind: str = "newsroom_run",
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
) -> dict[str, Any]:
    """Record one newsroom run with every stage pending. Returns ``{"created", "run", "message"}``.

    A second press while a run is queued, running, or waiting on approval returns that run with
    ``created: False`` instead of stacking a duplicate.
    """
    existing = _active_run(conn, kind)
    if existing is not None:
        return {
            "created": False,
            "run": existing,
            "message": f"A run is already {existing['status']} ({existing['run_id']}).",
        }
    clean_input = dict(input) if isinstance(input, dict) else {}
    now = utc_now()
    suffix = int(
        conn.execute("SELECT COUNT(*) FROM workflow_runs WHERE kind = ?", (kind,)).fetchone()[0]
    )
    run_id = deterministic_id("wfr", kind, now, actor, trigger, "newsroom-v1")
    if conn.execute("SELECT 1 FROM workflow_runs WHERE run_id = ?", (run_id,)).fetchone():
        run_id = deterministic_id("wfr", kind, now, actor, trigger, "newsroom-v1", suffix)
    detail = {
        "executor": EXECUTOR_VERSION,
        "stage_count": len(workflow.NEWSROOM_STAGES),
        "note": _DETAIL_NOTE,
        "input": clean_input,
        "context": {},
        "budget": [],
        "max_attempts": max(1, int(max_attempts or DEFAULT_MAX_ATTEMPTS)),
    }
    try:
        conn.execute(
            """
            INSERT INTO workflow_runs (
                run_id, kind, trigger, actor, status, started_at, finished_at, error,
                detail_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'queued', '', '', '', ?, ?, ?)
            """,
            (
                run_id,
                kind,
                str(trigger or "manual"),
                str(actor or "owner"),
                json.dumps(detail, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        for sequence, (key, _label) in enumerate(workflow.NEWSROOM_STAGES, start=1):
            conn.execute(
                """
                INSERT INTO workflow_stages (
                    stage_id, run_id, stage, sequence, status, attempts, started_at,
                    finished_at, error, output_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'pending', 0, '', '', '', '{}', ?, ?)
                """,
                (deterministic_id("wfs", run_id, key), run_id, key, sequence, now, now),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    _audit(
        conn,
        settings,
        "workflow.started",
        actor=actor,
        run_id=run_id,
        detail={
            "kind": kind,
            "trigger": str(trigger or "manual"),
            "stages": list(workflow.NEWSROOM_STAGE_KEYS),
            "executor": EXECUTOR_VERSION,
            "input_keys": sorted(clean_input),
        },
        status="queued",
    )
    conn.commit()
    return {
        "created": True,
        "run": workflow.get_run(conn, run_id),
        "message": "Newsroom run queued for execution.",
    }


def execute_run(
    conn: sqlite3.Connection,
    run_id: str,
    *,
    settings: Any = None,
    adapter: Any = None,
    actor: str = "owner",
    now: Any = "",
    before_stage: Callable[[sqlite3.Connection, dict[str, Any], str], None] | None = None,
    fetcher: Any = None,
) -> dict[str, Any]:
    """Execute the run's open stages in order, recording each real outcome.

    Re-entrant: a run waiting on approval resumes here once the owner has frozen the approval;
    a completed run is returned untouched. A ``failed`` or ``blocked`` run is *not* re-run here
    — use :func:`retry_run`, which reopens the stopped stage first.
    """
    del fetcher  # reserved for a future collector hook; the deterministic executor fetches nothing
    row = conn.execute("SELECT * FROM workflow_runs WHERE run_id = ?", (run_id,)).fetchone()
    if row is None:
        raise NewsroomError(f"no workflow run {run_id}", code="not_found")
    status = str(row["status"] or "")
    if status == "completed":
        return {
            "run": workflow.get_run(conn, run_id),
            "executed": [],
            "status": "completed",
            "waiting": False,
            "message": "The run is already complete.",
        }
    if status in ("failed", "blocked"):
        return {
            "run": workflow.get_run(conn, run_id),
            "executed": [],
            "status": status,
            "waiting": False,
            "message": f"The run is {status}; call retry_run to reopen the stopped stage.",
        }

    stamp = _stamp(now)
    detail = _loads(row["detail_json"], {})
    if not isinstance(detail, dict):
        detail = {}
    detail.setdefault("executor", EXECUTOR_VERSION)
    detail.setdefault("context", {})
    detail.setdefault("budget", [])
    detail.setdefault("input", {})
    detail.setdefault("note", _DETAIL_NOTE)
    max_attempts = int(detail.get("max_attempts") or DEFAULT_MAX_ATTEMPTS)
    context: dict[str, Any] = detail["context"]
    run_input: dict[str, Any] = detail["input"]

    agents.ensure_agents(conn)

    conn.execute(
        "UPDATE workflow_runs SET status = 'running', started_at = ?, error = '', updated_at = ?"
        " WHERE run_id = ?",
        (str(row["started_at"] or "") or stamp, stamp, run_id),
    )
    conn.commit()

    stage_rows = conn.execute(
        "SELECT * FROM workflow_stages WHERE run_id = ? ORDER BY sequence, stage", (run_id,)
    ).fetchall()

    executed: list[str] = []
    final_status = "running"
    final_error = ""
    waited = False

    for stage_row in stage_rows:
        stage_id = str(stage_row["stage_id"])
        key = str(stage_row["stage"])
        stage_status = str(stage_row["status"] or "pending")
        if stage_status not in _OPEN_STAGE_STATUSES:
            continue

        attempts = int(stage_row["attempts"] or 0) + 1
        conn.execute(
            "UPDATE workflow_stages SET status = 'running', attempts = ?, started_at = ?,"
            " finished_at = '', error = '', updated_at = ? WHERE stage_id = ?",
            (attempts, stamp, stamp, stage_id),
        )
        conn.commit()
        agent_name = str(agents.AGENT_FOR_STAGE.get(key) or "")
        scope = str(agents.SCOPE_FOR_STAGE.get(key) or "")
        _audit(
            conn,
            settings,
            "workflow.stage.started",
            actor=actor,
            run_id=run_id,
            detail={"stage": key, "attempt": attempts, "agent": agent_name},
        )
        conn.commit()

        started = time.perf_counter()
        agent_row: dict[str, Any] | None = None
        try:
            if before_stage is not None:
                before_stage(conn, context, key)
            if agent_name:
                try:
                    agent_row = agents.require_scope(conn, agent_name, scope)
                except agents.AgentError as exc:
                    raise StageFailed(str(exc), code=str(exc.code or "agent_error")) from exc
            if key in MODEL_CAPABLE_STAGES:
                decision = budget.decide(conn, estimated_inr=0.0, actor="automation")
                detail["budget"].append(
                    {
                        "stage": key,
                        "agent": agent_name,
                        "estimated_inr": 0.0,
                        "allowed": bool(decision.allowed),
                        "state": str(decision.state),
                        "spent_inr": float(decision.spent_inr),
                        "ceiling_inr": float(decision.ceiling_inr),
                        "reason": str(decision.reason),
                    }
                )
                if not decision.allowed:
                    raise StageBlocked(
                        f"AI budget refuses automation before {key}: {decision.reason}",
                        code="budget_refused",
                        output={"budget": dict(detail["budget"][-1])},
                    )
            handler = _HANDLERS.get(key)
            if handler is None:
                raise StageFailed(f"no executor is registered for stage {key!r}", code="no_handler")
            output = handler(
                conn,
                context,
                run_input,
                actor=actor,
                settings=settings,
                adapter=adapter,
                stamp=stamp,
            )
            if not isinstance(output, dict):
                raise StageFailed(f"stage {key} returned no readable output", code="bad_output")
        except _StageWaiting as waiting:
            seconds = time.perf_counter() - started
            _ = seconds
            conn.execute(
                "UPDATE workflow_stages SET status = 'waiting', finished_at = '', error = '',"
                " output_json = ?, updated_at = ? WHERE stage_id = ?",
                (
                    json.dumps(waiting.output, ensure_ascii=False, sort_keys=True, default=str),
                    stamp,
                    stage_id,
                ),
            )
            conn.execute(
                "UPDATE workflow_runs SET status = 'awaiting_approval', error = '', updated_at = ?"
                " WHERE run_id = ?",
                (stamp, run_id),
            )
            detail["waiting_for"] = "owner"
            detail["waiting_stage"] = key
            _save_detail(conn, run_id, detail, stamp)
            _audit(
                conn,
                settings,
                "workflow.awaiting_approval",
                actor=actor,
                run_id=run_id,
                detail={"stage": key, **{k: waiting.output.get(k) for k in ("campaign_id", "waiting_for")}},
                status="awaiting_approval",
            )
            conn.commit()
            final_status = "awaiting_approval"
            waited = True
            executed.append(key)
            break
        except StageBlocked as exc:
            seconds = time.perf_counter() - started
            if agent_name:
                _record_agent_run(
                    conn,
                    stage=key,
                    agent_name=agent_name,
                    model=str((agent_row or {}).get("model") or ""),
                    prompt_version=str((agent_row or {}).get("prompt_version") or ""),
                    status="error",
                    seconds=seconds,
                    error=str(exc),
                    item_id=_agent_item(key, context),
                    stamp=stamp,
                )
            conn.execute(
                "UPDATE workflow_stages SET status = 'blocked', finished_at = ?, error = ?,"
                " output_json = ?, updated_at = ? WHERE stage_id = ?",
                (
                    stamp,
                    str(exc),
                    json.dumps(exc.output, ensure_ascii=False, sort_keys=True, default=str),
                    stamp,
                    stage_id,
                ),
            )
            conn.execute(
                "UPDATE workflow_runs SET status = 'blocked', error = ?, updated_at = ?"
                " WHERE run_id = ?",
                (str(exc), stamp, run_id),
            )
            detail["waiting_for"] = ""
            detail["blocked"] = {"stage": key, "code": exc.code, "reason": str(exc)}
            detail.pop("waiting_stage", None)
            _save_detail(conn, run_id, detail, stamp)
            _audit(
                conn,
                settings,
                "workflow.stage.blocked",
                actor=actor,
                run_id=run_id,
                detail={"stage": key, "code": exc.code, "reason": str(exc)},
            )
            _audit(
                conn,
                settings,
                "workflow.blocked",
                actor=actor,
                run_id=run_id,
                detail={"stage": key, "code": exc.code, "reason": str(exc)},
                status="blocked",
            )
            conn.commit()
            final_status = "blocked"
            final_error = str(exc)
            executed.append(key)
            break
        except StageFailed as exc:
            seconds = time.perf_counter() - started
            final_status, final_error = _fail_stage(
                conn,
                settings,
                run_id=run_id,
                stage_id=stage_id,
                key=key,
                actor=actor,
                agent_name=agent_name,
                agent_row=agent_row,
                context=context,
                code=exc.code,
                message=str(exc),
                output=exc.output,
                seconds=seconds,
                stamp=stamp,
            )
            detail["waiting_for"] = ""
            detail["failed"] = {"stage": key, "code": exc.code, "reason": str(exc)}
            detail.pop("waiting_stage", None)
            _save_detail(conn, run_id, detail, stamp)
            conn.commit()
            executed.append(key)
            break
        except Exception as exc:  # noqa: BLE001 - any handler error is a failed stage, not a crash
            seconds = time.perf_counter() - started
            code = str(getattr(exc, "code", "") or "exception")
            final_status, final_error = _fail_stage(
                conn,
                settings,
                run_id=run_id,
                stage_id=stage_id,
                key=key,
                actor=actor,
                agent_name=agent_name,
                agent_row=agent_row,
                context=context,
                code=code,
                message=f"{type(exc).__name__}: {exc}",
                output={},
                seconds=seconds,
                stamp=stamp,
            )
            detail["waiting_for"] = ""
            detail["failed"] = {"stage": key, "code": code, "reason": str(exc)}
            detail.pop("waiting_stage", None)
            _save_detail(conn, run_id, detail, stamp)
            conn.commit()
            executed.append(key)
            break

        # success
        seconds = time.perf_counter() - started
        if agent_name:
            _record_agent_run(
                conn,
                stage=key,
                agent_name=agent_name,
                model=str((agent_row or {}).get("model") or ""),
                prompt_version=str((agent_row or {}).get("prompt_version") or ""),
                status="ok",
                seconds=seconds,
                error="",
                item_id=_agent_item(key, context),
                stamp=stamp,
            )
        conn.execute(
            "UPDATE workflow_stages SET status = 'done', finished_at = ?, error = '',"
            " output_json = ?, updated_at = ? WHERE stage_id = ?",
            (
                stamp,
                json.dumps(output, ensure_ascii=False, sort_keys=True, default=str),
                stamp,
                stage_id,
            ),
        )
        detail["waiting_for"] = ""
        detail.pop("waiting_stage", None)
        detail.pop("blocked", None)
        detail.pop("failed", None)
        _save_detail(conn, run_id, detail, stamp)
        _audit(
            conn,
            settings,
            "workflow.stage.completed",
            actor=actor,
            run_id=run_id,
            detail={"stage": key, "agent": agent_name, "output_keys": sorted(output)},
        )
        conn.commit()
        executed.append(key)

    if waited:
        pass
    elif final_status in ("failed", "blocked"):
        pass
    elif final_status == "running":
        left = conn.execute(
            "SELECT COUNT(*) FROM workflow_stages WHERE run_id = ? AND status <> 'done'",
            (run_id,),
        ).fetchone()[0]
        if int(left or 0) == 0:
            conn.execute(
                "UPDATE workflow_runs SET status = 'completed', finished_at = ?, error = '',"
                " updated_at = ? WHERE run_id = ?",
                (stamp, stamp, run_id),
            )
            detail["waiting_for"] = ""
            _save_detail(conn, run_id, detail, stamp)
            _audit(
                conn,
                settings,
                "workflow.completed",
                actor=actor,
                run_id=run_id,
                detail={
                    "executor": EXECUTOR_VERSION,
                    "stages": list(workflow.NEWSROOM_STAGE_KEYS),
                    "context": {k: context.get(k) for k in ("campaign_id", "publication_ids")},
                },
                status="completed",
            )
            conn.commit()
            final_status = "completed"
        else:
            conn.execute(
                "UPDATE workflow_runs SET status = 'queued', updated_at = ? WHERE run_id = ?",
                (stamp, run_id),
            )
            conn.commit()
            final_status = "queued"

    run = workflow.get_run(conn, run_id)
    message = f"Newsroom run is {final_status}."
    if final_error:
        message = f"Newsroom run is {final_status}: {final_error}"
    return {
        "run": run,
        "executed": executed,
        "status": final_status,
        "waiting": waited or final_status == "awaiting_approval",
        "message": message,
    }


def _fail_stage(
    conn: sqlite3.Connection,
    settings: Any,
    *,
    run_id: str,
    stage_id: str,
    key: str,
    actor: str,
    agent_name: str,
    agent_row: dict[str, Any] | None,
    context: dict[str, Any],
    code: str,
    message: str,
    output: dict[str, Any],
    seconds: float,
    stamp: str,
) -> tuple[str, str]:
    if agent_name:
        _record_agent_run(
            conn,
            stage=key,
            agent_name=agent_name,
            model=str((agent_row or {}).get("model") or ""),
            prompt_version=str((agent_row or {}).get("prompt_version") or ""),
            status="error",
            seconds=seconds,
            error=message,
            item_id=_agent_item(key, context),
            stamp=stamp,
        )
    conn.execute(
        "UPDATE workflow_stages SET status = 'failed', finished_at = ?, error = ?,"
        " output_json = ?, updated_at = ? WHERE stage_id = ?",
        (
            stamp,
            _clip(message, 1000),
            json.dumps(output, ensure_ascii=False, sort_keys=True, default=str),
            stamp,
            stage_id,
        ),
    )
    conn.execute(
        "UPDATE workflow_runs SET status = 'failed', error = ?, updated_at = ? WHERE run_id = ?",
        (_clip(message, 1000), stamp, run_id),
    )
    _audit(
        conn,
        settings,
        "workflow.stage.failed",
        actor=actor,
        run_id=run_id,
        detail={"stage": key, "agent": agent_name, "code": code, "reason": _clip(message, 500)},
    )
    return "failed", message


def retry_run(
    conn: sqlite3.Connection,
    run_id: str,
    *,
    settings: Any = None,
    adapter: Any = None,
    actor: str = "owner",
    now: Any = "",
    before_stage: Callable[[sqlite3.Connection, dict[str, Any], str], None] | None = None,
    force: bool = False,
    fetcher: Any = None,
) -> dict[str, Any]:
    """Reopen the stopped (failed or blocked) stage and continue the run.

    Refuses with ``attempts_exhausted`` when the stage has already used its ``max_attempts``;
    ``force=True`` is the owner's explicit override and is audited.
    """
    row = conn.execute("SELECT * FROM workflow_runs WHERE run_id = ?", (run_id,)).fetchone()
    if row is None:
        raise NewsroomError(f"no workflow run {run_id}", code="not_found")
    detail = _loads(row["detail_json"], {})
    if not isinstance(detail, dict):
        detail = {}
    max_attempts = int(detail.get("max_attempts") or DEFAULT_MAX_ATTEMPTS)
    stamp = _stamp(now)
    stopped = conn.execute(
        "SELECT * FROM workflow_stages WHERE run_id = ? AND status IN ('failed', 'blocked')"
        " ORDER BY sequence",
        (run_id,),
    ).fetchall()
    for stage_row in stopped:
        attempts = int(stage_row["attempts"] or 0)
        if attempts >= max_attempts and not force:
            raise NewsroomError(
                f"stage {stage_row['stage']} has used {attempts} of {max_attempts} attempts;"
                " pass force=true to retry it anyway",
                code="attempts_exhausted",
            )
    for stage_row in stopped:
        conn.execute(
            "UPDATE workflow_stages SET status = 'pending', started_at = '', finished_at = '',"
            " error = '', updated_at = ? WHERE stage_id = ?",
            (stamp, str(stage_row["stage_id"])),
        )
    if stopped:
        conn.execute(
            "UPDATE workflow_runs SET status = 'queued', error = '', finished_at = '',"
            " updated_at = ? WHERE run_id = ?",
            (stamp, run_id),
        )
        detail.pop("blocked", None)
        detail.pop("failed", None)
        _save_detail(conn, run_id, detail, stamp)
        _audit(
            conn,
            settings,
            "workflow.retried",
            actor=actor,
            run_id=run_id,
            detail={
                "stages": [str(s["stage"]) for s in stopped],
                "force": bool(force),
                "max_attempts": max_attempts,
            },
        )
        conn.commit()
    return execute_run(
        conn,
        run_id,
        settings=settings,
        adapter=adapter,
        actor=actor,
        now=now,
        before_stage=before_stage,
        fetcher=fetcher,
    )


def start_newsroom_run(
    conn: sqlite3.Connection,
    *,
    actor: str = "owner",
    trigger: str = "manual",
    settings: Any = None,
    input: dict[str, Any] | None = None,
    adapter: Any = None,
    now: Any = "",
    before_stage: Callable[[sqlite3.Connection, dict[str, Any], str], None] | None = None,
    kind: str = "newsroom_run",
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
) -> dict[str, Any]:
    """**Start Newsroom Run**: create the run and execute it until it completes, waits, or stops."""
    created = create_run(
        conn,
        actor=actor,
        trigger=trigger,
        settings=settings,
        input=input,
        kind=kind,
        max_attempts=max_attempts,
    )
    if not created.get("created"):
        return {
            "created": False,
            "run": created.get("run"),
            "executed": [],
            "status": str(((created.get("run") or {}).get("status")) or ""),
            "waiting": str(((created.get("run") or {}).get("status")) or "") == "awaiting_approval",
            "message": str(created.get("message") or ""),
        }
    run_id = str(created["run"]["run_id"])
    result = execute_run(
        conn,
        run_id,
        settings=settings,
        adapter=adapter,
        actor=actor,
        now=now,
        before_stage=before_stage,
    )
    result["created"] = True
    return result


# --------------------------------------------------------------------------- stage handlers


def _topic_from_input(
    conn: sqlite3.Connection, run_input: dict[str, Any], *, actor: str
) -> tuple[dict[str, Any], bool]:
    """The topic this run works on: named, freshly recorded, or the first non-rejected one."""
    topic_id = str(run_input.get("topic_id") or "").strip()
    if topic_id:
        topic = research.get_topic(conn, topic_id)
        if topic is None:
            raise StageFailed(f"no topic {topic_id}", code="not_found")
        return topic, False
    title = str(run_input.get("title") or "").strip()
    if title:
        fields: dict[str, Any] = {"title": title}
        for name in (
            "url",
            "publisher",
            "summary",
            "pillar_slug",
            "published_at",
            "event_date",
            "retrieved_at",
            "content",
        ):
            value = run_input.get(name)
            if value not in (None, ""):
                fields[name] = str(value)
        try:
            result = research.record_discovered(conn, actor=actor, **fields)
        except ValueError as exc:
            raise StageFailed(f"discovery refused the topic: {exc}", code="invalid_topic") from exc
        topic = result.get("topic") if isinstance(result.get("topic"), dict) else {}
        new_id = str(topic.get("topic_id") or "")
        if not new_id:
            raise StageFailed(
                "discovery did not record a topic: " + str(result.get("reason") or "unknown reason")
            )
        loaded = research.get_topic(conn, new_id) or topic
        return loaded, bool(result.get("created"))
    found = research.list_topics(conn, limit=100)
    for candidate in found:
        if str(candidate.get("status") or "") in ("rejected",):
            continue
        loaded = research.get_topic(conn, str(candidate.get("topic_id") or ""))
        if loaded is not None:
            return loaded, False
    raise StageBlocked(
        "no topic is available: pass input.topic_id or input.title, or discover a topic first",
        code="no_topic",
    )


def _stage_discover(
    conn: sqlite3.Connection,
    context: dict[str, Any],
    run_input: dict[str, Any],
    *,
    actor: str,
    settings: Any,
    adapter: Any,
    stamp: str,
) -> dict[str, Any]:
    del settings, adapter, stamp
    topic, created = _topic_from_input(conn, run_input, actor=actor)
    context["topic_id"] = str(topic["topic_id"])
    return {
        "topic_id": context["topic_id"],
        "title": str(topic.get("title") or ""),
        "created": created,
        "status": str(topic.get("status") or ""),
        "pillar_slug": str(topic.get("pillar_slug") or ""),
        "url": str(topic.get("url") or ""),
        "note": "Topic recorded." if created else "Existing topic used.",
    }


def _stage_score(
    conn: sqlite3.Connection,
    context: dict[str, Any],
    run_input: dict[str, Any],
    *,
    actor: str,
    settings: Any,
    adapter: Any,
    stamp: str,
) -> dict[str, Any]:
    del run_input, settings, adapter, stamp
    topic_id = str(context.get("topic_id") or "")
    if not topic_id:
        raise StageFailed("score: the run has no topic", code="no_topic")
    try:
        scoring.score_topic(conn, topic_id, actor=actor)
    except ValueError as exc:
        raise StageFailed(f"scoring refused topic {topic_id}: {exc}", code="invalid_topic") from exc
    score = scoring.get_score(conn, topic_id) or {}
    return {
        "topic_id": topic_id,
        "total": float(score.get("total") or 0.0),
        "components": score.get("components") or {},
        "editorial_risk": str(score.get("editorial_risk") or "unrated"),
        "weights_version": str(score.get("weights_version") or ""),
    }


def _stage_research(
    conn: sqlite3.Connection,
    context: dict[str, Any],
    run_input: dict[str, Any],
    *,
    actor: str,
    settings: Any,
    adapter: Any,
    stamp: str,
) -> dict[str, Any]:
    del run_input, settings, adapter, stamp
    topic_id = str(context.get("topic_id") or "")
    if not topic_id:
        raise StageFailed("research: the run has no topic", code="no_topic")
    dossier = dossier_module.build_dossier(conn, topic_id)
    if dossier is None:
        raise StageFailed(f"no dossier could be built for topic {topic_id}", code="not_found")
    title = str(dossier.get("title") or "")
    summary = str(dossier.get("summary") or "")
    url = str(dossier.get("url") or "")
    publisher = str(dossier.get("publisher") or "")
    document_type = str(dossier.get("document_type") or "")
    provisions = [str(item) for item in (dossier.get("legal_provisions") or []) if str(item).strip()]
    cases = [str(item) for item in (dossier.get("case_references") or []) if str(item).strip()]
    questions = [
        str(item) for item in (dossier.get("unresolved_questions") or []) if str(item).strip()
    ]
    contradictions = [
        str(item) for item in (dossier.get("contradictions") or []) if str(item).strip()
    ]
    gaps = [str(item) for item in (dossier.get("gaps") or []) if str(item).strip()]
    phrases = [f"{item.get('name', '')} ({item.get('entity_type', '')})" for item in (dossier.get("entities") or []) if isinstance(item, dict)]

    paragraphs: list[str] = []
    if summary:
        paragraphs.append(summary)
    paragraphs.append(
        f"Source: {publisher or 'publisher not recorded'} — {url or 'url not recorded'}"
        f" ({document_type or 'document type not recorded'})."
    )
    if phrases:
        paragraphs.append("Entities on record: " + "; ".join(phrases) + ".")
    if provisions:
        paragraphs.append("Legal provisions on record: " + "; ".join(provisions) + ".")
    if cases:
        paragraphs.append("Case references on record: " + "; ".join(cases) + ".")
    if questions:
        paragraphs.append("Unresolved questions: " + "; ".join(questions) + ".")
    if contradictions:
        paragraphs.append("Contradictions on record: " + "; ".join(contradictions) + ".")
    body = _clip("\n\n".join(paragraphs), 8000)
    headline = _clip("Research dossier: " + title, 200)
    lead = _clip(summary or title, 600)
    what = _clip(summary or f'A dossier was built for "{title}".', 4000)
    why = (
        "This dossier gathers the source, dates, entities and open questions behind the topic"
        " before any draft is written."
    )
    key_points: list[str] = []
    for point in [*provisions, *cases, f"Source: {url}" if url else ""]:
        point = _clip(point, 300)
        if point and point not in key_points:
            key_points.append(point)
    caveats: list[str] = []
    for caveat in [*questions, *contradictions, *gaps]:
        caveat = _clip(caveat, 500)
        if caveat and caveat not in caveats:
            caveats.append(caveat)

    item_id = deterministic_id("itm_dossier", topic_id)
    store = ContentStore(conn)
    item = store.get(item_id)
    if item is None:
        item = store.create(
            kind="analysis",
            domain=str(dossier.get("pillar_slug") or ""),
            title=headline,
            item_id=item_id,
            actor=actor,
            reason="newsroom research dossier",
        )
    current = store.current_version(item_id)
    if current is None:
        version = store.add_version(
            item_id,
            author="agent",
            model="deterministic",
            prompt_version=EXECUTOR_VERSION,
            headline=headline,
            lead=lead,
            what_happened=what,
            body=body,
            why_it_matters=why,
            key_points_json=key_points[:10],
            caveats_json=caveats[:20],
            source_article_ids_json=[],
        )
    else:
        version = int(current.get("version") or 0)
    context["dossier_item_id"] = item_id
    return {
        "dossier_item_id": item_id,
        "version": int(version),
        "title": title,
        "url": url,
        "publisher": publisher,
        "document_type": document_type,
        "legal_provisions": provisions,
        "case_references": cases,
        "unresolved_questions": questions,
        "contradictions": contradictions,
        "gaps": gaps,
    }


def _material_texts(version: dict[str, Any]) -> list[str]:
    """The dossier statements that become material claims: its factual sentences, at most six."""
    picks: list[str] = []
    for field in ("what_happened", "lead"):
        for sentence in _sentences(version.get(field)):
            if 12 <= len(sentence) <= 500 and sentence not in picks:
                picks.append(sentence)
            if len(picks) >= 6:
                return picks
    for raw in version.get("key_points") or []:
        point = str(raw or "").strip()
        if 12 <= len(point) <= 500 and point not in picks and not point.startswith("Source:"):
            picks.append(point)
        if len(picks) >= 6:
            break
    return picks


def _stage_verify(
    conn: sqlite3.Connection,
    context: dict[str, Any],
    run_input: dict[str, Any],
    *,
    actor: str,
    settings: Any,
    adapter: Any,
    stamp: str,
) -> dict[str, Any]:
    del run_input, actor, settings, adapter, stamp
    item_id = str(context.get("dossier_item_id") or "")
    if not item_id:
        raise StageFailed("verify: the run has no dossier item", code="no_dossier")
    store = ContentStore(conn)
    version = store.current_version(item_id) or {}
    ledger = EvidenceLedger(conn)
    claims: list[dict[str, Any]] = []
    for text in _material_texts(version):
        added = ledger.add_claim(item_id=item_id, text=text, kind="factual")
        claim_id = str(added.get("claim_id") or "")
        if not claim_id:
            continue
        outcome = ledger.verify_claim(claim_id)
        claim = ledger.claim(claim_id) or {}
        claims.append(
            {
                "claim_id": claim_id,
                "text": text,
                "status": str(claim.get("status") or outcome.get("status") or ""),
                "created": bool(added.get("created")),
                "links": len(ledger.links_for(claim_id)),
            }
        )
    counts: dict[str, int] = {}
    for claim in claims:
        label = str(claim["status"] or "unverified")
        counts[label] = counts.get(label, 0) + 1
    context["claim_ids"] = [claim["claim_id"] for claim in claims]
    return {
        "item_id": item_id,
        "claims": claims,
        "counts": counts,
        "note": (
            "Claim statuses are derived from linked citations: a claim with no supporting"
            " citation stays unverified until evidence is attached and the claim is re-verified."
        ),
    }


def _stage_ideate(
    conn: sqlite3.Connection,
    context: dict[str, Any],
    run_input: dict[str, Any],
    *,
    actor: str,
    settings: Any,
    adapter: Any,
    stamp: str,
) -> dict[str, Any]:
    del run_input, settings, adapter, stamp
    topic_id = str(context.get("topic_id") or "")
    topic = research.get_topic(conn, topic_id) if topic_id else None
    if topic is None:
        raise StageFailed("ideate: the run has no topic", code="no_topic")
    try:
        drafts = ideation.generate_angles(topic)
        saved = ideation.save_ideas(conn, topic_id, drafts, actor=actor)
    except ideation.IdeationError as exc:
        raise StageFailed(f"ideation refused the topic: {exc}", code="ideation_error") from exc
    idea_id = ""
    for row in saved:
        if isinstance(row, dict) and str(row.get("idea_id") or ""):
            idea_id = str(row["idea_id"])
            break
    if not idea_id:
        picked = conn.execute(
            "SELECT idea_id FROM ideas WHERE topic_id = ?"
            " ORDER BY (status = 'selected') DESC, created_at, rowid LIMIT 1",
            (topic_id,),
        ).fetchone()
        idea_id = str(picked["idea_id"]) if picked is not None else ""
    if not idea_id:
        raise StageFailed("ideation stored no idea for this topic", code="no_idea")
    try:
        selected = ideation.select_idea(conn, idea_id, actor=actor)
    except ideation.IdeationError as exc:
        raise StageFailed(f"angle could not be selected: {exc}", code="ideation_error") from exc
    campaign = selected.get("campaign") or {}
    campaign_id = str(campaign.get("campaign_id") or "")
    if not campaign_id:
        raise StageFailed("selecting the angle produced no campaign", code="no_campaign")
    context["idea_id"] = idea_id
    context["campaign_id"] = campaign_id
    state, steps = _advance(
        conn,
        campaign_id,
        "EDITORIAL_READY",
        actor=actor,
        reason="newsroom run: scored, researched, verified and an angle selected",
    )
    idea = selected.get("idea") or ideation.get_idea(conn, idea_id) or {}
    return {
        "idea_id": idea_id,
        "campaign_id": campaign_id,
        "working_title": str(idea.get("working_title") or ""),
        "angles_saved": len(saved),
        "campaign_state": state,
        "transitions": steps,
    }


def _clean_formats(run_input: dict[str, Any]) -> list[str]:
    raw = run_input.get("formats")
    if raw in (None, "", []):
        return list(DEFAULT_FORMATS)
    if isinstance(raw, str):
        raw = [part.strip() for part in raw.split(",") if part.strip()]
    if not isinstance(raw, (list, tuple)):
        raise StageFailed("draft: formats must be a list of format names", code="bad_formats")
    picked: list[str] = []
    for name in raw:
        fmt = str(name or "").strip()
        if fmt not in formats.FORMATS:
            raise StageFailed(
                f"draft: unknown format {fmt!r}; expected one of {', '.join(formats.FORMATS)}",
                code="bad_formats",
            )
        if fmt not in picked:
            picked.append(fmt)
    if not picked:
        raise StageFailed("draft: formats must name at least one format", code="bad_formats")
    if len(picked) > 8:
        raise StageFailed("draft: at most eight formats can be generated in one run", code="bad_formats")
    return picked


def _brief_fields(
    idea: dict[str, Any], dossier: dict[str, Any], topic: dict[str, Any]
) -> dict[str, Any]:
    title = str(topic.get("title") or "")
    headline = _clip(
        str(idea.get("working_title") or "").strip() or f"Explained: {title}", 200
    )
    summary = str(dossier.get("summary") or "")
    thesis = str(idea.get("thesis") or "")
    why_now = str(idea.get("why_now") or "")
    question = str(idea.get("central_question") or "")
    differentiation = str(idea.get("differentiation") or "")
    lead = _clip(thesis or summary or question or headline, 600)
    what_parts = [part for part in (summary, f"Why now: {why_now}" if why_now else "") if part.strip()]
    what = _clip("\n\n".join(what_parts) or f'The topic "{title}" is examined in this brief.', 4000)
    body_parts: list[str] = []
    if question:
        body_parts.append(f"Central question: {question}")
    if summary:
        body_parts.append(summary)
    if why_now:
        body_parts.append(f"Why now: {why_now}")
    structure = [str(item) for item in (idea.get("narrative_structure") or []) if str(item).strip()]
    if structure:
        body_parts.append("Structure: " + " → ".join(structure))
    provisions = [str(item) for item in (dossier.get("legal_provisions") or []) if str(item).strip()]
    if provisions:
        body_parts.append("Legal provisions on record: " + "; ".join(provisions) + ".")
    cases = [str(item) for item in (dossier.get("case_references") or []) if str(item).strip()]
    if cases:
        body_parts.append("Case references on record: " + "; ".join(cases) + ".")
    url = str(topic.get("url") or dossier.get("url") or "")
    publisher = str(topic.get("publisher") or dossier.get("publisher") or "")
    if url or publisher:
        body_parts.append(f"Source: {publisher or 'publisher not recorded'} — {url or 'url not recorded'}.")
    body = _clip("\n\n".join(body_parts), 8000)
    why = _clip(differentiation or why_now or thesis or lead, 2000)
    points = [
        _clip(str(point), 300)
        for point in [*(idea.get("evidence_required") or []), *provisions]
        if _clip(str(point), 300)
    ]
    caveats: list[str] = []
    for caveat in [
        *(idea.get("counterarguments") or []),
        *(dossier.get("unresolved_questions") or []),
        *(dossier.get("contradictions") or []),
    ]:
        text = _clip(str(caveat), 500)
        if text and text not in caveats:
            caveats.append(text)
    return {
        "headline": headline,
        "lead": lead,
        "what_happened": what,
        "body": body,
        "why_it_matters": why,
        "key_points_json": points[:10],
        "caveats_json": caveats[:20],
        "source_article_ids_json": [],
    }


def _stage_draft(
    conn: sqlite3.Connection,
    context: dict[str, Any],
    run_input: dict[str, Any],
    *,
    actor: str,
    settings: Any,
    adapter: Any,
    stamp: str,
) -> dict[str, Any]:
    del settings, adapter, stamp
    campaign_id = str(context.get("campaign_id") or "")
    topic_id = str(context.get("topic_id") or "")
    if not campaign_id:
        raise StageFailed("draft: the run has no campaign", code="no_campaign")
    picked = _clean_formats(run_input)
    idea = ideation.get_idea(conn, str(context.get("idea_id") or "")) or {}
    dossier = dossier_module.build_dossier(conn, topic_id) or {}
    topic = research.get_topic(conn, topic_id) or {}
    fields = _brief_fields(idea, dossier, topic)
    state, steps = _advance(
        conn, campaign_id, "DRAFTING", actor=actor, reason="newsroom run: drafting the brief"
    )
    del state, steps

    brief_item_id = deterministic_id("itm_brief", campaign_id)
    store = ContentStore(conn)
    item = store.get(brief_item_id)
    if item is None:
        item = store.create(
            kind="brief",
            domain=str(topic.get("pillar_slug") or ""),
            title=fields["headline"],
            item_id=brief_item_id,
            actor=actor,
            reason="newsroom run brief",
        )
    current = store.current_version(brief_item_id)
    if current is None:
        version = int(
            store.add_version(
                brief_item_id,
                author="agent",
                model="deterministic",
                prompt_version=EXECUTOR_VERSION,
                **fields,
            )
        )
    else:
        version = int(current.get("version") or 0)

    rows: list[dict[str, Any]] = []
    script_ids: list[str] = []
    formats_by_item: dict[str, str] = {}
    for fmt in picked:
        try:
            script = scripts.generate_script(
                conn,
                brief_item_id,
                fmt,
                brief_version=version,
                topic_id=topic_id,
                campaign_id=campaign_id,
                actor=actor,
            )
        except scripts.ScriptError as exc:
            raise StageFailed(f"draft: {fmt} could not be generated: {exc}", code=str(getattr(exc, "code", "") or "script_error")) from exc
        sid = str(script.get("item_id") or scripts.script_item_id(brief_item_id, fmt))
        script_ids.append(sid)
        formats_by_item[sid] = str(script.get("format") or fmt)
        rows.append(
            {
                "format": str(script.get("format") or fmt),
                "item_id": sid,
                "version": int(script.get("current_version") or 0),
                "platform": str(script.get("platform") or formats.PLATFORM_FOR_FORMAT.get(fmt, "")),
                "headline": str(script.get("headline") or ""),
            }
        )

    context["brief_item_id"] = brief_item_id
    context["brief_version"] = version
    context["script_item_ids"] = script_ids
    context["content_formats"] = formats_by_item
    final_state, steps = _advance(
        conn,
        campaign_id,
        "CONTENT_GENERATED",
        actor=actor,
        reason="newsroom run: brief and platform drafts generated",
    )
    return {
        "brief_item_id": brief_item_id,
        "brief_version": version,
        "headline": fields["headline"],
        "scripts": rows,
        "campaign_state": final_state,
        "transitions": steps,
    }


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + tag
        + data
        + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    )


def _render_cover_png(width: int = 1200, height: int = 630) -> bytes:
    """A deterministic local cover card: ink background, one brass rule. No dependency."""
    ink = bytes((18, 24, 38))
    brass = bytes((212, 175, 55))
    rows: list[bytes] = []
    rule_top = height // 2 - 4
    rule_bottom = height // 2 + 4
    for y in range(height):
        color = brass if rule_top <= y < rule_bottom else ink
        rows.append(b"\x00" + color * width)
    raw = b"".join(rows)
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", header)
        + _png_chunk(b"IDAT", zlib.compress(raw, 6))
        + _png_chunk(b"IEND", b"")
    )


def _stage_media(
    conn: sqlite3.Connection,
    context: dict[str, Any],
    run_input: dict[str, Any],
    *,
    actor: str,
    settings: Any,
    adapter: Any,
    stamp: str,
) -> dict[str, Any]:
    del run_input, adapter, stamp
    campaign_id = str(context.get("campaign_id") or "")
    brief_item_id = str(context.get("brief_item_id") or "")
    if not campaign_id or not brief_item_id:
        raise StageFailed("media: the run has no brief to attach assets to", code="no_brief")
    asset_id = deterministic_id("ast", campaign_id, "cover")
    path = library.path_for_asset(
        item_id=brief_item_id, asset_id=asset_id, kind="png", settings=settings
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    png = _render_cover_png()
    if not path.is_file() or path.read_bytes() != png:
        path.write_bytes(png)
    try:
        asset = library.register_asset(
            conn,
            path,
            item_id=brief_item_id,
            role="featured",
            asset_id=asset_id,
            provider="local",
            model="stdlib-png",
            prompt="Deterministic cover card generated by the newsroom run",
            licence="original work; generated locally",
            detail={"generator": EXECUTOR_VERSION},
            settings=settings,
        )
    except library.LibraryError as exc:
        raise StageFailed(f"media: asset could not be registered: {exc}", code="library_error") from exc
    state, steps = _advance(
        conn,
        campaign_id,
        "MEDIA_PRODUCTION",
        actor=actor,
        reason="newsroom run: cover asset produced",
    )
    context["media_asset_ids"] = [asset_id]
    return {
        "asset_ids": [asset_id],
        "asset_id": asset_id,
        "item_id": brief_item_id,
        "role": "featured",
        "path": str(path),
        "width": int(asset.get("width") or 0),
        "height": int(asset.get("height") or 0),
        "bytes": int(asset.get("bytes") or 0),
        "sha256": str(asset.get("sha256") or ""),
        "provider": "local",
        "model": "stdlib-png",
        "campaign_state": state,
        "transitions": steps,
    }


def _stage_quality_check(
    conn: sqlite3.Connection,
    context: dict[str, Any],
    run_input: dict[str, Any],
    *,
    actor: str,
    settings: Any,
    adapter: Any,
    stamp: str,
) -> dict[str, Any]:
    del run_input, settings, adapter, stamp
    campaign_id = str(context.get("campaign_id") or "")
    if not campaign_id:
        raise StageFailed("quality_check: the run has no campaign", code="no_campaign")
    ledger = EvidenceLedger(conn)
    dossier_item_id = str(context.get("dossier_item_id") or "")
    claims = ledger.claims_for(dossier_item_id) if dossier_item_id else []
    for claim in claims:
        claim_id = str(claim.get("claim_id") or "")
        if claim_id:
            try:
                ledger.verify_claim(claim_id)
            except Exception:  # noqa: BLE001 - a re-verify problem is reported in the counts below
                pass
    claims = ledger.claims_for(dossier_item_id) if dossier_item_id else []
    counts: dict[str, int] = {}
    for claim in claims:
        label = str(claim.get("status") or "unverified")
        counts[label] = counts.get(label, 0) + 1

    store = ContentStore(conn)
    brief_item_id = str(context.get("brief_item_id") or "")
    brief_version = store.current_version(brief_item_id) if brief_item_id else None
    script_rows: list[dict[str, Any]] = []
    for sid in context.get("script_item_ids") or []:
        item = store.get(str(sid)) or {}
        current = store.current_version(str(sid)) or {}
        script_rows.append(
            {
                "item_id": str(sid),
                "kind": str(item.get("kind") or ""),
                "version": int(current.get("version") or 0),
                "headline": str(current.get("headline") or ""),
            }
        )
    media_rows: list[dict[str, Any]] = []
    for asset_id in context.get("media_asset_ids") or []:
        asset = library.get_asset(conn, str(asset_id)) or {}
        if asset:
            media_rows.append(
                {
                    "asset_id": str(asset.get("asset_id") or asset_id),
                    "status": str(asset.get("status") or ""),
                    "kind": str(asset.get("kind") or ""),
                    "path": str(asset.get("path") or ""),
                }
            )
    verified = int(counts.get("verified", 0))
    checks = {
        "claims_total": len(claims),
        "claims_verified": verified,
        "claims_unverified": int(counts.get("unverified", 0)),
        "claims_flagged": len(claims) - verified - int(counts.get("unverified", 0)),
        "brief_ready": brief_version is not None,
        "scripts": len(script_rows),
        "media_assets": len([row for row in media_rows if row["status"] == "ready"]),
        "disclosure_required": True,
    }
    state, steps = _advance(
        conn,
        campaign_id,
        _APPROVAL_STATE,
        actor=actor,
        reason="newsroom run: quality check complete, ready for owner approval",
    )
    return {
        "checks": checks,
        "claims": {"total": len(claims), "counts": counts},
        "scripts": script_rows,
        "media": media_rows,
        "campaign_state": state,
        "ready_for_approval": state == _APPROVAL_STATE,
        "transitions": steps,
        "note": (
            "A quality check is a readiness summary, not an approval: the owner freezes the"
            " campaign before anything can be scheduled or published."
        ),
    }


def _stage_approval(
    conn: sqlite3.Connection,
    context: dict[str, Any],
    run_input: dict[str, Any],
    *,
    actor: str,
    settings: Any,
    adapter: Any,
    stamp: str,
) -> dict[str, Any]:
    del run_input, actor, settings, adapter, stamp
    campaign_id = str(context.get("campaign_id") or "")
    if not campaign_id:
        raise StageFailed("approval: the run has no campaign", code="no_campaign")
    campaign = campaigns.get_campaign(conn, campaign_id) or {}
    state = str(campaign.get("state") or "")
    verdict = approval.verify_approval(conn, campaign_id)
    later = ("APPROVED", "SCHEDULED", "PUBLISHING", "PUBLISHED", "ANALYTICS_COLLECTION", "COMPLETED")
    if state in later:
        if verdict.get("valid"):
            approval_id = str(verdict.get("approval_id") or "")
            context["approval_id"] = approval_id
            return {
                "campaign_id": campaign_id,
                "approval_id": approval_id,
                "content_hash": str(verdict.get("stored_hash") or ""),
                "verified": True,
                "campaign_state": state,
            }
        raise StageBlocked(
            "the frozen approval is not valid: "
            + str(verdict.get("reason") or "verification failed"),
            code="approval_invalid",
            output={"campaign_id": campaign_id, "campaign_state": state},
        )
    if state == _APPROVAL_STATE:
        raise _StageWaiting(
            {
                "campaign_id": campaign_id,
                "waiting_for": "owner",
                "campaign_state": state,
                "note": (
                    "Owner approval has not been frozen. The run waits here; it never approves"
                    " on the owner's behalf."
                ),
            }
        )
    raise StageFailed(
        f"campaign {campaign_id} is {state}; expected {_APPROVAL_STATE}", code="bad_state"
    )


def _stage_schedule(
    conn: sqlite3.Connection,
    context: dict[str, Any],
    run_input: dict[str, Any],
    *,
    actor: str,
    settings: Any,
    adapter: Any,
    stamp: str,
) -> dict[str, Any]:
    del settings, adapter, stamp
    campaign_id = str(context.get("campaign_id") or "")
    if not campaign_id:
        raise StageFailed("schedule: the run has no campaign", code="no_campaign")
    verdict = approval.verify_approval(conn, campaign_id)
    if not verdict.get("valid"):
        raise StageBlocked(
            "the frozen approval is not valid: " + str(verdict.get("reason") or ""),
            code="approval_required",
        )
    approval_row = approval.active_approval(conn, campaign_id) or {}
    frozen = approval_row.get("frozen") if isinstance(approval_row.get("frozen"), dict) else {}
    targets = [str(item) for item in (frozen.get("platform_targets") or [])]
    platform = str(run_input.get("platform") or "").strip().lower()
    if platform and targets and platform not in targets:
        raise StageBlocked(
            f"platform {platform} is not one of the frozen targets: {', '.join(targets)}",
            code="platform_not_frozen",
        )
    if not platform:
        platform = targets[0] if targets else ""
    if not platform:
        raise StageBlocked(
            "the approval froze no platform target to schedule", code="no_platform"
        )
    frozen_ids = [
        str(entry.get("item_id") or "")
        for entry in (frozen.get("content") or [])
        if isinstance(entry, dict)
    ]
    content_item_id = str(run_input.get("content_item_id") or "").strip()
    if content_item_id and frozen_ids and content_item_id not in frozen_ids:
        raise StageBlocked(
            f"content item {content_item_id} is not in the frozen approval", code="content_not_frozen"
        )
    if not content_item_id:
        formats_by_item = context.get("content_formats") or {}
        script_ids = [str(sid) for sid in (context.get("script_item_ids") or [])]
        matching = [
            sid
            for sid in script_ids
            if formats.PLATFORM_FOR_FORMAT.get(str(formats_by_item.get(sid) or "")) == platform
        ]
        if matching:
            content_item_id = matching[0]
        else:
            brief_item_id = str(context.get("brief_item_id") or "")
            if brief_item_id and (not frozen_ids or brief_item_id in frozen_ids):
                content_item_id = brief_item_id
            elif frozen_ids:
                content_item_id = frozen_ids[0]
            else:
                content_item_id = brief_item_id

    try:
        planned = publishing.plan_publication(
            conn, campaign_id, platform=platform, content_item_id=content_item_id, actor=actor
        )
    except publishing.PublishingError as exc:
        code = str(getattr(exc, "code", "") or "")
        if code in ("validation", "needs_correction", "invalid_state", "approval_required", "not_found"):
            raise StageBlocked(str(exc), code=code or "validation") from exc
        raise StageFailed(str(exc), code=code or "publishing_error") from exc
    publication = planned.get("publication") or {}
    pub_id = str(publication.get("publication_id") or "")
    if not pub_id:
        raise StageFailed("planning returned no publication", code="no_publication")
    state = str(publication.get("state") or "")
    if state in ("needs_correction", "failed", "cancelled"):
        errors = (planned.get("validation") or {}).get("errors") or []
        raise StageBlocked(
            "the publication did not pass validation: " + "; ".join(str(e) for e in errors)
            if errors
            else f"the publication is {state} and cannot be scheduled",
            code="validation",
        )
    if state != "scheduled":
        try:
            publication = publishing.schedule_publication(conn, pub_id, actor=actor)
        except publishing.PublishingError as exc:
            code = str(getattr(exc, "code", "") or "")
            if code in ("validation", "needs_correction", "approval_required"):
                raise StageBlocked(str(exc), code=code) from exc
            raise StageFailed(str(exc), code=code or "publishing_error") from exc
    context["publication_ids"] = [pub_id]
    context["platform"] = platform
    context["content_item_id"] = content_item_id
    return {
        "publication_id": pub_id,
        "platform": platform,
        "content_item_id": content_item_id,
        "content_version": int(publication.get("content_version") or 0),
        "schedule_at": str(publication.get("schedule_at") or ""),
        "schedule_tz": str(publication.get("schedule_tz") or ""),
        "schedule_local": str(publication.get("schedule_local") or ""),
        "approval_id": str(publication.get("approval_id") or ""),
        "state": str(publication.get("state") or ""),
    }


def _stage_publish(
    conn: sqlite3.Connection,
    context: dict[str, Any],
    run_input: dict[str, Any],
    *,
    actor: str,
    settings: Any,
    adapter: Any,
    stamp: str,
) -> dict[str, Any]:
    del run_input, actor
    pub_ids = [str(pid) for pid in (context.get("publication_ids") or []) if str(pid)]
    if not pub_ids:
        raise StageFailed("publish: the run has no publication to dispatch", code="no_publication")
    pub_id = pub_ids[0]
    record = publishing.get_publication(conn, pub_id) or {}
    if not record:
        raise StageFailed(f"publish: no publication {pub_id}", code="not_found")
    if str(record.get("state") or "") == "published":
        return {
            "publication_id": pub_id,
            "platform": str(record.get("platform") or ""),
            "outcome": "already_published",
            "state": "published",
            "verified": bool(record.get("verified")),
            "external_id": str(record.get("external_id") or ""),
            "url": str(record.get("url") or ""),
            "attempts": int(record.get("attempts") or 0),
            "why": "the publication was already marked published; nothing was sent again",
        }
    scheduled = publishing.run_scheduler(conn, now=stamp, actor="system", settings=settings)
    if scheduled.get("paused"):
        raise StageBlocked(
            "master pause is on: "
            + str(scheduled.get("reason") or "no publication was enqueued and no platform was contacted"),
            code="master_pause",
            output={"scheduler": {k: scheduled.get(k) for k in ("paused", "checked", "due", "summary")}},
        )
    skipped = [
        item
        for item in (scheduled.get("skipped") or [])
        if str(item.get("publication_id") or "") == pub_id
    ]
    if skipped:
        first = skipped[0]
        kind = str(first.get("kind") or "skipped")
        raise StageBlocked(
            f"publication {pub_id} was not scheduled for dispatch ({kind}): {first.get('reason') or ''}",
            code=kind,
            output={"skipped": first},
        )
    enqueued = any(
        str(item.get("publication_id") or "") == pub_id for item in (scheduled.get("enqueued") or [])
    )
    already = pub_id in [str(item) for item in (scheduled.get("already_queued") or [])]
    if not enqueued and not already:
        fresh = publishing.get_publication(conn, pub_id) or {}
        raise StageBlocked(
            f"publication {pub_id} is not due at {stamp}: it is {fresh.get('state')} for"
            f" {fresh.get('schedule_at')} ({fresh.get('schedule_tz')})",
            code="not_due",
            output={
                "publication_id": pub_id,
                "state": str(fresh.get("state") or ""),
                "schedule_at": str(fresh.get("schedule_at") or ""),
                "schedule_tz": str(fresh.get("schedule_tz") or ""),
                "now": stamp,
            },
        )
    before_attempts = int((publishing.get_publication(conn, pub_id) or {}).get("attempts") or 0)
    queue = publishing.run_publish_queue(
        conn, settings=settings, adapter=adapter, actor="system", now=stamp
    )
    mine = [
        entry
        for entry in (queue.get("results") or [])
        if str(((entry.get("publication") or {}).get("publication_id")) or "") == pub_id
    ]
    if not mine:
        fresh = publishing.get_publication(conn, pub_id) or {}
        raise StageBlocked(
            f"the dispatch queue did not process {pub_id} (outcomes: {queue.get('outcomes') or 'none'});"
            f" the publication is {fresh.get('state')}",
            code="not_processed",
            output={"queue": {"processed": queue.get("processed"), "outcomes": queue.get("outcomes")}},
        )
    entry = mine[0]
    outcome = str(entry.get("outcome") or "")
    publication = entry.get("publication") or publishing.get_publication(conn, pub_id) or {}
    attempts_after = int(publication.get("attempts") or 0)
    sent = bool(entry.get("sent")) or attempts_after > before_attempts
    if outcome in ("published", "reconciled", "already_published"):
        context["publish_outcome"] = {
            "publication_id": pub_id,
            "outcome": outcome,
            "verified": bool(publication.get("verified")),
            "external_id": str(publication.get("external_id") or ""),
            "url": str(publication.get("url") or ""),
        }
        return {
            "publication_id": pub_id,
            "platform": str(publication.get("platform") or ""),
            "outcome": outcome,
            "why": str(entry.get("why") or ""),
            "sent": sent,
            "state": str(publication.get("state") or ""),
            "verified": bool(publication.get("verified")),
            "external_id": str(publication.get("external_id") or ""),
            "url": str(publication.get("url") or ""),
            "attempts": int(publication.get("attempts") or 0),
            "note": (
                "the platform timed out after accepting; the status lookup found the post, so it"
                " was reconciled with no second send"
                if outcome == "reconciled"
                else ""
            ),
        }
    if outcome in ("blocked", "unavailable", "paused"):
        raise StageBlocked(
            str(entry.get("why") or f"dispatch is {outcome}"), code=outcome,
            output={"publication_id": pub_id, "state": str(publication.get("state") or "")},
        )
    raise StageFailed(
        f"publishing did not complete ({outcome}): {entry.get('why') or 'no reason given'}"
        + (f"; recovery: {publication.get('recovery')}" if publication.get("recovery") else ""),
        code=outcome or "publish_failed",
        output={
            "publication_id": pub_id,
            "outcome": outcome,
            "state": str(publication.get("state") or ""),
            "verified": bool(publication.get("verified")),
            "recovery": str(publication.get("recovery") or ""),
        },
    )


def _stage_analytics(
    conn: sqlite3.Connection,
    context: dict[str, Any],
    run_input: dict[str, Any],
    *,
    actor: str,
    settings: Any,
    adapter: Any,
    stamp: str,
) -> dict[str, Any]:
    del run_input, settings, adapter
    campaign_id = str(context.get("campaign_id") or "")
    if not campaign_id:
        raise StageFailed("analytics: the run has no campaign", code="no_campaign")
    item_ids: list[str] = []
    for candidate in [context.get("brief_item_id"), *(context.get("script_item_ids") or [])]:
        sid = str(candidate or "")
        if sid and sid not in item_ids:
            item_ids.append(sid)
    by_item: dict[str, int] = {}
    total = 0
    for item_id in item_ids:
        rows = analytics_store.for_item(conn, item_id)
        by_item[item_id] = len(rows)
        total += len(rows)
    missing = total == 0

    goal_rows: list[dict[str, Any]] = []
    recorded_count = 0
    for goal in goals.list_goals(conn, limit=500):
        metric = str(goal.get("metric") or "").strip().lower()
        if not metric or metric not in analytics_store.METRICS:
            continue
        goal_id = str(goal.get("goal_id") or "")
        row: dict[str, Any] = {
            "goal_id": goal_id,
            "title": str(goal.get("title") or ""),
            "metric": metric,
        }
        try:
            result = goals.record_from_analytics(conn, goal_id, metric=metric, actor=actor, now=stamp)
        except goals.GoalError as exc:
            row.update({"recorded": False, "missing": False, "error": str(exc)})
        except Exception as exc:  # noqa: BLE001 - one goal's problem must not hide the other goals
            row.update({"recorded": False, "missing": False, "error": f"{type(exc).__name__}: {exc}"})
        else:
            row.update(
                {
                    "recorded": bool(result.get("recorded")),
                    "missing": bool(result.get("missing")),
                    "reason": str(result.get("reason") or ""),
                    "samples": result.get("n"),
                }
            )
            if row["recorded"]:
                recorded_count += 1
        goal_rows.append(row)

    state, steps = _advance(
        conn,
        campaign_id,
        "COMPLETED",
        actor=actor,
        reason="newsroom run: analytics read and goals updated",
    )
    return {
        "observations": total,
        "by_item": by_item,
        "missing": missing,
        "note": (
            "No analytics observations were recorded for this campaign's content: the metrics stay"
            " missing, not zero."
            if missing
            else "Observations read from the analytics store; each keeps its own source and period."
        ),
        "goals": goal_rows,
        "measurements_recorded": recorded_count,
        "campaign_state": state,
        "transitions": steps,
    }


_HANDLERS: dict[str, Callable[..., dict[str, Any]]] = {
    "discover": _stage_discover,
    "score": _stage_score,
    "research": _stage_research,
    "verify": _stage_verify,
    "ideate": _stage_ideate,
    "draft": _stage_draft,
    "media": _stage_media,
    "quality_check": _stage_quality_check,
    "approval": _stage_approval,
    "schedule": _stage_schedule,
    "publish": _stage_publish,
    "analytics": _stage_analytics,
}
