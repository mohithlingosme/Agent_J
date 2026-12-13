#!/usr/bin/env python3
"""Drive the distribution layer from a checkout, without installing.

The whole command line lives in :mod:`lexbrief.distribute_cli` so the admin panel, the scheduler and a
person at a console all reach the same code. This file only puts the checkout on ``sys.path``.

    .venv\\Scripts\\python.exe scripts\\distribute.py status
    .venv\\Scripts\\python.exe scripts\\distribute.py plan --brief brf_xxxxxxxxxxxx
    .venv\\Scripts\\python.exe scripts\\distribute.py push website --brief brf_xxxxxxxxxxxx

Run ``scripts\\distribute.cmd`` with no arguments for the verb list.
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from lexbrief.distribute_cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
