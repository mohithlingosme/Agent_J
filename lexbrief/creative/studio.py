"""The creative studio: a stored brief in, registered cards out.

This is the only module in :mod:`lexbrief.creative` that both draws and writes. :mod:`~lexbrief.creative.templates`
composes an SVG from fields a piece actually holds, :mod:`~lexbrief.creative.render` turns an SVG into a PNG
with the local browser, and :mod:`~lexbrief.creative.library` keeps the rows true — this one decides which
templates a piece gets, in which order, and what happens when a step in that chain cannot be done.

Two things it deliberately does not do:

* **It does not call the model.** Every word on a card comes from a ``briefs`` or ``content_versions`` row
  that is already stored, so making pictures never takes the single inference slot or competes with a brief
  for RAM. If the text is not good enough to put on a card as written, that is an editing decision the owner
  makes in the panel, not something a second generation pass quietly fixes.
* **It does not publish or upload anything.** A rendered card is a file in ``data\\media`` with a row pointing
  at it. Putting it on Instagram is §24's manual step, done by the owner.

Every plan and every report carries ``cost_inr: 0.0``, because the only engine wired up here is the one
installed on this laptop.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Mapping, Sequence

from lexbrief.creative import library, templates
from lexbrief.creative import render as rendering
from lexbrief.sysinfo import utc_now


class StudioError(Exception):
    """Nothing to draw from, an unknown template, or a card the owner has to be told about."""


#: The three sizes the channels actually take, in the order an operator wants them: a header for the
#: site, a square for the feed, a vertical for stories. ``quote`` and ``chart`` are opt-in because
#: they need fields a piece may not have.
DEFAULT_TEMPLATES: tuple[str, ...] = ("wide", "square", "story")

#: Which slot each template fills, so two templates cannot compete for one ``selected`` row.
ROLE_BY_TEMPLATE: dict[str, str] = {
    "wide": "featured",
    "square": "square",
    "story": "story",
    "quote": "carousel",
    "chart": "chart",
}


def _first_of(row: Mapping[str, Any], *keys: str) -> str:
    for key in keys:
        value = str(row.get(key) or "").strip()
        if value:
            return value
    return ""


def _json_list(value: object) -> list[Any]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return [value] if value.strip() else []
    if isinstance(value, (list, tuple)):
        return list(value)
    return [] if value is None else [value]


def _string_list(value: Sequence[Any]) -> list[str]:
    """Flatten a stored list into sentences: a string stays, a mapping contributes its text.

    Key points and caveats were written by the extractor, which has produced both a bare sentence and
    a ``{"point": …}`` shape across prompt versions. Normalising here means every downstream reader —
    a card footer, a storyboard scene — sees the same thing without each re-guessing the shape.
    """
    out: list[str] = []
    for item in value:
        if isinstance(item, Mapping):
            text = _first_of(item, "text", "point", "value", "claim", "note", "quote")
        else:
            text = str(item or "").strip()
        if text:
            out.append(text[:600])
    return out


def source_line(conn: Any, event_id: str) -> str:
    """The outlet named by the stored sources — read from ``event_sources``, never assumed.

    Two sources on an event give ``"LiveLaw +1 more"``, which is a fact about the cluster rather than a
    claim that the second outlet said anything the first did not.
    """
    if not event_id:
        return ""
    # Ordered by first appearance, not by name: ``source_urls`` lists the cluster the same way, and a
    # card that names "barandbench" while the pack's first link is the LiveLaw report makes the piece
    # contradict its own sources. GROUP BY (rather than DISTINCT) so the ordering column can be the
    # earliest ``added_at`` for each outlet.
    rows = conn.execute(
        "SELECT source FROM event_sources WHERE event_id = ? AND source <> ''"
        " GROUP BY TRIM(source) ORDER BY MIN(added_at), MIN(rowid) LIMIT 4",
        (event_id,),
    ).fetchall()
    names = [str(row[0]).strip() for row in rows if str(row[0] or "").strip()]
    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    return f"{names[0]} +{len(names) - 1} more"


def source_urls(conn: Any, event_id: str, *, limit: int = 3) -> list[dict[str, str]]:
    rows = conn.execute(
        "SELECT source, url, title FROM event_sources WHERE event_id = ? ORDER BY added_at LIMIT ?",
        (event_id, int(limit)),
    ).fetchall()
    return [
        {
            "source": str(row["source"] or ""),
            "url": str(row["url"] or ""),
            "title": str(row["title"] or ""),
        }
        for row in rows
    ]


def values_for_item(
    conn: Any, *, item_id: str = "", brief_id: str = ""
) -> dict[str, Any]:
    """The drawable fields of one piece, hydrated from what is actually stored.

    Returns the brief's text plus the extractor's ``numbers`` and ``quotes`` from ``context_json``, so a
    chart card has real figures and a quote card has real words. A piece with no headline and no body
    yields an empty mapping — and :func:`plan_cards` then reports that rather than drawing something.
    """
    if not item_id and not brief_id:
        raise StudioError("name an item or a brief to make cards for")
    if item_id:
        row = conn.execute(
            """
            SELECT i.item_id, i.brief_id, i.event_id, i.kind, i.domain, i.state, i.slug,
                   b.headline, b.lead, b.body, b.what_happened, b.why_it_matters,
                   b.key_points_json, b.caveats_json, b.context_json, b.source_count,
                   b.status AS brief_status, b.publish_status
            FROM content_items i
            LEFT JOIN briefs b ON b.brief_id = i.brief_id
            WHERE i.item_id = ?
            """,
            (item_id,),
        ).fetchone()
    else:
        row = conn.execute(
            """
            SELECT i.item_id, b.brief_id, b.event_id, i.kind, i.domain, i.state, i.slug,
                   b.headline, b.lead, b.body, b.what_happened, b.why_it_matters,
                   b.key_points_json, b.caveats_json, b.context_json, b.source_count,
                   b.status AS brief_status, b.publish_status
            FROM briefs b
            LEFT JOIN content_items i ON i.brief_id = b.brief_id
            WHERE b.brief_id = ?
            """,
            (brief_id,),
        ).fetchone()
    if row is None:
        raise StudioError(
            f"no content item for {item_id or brief_id}. Cards are made from stored pieces, so the"
            " piece has to exist first."
        )
    piece = dict(row)
    try:
        context = json.loads(piece.get("context_json") or "{}")
    except ValueError:
        # A brief written by an interrupted run can hold half a JSON document. Nothing downstream
        # should die over it: the extractor's figures are simply unavailable, and the cards that
        # need them will say so.
        context = {}
    if not isinstance(context, dict):
        context = {}
    # A version-only piece (a content kind with no brief row) still has text worth drawing.
    version = {}
    if not _first_of(piece, "headline", "title") and piece.get("item_id"):
        found = conn.execute(
            "SELECT * FROM content_versions WHERE item_id = ? ORDER BY version DESC LIMIT 1",
            (piece["item_id"],),
        ).fetchone()
        version = dict(found) if found is not None else {}
    headline = _first_of(piece, "headline", "title") or _first_of(version, "headline")
    numbers = _json_list(context.get("numbers"))
    if not numbers:
        # An older brief sometimes wrote its figures into the key points instead. Reading them from
        # there is still reading the piece, not computing anything.
        numbers = [item for item in _json_list(piece.get("key_points_json")) if _has_digit(item)]
    out = {
        "item_id": _first_of(piece, "item_id"),
        "brief_id": _first_of(piece, "brief_id"),
        "event_id": _first_of(piece, "event_id"),
        "domain": _first_of(piece, "domain"),
        "state": _first_of(piece, "state"),
        "slug": _first_of(piece, "slug"),
        "kind": _first_of(piece, "kind") or "brief",
        "headline": headline,
        "lead": _first_of(piece, "lead") or _first_of(version, "lead"),
        "what_happened": _first_of(piece, "what_happened") or _first_of(version, "what_happened"),
        "why_it_matters": _first_of(piece, "why_it_matters") or _first_of(version, "why_it_matters"),
        "body": _first_of(piece, "body") or _first_of(version, "body"),
        "numbers": [str(item) for item in numbers],
        "quotes": _json_list(context.get("quotes")),
        # The enumerated points and the stated caveats, as lists. Cards never needed them; the video
        # storyboard does, because a scene is one thought and these rows already hold thoughts split
        # out. Reading them here is reading the piece — nothing downstream invents an outline.
        "key_points": _string_list(_json_list(piece.get("key_points_json"))),
        "caveats": _string_list(_json_list(piece.get("caveats_json"))),
        "source_count": int(piece.get("source_count") or 0),
        "brief_status": _first_of(piece, "brief_status"),
        "publish_status": _first_of(piece, "publish_status"),
        "source_line": source_line(conn, _first_of(piece, "event_id")),
    }
    out["drawable"] = bool(out["headline"] or out["lead"] or out["why_it_matters"] or out["numbers"])
    return out


def _has_digit(value: object) -> bool:
    return any(ch.isdigit() for ch in str(value or ""))


# --------------------------------------------------------------------------
# planning
# --------------------------------------------------------------------------


def plan_cards(
    conn: Any,
    *,
    item_id: str = "",
    brief_id: str = "",
    template_names: Sequence[str] | None = None,
    settings: Any = None,
    scale: float = 1.0,
) -> dict[str, Any]:
    """What would be made, and whether this machine could make it right now — without doing it.

    Each entry is one template with its slot, its pixel size, the fields used, what was omitted and why,
    the path it would be written to and whether a row already exists there. The engine facts come once,
    from :func:`lexbrief.creative.render.probe`, so a report says "chromium is here" rather than implying
    a renderer the laptop does not have.
    """
    names = list(template_names or DEFAULT_TEMPLATES)
    piece = values_for_item(conn, item_id=item_id, brief_id=brief_id)
    engine = rendering.probe(settings=settings)
    cards: list[dict[str, Any]] = []
    for name in names:
        try:
            tpl = templates.template(name)
        except templates.TemplateError as exc:
            cards.append(
                {
                    "template": name,
                    "status": "refused",
                    "detail": str(exc),
                    "registered": False,
                    "selected": False,
                }
            )
            continue
        role = ROLE_BY_TEMPLATE.get(tpl.id, "other")
        asset_id = library.card_identity(item_id=piece["item_id"], role=role, template_name=tpl.id)
        destination = library.path_for_asset(
            item_id=piece["item_id"], asset_id=asset_id, kind="png", settings=settings
        )
        entry: dict[str, Any] = {
            "template": tpl.id,
            "label": tpl.label,
            "role": role,
            "aspect": tpl.aspect,
            "size": [tpl.width, tpl.height],
            "pixels": f"{tpl.width}x{tpl.height}",
            "asset_id": asset_id,
            "path": str(destination),
            "exists": destination.is_file(),
            "svg_bytes": 0,
            "used": [],
            "omitted": [],
            "fit": {},
            "status": library.STATUS_READY,
            "detail": "",
            "cost_inr": 0.0,
            # Present on every entry, however it ends: a card that was refused or skipped still has a
            # ledger answer to give, and a report that reads entry["registered"] should not have to
            # know which branch produced the row.
            "registered": False,
            "selected": False,
        }
        if not piece["drawable"]:
            # The docstring's promise, made real: a piece with no headline, no lead and no figures is
            # reported rather than drawn. A kicker over an empty canvas is exactly the decorative
            # placeholder §28 forbids, and it would be registered as a card for a story that has none.
            entry["status"] = "skipped"
            entry["detail"] = (
                f"nothing to draw for {piece['item_id'] or piece['brief_id']}: the stored piece has"
                " no headline, no lead and no figures. Write or fix the brief first."
            )
            cards.append(entry)
            continue
        try:
            drawn = _draw(piece, tpl.id, role=role)
        except templates.TemplateError as exc:
            entry["status"] = "skipped"
            entry["detail"] = str(exc)
            cards.append(entry)
            continue
        planned = rendering.render_plan(drawn, settings=settings)
        entry.update(
            {
                "svg_bytes": planned["svg_bytes"],
                "used": drawn.used,
                "omitted": drawn.omitted,
                "fit": drawn.fit,
                "alt": templates.alt_text(drawn, piece["headline"]),
            }
        )
        # A card that cannot be drawn now is still a card worth planning: the reason is reported and the
        # owner decides whether to free memory or run later. "deferred", never "pretended".
        if planned["status"] != library.STATUS_READY:
            entry["status"] = planned["status"]
            entry["detail"] = planned["detail"]
        elif entry["exists"]:
            entry["status"] = "already_rendered"
            entry["detail"] = "the addressed file exists; re-rendering replaces it"
        stored = library.get_asset(conn, asset_id)
        entry["registered"] = bool(stored)
        entry["selected"] = bool(stored and stored["selected"])
        cards.append(entry)
    return {
        "item": piece,
        "engine": engine,
        "cards": cards,
        "media_root": str(library.media_root(settings)),
        "requested": names,
        "cost_inr": 0.0,
        "planned_at": utc_now(),
    }


def _draw(piece: Mapping[str, Any], template_name: str, *, role: str = "") -> templates.Card:
    """Compose one card from the hydrated piece, with the source line the event actually has."""
    values = templates.values_from_brief(
        {
            "headline": piece.get("headline"),
            "domain": piece.get("domain"),
            "lead": piece.get("lead"),
            "why_it_matters": piece.get("why_it_matters"),
            "numbers": piece.get("numbers") or [],
            "quotes": piece.get("quotes") or [],
        },
        template_name=template_name,
        source_line=str(piece.get("source_line") or ""),
    )
    return templates.card(values, template_name=template_name)


# --------------------------------------------------------------------------
# making
# --------------------------------------------------------------------------


def make_cards(
    conn: Any,
    *,
    item_id: str = "",
    brief_id: str = "",
    template_names: Sequence[str] | None = None,
    settings: Any = None,
    apply: bool = False,
    scale: float = 1.0,
    select: bool = True,
    screenshot: Any = None,
    timeout_ms: int = 15000,
    now: str = "",
) -> dict[str, Any]:
    """Render and register the default (or named) cards for one piece.

    ``apply=False`` is :func:`plan_cards` — nothing is written and no browser starts. With ``apply=True``
    each card is drawn, rendered to its addressed path and registered with the template's own fit report
    as provenance. A card that fails to compose is reported as ``skipped`` with the template's reason; a
    card that fails to render is registered as a non-``ready`` attempt, because §28 wants the failure on
    the record rather than a silent gap.

    ``select=True`` claims the slot only when nothing is selected for it yet. It never replaces a card the
    owner already chose.
    """
    if not apply:
        out = plan_cards(
            conn,
            item_id=item_id,
            brief_id=brief_id,
            template_names=template_names,
            settings=settings,
            scale=scale,
        )
        out["applied"] = False
        return out

    plan = plan_cards(
        conn,
        item_id=item_id,
        brief_id=brief_id,
        template_names=template_names,
        settings=settings,
        scale=scale,
    )
    stamp = _now(now)
    piece = plan["item"]
    results: list[dict[str, Any]] = []
    for entry in plan["cards"]:
        record = dict(entry)
        if record["status"] in ("refused", "skipped"):
            # The plan already decided this card cannot be made — an unknown template, or a piece with
            # nothing to draw — so no browser starts and no row is filed for it.
            record["action"] = record["status"]
            results.append(record)
            continue
        name = record["template"]
        try:
            drawn = _draw(piece, name)
        except templates.TemplateError as exc:
            record.update({"status": "skipped", "detail": str(exc), "action": "skipped"})
            results.append(record)
            continue
        destination = Path(record["path"])
        # The declared size goes to the renderer and ``scale`` travels with it: multiplying here would
        # ask the browser for a square of the ratio and give it a page already squared.
        outcome = rendering.render_svg(
            drawn.svg,
            destination,
            width=int(drawn.width),
            height=int(drawn.height),
            scale=scale,
            settings=settings,
            screenshot=screenshot,
            timeout_ms=timeout_ms,
        )
        asset = library.register_asset(
            conn,
            destination,
            item_id=piece["item_id"],
            role=record["role"],
            asset_id=record["asset_id"],
            provider="local-graphics",
            provider_state=outcome.status,
            prompt="",
            model=drawn.template,
            # Not a rights claim about somebody else's work: this file was drawn here, from this
            # item's own stored text, with no third-party picture in it. Saying so is what makes
            # the outstanding-review list readable instead of three rows of "unstated".
            licence=LOCAL_LICENCE,
            status=outcome.status,
            error="" if outcome.ok else outcome.detail,
            rights_reviewed=False,
            allow_missing=not outcome.ok,
            detail={
                "template": drawn.template,
                "palette": drawn.palette,
                "used": drawn.used,
                "omitted": drawn.omitted,
                "fit": drawn.fit,
                "alt": record.get("alt", ""),
                "engine": outcome.engine,
                "seconds": outcome.seconds,
                "scale": float(scale) or 1.0,
                "declared": [drawn.width, drawn.height],
                "item_state": piece.get("state", ""),
                "brief_id": piece.get("brief_id", ""),
            },
            settings=settings,
            now=stamp,
        )
        chosen = None
        if outcome.ok and select and not asset["selected"]:
            already = library.selected_for(conn, piece["item_id"], record["role"])
            if already is None:
                chosen = library.select_asset(
                    conn, asset["asset_id"], now=stamp, reason="first ready card for this slot"
                )
        record.update(
            {
                "action": outcome.status,
                "status": outcome.status,
                "detail": outcome.detail or record.get("detail", ""),
                "asset_id": asset["asset_id"],
                "path": asset["path"],
                "bytes": asset["bytes"],
                "width": asset["width"],
                "height": asset["height"],
                "selected": bool(asset["selected"]),
                "seconds": outcome.seconds,
                "engine": outcome.engine,
                "cost_inr": 0.0,
            }
        )
        record["newly_selected"] = bool(chosen)
        results.append(record)
    ready = sum(1 for r in results if r.get("status") == library.STATUS_READY)
    return {
        "applied": True,
        "item": piece,
        "engine": plan["engine"],
        "cards": results,
        "ready": ready,
        "deferred": sum(1 for r in results if r.get("status") == library.STATUS_DEFERRED),
        "failed": sum(
            1 for r in results if r.get("status") in (library.STATUS_FAILED, library.STATUS_UNAVAILABLE)
        ),
        "skipped": sum(1 for r in results if r.get("status") in ("skipped", "refused")),
        "media_root": plan["media_root"],
        "made_at": stamp,
        "cost_inr": 0.0,
    }


def _now(value: str) -> str:
    return str(value or "").strip() or utc_now()


#: The order a social feed wants its pictures: the square the grid shows, the wide header, the
#: vertical story frame, then the two cards that need fields a piece may not hold.
PACK_TEMPLATES: tuple[str, ...] = ("square", "wide", "story", "quote", "chart")

#: What the local engine says about its own output. Not a claim about somebody else's work: these
#: files are drawn here, from this item's stored text, with no third-party picture in them.
LOCAL_LICENCE = "LexBrief original — drawn on this machine from this item's own stored text"

#: Formats a social pack is allowed to call a picture. The library also keeps audio, subtitles and video
#: rows for the later phases, and a pack that listed an ``mp4`` among its images would be exactly the
#: kind of claim §28 refuses.
PACK_IMAGE_KINDS: frozenset[str] = frozenset({"png", "jpg", "gif", "webp", "svg"})


def chosen_images(
    conn: Any,
    *,
    item_id: str = "",
    settings: Any = None,
) -> list[dict[str, Any]]:
    """The selected library rows for one piece that the studio did not draw itself.

    :func:`make_cards` marks its own first ready card per slot selected, so a plain "what is selected"
    query would hand :func:`pack_images` the very cards it is about to copy. Dropping
    ``provider="local-graphics"`` leaves the files a person supplied — an adopted browser generation, a
    photograph, a logo — and a person's choice outranks what the engine draws.

    Only a ``ready`` row comes back at all, and each entry says whether it is *usable* in a pack — a
    picture format whose file is really on disk. A choice that cannot be carried is returned with the
    reason instead of being dropped quietly: an owner who selected a photograph and gets four cards
    instead has to be told, or they post the wrong picture.
    """
    found: list[dict[str, Any]] = []
    for asset in library.list_assets(
        conn, item_id=item_id, status=library.STATUS_READY, selected_only=True
    ):
        if str(asset.get("provider") or "") == "local-graphics":
            continue  # a card this module is about to copy anyway
        path = Path(str(asset.get("path") or ""))
        kind = str(asset.get("kind") or "")
        if kind not in PACK_IMAGE_KINDS:
            reason = f"a {kind or 'unknown'} file is not a picture a pack can carry"
        elif not asset.get("file_exists") or not path.is_file():
            reason = "the row says ready, the file is not there"
        else:
            reason = ""
        found.append(
            dict(
                asset,
                resolved_path=str(path),
                usable=not reason,
                unusable_reason=reason,
            )
        )
    return found


def pack_images(
    conn: Any,
    *,
    item_id: str = "",
    brief_id: str = "",
    out_dir: Path | str,
    count: int = 4,
    settings: Any = None,
    scale: float = 1.0,
    screenshot: Any = None,
    now: str = "",
) -> dict[str, Any]:
    """Draw one piece's cards into a social pack folder, in the shape the pack already stores.

    This is how Phase 4's engine takes over the job the Perchance driver used to do. Nothing here
    calls a model or a website: the cards come from the same rows the panel draws, land on their
    addressed paths under ``data\\media`` with a ledger row each, and are then *copied* into
    ``out_dir`` so the folder the owner drags into the Instagram app is self-contained. The library
    row stays the record of the file; the pack copy is a convenience, and is named for its order.

    ``count`` is a ceiling, not a target. A quote card needs words and a chart card needs figures, so
    a piece with neither gets two files rather than four padded ones — §28's rule against decorative
    output, applied to a pack. Every card that did not make it is named in ``notes`` with the reason.

    An image the owner chose in the library — :func:`chosen_images` — is copied first, before any card,
    so "adopt my own picture" is a route that ends at the pack rather than at a row nobody reads. Its
    rights state travels with it and an outstanding review is said out loud in ``notes``, because the
    pack folder is what gets dragged into the app.
    """
    limit = max(1, min(int(count or 1), len(PACK_TEMPLATES)))
    made = make_cards(
        conn,
        item_id=item_id,
        brief_id=brief_id,
        template_names=list(PACK_TEMPLATES),
        settings=settings,
        apply=True,
        scale=scale,
        screenshot=screenshot,
        now=now,
    )
    destination = Path(str(out_dir))
    destination.mkdir(parents=True, exist_ok=True)
    images: list[dict[str, Any]] = []
    notes: list[str] = []
    carried: set[str] = set()
    filled: set[str] = set()

    for asset in chosen_images(conn, item_id=str(made["item"].get("item_id") or ""), settings=settings):
        source = Path(str(asset["resolved_path"]))
        asset_id = str(asset.get("asset_id") or "")
        if not asset["usable"]:
            notes.append(f"{asset_id}: chosen in the library, not carried — {asset['unusable_reason']}")
            continue
        if len(images) >= limit:
            # Named rather than dropped: a chosen photo that did not fit is information the owner needs
            # before posting, and "3 of 4 slots used" would read as if nothing was missing.
            notes.append(f"{asset_id}: selected, but the pack is already at its {limit}-image ceiling")
            continue
        target = destination / f"{len(images) + 1:02d}{source.suffix.lower() or '.png'}"
        shutil.copyfile(source, target)
        carried.add(asset_id)
        filled.add(str(asset.get("role") or ""))
        images.append(
            {
                "name": target.name,
                "path": str(target),
                "index": len(images) + 1,
                "width": int(asset.get("width") or 0),
                "height": int(asset.get("height") or 0),
                "bytes": target.stat().st_size,
                "style": str(asset.get("provider") or "manual"),
                "source": str(asset.get("provider") or "manual"),
                "template": "",
                "role": str(asset.get("role") or ""),
                # No declared shape: the owner's file is what it is, and judging a photograph against a
                # template's aspect would invent a defect. See :func:`lexbrief.social.instagram._image_checks`.
                "expected": [],
                "asset_id": asset_id,
                "original": str(source),
                "alt": str((asset.get("detail") or {}).get("alt") or ""),
                "licence": str(asset.get("licence") or ""),
                "rights_reviewed": bool(asset.get("rights_reviewed")),
            }
        )
        if not asset.get("rights_reviewed"):
            notes.append(
                f"{target.name}: the owner's own file with its rights review still outstanding —"
                r" state it with scripts\creative.cmd review --asset "
                f"{asset_id or '<asset_id>'} --licence <terms> before posting"
            )

    for record in made["cards"]:
        if len(images) >= limit:
            continue
        role = str(record.get("role") or "")
        if role and role in filled:
            # The owner put their own file in this slot, so the card drawn for it is not a second image
            # for the pack — it is the same slot, already filled.
            notes.append(f"{record.get('template')}: slot '{role}' is filled by a chosen library image")
            continue
        status = str(record.get("status") or "")
        if status != library.STATUS_READY:
            reason = str(record.get("detail") or "no reason recorded")
            notes.append(f"{record.get('template')}: {status} — {reason}")
            continue
        source = Path(str(record.get("path") or ""))
        if not source.is_file():
            notes.append(f"{record.get('template')}: the row says ready, the file is not there")
            continue
        if str(record.get("asset_id") or "") in carried:
            continue  # the owner's choice already filled this slot
        target = destination / f"{len(images) + 1:02d}{source.suffix or '.png'}"
        shutil.copyfile(source, target)
        images.append(
            {
                "name": target.name,
                "path": str(target),
                "index": len(images) + 1,
                "width": int(record.get("width") or 0),
                "height": int(record.get("height") or 0),
                "bytes": target.stat().st_size,
                "style": "local-graphics",
                "source": "local-graphics",
                "template": str(record.get("template") or ""),
                "role": str(record.get("role") or ""),
                # The shape the template declares, so the pack can tell a 9:16 story frame from a
                # square feed card instead of judging both against a square. See
                # :func:`lexbrief.social.instagram._image_checks`.
                "expected": [int(v) for v in (record.get("size") or []) if str(v).isdigit()],
                "asset_id": str(record.get("asset_id") or ""),
                "original": str(source),
                "alt": str(record.get("alt") or ""),
                "licence": LOCAL_LICENCE,
            }
        )
    if not images:
        notes.append(
            "no card could be drawn and no image was chosen for this piece, so the pack has no images."
            " The cards are made from stored text and real figures: fix the brief, render them in the"
            r" studio, or adopt your own picture with scripts\creative.cmd incoming --apply."
        )
    return {
        "images": images,
        "cards": made["cards"],
        "notes": notes,
        "ready": len(images),
        "item": made["item"],
        "engine": made["engine"],
        "made_at": made["made_at"],
        "out_dir": str(destination),
        "cost_inr": 0.0,
    }


def register_existing(
    conn: Any,
    *,
    paths: Sequence[Path | str],
    item_id: str = "",
    role: str = "other",
    provider: str = "local",
    model: str = "",
    prompt: str = "",
    licence: str = "",
    attribution: str = "",
    detail: Mapping[str, Any] | None = None,
    settings: Any = None,
    now: str = "",
) -> dict[str, Any]:
    """Put files that already exist into the library, without moving them.

    This is how the older social folders — a Perchance image already generated into ``data\\social``, a
    photo the owner took — become addressable assets. Registering in place is deliberate: moving a file a
    pack's ``metadata.json`` still points at would break the pack for the sake of tidiness.
    """
    stamp = _now(now)
    registered: list[dict[str, Any]] = []
    refused: list[dict[str, str]] = []
    for raw in paths:
        path = Path(str(raw))
        if not path.is_file():
            refused.append({"path": str(path), "detail": "no such file"})
            continue
        try:
            asset = library.register_asset(
                conn,
                path,
                item_id=item_id,
                role=role,
                provider=provider,
                provider_state="registered",
                model=model,
                prompt=prompt,
                licence=licence,
                attribution=attribution,
                detail=dict(detail or {}),
                settings=settings,
                now=stamp,
            )
        except library.LibraryError as exc:
            refused.append({"path": str(path), "detail": str(exc)[:200]})
            continue
        registered.append(
            {
                "asset_id": asset["asset_id"],
                "kind": asset["kind"],
                "bytes": asset["bytes"],
                "width": asset["width"],
                "height": asset["height"],
                "action": asset["action"],
            }
        )
    return {
        "registered": registered,
        "count": len(registered),
        "refused": refused,
        "role": role,
        "item_id": item_id,
        "cost_inr": 0.0,
    }


# --------------------------------------------------------------------------
# reporting
# --------------------------------------------------------------------------


def render_report(data: Mapping[str, Any]) -> str:
    """Plain text for ``scripts\\creative.cmd plan`` and ``make``."""
    item = data.get("item") or {}
    engine = data.get("engine") or {}
    lines = [
        f"Piece: {item.get('item_id', '')} — {item.get('headline') or item.get('slug') or 'untitled'}",
        f"State: {item.get('state', '')} · domain {item.get('domain', '') or '—'} ·"
        f" {item.get('source_count', 0)} source(s) · from {item.get('source_line') or 'unstated'}",
        (
            f"Renderer: {engine.get('engine', 'unknown')},"
            f" {'available' if engine.get('available') else 'not available'}"
            f" ({engine.get('reason') or engine.get('detail') or 'no detail'})"
        ),
        "",
    ]
    cards = data.get("cards") or []
    if not cards:
        lines.append("No cards requested.")
    for card in cards:
        size = card.get("size") or [card.get("width", 0), card.get("height", 0)]
        lines.append(
            f"  {card.get('template', '?'):<6} {size[0]}x{size[1]:<5}"
            f"  {card.get('role', ''):<9} {card.get('status', '')}"
        )
        if card.get("detail"):
            lines.append(f"         → {card['detail']}")
        if card.get("omitted"):
            lines.append(f"         omitted: {', '.join(str(o) for o in card['omitted'])}")
        fit = card.get("fit") or {}
        for slot in ("headline", "quote", "body"):
            facts = fit.get(slot)
            if isinstance(facts, dict):
                lines.append(
                    f"         {slot}: {facts.get('size', '?')}px over {facts.get('lines', '?')}"
                    f" line(s){', shortened' if facts.get('truncated') else ''}"
                )
        if fit.get("bars"):
            lines.append(f"         {fit['bars']} bar(s) on a zero baseline")
        if card.get("path"):
            lines.append(f"         {card['path']}")
    lines += [
        "",
        f"Media root: {data.get('media_root', '')}",
        f"Applied: {'yes' if data.get('applied') else 'no — this was a plan only'}",
        "Cost: ₹0. No model call, no upload, nothing posted.",
    ]
    return "\n".join(lines)


def render_gallery(data: Mapping[str, Any]) -> str:
    """The ``gallery.md`` written beside a set of rendered cards.

    A record of what the templates had to leave out is part of the output, not a debug note: an operator
    who sees a truncated headline on an Instagram card should be able to find out which fields were cut
    and why without re-running anything.
    """
    item = data.get("item") or {}
    lines = [
        f"# Creative assets — {item.get('headline') or item.get('item_id', '')}",
        "",
        f"- item: `{item.get('item_id', '')}` · brief: `{item.get('brief_id', '') or '—'}`",
        f"- made: {data.get('made_at') or data.get('planned_at', '')}",
        f"- state when made: {item.get('state', '')}",
        f"- sources: {item.get('source_count', 0)} · {item.get('source_line') or 'unstated'}",
        "",
        "| template | slot | size | status | used | omitted |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for card in data.get("cards") or []:
        size = "×".join(str(v) for v in (card.get("size") or [])) or "—"
        lines.append(
            f"| {card.get('template', '')} | {card.get('role', '')} | {size} | {card.get('status', '')}"
            f" | {', '.join(card.get('used') or []) or '—'}"
            f" | {', '.join(card.get('omitted') or []) or '—'} |"
        )
    lines += [
        "",
        "Every field above is text the stored brief already contains; nothing on these cards was written",
        "for the picture. Cost ₹0.",
    ]
    return "\n".join(lines) + "\n"
