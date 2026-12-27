"""Direct runner for the Phase 0 benchmark.

    .venv\\Scripts\\python.exe scripts\\bench_deepseek.py --check
    .venv\\Scripts\\python.exe scripts\\bench_deepseek.py --contexts 2048,4096
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lexbrief.bench import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
