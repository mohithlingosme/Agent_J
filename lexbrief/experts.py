"""Domain expert engine — versioned specialist profiles, typed envelopes and structured reports (R5).

Implements the expert half of spec §5.3 (domain specialists selected by relevance), §5.4
(the typed job envelope and structured agent response contract) and §6.6 (the domain
agent profile fields). Analysis is deterministic and offline: every finding quotes a
stored evidence item, no model call and no network call is made, and the same inputs
always produce the same report id and the same content.

Nothing here invents a fact. An expert reads the evidence items carried by a dossier
(``dossier["evidence"]``; see :func:`dossier_from_retrieval` for the bridge to the R3
retrieval store), records one finding per (claim, stance) with the evidence ids behind
it, and reports ``insufficient_evidence`` when the dossier carries no evidence at all
or ``abstained`` when none of the evidence falls inside its scope. Disagreement between
experts is recorded as a conflict row and either resolved by an explicit authority
precedence rule or left ``unresolved`` with ``requires_more_evidence = 1`` for the EIC
to surface; it is never averaged away.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from lexbrief.storage.migrations import deterministic_id
from lexbrief.studio.audit import record as audit_record
from lexbrief.sysinfo import utc_now

__all__ = [
    "DEFAULT_PROFILES",
    "PROFILE_FIELDS",
    "ENVELOPE_FIELDS",
    "RESPONSE_FIELDS",
    "REPORT_STATUSES",
    "CONFLICT_STATUSES",
    "ExpertError",
    "response_schema",
    "seed_profiles",
    "get_profile",
    "list_profiles",
    "profile_history",
    "save_profile_version",
    "select_experts",
    "build_job_envelope",
    "validate_envelope",
    "validate_agent_response",
    "analyze_expert",
    "detect_conflicts",
    "reconcile_conflicts",
    "run_expert_analysis",
    "get_report",
    "list_reports",
    "get_conflict",
    "list_conflicts",
    "dossier_from_retrieval",
]

REPORT_STATUSES: tuple[str, ...] = ("ok", "abstained", "insufficient_evidence", "failed")
CONFLICT_STATUSES: tuple[str, ...] = ("open", "unresolved", "resolved")
STANCES: tuple[str, ...] = ("supports", "opposes", "neutral")

#: Lower sorts first: the authority tier used for confidence and for the precedence rule.
TIER_RANK: dict[str, int] = {"A": 0, "B": 1, "C": 2}
TIER_CONFIDENCE: dict[str, float] = {"A": 0.9, "B": 0.75, "C": 0.55}
_UNRATED_CONFIDENCE = 0.4

#: Every field of the §5.4 typed job envelope, in spec order.
ENVELOPE_FIELDS: tuple[str, ...] = (
    "job_id",
    "task_id",
    "trace_id",
    "parent_task_id",
    "tenant_id",
    "brand_id",
    "owner_context",
    "task_type",
    "objective",
    "input_document_ids",
    "evidence_refs",
    "source_filters",
    "temporal_constraints",
    "jurisdiction_constraints",
    "output_schema",
    "completion_criteria",
    "allowed_tool_ids",
    "permission_classes",
    "model_policy",
    "token_ceiling",
    "cost_ceiling_inr",
    "deadline",
    "max_attempts",
    "max_tool_calls",
    "idempotency_key",
    "required_approval_state",
    "correlation",
    "audit_metadata",
)

#: Every field of the §5.4 structured agent response, in spec order.
RESPONSE_FIELDS: tuple[str, ...] = (
    "status",
    "result",
    "evidence_refs",
    "assumptions",
    "limitations",
    "confidence",
    "warnings",
    "unresolved_conflicts",
    "usage",
    "next_step",
    "trace_ids",
)

#: §6.6 profile fields mapped onto the ``expert_profiles`` columns.
PROFILE_FIELDS: dict[str, str] = {
    "display_name": "display_name",
    "domain": "domain",
    "subdomains": "subdomains_json",
    "keywords": "keywords_json",
    "purpose": "purpose",
    "scope": "scope",
    "scope_exclusions": "scope_exclusions",
    "system_instruction_version": "system_instruction_version",
    "languages": "languages_json",
    "source_tier_priorities": "source_tier_priorities_json",
    "source_exclusions": "source_exclusions_json",
    "rights_conditions": "rights_conditions",
    "temporal_filter": "temporal_filter",
    "jurisdiction_filter": "jurisdiction_filter",
    "collections": "collections_json",
    "tools": "tools_json",
    "permissions": "permissions_json",
    "output_schema": "output_schema_json",
    "risk_class": "risk_class",
    "model_policy": "model_policy_json",
    "token_budget": "token_budget",
    "cost_budget_inr": "cost_budget_inr",
    "eval_corpus": "eval_corpus",
    "release_threshold": "release_threshold",
    "reviewer_requirements": "reviewer_requirements_json",
    "failure_taxonomy": "failure_taxonomy_json",
    "change_note": "change_note",
}

_LIST_PROFILE_FIELDS = frozenset(
    {
        "subdomains",
        "keywords",
        "languages",
        "source_tier_priorities",
        "source_exclusions",
        "collections",
        "tools",
        "permissions",
        "reviewer_requirements",
        "failure_taxonomy",
    }
)


class ExpertError(ValueError):
    """Raised when a profile, envelope, response or dossier breaks the contract."""


def response_schema() -> dict[str, Any]:
    """The JSON schema every expert response must satisfy (spec §5.4)."""
    string_list = {"type": "array", "items": {"type": "string"}}
    return {
        "type": "object",
        "required": list(RESPONSE_FIELDS),
        "properties": {
            "status": {"type": "string", "enum": list(REPORT_STATUSES)},
            "result": {"type": "object"},
            "evidence_refs": string_list,
            "assumptions": string_list,
            "limitations": string_list,
            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            "warnings": string_list,
            "unresolved_conflicts": string_list,
            "usage": {"type": "object"},
            "next_step": {"type": "string"},
            "trace_ids": string_list,
        },
    }


def _schema_json() -> str:
    return json.dumps(response_schema(), sort_keys=True)


_FAILURE_TAXONOMY = [
    "insufficient_evidence",
    "scope_abstain",
    "conflicting_evidence",
    "malformed_output",
    "tool_error",
]

#: The seven domain specialist profiles of spec §5.3. Each is seeded at version 1;
#: later edits go through :func:`save_profile_version`, which marks the prior row
#: superseded and keeps the history.
DEFAULT_PROFILES: tuple[dict[str, Any], ...] = (
    {
        "profile_key": "indian_law_regulation",
        "display_name": "Indian law and regulation specialist",
        "domain": "Indian law and regulation",
        "subdomains": [
            "constitutional law",
            "statutory interpretation",
            "court judgments",
            "regulatory orders",
            "legal procedure",
        ],
        "keywords": [
            "judgment",
            "judgement",
            "court",
            "supreme court",
            "high court",
            "statute",
            "act",
            "section",
            "regulation",
            "tribunal",
            "gazette",
            "notification",
            "appeal",
            "stay",
            "bench",
            "legal",
            "law",
            "penal",
            "compensation",
            "writ",
            "ordinance",
        ],
        "purpose": (
            "Read stored legal material and state which statutory text, court holding and "
            "procedural position the evidence records, flagging anything the evidence does "
            "not establish."
        ),
        "scope": "Indian statutes, subordinate legislation, court and tribunal decisions and regulator orders.",
        "scope_exclusions": "No legal advice; no prediction of how a court will decide.",
        "languages": ["en"],
        "source_tier_priorities": ["A", "B", "C"],
        "rights_conditions": "Official court, Gazette and legislature text is preferred; rights review still applies.",
        "temporal_filter": "Use the recorded decision/publication dates; never assume later law applies retroactively.",
        "jurisdiction_filter": "IN",
        "risk_class": "high",
        "reviewer_requirements": ["legal_reviewer", "human_editor"],
        "change_note": "initial seed from spec §5.3",
    },
    {
        "profile_key": "finance_economics",
        "display_name": "Finance and economics specialist",
        "domain": "Finance and economics",
        "subdomains": [
            "monetary policy",
            "public finance",
            "markets",
            "banking and insurance",
            "trade and tariffs",
        ],
        "keywords": [
            "economy",
            "economic",
            "inflation",
            "gdp",
            "rbi",
            "repo rate",
            "monetary policy",
            "fiscal",
            "budget",
            "market",
            "rupee",
            "interest rate",
            "bond",
            "banking",
            "credit",
            "investment",
            "tariff",
            "trade",
            "insurance",
            "premium",
            "insurer",
            "claim",
            "income",
            "interest",
        ],
        "purpose": (
            "Read stored financial and economic evidence and state the recorded figures, "
            "instruments and market positions without extrapolating beyond them."
        ),
        "scope": "Macroeconomics, financial markets, banking, insurance and public finance.",
        "scope_exclusions": "No investment, insurance or tax advice; no price forecasts.",
        "languages": ["en"],
        "source_tier_priorities": ["A", "B", "C"],
        "risk_class": "medium",
        "reviewer_requirements": ["human_editor"],
        "change_note": "initial seed from spec §5.3",
    },
    {
        "profile_key": "accounting_audit_taxation",
        "display_name": "Accounting, audit and taxation specialist",
        "domain": "Accounting, audit and taxation",
        "subdomains": [
            "financial reporting",
            "statutory audit",
            "direct tax",
            "indirect tax (GST)",
            "taxation of income and capital gains",
        ],
        "keywords": [
            "accounting",
            "accountant",
            "audit",
            "auditor",
            "balance sheet",
            "revenue recognition",
            "depreciation",
            "ledger",
            "bookkeeping",
            "gst",
            "goods and services tax",
            "income tax",
            "tds",
            "tax assessment",
            "taxation",
            "tax",
            "filing",
            "balance-sheet",
        ],
        "purpose": (
            "Read stored accounting, audit and tax evidence and state the recorded "
            "obligations, figures and standards with their source."
        ),
        "scope": "Reporting standards, audit findings, direct and indirect tax obligations.",
        "scope_exclusions": "No tax planning, return preparation or audit opinion.",
        "languages": ["en"],
        "source_tier_priorities": ["A", "B", "C"],
        "risk_class": "medium",
        "reviewer_requirements": ["human_editor"],
        "change_note": "initial seed from spec §5.3",
    },
    {
        "profile_key": "business_management",
        "display_name": "Business and management specialist",
        "domain": "Business and management",
        "subdomains": [
            "corporate strategy",
            "governance",
            "operations and supply chain",
            "mergers and acquisitions",
            "entrepreneurship",
        ],
        "keywords": [
            "company",
            "corporate",
            "governance",
            "board",
            "merger",
            "acquisition",
            "strategy",
            "management",
            "supply chain",
            "operations",
            "startup",
            "entrepreneur",
            "shareholder",
            "stakeholder",
            "restructuring",
            "esg",
        ],
        "purpose": (
            "Read stored business evidence and state the recorded corporate actions, "
            "governance facts and operational positions."
        ),
        "scope": "Corporate actions, governance, strategy, operations and management.",
        "scope_exclusions": "No business or investment advice.",
        "languages": ["en"],
        "source_tier_priorities": ["A", "B", "C"],
        "risk_class": "low",
        "reviewer_requirements": ["human_editor"],
        "change_note": "initial seed from spec §5.3",
    },
    {
        "profile_key": "technology_automobiles",
        "display_name": "Technology and automobiles specialist",
        "domain": "Technology and automobiles",
        "subdomains": [
            "motor vehicles",
            "electric mobility",
            "road safety",
            "vehicle regulation and type approval",
            "transport technology",
        ],
        "keywords": [
            "automobile",
            "automotive",
            "motor vehicle",
            "motor vehicles",
            "vehicle",
            "vehicles",
            "car",
            "two-wheeler",
            "electric vehicle",
            "ev",
            "battery",
            "road safety",
            "driving licence",
            "driving license",
            "transport",
            "registration",
            "manufacturer",
            "recall",
            "chassis",
            "emission",
            "highway",
            "accident",
        ],
        "purpose": (
            "Read stored automobile and transport-technology evidence and state the "
            "recorded vehicle facts, standards and regulatory requirements."
        ),
        "scope": "Motor vehicles, electric mobility, road safety and vehicle regulation.",
        "scope_exclusions": "No vehicle-safety certification or purchase advice.",
        "languages": ["en"],
        "source_tier_priorities": ["A", "B", "C"],
        "risk_class": "medium",
        "reviewer_requirements": ["human_editor"],
        "change_note": "initial seed from spec §5.3",
    },
    {
        "profile_key": "ai_ml",
        "display_name": "Artificial intelligence and machine learning specialist",
        "domain": "Artificial intelligence and machine learning",
        "subdomains": [
            "machine learning",
            "large language models",
            "ai evaluation",
            "ai governance",
            "applied ai systems",
        ],
        "keywords": [
            "artificial intelligence",
            "machine learning",
            "neural network",
            "deep learning",
            "large language model",
            "llm",
            "foundation model",
            "training data",
            "ai model",
            "ai system",
            "ai governance",
            "ai evaluation",
            "benchmark",
            "inference",
            "gpu",
            "transformer",
            "dataset",
        ],
        "purpose": (
            "Read stored AI and machine-learning evidence and state the recorded model, "
            "evaluation and governance facts without claiming capabilities the evidence "
            "does not show."
        ),
        "scope": "AI and machine-learning systems, evaluation, policy and governance.",
        "scope_exclusions": "No claim that any foundation model was trained or fine-tuned here.",
        "languages": ["en"],
        "source_tier_priorities": ["A", "B", "C"],
        "risk_class": "medium",
        "reviewer_requirements": ["human_editor"],
        "change_note": "initial seed from spec §5.3",
    },
    {
        "profile_key": "software_engineering",
        "display_name": "Software engineering and programming specialist",
        "domain": "Software engineering and programming",
        "subdomains": [
            "software architecture",
            "programming languages",
            "databases",
            "software security",
            "developer tooling",
        ],
        "keywords": [
            "software",
            "programming",
            "programmer",
            "source code",
            "coding",
            "api",
            "database",
            "cloud",
            "vulnerability",
            "open source",
            "framework",
            "deployment",
            "compiler",
            "python",
            "javascript",
            "typescript",
            "kubernetes",
            "repository",
            "software release",
        ],
        "purpose": (
            "Read stored software-engineering evidence and state the recorded technical "
            "facts, defects and practices with their source."
        ),
        "scope": "Software design, programming, databases, security and developer tooling.",
        "scope_exclusions": "No exploit instructions or code execution against live systems.",
        "languages": ["en"],
        "source_tier_priorities": ["A", "B", "C"],
        "risk_class": "low",
        "reviewer_requirements": ["human_editor"],
        "change_note": "initial seed from spec §5.3",
    },
)


# --------------------------------------------------------------------------- helpers


def _digest(value: Any) -> str:
    material = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _loads(raw: Any, default: Any) -> Any:
    if isinstance(raw, (list, dict)):
        return raw
    try:
        value = json.loads(str(raw)) if raw not in (None, "") else default
    except ValueError:
        return default
    return value if isinstance(value, type(default)) else default


def _clean_text(value: Any, field: str, *, limit: int = 2000, required: bool = False) -> str:
    text = str(value or "").strip()
    if required and not text:
        raise ExpertError(f"{field} is required")
    if len(text) > limit:
        raise ExpertError(f"{field} is longer than {limit} characters")
    return text


def _clean_list(value: Any, field: str, *, limit: int = 50) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        raise ExpertError(f"{field} must be a list of strings")
    cleaned: list[str] = []
    for item in value:
        text = str(item or "").strip()
        if not text:
            continue
        if len(text) > 300:
            raise ExpertError(f"{field} entry is longer than 300 characters")
        cleaned.append(text)
    if len(cleaned) > limit:
        raise ExpertError(f"{field} accepts at most {limit} entries")
    return cleaned


def _normalise_stance(value: Any) -> str:
    text = str(value or "").strip().lower()
    return text if text in STANCES else "supports"


def _tier_rank(tier: Any) -> int:
    return TIER_RANK.get(str(tier or "").strip().upper(), 3)


def _tier_confidence(tier: Any) -> float:
    return TIER_CONFIDENCE.get(str(tier or "").strip().upper(), _UNRATED_CONFIDENCE)


def _validate_profile_fields(fields: dict[str, Any], *, require_core: bool) -> dict[str, Any]:
    """Validate and normalise the editable §6.6 profile fields. Unknown keys are refused."""
    unknown = set(fields) - set(PROFILE_FIELDS)
    if unknown:
        raise ExpertError(f"unknown profile fields: {', '.join(sorted(unknown))}")
    out: dict[str, Any] = {}
    for name, value in fields.items():
        if name in _LIST_PROFILE_FIELDS:
            out[name] = _clean_list(value, name)
        elif name == "output_schema":
            if not isinstance(value, dict):
                raise ExpertError("output_schema must be an object")
            out[name] = value
        elif name == "model_policy":
            if not isinstance(value, dict):
                raise ExpertError("model_policy must be an object")
            out[name] = value
        elif name == "risk_class":
            risk = str(value or "").strip().lower()
            if risk not in ("low", "medium", "high"):
                raise ExpertError("risk_class must be low, medium or high")
            out[name] = risk
        elif name == "token_budget":
            try:
                number = int(value)
            except (TypeError, ValueError) as exc:
                raise ExpertError("token_budget must be an integer") from exc
            if number < 0:
                raise ExpertError("token_budget must be zero or more")
            out[name] = number
        elif name == "cost_budget_inr":
            try:
                amount = float(value)
            except (TypeError, ValueError) as exc:
                raise ExpertError("cost_budget_inr must be a number") from exc
            if amount < 0:
                raise ExpertError("cost_budget_inr must be zero or more")
            out[name] = amount
        elif name == "release_threshold":
            try:
                threshold = float(value)
            except (TypeError, ValueError) as exc:
                raise ExpertError("release_threshold must be a number") from exc
            if not 0.0 <= threshold <= 1.0:
                raise ExpertError("release_threshold must be between 0 and 1")
            out[name] = threshold
        elif name in ("domain", "purpose", "scope"):
            out[name] = _clean_text(value, name, limit=2000, required=require_core)
        elif name == "display_name":
            out[name] = _clean_text(value, name, limit=200)
        elif name == "system_instruction_version":
            out[name] = _clean_text(value, name, limit=40) or "v1"
        elif name == "eval_corpus":
            out[name] = _clean_text(value, name, limit=500)
        else:
            out[name] = _clean_text(value, name, limit=1000)
    return out


def _profile_from_values(
    profile_key: str,
    version: int,
    values: dict[str, Any],
    *,
    status: str = "active",
    change_note: str = "",
    created_at: str = "",
    created_by: str = "owner",
) -> dict[str, Any]:
    key = str(profile_key or "").strip()
    if not key:
        raise ExpertError("profile_key is required")
    clean = _validate_profile_fields(values, require_core=True)
    base = {
        "display_name": key.replace("_", " ").title(),
        "subdomains": [],
        "keywords": [],
        "scope_exclusions": "",
        "languages": ["en"],
        "source_tier_priorities": ["A", "B", "C"],
        "source_exclusions": [],
        "rights_conditions": "",
        "temporal_filter": "",
        "jurisdiction_filter": "",
        "collections": [],
        "tools": [],
        "permissions": [],
        "risk_class": "low",
        "model_policy": {"mode": "deterministic", "model": "", "max_calls": 0},
        "token_budget": 0,
        "cost_budget_inr": 0.0,
        "eval_corpus": "",
        "release_threshold": 1.0,
        "reviewer_requirements": [],
        "failure_taxonomy": list(_FAILURE_TAXONOMY),
    }
    base.update(clean)
    for name in ("system_instruction_version", "output_schema", "change_note"):
        if name not in base or base.get(name) in (None, ""):
            base[name] = (
                "v1"
                if name == "system_instruction_version"
                else response_schema()
                if name == "output_schema"
                else change_note
            )
    if not base.get("output_schema"):
        base["output_schema"] = response_schema()
    base["system_instruction_version"] = str(base.get("system_instruction_version") or "v1")
    base["change_note"] = str(change_note or base.get("change_note") or "")
    return {
        "profile_id": deterministic_id("xprf", key, version),
        "profile_key": key,
        "version": int(version),
        "status": status,
        "display_name": str(base["display_name"]),
        "domain": str(base["domain"]),
        "subdomains": list(base["subdomains"]),
        "keywords": list(base["keywords"]),
        "purpose": str(base["purpose"]),
        "scope": str(base["scope"]),
        "scope_exclusions": str(base["scope_exclusions"]),
        "system_instruction_version": str(base["system_instruction_version"]),
        "languages": list(base["languages"]),
        "source_tier_priorities": list(base["source_tier_priorities"]),
        "source_exclusions": list(base["source_exclusions"]),
        "rights_conditions": str(base["rights_conditions"]),
        "temporal_filter": str(base["temporal_filter"]),
        "jurisdiction_filter": str(base["jurisdiction_filter"]),
        "collections": list(base["collections"]),
        "tools": list(base["tools"]),
        "permissions": list(base["permissions"]),
        "output_schema": base["output_schema"],
        "risk_class": str(base["risk_class"]),
        "model_policy": base["model_policy"],
        "token_budget": int(base["token_budget"]),
        "cost_budget_inr": float(base["cost_budget_inr"]),
        "eval_corpus": str(base["eval_corpus"]),
        "release_threshold": float(base["release_threshold"]),
        "reviewer_requirements": list(base["reviewer_requirements"]),
        "failure_taxonomy": list(base["failure_taxonomy"]),
        "change_note": str(base["change_note"]),
        "created_at": str(created_at or utc_now()),
        "created_by": str(created_by or "owner"),
    }


def _profile_to_row(profile: dict[str, Any]) -> tuple[Any, ...]:
    return (
        profile["profile_id"],
        profile["profile_key"],
        profile["version"],
        profile["status"],
        profile["display_name"],
        profile["domain"],
        json.dumps(profile["subdomains"], ensure_ascii=False),
        json.dumps(profile["keywords"], ensure_ascii=False),
        profile["purpose"],
        profile["scope"],
        profile["scope_exclusions"],
        profile["system_instruction_version"],
        json.dumps(profile["languages"], ensure_ascii=False),
        json.dumps(profile["source_tier_priorities"], ensure_ascii=False),
        json.dumps(profile["source_exclusions"], ensure_ascii=False),
        profile["rights_conditions"],
        profile["temporal_filter"],
        profile["jurisdiction_filter"],
        json.dumps(profile["collections"], ensure_ascii=False),
        json.dumps(profile["tools"], ensure_ascii=False),
        json.dumps(profile["permissions"], ensure_ascii=False),
        json.dumps(profile["output_schema"], ensure_ascii=False, sort_keys=True),
        profile["risk_class"],
        json.dumps(profile["model_policy"], ensure_ascii=False, sort_keys=True),
        profile["token_budget"],
        profile["cost_budget_inr"],
        profile["eval_corpus"],
        profile["release_threshold"],
        json.dumps(profile["reviewer_requirements"], ensure_ascii=False),
        json.dumps(profile["failure_taxonomy"], ensure_ascii=False),
        profile["change_note"],
        profile["created_at"],
        profile["created_by"],
    )


def _hydrate_profile(row: Any) -> dict[str, Any]:
    data = dict(row)
    for column, key, default in (
        ("subdomains_json", "subdomains", []),
        ("keywords_json", "keywords", []),
        ("languages_json", "languages", []),
        ("source_tier_priorities_json", "source_tier_priorities", []),
        ("source_exclusions_json", "source_exclusions", []),
        ("collections_json", "collections", []),
        ("tools_json", "tools", []),
        ("permissions_json", "permissions", []),
        ("reviewer_requirements_json", "reviewer_requirements", []),
        ("failure_taxonomy_json", "failure_taxonomy", []),
    ):
        data[key] = _loads(data.pop(column, None), default)
    data["output_schema"] = _loads(data.pop("output_schema_json", None), {})
    data["model_policy"] = _loads(data.pop("model_policy_json", None), {})
    return data


# --------------------------------------------------------------------------- profiles


def seed_profiles(
    connection: sqlite3.Connection,
    *,
    now: str | None = None,
    actor: str = "owner",
) -> dict[str, Any]:
    """Seed the seven §5.3 domain profiles at version 1 where a key has no row yet."""
    stamp = now or utc_now()
    created: list[str] = []
    existing: list[str] = []
    for spec in DEFAULT_PROFILES:
        key = str(spec["profile_key"])
        row = connection.execute(
            "SELECT COUNT(*) FROM expert_profiles WHERE profile_key = ?", (key,)
        ).fetchone()
        if row is not None and int(row[0]) > 0:
            existing.append(key)
            continue
        profile = _profile_from_values(
            key, 1, {k: v for k, v in spec.items() if k != "profile_key"},
            status="active",
            change_note=str(spec.get("change_note") or "initial seed"),
            created_at=stamp,
            created_by=actor,
        )
        connection.execute(
            """
            INSERT INTO expert_profiles (
                profile_id, profile_key, version, status, display_name, domain,
                subdomains_json, keywords_json, purpose, scope, scope_exclusions,
                system_instruction_version, languages_json, source_tier_priorities_json,
                source_exclusions_json, rights_conditions, temporal_filter,
                jurisdiction_filter, collections_json, tools_json, permissions_json,
                output_schema_json, risk_class, model_policy_json, token_budget,
                cost_budget_inr, eval_corpus, release_threshold,
                reviewer_requirements_json, failure_taxonomy_json, change_note,
                created_at, created_by
            ) VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?, ?, ?
            )
            """,
            _profile_to_row(profile),
        )
        created.append(key)
    connection.commit()
    if created:
        audit_record(
            connection,
            "experts.profiles_seeded",
            actor=actor,
            entity_type="expert_profile",
            entity_id="registry",
            detail={"created": created, "existing": len(existing)},
        )
        if connection.in_transaction:
            connection.commit()
    return {"created": created, "existing": existing, "total": len(created) + len(existing)}


def get_profile(
    connection: sqlite3.Connection, profile_key: str, version: int | None = None
) -> dict[str, Any] | None:
    key = str(profile_key or "").strip()
    if not key:
        return None
    if version is None:
        row = connection.execute(
            "SELECT * FROM expert_profiles WHERE profile_key = ? AND status = 'active'"
            " ORDER BY version DESC LIMIT 1",
            (key,),
        ).fetchone()
        if row is None:
            row = connection.execute(
                "SELECT * FROM expert_profiles WHERE profile_key = ?"
                " ORDER BY version DESC LIMIT 1",
                (key,),
            ).fetchone()
    else:
        row = connection.execute(
            "SELECT * FROM expert_profiles WHERE profile_key = ? AND version = ?",
            (key, int(version)),
        ).fetchone()
    return _hydrate_profile(row) if row is not None else None


def list_profiles(
    connection: sqlite3.Connection, *, include_superseded: bool = False
) -> list[dict[str, Any]]:
    where = "" if include_superseded else "WHERE status = 'active'"
    rows = connection.execute(
        f"SELECT * FROM expert_profiles {where} ORDER BY profile_key, version"
    ).fetchall()
    return [_hydrate_profile(row) for row in rows]


def profile_history(connection: sqlite3.Connection, profile_key: str) -> list[dict[str, Any]]:
    rows = connection.execute(
        "SELECT * FROM expert_profiles WHERE profile_key = ? ORDER BY version",
        (str(profile_key or "").strip(),),
    ).fetchall()
    return [_hydrate_profile(row) for row in rows]


def save_profile_version(
    connection: sqlite3.Connection,
    profile_key: str,
    changes: dict[str, Any],
    *,
    actor: str = "owner",
    change_note: str = "",
    now: str | None = None,
) -> dict[str, Any]:
    """Store a new version of a profile; the prior active row becomes ``superseded``."""
    key = str(profile_key or "").strip()
    if not isinstance(changes, dict) or not changes:
        raise ExpertError("changes must be a non-empty object of profile fields")
    if "profile_key" in changes or "version" in changes or "profile_id" in changes:
        raise ExpertError("profile_key, version and profile_id cannot be changed")
    stamp = now or utc_now()
    current = get_profile(connection, key)
    if current is None:
        raise ExpertError(f"no expert profile {key!r}")
    # Carry forward the stored fields (output_schema/model_policy are dicts on the
    # hydrated row) and let the validator normalise everything being changed.
    values: dict[str, Any] = {
        name: current.get(name) for name in PROFILE_FIELDS if name in current
    }
    values.update(changes)
    if "system_instruction_version" in changes:
        values["system_instruction_version"] = changes["system_instruction_version"]
    elif "system_instruction_version" in current:
        values["system_instruction_version"] = current["system_instruction_version"]
    if "model_policy" not in changes:
        values["model_policy"] = current.get("model_policy") or {}
    if "output_schema" not in changes:
        values["output_schema"] = current.get("output_schema") or response_schema()
    new_version = int(current["version"]) + 1
    updated = _profile_from_values(
        key,
        new_version,
        values,
        status="active",
        change_note=change_note or str(changes.get("change_note") or f"version {new_version}"),
        created_at=stamp,
        created_by=actor,
    )
    connection.execute(
        "UPDATE expert_profiles SET status = 'superseded'"
        " WHERE profile_key = ? AND status = 'active'",
        (key,),
    )
    connection.execute(
        """
        INSERT INTO expert_profiles (
            profile_id, profile_key, version, status, display_name, domain,
            subdomains_json, keywords_json, purpose, scope, scope_exclusions,
            system_instruction_version, languages_json, source_tier_priorities_json,
            source_exclusions_json, rights_conditions, temporal_filter,
            jurisdiction_filter, collections_json, tools_json, permissions_json,
            output_schema_json, risk_class, model_policy_json, token_budget,
            cost_budget_inr, eval_corpus, release_threshold,
            reviewer_requirements_json, failure_taxonomy_json, change_note,
            created_at, created_by
        ) VALUES (
            ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?, ?, ?, ?
        )
        """,
        _profile_to_row(updated),
    )
    connection.commit()
    changed_fields = sorted(changes)
    audit_record(
        connection,
        "experts.profile_versioned",
        actor=actor,
        entity_type="expert_profile",
        entity_id=str(updated["profile_id"]),
        detail={
            "profile_key": key,
            "version": new_version,
            "previous_version": int(current["version"]),
            "changed_fields": changed_fields,
            "change_note": updated["change_note"],
        },
    )
    if connection.in_transaction:
        connection.commit()
    return updated


# --------------------------------------------------------------------------- selection


def _dossier_text(dossier: dict[str, Any]) -> str:
    parts: list[str] = []
    for key in ("title", "summary", "publisher", "pillar_slug", "notes"):
        parts.append(str(dossier.get(key) or ""))
    for key in ("legal_provisions", "case_references", "unresolved_questions", "contradictions"):
        values = dossier.get(key)
        if isinstance(values, (list, tuple)):
            parts.extend(str(item) for item in values)
    entities = dossier.get("entities")
    if isinstance(entities, (list, tuple)):
        for entity in entities:
            if isinstance(entity, dict):
                parts.append(str(entity.get("name") or ""))
            else:
                parts.append(str(entity))
    evidence = dossier.get("evidence")
    if isinstance(evidence, (list, tuple)):
        for item in evidence:
            if isinstance(item, dict):
                for key in ("statement", "quote", "text", "section_ref", "claim_key"):
                    parts.append(str(item.get(key) or ""))
    return " \n ".join(parts).lower()


def _keyword_hits(text: str, keywords: list[str]) -> list[str]:
    hits: list[str] = []
    for keyword in keywords:
        word = str(keyword or "").strip().lower()
        if not word:
            continue
        if word.isalnum():
            if re.search(rf"(?<![a-z0-9]){re.escape(word)}(?![a-z0-9])", text):
                hits.append(word)
        elif word in text:
            hits.append(word)
    return hits


def select_experts(
    dossier: dict[str, Any],
    profiles: list[dict[str, Any]] | None = None,
    *,
    max_experts: int = 3,
) -> list[dict[str, Any]]:
    """Pick the specialists whose keywords match the dossier; never all of them by default.

    Deterministic: ordered by (-relevance_score, profile_key). A profile with zero keyword
    matches is never selected, so a job never runs every expert.
    """
    text = _dossier_text(dossier or {})
    candidates = list(profiles or [])
    scored: list[dict[str, Any]] = []
    for profile in candidates:
        hits = _keyword_hits(text, list(profile.get("keywords") or []))
        if not hits:
            continue
        scored.append(
            {
                "profile_key": str(profile.get("profile_key") or ""),
                "display_name": str(profile.get("display_name") or ""),
                "domain": str(profile.get("domain") or ""),
                "relevance_score": len(hits),
                "matched_keywords": sorted(set(hits)),
                "risk_class": str(profile.get("risk_class") or "low"),
            }
        )
    scored.sort(key=lambda item: (-int(item["relevance_score"]), item["profile_key"]))
    limit = max(1, int(max_experts))
    return scored[:limit]


# --------------------------------------------------------------------------- §5.4 contract


def validate_envelope(envelope: Any) -> dict[str, Any]:
    """Validate a §5.4 job envelope. Free-form input or a missing field is refused."""
    if not isinstance(envelope, dict):
        raise ExpertError("a job envelope must be an object with the §5.4 fields")
    missing = [name for name in ENVELOPE_FIELDS if name not in envelope]
    if missing:
        raise ExpertError(f"job envelope is missing fields: {', '.join(missing)}")
    unknown = sorted(set(envelope) - set(ENVELOPE_FIELDS))
    if unknown:
        raise ExpertError(f"job envelope has unknown fields: {', '.join(unknown)}")
    if not str(envelope.get("job_id") or "").strip():
        raise ExpertError("job_id is required")
    if not str(envelope.get("task_type") or "").strip():
        raise ExpertError("task_type is required")
    if not str(envelope.get("objective") or "").strip():
        raise ExpertError("objective is required")
    if not isinstance(envelope.get("output_schema"), dict):
        raise ExpertError("output_schema must be an object")
    for name in (
        "input_document_ids",
        "evidence_refs",
        "allowed_tool_ids",
        "permission_classes",
    ):
        if not isinstance(envelope.get(name), (list, tuple)):
            raise ExpertError(f"{name} must be a list")
    for name in ("source_filters", "temporal_constraints", "jurisdiction_constraints", "model_policy", "correlation", "audit_metadata", "owner_context"):
        if not isinstance(envelope.get(name), dict):
            raise ExpertError(f"{name} must be an object")
    return dict(envelope)


def validate_agent_response(response: Any) -> dict[str, Any]:
    """Validate a §5.4 structured response. Free-form prose alone is not a valid response."""
    if isinstance(response, str):
        raise ExpertError(
            "free-form prose alone is not a valid inter-agent response; §5.4 requires the"
            " structured fields"
        )
    if not isinstance(response, dict):
        raise ExpertError("an agent response must be an object with the §5.4 fields")
    missing = [name for name in RESPONSE_FIELDS if name not in response]
    if missing:
        raise ExpertError(f"agent response is missing fields: {', '.join(missing)}")
    status = str(response.get("status") or "")
    if status not in REPORT_STATUSES:
        raise ExpertError(f"agent response status must be one of {', '.join(REPORT_STATUSES)}")
    if not isinstance(response.get("result"), dict):
        raise ExpertError("agent response result must be an object matching the schema")
    for name in ("evidence_refs", "assumptions", "limitations", "warnings", "unresolved_conflicts", "trace_ids"):
        if not isinstance(response.get(name), (list, tuple)):
            raise ExpertError(f"agent response {name} must be a list")
    if not isinstance(response.get("usage"), dict):
        raise ExpertError("agent response usage must be an object")
    if not isinstance(response.get("next_step"), str):
        raise ExpertError("agent response next_step must be a string")
    try:
        confidence = float(response.get("confidence"))
    except (TypeError, ValueError) as exc:
        raise ExpertError("agent response confidence must be a number") from exc
    if not 0.0 <= confidence <= 1.0:
        raise ExpertError("agent response confidence must be between 0 and 1")
    return dict(response)


def build_job_envelope(
    dossier: dict[str, Any],
    profile: dict[str, Any],
    *,
    dossier_id: str,
    input_digest: str,
    job_id: str,
    task_id: str,
    trace_id: str,
    parent_task_id: str = "",
    actor: str = "owner",
    now: str = "",
) -> dict[str, Any]:
    """The typed §5.4 envelope handed to one expert for one dossier."""
    evidence = [item for item in (dossier.get("evidence") or []) if isinstance(item, dict)]
    document_ids = sorted(
        {str(item.get("document_id") or item.get("evidence_id") or "") for item in evidence}
        - {""}
    )
    evidence_refs = sorted(
        {str(item.get("evidence_id") or "") for item in evidence} - {""}
    )
    domain = str(profile.get("domain") or "")
    title = str(dossier.get("title") or dossier.get("topic_id") or "untitled dossier")
    envelope = {
        "job_id": job_id,
        "task_id": task_id,
        "trace_id": trace_id,
        "parent_task_id": parent_task_id,
        "tenant_id": "lexbrief",
        "brand_id": "mohiths-brief",
        "owner_context": {"actor": actor, "audience": str(dossier.get("audience") or "")},
        "task_type": "expert.analysis",
        "objective": (
            f"Assess the dossier \"{title}\" from the {domain} perspective using only the"
            " evidence items supplied in the dossier."
        ),
        "input_document_ids": document_ids,
        "evidence_refs": evidence_refs,
        "source_filters": {
            "tier_priorities": list(profile.get("source_tier_priorities") or ["A", "B", "C"]),
            "collections": list(profile.get("collections") or []),
        },
        "temporal_constraints": {
            "rule": str(profile.get("temporal_filter") or "recorded dates only"),
            "requested_date": str(dossier.get("requested_date") or ""),
        },
        "jurisdiction_constraints": {
            "jurisdiction": str(profile.get("jurisdiction_filter") or ""),
            "dossier_jurisdiction": str(dossier.get("jurisdiction") or ""),
        },
        "output_schema": dict(profile.get("output_schema") or response_schema()),
        "completion_criteria": [
            "status is one of ok, abstained, insufficient_evidence, failed",
            "every finding cites at least one evidence_id from evidence_refs",
            "confidence is a number between 0 and 1",
        ],
        "allowed_tool_ids": list(profile.get("tools") or []),
        "permission_classes": list(profile.get("permissions") or []),
        "model_policy": dict(
            profile.get("model_policy") or {"mode": "deterministic", "model": "", "max_calls": 0}
        ),
        "token_ceiling": int(profile.get("token_budget") or 0),
        "cost_ceiling_inr": float(profile.get("cost_budget_inr") or 0.0),
        "deadline": "",
        "max_attempts": 1,
        "max_tool_calls": 0,
        "idempotency_key": f"{job_id}:{profile.get('profile_key')}:{profile.get('version')}:{input_digest[:16]}",
        "required_approval_state": "not_required_for_analysis",
        "correlation": {
            "dossier_id": dossier_id,
            "topic_id": str(dossier.get("topic_id") or ""),
            "profile_key": str(profile.get("profile_key") or ""),
            "profile_version": int(profile.get("version") or 0),
        },
        "audit_metadata": {"actor": actor, "created_at": now},
    }
    return envelope


# --------------------------------------------------------------------------- analysis


def _normalise_evidence(dossier: dict[str, Any]) -> list[dict[str, Any]]:
    raw = dossier.get("evidence")
    if not isinstance(raw, (list, tuple)):
        return []
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, entry in enumerate(raw):
        if not isinstance(entry, dict):
            continue
        evidence_id = str(
            entry.get("evidence_id") or entry.get("passage_id") or entry.get("document_id") or f"ev_{index + 1}"
        ).strip()
        if not evidence_id or evidence_id in seen:
            continue
        seen.add(evidence_id)
        quote = str(entry.get("quote") or entry.get("text") or "").strip()
        statement = str(entry.get("statement") or quote).strip()
        items.append(
            {
                "evidence_id": evidence_id,
                "quote": quote,
                "statement": statement,
                "claim_key": str(entry.get("claim_key") or "").strip(),
                "stance": _normalise_stance(entry.get("stance")) if entry.get("stance") else "",
                "stances": entry.get("stances") if isinstance(entry.get("stances"), dict) else {},
                "domains": [str(d) for d in (entry.get("domains") or [])]
                if isinstance(entry.get("domains"), (list, tuple))
                else [],
                "authority_tier": str(entry.get("authority_tier") or "").strip().upper(),
                "source_name": str(entry.get("source_name") or ""),
                "url": str(entry.get("url") or entry.get("canonical_url") or ""),
                "document_id": str(entry.get("document_id") or ""),
                "passage_id": str(entry.get("passage_id") or ""),
                "version_id": str(entry.get("version_id") or ""),
                "published_at": str(entry.get("published_at") or ""),
                "jurisdiction": str(entry.get("jurisdiction") or ""),
                "doc_type": str(entry.get("doc_type") or ""),
                "section_ref": str(entry.get("section_ref") or ""),
                "text_sha256": str(entry.get("text_sha256") or ""),
            }
        )
    return items


def _claim_key_for(item: dict[str, Any]) -> str:
    explicit = str(item.get("claim_key") or "").strip()
    if explicit:
        return explicit
    seed = str(item.get("statement") or item.get("quote") or item.get("evidence_id") or "")
    slug = re.sub(r"[^a-z0-9]+", "_", seed.lower()).strip("_")[:60]
    return slug or str(item.get("evidence_id") or "claim")


def _stance_for(item: dict[str, Any], profile_key: str) -> str:
    stances = item.get("stances")
    if isinstance(stances, dict) and profile_key in stances:
        return _normalise_stance(stances.get(profile_key))
    if item.get("stance"):
        return _normalise_stance(item.get("stance"))
    return "supports"


def _relevant(item: dict[str, Any], profile: dict[str, Any]) -> bool:
    key = str(profile.get("profile_key") or "")
    if key in (item.get("domains") or []):
        return True
    text = " ".join(
        str(item.get(field) or "")
        for field in ("statement", "quote", "section_ref", "doc_type")
    ).lower()
    return bool(_keyword_hits(text, list(profile.get("keywords") or [])))


def analyze_expert(
    dossier: dict[str, Any],
    profile: dict[str, Any],
    envelope: dict[str, Any],
) -> dict[str, Any]:
    """One expert's structured §5.4 response over the dossier evidence. Pure and deterministic."""
    evidence = _normalise_evidence(dossier)
    profile_key = str(profile.get("profile_key") or "")
    domain = str(profile.get("domain") or "")
    trace_id = str(envelope.get("trace_id") or "")
    dossier_gaps = [str(gap) for gap in (dossier.get("gaps") or []) if str(gap).strip()]

    base_limitations = [
        "rules-based analysis over recorded evidence (model_calls=0, network_calls=0)",
        "findings quote recorded evidence metadata and are not paraphrased by a model",
    ]
    if profile.get("scope_exclusions"):
        base_limitations.append(f"scope exclusion: {profile['scope_exclusions']}")

    if not evidence:
        response = {
            "status": "insufficient_evidence",
            "result": {
                "profile_key": profile_key,
                "profile_version": int(profile.get("version") or 0),
                "domain": domain,
                "findings": [],
                "evidence_count": 0,
            },
            "evidence_refs": [],
            "assumptions": [
                "the dossier's evidence list is the complete set of material available to this expert"
            ],
            "limitations": base_limitations
            + ["the dossier carries no evidence items; no finding can be grounded"]
            + [f"dossier gap: {gap}" for gap in dossier_gaps[:10]],
            "confidence": 0.0,
            "warnings": ["no evidence supplied"],
            "unresolved_conflicts": [],
            "usage": {
                "model_calls": 0,
                "tool_calls": 0,
                "tokens": 0,
                "cost_inr": 0.0,
                "model": str((envelope.get("model_policy") or {}).get("model") or ""),
            },
            "next_step": "Collect at least one evidence item for this dossier before relying on this expert.",
            "trace_ids": [trace_id] if trace_id else [],
        }
        return validate_agent_response(response)

    relevant = [item for item in evidence if _relevant(item, profile)]
    if not relevant:
        response = {
            "status": "abstained",
            "result": {
                "profile_key": profile_key,
                "profile_version": int(profile.get("version") or 0),
                "domain": domain,
                "findings": [],
                "evidence_count": len(evidence),
            },
            "evidence_refs": [],
            "assumptions": [
                "the dossier's evidence list is the complete set of material available to this expert"
            ],
            "limitations": base_limitations
            + [
                "no evidence item matched this expert's keywords or declared domains, so the"
                " expert abstained instead of asserting a view"
            ]
            + [f"dossier gap: {gap}" for gap in dossier_gaps[:10]],
            "confidence": 0.0,
            "warnings": ["no scope-relevant evidence"],
            "unresolved_conflicts": [],
            "usage": {
                "model_calls": 0,
                "tool_calls": 0,
                "tokens": 0,
                "cost_inr": 0.0,
                "model": str((envelope.get("model_policy") or {}).get("model") or ""),
            },
            "next_step": "Route to a specialist whose scope matches the evidence, or add scope-relevant evidence.",
            "trace_ids": [trace_id] if trace_id else [],
        }
        return validate_agent_response(response)

    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    tiers: list[str] = []
    for item in relevant:
        claim_key = _claim_key_for(item)
        stance = _stance_for(item, profile_key)
        tier = str(item.get("authority_tier") or "").upper()
        if tier:
            tiers.append(tier)
        statement = str(item.get("statement") or item.get("quote") or claim_key)[:280]
        confidence = _tier_confidence(tier)
        key = (claim_key, stance)
        existing = grouped.get(key)
        if existing is None:
            grouped[key] = {
                "claim_key": claim_key,
                "statement": statement,
                "stance": stance,
                "domain": domain,
                "profile_key": profile_key,
                "evidence_ids": [item["evidence_id"]],
                "best_tier": tier or "unrated",
                "confidence": confidence,
            }
        else:
            if item["evidence_id"] not in existing["evidence_ids"]:
                existing["evidence_ids"].append(item["evidence_id"])
            if _tier_rank(tier) < _tier_rank(existing["best_tier"]):
                existing["best_tier"] = tier or "unrated"
            existing["confidence"] = max(float(existing["confidence"]), confidence)

    findings = []
    for key in sorted(grouped):
        finding = grouped[key]
        finding["evidence_ids"] = sorted(finding["evidence_ids"])
        findings.append(finding)

    confidences = [float(finding["confidence"]) for finding in findings]
    confidence = round(sum(confidences) / len(confidences), 4) if confidences else 0.0
    evidence_refs = sorted({eid for finding in findings for eid in finding["evidence_ids"]})
    warnings: list[str] = []
    if any(tier not in ("A", "B") for tier in tiers):
        weak = sorted({tier or "unrated" for tier in tiers if tier not in ("A", "B")})
        warnings.append("evidence includes lower-authority tiers: " + ", ".join(weak))
    if dossier_gaps:
        warnings.append(f"dossier records {len(dossier_gaps)} gap(s)")
    if dossier.get("unresolved_questions"):
        warnings.append(
            f"dossier records {len(dossier.get('unresolved_questions') or [])} unresolved question(s)"
        )

    response = {
        "status": "ok",
        "result": {
            "profile_key": profile_key,
            "profile_version": int(profile.get("version") or 0),
            "domain": domain,
            "findings": findings,
            "evidence_count": len(relevant),
        },
        "evidence_refs": evidence_refs,
        "assumptions": [
            "the dossier's evidence list is the complete set of material available to this expert",
            "an evidence item with no declared stance is read as supporting its recorded claim",
        ],
        "limitations": base_limitations
        + [f"dossier gap: {gap}" for gap in dossier_gaps[:10]],
        "confidence": confidence,
        "warnings": warnings,
        "unresolved_conflicts": [],
        "usage": {
            "model_calls": 0,
            "tool_calls": 0,
            "tokens": 0,
            "cost_inr": 0.0,
            "model": str((envelope.get("model_policy") or {}).get("model") or ""),
        },
        "next_step": "EIC may synthesise the editorial brief from this report.",
        "trace_ids": [trace_id] if trace_id else [],
    }
    return validate_agent_response(response)


