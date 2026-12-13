"""The video project: one stored row per cut, and the pipeline that fills it in.

``storyboard``, ``frames`` and ``assembly`` each do one job well and forget it the moment they return.
Someone has to remember. This module is that someone: it owns ``video_projects`` and ``video_scenes``,
and it is the only place in the video layer that both reads the database and writes it.

Four promises hold it together.

* **A project is an address, not a scratch pad.** ``video_projects`` is keyed on
  ``(item_id, template)``, so asking for the same cut twice lands on the same row and the same media
  ids. That id is what makes §21's addressed files possible, and it is why a preview lives in
  ``data/reports/video/<project_id>/`` rather than in ``unassigned`` — a project without an address is
  a run nobody can find again.
* **The database records state; the piece supplies content.** ``video_scenes`` holds what is true now —
  the timing, the status, which frame file the scene resolved to. The words still come from the stored
  article, so a scene row can never drift into being a second source of text. ``stored_board`` re-joins
  them, which is how a redraw months later produces the same cut.
* **Each stage reports the machine's real answer.** The frames stage asks the renderer, the assembly
  stage asks :func:`lexbrief.video.tools.capabilities`. Neither is told that the tool exists. A row
  whose encoder is missing says ``unavailable`` and carries the owner's next step; it does not say
  ``failed`` as though an attempt had been made, and it does not say ``ready`` as though a film existed.
* **Nothing leaves this machine and nothing is published.** Frames are drawn locally, the command list
  is handed to the tool seam, and the finished file stays in ``data/media`` for the owner to decide
  about. Every structure carries ``cost_inr = 0.0``.

Rewriting a project's scenes is the one destructive thing here, and it is bounded: :func:`record_scenes`
replaces the rows for *its own* ``project_id``, which is what an idempotent re-run means. Files are never
deleted by this module — that is the library's :func:`lexbrief.creative.library.prune_assets`, which
asks first.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from lexbrief.creative import library
from lexbrief.creative import studio as creative_studio
from lexbrief.storage.migrations import deterministic_id
from lexbrief.sysinfo import utc_now
from lexbrief.video import assembly
from lexbrief.video import frames as frame_engine
from lexbrief.video import storyboard, tools


class VideoStudioError(Exception):
    """A project that cannot be read or written as asked — unknown id, missing item, bad format."""


# --------------------------------------------------------------------------
# the vocabulary of the two tables
# --------------------------------------------------------------------------

#: What the project has been through so far. Deliberately about the *cut*, not the article: an item can
#: be in ``editing`` while its video is ``planned``, and neither state may overwrite the other.
PROJECT_STATUSES: tuple[str, ...] = (
    "planned",      # the row exists; nothing has been boarded yet
    "storyboarded",  # scenes exist, timings exist, no pictures
    "framed",       # every scene the board asks for has a frame drawn
    "assembled",    # a film was claimed and its header agreed
    "blocked",      # a stage stopped and said why; the reason is in ``error``
    "deferred",     # nothing was wrong with the plan; the machine was not free to carry it out
)

#: Whether a film exists for this project. Mirrors the library's asset statuses so the two never disagree
#: about the same file.
RENDER_STATES: tuple[str, ...] = (
    "not_attempted",
    "planned",
    library.STATUS_READY,
    library.STATUS_FAILED,
    library.STATUS_DEFERRED,
    library.STATUS_UNAVAILABLE,
)

#: The stages :func:`run` knows, in the order they have to happen. Skipping ahead is allowed; going
#: backwards is not.
STAGES: tuple[str, ...] = ("storyboard", "frames", "preview", "assemble")

#: A manifest is stored in a TEXT column. This is generous for a board of ten scenes and a guard against
#: one bloating the row.
MANIFEST_LIMIT_BYTES = 400_000

#: Frame statuses the frames engine uses to describe the *batch* rather than the scene: a position that
#: was not asked for, and a position never reached because an earlier one stopped the run. Neither is
#: news about the picture, so neither is allowed to overwrite what ``video_scenes`` already knows.
BATCH_ONLY_STATUSES: frozenset[str] = frozenset({"not_requested", "not_attempted"})


def _text(value: object, limit: int = 400) -> str:
    return str(value if value is not None else "").strip()[:limit]


def _num(value: object) -> float:
    try:
        return round(float(value or 0.0), 3)
    except (TypeError, ValueError):
        return 0.0


def _stamp(value: str = "") -> str:
    return _text(value, 40) or utc_now()


def _dumps(payload: object) -> str:
    try:
        return json.dumps(payload, ensure_ascii=False, default=str, sort_keys=True)
    except (TypeError, ValueError):
        return "{}"


def _loads(text: object, fallback: Any) -> Any:
    raw = str(text or "").strip()
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return fallback


def _hydrate(row: Any) -> dict[str, Any]:
    """A project row as plain data, with the manifest decoded and the target seconds as a number."""
    if row is None:
        return {}
    data = dict(row)
    data["manifest"] = _loads(data.pop("manifest_json", ""), {})
    data["target_seconds"] = _num(data.get("target_seconds"))
    return data


# --------------------------------------------------------------------------
# identities
# --------------------------------------------------------------------------


def project_identity(*, item_id: str, template: str) -> str:
    """The one project an item has for one shape.

    Derived, never random: ``vid_`` + a digest of ``(item_id, template)``, so the same request from any
    process resolves to the same primary key. This is what makes a re-run an update, and what lets
    ``assembly`` address its film without being told where the project lives.
    """
    return deterministic_id("vid", _text(item_id, 80) or "unassigned", _text(template, 40))


def scene_identity(*, project_id: str, position: int) -> str:
    """A scene row's primary key, stable for a project and its cut number."""
    return deterministic_id(
        "vscn", _text(project_id, 80) or "unplanned", f"scene-{int(position)}"
    )


def manifest_path(project_id: str, *, settings: Any = None) -> Path:
    """``data/reports/video/<project_id>/manifest.json`` — the readable twin of the stored manifest."""
    root = Path(str(getattr(settings, "reports_root", "") or "").strip() or "data/reports")
    return root / "video" / _safe(project_id or "unassigned") / "manifest.json"


def _safe(value: object) -> str:
    raw = "".join(ch for ch in str(value or "") if ch.isalnum() or ch in ("-", "_"))
    return raw[:80] or "unassigned"


# --------------------------------------------------------------------------
# the project row
# --------------------------------------------------------------------------


PROJECT_COLUMNS = (
    "project_id",
    "item_id",
    "title",
    "template",
    "aspect",
    "target_seconds",
    "status",
    "render_state",
    "engine",
    "error",
    "output_path",
    "manifest_json",
    "created_at",
    "updated_at",
)


def get_project(conn: Any, project_id: str) -> dict[str, Any]:
    """One project as stored, or an empty mapping. Never raises: a caller listing screens wants a row."""
    if not _text(project_id, 80):
        return {}
    row = conn.execute(
        "SELECT * FROM video_projects WHERE project_id = ?", (_text(project_id, 80),)
    ).fetchone()
    return _hydrate(row)


def require_project(conn: Any, project_id: str) -> dict[str, Any]:
    """The project, or a complaint that names what to run instead."""
    found = get_project(conn, project_id)
    if not found:
        raise VideoStudioError(
            f"no video project {project_id!r}. Open one with "
            f"``video.py open --item <item_id> --format {storyboard.DEFAULT_FORMAT}``,"
            " or list the existing ones with ``video.py list``."
        )
    return found


