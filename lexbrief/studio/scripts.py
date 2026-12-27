"""Script Studio: platform-native scripts from an approved editorial brief and research dossier.

Phase 4 of the MohithBrief handoff (§4.5). A script is stored as a content item whose versions
are appended by :class:`~lexbrief.content.items.ContentStore` — the same immutable version
ledger the rest of the platform uses — so an approval frozen against a pinned version keeps
meaning something after an editor regenerates or edits the script.

What lives where
----------------
``content_versions`` already has columns for headline, lead, body, key points, caveats and
provenance, and schema v7 is pinned by tests (no v8). So each script version is stored as:

* ``body``           — the rendered plain text an editor reads, copies and diffs;
* ``what_happened``  — a canonical JSON envelope::

      {"format": "<one of formats.FORMATS>", "payload": {<validated format model>},
       "generated_from": {"brief_item_id", "brief_version", "brief_brief_id", "topic_id",
                          "campaign_id"},
       "origin": "generated" | "editor_edit",
       "generator": "formats-v1",
       "edit": {"base_version": int, "note": str, "edited_at": str} | null}

* ``headline``/``lead``/``why_it_matters``/``key_points_json``/``caveats_json`` — summary
  columns derived from the payload so panels and :func:`lexbrief.content.items.summarise`
  work without knowing about the envelope;
* ``prompt_version`` — ``formats-v1:<format>``, which is how an item is recognised as a script
  and which format it is.

Every generate or edit appends a new version. Nothing here edits a stored version in place,
and nothing here passes ``force`` to :meth:`ContentStore.add_version`: a script in a protected
state (approval / scheduled / published / analysing) refuses to gain a version through the
normal path, and the refusal is surfaced as :class:`ScriptError`.

Claim coverage is computed from the evidence ledger every time it is asked for, never stored:
a claim lifted onto the brief's content item is *supported* when its wording appears in the
script and its ledger status is ``verified``; *requires_review* when it appears and is not
verified; *omitted* when it does not appear and is not verified (omitted because the evidence
is inadequate); *verified_not_used* when it is verified and the script did not use it. The
four buckets always sum to the number of ledger claims for the brief.
"""

from __future__ import annotations

import difflib
import json
import re
import sqlite3
from typing import Any

from lexbrief.content import lifecycle
from lexbrief.content.items import KIND_BRIEF, ContentError, ContentStore
from lexbrief.evidence import ledger as ledger_module
from lexbrief.evidence.ledger import EvidenceLedger
from lexbrief.storage.migrations import deterministic_id
from lexbrief.studio import audit, campaigns, claims_auto, dossier as dossier_module, formats

__all__ = [
    "GENERATOR",
    "PROMPT_PREFIX",
    "KIND_FOR_FORMAT",
    "COVERAGE_BUCKETS",
    "COVERAGE_LABELS",
    "ScriptError",
    "script_item_id",
    "list_briefs",
    "list_scripts",
    "get_script",
    "generate_script",
    "edit_script",
    "diff_versions",
    "claim_coverage",
]

GENERATOR = "formats-v1"
PROMPT_PREFIX = f"{GENERATOR}:"

#: Content kinds are a fixed vocabulary in :mod:`lexbrief.content.items`; scripts map onto it.
KIND_FOR_FORMAT: dict[str, str] = {
    "website_article": "explainer",
    "youtube_documentary": "video_script",
    "youtube_shorts": "video_script",
    "linkedin_post": "social_thread",
    "linkedin_carousel": "social_thread",
    "instagram_reel": "video_script",
    "instagram_carousel": "social_thread",
    "facebook_post": "social_thread",
    "x_thread": "social_thread",
    "threads_post": "social_thread",
    "newsletter_draft": "newsletter",
}

COVERAGE_BUCKETS: tuple[str, ...] = (
    "supported",
    "requires_review",
    "omitted",
    "verified_not_used",
)

COVERAGE_LABELS: dict[str, str] = {
    "supported": "Supported by verified evidence",
    "requires_review": "Requires review",
    "omitted": "Omitted — evidence inadequate",
    "verified_not_used": "Verified, not used in this version",
}

_MAX_EDIT_CHARS = 60000
_MAX_NOTE_CHARS = 500


