"""Editorial ideation: at least three distinct angles per topic, twelve required fields each.

Every angle is an :class:`IdeaDraft` validated by Pydantic — an angle missing any of the
twelve fields (working title, central question, audience, thesis, why now, narrative
structure, counterarguments, evidence required, platforms, formats, differentiation, risk
rating) is refused, not stored. Generation here is deterministic and offline: it builds
angles from the topic's own title, summary, entities and pillar, with no model call, so it
is fast and cannot invent facts. An angle only proposes what to look for; facts still
have to survive the evidence ledger.

Selecting an idea creates a campaign at DISCOVERED via :mod:`lexbrief.studio.campaigns`.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from lexbrief.storage.migrations import deterministic_id
from lexbrief.studio import audit, campaigns
from lexbrief.studio.untrusted import sanitize_for_extraction
from lexbrief.sysinfo import utc_now

__all__ = [
    "IdeaDraft",
    "IdeationError",
    "REQUIRED_FIELDS",
    "generate_angles",
    "save_ideas",
    "list_ideas",
    "get_idea",
    "select_idea",
]


class IdeationError(ValueError):
    """An idea failed the twelve-field contract; carries field locations only."""

    def __init__(self, message: str, *, errors: list[dict[str, Any]] | None = None):
        super().__init__(message)
        self.errors = list(errors or [])


REQUIRED_FIELDS: tuple[str, ...] = (
    "working_title",
    "central_question",
    "audience",
    "thesis",
    "why_now",
    "narrative_structure",
    "counterarguments",
    "evidence_required",
    "platforms",
    "formats",
    "differentiation",
    "risk_rating",
)


class IdeaDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    working_title: str = Field(min_length=3, max_length=160)
    central_question: str = Field(min_length=8, max_length=300)
    audience: str = Field(min_length=3, max_length=200)
    thesis: str = Field(min_length=10, max_length=600)
    why_now: str = Field(min_length=10, max_length=600)
    narrative_structure: list[str] = Field(min_length=3, max_length=10)
    counterarguments: list[str] = Field(min_length=2, max_length=8)
    evidence_required: list[str] = Field(min_length=1, max_length=12)
    platforms: list[str] = Field(min_length=1, max_length=10)
    formats: list[str] = Field(min_length=1, max_length=10)
    differentiation: str = Field(min_length=10, max_length=600)
    risk_rating: Literal["unrated", "low", "medium", "high"]

    @field_validator("narrative_structure", "counterarguments", "evidence_required", "platforms", "formats")
    @classmethod
    def _clean_list(cls, value: list[str], info: Any) -> list[str]:
        cleaned: list[str] = []
        for item in value:
            text = str(item or "").strip()
            if not text:
                raise ValueError(f"{info.field_name} cannot contain empty entries")
            if len(text) > 300:
                raise ValueError(f"{info.field_name} entries are limited to 300 characters")
            cleaned.append(text)
        return cleaned

    @model_validator(mode="after")
    def _slugs(self) -> "IdeaDraft":
        for field in ("platforms", "formats"):
            values = getattr(self, field)
            normalised = [item.lower().replace(" ", "_") for item in values]
            if any(len(item) > 40 for item in normalised):
                raise ValueError(f"{field} entries are limited to 40 characters")
            setattr(self, field, normalised)
        return self


def _topic_text(value: Any) -> str:
    """External topic text is untrusted: strip instruction-like sentences before reuse."""
    return str(sanitize_for_extraction(str(value or ""))["text"]).strip()


def _idea_dict(row: Any) -> dict[str, Any]:
    def _list(raw: Any) -> list[Any]:
        try:
            value = json.loads(raw or "[]")
        except ValueError:
            return []
        return value if isinstance(value, list) else []

    return {
        "idea_id": str(row["idea_id"]),
        "topic_id": str(row["topic_id"] or ""),
        "working_title": str(row["working_title"] or ""),
        "central_question": str(row["central_question"] or ""),
        "audience": str(row["audience"] or ""),
        "thesis": str(row["thesis"] or ""),
        "why_now": str(row["why_now"] or ""),
        "narrative_structure": _list(row["narrative_structure_json"]),
        "counterarguments": _list(row["counterarguments_json"]),
        "evidence_required": _list(row["evidence_required_json"]),
        "platforms": _list(row["platforms_json"]),
        "formats": _list(row["formats_json"]),
        "differentiation": str(row["differentiation"] or ""),
        "risk_rating": str(row["risk_rating"] or "unrated"),
        "next_action": str(row["next_action"] or ""),
        "status": str(row["status"] or "proposed"),
        "created_at": str(row["created_at"] or ""),
        "updated_at": str(row["updated_at"] or ""),
    }


def _evidence_items(topic: dict[str, Any]) -> list[str]:
    entities = topic.get("entities") or []
    names = [str(entity.get("name") or "") for entity in entities if isinstance(entity, dict)]
    statutes = [
        str(entity.get("name"))
        for entity in entities
        if isinstance(entity, dict) and entity.get("entity_type") == "statute"
    ]
    cases = [
        str(entity.get("name"))
        for entity in entities
        if isinstance(entity, dict) and entity.get("entity_type") == "case"
    ]
    items: list[str] = []
    if statutes:
        items.append("Primary text of: " + "; ".join(statutes[:3]))
    if cases:
        items.append("Case record or judgment: " + "; ".join(cases[:2]))
    if names:
        items.append("At least one named-source confirmation of: " + "; ".join(names[:4]))
    items.append("Direct source article(s) stored for this topic")
    return items[:12]


def generate_angles(
    topic: dict[str, Any],
    *,
    count: int = 3,
    today: str | None = None,
    risk_rating: str | None = None,
) -> list[dict[str, Any]]:
    """Deterministic, offline angles for one topic; at least three, each fully validated.

    ``topic`` is a decoded topic dict (as returned by :func:`research.get_topic`).
    Returns validated dicts ready for :func:`save_ideas`.
    """
    count = int(count or 3)
    if count < 3:
        raise IdeationError("at least three angles are required per topic")
    count = min(count, 5)
    raw_title = _topic_text(topic.get("title")) or "this development"
    summary = _topic_text(topic.get("summary"))
    publisher = _topic_text(topic.get("publisher")) or "the source"
    pillar = str(topic.get("pillar_slug") or "general")
    published = str(topic.get("published_at") or "")
    day = str(today or published[:10] or "today")
    entities = topic.get("entities") or []
    names = [str(e.get("name")) for e in entities if isinstance(e, dict) and e.get("name")]
    score = topic.get("score") if isinstance(topic.get("score"), dict) else {}
    rating = str(risk_rating or score.get("editorial_risk") or "unrated")
    if rating not in ("unrated", "low", "medium", "high"):
        rating = "unrated"
    short = raw_title if len(raw_title) <= 90 else raw_title[:87].rstrip() + "..."
    evidence = _evidence_items(topic)
    context_line = (
        f"Summary on record: {summary[:220]}" if summary else "No summary has been recorded yet."
    )
    platforms = ["website", "linkedin", "x"]
    formats = ["article", "linkedin_post", "x_thread"]

    builders: list[dict[str, Any]] = [
        {
            "working_title": f"Explained: {short}",
            "central_question": "What exactly changed, who does it bind, and from when does it apply?",
            "audience": "Professionals who need the substance of the change without the jargon",
            "thesis": f"The core of {short} can be stated plainly, and its scope and start date matter more than the headline.",
            "why_now": f"Freshly documented on {day} by {publisher}; the first reading shapes how readers understand it.",
            "narrative_structure": [
                "Open with the single most concrete change",
                "Walk through what the primary document or announcement actually says",
                "Explain who is affected and from what date",
                "Close with what is still unknown",
            ],
            "counterarguments": [
                "The announcement may overstate what is final; check the primary text.",
                "Secondary reports may differ on dates or scope; compare against the stored source.",
            ],
            "evidence_required": evidence,
            "platforms": platforms,
            "formats": formats,
            "differentiation": f"Research-led explainer grounded in the stored {publisher} material rather than reaction.",
        },
        {
            "working_title": f"Who gains and who bears the cost: {short}",
            "central_question": "Which groups, sectors or institutions are better off and which carry new obligations?",
            "audience": "Decision-makers tracking the business and policy consequences",
            "thesis": f"The distributional effect of {short} is the real story: obligations and benefits fall unevenly across the actors named.",
            "why_now": f"Published on {day}; the affected parties are responding now and the picture is still forming.",
            "narrative_structure": [
                "Name the actors on each side with specifics from the stored source",
                "Set out what each gains or must now do",
                "Weigh the stronger and weaker claims",
                "State which impacts are confirmed and which are projections",
            ],
            "counterarguments": [
                "Impact claims from interested parties are not evidence of impact.",
                "A short-term cost may be offset by benefits not yet visible in the record.",
            ],
            "evidence_required": evidence
            + ["Evidence for each claimed beneficiary or obligated party, not just quotes"],
            "platforms": platforms,
            "formats": formats,
            "differentiation": "Maps winners and losers only where the stored source names them, with no speculative scorecard.",
        },
        {
            "working_title": f"The compliance checklist for {short}",
            "central_question": "What would a reader have to verify, document or change to be ready?",
            "audience": "Compliance, legal and operations teams who act on the change",
            "thesis": f"{short} becomes useful only when turned into concrete checks tied to the actual text and dates.",
            "why_now": f"Seen on {day}; readers deciding what to do next need the actionable version promptly.",
            "narrative_structure": [
                "List the obligations or changes directly stated in the source",
                "Separate what is already in force from what is proposed",
                "Give the checks a reader can run against their own situation",
                "Flag where qualified professional advice is needed",
            ],
            "counterarguments": [
                "A checklist can imply certainty the text does not give; keep 'proposed' clearly separate.",
                "Jurisdiction or scope may be narrower than the headline suggests.",
            ],
            "evidence_required": evidence + ["Exact effective dates or state plainly that none are recorded"],
            "platforms": platforms,
            "formats": formats,
            "differentiation": "Actionable without pretending to be legal advice; every checklist item points back to the stored source.",
        },
        {
            "working_title": f"They said it would be simple: testing the claims in {short}",
            "central_question": "Which assertions behind the headline stand up to the stored source, and which do not?",
            "audience": "Readers who want the claim checked rather than repeated",
            "thesis": f"Separating confirmed facts from assertions about {short} shows what the record actually supports.",
            "why_now": f"Dated {day}; claims are circulating faster than the underlying text has been read.",
            "narrative_structure": [
                "Quote the strongest claim and its source",
                "Check it against the stored primary material",
                "Show where the record is silent or conflicting",
                "State the verdict with its limits",
            ],
            "counterarguments": [
                "Absence from the stored source is not proof the claim is false.",
                "A fact-check framing can smuggle in a verdict stronger than the evidence.",
            ],
            "evidence_required": evidence + ["The exact wording of each claim being tested"],
            "platforms": platforms,
            "formats": formats,
            "differentiation": "Verdicts are limited to what the evidence ledger can support; silence is reported as silence.",
        },
        {
            "working_title": f"What comes next after {short}",
            "central_question": "What are the plausible next decision points, and what would show which path is being taken?",
            "audience": "Readers following the policy or market trajectory",
            "thesis": f"After {short}, the next concrete decision points are identifiable, and each has observable signals.",
            "why_now": f"Recorded {day}; the next step is likely still ahead and readers can watch for specific signals.",
            "narrative_structure": [
                "Summarise where the process stands",
                "Name the next decision points already recorded",
                "List the observable signals for each path",
                "Avoid forecasting beyond named possibilities",
            ],
            "counterarguments": [
                "Predicting next steps risks speculation; label every possibility as such.",
                "Timelines slip; a missed date is not proof of failure.",
            ],
            "evidence_required": evidence + ["Any recorded dates, hearings or deadlines cited"],
            "platforms": platforms,
            "formats": formats,
            "differentiation": "Forward-looking only through named decision points and observable signals, not predictions.",
        },
    ]
    if names:
        # A named-entity anchor keeps the differentiation honest about what was actually extracted.
        builders[0]["differentiation"] += f" Named entities on record: {', '.join(names[:3])}."
    builders[1]["thesis"] += f" ({context_line})" if len(builders[1]["thesis"]) + len(context_line) < 590 else ""

    drafts: list[dict[str, Any]] = []
    for raw in builders[:count]:
        if len(raw["thesis"]) > 600:
            raw["thesis"] = raw["thesis"][:597].rstrip() + "..."
        if len(raw["why_now"]) > 600:
            raw["why_now"] = raw["why_now"][:597].rstrip() + "..."
        raw["risk_rating"] = rating
        try:
            model = IdeaDraft.model_validate(raw)
        except ValidationError as exc:
            errors = [
                {"loc": ".".join(str(part) for part in error["loc"]), "msg": error["msg"], "type": error["type"]}
                for error in exc.errors()
            ]
            raise IdeationError("generated angle failed validation: " + errors[0]["msg"], errors=errors) from exc
        drafts.append(model.model_dump())
    return drafts


def save_ideas(
    conn: sqlite3.Connection,
    topic_id: str,
    drafts: list[Any],
    *,
    actor: str = "owner",
) -> list[dict[str, Any]]:
    """Validate and store angles for a topic. Deterministic ids make re-saving idempotent."""
    if not topic_id or conn.execute(
        "SELECT 1 FROM discovered_topics WHERE topic_id = ?", (topic_id,)
    ).fetchone() is None:
        raise IdeationError(f"no topic {topic_id}")
    if not isinstance(drafts, list) or not drafts:
        raise IdeationError("at least one idea draft is required")
    now = utc_now()
    stored: list[dict[str, Any]] = []
    for raw in drafts:
        try:
            model = IdeaDraft.model_validate(raw if isinstance(raw, dict) else raw.model_dump())
        except ValidationError as exc:
            errors = [
                {"loc": ".".join(str(part) for part in error["loc"]), "msg": error["msg"], "type": error["type"]}
                for error in exc.errors()
            ]
            raise IdeationError(
                f"idea rejected: {errors[0]['loc'] or 'idea'}: {errors[0]['msg']}", errors=errors
            ) from exc
        data = model.model_dump()
        idea_id = deterministic_id("idea", topic_id, data["working_title"].lower())
        existing = conn.execute("SELECT 1 FROM ideas WHERE idea_id = ?", (idea_id,)).fetchone()
        if existing is None:
            conn.execute(
                """
                INSERT INTO ideas (
                    idea_id, topic_id, working_title, central_question, audience, thesis,
                    why_now, narrative_structure_json, counterarguments_json,
                    evidence_required_json, platforms_json, formats_json, differentiation,
                    risk_rating, next_action, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', 'proposed', ?, ?)
                """,
                (
                    idea_id,
                    topic_id,
                    data["working_title"],
                    data["central_question"],
                    data["audience"],
                    data["thesis"],
                    data["why_now"],
                    json.dumps(data["narrative_structure"]),
                    json.dumps(data["counterarguments"]),
                    json.dumps(data["evidence_required"]),
                    json.dumps(data["platforms"]),
                    json.dumps(data["formats"]),
                    data["differentiation"],
                    data["risk_rating"],
                    now,
                    now,
                ),
            )
            audit.record(
                conn,
                "editorial.idea.created",
                actor=actor,
                entity_type="idea",
                entity_id=idea_id,
                detail={"topic_id": topic_id, "working_title": data["working_title"], "risk_rating": data["risk_rating"]},
            )
        row = conn.execute("SELECT * FROM ideas WHERE idea_id = ?", (idea_id,)).fetchone()
        stored.append({**_idea_dict(row), "created": existing is None})
    return stored


def get_idea(conn: sqlite3.Connection, idea_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM ideas WHERE idea_id = ?", (idea_id,)).fetchone()
    return _idea_dict(row) if row is not None else None


def list_ideas(
    conn: sqlite3.Connection, *, topic_id: str = "", status: str = "", limit: int = 100
) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit or 100), 500))
    clauses: list[str] = []
    params: list[Any] = []
    if topic_id:
        clauses.append("topic_id = ?")
        params.append(topic_id)
    if status:
        clauses.append("status = ?")
        params.append(status)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = conn.execute(
        f"SELECT * FROM ideas{where} ORDER BY updated_at DESC, rowid DESC LIMIT ?",
        (*params, limit),
    ).fetchall()
    return [_idea_dict(row) for row in rows]


def select_idea(
    conn: sqlite3.Connection,
    idea_id: str,
    *,
    actor: str = "owner",
    profile_id: str = "",
    title: str = "",
) -> dict[str, Any]:
    """Choose an angle: marks it selected and creates its campaign at DISCOVERED.

    Selecting the same idea again returns the existing campaign rather than creating a
    second one.
    """
    idea = get_idea(conn, idea_id)
    if idea is None:
        raise IdeationError(f"no idea {idea_id}")
    existing = conn.execute(
        "SELECT campaign_id FROM campaigns WHERE idea_id = ? ORDER BY created_at LIMIT 1",
        (idea_id,),
    ).fetchone()
    created = False
    if existing is not None:
        campaign = campaigns.get_campaign(conn, str(existing["campaign_id"])) or {}
    else:
        topic = None
        if idea["topic_id"]:
            row = conn.execute(
                "SELECT pillar_slug FROM discovered_topics WHERE topic_id = ?",
                (idea["topic_id"],),
            ).fetchone()
            topic = dict(row) if row is not None else None
        campaign = campaigns.create_campaign(
            conn,
            title=str(title or idea["working_title"]),
            topic_id=idea["topic_id"],
            idea_id=idea_id,
            pillar_slug=str(topic.get("pillar_slug") or "") if topic else "",
            profile_id=profile_id,
            actor=actor,
        )
        created = True
    now = utc_now()
    conn.execute(
        "UPDATE ideas SET status = 'selected', next_action = ?, updated_at = ? WHERE idea_id = ?",
        (f"campaign {campaign.get('campaign_id', '')}", now, idea_id),
    )
    if created:
        audit.record(
            conn,
            "editorial.idea.selected",
            actor=actor,
            entity_type="idea",
            entity_id=idea_id,
            detail={"campaign_id": campaign.get("campaign_id", ""), "topic_id": idea["topic_id"]},
        )
    return {
        "idea": get_idea(conn, idea_id) or {},
        "campaign": campaign,
        "created": created,
    }