def list_projects(
    conn: Any, *, item_id: str = "", status: str = "", render_state: str = "", limit: int = 100
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    for column, value in (
        ("item_id", item_id),
        ("status", status),
        ("render_state", render_state),
    ):
        if _text(value, 80):
            clauses.append(f"{column} = ?")
            params.append(_text(value, 80))
    sql = "SELECT * FROM video_projects"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY updated_at DESC, project_id"
    if int(limit or 0) > 0:
        sql += " LIMIT ?"
        params.append(int(limit))
    return [_hydrate(row) for row in conn.execute(sql, tuple(params)).fetchall()]


def open_project(
    conn: Any,
    item_id: str,
    *,
    template: str = "",
    format_id: str = "",
    title: str = "",
    target_seconds: float = 0.0,
    now: str = "",
    apply: bool = True,
) -> dict[str, Any]:
    """Create or re-read the project row for one item in one shape.

    ``template`` and ``format_id`` name the same thing — the column predates the format table — and an
    unknown name is refused here rather than silently becoming the default, because a vertical short
    filed as a landscape explainer is a project the owner has to throw away.

    The row is the minimum that makes an address possible. The title is taken from the stored article
    when not given, so a project is named after what it is about and not after a timestamp.
    """
    wanted = _text(template or format_id, 40) or storyboard.DEFAULT_FORMAT
    try:
        spec = storyboard.format_for(wanted)
    except storyboard.StoryboardError as exc:
        # The refusal is storyboard's to phrase and studio's to answer for: a caller of this module
        # should be able to catch one error type and know the project was not opened.
        raise VideoStudioError(str(exc)) from exc
    item = _text(item_id, 80)
    if not item:
        raise VideoStudioError(
            "a video project belongs to a content item; name one with --item <item_id>"
        )
    head = conn.execute(
        "SELECT item_id, title, state FROM content_items WHERE item_id = ?", (item,)
    ).fetchone()
    if head is None:
        raise VideoStudioError(
            f"no content item {item!r}, so there is nothing to make a video from. Videos are cut from"
            " stored pieces; write or import the article first."
        )
    identifier = project_identity(item_id=item, template=spec.id)
    stamp = _stamp(now)
    moment = _text(title, 200) or _text(head["title"], 200)
    seconds = _num(target_seconds) or spec.target_seconds
    existing = get_project(conn, identifier)

    would = {
        "project_id": identifier,
        "item_id": item,
        "title": moment,
        "template": spec.id,
        "aspect": spec.aspect,
        "target_seconds": seconds,
        "status": existing.get("status") or "planned",
        "render_state": existing.get("render_state") or "not_attempted",
        "engine": existing.get("engine") or "",
        "error": existing.get("error") or "",
        "output_path": existing.get("output_path") or "",
        "manifest": existing.get("manifest") or {},
        "created_at": existing.get("created_at") or stamp,
        "updated_at": stamp,
    }
    changed = [
        name
        for name in ("title", "target_seconds", "aspect", "template")
        if existing and existing.get(name) != would[name]
    ]
    out = dict(would)
    out["kind"] = "video-project"
    out["format"] = spec.as_dict()
    out["action"] = "existing" if existing else "created"
    if existing and changed:
        out["action"] = "updated"
        out["changed"] = changed
    out["cost_inr"] = 0.0
    out["applied"] = bool(apply)
    if not apply:
        out["detail"] = "dry run: no row was written"
        return out

    conn.execute(
        """
        INSERT INTO video_projects (
            project_id, item_id, title, template, aspect, target_seconds, status, render_state,
            engine, error, output_path, manifest_json, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(project_id) DO UPDATE SET
            title = excluded.title,
            aspect = excluded.aspect,
            target_seconds = excluded.target_seconds,
            updated_at = excluded.updated_at
        """,
        (
            would["project_id"],
            would["item_id"],
            would["title"],
            would["template"],
            would["aspect"],
            would["target_seconds"],
            would["status"],
            would["render_state"],
            would["engine"],
            would["error"],
            would["output_path"],
            _dumps(would["manifest"]),
            would["created_at"],
            would["updated_at"],
        ),
    )
    conn.commit()
    out["project"] = get_project(conn, identifier)
    return out


def update_project(
    conn: Any,
    project_id: str,
    *,
    status: str = "",
    render_state: str = "",
    engine: str = "",
    error: str | None = None,
    output_path: str = "",
    manifest: Mapping[str, Any] | None = None,
    title: str = "",
    now: str = "",
    apply: bool = True,
) -> dict[str, Any]:
    """Write the fields someone named and leave the rest alone.

    Only the keys passed are touched, so a stage that knows about frames cannot clear ``output_path``
    belonging to assembly. A status or render state outside the known set is refused: these columns are
    what the dashboard and the CLI branch on, and a typo would make a project unfindable. ``error`` is
    the one field where an empty string means something — it clears the blocker, so it is
    :data:`None` when the caller does not want to say.
    """
    found = require_project(conn, project_id)
    fields: dict[str, Any] = {}
    refused: list[str] = []
    for name, value, allowed in (
        ("status", status, PROJECT_STATUSES),
        ("render_state", render_state, RENDER_STATES),
    ):
        if not value:
            continue
        if _text(value, 40) not in allowed:
            refused.append(f"{name}={value!r} is not one of {', '.join(allowed)}")
            continue
        fields[name] = _text(value, 40)
    if engine:
        fields["engine"] = _text(engine, 80)
    if error is not None:
        fields["error"] = _text(error, 600)
    if output_path:
        fields["output_path"] = _text(output_path, 500)
    if title:
        fields["title"] = _text(title, 200)
    if manifest is not None:
        payload = _dumps(dict(manifest))
        if len(payload.encode("utf-8")) > MANIFEST_LIMIT_BYTES:
            # A manifest that will not fit is reported, not truncated in silence: the row would claim a
            # cut the database does not actually hold.
            payload = _dumps(
                {
                    "truncated": True,
                    "note": f"the manifest exceeded {MANIFEST_LIMIT_BYTES} bytes and was not stored",
                    "scenes": int(_num(dict(manifest).get("scene_count"))),
                }
            )
        fields["manifest_json"] = payload
    out: dict[str, Any] = {
        "kind": "video-project-update",
        "project_id": found["project_id"],
        "applied": bool(apply),
        "fields": sorted(fields),
        "refused": refused,
        "before": found,
        "cost_inr": 0.0,
    }
    if not fields:
        out["detail"] = "nothing to write" + (
            f" ({'; '.join(refused)})" if refused else ""
        )
        out["project"] = found
        return out
    if not apply:
        out["detail"] = "dry run: the row was not written"
        out["project"] = found
        return out
    stamp = _stamp(now)
    columns = ", ".join(f"{name} = ?" for name in fields)
    conn.execute(
        f"UPDATE video_projects SET {columns}, updated_at = ? WHERE project_id = ?",
        (*fields.values(), stamp, found["project_id"]),
    )
    conn.commit()
    out["project"] = get_project(conn, found["project_id"])
    out["updated_at"] = stamp
    return out


# --------------------------------------------------------------------------
# the scene rows
# --------------------------------------------------------------------------


def record_scenes(
    conn: Any,
    board: Mapping[str, Any],
    *,
    project_id: str = "",
    statuses: Mapping[int, Mapping[str, Any]] | None = None,
    now: str = "",
    apply: bool = True,
) -> dict[str, Any]:
    """Write the board's scenes into ``video_scenes`` and drop the positions that are no longer there.

    ``statuses`` is how the frames stage folds what it just learned into the same write: position →
    ``{"status": ..., "asset_id": ...}``. It is an argument rather than a second call because a scene
    whose picture failed should not spend the moment between two writes looking ready.

    An ``asset_id`` is stored only when ``media_assets`` really has that row. ``video_scenes.asset_id``
    is a foreign key, and a planned frame has an id long before it has a file — filing the id anyway
    would either break the constraint or invent a media row to satisfy it.
    """
    board = dict(board or {})
    wanted = _text(project_id, 80) or _text(board.get("project_id"), 80)
    if not wanted:
        raise VideoStudioError(
            "scenes belong to a project; pass project_id or build the board from one"
        )
    if not get_project(conn, wanted):
        raise VideoStudioError(
            f"no video project {wanted!r} to attach scenes to — open it first (``video.py open``)"
        )
    known = {
        str(row[0])
        for row in conn.execute("SELECT asset_id FROM media_assets").fetchall()
    }
    stamp = _stamp(now)
    rows: list[dict[str, Any]] = []
    kept: list[int] = []
    notes: list[str] = []

    for scene in list(board.get("scenes") or []):
        position = int(_num(scene.get("position")))
        extra = dict((statuses or {}).get(position) or {})
        asset = _text(extra.get("asset_id") or scene.get("asset_id"), 80)
        if asset and asset not in known:
            notes.append(
                f"scene {position}: frame id {asset} has no media_assets row, so the scene is stored"
                " without one"
            )
            asset = ""
        rows.append(
            {
                "scene_id": scene_identity(project_id=wanted, position=position),
                "project_id": wanted,
                "position": position,
                "kind": _text(extra.get("kind") or scene.get("kind"), 40) or "card",
                "text": _text(extra.get("text") or scene.get("text"), 2000),
                "asset_id": asset or None,
                "start_seconds": _num(scene.get("start_seconds")),
                "duration_seconds": _num(
                    extra.get("duration_seconds") or scene.get("duration_seconds")
                ),
                "narration": _text(extra.get("narration") or scene.get("narration"), 4000),
                "status": _text(extra.get("status") or scene.get("status"), 40) or "planned",
                "updated_at": stamp,
            }
        )
        kept.append(position)

    stale = [
        int(row[0])
        for row in conn.execute(
            "SELECT position FROM video_scenes WHERE project_id = ?", (wanted,)
        ).fetchall()
        if int(row[0]) not in kept
    ]
    out: dict[str, Any] = {
        "kind": "video-scenes",
        "project_id": wanted,
        "applied": bool(apply),
        "count": len(rows),
        "rows": rows,
        "removed_positions": stale,
        "notes": notes,
        "total_seconds": round(sum(row["duration_seconds"] for row in rows), 3),
        "ready": sum(1 for row in rows if row["status"] == library.STATUS_READY),
        "cost_inr": 0.0,
    }
    if not apply:
        out["detail"] = "dry run: no scene row was written or removed"
        return out
    for row in rows:
        conn.execute(
            """
            INSERT INTO video_scenes (
                scene_id, project_id, position, kind, text, asset_id, start_seconds,
                duration_seconds, narration, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(scene_id) DO UPDATE SET
                kind = excluded.kind,
                text = excluded.text,
                asset_id = excluded.asset_id,
                start_seconds = excluded.start_seconds,
                duration_seconds = excluded.duration_seconds,
                narration = excluded.narration,
                status = excluded.status
            """,
            (
                row["scene_id"],
                row["project_id"],
                row["position"],
                row["kind"],
                row["text"],
                row["asset_id"],
                row["start_seconds"],
                row["duration_seconds"],
                row["narration"],
                row["status"],
            ),
        )
    if stale:
        conn.execute(
            f"DELETE FROM video_scenes WHERE project_id = ? AND position IN ({','.join('?' * len(stale))})",
            (wanted, *stale),
        )
    conn.commit()
    out["stored"] = read_scenes(conn, wanted)
    return out


def read_scenes(conn: Any, project_id: str) -> list[dict[str, Any]]:
    """The scene rows in cut order, each joined with the file its frame resolved to."""
    wanted = _text(project_id, 80)
    if not wanted:
        return []
    rows = [
        dict(row)
        for row in conn.execute(
            "SELECT * FROM video_scenes WHERE project_id = ? ORDER BY position", (wanted,)
        ).fetchall()
    ]
    for row in rows:
        asset = row.get("asset_id") or ""
        record = library.get_asset(conn, asset) if asset else None
        row["path"] = str((record or {}).get("path") or "")
        row["bytes"] = int((record or {}).get("bytes") or 0)
        row["canvas"] = [
            int((record or {}).get("width") or 0),
            int((record or {}).get("height") or 0),
        ]
        row["asset_status"] = str((record or {}).get("status") or "")
        row["on_disk"] = bool(row["path"]) and Path(row["path"]).is_file()
    return rows


# --------------------------------------------------------------------------
# reading a project back as a board
# --------------------------------------------------------------------------


def stored_board(
    conn: Any,
    project_id: str,
    *,
    piece: Mapping[str, Any] | None = None,
    rebuild: bool = True,
) -> dict[str, Any]:
    """The project as a storyboard board — the shape ``frames`` and ``assembly`` take.

    The manifest is the cut of record, because it is the only place a scene's card payload survived;
    the ``video_scenes`` rows then override what they know better: the status, the timing, and which
    frame file the position resolved to. With no manifest and ``rebuild`` set, the board is re-cut from
    the stored article, which is how a project opened last month can still be drawn today.

    ``project_id`` is always present in the result. That single line is why previews land in
    ``data/reports/video/<project_id>/`` instead of ``.../video/unassigned/``.
    """
    project = require_project(conn, project_id)
    manifest = dict(project.get("manifest") or {})
    scenes = read_scenes(conn, project["project_id"])
    board: dict[str, Any] = {}
    origin = "manifest"

    if isinstance(manifest.get("scenes"), list) and manifest.get("scenes"):
        board = dict(manifest)
    elif rebuild:
        source = piece
        if source is None:
            source = creative_studio.values_for_item(
                conn, item_id=_text(project.get("item_id"), 80)
            )
        board = storyboard.build(
            source,
            format_id=_text(project.get("template"), 40) or storyboard.DEFAULT_FORMAT,
            target_seconds=_num(project.get("target_seconds")),
            pace_wpm=_num(manifest.get("pace_wpm")) or storyboard.DEFAULT_PACE_WPM,
            project_id=project["project_id"],
        )
        origin = "re-cut from the stored article"
    else:
        raise VideoStudioError(
            f"project {project['project_id']} has no stored board; run the storyboard stage"
            " (``video.py storyboard --project ...``) before asking for one"
        )

    board["project_id"] = project["project_id"]
    board["item_id"] = _text(project.get("item_id"), 80) or _text(board.get("item_id"), 80)
    board["format_id"] = _text(project.get("template"), 40) or _text(
        board.get("format_id"), 40
    )
    board["title"] = _text(project.get("title"), 200) or _text(board.get("title"), 200)
    by_position = {int(row["position"]): row for row in scenes}
    scenes_out: list[dict[str, Any]] = []
    for scene in list(board.get("scenes") or []):
        position = int(_num(scene.get("position")))
        stored = by_position.get(position)
        item = dict(scene)
        if stored is not None:
            item["asset_id"] = _text(stored.get("asset_id"), 80) or _text(
                item.get("asset_id"), 80
            )
            item["status"] = _text(stored.get("status"), 40) or "planned"
            item["duration_seconds"] = _num(stored.get("duration_seconds")) or _num(
                item.get("duration_seconds")
            )
            item["start_seconds"] = _num(stored.get("start_seconds"))
            item["text"] = _text(stored.get("text"), 2000) or _text(item.get("text"), 2000)
            item["narration"] = _text(stored.get("narration"), 4000) or _text(
                item.get("narration"), 4000
            )
            item["path"] = _text(stored.get("path"), 500)
            if stored.get("canvas") and stored["canvas"][0] and stored["canvas"][1]:
                item["size"] = list(stored["canvas"])
        scenes_out.append(item)
    board["scenes"] = scenes_out
    board["scene_count"] = len(scenes_out)
    board["scene_source"] = origin
    board["stored_board"] = True
    board.setdefault("warnings", [])
    board.setdefault("blocked", "")
    board.setdefault("cost_inr", 0.0)
    if not scenes_out:
        board["blocked"] = board.get("blocked") or "the project has no scenes"
        board["warnings"] = list(board["warnings"]) + [
            "no scene rows: run the storyboard stage before drawing or assembling"
        ]
    return board


def write_manifest(
    conn: Any,
    project_id: str,
    board: Mapping[str, Any],
    *,
    settings: Any = None,
    frames_report: Mapping[str, Any] | None = None,
    plan: Mapping[str, Any] | None = None,
    preview: Mapping[str, Any] | None = None,
    now: str = "",
    apply: bool = True,
) -> dict[str, Any]:
    """Fold the latest facts into ``manifest_json``, and out to the project's own folder as a file.

    The stored manifest is what ``stored_board`` rebuilds from, so it has to carry the board's own
    scenes; the file beside the preview is for the owner, who reads JSON more easily than a database.
    """
    project = require_project(conn, project_id)
    board = dict(board or {})
    manifest = dict(project.get("manifest") or {})
    manifest.update(
        {
            "project_id": project["project_id"],
            "item_id": _text(project.get("item_id"), 80),
            "title": _text(project.get("title"), 200),
            "format_id": _text(board.get("format_id"), 40),
            "format": board.get("format") or {},
            "pace_wpm": _num(board.get("pace_wpm")),
            "target_seconds": _num(board.get("target_seconds")),
            "scenes": list(board.get("scenes") or []),
            "scene_count": len(list(board.get("scenes") or [])),
            "board_seconds": _num(board.get("total_seconds")) or _num(
                manifest.get("board_seconds")
            ),
            "chapters": board.get("chapters") or {},
            "warnings": [str(item) for item in (board.get("warnings") or [])],
            "blocked": _text(board.get("blocked"), 240),
            "updated_at": _stamp(now),
            "cost_inr": 0.0,
        }
    )
    if frames_report:
        manifest["frames"] = {
            "ready": int(_num(frames_report.get("ready"))),
            "count": int(_num(frames_report.get("frame_count"))),
            "complete": bool(frames_report.get("complete")),
            "canvas": list(frames_report.get("canvas") or []),
            "renderer": _text((frames_report.get("renderer") or {}).get("engine"), 60),
            "stopped_at": _text((frames_report.get("stopped_at") or {}).get("reason"), 240),
        }
    if plan:
        manifest["assembly"] = {
            "status": _text(plan.get("status"), 40),
            "runnable": bool(plan.get("runnable")),
            "reason": _text(plan.get("reason"), 300),
            "cut_seconds": _num(plan.get("total_seconds")),
            "encoder": _text((plan.get("encoder") or {}).get("encoder"), 40),
            "fps": int(_num(plan.get("fps"))),
            "canvas": list(plan.get("canvas") or []),
            "holes": list(plan.get("holes") or []),
            "command": _text(plan.get("command"), 4000),
        }
    if preview:
        manifest["preview"] = {
            "path": _text(preview.get("path"), 500),
            "written": bool(preview.get("written")),
            "shown": int(_num(preview.get("shown"))),
        }
    out = update_project(conn, project["project_id"], manifest=manifest, now=now, apply=apply)
    out["manifest"] = manifest
    target = manifest_path(project["project_id"], settings=settings)
    out["manifest_path"] = str(target)
    if apply:
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(manifest, indent=2, ensure_ascii=False, default=str) + "\n",
                encoding="utf-8",
            )
            out["manifest_written"] = True
        except OSError as exc:
            # The row is the record; the file is a convenience. Say which one failed.
            out["manifest_written"] = False
            out["manifest_error"] = f"the manifest file could not be written: {exc}"
    else:
        out["manifest_written"] = False
    return out


