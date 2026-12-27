"""Generate one live Instagram pack for the published example brief."""

from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT = Path(r"C:\LexBrief")
sys.path.insert(0, str(PROJECT))

from lexbrief.config import Settings
from lexbrief.social import instagram
from lexbrief.storage.repo import Repository, connect

BRIEF = "brf_2d98b705f17c"
settings = Settings.from_env()
repo = Repository(connect(settings.database_file))
try:
    pack = instagram.generate_pack(
        settings,
        repo,
        BRIEF,
        images=True,
        image_count=4,
        on_progress=lambda message: print("progress:", message, flush=True),
    )
finally:
    repo.conn.close()

print(json.dumps(
    {
        "pack_id": pack.get("pack_id"),
        "status": pack.get("status"),
        "error": pack.get("error"),
        "caption_words": len(str(pack.get("caption") or "").split()),
        "caption": pack.get("caption"),
        "hashtags": pack.get("hashtags"),
        "image_prompt": pack.get("image_prompt"),
        "alt_text": pack.get("alt_text"),
        "images": pack.get("images"),
        "review": pack.get("review"),
    },
    indent=2,
    ensure_ascii=False,
))
