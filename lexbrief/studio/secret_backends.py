"""Secret backend adapter behind the existing ``secret_refs`` table (R2, FR-072).

Two storage modes, chosen per reference in the ``secret_refs.storage`` column:

``dpapi_file``
    The local default. Values live DPAPI-encrypted under ``<data_root>/secrets`` and are
    read through :mod:`lexbrief.studio.secrets` exactly as before; this adapter simply
    delegates, so local behaviour (tests, panel, gateway) is unchanged.

``cloud_env`` / ``cloud_file``
    Cloud mode. The secret *value* is held by the cloud secret manager and injected into
    the worker process at runtime — as an environment variable
    ``LEXBRIEF_SECRET_<NAME>`` (GitHub Actions / systemd / container secrets) or as a
    mounted file read from ``LEXBRIEF_CLOUD_SECRETS_DIR/<name>`` (Kubernetes-style volume
    or Docker secret). The database row is only a reference: name, provider, purpose and
    storage. There is no column a value could be written into, and this module never
    writes a value to disk, a log line, an audit detail or an error message.

What this module refuses, on purpose:

* ``store_secret`` in ``cloud`` mode raises — a cloud worker must not persist secret
  values into its own database. The operator sets the value in the cloud secret manager
  and calls :func:`register_cloud_secret` to record the reference.
* ``rotate_secret`` for a cloud reference raises — rotation happens in the provider's
  secret manager (new secret version), after which the next injection is picked up on the
  next call because nothing is cached. ``revoke_secret`` only marks the reference revoked.

A missing injection raises :class:`lexbrief.studio.secrets.SecretNotFound` (never a
placeholder value), so a misconfigured worker fails closed and reports the *name* only.
"""

from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path
from typing import Any

from lexbrief.storage.migrations import deterministic_id
from lexbrief.studio import audit, secrets
from lexbrief.sysinfo import utc_now

__all__ = [
    "CLOUD_STORAGES",
    "SECRET_BACKENDS",
    "SecretBackendError",
    "backend",
    "backend_report",
    "describe_secret",
    "env_var_name",
    "register_cloud_secret",
    "resolve_secret",
    "revoke_secret",
    "rotate_secret",
    "store_secret",
]

SECRET_BACKENDS = ("local", "cloud")
CLOUD_STORAGES = ("cloud_env", "cloud_file")
_ENV_PREFIX = "LEXBRIEF_SECRET_"

_SELECT = (
    "SELECT ref_id, name, provider, purpose, storage, file_name, fingerprint, status,"
    " rotated_at, revoked_at, created_at, updated_at FROM secret_refs"
)


class SecretBackendError(RuntimeError):
    """The secret backend refused the operation. Messages never include a value."""


def backend(settings: Any) -> str:
    """``local`` (default) or ``cloud`` from ``LEXBRIEF_SECRET_BACKEND``."""
    mode = str(getattr(settings, "secret_backend", "local") or "local").strip().lower()
    if mode not in SECRET_BACKENDS:
        raise SecretBackendError(
            f"unknown secret backend {mode!r}; expected one of {', '.join(SECRET_BACKENDS)}"
        )
    return mode


def env_var_name(name: str) -> str:
    """The injected environment variable a ``cloud_env`` reference reads."""
    safe = re.sub(r"[^A-Za-z0-9]", "_", str(name or "").strip()).upper()
    return _ENV_PREFIX + safe


def _row(connection: sqlite3.Connection, name: str) -> Any:
    return connection.execute(f"{_SELECT} WHERE name = ?", (name,)).fetchone()


def _source(settings: Any, name: str, storage: str) -> str:
    if storage == "cloud_file":
        directory = str(getattr(settings, "cloud_secrets_dir", "") or "").strip()
        return str(Path(directory) / name) if directory else ""
    return env_var_name(name)