# --------------------------------------------------------------------------
# the stages
# --------------------------------------------------------------------------


def storyboard_stage(
    conn: Any,
    project_id: str,
    *,
    piece: Mapping[str, Any] | None = None,
    settings: Any = None,
    max_scenes: int = 0,
    pace_wpm: float = 0.0,
    now: str = "",
    apply: bool = True,
) -> dict[str, Any]:
    """Cut the stored article into scenes and file them against the project."""
    project = require_project(conn, project_id)
    stamp = _stamp(now)
    source = piece
    if source is None:
        source = creative_studio.values_for_item(
            conn, item_id=_text(project.get("item_id"), 80)
        )
    board = storyboard.build(
        source,
        format_id=_text(project.get("template"), 40) or storyboard.DEFAULT_FORMAT,
        target_seconds=_num(project.get("target_seconds")),
        pace_wpm=_num(pace_wpm) or storyboard.DEFAULT_PACE_WPM,
        max_scenes=int(max_scenes or 0),
        project_id=project["project_id"],
    )
    out: dict[str, Any] = {
        "stage": "storyboard",
        "applied": bool(apply),
        "project_id": project["project_id"],
        "board": board,
        "scenes": len(list(board.get("scenes") or [])),
        "seconds": _num(board.get("total_seconds")),
        "blocked": _text(board.get("blocked"), 240),
        "warnings": [str(item) for item in (board.get("warnings") or [])],
        "cost_inr": 0.0,
    }
    if not apply:
        out["detail"] = (
            "dry run: the board was cut and nothing was stored"
            if not out["blocked"]
            else f"dry run, and the board is blocked: {out['blocked']}"
        )
        return out
    if out["blocked"]:
        update_project(
            conn,
            project["project_id"],
            status="blocked",
            error=out["blocked"],
            now=stamp,
        )
        out["detail"] = "the board is blocked, so no scenes were filed and the project says so"
        return out
    out["recorded"] = record_scenes(
        conn, board, project_id=project["project_id"], now=stamp
    )
    write_manifest(conn, project["project_id"], board, settings=settings, now=stamp)
    update_project(
        conn,
        project["project_id"],
        status="storyboarded",
        render_state="planned",
        error="",
        now=stamp,
    )
    out["detail"] = (
        f"{out['scenes']} scenes totalling {out['seconds']:g}s are stored against"
        f" {project['project_id']}"
    )
    return out