# --------------------------------------------------------------------------- conflicts


def detect_conflicts(
    reports: list[dict[str, Any]],
    *,
    dossier_id: str,
    topic_id: str = "",
) -> list[dict[str, Any]]:
    """Find claims where one expert's finding supports and another's opposes."""
    by_claim: dict[str, list[dict[str, Any]]] = {}
    for report in reports:
        response = report.get("response") if isinstance(report.get("response"), dict) else report
        result = response.get("result") if isinstance(response.get("result"), dict) else {}
        profile_key = str(
            result.get("profile_key") or report.get("profile_key") or ""
        )
        expert = str(report.get("expert") or result.get("domain") or profile_key)
        for finding in result.get("findings") or []:
            if not isinstance(finding, dict):
                continue
            claim_key = str(finding.get("claim_key") or "").strip()
            stance = str(finding.get("stance") or "neutral")
            if not claim_key or stance not in ("supports", "opposes"):
                continue
            by_claim.setdefault(claim_key, []).append(
                {
                    "profile_key": profile_key,
                    "expert": expert,
                    "stance": stance,
                    "statement": str(finding.get("statement") or ""),
                    "evidence_ids": list(finding.get("evidence_ids") or []),
                    "confidence": float(finding.get("confidence") or 0.0),
                    "tier": str(finding.get("best_tier") or "unrated"),
                }
            )

    conflicts: list[dict[str, Any]] = []
    for claim_key in sorted(by_claim):
        positions = by_claim[claim_key]
        supporting = [p for p in positions if p["stance"] == "supports"]
        opposing = [p for p in positions if p["stance"] == "opposes"]
        if not supporting or not opposing:
            continue
        best_support = min((_tier_rank(p["tier"]) for p in supporting))
        best_oppose = min((_tier_rank(p["tier"]) for p in opposing))
        best = min(best_support, best_oppose)
        severity = "high" if best == 0 else "medium" if best == 1 else "low"
        ordered = sorted(
            positions, key=lambda p: (p["stance"], p["profile_key"], p["expert"])
        )
        supporters = sorted({p["profile_key"] for p in supporting})
        opposers = sorted({p["profile_key"] for p in opposing})
        conflicts.append(
            {
                "conflict_id": deterministic_id("xcf", dossier_id, claim_key),
                "dossier_id": dossier_id,
                "topic_id": topic_id,
                "claim_key": claim_key,
                "statement": (
                    f"Experts disagree on {claim_key}: supported by {', '.join(supporters)};"
                    f" opposed by {', '.join(opposers)}."
                ),
                "positions": ordered,
                "severity": severity,
                "status": "open",
                "requires_more_evidence": 0,
                "resolution": "",
                "resolved_by": "",
            }
        )
    return conflicts


