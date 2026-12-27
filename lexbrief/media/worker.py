"""Media render worker: jobs queue, export assembly, file probe and QC report.

Rendering never happens inside a web request. A route (or a script) calls :func:`enqueue_render`, which
writes one row to the existing ``jobs`` table with kind ``media.render``. A worker process — either the
panel's job runner calling :func:`run_job`, or the CLI loop calling :func:`run_due` — leases that row,
runs the existing video pipeline, probes the rendered file from its own header, writes a QC report and
finishes the job. The queue gives idempotency (a deterministic job id per key), attempts (incremented
on every lease) and honest states (deferred when a tool or memory is missing, error when the pipeline
reports a failure).

QC is measured, not asserted: duration, container and size come from the file header; frame rate and
loudness are reported ``not_measured`` with the target stated, because the local header probe cannot
read them; caption timing is checked against the cue file the pipeline wrote; missing scene frames are
listed by position.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from lexbrief.creative import library
from lexbrief.jobs import JobStore, new_job_id
from lexbrief.media import assets as media_assets
from lexbrief.media import profiles
from lexbrief.storage.migrations import deterministic_id
from lexbrief.sysinfo import utc_now
from lexbrief.studio import audit
from lexbrief.video import assembly, tools
from lexbrief.video import studio as video_studio

RENDER_KIND = "media.render"
DEFAULT_WORKER = "media-worker"
DEFAULT_RETRY_MINUTES = 30.0

_QC_STATUSES: tuple[str, ...] = ("pass", "fail", "warn", "not_measured", "skipped")
_CUE_TIME = re.compile(
    r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})"
)


def _text(value: object, limit: int = 400) -> str:
    return str(value if value is not None else "").strip()[:limit]


def _stamp(now: str = "") -> str:
    return str(now or utc_now())


def _retry_after(minutes: float, *, now: str = "") -> str:
    base = _text(now) or _stamp()
    try:
        moment = datetime.fromisoformat(base)
    except ValueError:
        moment = datetime.now(timezone.utc)
    return (moment + timedelta(minutes=float(minutes))).isoformat(timespec="seconds")


# --------------------------------------------------------------------------
# FFmpeg status and file probe (MB5-05)
# --------------------------------------------------------------------------


def ffmpeg_status(settings: Any = None, *, env: tools.ToolEnvironment | None = None) -> dict[str, Any]:
    """The honest FFmpeg answer: ``available`` with its evidence, or ``unavailable`` with a reason."""
    report = tools.ffmpeg_report(env, settings=settings)
    return {
        "tool": "ffmpeg",
        "available": bool(report.get("available")),
        "state": "available" if report.get("available") else "unavailable",
        "path": _text(report.get("path")),
        "version": _text(report.get("version"), 200),
        "encoder": _text(report.get("encoder"), 60),
        "hardware_encoder": _text(report.get("hardware_encoder"), 60),
        "software_encoder": _text(report.get("software_encoder"), 60),
        "encoders": list(report.get("encoders") or []),
        "ffprobe": _text(report.get("ffprobe")),
        "reason": _text(report.get("reason"), 300),
        "setup_hint": _text(report.get("setup_hint"), 400),
        "evidence": list(report.get("evidence") or []),
        "notes": _text(report.get("notes"), 300),
        "cost_inr": 0.0,
        "checked_at": _text(report.get("checked_at"), 40) or _stamp(),
    }


def probe_file(path: object, *, settings: Any = None) -> dict[str, Any]:
    """Read what a rendered file says about itself from its own header. Never encodes anything."""
    target = Path(str(path or ""))
    if not str(target) or str(target) in (".", ""):
        return {
            "kind": "media-probe",
            "path": "",
            "exists": False,
            "state": "missing",
            "bytes": 0,
            "file_kind": "",
            "width": 0,
            "height": 0,
            "duration_seconds": 0.0,
            "sha256": "",
            "mime": "",
            "detail": "no file path was given",
        }
    facts = library.measure(target)
    exists = bool(facts.get("exists"))
    file_kind = _text(facts.get("kind"), 20)
    if not exists:
        state = "missing"
    elif file_kind in ("mp4", "mov"):
        state = "probed"
    else:
        state = "not_video"
    return {
        "kind": "media-probe",
        "path": str(target),
        "exists": exists,
        "state": state,
        "bytes": int(facts.get("bytes") or 0),
        "file_kind": file_kind,
        "width": int(facts.get("width") or 0),
        "height": int(facts.get("height") or 0),
        "duration_seconds": float(facts.get("duration_seconds") or 0.0),
        "sha256": _text(facts.get("sha256"), 80),
        "mime": _text(facts.get("mime"), 80),
        "detail": _text(facts.get("detail"), 200),
    }


# --------------------------------------------------------------------------
# queue: enqueue, lease, list
# --------------------------------------------------------------------------


def enqueue_render(
    conn: Any,
    project_id: str,
    *,
    profile_id: str = "documentary_16x9",
    idempotency_key: str = "",
    overrides: Mapping[str, Any] | None = None,
    stages: Sequence[str] | None = None,
    settings: Any = None,
    actor: str = "owner",
    now: str = "",
) -> dict[str, Any]:
    """Queue one render job. Writes the ``jobs`` row only — nothing renders here."""
    pid = _text(project_id, 80)
    if not pid:
        raise media_assets.MediaError("name a video project to render", code="invalid_request")
    try:
        project = video_studio.require_project(conn, pid)
    except video_studio.VideoStudioError as exc:
        raise media_assets.MediaError(str(exc), code="not_found") from None
    try:
        profile = profiles.resolve_profile(profile_id or "documentary_16x9", overrides)
    except profiles.ProfileError as exc:
        raise media_assets.MediaError(str(exc), code=exc.code, errors=exc.errors) from None
    asked = [_text(item, 40).lower() for item in (stages or video_studio.STAGES) if _text(item, 40)]
    unknown = sorted(set(asked) - set(video_studio.STAGES))
    if unknown:
        raise media_assets.MediaError(
            f"unknown render stage(s) {', '.join(unknown)}; stages are {', '.join(video_studio.STAGES)}",
            code="invalid_request",
        )
    wanted = [stage for stage in video_studio.STAGES if stage in asked] or list(video_studio.STAGES)
    stamp = _stamp(now)
    key = _text(idempotency_key, 120)
    if key:
        job_id = deterministic_id("job", RENDER_KIND, project["project_id"], profile["profile_id"], key)
    else:
        job_id = new_job_id("rnd")
    store = JobStore(conn)
    if key:
        existing = store.get(job_id)
        if existing is not None and existing.get("status") in ("queued", "running", "deferred", "ok"):
            return {
                "created": False,
                "job_id": job_id,
                "job": existing,
                "project_id": project["project_id"],
                "profile_id": profile["profile_id"],
                "profile": profile,
                "detail": (
                    f"job {job_id} already exists in status {existing.get('status')}; nothing new was queued"
                ),
                "worker_note": "queued only; rendering runs in the render worker, never inside a web request",
            }
    payload = {
        "project_id": project["project_id"],
        "item_id": _text(project.get("item_id"), 80),
        "profile_id": profile["profile_id"],
        "profile": profile,
        "overrides": dict(overrides or {}),
        "stages": wanted,
        "idempotency_key": key,
        "actor": _text(actor, 80) or "owner",
    }
    # A profile larger than the project's own storyboard canvas cannot be met by this render: the
    # canvas comes from the project template, so the mismatch is stated at queue time and measured
    # again by QC after the render.
    canvas_note = ""
    try:
        from lexbrief.video import storyboard as _storyboard

        spec = _storyboard.format_for(_text(project.get("template"), 40))
        if (int(spec.width), int(spec.height)) != (int(profile["width"]), int(profile["height"])):
            canvas_note = (
                f"project canvas is {spec.width}x{spec.height} but profile {profile['profile_id']}"
                f" asks {profile['width']}x{profile['height']}; QC will report the difference"
            )
    except Exception:  # noqa: BLE001 - a missing format table must not block queueing
        canvas_note = ""
    title = f"Render {_text(project.get('title'), 160) or project['project_id']} — {profile['label']}"[:200]
    job = store.create(RENDER_KIND, title, job_id=job_id, payload=payload, now=stamp)
    audit.record(
        conn,
        "media.render.enqueued",
        actor=actor,
        entity_type="render_job",
        entity_id=job_id,
        detail={
            "project_id": project["project_id"],
            "profile_id": profile["profile_id"],
            "stages": wanted,
            "idempotency_key": key,
        },
        created_at=stamp,
    )
    if conn.in_transaction:
        conn.commit()
    return {
        "created": True,
        "job_id": job_id,
        "job": job,
        "project_id": project["project_id"],
        "profile_id": profile["profile_id"],
        "profile": profile,
        "canvas_note": canvas_note,
        "detail": "queued; the render worker executes it outside any web request",
        "worker_note": "queued only; rendering runs in the render worker, never inside a web request",
    }


def lease_job(
    conn: Any, job_id: str, *, worker: str = DEFAULT_WORKER, now: str = ""
) -> dict[str, Any]:
    """Claim a queued or due-deferred render job. Only one worker leases at a time (platform rule)."""
    stamp = _stamp(now)
    store = JobStore(conn)
    job = store.get(job_id)
    if job is None or job.get("kind") != RENDER_KIND:
        raise media_assets.MediaError(f"no render job {job_id}", code="not_found")
    if job.get("status") not in ("queued", "deferred"):
        raise media_assets.MediaError(
            f"job {job_id} is {job.get('status')} and cannot be leased", code="conflict"
        )
    if job.get("status") == "deferred" and str(job.get("run_after") or "") > stamp:
        raise media_assets.MediaError(
            f"job {job_id} is deferred until {job.get('run_after')}", code="conflict"
        )
    store.start(job_id, worker=worker, now=stamp)
    audit.record(
        conn,
        "media.render.leased",
        actor=worker,
        entity_type="render_job",
        entity_id=job_id,
        detail={"attempts": int(store.get(job_id).get("attempts") or 0)},
        created_at=stamp,
    )
    if conn.in_transaction:
        conn.commit()
    return store.get(job_id) or {}


def get_render_job(conn: Any, job_id: str) -> dict[str, Any]:
    job = JobStore(conn).get(job_id)
    if job is None or job.get("kind") != RENDER_KIND:
        raise media_assets.MediaError(f"no render job {job_id}", code="not_found")
    return job


def list_render_jobs(
    conn: Any, *, project_id: str = "", limit: int = 50
) -> list[dict[str, Any]]:
    wanted = _text(project_id, 80)
    out: list[dict[str, Any]] = []
    for job in JobStore(conn).list(limit=max(50, int(limit) * 4), kind=RENDER_KIND):
        if wanted and _text((job.get("payload") or {}).get("project_id"), 80) != wanted:
            continue
        out.append(job)
        if len(out) >= max(1, int(limit)):
            break
    return out


# --------------------------------------------------------------------------
# QC report (MB5-03)
# --------------------------------------------------------------------------


def _check(
    name: str, status: str, detail: str, **extra: Any
) -> dict[str, Any]:
    entry: dict[str, Any] = {"name": name, "status": status, "detail": _text(detail, 400)}
    entry.update(extra)
    return entry


def _parse_cues(text: str) -> list[tuple[float, float]]:
    cues: list[tuple[float, float]] = []
    for match in _CUE_TIME.finditer(text or ""):
        h1, m1, s1, ms1, h2, m2, s2, ms2 = (int(g) for g in match.groups())
        start = h1 * 3600 + m1 * 60 + s1 + ms1 / 1000.0
        end = h2 * 3600 + m2 * 60 + s2 + ms2 / 1000.0
        cues.append((round(start, 3), round(end, 3)))
    return cues


def _caption_path(
    conn: Any, project: Mapping[str, Any], report: Mapping[str, Any]
) -> str:
    assembly_out = report.get("assembly") if isinstance(report.get("assembly"), Mapping) else {}
    subtitles = assembly_out.get("subtitles") if isinstance(assembly_out, Mapping) else {}
    if isinstance(subtitles, Mapping) and _text(subtitles.get("path")):
        return _text(subtitles.get("path"), 500)
    item_id = _text(project.get("item_id"), 80)
    if not item_id:
        return ""
    rows = conn.execute(
        "SELECT path, detail_json FROM media_assets WHERE item_id = ? AND role = 'subtitles'"
        " ORDER BY updated_at DESC, asset_id DESC LIMIT 20",
        (item_id,),
    ).fetchall()
    for row in rows:
        path = _text(row["path"], 500)
        try:
            detail = json.loads(row["detail_json"] or "{}")
        except ValueError:
            detail = {}
        if not Path(path).is_file():
            continue
        if isinstance(detail, Mapping) and detail.get("project_id"):
            if _text(detail.get("project_id"), 80) == _text(project.get("project_id"), 80):
                return path
    return ""


def build_qc(
    conn: Any,
    project_id: str,
    *,
    profile: Mapping[str, Any] | None = None,
    run_report: Mapping[str, Any] | None = None,
    settings: Any = None,
    now: str = "",
) -> dict[str, Any]:
    """The QC report for one project: duration, resolution, audio level, captions, missing assets."""
    stamp = _stamp(now)
    try:
        project = video_studio.require_project(conn, project_id)
    except video_studio.VideoStudioError as exc:
        raise media_assets.MediaError(str(exc), code="not_found") from None
    report = dict(run_report or {})
    assembly_out = report.get("assembly") if isinstance(report.get("assembly"), Mapping) else {}
    scenes = video_studio.read_scenes(conn, project["project_id"])
    manifest = project.get("manifest") if isinstance(project.get("manifest"), Mapping) else {}
    board_scenes = list(manifest.get("scenes") or []) if manifest else []
    planned = round(sum(float(scene.get("duration_seconds") or 0) for scene in scenes), 3)
    if not planned and board_scenes:
        planned = round(
            sum(float(scene.get("duration_seconds") or 0) for scene in board_scenes), 3
        )
    if not planned:
        planned = round(float(project.get("target_seconds") or 0), 3)
    film = _text(report.get("film") or project.get("output_path"), 500)
    probe = probe_file(film, settings=settings) if film else probe_file("", settings=settings)
    prof = dict(profile or {})
    checks: list[dict[str, Any]] = []

    # 1. output file
    if probe["exists"] and probe["bytes"] > 0:
        video_ok = probe["file_kind"] in ("mp4", "mov")
        checks.append(
            _check(
                "output file",
                "pass" if video_ok else "fail",
                f"{probe['bytes']} B, kind {probe['file_kind'] or 'unreadable'} at {probe['path']}",
            )
        )
    elif film:
        checks.append(
            _check(
                "output file",
                "fail",
                f"no rendered file at {film}: the assembly did not leave a film",
            )
        )
    else:
        checks.append(
            _check(
                "output file",
                "not_measured",
                _text(assembly_out.get("reason"), 240)
                or "no film has been assembled for this project yet",
            )
        )

    # 2. duration
    if probe["exists"] and probe["duration_seconds"] > 0 and planned > 0:
        tolerance = max(assembly.DURATION_TOLERANCE_SECONDS, round(planned * 0.02, 3))
        gap = abs(probe["duration_seconds"] - planned)
        checks.append(
            _check(
                "duration",
                "pass" if gap <= tolerance else "fail",
                f"{probe['duration_seconds']:g}s read from the header, {planned:.2f}s planned"
                f" (±{tolerance:g}s)",
                measured_seconds=probe["duration_seconds"],
                planned_seconds=planned,
            )
        )
    else:
        checks.append(
            _check(
                "duration",
                "not_measured",
                "no rendered file with a readable duration"
                + (f"; {planned:.2f}s planned" if planned else ""),
                planned_seconds=planned,
            )
        )

    # 3. resolution
    if prof:
        if probe["exists"] and probe["width"] and probe["height"]:
            wanted = (int(prof["width"]), int(prof["height"]))
            got = (probe["width"], probe["height"])
            checks.append(
                _check(
                    "resolution",
                    "pass" if got == wanted else "fail",
                    f"{got[0]}x{got[1]} read from the header, profile {prof['profile_id']} asks"
                    f" {wanted[0]}x{wanted[1]}",
                )
            )
        else:
            checks.append(
                _check(
                    "resolution",
                    "not_measured",
                    f"profile {prof.get('profile_id', '')} asks"
                    f" {prof.get('width')}x{prof.get('height')}; no rendered file to measure",
                )
            )
    else:
        checks.append(_check("resolution", "not_measured", "no export profile was attached"))

    # 4. frame rate
    if prof:
        checks.append(
            _check(
                "frame rate",
                "not_measured",
                f"target {int(prof['fps'])} fps; the local header probe does not read frame rate",
            )
        )
    else:
        checks.append(_check("frame rate", "not_measured", "no export profile was attached"))

    # 5. loudness
    if prof:
        checks.append(
            _check(
                "loudness",
                "not_measured",
                f"target {float(prof['audio_loudness_lufs']):g} LUFS at {int(prof['audio_bitrate_kbps'])}"
                " kbps; loudness is not analysed by the local header probe",
                target_lufs=float(prof["audio_loudness_lufs"]),
            )
        )
    else:
        checks.append(_check("loudness", "not_measured", "no export profile was attached"))

    # 6. caption sync
    style = str(prof.get("caption_style") or "") if prof else ""
    cue_path = _caption_path(conn, project, report)
    if style in ("none", ""):
        checks.append(
            _check("captions", "skipped", "the profile does not ask for captions")
            if prof
            else _check("captions", "not_measured", "no export profile was attached")
        )
    elif cue_path and Path(cue_path).is_file():
        try:
            cue_text = Path(cue_path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            cue_text = ""
        cues = _parse_cues(cue_text)
        expected = probe["duration_seconds"] if probe["duration_seconds"] > 0 else planned
        if not cues:
            checks.append(
                _check("captions", "fail", f"{cue_path} holds no timestamped cues")
            )
        else:
            first_start = cues[0][0]
            last_end = max(end for _, end in cues)
            ordered = all(end >= start for start, end in cues) and all(
                cues[i][0] >= cues[i - 1][0] for i in range(1, len(cues))
            )
            tolerance = max(assembly.DURATION_TOLERANCE_SECONDS, 1.0)
            drift = abs(last_end - expected) if expected > 0 else 0.0
            ok = ordered and expected > 0 and drift <= tolerance and first_start <= 1.5
            checks.append(
                _check(
                    "captions",
                    "pass" if ok else "fail",
                    f"{len(cues)} cue(s) in {Path(cue_path).name}; first starts {first_start:.2f}s,"
                    f" last ends {last_end:.2f}s, picture runs {expected:.2f}s"
                    f" (drift {drift:.2f}s, tolerance {tolerance:g}s)",
                    cues=len(cues),
                    last_end_seconds=last_end,
                    expected_seconds=expected,
                )
            )
    else:
        assembly_status = (
            _text(assembly_out.get("status"), 30).lower() if isinstance(assembly_out, Mapping) else ""
        )
        render_state = _text(report.get("render_state"), 30).lower()
        # A caption file is only expected from a render that actually reached the encode. An absent
        # FFmpeg, a deferred RAM floor or a job that never ran leaves this unmeasured instead of failing.
        attempted = render_state in ("ready", "failed") or (
            bool(assembly_out) and assembly_status not in ("", "unavailable", "deferred")
        )
        if attempted:
            checks.append(
                _check(
                    "captions",
                    "fail",
                    f"the profile asks for {style} captions but no cue file was written",
                )
            )
        else:
            blocked = (
                _text(assembly_out.get("reason"), 200) if isinstance(assembly_out, Mapping) else ""
            )
            checks.append(
                _check(
                    "captions",
                    "not_measured",
                    f"the profile asks for {style} captions; the render has not reached assembly"
                    + (f": {blocked}" if blocked else ""),
                )
            )

    # 7. missing assets
    missing: list[dict[str, Any]] = []
    for scene in scenes:
        asset_id = _text(scene.get("asset_id"), 80)
        if not asset_id or not scene.get("on_disk"):
            missing.append(
                {
                    "position": scene.get("position"),
                    "scene_id": _text(scene.get("scene_id"), 80),
                    "asset_id": asset_id,
                    "reason": "no frame asset" if not asset_id else "frame file missing",
                }
            )
    if not scenes:
        checks.append(
            _check("missing assets", "not_measured", "the project has no scenes yet")
        )
    elif missing:
        checks.append(
            _check(
                "missing assets",
                "fail",
                f"{len(missing)} of {len(scenes)} scene frame(s) are missing",
                missing=missing[:50],
            )
        )
    else:
        checks.append(
            _check(
                "missing assets",
                "pass",
                f"{len(scenes)} scene frame(s), every asset is on disk",
            )
        )

    counts = {name: 0 for name in _QC_STATUSES}
    for check in checks:
        counts[str(check["status"])] = counts.get(str(check["status"]), 0) + 1
    ok = counts.get("fail", 0) == 0
    if ok and probe["exists"]:
        status = "passed"
    elif not ok:
        status = "failed"
    else:
        status = "incomplete"
    return {
        "kind": "media-qc",
        "project_id": project["project_id"],
        "item_id": _text(project.get("item_id"), 80),
        "profile_id": _text(prof.get("profile_id"), 80),
        "checked_at": stamp,
        "output_path": film,
        "ok": ok,
        "complete": bool(ok and probe["exists"]),
        "status": status,
        "counts": counts,
        "checks": checks,
        "missing_assets": missing[:50],
        "probe": probe,
        "planned_seconds": planned,
        "planned_scenes": len(scenes) if scenes else len(board_scenes),
        "targets": (
            {
                "width": int(prof["width"]),
                "height": int(prof["height"]),
                "fps": int(prof["fps"]),
                "video_bitrate_kbps": int(prof["video_bitrate_kbps"]),
                "audio_bitrate_kbps": int(prof["audio_bitrate_kbps"]),
                "audio_loudness_lufs": float(prof["audio_loudness_lufs"]),
                "caption_style": style,
            }
            if prof
            else {}
        ),
        "basis": "file header and stored rows; frame rate and loudness are not measured locally",
    }


def record_qc(
    conn: Any,
    project_id: str,
    qc: Mapping[str, Any],
    *,
    job_id: str = "",
    asset_id: str = "",
    actor: str = "system",
    now: str = "",
) -> dict[str, Any]:
    """Write the QC report onto the export asset (when there is one) and audit it."""
    stamp = _stamp(now)
    written = ""
    if asset_id:
        existing = library.get_asset(conn, asset_id)
        if existing is not None:
            detail = dict(existing.get("detail") or {})
            detail["qc_report"] = dict(qc)
            conn.execute(
                "UPDATE media_assets SET detail_json = ?, updated_at = ? WHERE asset_id = ?",
                (json.dumps(detail, ensure_ascii=False), stamp, existing["asset_id"]),
            )
            written = existing["asset_id"]
    audit.record(
        conn,
        "media.render.qc_recorded",
        actor=actor,
        entity_type="video_project",
        entity_id=_text(project_id, 80),
        detail={
            "job_id": _text(job_id, 80),
            "asset_id": written,
            "status": _text(qc.get("status"), 20),
            "ok": bool(qc.get("ok")),
            "failed": int((qc.get("counts") or {}).get("fail", 0)),
            "not_measured": int((qc.get("counts") or {}).get("not_measured", 0)),
        },
        created_at=stamp,
    )
    if conn.in_transaction:
        conn.commit()
    return dict(qc)


def latest_qc(
    conn: Any, *, project_id: str = "", item_id: str = ""
) -> dict[str, Any] | None:
    """The most recent QC report stored for a project (from its render job or export asset)."""
    pid = _text(project_id, 80)
    iid = _text(item_id, 80)
    rows = conn.execute(
        "SELECT job_id, payload_json, result_json, status, finished_at, updated_at FROM jobs"
        " WHERE kind = ? AND status IN ('ok', 'error', 'deferred') ORDER BY rowid DESC LIMIT 200",
        (RENDER_KIND,),
    ).fetchall()
    for row in rows:
        try:
            result = json.loads(row["result_json"] or "{}")
        except ValueError:
            continue
        if not isinstance(result, Mapping):
            continue
        qc = result.get("qc")
        if not isinstance(qc, Mapping):
            continue
        if pid and _text(result.get("project_id"), 80) != pid:
            continue
        if iid and _text(result.get("item_id"), 80) != iid:
            continue
        return {
            **dict(qc),
            "job_id": str(row["job_id"]),
            "job_status": str(row["status"]),
            "source": "render_job",
        }
    rows = conn.execute(
        "SELECT * FROM media_assets WHERE role = 'video_export'"
        " ORDER BY updated_at DESC, rowid DESC LIMIT 100"
    ).fetchall()
    for row in rows:
        asset = library._hydrate(dict(row)) or {}
        detail = asset.get("detail") or {}
        qc = detail.get("qc_report") if isinstance(detail, Mapping) else None
        if not isinstance(qc, Mapping):
            continue
        if pid and _text(detail.get("project_id") or qc.get("project_id"), 80) != pid:
            continue
        if iid and _text(asset.get("item_id"), 80) != iid:
            continue
        return {**dict(qc), "asset_id": asset["asset_id"], "source": "media_asset"}
    return None


# --------------------------------------------------------------------------
# executing a render job
# --------------------------------------------------------------------------


def _condense_run(run_report: Mapping[str, Any]) -> dict[str, Any]:
    stages: list[dict[str, Any]] = []
    for step in run_report.get("stages") or []:
        if not isinstance(step, Mapping):
            continue
        stages.append(
            {
                "stage": _text(step.get("stage"), 40),
                "status": _text(step.get("status"), 40),
                "skipped": bool(step.get("skipped")),
                "blocked": _text(step.get("blocked"), 240),
                "reason": _text(step.get("reason"), 300),
                "detail": _text(step.get("detail"), 300),
                "count": int(step.get("count") or 0) if str(step.get("count") or "").isdigit() else 0,
                "ready": int(step.get("ready") or 0) if str(step.get("ready") or "").isdigit() else 0,
            }
        )
    return {
        "stages": stages,
        "stopped_at": _text(run_report.get("stopped_at"), 40),
        "film": _text(run_report.get("film"), 500),
        "render_state": _text(run_report.get("render_state"), 40),
        "warnings": [_text(w, 300) for w in (run_report.get("warnings") or [])][:20],
    }


def _failure_summary(qc: Mapping[str, Any]) -> str:
    failed = [
        f"{check['name']}: {check['detail']}"
        for check in qc.get("checks") or []
        if check.get("status") == "fail"
    ]
    return "; ".join(failed)[:900]


def _stopped_reason(stopped: str, run_report: Mapping[str, Any]) -> tuple[str, bool]:
    """``(reason, is_deferral)`` for the stage the pipeline stopped at."""
    steps = [s for s in (run_report.get("stages") or []) if isinstance(s, Mapping)]
    step = next((s for s in steps if _text(s.get("stage"), 40) == stopped), None) or {}
    reason = (
        _text(step.get("reason"), 400)
        or _text(step.get("detail"), 400)
        or _text(step.get("blocked"), 400)
        or "; ".join(str(w) for w in (run_report.get("warnings") or []))[:400]
        or f"the render stopped at the {stopped} stage"
    )
    status = _text(step.get("status"), 30).lower()
    if stopped == "frames" and step.get("skipped"):
        return reason, True
    if stopped == "assemble" and status in ("deferred", "unavailable"):
        return reason, True
    if status in ("deferred", "unavailable"):
        return reason, True
    return reason, False


def run_job(
    conn: Any,
    job_id: str,
    *,
    settings: Any = None,
    worker: str = DEFAULT_WORKER,
    runner: Callable[..., tuple[int, str, str]] | None = None,
    pipeline: Callable[..., Mapping[str, Any]] | None = None,
    env: tools.ToolEnvironment | None = None,
    min_free_mb: int | None = None,
    now: str = "",
) -> dict[str, Any]:
    """Lease and execute one render job, finishing it honestly as ok, deferred or error.

    ``pipeline`` and ``runner`` are the seams tests use in place of the real video pipeline and FFmpeg
    process. Without ``pipeline`` the real FFmpeg check gates the job first: a missing FFmpeg defers the
    job with the tool's own reason and setup hint instead of pretending the film exists.
    """
    stamp = _stamp(now)
    store = JobStore(conn)
    job = lease_job(conn, job_id, worker=worker, now=stamp)
    payload = job.get("payload") if isinstance(job.get("payload"), Mapping) else {}
    project_id = _text(payload.get("project_id"), 80)
    try:
        profile = (
            profiles.validate_profile(payload["profile"])
            if isinstance(payload.get("profile"), Mapping) and payload.get("profile")
            else profiles.get_profile(_text(payload.get("profile_id"), 80) or "documentary_16x9")
        )
    except (profiles.ProfileError, KeyError) as exc:
        return _finish(
            conn,
            store,
            job_id,
            "error",
            base_result={
                "kind": "media-render",
                "job_id": job_id,
                "project_id": project_id,
                "item_id": _text(payload.get("item_id"), 80),
            },
            reason=f"the job payload holds no valid export profile: {exc}",
            worker=worker,
            stamp=stamp,
        )
    stages = [
        s for s in (payload.get("stages") or list(video_studio.STAGES)) if s in video_studio.STAGES
    ] or list(video_studio.STAGES)
    base: dict[str, Any] = {
        "kind": "media-render",
        "job_id": job_id,
        "project_id": project_id,
        "item_id": _text(payload.get("item_id"), 80),
        "profile_id": profile["profile_id"],
        "profile": profile,
        "stages": stages,
        "worker": worker,
    }

    ffmpeg = ffmpeg_status(settings, env=env)
    if pipeline is None and "assemble" in stages and not ffmpeg["available"]:
        qc = build_qc(
            conn,
            project_id,
            profile=profile,
            run_report={
                "render_state": "unavailable",
                "assembly": {"status": "unavailable", "reason": ffmpeg["reason"]},
            },
            settings=settings,
            now=stamp,
        )
        result = {
            **base,
            "status": "deferred",
            "render_state": "unavailable",
            "film": "",
            "export_asset_id": "",
            "ffmpeg": ffmpeg,
            "qc": qc,
            "reason": ffmpeg["reason"],
            "setup_hint": ffmpeg["setup_hint"],
            "finished_at": stamp,
        }
        return _finish(
            conn,
            store,
            job_id,
            "deferred",
            base_result=result,
            reason=ffmpeg["reason"],
            worker=worker,
            stamp=stamp,
            retry_minutes=DEFAULT_RETRY_MINUTES,
        )

    store.progress(job_id, "rendering", now=stamp)
    if conn.in_transaction:
        conn.commit()
    try:
        if pipeline is not None:
            run_report = dict(
                pipeline(conn, project_id, settings=settings, stages=stages, profile=profile, job=job)
                or {}
            )
        else:
            run_report = video_studio.run(
                conn,
                project_id,
                settings=settings,
                stages=stages,
                apply=True,
                encoder="",
                fps=int(profile["fps"]),
                crf=int(profile["crf"]),
                preset=str(profile["preset"]),
                subtitle_style=str(profile["caption_style"]),
                capabilities=tools.capabilities(settings, conn=conn),
                runner=runner,
                min_free_mb=min_free_mb,
                now=stamp,
            )
    except video_studio.VideoStudioError as exc:
        try:
            qc = build_qc(conn, project_id, profile=profile, run_report={}, settings=settings, now=stamp)
        except media_assets.MediaError:
            qc = {}
        result = {
            **base,
            "status": "error",
            "render_state": "failed",
            "film": "",
            "export_asset_id": "",
            "qc": qc,
            "reason": str(exc)[:400],
            "finished_at": stamp,
        }
        return _finish(
            conn, store, job_id, "error", base_result=result, reason=str(exc), worker=worker, stamp=stamp
        )
    except Exception as exc:  # noqa: BLE001 - a worker must record the failure, not die on it
        reason = f"the render pipeline failed: {type(exc).__name__}: {exc}"[:400]
        result = {
            **base,
            "status": "error",
            "render_state": "failed",
            "film": "",
            "export_asset_id": "",
            "qc": {},
            "reason": reason,
            "finished_at": stamp,
        }
        return _finish(
            conn, store, job_id, "error", base_result=result, reason=reason, worker=worker, stamp=stamp
        )

    try:
        project = video_studio.get_project(conn, project_id) or {}
    except video_studio.VideoStudioError:
        project = {}
    film = _text(run_report.get("film") or project.get("output_path"), 500)
    qc = build_qc(
        conn, project_id, profile=profile, run_report=run_report, settings=settings, now=stamp
    )
    probe = probe_file(film, settings=settings) if film else probe_file("")
    export_asset_id = ""
    if probe["exists"] and probe["file_kind"] in ("mp4", "mov"):
        item_id = _text(project.get("item_id") or base["item_id"], 80)
        export_asset_id = library.asset_id_for(item_id=item_id, role="video_export", path=film)
        enc = run_report.get("assembly") if isinstance(run_report.get("assembly"), Mapping) else {}
        encoder = dict(enc.get("encoder") or {}) if isinstance(enc.get("encoder"), Mapping) else {}
        detail = media_assets.generated_provenance(
            "ffmpeg",
            source=f"assembled on this machine by FFmpeg from project {project_id}'s scene frames",
            licence_basis=(
                "platform-owned frames and text; any narration voice licence is recorded on the"
                " voice-over asset"
            ),
            permitted_uses=("video export",),
        ) | {
            "project_id": project_id,
            "profile_id": profile["profile_id"],
            "profile": profile,
            "title": _text(project.get("title"), 200),
            "template": _text(project.get("template"), 40),
            "render_state": _text(run_report.get("render_state"), 40),
            "qc_report": qc,
        }
        library.register_asset(
            conn,
            film,
            item_id=item_id,
            role="video_export",
            asset_id=export_asset_id,
            provider="ffmpeg",
            provider_state=library.STATUS_READY,
            model=_text(encoder.get("encoder"), 120),
            licence="",
            rights_reviewed=False,
            status=library.STATUS_READY,
            detail=detail,
            settings=settings,
            now=stamp,
        )
    record_qc(conn, project_id, qc, job_id=job_id, asset_id=export_asset_id, actor=worker, now=stamp)

    stopped = _text(run_report.get("stopped_at"), 40)
    render_state = _text(run_report.get("render_state"), 40)
    status = "ok"
    reason = ""
    retry = 0.0
    if stopped:
        reason, deferrable = _stopped_reason(stopped, run_report)
        if deferrable:
            status, retry = "deferred", DEFAULT_RETRY_MINUTES
        else:
            status = "error"
    elif not (probe["exists"] and qc.get("ok")):
        status = "error"
        reason = _failure_summary(qc) or _text(
            (run_report.get("assembly") or {}).get("reason")
            if isinstance(run_report.get("assembly"), Mapping)
            else "",
            400,
        ) or "the render finished without a verified film"

    result = {
        **base,
        "status": status,
        "render_state": render_state,
        "film": film,
        "export_asset_id": export_asset_id,
        "probe": probe,
        "qc": qc,
        "run": _condense_run(run_report),
        "reason": reason,
        "ffmpeg": {
            "state": ffmpeg["state"],
            "encoder": ffmpeg["encoder"],
            "version": ffmpeg["version"],
        },
        "finished_at": stamp,
    }
    return _finish(
        conn,
        store,
        job_id,
        status,
        base_result=result,
        reason=reason,
        worker=worker,
        stamp=stamp,
        retry_minutes=retry,
    )


def _finish(
    conn: Any,
    store: JobStore,
    job_id: str,
    status: str,
    *,
    base_result: Mapping[str, Any],
    reason: str,
    worker: str,
    stamp: str,
    retry_minutes: float = 0.0,
) -> dict[str, Any]:
    result = dict(base_result)
    result["status"] = status
    message = (
        f"rendered {result.get('film') or ''}".strip()
        if status == "ok"
        else _text(reason, 300) or status
    )
    job = store.finish(
        job_id,
        status,
        result=result,
        error=_text(reason, 2000) if status == "error" else (_text(reason, 2000) if status == "deferred" else ""),
        message=message,
        run_after=_retry_after(retry_minutes, now=stamp) if status == "deferred" and retry_minutes else "",
        now=stamp,
    )
    audit.record(
        conn,
        "media.render.finished",
        actor=worker,
        entity_type="render_job",
        entity_id=job_id,
        detail={
            "project_id": _text(result.get("project_id"), 80),
            "profile_id": _text(result.get("profile_id"), 80),
            "status": status,
            "qc_status": _text((result.get("qc") or {}).get("status"), 20),
            "film": _text(result.get("film"), 300),
        },
        created_at=stamp,
    )
    if conn.in_transaction:
        conn.commit()
    return job or {}


def run_due(
    conn: Any,
    *,
    settings: Any = None,
    limit: int = 1,
    worker: str = DEFAULT_WORKER,
    runner: Callable[..., tuple[int, str, str]] | None = None,
    pipeline: Callable[..., Mapping[str, Any]] | None = None,
    env: tools.ToolEnvironment | None = None,
    min_free_mb: int | None = None,
    now: str = "",
) -> dict[str, Any]:
    """The worker loop entry point: execute at most ``limit`` due render jobs, one at a time."""
    stamp = _stamp(now)
    store = JobStore(conn)
    due = store.due(kind=RENDER_KIND, now=stamp, limit=max(1, int(limit)))
    processed: list[dict[str, Any]] = []
    for job in due:
        finished = run_job(
            conn,
            str(job["job_id"]),
            settings=settings,
            worker=worker,
            runner=runner,
            pipeline=pipeline,
            env=env,
            min_free_mb=min_free_mb,
            now=stamp,
        )
        processed.append(
            {
                "job_id": str(finished.get("job_id") or job["job_id"]),
                "status": str(finished.get("status") or ""),
                "message": _text(finished.get("message"), 300),
                "project_id": _text((finished.get("result") or {}).get("project_id"), 80),
                "qc_status": _text(((finished.get("result") or {}).get("qc") or {}).get("status"), 20),
            }
        )
    return {
        "kind": "media-worker",
        "processed": processed,
        "count": len(processed),
        "checked_at": stamp,
        "note": "rendering runs in the worker loop, never inside a web request",
    }
