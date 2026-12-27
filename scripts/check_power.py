"""Direct runner for the read-only power audit.

    .venv\\Scripts\\python.exe scripts\\check_power.py
    .venv\\Scripts\\python.exe scripts\\check_power.py --skip-ollama
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lexbrief.power.audit import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
