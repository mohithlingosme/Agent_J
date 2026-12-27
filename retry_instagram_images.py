"""Retry image rendering for the existing Instagram pack."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

PROJECT = Path(r"C:\LexBrief")
sys.path.insert(0, str(PROJECT))

from lexbrief.config import Settings
from lexbrief.social import instagram

PACK = "brf_2d98b705f17c/20261108T125616Z"
settings = Settings.from_env()

for attempt in (1, 2):
    print(f"=== attempt {attempt} ===", flush=True)
    try:
        pack = instagram.regenerate_images(
            settings,
            PACK,
            image_count=4,
            on_progress=lambda message: print("progress:", message, flush=True),
        )
    except instagram.InstagramError as exc:
        print("InstagramError:", exc, flush=True)
        if attempt < 2:
            print("waiting 90s before another attempt", flush=True)
            time.sleep(90)
        continue
    print(json.dumps(
        {
            "status": pack.get("status"),
            "error": pack.get("error"),
            "images": pack.get("images"),
            "review": pack.get("review"),
        },
        indent=2,
        ensure_ascii=False,
    ))
    break
