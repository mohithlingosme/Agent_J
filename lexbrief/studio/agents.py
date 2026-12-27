"""The nine Studio agents: who they are, what they may do, and how they are doing.

The brief (§6, §4.12) names nine agents and one rule that outranks every feature:
*"Never give every agent unrestricted access to every operation."* This module is the
registry that makes that rule checkable:

* **Nine fixed agents.** :data:`AGENT_SPECS` is the single source: name, role,
  description, the exact permission scopes granted, and the tools that go with them.
  :func:`ensure_agents` seeds them idempotently and never touches a row the owner has
  edited.
* **Scopes are refused, not advised.** :func:`require_scope` is what the workflow
  service calls before an agent stage runs. A disabled agent refuses, and an agent
  asked for a scope it was not granted refuses — no agent holds ``approval.approve``,
  ``agents.manage``, ``budget.override`` or ``publishing.bypass_gate``.
* **An agent never edits its own permissions.** :func:`update_agent` and
  :func:`set_enabled` accept ``actor="owner"`` only; passing an agent's own name is
  refused with ``forbidden_actor``. Protected scopes cannot be granted to anyone.
* **Usage is measured, not claimed.** Run counts, success/failure, tokens and recorded
  cost are summed straight from ``agent_runs`` (written by the workflow executor as it
  runs). Evaluation is whatever the owner recorded with :func:`record_evaluation`;
  before that it says ``not_evaluated`` rather than inventing a score.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from lexbrief.storage.migrations import deterministic_id
from lexbrief.studio import audit
from lexbrief.sysinfo import utc_now

__all__ = [
    "AGENT_NAMES",
    "AGENT_SPECS",
    "KNOWN_SCOPES",
    "PROTECTED_SCOPES",
    "SUCCESS_STATUSES",
    "AgentError",
    "ensure_agents",
    "list_agents",
    "get_agent",
    "update_agent",
    "set_enabled",
    "check_scope",
    "require_scope",
    "record_evaluation",
    "agent_stats",
    "AGENT_FOR_STAGE",
    "SCOPE_FOR_STAGE",
]

#: Local model every Studio agent is registered against. Deterministic offline stages
#: make no model call; when a paid or local model call does happen, it must pass
#: :func:`lexbrief.budget.decide` first and is logged to ``agent_runs``.
DEFAULT_PROVIDER = "ollama"
DEFAULT_MODEL = "deepseek-r1:latest"

#: Scopes no agent may ever be granted, however the request is phrased.
PROTECTED_SCOPES: frozenset[str] = frozenset(
    {
        "approval.approve",
        "agents.manage",
        "budget.override",
        "publishing.bypass_gate",
        "security.secrets",
    }
)

#: The nine agents, in the brief's table order.
AGENT_SPECS: tuple[dict[str, Any], ...] = (
    {
        "key": "researcher",
        "name": "Researcher",
        "role": "Discover and collect sources",
        "description": "Collects candidate topics and builds research dossiers from stored sources.",
        "scopes": ("topics.discover", "topics.research", "sources.read"),
        "tools": ("sources.read", "topics.record", "dossier.build"),
    },
    {
        "key": "verifier",
        "name": "Verifier",
        "role": "Validate claims and identify gaps",
        "description": "Lifts material claims into the evidence ledger and checks them against linked citations.",
        "scopes": ("claims.verify", "evidence.read"),
        "tools": ("evidence.read", "claims.lift", "claims.verify"),
    },
    {
        "key": "strategist",
        "name": "Strategist",
        "role": "Rank topics and develop angles",
        "description": "Scores topics and proposes editorial angles as recommendations only.",
        "scopes": ("topics.score", "ideas.propose"),
        "tools": ("scoring.score", "ideas.propose"),
    },
    {
        "key": "editor",
        "name": "Editor",
        "role": "Create and review campaign briefs",
        "description": "Assembles campaign briefs and runs quality checks; never approves its own work.",
        "scopes": ("campaign.brief", "quality.review"),
        "tools": ("campaign.assemble", "quality.check"),
    },
    {
        "key": "writer",
        "name": "Writer",
        "role": "Generate articles and platform copy",
        "description": "Creates draft content only; cannot approve, schedule or publish.",
        "scopes": ("content.draft",),
        "tools": ("draft.generate",),
    },
    {
        "key": "designer",
        "name": "Designer",
        "role": "Produce visual directions and assets",
        "description": "Creates image assets in the media library with licence and provenance recorded.",
        "scopes": ("media.graphics",),
        "tools": ("assets.create", "assets.register"),
    },
    {
        "key": "video_producer",
        "name": "Video Producer",
        "role": "Generate scenes and render instructions",
        "description": "Plans video scenes and render jobs; does not publish.",
        "scopes": ("media.video",),
        "tools": ("video.scenes", "media.enqueue"),
    },
    {
        "key": "publisher",
        "name": "Publisher",
        "role": "Publish approved immutable versions",
        "description": "Schedules and dispatches only versions covered by a live frozen approval.",
        "scopes": ("publish.schedule", "publish.dispatch"),
        "tools": ("publishing.schedule", "publishing.dispatch"),
    },
    {
        "key": "analyst",
        "name": "Analyst",
        "role": "Retrieve and interpret metrics",
        "description": "Reads stored analytics observations and updates goal measurements; read-only.",
        "scopes": ("analytics.read", "goals.measure"),
        "tools": ("analytics.read", "goals.measure"),
    },
)

AGENT_NAMES: tuple[str, ...] = tuple(spec["name"] for spec in AGENT_SPECS)

KNOWN_SCOPES: frozenset[str] = frozenset(
    scope for spec in AGENT_SPECS for scope in spec["scopes"]
)

#: Which agent owns each newsroom stage, and the scope it must hold to run it. The
#: ``approval`` stage has no agent on purpose: only the owner may approve.
AGENT_FOR_STAGE: dict[str, str] = {
    "discover": "Researcher",
    "score": "Strategist",
    "research": "Researcher",
    "verify": "Verifier",
    "ideate": "Strategist",
    "draft": "Writer",
    "media": "Designer",
    "quality_check": "Editor",
    "schedule": "Publisher",
    "publish": "Publisher",
    "analytics": "Analyst",
}

SCOPE_FOR_STAGE: dict[str, str] = {
    "discover": "topics.discover",
    "score": "topics.score",
    "research": "topics.research",
    "verify": "claims.verify",
    "ideate": "ideas.propose",
    "draft": "content.draft",
    "media": "media.graphics",
    "quality_check": "quality.review",
    "schedule": "publish.schedule",
    "publish": "publish.dispatch",
    "analytics": "analytics.read",
}

#: Statuses in ``agent_runs`` that count as a success. Anything else is a failure.
SUCCESS_STATUSES: tuple[str, ...] = ("ok", "completed", "success")


class AgentError(ValueError):
    """A registry or scope refusal. ``code`` is stable for callers and tests."""

    def __init__(self, message: str, *, code: str = "agent_error", agent: str = "") -> None:
        super().__init__(message)
        self.code = code
        self.agent = agent


def _json_list(raw: Any) -> list[str]:
    try:
        value = json.loads(raw or "[]")
    except ValueError:
        value = []
    if not isinstance(value, list):
        return []
    return [str(item) for item in value]


def _json_dict(raw: Any) -> dict[str, Any]:
    try:
        value = json.loads(raw or "{}")
    except ValueError:
        value = {}
    return value if isinstance(value, dict) else {}


def _spec_for(key_or_name: str) -> dict[str, Any] | None:
    want = str(key_or_name or "").strip().lower()
    for spec in AGENT_SPECS:
        if spec["key"] == want or spec["name"].lower() == want:
            return spec
    return None


def _row_to_agent(row: Any, *, with_stats: bool = True, conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    permissions = _json_dict(row["permissions_json"])
    agent = {
        "agent_id": str(row["agent_id"]),
        "name": str(row["name"]),
        "role": str(row["role"] or ""),
        "description": str(row["description"] or ""),
        "enabled": bool(int(row["enabled"] or 0)),
        "provider": str(row["provider"] or ""),
        "model": str(row["model"] or ""),
        "prompt_version": str(row["prompt_version"] or ""),
        "tools": _json_list(row["tools_json"]),
        "scopes": [str(item) for item in (permissions.get("scopes") or [])],
        "permissions": permissions,
        "evaluation": _json_dict(row["evaluation_json"]),
        "created_at": str(row["created_at"] or ""),
        "updated_at": str(row["updated_at"] or ""),
    }
    if with_stats and conn is not None:
        agent["stats"] = agent_stats(conn, agent["name"])
    return agent


def agent_stats(conn: sqlite3.Connection, agent_name: str) -> dict[str, Any]:
    """Measured usage for one agent, summed from ``agent_runs`` (never estimated)."""
    rows = conn.execute(
        "SELECT status, tokens_in, tokens_out, seconds, cost_inr, created_at"
        " FROM agent_runs WHERE agent = ?",
        (str(agent_name),),
    ).fetchall()
    runs = len(rows)
    succeeded = sum(1 for row in rows if str(row[0]) in SUCCESS_STATUSES)
    failed = runs - succeeded
    tokens_in = sum(int(row[1] or 0) for row in rows)
    tokens_out = sum(int(row[2] or 0) for row in rows)
    seconds = round(sum(float(row[3] or 0.0) for row in rows), 3)
    cost_inr = round(sum(float(row[4] or 0.0) for row in rows), 4)
    last_run_at = max((str(row[5] or "") for row in rows), default="")
    recent_rows = conn.execute(
        "SELECT agent_run_id, stage, item_id, model, prompt_version, status, attempts,"
        " tokens_in, tokens_out, seconds, cost_inr, error, created_at"
        " FROM agent_runs WHERE agent = ? ORDER BY agent_run_id DESC LIMIT 5",
        (str(agent_name),),
    ).fetchall()
    recent = [
        {
            "agent_run_id": int(row[0]),
            "stage": str(row[1] or ""),
            "item_id": str(row[2] or ""),
            "model": str(row[3] or ""),
            "prompt_version": str(row[4] or ""),
            "status": str(row[5] or ""),
            "attempts": int(row[6] or 1),
            "tokens_in": int(row[7] or 0),
            "tokens_out": int(row[8] or 0),
            "seconds": float(row[9] or 0.0),
            "cost_inr": float(row[10] or 0.0),
            "error": str(row[11] or ""),
            "created_at": str(row[12] or ""),
        }
        for row in recent_rows
    ]
    return {
        "runs": runs,
        "succeeded": succeeded,
        "failed": failed,
        "success_rate": (round(succeeded / runs, 4) if runs else None),
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "seconds": seconds,
        "cost_inr": cost_inr,
        "last_run_at": last_run_at,
        "recent": recent,
    }


def ensure_agents(conn: sqlite3.Connection, *, actor: str = "owner") -> list[dict[str, Any]]:
    """Seed the nine agents if absent; existing rows are left exactly as the owner set them."""
    now = utc_now()
    created: list[str] = []
    for spec in AGENT_SPECS:
        agent_id = deterministic_id("agt", spec["name"])
        exists = conn.execute(
            "SELECT 1 FROM agents WHERE agent_id = ? OR name = ?", (agent_id, spec["name"])
        ).fetchone()
        if exists is not None:
            continue
        scopes = list(spec["scopes"])
        conn.execute(
            """
            INSERT INTO agents (
                agent_id, name, role, description, enabled, provider, model,
                prompt_version, tools_json, permissions_json, evaluation_json,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                agent_id,
                spec["name"],
                spec["role"],
                spec["description"],
                DEFAULT_PROVIDER,
                DEFAULT_MODEL,
                f"{spec['key']}-v1",
                json.dumps(list(spec["tools"])),
                json.dumps({"scopes": scopes}, sort_keys=True),
                json.dumps({"status": "not_evaluated"}),
                now,
                now,
            ),
        )
        created.append(spec["name"])
    if created:
        audit.record(
            conn,
            "agents.registered",
            actor=actor,
            entity_type="agent_registry",
            entity_id="newsroom",
            detail={"created": created},
        )
    return list_agents(conn)