def reconcile_conflicts(conflicts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Resolve by strict authority precedence, else leave ``unresolved`` needing evidence."""
    reconciled: list[dict[str, Any]] = []
    for conflict in conflicts:
        positions = list(conflict.get("positions") or [])
        supporting = [p for p in positions if str(p.get("stance")) == "supports"]
        opposing = [p for p in positions if str(p.get("stance")) == "opposes"]
        item = dict(conflict)
        if supporting and opposing:
            support_rank = min(_tier_rank(p.get("tier")) for p in supporting)
            oppose_rank = min(_tier_rank(p.get("tier")) for p in opposing)
            if support_rank != oppose_rank:
                winner = "supports" if support_rank < oppose_rank else "opposes"
                win_rank, lose_rank = (
                    (support_rank, oppose_rank) if winner == "supports" else (oppose_rank, support_rank)
                )
                win_tier = ("A", "B", "C").__getitem__(win_rank) if win_rank < 3 else "unrated"
                lose_tier = ("A", "B", "C").__getitem__(lose_rank) if lose_rank < 3 else "unrated"
                item["status"] = "resolved"
                item["requires_more_evidence"] = 0
                item["resolution"] = (
                    f"Resolved by authority precedence: the '{winner}' position rests on Tier"
                    f" {win_tier} evidence, strictly above the opposing Tier {lose_tier} evidence."
                )
                item["resolved_by"] = "rule:authority_precedence"
            else:
                item["status"] = "unresolved"
                item["requires_more_evidence"] = 1
                item["resolution"] = ""
                item["resolved_by"] = ""
        else:
            item["status"] = "unresolved"
            item["requires_more_evidence"] = 1
            item["resolution"] = ""
            item["resolved_by"] = ""
        reconciled.append(item)
    return reconciled


# --------------------------------------------------------------------------- orchestration


def _dossier_id_for(dossier: dict[str, Any]) -> str:
    explicit = str(dossier.get("dossier_id") or dossier.get("topic_id") or "").strip()
    if explicit:
        return explicit
    title = str(dossier.get("title") or "").strip()
    url = str(dossier.get("url") or "").strip()
    if title or url:
        return deterministic_id("dsr", "dossier", title, url)
    raise ExpertError("dossier needs a topic_id, dossier_id, title or url")


def _digest_material(dossier: dict[str, Any], profile_key: str, profile_version: int) -> dict[str, Any]:
    evidence = _normalise_evidence(dossier)
    evidence_sorted = sorted(evidence, key=lambda item: item["evidence_id"])
    return {
        "profile_key": profile_key,
        "profile_version": profile_version,
        "topic_id": str(dossier.get("topic_id") or ""),
        "title": str(dossier.get("title") or ""),
        "summary": str(dossier.get("summary") or ""),
        "evidence": evidence_sorted,
    }


def run_expert_analysis(
    connection: sqlite3.Connection,
    dossier: dict[str, Any],
    *,
    selected: list[str] | None = None,
    now: str | None = None,
    actor: str = "owner",
    parallel: bool = True,
    max_workers: int | None = None,
) -> dict[str, Any]:
    """Run the selected specialists over one dossier in parallel and store structured reports.

    Deterministic and offline. Reports are persisted under deterministic ids, so a re-run
    over the same dossier and profile version updates nothing and creates no duplicate.
    """
    if not isinstance(dossier, dict):
        raise ExpertError("dossier must be an object")
    dossier_id = _dossier_id_for(dossier)
    topic_id = str(dossier.get("topic_id") or "")
    stamp = now or utc_now()
    seed_profiles(connection, now=stamp, actor=actor)

    profiles = list_profiles(connection)
    by_key = {str(p["profile_key"]): p for p in profiles}
    if selected is not None:
        keys: list[str] = []
        for raw in selected:
            key = str(raw or "").strip()
            if not key:
                continue
            if key not in by_key:
                raise ExpertError(f"no active expert profile {key!r}")
            if key not in keys:
                keys.append(key)
        chosen = [by_key[key] for key in keys]
    else:
        picks = select_experts(dossier, profiles)
        chosen = [by_key[str(pick["profile_key"])] for pick in picks if pick["profile_key"] in by_key]

    if not chosen:
        audit_record(
            connection,
            "experts.analysis.completed",
            actor=actor,
            entity_type="dossier",
            entity_id=dossier_id,
            detail={"reports": 0, "conflicts": 0, "unresolved": 0, "selected": [], "model_calls": 0},
        )
        if connection.in_transaction:
            connection.commit()
        return {
            "dossier_id": dossier_id,
            "topic_id": topic_id,
            "selected": [],
            "reports": [],
            "conflicts": [],
            "execution": {"mode": "skipped", "workers": 0, "expert_count": 0},
            "model_calls": 0,
            "network_calls": 0,
        }

    prepared: list[dict[str, Any]] = []
    for profile in chosen:
        key = str(profile["profile_key"])
        version = int(profile.get("version") or 0)
        material = _digest_material(dossier, key, version)
        digest = _digest(material)
        job_id = deterministic_id("job", "experts", dossier_id, digest)
        task_id = deterministic_id("tsk", job_id, key, version)
        trace_id = deterministic_id("trc", task_id)
        envelope = build_job_envelope(
            dossier,
            profile,
            dossier_id=dossier_id,
            input_digest=digest,
            job_id=job_id,
            task_id=task_id,
            trace_id=trace_id,
            actor=actor,
            now=stamp,
        )
        validate_envelope(envelope)
        report_id = deterministic_id("xrpt", dossier_id, key, version, digest)
        prepared.append(
            {
                "profile": profile,
                "profile_key": key,
                "profile_version": version,
                "envelope": envelope,
                "digest": digest,
                "report_id": report_id,
            }
        )

    count = len(prepared)
    workers = 1
    if parallel and count > 1:
        workers = max(2, int(max_workers)) if max_workers else min(count, 4)
        workers = min(workers, count)
    mode = "parallel" if workers > 1 else "sequential"

    def _run(task: dict[str, Any]) -> dict[str, Any]:
        return analyze_expert(dossier, task["profile"], task["envelope"])

    if workers > 1:
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="expert") as pool:
            responses = list(pool.map(_run, prepared))
    else:
        responses = [_run(task) for task in prepared]

    built: list[dict[str, Any]] = []
    for task, response in zip(prepared, responses):
        profile = task["profile"]
        built.append(
            {
                "report_id": task["report_id"],
                "dossier_id": dossier_id,
                "topic_id": topic_id,
                "profile_key": task["profile_key"],
                "profile_version": task["profile_version"],
                "expert": str(profile.get("display_name") or task["profile_key"]),
                "domain": str(profile.get("domain") or ""),
                "status": response["status"],
                "objective": str(task["envelope"]["objective"]),
                "findings": list(response["result"].get("findings") or []),
                "evidence_refs": list(response["evidence_refs"]),
                "assumptions": list(response["assumptions"]),
                "limitations": list(response["limitations"]),
                "confidence": float(response["confidence"]),
                "warnings": list(response["warnings"]),
                "unresolved_conflicts": list(response["unresolved_conflicts"]),
                "usage": dict(response["usage"]),
                "next_step": str(response["next_step"]),
                "trace_ids": list(response["trace_ids"]),
                "response": response,
                "envelope": task["envelope"],
                "input_digest": task["digest"],
                "created_at": stamp,
                "created_by": actor,
            }
        )

    conflicts = reconcile_conflicts(
        detect_conflicts(built, dossier_id=dossier_id, topic_id=topic_id)
    )
    unresolved_by_profile: dict[str, list[str]] = {}
    for conflict in conflicts:
        if conflict["status"] != "unresolved":
            continue
        for position in conflict["positions"]:
            unresolved_by_profile.setdefault(str(position["profile_key"]), [])
            if conflict["conflict_id"] not in unresolved_by_profile[str(position["profile_key"])]:
                unresolved_by_profile[str(position["profile_key"])].append(conflict["conflict_id"])
    for report in built:
        ids = sorted(unresolved_by_profile.get(report["profile_key"], []))
        report["unresolved_conflicts"] = ids
        report["response"]["unresolved_conflicts"] = ids

    created_reports = 0
    reused_reports = 0
    for report in built:
        existing = connection.execute(
            "SELECT report_id FROM expert_reports WHERE report_id = ?", (report["report_id"],)
        ).fetchone()
        payload = {
            "envelope": report["envelope"],
            "response": report["response"],
        }
        values = (
            report["report_id"],
            report["dossier_id"],
            report["topic_id"],
            report["profile_key"],
            report["profile_version"],
            report["expert"],
            report["domain"],
            report["status"],
            report["objective"],
            json.dumps(report["findings"], ensure_ascii=False, sort_keys=True),
            json.dumps(report["evidence_refs"], ensure_ascii=False),
            json.dumps(report["assumptions"], ensure_ascii=False),
            json.dumps(report["limitations"], ensure_ascii=False),
            report["confidence"],
            json.dumps(report["warnings"], ensure_ascii=False),
            json.dumps(report["unresolved_conflicts"], ensure_ascii=False),
            json.dumps(report["usage"], ensure_ascii=False, sort_keys=True),
            report["next_step"],
            json.dumps(report["trace_ids"], ensure_ascii=False),
            json.dumps(payload, ensure_ascii=False, sort_keys=True),
            report["input_digest"],
            report["created_at"],
            report["created_by"],
        )
        if existing is not None:
            reused_reports += 1
            continue
        created_reports += 1
        connection.execute(
            """
            INSERT INTO expert_reports (
                report_id, dossier_id, topic_id, profile_key, profile_version, expert,
                domain, status, objective, findings_json, evidence_refs_json,
                assumptions_json, limitations_json, confidence, warnings_json,
                unresolved_conflicts_json, usage_json, next_step, trace_ids_json,
                report_json, input_digest, created_at, created_by
            ) VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
            """,
            values,
        )

    created_conflicts = 0
    for conflict in conflicts:
        existing = connection.execute(
            "SELECT conflict_id, status FROM expert_conflicts WHERE conflict_id = ?",
            (conflict["conflict_id"],),
        ).fetchone()
        if existing is None:
            created_conflicts += 1
            connection.execute(
                """
                INSERT INTO expert_conflicts (
                    conflict_id, dossier_id, topic_id, claim_key, statement,
                    positions_json, severity, status, requires_more_evidence,
                    resolution, resolved_by, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    conflict["conflict_id"],
                    conflict["dossier_id"],
                    conflict["topic_id"],
                    conflict["claim_key"],
                    conflict["statement"],
                    json.dumps(conflict["positions"], ensure_ascii=False, sort_keys=True),
                    conflict["severity"],
                    conflict["status"],
                    int(conflict["requires_more_evidence"]),
                    conflict["resolution"],
                    conflict["resolved_by"],
                    stamp,
                    stamp,
                ),
            )
        elif str(existing["status"] or "") == "open":
            connection.execute(
                """
                UPDATE expert_conflicts SET
                    positions_json = ?, severity = ?, status = ?,
                    requires_more_evidence = ?, resolution = ?, resolved_by = ?,
                    updated_at = ?
                WHERE conflict_id = ?
                """,
                (
                    json.dumps(conflict["positions"], ensure_ascii=False, sort_keys=True),
                    conflict["severity"],
                    conflict["status"],
                    int(conflict["requires_more_evidence"]),
                    conflict["resolution"],
                    conflict["resolved_by"],
                    stamp,
                    conflict["conflict_id"],
                ),
            )
    connection.commit()

    ordered_reports = sorted(built, key=lambda r: r["profile_key"])
    unresolved_count = sum(1 for c in conflicts if c["status"] == "unresolved")
    audit_record(
        connection,
        "experts.analysis.completed",
        actor=actor,
        entity_type="dossier",
        entity_id=dossier_id,
        detail={
            "reports": len(ordered_reports),
            "reports_created": created_reports,
            "reports_reused": reused_reports,
            "conflicts": len(conflicts),
            "conflicts_created": created_conflicts,
            "unresolved": unresolved_count,
            "selected": [str(p["profile_key"]) for p in chosen],
            "mode": mode,
            "workers": workers,
            "model_calls": 0,
        },
    )
    if connection.in_transaction:
        connection.commit()
    return {
        "dossier_id": dossier_id,
        "topic_id": topic_id,
        "selected": [str(p["profile_key"]) for p in chosen],
        "reports": ordered_reports,
        "conflicts": conflicts,
        "execution": {
            "mode": mode,
            "workers": workers,
            "expert_count": count,
            "created_reports": created_reports,
            "reused_reports": reused_reports,
            "created_conflicts": created_conflicts,
        },
        "unresolved_conflicts": [c["conflict_id"] for c in conflicts if c["status"] == "unresolved"],
        "model_calls": 0,
        "network_calls": 0,
    }


