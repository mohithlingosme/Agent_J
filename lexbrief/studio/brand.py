"""Brand Studio: the MohithBrief brand as editable data, seeded once and never invented.

The brief (§2) gives the initial configuration: brand name, positioning, four editorial
pillars with starting allocations (35/30/20/15), voice rules and six audience segments.
Those values live here as :data:`DEFAULT_*` constants and are written by
:func:`seed_brand` — an explicit action, never a side effect of rendering a page.

Two rules are load-bearing:

* **Soft quotas.** ``allocation_pct`` is guidance. Nothing in this module (or in the v7
  schema) refuses a story, a pillar or an update because an allocation was reached or
  because the percentages no longer sum to 100. :func:`allocation_summary` reports the
  arithmetic; the editorial layer decides what to warn about.
* **Seeds never overwrite edits.** Every seed row has a deterministic id, and an existing
  row with that id is left alone. Editing a seeded rule and re-running ``seed_brand``
  keeps the edit.
"""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

from lexbrief.storage.migrations import deterministic_id
from lexbrief.studio import audit
from lexbrief.sysinfo import utc_now

__all__ = [
    "DEFAULT_PROFILE_ID",
    "DEFAULT_PILLARS",
    "DEFAULT_RULES",
    "DEFAULT_AUDIENCES",
    "DEFAULT_TEMPLATES",
    "allocation_summary",
    "get_brand",
    "get_profile",
    "list_audiences",
    "list_pillars",
    "list_rules",
    "list_series",
    "list_templates",
    "save_audience",
    "save_pillar",
    "save_rule",
    "save_series",
    "save_template",
    "seed_brand",
    "set_active",
    "update_profile",
]

_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_JSON_FIELDS = {"voice_json", "visual_json", "format_json", "spec_json", "platforms_json"}

DEFAULT_PROFILE_ID = deterministic_id("brand", "mohithbrief")

#: Straight from the brief §2. ``soft`` is always True: starting configuration, not a quota.
DEFAULT_PILLARS: tuple[dict[str, Any], ...] = (
    {
        "slug": "law-public-policy",
        "name": "Law and public policy",
        "allocation_pct": 35.0,
        "description": (
            "Indian legislation, judgments, courts, regulation, institutions and policy"
        ),
    },
    {
        "slug": "ai-technology",
        "name": "AI and technology",
        "allocation_pct": 30.0,
        "description": (
            "Artificial intelligence, software, digital policy, emerging technologies and "
            "innovation"
        ),
    },
    {
        "slug": "business-finance",
        "name": "Business and finance",
        "allocation_pct": 20.0,
        "description": (
            "Business models, companies, markets, economics and financial institutions"
        ),
    },
    {
        "slug": "automobiles-mobility",
        "name": "Automobiles and mobility",
        "allocation_pct": 15.0,
        "description": (
            "Automotive engineering, vehicle technology, mobility, regulation and industry"
        ),
    },
)

DEFAULT_RULES: tuple[dict[str, Any], ...] = (
    {
        "title": "Evidence before assertion",
        "kind": "voice",
        "mandatory": True,
        "body": (
            "Every factual claim must trace to evidence in the research dossier. "
            "Unsupported claims are cut or marked for review, never asserted."
        ),
    },
    {
        "title": "Law and fact before interpretation",
        "kind": "legal",
        "mandatory": True,
        "body": (
            "Legal and financial content distinguishes law or fact from editorial "
            "interpretation. No unsupported allegations and no personal financial advice."
        ),
    },
    {
        "title": "No invented credentials or experience",
        "kind": "voice",
        "mandatory": True,
        "body": (
            "Never invent professional credentials, legal experience, personal opinions or "
            "first-person experiences for the owner."
        ),
    },
    {
        "title": "No fabricated citations, achievements or analytics",
        "kind": "voice",
        "mandatory": True,
        "body": (
            "Citations, achievements and metrics come only from stored evidence. A model's "
            "text is never treated as proof that a task succeeded."
        ),
    },
    {
        "title": "Analytical and accessible voice",
        "kind": "voice",
        "mandatory": False,
        "body": (
            "Analytical, independent, curious, evidence-led and accessible. Professional "
            "without sounding like a textbook."
        ),
    },
    {
        "title": "Avoid shallow formats",
        "kind": "voice",
        "mandatory": False,
        "body": (
            "Avoid generic motivation, shallow listicles, repetitive AI-generated scripts, "
            "exaggerated headlines and unsupported claims."
        ),
    },
    {
        "title": "Platform-native adaptation",
        "kind": "platform",
        "mandatory": False,
        "body": (
            "Each platform gets its own format, length, framing, CTA and visual treatment "
            "rather than identical cross-posting."
        ),
    },
    {
        "title": "No fake engagement",
        "kind": "platform",
        "mandatory": True,
        "body": "No fake engagement, comment bots, artificial likes or engagement manipulation.",
    },
)