def _fetch_row(conn: sqlite3.Connection, agent: str) -> Any:
    row = conn.execute(
        "SELECT * FROM agents WHERE agent_id = ? OR name = ?", (str(agent), str(agent))
    ).fetchone()
    if row is None:
        row = conn.execute(
            "SELECT * FROM agents WHERE lower(name) = lower(?)", (str(agent),)
        ).fetchone()
    return row


def get_agent(conn: sqlite3.Connection, agent: str) -> dict[str, Any] | None:
    row = _fetch_row(conn, agent)
    if row is None:
        return None
    return _row_to_agent(row, conn=conn)


def list_agents(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """All registered agents in the brief's order, with measured stats."""
    rows = conn.execute("SELECT * FROM agents").fetchall()
    order = {name: index for index, name in enumerate(AGENT_NAMES)}
    agents = [_row_to_agent(row, conn=conn) for row in rows]
    agents.sort(key=lambda item: (order.get(item["name"], 99), item["name"]))
    return agents


def _require_owner(actor: str, action: str) -> None:
    if str(actor or "").strip() != "owner":
        raise AgentError(
            f"only the owner may {action}; agents cannot change the registry",
            code="forbidden_actor",
            agent=str(actor or ""),
        )


def _clean_scopes(scopes: Any) -> list[str]:
    if isinstance(scopes, str):
        scopes = [part.strip() for part in scopes.split(",")]
    clean = sorted({str(scope).strip() for scope in (scopes or []) if str(scope).strip()})
    for scope in clean:
        if scope in PROTECTED_SCOPES:
            raise AgentError(
                f"scope {scope!r} is protected and can never be granted to an agent",
                code="protected_scope",
            )
        if scope not in KNOWN_SCOPES:
            raise AgentError(f"unknown agent scope {scope!r}", code="unknown_scope")
    return clean


def update_agent(
    conn: sqlite3.Connection,
    agent: str,
    *,
    actor: str = "owner",
    role: str | None = None,
    description: str | None = None,
    provider: str | None = None,
    model: str | None = None,
    prompt_version: str | None = None,
    tools: list[str] | None = None,
    scopes: list[str] | None = None,
    enabled: bool | None = None,
) -> dict[str, Any]:
    """Owner-only edit of an agent's registry row. Protected scopes are refused."""
    _require_owner(actor, "update an agent")
    row = _fetch_row(conn, agent)
    if row is None:
        raise AgentError(f"no agent {agent!r}", code="unknown_agent", agent=str(agent))
    current_scopes = [str(item) for item in (_json_dict(row["permissions_json"]).get("scopes") or [])]
    changes: dict[str, Any] = {}
    if role is not None:
        changes["role"] = str(role).strip()[:200]
    if description is not None:
        changes["description"] = str(description).strip()[:500]
    if provider is not None:
        changes["provider"] = str(provider).strip()[:80]
    if model is not None:
        changes["model"] = str(model).strip()[:120]
    if prompt_version is not None:
        changes["prompt_version"] = str(prompt_version).strip()[:80]
    if tools is not None:
        changes["tools_json"] = json.dumps(
            sorted({str(tool).strip() for tool in tools if str(tool).strip()})
        )
    if scopes is not None:
        clean = _clean_scopes(scopes)
        changes["permissions_json"] = json.dumps(
            {"scopes": clean}, sort_keys=True
        )
    if enabled is not None:
        changes["enabled"] = 1 if enabled else 0
    if not changes:
        return _row_to_agent(row, conn=conn) or {}
    assignments = ", ".join(f"{column} = ?" for column in changes)
    now = utc_now()
    conn.execute(
        f"UPDATE agents SET {assignments}, updated_at = ? WHERE agent_id = ?",
        tuple(changes.values()) + (now, str(row["agent_id"])),
    )
    detail: dict[str, Any] = {"changed": sorted(changes)}
    if "permissions_json" in changes:
        detail["scopes_before"] = current_scopes
        detail["scopes_after"] = json.loads(changes["permissions_json"])["scopes"]
    audit.record(
        conn,
        "agents.updated",
        actor=actor,
        entity_type="agent",
        entity_id=str(row["agent_id"]),
        detail=detail,
    )
    return get_agent(conn, str(row["agent_id"])) or {}


def set_enabled(
    conn: sqlite3.Connection, agent: str, enabled: bool, *, actor: str = "owner", reason: str = ""
) -> dict[str, Any]:
    """Enable or disable an agent (owner only); audited with the reason."""
    _require_owner(actor, "enable or disable an agent")
    row = _fetch_row(conn, agent)
    if row is None:
        raise AgentError(f"no agent {agent!r}", code="unknown_agent", agent=str(agent))
    now = utc_now()
    conn.execute(
        "UPDATE agents SET enabled = ?, updated_at = ? WHERE agent_id = ?",
        (1 if enabled else 0, now, str(row["agent_id"])),
    )
    audit.record(
        conn,
        "agents.enabled" if enabled else "agents.disabled",
        actor=actor,
        entity_type="agent",
        entity_id=str(row["agent_id"]),
        detail={"name": str(row["name"]), "reason": str(reason or "")[:300]},
    )
    return get_agent(conn, str(row["agent_id"])) or {}


def check_scope(conn: sqlite3.Connection, agent: str, scope: str) -> dict[str, Any]:
    """Non-raising scope check: allowed plus a stable refusal code and reason."""
    want = str(scope or "").strip()
    row = _fetch_row(conn, agent)
    if row is None:
        return {
            "allowed": False,
            "code": "unknown_agent",
            "agent": str(agent),
            "scope": want,
            "reason": f"no agent {agent!r} is registered",
        }
    name = str(row["name"])
    if not int(row["enabled"] or 0):
        return {
            "allowed": False,
            "code": "disabled",
            "agent": name,
            "scope": want,
            "reason": f"{name} is disabled",
        }
    if not want or want in PROTECTED_SCOPES:
        return {
            "allowed": False,
            "code": "out_of_scope",
            "agent": name,
            "scope": want,
            "reason": f"{name} may not call {want or '(empty scope)'}",
        }
    granted = [str(item) for item in (_json_dict(row["permissions_json"]).get("scopes") or [])]
    if want not in granted:
        return {
            "allowed": False,
            "code": "out_of_scope",
            "agent": name,
            "scope": want,
            "reason": f"{name} may not call {want} (scope not granted)",
        }
    return {
        "allowed": True,
        "code": "",
        "agent": name,
        "scope": want,
        "reason": f"{name} is enabled and holds {want}",
    }


def require_scope(conn: sqlite3.Connection, agent: str, scope: str) -> dict[str, Any]:
    """Raise :class:`AgentError` unless this agent is enabled and holds this scope.

    Returns the agent row (with stats) when allowed, so the caller has the model and
    prompt version to record alongside the run.
    """
    verdict = check_scope(conn, agent, scope)
    if not verdict["allowed"]:
        raise AgentError(verdict["reason"], code=verdict["code"], agent=verdict["agent"])
    loaded = get_agent(conn, verdict["agent"])
    if loaded is None:
        raise AgentError(verdict["reason"], code="unknown_agent", agent=verdict["agent"])
    return loaded


def record_evaluation(
    conn: sqlite3.Connection,
    agent: str,
    *,
    status: str,
    score: float | None = None,
    notes: str = "",
    evaluator: str = "owner",
    actor: str = "owner",
) -> dict[str, Any]:
    """Store an owner-recorded evaluation result on the agent's registry row."""
    _require_owner(actor, "record an evaluation")
    row = _fetch_row(conn, agent)
    if row is None:
        raise AgentError(f"no agent {agent!r}", code="unknown_agent", agent=str(agent))
    clean_status = str(status or "").strip() or "not_evaluated"
    evaluation: dict[str, Any] = {
        "status": clean_status,
        "score": None if score is None else float(score),
        "notes": str(notes or "")[:500],
        "evaluator": str(evaluator or "owner"),
        "at": utc_now(),
    }
    now = evaluation["at"]
    conn.execute(
        "UPDATE agents SET evaluation_json = ?, updated_at = ? WHERE agent_id = ?",
        (json.dumps(evaluation, ensure_ascii=False, sort_keys=True), now, str(row["agent_id"])),
    )
    audit.record(
        conn,
        "agents.evaluation.recorded",
        actor=actor,
        entity_type="agent",
        entity_id=str(row["agent_id"]),
        detail={"name": str(row["name"]), "status": clean_status, "score": evaluation["score"]},
    )
    return evaluation

