#!/usr/bin/env python3
"""Drive the analytics and learning layer from a checkout, without installing.

The whole command line lives in :mod:`lexbrief.analytics_cli` so the admin panel, the scheduler and a
person at a console all reach the same code. This file only puts the checkout on ``sys.path``.

    .venv\\Scripts\\python.exe scripts\\analytics.py status
    .venv\\Scripts\\python.exe scripts\\analytics.py report weekly
    .venv\\Scripts\\python.exe scripts\\analytics.py approve prp_xxxxxxxxxxxx --actor Mohit --apply

Run ``scripts\\analytics.cmd`` with no arguments for the verb list.
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from lexbrief.analytics_cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
