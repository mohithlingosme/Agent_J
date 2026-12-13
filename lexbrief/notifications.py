"""A plain-text nudge when briefs are waiting for review.

The daily agent writes ``data/notifications/pending.txt`` when a run finishes
with pending briefs, and the admin panel refreshes it after approve/reject so the
count never lies. When nothing is pending the file is removed, so its presence
always means "there is something to review".

Nothing here publishes anything. It only points the operator at the localhost
admin panel, where approval is still an explicit action.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from lexbrief.config import Settings
from lexbrief.runlog import append_log
from lexbrief.storage.repo import Repository

FILENAME = "pending.txt"
MAX_LISTED = 12


def notifications_root(settings: Settings) -> Path:
    return (Path(settings.data_root) / "notifications").resolve()


def pending_path(settings: Settings) -> Path:
    return notifications_root(settings) / FILENAME


def admin_review_url(settings: Settings) -> str:
    return f"http://127.0.0.1:{settings.admin_port}/cms"


def _render(
    settings: Settings,
    rows: list[dict[str, Any]],
    *,
    new_count: int | None,
    run_id: str,
    written_at: str,
) -> str:
    count = len(rows)
    lines = [
        "LexBrief — briefs waiting for review",
        f"Written: {written_at}",
    ]
    if run_id:
        lines.append(f"Run: {run_id}")
    lines.append(f"Pending briefs: {count}")
    if new_count is not None:
        lines.append(f"New this run: {new_count}")
    lines += [
        "",
        "Review and approve them in the admin panel (localhost only):",
        f"  {admin_review_url(settings)}",
        "",
        "Waiting:",
    ]
    for row in rows[:MAX_LISTED]:
        headline = " ".join(str(row.get("headline") or "").split())
        lines.append(f"  - {row.get('brief_id')}  {headline}")
    if count > MAX_LISTED:
        lines.append(f"  … and {count - MAX_LISTED} more in the review queue.")
    lines += [
        "",
        "Nothing is published until you approve it. Rejected briefs are deleted.",
        "",
    ]
    return "\n".join(lines)


def write_pending_notification(
    settings: Settings,
    repo: Repository,
    *,
    new_count: int | None = None,
    run_id: str = "",
) -> Path | None:
    """Write the pending nudge, or remove it when nothing is pending.

    Returns the file path when written, ``None`` when there is nothing to review.
    A failure here must never break a run, so callers wrap this best-effort; the
    function itself only raises on a genuine write error.
    """
    from lexbrief.social.common import now_iso

    rows = repo.list_pending(limit=1000)
    path = pending_path(settings)
    if not rows:
        path.unlink(missing_ok=True)
        return None

    path.parent.mkdir(parents=True, exist_ok=True)
    text = _render(
        settings,
        rows,
        new_count=new_count,
        run_id=run_id,
        written_at=now_iso(),
    )
    # Atomic replace so a watcher never reads a half-written file.
    temporary = path.with_name(f".{FILENAME}.tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)
    append_log(
        settings,
        "notifications",
        f"pending={len(rows)} new={new_count if new_count is not None else '-'} "
        f"run={run_id or '-'} file={path}",
    )
    if os.getenv("LEXBRIEF_DESKTOP_NOTIFY", "").strip() == "1":
        _desktop_toast(
            "LexBrief: briefs waiting for review",
            f"{len(rows)} pending. Open {admin_review_url(settings)}",
        )
    return path


def _desktop_toast(title: str, body: str) -> bool:
    """Best-effort Windows toast. Off unless LEXBRIEF_DESKTOP_NOTIFY=1."""
    if sys.platform != "win32":
        return False
    safe_title = title.replace("'", "''")
    safe_body = body.replace("'", "''")
    script = (
        "$ErrorActionPreference='Stop';"
        f"$title='{safe_title}';$body='{safe_body}';"
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, "
        "ContentType = WindowsRuntime] | Out-Null;"
        "$template=[Windows.UI.Notifications.ToastNotificationManager]::"
        "GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
        "$nodes=$template.GetElementsByTagName('text');"
        "$nodes.Item(0).AppendChild($template.CreateTextNode($title)) | Out-Null;"
        "$nodes.Item(1).AppendChild($template.CreateTextNode($body)) | Out-Null;"
        "$toast=[Windows.UI.Notifications.ToastNotification]::new($template);"
        "[Windows.UI.Notifications.ToastNotificationManager]::"
        "CreateToastNotifier('LexBrief').Show($toast);"
    )
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            timeout=15,
            check=False,
        )
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