# --------------------------------------------------------------------------- reading


def _hydrate_report(row: Any) -> dict[str, Any]:
    data = dict(row)
    for column, key, default in (
        ("findings_json", "findings", []),
        ("evidence_refs_json", "evidence_refs", []),
        ("assumptions_json", "assumptions", []),
        ("limitations_json", "limitations", []),
        ("warnings_json", "warnings", []),
        ("unresolved_conflicts_json", "unresolved_conflicts", []),
        ("usage_json", "usage", {}),
        ("trace_ids_json", "trace_ids", []),
    ):
        data[key] = _loads(data.pop(column, None), default)
    payload = _loads(data.pop("report_json", None), {})
    data["response"] = payload.get("response") if isinstance(payload.get("response"), dict) else {}
    data["envelope"] = payload.get("envelope") if isinstance(payload.get("envelope"), dict) else {}
    return data


def get_report(connection: sqlite3.Connection, report_id: str) -> dict[str, Any] | None:
    row = connection.execute(
        "SELECT * FROM expert_reports WHERE report_id = ?", (str(report_id or ""),)
    ).fetchone()
    return _hydrate_report(row) if row is not None else None


def list_reports(
    connection: sqlite3.Connection, dossier_id: str = "", *, profile_key: str = ""
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if dossier_id:
        clauses.append("dossier_id = ?")
        params.append(dossier_id)
    if profile_key:
        clauses.append("profile_key = ?")
        params.append(profile_key)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = connection.execute(
        f"SELECT * FROM expert_reports {where} ORDER BY dossier_id, profile_key, report_id",
        params,
    ).fetchall()
    return [_hydrate_report(row) for row in rows]


def _hydrate_conflict(row: Any) -> dict[str, Any]:
    data = dict(row)
    data["positions"] = _loads(data.pop("positions_json", None), [])
    data["requires_more_evidence"] = bool(data.get("requires_more_evidence"))
    return data


def get_conflict(connection: sqlite3.Connection, conflict_id: str) -> dict[str, Any] | None:
    row = connection.execute(
        "SELECT * FROM expert_conflicts WHERE conflict_id = ?", (str(conflict_id or ""),)
    ).fetchone()
    return _hydrate_conflict(row) if row is not None else None


def list_conflicts(
    connection: sqlite3.Connection, dossier_id: str = "", *, status: str = ""
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if dossier_id:
        clauses.append("dossier_id = ?")
        params.append(dossier_id)
    if status:
        clauses.append("status = ?")
        params.append(status)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = connection.execute(
        f"SELECT * FROM expert_conflicts {where} ORDER BY dossier_id, claim_key, conflict_id",
        params,
    ).fetchall()
    return [_hydrate_conflict(row) for row in rows]


# --------------------------------------------------------------------------- retrieval bridge


def dossier_from_retrieval(
    connection: sqlite3.Connection,
    query: str,
    *,
    requested_date: str | None = None,
    jurisdiction: str | None = None,
    min_tier: str | None = None,
    stream: str | None = None,
    doc_type: str | None = None,
    source_id: str | None = None,
    allowed_sources: list[str] | None = None,
    k: int = 8,
    now: str | None = None,
) -> dict[str, Any]:
    """Build a dossier-shaped dict whose evidence items are R3 retrieval passages."""
    from lexbrief import retrieval

    context = retrieval.build_context(
        connection,
        query,
        requested_date=requested_date,
        jurisdiction=jurisdiction,
        min_tier=min_tier,
        stream=stream,
        doc_type=doc_type,
        source_id=source_id,
        allowed_sources=allowed_sources,
        k=k,
        now=now,
    )
    evidence: list[dict[str, Any]] = []
    for result in context.get("results") or []:
        if not isinstance(result, dict):
            continue
        evidence.append(
            {
                "evidence_id": str(result.get("passage_id") or ""),
                "quote": str(result.get("text") or ""),
                "statement": str(result.get("text") or "")[:280],
                "document_id": str(result.get("document_id") or ""),
                "passage_id": str(result.get("passage_id") or ""),
                "version_id": str(result.get("version_id") or ""),
                "source_id": str(result.get("source_id") or ""),
                "source_name": str(result.get("source_name") or ""),
                "authority_tier": str(result.get("authority_tier") or ""),
                "published_at": str(result.get("published_at") or ""),
                "jurisdiction": str(result.get("jurisdiction") or ""),
                "stream": str(result.get("stream") or ""),
                "doc_type": str(result.get("doc_type") or ""),
                "section_ref": str(result.get("section_ref") or ""),
                "text_sha256": str(result.get("text_sha256") or ""),
                "url": str(result.get("canonical_url") or result.get("retrieval_url") or ""),
                "citation": result.get("citation") if isinstance(result.get("citation"), dict) else {},
            }
        )
    trace_id = str(context.get("trace_id") or "")
    return {
        "dossier_id": deterministic_id("dsr", "retrieval", trace_id or query),
        "topic_id": "",
        "title": str(context.get("query") or query),
        "summary": "",
        "pillar_slug": "",
        "evidence": evidence,
        "retrieval_trace_id": trace_id,
        "filters": context.get("filters") or {},
        "answer_policy": context.get("answer_policy") or {},
        "gaps": [] if evidence else ["retrieval returned no passage to analyse"],
    }


# --------------------------------------------------------------------------- CLI


def _cli(argv: list[str] | None = None) -> int:
    import argparse

    from lexbrief.config import Settings
    from lexbrief.storage.repo import connect

    parser = argparse.ArgumentParser(prog="python -m lexbrief.experts")
    sub = parser.add_subparsers(dest="command", required=True)
    seed = sub.add_parser("seed", help="seed the seven §5.3 domain profiles")
    seed.add_argument("--json", action="store_true")
    listing = sub.add_parser("list", help="list active profiles")
    listing.add_argument("--json", action="store_true")
    listing.add_argument("--all", action="store_true", help="include superseded versions")
    history = sub.add_parser("history", help="versions of one profile")
    history.add_argument("profile_key")
    history.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    settings = Settings.from_env()
    connection = connect(settings.database_file)
    try:
        if args.command == "seed":
            out: Any = seed_profiles(connection)
        elif args.command == "list":
            out = list_profiles(connection, include_superseded=bool(args.all))
        else:
            out = profile_history(connection, args.profile_key)
    finally:
        connection.close()
    if getattr(args, "json", False):
        print(json.dumps(out, ensure_ascii=False, sort_keys=True))
    elif isinstance(out, dict):
        print(f"profiles: created {len(out.get('created') or [])}, existing {len(out.get('existing') or [])}")
    else:
        for profile in out:
            print(f"{profile['profile_key']} v{profile['version']} [{profile['status']}] — {profile['domain']}")
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry
    raise SystemExit(_cli())