def frames_stage(
    conn: Any,
    project_id: str,
    *,
    settings: Any = None,
    positions: Sequence[int] | None = None,
    palette_name: str = frame_engine.DEFAULT_PALETTE,
    scale: float = frame_engine.DEFAULT_SCALE,
    piece: Mapping[str, Any] | None = None,
    now: str = "",
    apply: bool = True,
    screenshot: Any = None,
) -> dict[str, Any]:
    """Draw the project's frames through the local renderer, then persist what each scene became."""
    project = require_project(conn, project_id)
    stamp = _stamp(now)
    board = stored_board(conn, project["project_id"], piece=piece)
    if board.get("blocked"):
        return {
            "stage": "frames",
            "applied": bool(apply),
            "project_id": project["project_id"],
            "skipped": True,
            "reason": _text(board.get("blocked"), 240) or "the board is blocked",
            "report": {},
            "cost_inr": 0.0,
        }
    source = piece
    if source is None:
        source = creative_studio.values_for_item(
            conn, item_id=_text(project.get("item_id"), 80)
        )
    report = frame_engine.draw(
        conn,
        board,
        piece=source,
        settings=settings,
        positions=positions,
        palette_name=palette_name,
        scale=scale,
        apply=apply,
        now=stamp,
        **({"screenshot": screenshot} if screenshot is not None else {}),
    )
    out: dict[str, Any] = {
        "stage": "frames",
        "applied": bool(apply),
        "project_id": project["project_id"],
        "report": report,
        "ready": int(_num(report.get("ready"))),
        "count": int(_num(report.get("frame_count"))),
        "complete": bool(report.get("complete")),
        "cost_inr": 0.0,
    }
    if not apply:
        out["detail"] = "dry run: nothing was rendered and no scene row changed"
        return out
    # ``not_requested`` and ``not_attempted`` are words about the batch, not about the scene: the
    # frames engine stamps them on positions this run was never asked to touch. Folding them in would
    # let a re-render of scene 3 erase that scene 1, 2 and 4 are ready and which frame they resolved to,
    # and the next assemble would plan a cut out of the scenes nobody asked it to forget.
    statuses = {
        int(frame["position"]): {
            "status": _text(frame.get("status"), 40),
            "asset_id": _text(frame.get("asset_id"), 80),
        }
        for frame in list(report.get("frames") or [])
        if _text(frame.get("status"), 40) not in BATCH_ONLY_STATUSES
    }
    # The manifest should not outlive the render it describes: each scene keeps the status its frame
    # actually got, so ``stored_board`` tomorrow reports what happened today.
    for scene in list(board.get("scenes") or []):
        learned = statuses.get(int(_num(scene.get("position"))))
        if learned:
            scene["status"] = learned["status"] or scene.get("status") or "planned"
    out["recorded"] = record_scenes(
        conn, board, project_id=project["project_id"], statuses=statuses, now=stamp
    )
    write_manifest(
        conn, project["project_id"], board, settings=settings, frames_report=report, now=stamp
    )
    engine = _text((report.get("renderer") or {}).get("engine"), 60)
    if out["complete"]:
        update_project(
            conn,
            project["project_id"],
            status="framed",
            engine=engine,
            error="",
            now=stamp,
        )
    else:
        stopped = _text((report.get("stopped_at") or {}).get("reason"), 240)
        update_project(
            conn,
            project["project_id"],
            status="blocked",
            engine=engine,
            error=stopped
            or f"{out['count'] - out['ready']} of {out['count']} frames are not ready",
            now=stamp,
        )
    out["detail"] = (
        f"{out['ready']} of {out['count']} frames drawn by {engine or 'the local renderer'}"
        + ("" if out["complete"] else f"; stopped: {stopped or 'see the report'}")
    )
    return out