class ScriptError(ValueError):
    """A script could not be generated, read, edited or diffed. Carries a stable code."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "invalid_request",
        errors: list[dict[str, Any]] | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.errors = list(errors or [])


# -- identity ---------------------------------------------------------------


def script_item_id(brief_item_id: str, fmt: str) -> str:
    """The deterministic content item id for one brief's script in one format."""
    clean_brief = str(brief_item_id or "").strip()
    clean_fmt = str(fmt or "").strip()
    if not clean_brief:
        raise ScriptError("a script needs the brief content item it is generated from")
    if clean_fmt not in formats.FORMATS:
        raise ScriptError(f"unknown format {clean_fmt!r}")
    return deterministic_id("itm", "script", clean_brief, clean_fmt)


# -- reading ----------------------------------------------------------------


def _envelope(version: dict[str, Any]) -> dict[str, Any]:
    raw = version.get("what_happened") or ""
    try:
        env = json.loads(raw) if isinstance(raw, str) else {}
    except ValueError:
        env = {}
    if not isinstance(env, dict):
        env = {}
    return env


def _format_of(item_id: str, version: dict[str, Any]) -> str:
    pv = str(version.get("prompt_version") or "")
    fmt = pv[len(PROMPT_PREFIX):] if pv.startswith(PROMPT_PREFIX) else ""
    if fmt not in formats.FORMATS:
        raise ScriptError(
            f"{item_id} is not a script produced by Script Studio", code="not_a_script"
        )
    return fmt


def _version_summary(version: dict[str, Any]) -> dict[str, Any]:
    env = _envelope(version)
    edit = env.get("edit") if isinstance(env.get("edit"), dict) else {}
    origin = str(env.get("origin") or "generated")
    return {
        "version": int(version.get("version") or 0),
        "created_at": str(version.get("created_at") or ""),
        "author": str(version.get("author") or ""),
        "origin": origin,
        "origin_label": "Editor edit" if origin == "editor_edit" else "Generated",
        "note": str((edit or {}).get("note") or ""),
        "base_version": int((edit or {}).get("base_version") or 0),
        "chars": len(str(version.get("body") or "")),
        "word_count": int(version.get("word_count") or 0),
        "headline": str(version.get("headline") or ""),
    }