def _cloud_value(settings: Any, name: str, storage: str) -> str:
    """Read an injected cloud secret. Never logs, never returns a placeholder."""
    if storage == "cloud_file":
        directory = str(getattr(settings, "cloud_secrets_dir", "") or "").strip()
        if not directory:
            raise SecretBackendError(
                "LEXBRIEF_CLOUD_SECRETS_DIR is not set; cloud_file secret "
                f"{name!r} cannot be read"
            )
        target = Path(directory) / name
        if not target.is_file():
            raise secrets.SecretNotFound(
                f"cloud secret {name!r} is not mounted at {target.name!r}"
            )
        try:
            value = target.read_text(encoding="utf-8").rstrip("\r\n")
        except OSError as exc:
            raise secrets.SecretVaultError(
                f"the mounted file for cloud secret {name!r} is unreadable"
            ) from exc
        if not value.strip():
            raise secrets.SecretNotFound(f"cloud secret {name!r} is empty")
        return value
    variable = env_var_name(name)
    value = os.environ.get(variable)
    if value is None or not value.strip():
        raise secrets.SecretNotFound(
            f"cloud secret {name!r} is not injected as {variable}"
        )
    return value


def resolve_secret(connection: sqlite3.Connection, settings: Any, name: str) -> str:
    """Return the value for an active reference, whichever backend stores it."""
    name_text = str(name or "").strip()
    row = _row(connection, name_text)
    if row is None or str(row[7]) != "active":
        raise secrets.SecretNotFound(f"no active secret named {name_text}")
    storage = str(row[4] or "")
    if storage in CLOUD_STORAGES:
        return _cloud_value(settings, name_text, storage)
    # Local DPAPI reference: delegate dynamically so existing patches of
    # lexbrief.studio.secrets.get_secret keep working.
    return secrets.get_secret(connection, settings, name_text)


def _view(row: Any, settings: Any) -> dict[str, Any]:
    storage = str(row[4] or "")
    view = {
        "ref_id": str(row[0]),
        "name": str(row[1]),
        "provider": str(row[2] or ""),
        "purpose": str(row[3] or ""),
        "storage": storage,
        "fingerprint": str(row[6] or ""),
        "status": str(row[7] or ""),
        "rotated_at": str(row[8] or ""),
        "revoked_at": str(row[9] or ""),
        "created_at": str(row[10] or ""),
        "updated_at": str(row[11] or ""),
    }
    if storage in CLOUD_STORAGES:
        source = _source(settings, str(row[1]), storage)
        present = False
        if str(row[7]) == "active":
            try:
                present = bool(_cloud_value(settings, str(row[1]), storage))
            except (secrets.SecretVaultError, SecretBackendError):
                present = False
        view["source"] = source
        view["file_present"] = present
        view["present"] = present
        view["managed_by"] = "cloud_secret_manager"
    else:
        view["file_present"] = bool(row[5]) and (secrets.vault_root(settings) / str(row[5])).is_file()
        view["present"] = view["file_present"]
        view["source"] = f"dpapi:{secrets.vault_root(settings) / str(row[5]) if row[5] else ''}"
        view["managed_by"] = "local_dpapi_vault"
    return view


def register_cloud_secret(
    connection: sqlite3.Connection,
    settings: Any,
    name: str,
    *,
    provider: str = "",
    purpose: str = "",
    storage: str = "cloud_env",
    actor: str = "owner",
) -> dict[str, Any]:
    """Record a cloud-managed secret reference. No value is accepted or stored here."""
    name_text = secrets._validate_name(name)  # noqa: SLF001 - same name rules as the vault
    storage_text = str(storage or "cloud_env").strip()
    if storage_text not in CLOUD_STORAGES:
        raise SecretBackendError(
            f"unknown cloud storage {storage_text!r}; expected one of {', '.join(CLOUD_STORAGES)}"
        )
    now = utc_now()
    existing = _row(connection, name_text)
    ref_id = str(existing[0]) if existing is not None else deterministic_id("sec", name_text)
    if existing is None:
        connection.execute(
            """
            INSERT INTO secret_refs (
                ref_id, name, provider, purpose, storage, file_name, fingerprint,
                status, rotated_at, revoked_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, '', '', 'active', '', '', ?, ?)
            """,
            (
                ref_id,
                name_text,
                str(provider or ""),
                str(purpose or ""),
                storage_text,
                now,
                now,
            ),
        )
    else:
        connection.execute(
            """
            UPDATE secret_refs
               SET provider = ?, purpose = ?, storage = ?, file_name = '', fingerprint = '',
                   status = 'active', rotated_at = '', revoked_at = '', updated_at = ?
             WHERE ref_id = ?
            """,
            (
                str(provider or existing[2] or ""),
                str(purpose or existing[3] or ""),
                storage_text,
                now,
                ref_id,
            ),
        )
    audit.record(
        connection,
        "secret.register_cloud",
        actor=actor,
        entity_type="secret_ref",
        entity_id=ref_id,
        detail={"name": name_text, "provider": str(provider or ""), "storage": storage_text},
    )
    return _view(_row(connection, name_text), settings)


