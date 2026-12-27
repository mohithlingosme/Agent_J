"""Generate the live YouTube weekly pack from published briefs."""

from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT = Path(r"C:\LexBrief")
sys.path.insert(0, str(PROJECT))

from lexbrief.config import Settings
from lexbrief.social import youtube
from lexbrief.storage.repo import Repository, connect

settings = Settings.from_env()
repo = Repository(connect(settings.database_file))
try:
    pack = youtube.generate_weekly_pack(
        settings,
        repo,
        on_progress=lambda message: print("progress:", message, flush=True),
    )
finally:
    repo.conn.close()

print(json.dumps(
    {
        "pack_name": pack.get("pack_name"),
        "week": pack.get("week"),
        "status": pack.get("status"),
        "source_brief_ids": pack.get("source_brief_ids"),
        "title_options": pack.get("title_options"),
        "hook": pack.get("hook"),
        "chapters": pack.get("chapters"),
        "outro": pack.get("outro"),
        "description": pack.get("description"),
        "tags": pack.get("tags"),
        "thumbnail_idea": pack.get("thumbnail_idea"),
        "script_path": pack.get("script_path"),
    },
    indent=2,
    ensure_ascii=False,
))
