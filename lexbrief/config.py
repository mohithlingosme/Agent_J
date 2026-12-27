"""Single source of truth for LexBrief settings.

Precedence, highest first:

    1. an explicit constructor argument (tests, future CLI flags)
    2. an environment variable
    3. the literal default below

Unlike the NexLexHub original, nothing is resolved at import time: ``Settings.from_env()``
is called by the CLI or a run, so tests can construct settings without mutating the
process environment and a long-lived interpreter never freezes a stale snapshot.

Two values are deliberately not configurable: the model is fixed to
``deepseek-r1:latest`` and only one AI job may run at a time. Both are hard project
constraints, not tuning knobs.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from lexbrief import __version__

PROJECT_ROOT = Path(__file__).resolve().parents[1]

MODEL = "deepseek-r1:latest"
MAX_CONCURRENT_JOBS = 1
DOMAINS = ("law", "business", "finance", "technology", "ai")

DEFAULT_DATA_ROOT = PROJECT_ROOT / "data"

# Conservative until the Phase 0 benchmark on the 8 GB target says otherwise.
DEFAULT_MAX_CTX = 2048
DEFAULT_MAX_PREDICT_EXTRACTION = 800
DEFAULT_MAX_PREDICT_BRIEF = 1200
DEFAULT_MIN_FREE_RAM_MB = 1500

DEFAULT_HTTP_USER_AGENT = (
    "LexBrief/0.1 (+https://localhost; news research agent; contact: operator)"
)


def _report_fallback(name: str, raw: str, default: object) -> None:
    print(f"lexbrief config: {name}={raw!r} is not usable, using {default!r}", file=sys.stderr)


def _env_str(name: str, default: str) -> str:
    value = os.getenv(name)
    return value.strip() if value and value.strip() else default


def _env_int(
    name: str,
    default: int,
    *,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError:
        _report_fallback(name, raw, default)
        return default
    if (minimum is not None and value < minimum) or (
        maximum is not None and value > maximum
    ):
        _report_fallback(name, raw, default)
        return default
    return value


def _env_float(
    name: str,
    default: float,
    *,
    minimum: float | None = None,
    maximum: float | None = None,
) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError:
        _report_fallback(name, raw, default)
        return default
    if (minimum is not None and value < minimum) or (
        maximum is not None and value > maximum
    ):
        _report_fallback(name, raw, default)
        return default
    return value


def _env_path(name: str, default: Path) -> Path:
    """Absolute path from the environment; a relative value is taken from the project root."""
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    path = Path(raw).expanduser()
    return path.resolve() if path.is_absolute() else (PROJECT_ROOT / path).resolve()


@dataclass(frozen=True)
class Settings:
    """Resolved runtime settings.

    Paths are absolute. Directories are not created here; the stage that first writes
    a file owns that responsibility, so importing or inspecting config is side-effect free.
    """

    data_root: Path
    raw_root: Path
    database_file: Path
    logs_root: Path
    reports_root: Path
    exports_root: Path

    ollama_base_url: str
    ollama_timeout_seconds: float
    ollama_max_retries: int
    ollama_retry_delay_seconds: float
    ollama_temperature: float
    ollama_max_ctx: int
    ollama_max_predict_extraction: int
    ollama_max_predict_brief: int
    ollama_keep_alive: str

    min_free_ram_mb: int

    http_user_agent: str
    http_timeout_seconds: float
    polite_delay_seconds: float
    max_items_per_source: int

    model: str = field(default=MODEL, init=False)
    max_concurrent_jobs: int = field(default=MAX_CONCURRENT_JOBS, init=False)
    domains: tuple[str, ...] = field(default=DOMAINS, init=False)

    @classmethod
    def from_env(cls) -> "Settings":
        data_root = _env_path("LEXBRIEF_DATA_ROOT", DEFAULT_DATA_ROOT)
        return cls(
            data_root=data_root,
            raw_root=_env_path("LEXBRIEF_RAW_ROOT", data_root / "raw"),
            database_file=_env_path("LEXBRIEF_DB_FILE", data_root / "lexbrief.db"),
            logs_root=_env_path("LEXBRIEF_LOGS_ROOT", data_root / "logs"),
            reports_root=_env_path("LEXBRIEF_REPORTS_ROOT", data_root / "reports"),
            exports_root=_env_path("LEXBRIEF_EXPORTS_ROOT", data_root / "exports"),
            ollama_base_url=_env_str(
                "OLLAMA_BASE_URL", "http://localhost:11434"
            ).rstrip("/"),
            ollama_timeout_seconds=_env_float(
                "OLLAMA_TIMEOUT", 600.0, minimum=10.0, maximum=3600.0
            ),
            ollama_max_retries=_env_int("OLLAMA_MAX_RETRIES", 3, minimum=1, maximum=10),
            ollama_retry_delay_seconds=_env_float(
                "OLLAMA_RETRY_DELAY", 2.0, minimum=0.0, maximum=60.0
            ),
            # DeepSeek-R1 loops and hits Ollama's token-repeat limit at 0.0;
            # its own guidance is 0.5-0.7 (0.6 recommended).
            ollama_temperature=_env_float(
                "OLLAMA_TEMPERATURE", 0.6, minimum=0.0, maximum=2.0
            ),
            ollama_max_ctx=_env_int(
                "OLLAMA_MAX_CTX", DEFAULT_MAX_CTX, minimum=512, maximum=131072
            ),
            ollama_max_predict_extraction=_env_int(
                "OLLAMA_MAX_PREDICT_EXTRACTION",
                DEFAULT_MAX_PREDICT_EXTRACTION,
                minimum=64,
                maximum=8192,
            ),
            ollama_max_predict_brief=_env_int(
                "OLLAMA_MAX_PREDICT_BRIEF",
                DEFAULT_MAX_PREDICT_BRIEF,
                minimum=64,
                maximum=8192,
            ),
            ollama_keep_alive=_env_str("OLLAMA_KEEP_ALIVE", "5m"),
            min_free_ram_mb=_env_int(
                "LEXBRIEF_MIN_FREE_RAM_MB",
                DEFAULT_MIN_FREE_RAM_MB,
                minimum=256,
                maximum=65536,
            ),
            http_user_agent=_env_str("LEXBRIEF_HTTP_USER_AGENT", DEFAULT_HTTP_USER_AGENT),
            http_timeout_seconds=_env_float(
                "LEXBRIEF_HTTP_TIMEOUT", 30.0, minimum=1.0, maximum=120.0
            ),
            polite_delay_seconds=_env_float(
                "LEXBRIEF_POLITE_DELAY", 1.5, minimum=0.0, maximum=60.0
            ),
            max_items_per_source=_env_int(
                "LEXBRIEF_MAX_ITEMS_PER_SOURCE", 25, minimum=1, maximum=500
            ),
        )

    def as_dict(self) -> dict[str, object]:
        """JSON-safe view for ``lexbrief --show-config`` and benchmark reports."""
        return {
            "version": __version__,
            "project_root": str(PROJECT_ROOT),
            "model": self.model,
            "max_concurrent_jobs": self.max_concurrent_jobs,
            "domains": list(self.domains),
            "data_root": str(self.data_root),
            "raw_root": str(self.raw_root),
            "database_file": str(self.database_file),
            "logs_root": str(self.logs_root),
            "reports_root": str(self.reports_root),
            "exports_root": str(self.exports_root),
            "ollama_base_url": self.ollama_base_url,
            "ollama_timeout_seconds": self.ollama_timeout_seconds,
            "ollama_max_retries": self.ollama_max_retries,
            "ollama_retry_delay_seconds": self.ollama_retry_delay_seconds,
            "ollama_temperature": self.ollama_temperature,
            "ollama_max_ctx": self.ollama_max_ctx,
            "ollama_max_predict_extraction": self.ollama_max_predict_extraction,
            "ollama_max_predict_brief": self.ollama_max_predict_brief,
            "ollama_keep_alive": self.ollama_keep_alive,
            "min_free_ram_mb": self.min_free_ram_mb,
            "http_user_agent": self.http_user_agent,
            "http_timeout_seconds": self.http_timeout_seconds,
            "polite_delay_seconds": self.polite_delay_seconds,
            "max_items_per_source": self.max_items_per_source,
        }