DEFAULT_AUDIENCES: tuple[dict[str, Any], ...] = (
    {
        "slug": "law-students-legal-professionals",
        "name": "Law students and legal professionals",
        "description": "Readers who want Indian legislation, judgments and regulation explained.",
    },
    {
        "slug": "technology-ai-readers",
        "name": "Technology professionals and AI-curious readers",
        "description": "Readers following artificial intelligence, software and digital policy.",
    },
    {
        "slug": "entrepreneurs-business",
        "name": "Entrepreneurs, founders and business professionals",
        "description": "Readers who need business models, markets and regulation explained.",
    },
    {
        "slug": "finance-economics",
        "name": "Finance and economics audiences",
        "description": "Readers following markets, economics and financial institutions.",
    },
    {
        "slug": "auto-mobility",
        "name": "Automobile enthusiasts and mobility professionals",
        "description": "Readers following vehicle technology, mobility and its regulation.",
    },
    {
        "slug": "general-readers",
        "name": "General readers",
        "description": "Readers interested in complex issues explained clearly.",
    },
)

DEFAULT_TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "kind": "thumbnail",
        "name": "Documentary thumbnail 16:9",
        "format": "1280x720",
        "spec": {"layout": "title-left", "safe_area": "5%"},
    },
    {
        "kind": "thumbnail",
        "name": "Short cover 9:16",
        "format": "1080x1920",
        "spec": {"layout": "title-centre", "safe_area": "12%"},
    },
    {
        "kind": "carousel",
        "name": "Carousel slide 4:5",
        "format": "1080x1350",
        "spec": {"layout": "headline-plus-body", "max_chars": 220},
    },
    {
        "kind": "end_card",
        "name": "End card 16:9",
        "format": "1280x720",
        "spec": {"layout": "brand-sign-off"},
    },
    {
        "kind": "title",
        "name": "Article title (plain, specific, no exaggeration)",
        "format": "text",
        "spec": {"max_chars": 90},
    },
)

DEFAULT_PROFILE: dict[str, Any] = {
    "name": "MohithBrief",
    "tagline": "Law. Technology. Business. Explained.",
    "positioning": (
        "Research-led explanations and perspectives on the laws, technologies, businesses "
        "and systems shaping society."
    ),
    "mission": "",
    "voice": {
        "attributes": [
            "analytical",
            "independent",
            "curious",
            "evidence-led",
            "accessible",
            "professional without sounding like a textbook",
        ],
        "avoid": [
            "generic motivation",
            "shallow listicles",
            "repetitive AI-generated scripts",
            "exaggerated headlines",
            "unsupported claims",
        ],
        "never": [
            "invent professional credentials, legal experience, personal opinions or "
            "first-person experiences for the owner"
        ],
    },
    "visual": {
        "direction": "dark interface, violet accents, compact navigation, editorial workspace",
        "tokens": {
            "ink": "#0b0b12",
            "surface": "#15151f",
            "line": "#2a2a3a",
            "violet": "#7c5cff",
            "text": "#f2f0ff",
            "muted": "#a5a3b8",
        },
    },
}


# -- helpers ----------------------------------------------------------------