def preview_stage(
    conn: Any,
    project_id: str,
    *,
    settings: Any = None,
    frames_report: Mapping[str, Any] | None = None,
    now: str = "",
    apply: bool = True,
) -> dict[str, Any]:
    """Write ``preview.html`` where the project can find it, and report what it shows."""
    project = require_project(conn, project_id)
    stamp = _stamp(now)
    board = stored_board(conn, project["project_id"])
    report = frames_report or _frames_from_board(board, project)
    outcome = frame_engine.preview(
        report, board=board, settings=settings, title=_text(project.get("title"), 200), apply=apply
    )
    out: dict[str, Any] = {
        "stage": "preview",
        "applied": bool(apply),
        "project_id": project["project_id"],
        "preview": outcome,
        "path": _text(outcome.get("path"), 500),
        "shown": int(_num(outcome.get("shown"))),
        "missing": int(_num(outcome.get("missing"))),
        "scenes": int(_num(outcome.get("scenes"))),
        "cost_inr": 0.0,
    }
    if not apply:
        out["detail"] = _text(outcome.get("detail"), 300)
        return out
    if not outcome.get("written"):
        out["detail"] = _text(outcome.get("error"), 300) or "the preview file was not written"
        return out
    manifest = dict(project.get("manifest") or {})
    write_manifest(
        conn,
        project["project_id"],
        {**manifest, "scenes": manifest.get("scenes") or list(board.get("scenes") or [])},
        settings=settings,
        preview=outcome,
        now=stamp,
    )
    out["detail"] = f"{out['shown']} of {out['scenes']} scenes have a picture at {out['path']}"
    return out


def _frames_from_board(board: Mapping[str, Any], project: Mapping[str, Any]) -> dict[str, Any]:
    """A frames-shaped report for a preview of a board that was not just drawn.

    ``frames.preview`` counts the scenes whose file is on disk, so rebuilding the picture list from the
    stored rows is enough — and it is what lets an owner open a preview for a project days after the
    render without re-drawing anything.
    """
    scenes = list(board.get("scenes") or [])
    recorded = ((project.get("manifest") or {}).get("frames") or {})
    fallback = list(recorded.get("canvas") or []) or list(
        ((board.get("format") or {}).get("pixels") or [])
    )
    frames = [
        {
            "position": int(_num(scene.get("position"))),
            "asset_id": _text(scene.get("asset_id"), 80),
            "status": _text(scene.get("status"), 40) or "planned",
            "path": _text(scene.get("path"), 500),
            "canvas": list(scene.get("size") or fallback),
            "kind": _text(scene.get("kind"), 40),
            "template": _text(scene.get("template"), 60),
            "duration_seconds": _num(scene.get("duration_seconds")),
            "start_seconds": _num(scene.get("start_seconds")),
            "spillover_seconds": _num(scene.get("spillover_seconds")),
        }
        for scene in scenes
    ]
    return {
        "kind": "frames",
        "applied": True,
        "item_id": _text(board.get("item_id"), 80),
        "project_id": _text(project.get("project_id"), 80),
        "format_id": _text(board.get("format_id"), 40),
        "canvas": fallback,
        "frames": frames,
        "frame_count": len(frames),
        "ready": sum(1 for item in frames if item["status"] == library.STATUS_READY),
        "complete": bool(frames)
        and all(item["status"] == library.STATUS_READY for item in frames),
        "cost_inr": 0.0,
    }


def assemble_stage(
    conn: Any,
    project_id: str,
    *,
    settings: Any = None,
    capabilities: Mapping[str, Any] | None = None,
    frames_report: Mapping[str, Any] | None = None,
    encoder: str = "",
    fps: int = assembly.DEFAULT_FPS,
    crf: int = assembly.DEFAULT_CRF,
    preset: str = assembly.DEFAULT_PRESET,
    subtitle_style: str = "srt",
    audio_seconds: Any = None,
    apply: bool = True,
    run: Any = None,
    use_lock: bool = True,
    min_free_mb: int | None = None,
    now: str = "",
) -> dict[str, Any]:
    """Plan or run the encode, and record the film's own file as the project's output.

    With ``apply=False`` this is the plan only: the command, the tool answer, the reason it cannot run
    here. That is the whole of what §28 asks for on a machine without FFmpeg — the owner gets the exact
    command, and the platform gets no false row.
    """
    project = require_project(conn, project_id)
    stamp = _stamp(now)
    board = stored_board(conn, project["project_id"])
    report = frames_report or _frames_from_board(board, project)
    if apply and run is not None:
        result = assembly.run(
            conn,
            board,
            report,
            settings=settings,
            capabilities=capabilities,
            encoder=encoder,
            fps=fps,
            crf=crf,
            preset=preset,
            subtitle_style=subtitle_style,
            audio_seconds=audio_seconds,
            apply=True,
            run=run,
            use_lock=use_lock,
            min_free_mb=min_free_mb,
            now=stamp,
        )
    else:
        result = assembly.plan(
            board,
            report,
            settings=settings,
            capabilities=capabilities,
            audio_seconds=audio_seconds,
            subtitle_style=subtitle_style,
            encoder=encoder,
            fps=fps,
            crf=crf,
            preset=preset,
        )
        result["applied"] = False
        result["detail"] = (
            "dry run: the command was written out and no process was started"
        )
    out: dict[str, Any] = {
        "stage": "assemble",
        "applied": bool(apply and run is not None),
        "project_id": project["project_id"],
        "result": result,
        "status": _text(result.get("status"), 40),
        "verified": bool(result.get("verified")),
        "seconds": _num(result.get("total_seconds")),
        "cost_inr": 0.0,
    }
    if not (apply and run is not None):
        return out
    asset = dict(result.get("asset") or {})
    state = {
        library.STATUS_READY: library.STATUS_READY,
        library.STATUS_FAILED: library.STATUS_FAILED,
        library.STATUS_DEFERRED: library.STATUS_DEFERRED,
    }.get(_text(result.get("status"), 40), library.STATUS_UNAVAILABLE)
    encoder_name = _text((result.get("encoder") or {}).get("encoder"), 40)
    update_project(
        conn,
        project["project_id"],
        status="assembled" if state == library.STATUS_READY else (
            "deferred" if state == library.STATUS_DEFERRED else "blocked"
        ),
        render_state=state,
        engine=f"ffmpeg/{encoder_name}" if encoder_name else "ffmpeg",
        error="" if state == library.STATUS_READY else _text(
            result.get("detail") or result.get("reason"), 600
        ),
        output_path=_text(result.get("target"), 500)
        if state == library.STATUS_READY
        else "",
        now=stamp,
    )
    manifest = dict(project.get("manifest") or {})
    write_manifest(
        conn,
        project["project_id"],
        {**manifest, "scenes": manifest.get("scenes") or list(board.get("scenes") or [])},
        settings=settings,
        plan=result,
        now=stamp,
    )
    out["asset_id"] = _text(asset.get("asset_id"), 80)
    out["detail"] = _text(result.get("detail") or result.get("reason"), 400)
    return out


# --------------------------------------------------------------------------
# the pipeline
# --------------------------------------------------------------------------