def list_briefs(conn: sqlite3.Connection, *, limit: int = 200) -> list[dict[str, Any]]:
    """Brief content items that have at least one stored version, newest first."""
    rows = conn.execute(
        """
        SELECT i.item_id, i.title, i.brief_id, i.event_id, i.state, i.current_version,
               i.updated_at, v.headline, v.word_count
          FROM content_items i
          JOIN content_versions v ON v.item_id = i.item_id AND v.version = i.current_version
         WHERE i.kind = ? AND i.current_version > 0
         ORDER BY i.updated_at DESC
         LIMIT ?
        """,
        (KIND_BRIEF, max(1, int(limit))),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        data = dict(row)
        out.append(
            {
                "brief_item_id": str(data.get("item_id") or ""),
                "title": str(data.get("headline") or data.get("title") or data.get("item_id") or ""),
                "brief_id": str(data.get("brief_id") or ""),
                "event_id": str(data.get("event_id") or ""),
                "state": str(data.get("state") or ""),
                "state_label": lifecycle.label(str(data.get("state") or "")),
                "current_version": int(data.get("current_version") or 0),
                "word_count": int(data.get("word_count") or 0),
                "updated_at": str(data.get("updated_at") or ""),
            }
        )
    return out


def get_script(conn: sqlite3.Connection, item_id: str) -> dict[str, Any]:
    """Everything the Script Studio needs for one script item, current version first."""
    wanted = str(item_id or "").strip()
    if not wanted:
        raise ScriptError("no script id given")
    store = ContentStore(conn)
    item = store.get(wanted)
    if item is None:
        raise ScriptError(f"no script {wanted}", code="not_found")
    versions = store.versions(wanted)
    current = store.current_version(wanted)
    if current is None:
        raise ScriptError(f"no script {wanted}", code="not_found")
    fmt = _format_of(wanted, current)
    env = _envelope(current)
    payload = env.get("payload") if isinstance(env.get("payload"), dict) else {}
    generated_from = (
        env.get("generated_from") if isinstance(env.get("generated_from"), dict) else {}
    )
    origin = str(env.get("origin") or "generated")
    state = str(item.get("state") or lifecycle.IDEA)
    current_number = int(current.get("version") or 0)
    return {
        "item_id": wanted,
        "kind": str(item.get("kind") or ""),
        "title": str(item.get("title") or ""),
        "state": state,
        "state_label": lifecycle.label(state),
        "format": fmt,
        "format_label": formats.FORMAT_LABELS.get(fmt, fmt),
        "platform": formats.PLATFORM_FOR_FORMAT.get(fmt, ""),
        "prompt_version": str(current.get("prompt_version") or ""),
        "origin": origin,
        "origin_label": "Editor edit" if origin == "editor_edit" else "Generated",
        "brief_item_id": str(generated_from.get("brief_item_id") or ""),
        "brief_version": int(generated_from.get("brief_version") or 0),
        "brief_brief_id": str(generated_from.get("brief_brief_id") or ""),
        "topic_id": str(generated_from.get("topic_id") or ""),
        "campaign_id": str(generated_from.get("campaign_id") or ""),
        "current_version": current_number,
        "version_count": len(versions),
        "text": str(current.get("body") or ""),
        "headline": str(current.get("headline") or ""),
        "lead": str(current.get("lead") or ""),
        "word_count": int(current.get("word_count") or 0),
        "payload": payload,
        "envelope": env,
        "versions": [_version_summary(v) for v in versions],
        "created_at": str(item.get("created_at") or ""),
        "updated_at": str(item.get("updated_at") or ""),
    }


def list_scripts(
    conn: sqlite3.Connection,
    *,
    brief_item_id: str = "",
    limit: int = 200,
) -> list[dict[str, Any]]:
    """Script items newest-touched first, optionally only those generated from one brief."""
    # Ordered by the most recently written version, not by the wall-clock
    # updated_at alone: timestamps are second-resolution, so two scripts touched
    # in the same second would otherwise come back in arbitrary order. The
    # version_id is a monotonic rowid and breaks those ties the same way on
    # every run.
    rows = conn.execute(
        """
        SELECT i.item_id
          FROM content_items i
         WHERE EXISTS (
               SELECT 1 FROM content_versions v
                WHERE v.item_id = i.item_id AND v.prompt_version LIKE ?
         )
         ORDER BY (SELECT MAX(v.version_id) FROM content_versions v WHERE v.item_id = i.item_id) DESC,
                  i.item_id ASC
        """,
        (PROMPT_PREFIX + "%",),
    ).fetchall()
    wanted_brief = str(brief_item_id or "").strip()
    out: list[dict[str, Any]] = []
    for row in rows:
        item_id = str(row[0])
        try:
            script = get_script(conn, item_id)
        except ScriptError:
            continue
        if wanted_brief and script["brief_item_id"] != wanted_brief:
            continue
        out.append(
            {
                "item_id": item_id,
                "title": script["title"],
                "format": script["format"],
                "format_label": script["format_label"],
                "state": script["state"],
                "state_label": script["state_label"],
                "current_version": script["current_version"],
                "version_count": script["version_count"],
                "word_count": script["word_count"],
                "brief_item_id": script["brief_item_id"],
                "origin": script["origin"],
                "updated_at": script["updated_at"],
            }
        )
        if len(out) >= max(1, int(limit)):
            break
    return out


# -- writing ----------------------------------------------------------------


def _brief_content(
    conn: sqlite3.Connection, brief_item_id: str, brief_version: int | None
) -> tuple[dict[str, Any], dict[str, Any], int]:
    """Read the brief item and (optionally) a pinned version. Returns (item, version, number)."""
    wanted = str(brief_item_id or "").strip()
    if not wanted:
        raise ScriptError("a script is generated from a brief content item; none was given")
    store = ContentStore(conn)
    item = store.get(wanted)
    if item is None:
        raise ScriptError(f"no brief content item {wanted}", code="not_found")
    if str(item.get("kind") or "") != KIND_BRIEF:
        raise ScriptError(f"{wanted} is not a brief content item")
    if brief_version in (None, ""):
        version = store.current_version(wanted)
        if version is None:
            raise ScriptError(f"{wanted} has no content version to generate from")
    else:
        try:
            number = int(brief_version)
        except (TypeError, ValueError) as exc:
            raise ScriptError("brief_version must be an integer") from exc
        if number < 1:
            raise ScriptError("brief_version must be at least 1")
        version = next((v for v in store.versions(wanted) if int(v.get("version") or 0) == number), None)
        if version is None:
            raise ScriptError(f"no version {number} of {wanted}", code="not_found")
    number = int(version.get("version") or 0)
    content = {
        "headline": str(version.get("headline") or ""),
        "lead": str(version.get("lead") or ""),
        "what_happened": str(version.get("what_happened") or ""),
        "body": str(version.get("body") or ""),
        "why_it_matters": str(version.get("why_it_matters") or ""),
        "key_points": list(version.get("key_points") or []),
        "caveats": list(version.get("caveats") or []),
    }
    return item, content, number


def _summary_fields(
    fmt: str, payload: dict[str, Any], text: str, brief: dict[str, Any]
) -> dict[str, Any]:
    """Map a validated format payload onto the content_versions summary columns."""
    headline = str(
        payload.get("headline")
        or payload.get("title")
        or payload.get("subject")
        or brief.get("headline")
        or ""
    )[:200]
    lead = str(
        payload.get("standfirst")
        or payload.get("hook")
        or payload.get("caption")
        or payload.get("preheader")
        or payload.get("text")
        or (payload.get("posts") or [""])[0]
        or ""
    )[:600]
    key_points: list[str] = []
    craw = payload.get("key_points")
    if isinstance(craw, list):
        key_points = [str(point) for point in craw][:20]
    caveats: list[str] = []
    ccraw = payload.get("caveats")
    if isinstance(ccraw, list):
        caveats = [str(item) for item in ccraw][:20]
    return {
        "headline": headline,
        "lead": lead,
        "body": text,
        "why_it_matters": str(payload.get("why_it_matters") or ""),
        "key_points_json": key_points,
        "caveats_json": caveats,
        "source_article_ids_json": [],
    }


def _item_title(fmt: str, payload: dict[str, Any], brief: dict[str, Any]) -> str:
    label = formats.FORMAT_LABELS.get(fmt, fmt)
    headline = str(
        payload.get("headline")
        or payload.get("title")
        or payload.get("subject")
        or brief.get("headline")
        or ""
    ).strip()
    if headline:
        return f"{label} — {headline}"[:240]
    return label


def _link_campaign(
    conn: sqlite3.Connection, campaign_id: str, item_id: str, version: int, *, actor: str
) -> None:
    """Pin this item at ``version`` in the campaign's ``content_refs``.

    Appending or replacing the ref is a material change to what an approval froze, and
    :func:`campaigns.update_campaign_detail` invalidates any active approval and sends an
    APPROVED campaign back to the approval queue. Stored versions are never touched.
    """
    campaign = campaigns.get_campaign(conn, campaign_id)
    if campaign is None:
        raise ScriptError(f"no campaign {campaign_id}", code="not_found")
    detail = campaign.get("detail") or {}
    refs = detail.get("content_refs")
    existing: list[dict[str, Any]] = []
    if isinstance(refs, list):
        for ref in refs:
            if isinstance(ref, dict) and str(ref.get("item_id") or "").strip():
                existing.append(
                    {"item_id": str(ref["item_id"]).strip(), "version": int(ref.get("version") or 0)}
                )
    replaced = False
    for ref in existing:
        if ref["item_id"] == item_id:
            ref["version"] = int(version)
            replaced = True
    if not replaced:
        existing.append({"item_id": item_id, "version": int(version)})
    campaigns.update_campaign_detail(
        conn,
        campaign_id,
        {"content_refs": existing[-100:]},
        actor=actor,
        action="editorial.campaign.script_linked",
        invalidate_reason=f"script {item_id} version {version} linked to the campaign",
    )


def generate_script(
    conn: sqlite3.Connection,
    brief_item_id: str,
    fmt: str,
    *,
    brief_version: int | None = None,
    topic_id: str = "",
    campaign_id: str = "",
    actor: str = "owner",
) -> dict[str, Any]:
    """Generate one format from the brief (and its dossier) and append it as a new version.

    Deterministic and offline: :func:`lexbrief.studio.formats.generate_draft` reads only the
    brief's stored text and the research dossier, and validates the result against the format
    contract before anything is written. Calling this again for the same brief and format
    appends a new version — earlier versions are left exactly as they were.
    """
    clean_fmt = str(fmt or "").strip()
    if clean_fmt not in formats.FORMATS:
        raise ScriptError(
            f"unknown format {clean_fmt!r}; expected one of {', '.join(formats.FORMATS)}"
        )
    brief_item, brief, brief_number = _brief_content(conn, brief_item_id, brief_version)
    brief_item_id = str(brief_item["item_id"])

    item_id = script_item_id(brief_item_id, clean_fmt)
    store = ContentStore(conn)
    existing = store.get(item_id)
    previous_env = _envelope(store.current_version(item_id) or {}) if existing is not None else {}
    previous_from = (
        previous_env.get("generated_from")
        if isinstance(previous_env.get("generated_from"), dict)
        else {}
    )

    clean_topic = str(topic_id or "").strip() or str(previous_from.get("topic_id") or "")
    clean_campaign = str(campaign_id or "").strip() or str(
        previous_from.get("campaign_id") or ""
    )
    if clean_campaign and campaigns.get_campaign(conn, clean_campaign) is None:
        if str(campaign_id or "").strip():
            raise ScriptError(f"no campaign {clean_campaign}", code="not_found")
        clean_campaign = ""

    dossier: dict[str, Any] | None = None
    if clean_topic:
        dossier = dossier_module.build_dossier(conn, clean_topic)
        if dossier is None:
            if str(topic_id or "").strip():
                raise ScriptError(f"no topic {clean_topic}", code="not_found")
            clean_topic = ""

    brief_brief_id = str(brief_item.get("brief_id") or "")
    if brief_brief_id:
        # A fresh brief may carry extraction context not yet lifted into the ledger; lifting
        # it here is the same best-effort step the generator and approval gate use, and it
        # is what the claim coverage map below is computed from.
        try:
            claims_auto.ensure_brief_claims(conn, brief_brief_id)
        except (ValueError, sqlite3.Error):
            pass

    try:
        payload = formats.generate_draft(clean_fmt, brief, dossier)
        text = formats.render_draft(clean_fmt, payload)
    except formats.FormatError as exc:
        raise ScriptError(str(exc), code="invalid_request", errors=exc.errors) from exc

    envelope = {
        "format": clean_fmt,
        "payload": payload,
        "generated_from": {
            "brief_item_id": brief_item_id,
            "brief_version": brief_number,
            "brief_brief_id": brief_brief_id,
            "topic_id": clean_topic,
            "campaign_id": clean_campaign,
        },
        "origin": "generated",
        "generator": GENERATOR,
        "edit": None,
    }
    fields = _summary_fields(clean_fmt, payload, text, brief)
    fields["what_happened"] = json.dumps(envelope, ensure_ascii=False, sort_keys=True)

    try:
        if existing is None:
            store.create(
                kind=KIND_FOR_FORMAT[clean_fmt],
                domain=str((dossier or {}).get("pillar_slug") or ""),
                title=_item_title(clean_fmt, payload, brief),
                state=lifecycle.DRAFTING,
                item_id=item_id,
                reason=f"script generated from {brief_item_id} by {GENERATOR}",
                actor=actor,
            )
        version = store.add_version(
            item_id,
            author="agent",
            model="",
            prompt_version=PROMPT_PREFIX + clean_fmt,
            **fields,
        )
    except ContentError as exc:
        raise ScriptError(str(exc), code="conflict") from exc

    if clean_campaign:
        _link_campaign(conn, clean_campaign, item_id, version, actor=actor)

    audit.record(
        conn,
        "editorial.script.generated",
        actor=actor,
        entity_type="content_item",
        entity_id=item_id,
        detail={
            "format": clean_fmt,
            "version": int(version),
            "brief_item_id": brief_item_id,
            "brief_version": brief_number,
            "topic_id": clean_topic,
            "campaign_id": clean_campaign,
            "chars": len(text),
        },
    )
    if conn.in_transaction:
        conn.commit()
    return get_script(conn, item_id)


def edit_script(
    conn: sqlite3.Connection,
    item_id: str,
    text: str,
    *,
    note: str = "",
    actor: str = "owner",
) -> dict[str, Any]:
    """Save an editor's text as a new version. Earlier versions are never modified."""
    current = get_script(conn, item_id)
    clean_text = str(text or "").strip()
    if not clean_text:
        raise ScriptError("an edit needs the full script text")
    if len(clean_text) > _MAX_EDIT_CHARS:
        raise ScriptError(f"a script edit is limited to {_MAX_EDIT_CHARS} characters")
    clean_note = str(note or "").strip()
    if len(clean_note) > _MAX_NOTE_CHARS:
        raise ScriptError(f"an edit note is limited to {_MAX_NOTE_CHARS} characters")
    if clean_text == str(current["text"] or "").strip():
        raise ScriptError(
            f"the edit is identical to version {current['current_version']}; nothing was saved"
        )
    fmt = current["format"]
    envelope = dict(current["envelope"])
    envelope["format"] = fmt
    envelope["origin"] = "editor_edit"
    envelope["generator"] = GENERATOR
    envelope["edit"] = {
        "base_version": int(current["current_version"]),
        "note": clean_note,
        "edited_at": _utc_now(),
    }
    store = ContentStore(conn)
    previous = store.current_version(str(current["item_id"])) or {}
    fields = {
        "headline": str(previous.get("headline") or ""),
        "lead": str(previous.get("lead") or ""),
        "what_happened": json.dumps(envelope, ensure_ascii=False, sort_keys=True),
        "body": clean_text,
        "why_it_matters": str(previous.get("why_it_matters") or ""),
        "key_points_json": list(previous.get("key_points") or []),
        "caveats_json": list(previous.get("caveats") or []),
        "source_article_ids_json": list(previous.get("source_article_ids") or []),
    }
    try:
        version = store.add_version(
            str(current["item_id"]),
            author=actor or "owner",
            model="",
            prompt_version=PROMPT_PREFIX + fmt,
            **fields,
        )
    except ContentError as exc:
        raise ScriptError(str(exc), code="conflict") from exc
    audit.record(
        conn,
        "editorial.script.edited",
        actor=actor,
        entity_type="content_item",
        entity_id=str(current["item_id"]),
        detail={
            "format": fmt,
            "version": int(version),
            "base_version": int(current["current_version"]),
            "chars": len(clean_text),
            "note": clean_note,
        },
    )
    if conn.in_transaction:
        conn.commit()
    return get_script(conn, str(current["item_id"]))


def _utc_now() -> str:
    from lexbrief.sysinfo import utc_now

    return utc_now()


# -- comparison -------------------------------------------------------------


def _diff_rows(left: str, right: str) -> tuple[list[dict[str, Any]], dict[str, int]]:
    left_lines = str(left or "").splitlines()
    right_lines = str(right or "").splitlines()
    rows: list[dict[str, Any]] = []
    stats = {"same": 0, "changed": 0, "added": 0, "removed": 0}
    matcher = difflib.SequenceMatcher(None, left_lines, right_lines, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for offset in range(i2 - i1):
                rows.append(
                    {
                        "kind": "same",
                        "left_no": i1 + offset + 1,
                        "right_no": j1 + offset + 1,
                        "left": left_lines[i1 + offset],
                        "right": right_lines[j1 + offset],
                    }
                )
                stats["same"] += 1
        elif tag == "replace":
            span = max(i2 - i1, j2 - j1)
            for offset in range(span):
                li = i1 + offset
                rj = j1 + offset
                has_left = li < i2
                has_right = rj < j2
                rows.append(
                    {
                        "kind": "changed" if (has_left and has_right) else ("removed" if has_left else "added"),
                        "left_no": li + 1 if has_left else None,
                        "right_no": rj + 1 if has_right else None,
                        "left": left_lines[li] if has_left else "",
                        "right": right_lines[rj] if has_right else "",
                    }
                )
                if has_left and has_right:
                    stats["changed"] += 1
                elif has_left:
                    stats["removed"] += 1
                else:
                    stats["added"] += 1
        elif tag == "delete":
            for li in range(i1, i2):
                rows.append(
                    {
                        "kind": "removed",
                        "left_no": li + 1,
                        "right_no": None,
                        "left": left_lines[li],
                        "right": "",
                    }
                )
                stats["removed"] += 1
        elif tag == "insert":
            for rj in range(j1, j2):
                rows.append(
                    {
                        "kind": "added",
                        "left_no": None,
                        "right_no": rj + 1,
                        "left": "",
                        "right": right_lines[rj],
                    }
                )
                stats["added"] += 1
    return rows, stats


def diff_versions(
    conn: sqlite3.Connection,
    item_id: str,
    from_version: int,
    to_version: int,
    *,
    context: int = 0,
) -> dict[str, Any]:
    """Side-by-side comparison of two stored versions of one script.

    ``context`` is accepted for callers that want the unified text with surrounding lines;
    the structured rows always carry every differing line and every unchanged line between
    them, so the panel can render the two columns directly.
    """
    current = get_script(conn, item_id)
    try:
        left_number = int(from_version)
        right_number = int(to_version)
    except (TypeError, ValueError) as exc:
        raise ScriptError("version numbers must be integers") from exc
    store = ContentStore(conn)
    stored = {int(v.get("version") or 0): v for v in store.versions(str(current["item_id"]))}
    for wanted in (left_number, right_number):
        if wanted not in stored:
            raise ScriptError(
                f"no version {wanted} of {current['item_id']} (stored: "
                f"{', '.join(str(n) for n in sorted(stored)) or 'none'})",
                code="not_found",
            )
    left = str(stored[left_number].get("body") or "")
    right = str(stored[right_number].get("body") or "")
    rows, stats = _diff_rows(left, right)
    unified_lines = list(
        difflib.unified_diff(
            left.splitlines(),
            right.splitlines(),
            fromfile=f"version {left_number}",
            tofile=f"version {right_number}",
            lineterm="",
            n=max(0, int(context)),
        )
    )
    identical = left == right
    return {
        "item_id": str(current["item_id"]),
        "format": current["format"],
        "format_label": current["format_label"],
        "from_version": left_number,
        "to_version": right_number,
        "identical": identical,
        "rows": rows,
        "stats": stats,
        "unified": "\n".join(unified_lines),
    }


# -- claim coverage ---------------------------------------------------------


def _normalise(value: Any) -> str:
    text = (
        str(value or "")
        .replace("\u2019", "'")
        .replace("\u2018", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
    )
    return re.sub(r"\s+", " ", text).strip().lower()


def _claim_in_text(text_norm: str, claim_text: Any) -> bool:
    needle = _normalise(claim_text).strip("\"'").rstrip(".")
    if len(needle) < 3:
        return False
    return needle in text_norm


def claim_coverage(
    conn: sqlite3.Connection, item_id: str, *, version: int | None = None
) -> dict[str, Any]:
    """Which ledger claims of the source brief this script version supports, needs reviewed
    on, or omitted for inadequate evidence.

    Computed live from ``evidence_claims`` for the brief content item and the script's stored
    text; nothing is cached. ``counts`` always sums to ``total`` == the number of ledger
    claims for the brief (``matches_ledger``).
    """
    script = get_script(conn, item_id)
    brief_item_id = str(script["brief_item_id"] or "")
    if not brief_item_id:
        raise ScriptError(f"{script['item_id']} does not record the brief it was generated from")
    store = ContentStore(conn)
    if version in (None, ""):
        chosen = store.current_version(script["item_id"])
    else:
        try:
            number = int(version)
        except (TypeError, ValueError) as exc:
            raise ScriptError("version must be an integer") from exc
        chosen = next(
            (v for v in store.versions(script["item_id"]) if int(v.get("version") or 0) == number),
            None,
        )
        if chosen is None:
            raise ScriptError(f"no version {number} of {script['item_id']}", code="not_found")
    if chosen is None:
        raise ScriptError(f"no script {script['item_id']}", code="not_found")
    text_norm = _normalise(chosen.get("body") or "")
    ledger = EvidenceLedger(conn)
    claims = ledger.claims_for(brief_item_id)
    groups: dict[str, list[dict[str, Any]]] = {bucket: [] for bucket in COVERAGE_BUCKETS}
    for claim in claims:
        status = str(claim.get("status") or ledger_module.STATUS_UNVERIFIED)
        used = _claim_in_text(text_norm, claim.get("text"))
        verified = status == ledger_module.STATUS_VERIFIED
        if used and verified:
            bucket = "supported"
        elif used:
            bucket = "requires_review"
        elif not verified:
            bucket = "omitted"
        else:
            bucket = "verified_not_used"
        entry = {
            "claim_id": str(claim.get("claim_id") or ""),
            "text": str(claim.get("text") or ""),
            "kind": str(claim.get("kind") or ""),
            "status": status,
            "bucket": bucket,
            "used": used,
        }
        groups[bucket].append(entry)
    counts = {bucket: len(groups[bucket]) for bucket in COVERAGE_BUCKETS}
    total = sum(counts.values())
    return {
        "item_id": script["item_id"],
        "version": int(chosen.get("version") or 0),
        "brief_item_id": brief_item_id,
        "buckets": groups,
        "counts": counts,
        "labels": dict(COVERAGE_LABELS),
        "total": total,
        "ledger_total": len(claims),
        "matches_ledger": total == len(claims),
    }
