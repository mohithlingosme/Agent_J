#!/usr/bin/env python3
"""Drive the boot-path check and the cold-start benchmark from a checkout, without installing.

The whole command line lives in :mod:`lexbrief.startup` so a person at a console and any future
panel surface reach the same code. This file only puts the checkout on ``sys.path``.

    .venv\\Scripts\\python.exe scripts\\startup.py check
    .venv\\Scripts\\python.exe scripts\\startup.py path
    .venv\\Scripts\\python.exe scripts\\startup.py bench --no-panel

Run ``scripts\\startup.cmd`` with no arguments for the verb list.
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from lexbrief.startup import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
