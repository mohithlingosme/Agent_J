#!/usr/bin/env python3
"""Drive the recovery path from a checkout, without installing.

The whole command line lives in :mod:`lexbrief.restore_cli` so a person at a console and any future
panel surface reach the same code. This file only puts the checkout on ``sys.path``.

    .venv\\Scripts\\python.exe scripts\\restore.py status
    .venv\\Scripts\\python.exe scripts\\restore.py drill
    .venv\\Scripts\\python.exe scripts\\restore.py restore --from lexbrief-20261211T231959694289Z.db

Run ``scripts\\restore.cmd`` with no arguments for the verb list.
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from lexbrief.restore_cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
