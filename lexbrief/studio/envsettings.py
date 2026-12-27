"""Server-side ``.env`` settings: recognised keys only, masked secrets, unknown lines kept.

The brief (§4.14, MB1-04) asks for a Settings page that imports and exports configuration
through the server, shows secrets masked, tests connections per provider class, and never
exposes environment values to frontend JavaScript or overwrites variables it does not know.

What this module guarantees:

* **Recognised keys only.** :data:`KNOWN_KEYS` is the exact set of ``LEXBRIEF_*`` /
  ``OLLAMA_*`` / credential variables this repository reads. A key outside that set is
  reported by *name* in an import summary and is never accepted as an update.
* **Unknown lines survive byte for byte.** Updating a file rewrites only the assignment
  lines for keys being changed; every comment, blank line and unknown assignment keeps
  its original text.
* **Secrets are masked at the boundary.** :func:`import_summary` and :func:`masked_view`
  return a masked form for secret keys; the full value is never returned by this module.
* **No ``os.environ`` dump.** Views are built from the ``.env`` file (or explicit
  overrides), never from the process environment, so an unrelated variable cannot leak
  into a template or a JSON response.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from lexbrief import privatefile
from lexbrief.studio.secrets import mask_value

__all__ = [
    "KNOWN_KEYS",
    "SECRET_KEYS",
    "connection_checks",
    "default_env_path",
    "import_summary",
    "masked_view",
    "parse_env_text",
    "read_env_file",
    "update_env_file",
]

_ASSIGNMENT = re.compile(r"^(?P<indent>\s*)(?P<export>export\s+)?(?P<key>[A-Za-z_][A-Za-z0-9_]*)\s*=\s*(?P<value>.*)$")


def _k(category: str, description: str, *, secret: bool = False) -> dict[str, Any]:
    return {"category": category, "description": description, "secret": secret}


#: Every variable the application reads today, grouped for the Settings page.
KNOWN_KEYS: dict[str, dict[str, Any]] = {
    # -- paths ---------------------------------------------------------------
    "LEXBRIEF_DATA_ROOT": _k("Paths", "Root folder for all runtime data."),
    "LEXBRIEF_RAW_ROOT": _k("Paths", "Raw fetched article payloads."),
    "LEXBRIEF_DB_FILE": _k("Paths", "SQLite database file."),
    "LEXBRIEF_LOGS_ROOT": _k("Paths", "Log files, including actions.jsonl."),
    "LEXBRIEF_REPORTS_ROOT": _k("Paths", "Generated reports."),
    "LEXBRIEF_EXPORTS_ROOT": _k("Paths", "Published export folders."),
    "LEXBRIEF_SOCIAL_ROOT": _k("Paths", "Social packs and ready-to-post folders."),
    "LEXBRIEF_MEDIA_ROOT": _k("Paths", "Generated creative media."),
    "LEXBRIEF_ADMIN_ROOT": _k("Paths", "Admin credential and lockout records."),
    "LEXBRIEF_BACKUPS_ROOT": _k("Paths", "Database backups."),
    "LEXBRIEF_VOICE_DIR": _k("Paths", "Local voice model directory (optional)."),
    "LEXBRIEF_MODEL_DIR": _k("Paths", "Local speech model directory (optional)."),
    # -- publishing ----------------------------------------------------------
    "LEXBRIEF_DEPLOY_MODE": _k("Publishing", "none | git | netlify | custom."),
    "LEXBRIEF_DEPLOY_COMMAND": _k("Publishing", "Deploy command; the panel never accepts one from the web."),
    "LEXBRIEF_DEPLOY_TIMEOUT": _k("Publishing", "Deploy timeout in seconds."),
    "LEXBRIEF_FEED_URL": _k("Publishing", "Public base URL for canonical links and the feed."),
    "LEXBRIEF_PUBLIC_BASE_URL": _k("Publishing", "Public base URL used by distribution adapters."),
    "LEXBRIEF_SITE_NAME": _k("Publishing", "Site name used in structured data."),
    "LEXBRIEF_ADMIN_PORT": _k("Publishing", "Local admin panel port (binds 127.0.0.1 only)."),
    "LEXBRIEF_PAGES_COMMAND": _k("Publishing", "Cloudflare Pages deploy command, if configured."),
    # -- local model ---------------------------------------------------------
    "OLLAMA_BASE_URL": _k("Local model", "Ollama base URL (localhost only)."),
    "OLLAMA_TIMEOUT": _k("Local model", "Ollama request timeout in seconds."),
    "OLLAMA_MAX_RETRIES": _k("Local model", "Retry attempts per model call."),
    "OLLAMA_RETRY_DELAY": _k("Local model", "Seconds between retries."),
    "OLLAMA_TEMPERATURE": _k("Local model", "Sampling temperature."),
    "OLLAMA_MAX_CTX": _k("Local model", "Context window."),
    "OLLAMA_MAX_PREDICT_EXTRACTION": _k("Local model", "Output limit for extraction."),
    "OLLAMA_MAX_PREDICT_BRIEF": _k("Local model", "Output limit for brief drafting."),
    "OLLAMA_KEEP_ALIVE": _k("Local model", "How long Ollama keeps the model loaded."),
    # -- memory, http, retention ---------------------------------------------
    "LEXBRIEF_MIN_FREE_RAM_MB": _k("Resources", "Defer AI work below this free RAM (MB)."),
    "LEXBRIEF_HTTP_USER_AGENT": _k("Resources", "User agent for outbound HTTP."),
    "LEXBRIEF_HTTP_TIMEOUT": _k("Resources", "Outbound HTTP timeout in seconds."),
    "LEXBRIEF_POLITE_DELAY": _k("Resources", "Delay between requests to one source."),
    "LEXBRIEF_MAX_ITEMS_PER_SOURCE": _k("Resources", "Maximum items taken per source."),
    "LEXBRIEF_RAW_BACKUP_KEEP": _k("Resources", "Number of raw backups kept."),
    "LEXBRIEF_RAW_BACKUP_MAX_MB": _k("Resources", "Cap on raw backup storage (MB)."),
    "LEXBRIEF_RUN_GRACE_MINUTES": _k("Resources", "Minutes before a silent run counts as abandoned."),
    "LEXBRIEF_DESKTOP_NOTIFY": _k("Resources", "1 enables Windows desktop notifications."),
    # -- credential-shaped settings -----------------------------------------
    "LEXBRIEF_IG_ACCESS_TOKEN": _k("Instagram", "Instagram Graph access token.", secret=True),
    "LEXBRIEF_IG_USER_ID": _k("Instagram", "Instagram professional account id."),
    "LEXBRIEF_IG_API_VERSION": _k("Instagram", "Graph API version."),
    "LEXBRIEF_IG_GRAPH_HOST": _k("Instagram", "Graph API host."),
    "LEXBRIEF_YT_CREDENTIALS": _k("YouTube", "Path to the YouTube OAuth credential file.", secret=True),
    "LEXBRIEF_YT_PRIVACY": _k("YouTube", "Default privacy status."),
    "LEXBRIEF_YT_CATEGORY": _k("YouTube", "Default video category id."),
    "LEXBRIEF_GSC_CREDENTIALS": _k("Search Console", "Path to the service account file.", secret=True),
    "LEXBRIEF_GSC_SITE": _k("Search Console", "Verified site URL."),
    "CLOUDFLARE_ACCOUNT_ID": _k("Website", "Cloudflare account id."),
    "CLOUDFLARE_API_TOKEN": _k("Website", "Cloudflare API token.", secret=True),
    "HF_TOKEN": _k("Media", "Hugging Face token, if an image provider needs one.", secret=True),
    "HUGGING_FACE_HUB_TOKEN": _k("Media", "Hugging Face hub token (alias).", secret=True),
}

SECRET_KEYS: frozenset[str] = frozenset(
    key for key, info in KNOWN_KEYS.items() if info["secret"]
)


def default_env_path(project_root: Path | None = None) -> Path:
    root = Path(project_root) if project_root else Path(__file__).resolve().parents[2]
    return root / ".env"


def _unquote(raw: str) -> str:
    text = raw.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"'):
        return text[1:-1]
    # Strip an unquoted inline comment (" # ..."), which dotenv loaders ignore.
    if " #" in text:
        text = text.split(" #", 1)[0].rstrip()
    return text


def parse_env_text(text: str) -> dict[str, str]:
    """Parse ``KEY=value`` lines. Comments and blanks are ignored; unknown keys are kept."""
    values: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = _ASSIGNMENT.match(line)
        if not match:
            continue
        values[match.group("key")] = _unquote(match.group("value"))
    return values


def read_env_file(path: Path) -> dict[str, str]:
    try:
        return parse_env_text(Path(path).read_text(encoding="utf-8"))
    except OSError:
        return {}


def _display(key: str, value: str) -> str:
    if key in SECRET_KEYS:
        return mask_value(value)
    return value


def masked_view(path: Path) -> list[dict[str, Any]]:
    """One row per recognised key for the Settings page. Secret values are masked."""
    values = read_env_file(path)
    rows: list[dict[str, Any]] = []
    for key, info in KNOWN_KEYS.items():
        present = key in values
        rows.append(
            {
                "key": key,
                "category": info["category"],
                "description": info["description"],
                "secret": bool(info["secret"]),
                "present": present,
                "value": _display(key, values[key]) if present else "",
            }
        )
    return rows


def import_summary(path: Path) -> dict[str, Any]:
    """What a server-side import would pick up: recognised keys (secrets masked) and unknown names."""
    values = read_env_file(path)
    known: dict[str, str] = {}
    unknown: list[str] = []
    for key, value in values.items():
        if key in KNOWN_KEYS:
            known[key] = _display(key, value)
        else:
            unknown.append(key)
    return {
        "path": str(path),
        "exists": Path(path).is_file(),
        "known": known,
        "unknown_keys": sorted(unknown),
        "recognised_count": len(known),
        "unknown_count": len(unknown),
        "secret_keys": sorted(key for key in known if key in SECRET_KEYS),
    }


def _format_value(value: str) -> str:
    text = str(value)
    if "\n" in text or "\r" in text:
        raise ValueError("a setting value must be a single line")
    if text == "" or any(ch.isspace() for ch in text) or "#" in text:
        return '"' + text.replace('"', "") + '"'
    return text


def update_env_file(
    path: Path, updates: dict[str, Any], *, actor: str = "settings"
) -> dict[str, Any]:
    """Apply recognised-key updates to ``path``. Unknown lines are preserved verbatim.

    An empty value (``""`` or ``None``) removes the assignment, which restores the
    application default. Unrecognised keys are refused before anything is written.
    """
    cleaned: dict[str, str] = {}
    for key, value in updates.items():
        if key not in KNOWN_KEYS:
            raise ValueError(f"unrecognised setting {key}")
        cleaned[key] = "" if value is None else str(value)
        if len(cleaned[key]) > 4096:
            raise ValueError(f"{key} is too long")
    target = Path(path)
    try:
        existing_text = target.read_text(encoding="utf-8")
    except FileNotFoundError:
        existing_text = ""
    lines = existing_text.splitlines()
    written: list[str] = []
    removed: list[str] = []
    pending = dict(cleaned)
    output: list[str] = []
    for line in lines:
        match = _ASSIGNMENT.match(line)
        if match is None or match.group("key") not in cleaned:
            output.append(line)
            continue
        key = match.group("key")
        pending.pop(key, None)
        value = cleaned[key]
        if value == "":
            removed.append(key)
            continue  # dropped; restore the default
        indent = match.group("indent") or ""
        export = match.group("export") or ""
        output.append(f"{indent}{export}{key}={_format_value(value)}")
        written.append(key)
    additions = [
        f"{key}={_format_value(value)}"
        for key, value in cleaned.items()
        if key in pending and value != ""
    ]
    if additions:
        if output and output[-1].strip():
            output.append("")
        output.append("# Added from MohithBrief Studio settings")
        output.extend(additions)
        written.extend(
            key for key in cleaned if key in pending and cleaned[key] != ""
        )
    new_text = "\n".join(output) + ("\n" if output else "")
    if new_text != existing_text:
        privatefile.write_private(target, new_text)
    return {
        "path": str(target),
        "written": sorted(set(written)),
        "removed": sorted(set(removed)),
        "changed": new_text != existing_text,
        "runtime_note": (
            "The .env file is read by the next process start; the running panel keeps "
            "its current settings until restarted."
        ),
    }


def connection_checks(settings: Any, env_path: Path | None = None) -> list[dict[str, Any]]:
    """Honest per-class connection state. Read-only; never prints or returns a secret.

    ``ok`` only when a live check actually succeeded. A credential that is present but
    has no live check wired yet is ``configured_unverified`` — never ``connected``.
    """
    path = Path(env_path) if env_path else default_env_path()
    file_values = read_env_file(path)
    checks: list[dict[str, Any]] = []

    # 1) Local model: a real HTTP probe against Ollama's read-only /api/tags.
    base_url = str(file_values.get("OLLAMA_BASE_URL") or settings.ollama_base_url).rstrip("/")
    try:
        import requests

        response = requests.get(f"{base_url}/api/tags", timeout=2.0)
        if response.status_code == 200:
            try:
                models = response.json().get("models", [])
            except ValueError:
                models = []
            checks.append(
                {
                    "class": "local_model",
                    "name": "Ollama (local model)",
                    "status": "ok",
                    "detail": f"{base_url} answered; {len(models)} model(s) installed.",
                }
            )
        else:
            checks.append(
                {
                    "class": "local_model",
                    "name": "Ollama (local model)",
                    "status": "error",
                    "detail": f"{base_url} answered HTTP {response.status_code}.",
                }
            )
    except Exception as exc:  # requests missing or unreachable: report, do not raise
        checks.append(
            {
                "class": "local_model",
                "name": "Ollama (local model)",
                "status": "unreachable",
                "detail": f"{base_url} did not answer ({type(exc).__name__}).",
            }
        )

    # 2) Storage: the data root must exist and be writable.
    data_root = Path(settings.data_root)
    if data_root.is_dir() and os.access(data_root, os.W_OK):
        checks.append(
            {
                "class": "storage",
                "name": "Local data folder",
                "status": "ok",
                "detail": f"{data_root} is writable.",
            }
        )
    else:
        checks.append(
            {
                "class": "storage",
                "name": "Local data folder",
                "status": "error",
                "detail": f"{data_root} is missing or not writable.",
            }
        )

    # 3) Platform classes: presence of credentials only; the channel adapters own live checks.
    groups = (
        ("publishing", "Website publishing", ("LEXBRIEF_DEPLOY_MODE", "CLOUDFLARE_API_TOKEN", "LEXBRIEF_PAGES_COMMAND")),
        ("instagram", "Instagram", ("LEXBRIEF_IG_ACCESS_TOKEN", "LEXBRIEF_IG_USER_ID")),
        ("youtube", "YouTube", ("LEXBRIEF_YT_CREDENTIALS",)),
        ("analytics", "Search Console", ("LEXBRIEF_GSC_CREDENTIALS", "LEXBRIEF_GSC_SITE")),
    )
    for klass, label, keys in groups:
        present = [key for key in keys if str(file_values.get(key) or "").strip()]
        if not present:
            checks.append(
                {
                    "class": klass,
                    "name": label,
                    "status": "not_configured",
                    "detail": "No credential in .env for this class.",
                }
            )
        else:
            checks.append(
                {
                    "class": klass,
                    "name": label,
                    "status": "configured_unverified",
                    "detail": (
                        f"Present in .env: {', '.join(present)}. Live verification runs "
                        "from the channel adapter (later phase), not from this page."
                    ),
                }
            )
    return checks