def _slugify(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")
    if not cleaned:
        raise ValueError("a name is required to derive a slug")
    return cleaned


def _check_slug(slug: str) -> str:
    text = str(slug or "").strip()
    if not _SLUG_RE.match(text):
        raise ValueError("slug must be lowercase letters, digits and single hyphens")
    return text


def _check_text(value: Any, field: str, *, required: bool = False, limit: int = 4000) -> str:
    text = str(value or "").strip()
    if required and not text:
        raise ValueError(f"{field} is required")
    if len(text) > limit:
        raise ValueError(f"{field} is longer than {limit} characters")
    return text


def _json_text(value: Any, field: str) -> str:
    if isinstance(value, str):
        try:
            json.loads(value)
        except ValueError as exc:
            raise ValueError(f"{field} must be valid JSON") from exc
        return value
    return json.dumps(value if value is not None else {}, ensure_ascii=False, sort_keys=True)


def _record(
    connection: sqlite3.Connection,
    action: str,
    *,
    actor: str,
    entity_type: str,
    entity_id: str,
    detail: dict[str, Any],
) -> None:
    audit.record(
        connection,
        action,
        actor=actor,
        entity_type=entity_type,
        entity_id=entity_id,
        detail=detail,
    )


def _row_dict(row: Any) -> dict[str, Any]:
    return {str(key): row[key] for key in row.keys()}


def _decode(row: Any) -> dict[str, Any]:
    item = _row_dict(row)
    for key in list(item):
        if key in _JSON_FIELDS:
            # editorial_series.format_json holds the series' list of formats.
            field = "formats" if key == "format_json" else key[: -len("_json")]
            try:
                item[field] = json.loads(item.pop(key) or "{}")
            except ValueError:
                item[field] = {}
    if "is_default" in item:
        item["is_default"] = bool(item["is_default"])
    if "active" in item:
        item["active"] = bool(item["active"])
    if "allocation_soft" in item:
        item["allocation_soft"] = bool(item["allocation_soft"])
    if "mandatory" in item:
        item["mandatory"] = bool(item["mandatory"])
    if "is_builtin" in item:
        item["is_builtin"] = bool(item["is_builtin"])
    return item


# -- reads ------------------------------------------------------------------


def get_profile(connection: sqlite3.Connection, profile_id: str | None = None) -> dict[str, Any] | None:
    if profile_id:
        row = connection.execute(
            "SELECT * FROM brand_profiles WHERE profile_id = ?", (profile_id,)
        ).fetchone()
    else:
        row = connection.execute(
            "SELECT * FROM brand_profiles ORDER BY is_default DESC, created_at ASC LIMIT 1"
        ).fetchone()
    return _decode(row) if row is not None else None


def list_pillars(connection: sqlite3.Connection, profile_id: str) -> list[dict[str, Any]]:
    rows = connection.execute(
        "SELECT * FROM brand_pillars WHERE profile_id = ? ORDER BY sort_order, name",
        (profile_id,),
    ).fetchall()
    return [_decode(row) for row in rows]


def list_rules(connection: sqlite3.Connection, profile_id: str) -> list[dict[str, Any]]:
    rows = connection.execute(
        "SELECT * FROM editorial_rules WHERE profile_id = ? ORDER BY sort_order, title",
        (profile_id,),
    ).fetchall()
    return [_decode(row) for row in rows]


def list_audiences(connection: sqlite3.Connection, profile_id: str) -> list[dict[str, Any]]:
    rows = connection.execute(
        "SELECT * FROM audience_segments WHERE profile_id = ? ORDER BY sort_order, name",
        (profile_id,),
    ).fetchall()
    return [_decode(row) for row in rows]


def list_series(connection: sqlite3.Connection, profile_id: str) -> list[dict[str, Any]]:
    rows = connection.execute(
        "SELECT * FROM editorial_series WHERE profile_id = ? ORDER BY name",
        (profile_id,),
    ).fetchall()
    return [_decode(row) for row in rows]


def list_templates(connection: sqlite3.Connection, profile_id: str) -> list[dict[str, Any]]:
    rows = connection.execute(
        "SELECT * FROM brand_templates WHERE profile_id = ? ORDER BY kind, name",
        (profile_id,),
    ).fetchall()
    return [_decode(row) for row in rows]


def allocation_summary(pillars: list[dict[str, Any]]) -> dict[str, Any]:
    """The arithmetic of the soft quotas. Reported, never enforced."""
    active = [p for p in pillars if p.get("active", True)]
    total = round(sum(float(p.get("allocation_pct") or 0) for p in active), 2)
    return {
        "target_pct": 100.0,
        "total_pct": total,
        "balanced": abs(total - 100.0) < 0.01,
        "soft": all(bool(p.get("allocation_soft", True)) for p in active) if active else True,
        "note": (
            "Starting allocation guidance only. No story is rejected because a pillar has "
            "reached its share."
        ),
    }


def get_brand(connection: sqlite3.Connection, profile_id: str | None = None) -> dict[str, Any] | None:
    """The profile with pillars, rules, audiences, series, templates and allocation summary."""
    profile = get_profile(connection, profile_id)
    if profile is None:
        return None
    pid = profile["profile_id"]
    pillars = list_pillars(connection, pid)
    return {
        "profile": profile,
        "pillars": pillars,
        "rules": list_rules(connection, pid),
        "audiences": list_audiences(connection, pid),
        "series": list_series(connection, pid),
        "templates": list_templates(connection, pid),
        "allocation": allocation_summary(pillars),
    }


# -- seeding ----------------------------------------------------------------


def seed_brand(connection: sqlite3.Connection, *, actor: str = "owner") -> dict[str, Any]:
    """Insert the default MohithBrief brand where absent. Existing rows are never touched."""
    now = utc_now()
    created: dict[str, Any] = {
        "profile": False,
        "pillars": 0,
        "rules": 0,
        "audiences": 0,
        "templates": 0,
    }
    if get_profile(connection, DEFAULT_PROFILE_ID) is None:
        # If another default profile already exists, the new one is not made default; the
        # partial unique index would refuse two defaults.
        other_default = connection.execute(
            "SELECT 1 FROM brand_profiles WHERE is_default = 1"
        ).fetchone()
        connection.execute(
            """
            INSERT INTO brand_profiles (
                profile_id, name, tagline, positioning, mission, voice_json, visual_json,
                is_default, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)
            """,
            (
                DEFAULT_PROFILE_ID,
                DEFAULT_PROFILE["name"],
                DEFAULT_PROFILE["tagline"],
                DEFAULT_PROFILE["positioning"],
                DEFAULT_PROFILE["mission"],
                json.dumps(DEFAULT_PROFILE["voice"], ensure_ascii=False, sort_keys=True),
                json.dumps(DEFAULT_PROFILE["visual"], ensure_ascii=False, sort_keys=True),
                0 if other_default is not None else 1,
                now,
                now,
            ),
        )
        created["profile"] = True

    for order, seed in enumerate(DEFAULT_PILLARS, start=1):
        pillar_id = deterministic_id("pil", DEFAULT_PROFILE_ID, seed["slug"])
        exists = connection.execute(
            "SELECT 1 FROM brand_pillars WHERE pillar_id = ?", (pillar_id,)
        ).fetchone()
        if exists is not None:
            continue
        connection.execute(
            """
            INSERT INTO brand_pillars (
                pillar_id, profile_id, name, slug, description, allocation_pct,
                allocation_soft, sort_order, active, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 1, ?, 1, ?, ?)
            """,
            (
                pillar_id,
                DEFAULT_PROFILE_ID,
                seed["name"],
                seed["slug"],
                seed["description"],
                float(seed["allocation_pct"]),
                order * 10,
                now,
                now,
            ),
        )
        created["pillars"] += 1

    for order, seed in enumerate(DEFAULT_RULES, start=1):
        rule_id = deterministic_id("rule", DEFAULT_PROFILE_ID, seed["title"])
        exists = connection.execute(
            "SELECT 1 FROM editorial_rules WHERE rule_id = ?", (rule_id,)
        ).fetchone()
        if exists is not None:
            continue
        connection.execute(
            """
            INSERT INTO editorial_rules (
                rule_id, profile_id, kind, title, body, mandatory, sort_order, active,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
            """,
            (
                rule_id,
                DEFAULT_PROFILE_ID,
                seed["kind"],
                seed["title"],
                seed["body"],
                1 if seed["mandatory"] else 0,
                order * 10,
                now,
                now,
            ),
        )
        created["rules"] += 1

    for order, seed in enumerate(DEFAULT_AUDIENCES, start=1):
        segment_id = deterministic_id("aud", DEFAULT_PROFILE_ID, seed["slug"])
        exists = connection.execute(
            "SELECT 1 FROM audience_segments WHERE segment_id = ?", (segment_id,)
        ).fetchone()
        if exists is not None:
            continue
        connection.execute(
            """
            INSERT INTO audience_segments (
                segment_id, profile_id, name, slug, description, needs, platforms_json,
                sort_order, active, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, '', '[]', ?, 1, ?, ?)
            """,
            (
                segment_id,
                DEFAULT_PROFILE_ID,
                seed["name"],
                seed["slug"],
                seed["description"],
                order * 10,
                now,
                now,
            ),
        )
        created["audiences"] += 1

    for seed in DEFAULT_TEMPLATES:
        template_id = deterministic_id(
            "tpl", DEFAULT_PROFILE_ID, seed["kind"], seed["name"]
        )
        exists = connection.execute(
            "SELECT 1 FROM brand_templates WHERE template_id = ?", (template_id,)
        ).fetchone()
        if exists is not None:
            continue
        connection.execute(
            """
            INSERT INTO brand_templates (
                template_id, profile_id, kind, name, format, spec_json, is_builtin,
                active, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 1, 1, ?, ?)
            """,
            (
                template_id,
                DEFAULT_PROFILE_ID,
                seed["kind"],
                seed["name"],
                seed["format"],
                json.dumps(seed["spec"], ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        created["templates"] += 1

    changed = created["profile"] or any(
        created[key] for key in ("pillars", "rules", "audiences", "templates")
    )
    if changed:
        _record(
            connection,
            "brand.seed",
            actor=actor,
            entity_type="brand_profile",
            entity_id=DEFAULT_PROFILE_ID,
            detail=created,
        )
    return {"profile_id": DEFAULT_PROFILE_ID, "created": created, "changed": bool(changed)}


# -- profile and child CRUD -------------------------------------------------


def update_profile(
    connection: sqlite3.Connection,
    profile_id: str,
    *,
    actor: str = "owner",
    **changes: Any,
) -> dict[str, Any]:
    profile = get_profile(connection, profile_id)
    if profile is None:
        raise ValueError(f"no brand profile {profile_id}")
    allowed = {"name", "tagline", "positioning", "mission"}
    json_allowed = {"voice": "voice_json", "visual": "visual_json"}
    sets: list[str] = []
    values: list[Any] = []
    written: dict[str, Any] = {}
    for key, value in changes.items():
        if key in allowed:
            text = _check_text(
                value,
                key,
                required=(key == "name"),
                limit=120 if key in ("name", "tagline") else 2000,
            )
            sets.append(f"{key} = ?")
            values.append(text)
            written[key] = text
        elif key in json_allowed:
            text = _json_text(value, key)
            sets.append(f"{json_allowed[key]} = ?")
            values.append(text)
            written[key] = "updated"
        else:
            raise ValueError(f"unknown brand field {key}")
    if not sets:
        return profile
    sets.append("updated_at = ?")
    values.append(utc_now())
    values.append(profile_id)
    connection.execute(
        f"UPDATE brand_profiles SET {', '.join(sets)} WHERE profile_id = ?", values
    )
    _record(
        connection,
        "brand.profile.updated",
        actor=actor,
        entity_type="brand_profile",
        entity_id=profile_id,
        detail={"fields": sorted(written)},
    )
    return get_profile(connection, profile_id) or profile


def save_pillar(
    connection: sqlite3.Connection,
    profile_id: str,
    *,
    pillar_id: str | None = None,
    name: str,
    slug: str | None = None,
    description: str = "",
    allocation_pct: float = 0.0,
    allocation_soft: bool = True,
    sort_order: int | None = None,
    active: bool = True,
    actor: str = "owner",
) -> dict[str, Any]:
    if get_profile(connection, profile_id) is None:
        raise ValueError(f"no brand profile {profile_id}")
    name_text = _check_text(name, "name", required=True, limit=160)
    slug_text = _check_slug(slug if slug else _slugify(name_text))
    try:
        pct = float(allocation_pct)
    except (TypeError, ValueError) as exc:
        raise ValueError("allocation_pct must be a number") from exc
    if pct < 0 or pct > 100:
        raise ValueError("allocation_pct must be between 0 and 100")
    now = utc_now()
    if pillar_id:
        existing = connection.execute(
            "SELECT * FROM brand_pillars WHERE pillar_id = ? AND profile_id = ?",
            (pillar_id, profile_id),
        ).fetchone()
        if existing is None:
            raise ValueError(f"no pillar {pillar_id} on this profile")
        clash = connection.execute(
            "SELECT 1 FROM brand_pillars WHERE profile_id = ? AND slug = ? AND pillar_id <> ?",
            (profile_id, slug_text, pillar_id),
        ).fetchone()
        if clash is not None:
            raise ValueError("another pillar already uses that slug")
        connection.execute(
            """
            UPDATE brand_pillars
               SET name = ?, slug = ?, description = ?, allocation_pct = ?,
                   allocation_soft = ?, sort_order = ?, active = ?, updated_at = ?
             WHERE pillar_id = ?
            """,
            (
                name_text,
                slug_text,
                _check_text(description, "description"),
                pct,
                1 if allocation_soft else 0,
                int(sort_order if sort_order is not None else existing["sort_order"]),
                1 if active else 0,
                now,
                pillar_id,
            ),
        )
        entity_id = pillar_id
        action = "brand.pillar.updated"
    else:
        entity_id = deterministic_id("pil", profile_id, slug_text)
        if connection.execute(
            "SELECT 1 FROM brand_pillars WHERE pillar_id = ?", (entity_id,)
        ).fetchone():
            raise ValueError("a pillar with that slug already exists")
        count = connection.execute(
            "SELECT COUNT(*) FROM brand_pillars WHERE profile_id = ?", (profile_id,)
        ).fetchone()[0]
        connection.execute(
            """
            INSERT INTO brand_pillars (
                pillar_id, profile_id, name, slug, description, allocation_pct,
                allocation_soft, sort_order, active, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                entity_id,
                profile_id,
                name_text,
                slug_text,
                _check_text(description, "description"),
                pct,
                1 if allocation_soft else 0,
                int(sort_order if sort_order is not None else (int(count) + 1) * 10),
                1 if active else 0,
                now,
                now,
            ),
        )
        action = "brand.pillar.created"
    _record(
        connection,
        action,
        actor=actor,
        entity_type="brand_pillar",
        entity_id=entity_id,
        detail={"slug": slug_text, "allocation_pct": pct, "soft": bool(allocation_soft)},
    )
    row = connection.execute(
        "SELECT * FROM brand_pillars WHERE pillar_id = ?", (entity_id,)
    ).fetchone()
    return _decode(row)


def save_rule(
    connection: sqlite3.Connection,
    profile_id: str,
    *,
    rule_id: str | None = None,
    kind: str = "voice",
    title: str,
    body: str = "",
    mandatory: bool = False,
    sort_order: int | None = None,
    active: bool = True,
    actor: str = "owner",
) -> dict[str, Any]:
    if get_profile(connection, profile_id) is None:
        raise ValueError(f"no brand profile {profile_id}")
    title_text = _check_text(title, "title", required=True, limit=200)
    body_text = _check_text(body, "body", limit=8000)
    kind_text = _check_slug(kind or "voice")
    now = utc_now()
    if rule_id:
        existing = connection.execute(
            "SELECT * FROM editorial_rules WHERE rule_id = ? AND profile_id = ?",
            (rule_id, profile_id),
        ).fetchone()
        if existing is None:
            raise ValueError(f"no rule {rule_id} on this profile")
        connection.execute(
            """
            UPDATE editorial_rules
               SET kind = ?, title = ?, body = ?, mandatory = ?, sort_order = ?,
                   active = ?, updated_at = ?
             WHERE rule_id = ?
            """,
            (
                kind_text,
                title_text,
                body_text,
                1 if mandatory else 0,
                int(sort_order if sort_order is not None else existing["sort_order"]),
                1 if active else 0,
                now,
                rule_id,
            ),
        )
        entity_id = rule_id
        action = "brand.rule.updated"
    else:
        entity_id = deterministic_id("rule", profile_id, kind_text, title_text, now)
        count = connection.execute(
            "SELECT COUNT(*) FROM editorial_rules WHERE profile_id = ?", (profile_id,)
        ).fetchone()[0]
        connection.execute(
            """
            INSERT INTO editorial_rules (
                rule_id, profile_id, kind, title, body, mandatory, sort_order, active,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                entity_id,
                profile_id,
                kind_text,
                title_text,
                body_text,
                1 if mandatory else 0,
                int(sort_order if sort_order is not None else (int(count) + 1) * 10),
                1 if active else 0,
                now,
                now,
            ),
        )
        action = "brand.rule.created"
    _record(
        connection,
        action,
        actor=actor,
        entity_type="editorial_rule",
        entity_id=entity_id,
        detail={"kind": kind_text, "title": title_text, "mandatory": bool(mandatory)},
    )
    row = connection.execute(
        "SELECT * FROM editorial_rules WHERE rule_id = ?", (entity_id,)
    ).fetchone()
    return _decode(row)


def save_audience(
    connection: sqlite3.Connection,
    profile_id: str,
    *,
    segment_id: str | None = None,
    name: str,
    slug: str | None = None,
    description: str = "",
    needs: str = "",
    platforms: Any = None,
    sort_order: int | None = None,
    active: bool = True,
    actor: str = "owner",
) -> dict[str, Any]:
    if get_profile(connection, profile_id) is None:
        raise ValueError(f"no brand profile {profile_id}")
    name_text = _check_text(name, "name", required=True, limit=160)
    slug_text = _check_slug(slug if slug else _slugify(name_text))
    platforms_text = _json_text(platforms if platforms is not None else [], "platforms")
    now = utc_now()
    if segment_id:
        existing = connection.execute(
            "SELECT * FROM audience_segments WHERE segment_id = ? AND profile_id = ?",
            (segment_id, profile_id),
        ).fetchone()
        if existing is None:
            raise ValueError(f"no audience segment {segment_id} on this profile")
        clash = connection.execute(
            "SELECT 1 FROM audience_segments WHERE profile_id = ? AND slug = ?"
            " AND segment_id <> ?",
            (profile_id, slug_text, segment_id),
        ).fetchone()
        if clash is not None:
            raise ValueError("another audience segment already uses that slug")
        connection.execute(
            """
            UPDATE audience_segments
               SET name = ?, slug = ?, description = ?, needs = ?, platforms_json = ?,
                   sort_order = ?, active = ?, updated_at = ?
             WHERE segment_id = ?
            """,
            (
                name_text,
                slug_text,
                _check_text(description, "description"),
                _check_text(needs, "needs"),
                platforms_text,
                int(sort_order if sort_order is not None else existing["sort_order"]),
                1 if active else 0,
                now,
                segment_id,
            ),
        )
        entity_id = segment_id
        action = "brand.audience.updated"
    else:
        entity_id = deterministic_id("seg", profile_id, slug_text)
        if connection.execute(
            "SELECT 1 FROM audience_segments WHERE segment_id = ?", (entity_id,)
        ).fetchone():
            raise ValueError("an audience segment with that slug already exists")
        count = connection.execute(
            "SELECT COUNT(*) FROM audience_segments WHERE profile_id = ?", (profile_id,)
        ).fetchone()[0]
        connection.execute(
            """
            INSERT INTO audience_segments (
                segment_id, profile_id, name, slug, description, needs, platforms_json,
                sort_order, active, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                entity_id,
                profile_id,
                name_text,
                slug_text,
                _check_text(description, "description"),
                _check_text(needs, "needs"),
                platforms_text,
                int(sort_order if sort_order is not None else (int(count) + 1) * 10),
                1 if active else 0,
                now,
                now,
            ),
        )
        action = "brand.audience.created"
    _record(
        connection,
        action,
        actor=actor,
        entity_type="audience_segment",
        entity_id=entity_id,
        detail={"slug": slug_text, "name": name_text},
    )
    row = connection.execute(
        "SELECT * FROM audience_segments WHERE segment_id = ?", (entity_id,)
    ).fetchone()
    return _decode(row)


def save_series(
    connection: sqlite3.Connection,
    profile_id: str,
    *,
    series_id: str | None = None,
    name: str,
    slug: str | None = None,
    description: str = "",
    cadence: str = "",
    formats: Any = None,
    pillar_id: str | None = None,
    active: bool = True,
    actor: str = "owner",
) -> dict[str, Any]:
    if get_profile(connection, profile_id) is None:
        raise ValueError(f"no brand profile {profile_id}")
    name_text = _check_text(name, "name", required=True, limit=160)
    slug_text = _check_slug(slug if slug else _slugify(name_text))
    formats_text = _json_text(formats if formats is not None else [], "formats")
    pillar_ref = pillar_id or None
    if pillar_ref:
        found = connection.execute(
            "SELECT 1 FROM brand_pillars WHERE pillar_id = ? AND profile_id = ?",
            (pillar_ref, profile_id),
        ).fetchone()
        if found is None:
            raise ValueError(f"no pillar {pillar_ref} on this profile")
    now = utc_now()
    if series_id:
        existing = connection.execute(
            "SELECT * FROM editorial_series WHERE series_id = ? AND profile_id = ?",
            (series_id, profile_id),
        ).fetchone()
        if existing is None:
            raise ValueError(f"no series {series_id} on this profile")
        clash = connection.execute(
            "SELECT 1 FROM editorial_series WHERE profile_id = ? AND slug = ?"
            " AND series_id <> ?",
            (profile_id, slug_text, series_id),
        ).fetchone()
        if clash is not None:
            raise ValueError("another series already uses that slug")
        connection.execute(
            """
            UPDATE editorial_series
               SET name = ?, slug = ?, description = ?, cadence = ?, format_json = ?,
                   pillar_id = ?, active = ?, updated_at = ?
             WHERE series_id = ?
            """,
            (
                name_text,
                slug_text,
                _check_text(description, "description"),
                _check_text(cadence, "cadence", limit=120),
                formats_text,
                pillar_ref,
                1 if active else 0,
                now,
                series_id,
            ),
        )
        entity_id = series_id
        action = "brand.series.updated"
    else:
        entity_id = deterministic_id("ser", profile_id, slug_text)
        if connection.execute(
            "SELECT 1 FROM editorial_series WHERE series_id = ?", (entity_id,)
        ).fetchone():
            raise ValueError("a series with that slug already exists")
        connection.execute(
            """
            INSERT INTO editorial_series (
                series_id, profile_id, pillar_id, name, slug, description, cadence,
                format_json, active, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                entity_id,
                profile_id,
                pillar_ref,
                name_text,
                slug_text,
                _check_text(description, "description"),
                _check_text(cadence, "cadence", limit=120),
                formats_text,
                1 if active else 0,
                now,
                now,
            ),
        )
        action = "brand.series.created"
    _record(
        connection,
        action,
        actor=actor,
        entity_type="editorial_series",
        entity_id=entity_id,
        detail={"slug": slug_text, "name": name_text},
    )
    row = connection.execute(
        "SELECT * FROM editorial_series WHERE series_id = ?", (entity_id,)
    ).fetchone()
    return _decode(row)


def save_template(
    connection: sqlite3.Connection,
    profile_id: str,
    *,
    template_id: str | None = None,
    kind: str = "thumbnail",
    name: str,
    format: str = "",
    spec: Any = None,
    active: bool = True,
    actor: str = "owner",
) -> dict[str, Any]:
    if get_profile(connection, profile_id) is None:
        raise ValueError(f"no brand profile {profile_id}")
    kind_text = _check_slug(kind or "thumbnail")
    name_text = _check_text(name, "name", required=True, limit=160)
    format_text = _check_text(format, "format", limit=60)
    spec_text = _json_text(spec if spec is not None else {}, "spec")
    now = utc_now()
    if template_id:
        existing = connection.execute(
            "SELECT * FROM brand_templates WHERE template_id = ? AND profile_id = ?",
            (template_id, profile_id),
        ).fetchone()
        if existing is None:
            raise ValueError(f"no template {template_id} on this profile")
        clash = connection.execute(
            "SELECT 1 FROM brand_templates WHERE profile_id = ? AND kind = ? AND name = ?"
            " AND template_id <> ?",
            (profile_id, kind_text, name_text, template_id),
        ).fetchone()
        if clash is not None:
            raise ValueError("another template already uses that kind and name")
        connection.execute(
            """
            UPDATE brand_templates
               SET kind = ?, name = ?, format = ?, spec_json = ?, active = ?, updated_at = ?
             WHERE template_id = ?
            """,
            (
                kind_text,
                name_text,
                format_text,
                spec_text,
                1 if active else 0,
                now,
                template_id,
            ),
        )
        entity_id = template_id
        action = "brand.template.updated"
    else:
        entity_id = deterministic_id("tpl", profile_id, kind_text, name_text)
        if connection.execute(
            "SELECT 1 FROM brand_templates WHERE template_id = ?", (entity_id,)
        ).fetchone():
            raise ValueError("a template with that kind and name already exists")
        connection.execute(
            """
            INSERT INTO brand_templates (
                template_id, profile_id, kind, name, format, spec_json, is_builtin,
                active, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
            """,
            (
                entity_id,
                profile_id,
                kind_text,
                name_text,
                format_text,
                spec_text,
                1 if active else 0,
                now,
                now,
            ),
        )
        action = "brand.template.created"
    _record(
        connection,
        action,
        actor=actor,
        entity_type="brand_template",
        entity_id=entity_id,
        detail={"kind": kind_text, "name": name_text},
    )
    row = connection.execute(
        "SELECT * FROM brand_templates WHERE template_id = ?", (entity_id,)
    ).fetchone()
    return _decode(row)


def set_active(
    connection: sqlite3.Connection,
    table: str,
    id_column: str,
    row_id: str,
    active: bool,
    *,
    actor: str = "owner",
) -> dict[str, Any]:
    """Enable or disable one brand child row. Allowed tables only; no dynamic SQL from callers."""
    allowed = {
        "brand_pillars": ("pillar_id", "brand.pillar"),
        "editorial_rules": ("rule_id", "brand.rule"),
        "audience_segments": ("segment_id", "brand.audience"),
        "editorial_series": ("series_id", "brand.series"),
        "brand_templates": ("template_id", "brand.template"),
    }
    if table not in allowed or allowed[table][0] != id_column:
        raise ValueError("unsupported table for set_active")
    prefix = allowed[table][1]
    row = connection.execute(
        f"SELECT 1 FROM {table} WHERE {id_column} = ?", (row_id,)
    ).fetchone()
    if row is None:
        raise ValueError(f"no row {row_id} in {table}")
    connection.execute(
        f"UPDATE {table} SET active = ?, updated_at = ? WHERE {id_column} = ?",
        (1 if active else 0, utc_now(), row_id),
    )
    _record(
        connection,
        f"{prefix}.{'activated' if active else 'deactivated'}",
        actor=actor,
        entity_type=table,
        entity_id=row_id,
        detail={"active": bool(active)},
    )
    updated = connection.execute(
        f"SELECT * FROM {table} WHERE {id_column} = ?", (row_id,)
    ).fetchone()
    return _decode(updated)