def plan_run(
    conn: Any,
    project_id: str,
    *,
    settings: Any = None,
    stages: Iterable[str] = STAGES,
    encoder: str = "",
    fps: int = assembly.DEFAULT_FPS,
    subtitle_style: str = "srt",
    piece: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """What each stage would do, with the machine's real answer for the ones that need a tool."""
    project = require_project(conn, project_id)
    wanted = _normalise_stages(stages)
    have = read_scenes(conn, project["project_id"])
    # The board the *stages* will use, not merely the one already stored. Each stage that needs a board
    # calls :func:`stored_board` with its rebuild left on, so a project whose scene rows exist without a
    # manifest re-cuts from the stored article and carries on. A plan that looked only at
    # ``manifest_json`` would print "the project has no scenes until the storyboard stage runs" over a
    # table full of scenes, and then refuse a press the pipeline would have honoured -- which is how
    # #69d found it, with the run button reading this function's ``can`` to decide whether to queue.
    board = (
        stored_board(conn, project["project_id"], piece=piece)
        if (have or project.get("manifest"))
        else None
    )
    report = _frames_from_board(board, project) if board else None
    tool_report = tools.capabilities(settings, conn=conn)
    steps: list[dict[str, Any]] = []
    for stage in wanted:
        if stage == "storyboard":
            steps.append(
                {
                    "stage": stage,
                    "would": (
                        f"re-cut the stored article into scenes ({len(have)} rows would be rewritten)"
                        if have
                        else "cut the stored article into scenes and file them"
                    ),
                    "writes": "video_scenes, video_projects.manifest_json",
                }
            )
        elif stage == "frames":
            renderer = frame_engine.drawing.probe(settings=settings)
            scenes = list((board or {}).get("scenes") or [])
            engine_name = _text(renderer.get("engine"), 60) or "the local renderer"
            steps.append(
                {
                    "stage": stage,
                    "would": (
                        f"draw {len(scenes)} scene frames with {engine_name}"
                        if scenes
                        else "nothing: the project has no scenes until the storyboard stage runs"
                    ),
                    "can": bool(renderer.get("available")),
                    "reason": _text(renderer.get("reason"), 240),
                    "writes": "PNG files in data/media, media_assets, video_scenes.status",
                }
            )
        elif stage == "preview":
            steps.append(
                {
                    "stage": stage,
                    "would": f"write {frame_engine.default_preview_path(project['project_id'], settings=settings)}",
                    "can": True,
                    "writes": "one HTML file; nothing in the database",
                }
            )
        else:
            if board is None:
                steps.append(
                    {
                        "stage": stage,
                        "would": "assemble the cut",
                        "can": bool(tool_report["routes"]["assemble"]),
                        "reason": (
                            "the project has no stored board yet, so the command cannot be written"
                            if board is None
                            else ""
                        ),
                        "owner_step": (
                            "Run the storyboard stage first (``video.py storyboard --project"
                            f" {project['project_id']} --apply``): assembly encodes frames, and a"
                            " project with no scenes has neither."
                        ),
                        "writes": "clip + subtitle rows in media_assets",
                    }
                )
                continue
            plan = assembly.plan(
                board,
                report,
                settings=settings,
                capabilities=tool_report,
                encoder=encoder,
                fps=fps,
                subtitle_style=subtitle_style,
            )
            steps.append(
                {
                    "stage": stage,
                    "would": _text(plan.get("command"), 4000),
                    "can": bool(plan.get("runnable")),
                    "reason": _text(plan.get("reason"), 300),
                    "owner_step": _text(plan.get("owner_step"), 600),
                    "writes": "the MP4 at video_projects.output_path",
                }
            )
    return {
        "kind": "video-plan",
        "project_id": project["project_id"],
        "item_id": _text(project.get("item_id"), 80),
        "title": _text(project.get("title"), 200),
        "template": _text(project.get("template"), 40),
        "stages": steps,
        "tools": tool_report,
        "cost_inr": 0.0,
    }


def run(
    conn: Any,
    project_id: str,
    *,
    settings: Any = None,
    stages: Iterable[str] = STAGES,
    apply: bool = True,
    piece: Mapping[str, Any] | None = None,
    positions: Sequence[int] | None = None,
    encoder: str = "",
    fps: int = assembly.DEFAULT_FPS,
    crf: int = assembly.DEFAULT_CRF,
    preset: str = assembly.DEFAULT_PRESET,
    subtitle_style: str = "srt",
    audio_seconds: Any = None,
    capabilities: Mapping[str, Any] | None = None,
    runner: Any = None,
    min_free_mb: int | None = None,
    now: str = "",
) -> dict[str, Any]:
    """Walk the stages in order, keeping the project row honest about how far it got.

    A stage that cannot go on stops the walk — but the stages that already succeeded keep their rows,
    and the report says which ones. That is the incremental rule §28 asks for: a re-run finishes the job,
    it does not start it over and it does not lose the frames that did render.

    ``runner`` is the process seam assembly needs to actually encode. Left out, the assemble stage is a
    plan even under ``--apply``, because nothing in this module may invent a process of its own.
    """
    project = require_project(conn, project_id)
    stamp = _stamp(now)
    wanted = _normalise_stages(stages)
    out: dict[str, Any] = {
        "kind": "video-run",
        "applied": bool(apply),
        "project_id": project["project_id"],
        "item_id": _text(project.get("item_id"), 80),
        "title": _text(project.get("title"), 200),
        "template": _text(project.get("template"), 40),
        "stages": [],
        "stopped_at": "",
        "warnings": [],
        "made_at": stamp,
        "cost_inr": 0.0,
    }
    board: Mapping[str, Any] | None = None
    frames_report: Mapping[str, Any] | None = None

    for stage in wanted:
        if stage == "storyboard":
            step = storyboard_stage(
                conn, project["project_id"], piece=piece, settings=settings, now=stamp, apply=apply
            )
            out["stages"].append(step)
            if step.get("blocked"):
                out["stopped_at"] = "storyboard"
                out["warnings"].append(
                    f"the board is blocked: {step['blocked']} — nothing downstream can run"
                )
                break
            board = step["board"]
        elif stage == "frames":
            step = frames_stage(
                conn,
                project["project_id"],
                settings=settings,
                positions=positions,
                piece=piece,
                now=stamp,
                apply=apply,
            )
            out["stages"].append(step)
            if step.get("skipped"):
                out["stopped_at"] = "frames"
                out["warnings"].append(f"frames were not drawn: {step['reason']}")
                break
            frames_report = step.get("report") or frames_report
            board = board or stored_board(conn, project["project_id"], piece=piece)
            if not step.get("complete") and apply:
                out["warnings"].append(
                    f"{int(_num(step.get('count'))) - int(_num(step.get('ready')))} scene(s) have no"
                    " ready frame; assembly will cut around them and say so"
                )
        elif stage == "preview":
            step = preview_stage(
                conn,
                project["project_id"],
                settings=settings,
                frames_report=frames_report,
                now=stamp,
                apply=apply,
            )
            out["stages"].append(step)
            if not step.get("preview", {}).get("written") and apply:
                out["warnings"].append(f"the preview was not written: {step.get('detail')}")
        else:
            step = _assemble_within_run(
                conn,
                project,
                board,
                frames_report,
                settings=settings,
                encoder=encoder,
                fps=fps,
                crf=crf,
                preset=preset,
                subtitle_style=subtitle_style,
                audio_seconds=audio_seconds,
                capabilities=capabilities,
                runner=runner,
                min_free_mb=min_free_mb,
                apply=apply,
                now=stamp,
            )
            out["stages"].append(step)
            out["assembly"] = step.get("result") or {}
            out["film"] = _text((step.get("result") or {}).get("target"), 500)
            out["render_state"] = _text(step.get("status"), 40)

    out["project"] = get_project(conn, project["project_id"])
    out["preview_path"] = str(
        frame_engine.default_preview_path(project["project_id"], settings=settings)
    )
    return out


def _assemble_within_run(
    conn: Any,
    project: Mapping[str, Any],
    board: Mapping[str, Any] | None,
    frames_report: Mapping[str, Any] | None,
    *,
    settings: Any,
    encoder: str,
    fps: int,
    crf: int,
    preset: str,
    subtitle_style: str,
    audio_seconds: Any,
    capabilities: Mapping[str, Any] | None,
    runner: Any,
    min_free_mb: int | None,
    apply: bool,
    now: str,
) -> dict[str, Any]:
    """The assemble stage as the pipeline reaches it, with the boards the earlier stages already built."""
    if board is None:
        board = stored_board(conn, project["project_id"])
    if frames_report is None:
        frames_report = _frames_from_board(board, project)
    if not apply or runner is None:
        result = assembly.plan(
            board,
            frames_report,
            settings=settings,
            capabilities=capabilities,
            audio_seconds=audio_seconds,
            subtitle_style=subtitle_style,
            encoder=encoder,
            fps=fps,
            crf=crf,
            preset=preset,
        )
        result["applied"] = False
        result["detail"] = (
            "no runner was given, so this is the command only"
            if apply
            else "dry run: the command was written out and nothing was started"
        )
        return {
            "stage": "assemble",
            "applied": False,
            "project_id": project["project_id"],
            "result": result,
            "status": _text(result.get("status"), 40),
            "verified": False,
            "seconds": _num(result.get("total_seconds")),
            "cost_inr": 0.0,
        }
    return assemble_stage(
        conn,
        project["project_id"],
        settings=settings,
        capabilities=capabilities,
        frames_report=frames_report,
        encoder=encoder,
        fps=fps,
        crf=crf,
        preset=preset,
        subtitle_style=subtitle_style,
        audio_seconds=audio_seconds,
        apply=True,
        run=runner,
        min_free_mb=min_free_mb,
        now=now,
    )


def _normalise_stages(stages: Iterable[str]) -> list[str]:
    """The asked-for stages, in pipeline order, with anything unknown named rather than ignored."""
    asked = {_text(item, 40).lower() for item in (stages or []) if _text(item, 40)}
    unknown = sorted(asked - set(STAGES))
    if unknown:
        raise VideoStudioError(
            f"unknown video stage(s) {', '.join(unknown)}; this pipeline runs"
            f" {', '.join(STAGES)} and nothing else"
        )
    return [stage for stage in STAGES if stage in asked] or list(STAGES)


# --------------------------------------------------------------------------
# one screen of answers
# --------------------------------------------------------------------------


def status(
    conn: Any,
    project_id: str = "",
    *,
    item_id: str = "",
    settings: Any = None,
    capabilities: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Where a project stands, and what it would take to move it on.

    With no ``project_id`` this is the list screen: every project, its state, and whether a film exists.
    The tool report is measured, not assumed, so the same call on a laptop with FFmpeg and one without
    both tell the truth.
    """
    projects = (
        [require_project(conn, project_id)]
        if _text(project_id, 80)
        else list_projects(conn, item_id=item_id)
    )
    report = capabilities if isinstance(capabilities, Mapping) else tools.capabilities(
        settings, conn=conn
    )
    rows: list[dict[str, Any]] = []
    for project in projects:
        scenes = read_scenes(conn, _text(project.get("project_id"), 80))
        clip = library.get_asset(
            conn,
            assembly.clip_identity(
                item_id=_text(project.get("item_id"), 80),
                project_id=_text(project.get("project_id"), 80),
                format_id=_text(project.get("template"), 40),
            ),
        )
        cues = library.get_asset(
            conn,
            assembly.cue_identity(
                item_id=_text(project.get("item_id"), 80),
                project_id=_text(project.get("project_id"), 80),
                format_id=_text(project.get("template"), 40),
            ),
        )
        ready = sum(1 for row in scenes if row["status"] == library.STATUS_READY)
        on_disk = sum(1 for row in scenes if row["on_disk"])
        action = _next_action(project, scenes, ready, report, clip)
        rows.append(
            {
                "project_id": _text(project.get("project_id"), 80),
                "item_id": _text(project.get("item_id"), 80),
                "title": _text(project.get("title"), 200),
                "template": _text(project.get("template"), 40),
                "aspect": _text(project.get("aspect"), 20),
                "status": _text(project.get("status"), 40),
                "render_state": _text(project.get("render_state"), 40),
                "engine": _text(project.get("engine"), 80),
                "error": _text(project.get("error"), 600),
                "output_path": _text(project.get("output_path"), 500),
                "scene_count": len(scenes),
                "frames_ready": ready,
                "frames_on_disk": on_disk,
                "scene_seconds": round(sum(row["duration_seconds"] for row in scenes), 3),
                "clip": {
                    "asset_id": _text((clip or {}).get("asset_id"), 80),
                    "status": _text((clip or {}).get("status"), 40) or "none",
                    "path": _text((clip or {}).get("path"), 500),
                    "seconds": _num((clip or {}).get("duration_seconds")),
                    "bytes": int(_num((clip or {}).get("bytes"))),
                    "on_disk": bool((clip or {}).get("path"))
                    and Path(str(clip["path"])).is_file(),
                },
                "subtitles": {
                    "asset_id": _text((cues or {}).get("asset_id"), 80),
                    "status": _text((cues or {}).get("status"), 40) or "none",
                    "path": _text((cues or {}).get("path"), 500),
                },
                "preview_path": str(
                    frame_engine.default_preview_path(
                        _text(project.get("project_id"), 80), settings=settings
                    )
                ),
                "next": action["command"],
                #: The stage that command belongs to, or "" when the next step is a read. Same branch,
                #: same call — see :func:`_next_action`.
                "next_stage": action["stage"],
                "updated_at": _text(project.get("updated_at"), 40),
            }
        )
    return {
        "kind": "video-status",
        "projects": rows,
        "count": len(rows),
        "tools": report,
        "routes": dict(report.get("routes") or {}),
        "made_at": utc_now(),
        "cost_inr": 0.0,
    }


def _next_action(
    project: Mapping[str, Any],
    scenes: Sequence[Mapping[str, Any]],
    ready: int,
    report: Mapping[str, Any],
    clip: Mapping[str, Any] | None,
) -> dict[str, str]:
    """The one thing to do next, as the stage it belongs to *and* the command that performs it.

    ``stage`` is the branch this function took, drawn from the same names as :data:`STAGES`, and empty
    when the next step is not a write: reviewing a finished film is a read, and a project with nothing
    left has no stage either. A screen that offers a button for the next step needs that word, because
    re-reading the command sentence to find it would put a second opinion about what comes next beside
    the one written here — the two would drift the first time this phrasing changed.
    """
    identifier = _text(project.get("project_id"), 80)
    if not scenes:
        return {
            "stage": "storyboard",
            "command": f"video.py storyboard --project {identifier}",
        }
    if ready < len(scenes):
        return {
            "stage": "frames",
            "command": f"video.py frames --project {identifier} --apply",
        }
    if _text((clip or {}).get("status"), 40) != library.STATUS_READY:
        return {
            "stage": "assemble",
            "command": f"video.py assemble --project {identifier} --apply",
        }
    if _text(project.get("status"), 40) != "assembled":
        return {
            "stage": "",
            "command": f"video.py show --project {identifier} to review the film",
        }
    return {"stage": "", "command": "nothing pending: the film is filed and verified"}


# --------------------------------------------------------------------------
# the readable answer
# --------------------------------------------------------------------------


def render_markdown(report: Mapping[str, Any]) -> str:
    """One report, as prose. Handles the project, the run, the plan and the status list alike."""
    data = dict(report or {})
    kind = _text(data.get("kind"), 40)
    lines: list[str] = []
    if kind == "video-status":
        lines.extend(_status_markdown(data))
    elif kind == "video-plan":
        lines.extend(_plan_markdown(data))
    elif kind == "video-run":
        lines.extend(_run_markdown(data))
    elif kind in ("video-project", "video-project-update"):
        lines.extend(_project_markdown(data))
    elif kind == "video-scenes":
        lines.extend(_scenes_markdown(data))
    else:
        lines.append(f"## Video ({kind or 'report'})")
        lines.append("")
        lines.append(_text(json.dumps(data, indent=2, ensure_ascii=False, default=str), 6000))
    return "\n".join(lines).rstrip() + "\n"


def _heading(data: Mapping[str, Any], label: str) -> list[str]:
    return [
        f"## {label}",
        "",
        f"project: `{_text(data.get('project_id'), 80) or '—'}` · item:"
        f" `{_text(data.get('item_id'), 80) or '—'}`",
        f"shape: {_text(data.get('template'), 40) or '—'} · title: {_text(data.get('title'), 200) or '—'}",
        "",
    ]


def _project_markdown(data: Mapping[str, Any]) -> list[str]:
    lines = _heading(data, "Video project")
    project = dict(data.get("project") or data)
    lines += [
        f"- status: **{_text(project.get('status'), 40) or 'planned'}**"
        f" · render: {_text(project.get('render_state'), 40) or 'not_attempted'}"
        f" · engine: {_text(project.get('engine'), 80) or '—'}",
        f"- scenes: {len(list(data.get('rows') or project.get('scenes') or []))}"
        f" · target: {_num(project.get('target_seconds')):g}s",
    ]
    if data.get("action"):
        lines.append(f"- row: {data['action']}")
    for name in data.get("changed") or []:
        lines.append(f"- corrected: `{name}`")
    if _text(project.get("error"), 600):
        lines.append(f"- error: {_text(project.get('error'), 600)}")
    if data.get("refused"):
        lines.append("")
        for note in data["refused"]:
            lines.append(f"> Not written: {note}")
    if not data.get("applied", True):
        lines.append("")
        lines.append(f"> {_text(data.get('detail'), 400)}")
    lines += _cost_line(data)
    return lines


def _scenes_markdown(data: Mapping[str, Any]) -> list[str]:
    """The scene rows as a running order: what is on file, in what order, and which of them has a picture.

    ``record_scenes`` answers with this shape, so the same screen also serves ``video.py scenes``.
    """
    rows = [dict(row) for row in (data.get("rows") or [])]
    lines = _heading(data, "Scenes on file")
    lines += [
        f"{data.get('count', len(rows))} scene(s) · {data.get('ready', 0)} with a drawn frame"
        f" · {_num(data.get('total_seconds')):g}s of cut",
        "",
    ]
    if not rows:
        lines.append("No scene is stored for this project yet — run the storyboard stage first.")
    else:
        lines += ["| # | at | for | kind | frame | status |", "| --- | --- | --- | --- | --- | --- |"]
        for row in rows:
            lines.append(
                f"| {row.get('position')} | {_num(row.get('start_seconds')):g}s"
                f" | {_num(row.get('duration_seconds')):g}s | {_text(row.get('kind'), 40) or 'card'}"
                f" | `{_text(row.get('asset_id'), 80) or '—'}` | {_text(row.get('status'), 40)} |"
            )
    for note in data.get("notes") or []:
        lines.append(f"> {_text(note, 400)}")
    if data.get("removed_positions"):
        positions = ", ".join(str(int(v)) for v in data["removed_positions"])
        lines.append(f"- positions the re-cut dropped: {positions}")
    if not data.get("applied", True):
        lines.append("")
        lines.append(f"> {_text(data.get('detail'), 400)}")
    lines += _cost_line(data)
    return lines


def _cost_line(data: Mapping[str, Any]) -> list[str]:
    """Every video screen ends by saying what it cost, because the answer is always the same and the
    owner should not have to remember which stage is which to know it."""
    return ["", f"Cost: ₹{_num(data.get('cost_inr')):.2f} — nothing is asked of a paid service."]


def _status_markdown(data: Mapping[str, Any]) -> list[str]:
    routes = dict(data.get("routes") or {})
    ffmpeg = dict((data.get("tools") or {}).get("ffmpeg") or {})
    lines = [
        "# Video projects",
        "",
        f"{data.get('count')} project(s) · graphics: {'yes' if routes.get('draw') else 'no'}"
        f" · assembly: {'yes' if routes.get('assemble') else 'no'}"
        f" · narration: {'yes' if routes.get('narrate') else 'no'}",
        "",
    ]
    if not routes.get("assemble"):
        lines.append(
            f"> FFmpeg: {_text(ffmpeg.get('reason'), 240) or 'not measured'} —"
            f" {_text(ffmpeg.get('setup_hint'), 300) or 'the tool route is closed on this machine.'}"
        )
        lines.append("")
    if not data.get("projects"):
        lines.append("No video project has been opened yet.")
        lines += _cost_line(data)
        return lines
    lines.append("| project | shape | scenes | frames | film | next |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    for row in list(data.get("projects") or []):
        clip = dict(row.get("clip") or {})
        film = _text(clip.get("status"), 40) or "none"
        if clip.get("on_disk"):
            film += f", {_num(clip.get('seconds')):g}s"
        lines.append(
            f"| `{_text(row.get('project_id'), 80)}` | {_text(row.get('template'), 40)} |"
            f" {row.get('scene_count')} | {row.get('frames_ready')}/{row.get('scene_count')} |"
            f" {film} | {_text(row.get('next'), 200)} |"
        )
    lines.append("")
    for row in list(data.get("projects") or []):
        if _text(row.get("error"), 40):
            lines.append(
                f"- {_text(row.get('project_id'), 80)}: {_text(row.get('error'), 400)}"
            )
        if _text(row.get("preview_path"), 500):
            lines.append(f"  - preview: `{_text(row.get('preview_path'), 500)}`")
    lines += _cost_line(data)
    return lines


def _plan_markdown(data: Mapping[str, Any]) -> list[str]:
    lines = _heading(data, "What the video pipeline would do")
    for step in list(data.get("stages") or []):
        mark = "can" if step.get("can", True) else "cannot"
        lines.append(f"- **{_text(step.get('stage'), 40)}** — {mark}:")
        lines.append(f"  {_text(step.get('would'), 4000)}")
        if step.get("reason"):
            lines.append(f"  - reason: {_text(step['reason'], 400)}")
        if step.get("owner_step"):
            lines.append(f"  - owner step: {_text(step['owner_step'], 600)}")
        if step.get("writes"):
            lines.append(f"  - writes: {_text(step['writes'], 240)}")
    lines += _cost_line(data)
    return lines


def _run_ending(data: Mapping[str, Any]) -> str:
    """The last line of a walk, phrased by what the walk actually produced.

    An empty ``stopped_at`` means no stage refused to run — it does not mean there is a film. On a host
    without an encoder the pipeline runs every stage, hands the cut to the assembler and is told no, so
    "nowhere, it finished" would read as a delivered video and that is the false success §28 forbids.
    """
    halt = _text(data.get("stopped_at"), 40)
    if halt:
        return f"stopped at: {halt}"
    assembly = dict(data.get("assembly") or {})
    film = _text(data.get("film"), 500)
    if film and (assembly.get("verified") or _text(data.get("render_state"), 40) == "ready"):
        return "the cut is on disk"
    if assembly or _text(data.get("render_state"), 40):
        state = _text(
            assembly.get("status") or data.get("render_state"), 40
        ) or "the encoder said no"
        return f"stopped at: assemble — no film ({state})"
    return "every stage it was asked to run, ran"


def _run_markdown(data: Mapping[str, Any]) -> list[str]:
    lines = _heading(data, "Video run")
    lines.append(
        f"applied: {'yes' if data.get('applied') else 'no (dry run)'} · {_run_ending(data)}"
    )
    lines.append("")
    for step in list(data.get("stages") or []):
        name = _text(step.get("stage"), 40)
        detail = _text(step.get("detail"), 400)
        lines.append(f"- **{name}** — {detail or 'done'}")
        if step.get("skipped"):
            lines.append(f"  - skipped: {_text(step.get('reason'), 300)}")
        if name == "assemble":
            result = dict(step.get("result") or {})
            lines.append(
                f"  - status: {_text(result.get('status'), 40)}"
                f" · verified: {'yes' if result.get('verified') else 'no'}"
                f" · cut: {_num(result.get('total_seconds')):g}s"
            )
            if result.get("command"):
                lines.append(f"  - command: `{_text(result['command'], 4000)}`")
            if result.get("owner_step"):
                lines.append(f"  - owner step: {_text(result['owner_step'], 600)}")
    if data.get("warnings"):
        lines.append("")
        for warning in data["warnings"]:
            lines.append(f"> {_text(warning, 400)}")
    lines.append("")
    lines.append(f"- preview: `{_text(data.get('preview_path'), 500)}`")
    if data.get("film"):
        lines.append(f"- film: `{_text(data['film'], 500)}`")
    project = dict(data.get("project") or {})
    lines.append(
        f"- project row: status **{_text(project.get('status'), 40)}**,"
        f" render {_text(project.get('render_state'), 40)}"
    )
    lines.append(f"- Cost: ₹{_num(data.get('cost_inr')):.2f}. Nothing was uploaded or published.")
    return lines


__all__ = sorted(
    [
        "BATCH_ONLY_STATUSES",
        "MANIFEST_LIMIT_BYTES",
        "PROJECT_COLUMNS",
        "PROJECT_STATUSES",
        "RENDER_STATES",
        "STAGES",
        "VideoStudioError",
        "assemble_stage",
        "frames_stage",
        "get_project",
        "list_projects",
        "manifest_path",
        "open_project",
        "plan_run",
        "preview_stage",
        "project_identity",
        "read_scenes",
        "record_scenes",
        "render_markdown",
        "require_project",
        "run",
        "scene_identity",
        "status",
        "storyboard_stage",
        "stored_board",
        "update_project",
        "write_manifest",
    ]
)