def store_secret(
    connection: sqlite3.Connection,
    settings: Any,
    name: str,
    value: Any,
    *,
    provider: str = "",
    purpose: str = "",
    actor: str = "owner",
) -> dict[str, Any]:
    """Store a value in the local DPAPI vault (default mode); refuse in cloud mode."""
    if backend(settings) == "cloud":
        raise SecretBackendError(
            "cloud mode keeps secret values in the cloud secret manager; "
            "set the value there and call register_cloud_secret for the reference"
        )
    return secrets.set_secret(
        connection, settings, name, value, provider=provider, purpose=purpose, actor=actor
    )


def rotate_secret(
    connection: sqlite3.Connection,
    settings: Any,
    name: str,
    new_value: Any,
    *,
    actor: str = "owner",
) -> dict[str, Any]:
    """Rotate a local DPAPI secret; a cloud reference is rotated in its secret manager."""
    name_text = str(name or "").strip()
    row = _row(connection, name_text)
    if row is not None and str(row[4] or "") in CLOUD_STORAGES:
        raise SecretBackendError(
            f"secret {name_text!r} is managed by the cloud secret manager; "
            "rotate it there (new secret version) — the app stores only the reference"
        )
    return secrets.rotate_secret(connection, settings, name_text, new_value, actor=actor)


def revoke_secret(
    connection: sqlite3.Connection, settings: Any, name: str, *, actor: str = "owner"
) -> dict[str, Any]:
    """Mark a reference revoked (any backend); the cloud value is removed at the provider."""
    view = secrets.delete_secret(connection, settings, str(name or "").strip(), actor=actor)
    row = _row(connection, str(name or "").strip())
    if row is not None:
        view = {**_view(row, settings)}
    view["masked"] = ""
    return view


def describe_secret(
    connection: sqlite3.Connection, settings: Any, name: str
) -> dict[str, Any]:
    """One reference described without revealing a value (cloud-aware)."""
    name_text = str(name or "").strip()
    row = _row(connection, name_text)
    if row is None:
        raise secrets.SecretNotFound(f"no secret named {name_text}")
    if str(row[4] or "") not in CLOUD_STORAGES:
        return secrets.describe_secret(connection, settings, name_text)
    view = _view(row, settings)
    view["masked"] = ""
    view["decryptable"] = bool(view["present"])
    if view["present"]:
        value = _cloud_value(settings, name_text, str(row[4]))
        view["masked"] = secrets.mask_value(value)
    return view


def backend_report(connection: sqlite3.Connection, settings: Any) -> dict[str, Any]:
    """Health view: which backend is configured and whether each reference resolves.

    Existence checks only — values are never returned, logged or fingerprinted here.
    """
    mode = backend(settings)
    rows = connection.execute(f"{_SELECT} ORDER BY name").fetchall()
    items: list[dict[str, Any]] = []
    unresolved: list[str] = []
    counts = {"total": len(rows), "active": 0, "cloud": 0, "local": 0, "unresolved": 0}
    for row in rows:
        storage = str(row[4] or "")
        status = str(row[7] or "")
        is_cloud = storage in CLOUD_STORAGES
        source = _source(settings, str(row[1]), storage)
        present = False
        if status == "active":
            try:
                present = bool(resolve_secret(connection, settings, str(row[1])))
            except (secrets.SecretVaultError, SecretBackendError):
                present = False
        if status == "active":
            counts["active"] += 1
            if not present:
                unresolved.append(str(row[1]))
        counts["cloud" if is_cloud else "local"] += 1
        items.append(
            {
                "name": str(row[1]),
                "storage": storage,
                "status": status,
                "source": source,
                "present": present,
                "managed_by": "cloud_secret_manager" if is_cloud else "local_dpapi_vault",
            }
        )
    counts["unresolved"] = len(unresolved)
    cloud_dir = str(getattr(settings, "cloud_secrets_dir", "") or "")
    return {
        "backend": mode,
        "cloud_ready": bool(mode == "cloud" and (os.environ.get("GITHUB_ACTIONS") or cloud_dir)),
        "secrets": items,
        "counts": counts,
        "unresolved": unresolved,
        "checked_at": utc_now(),
    }
