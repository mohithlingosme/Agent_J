"""DPAPI-encrypted secret vault for the Studio.

Three promises:

1. **No plaintext at rest in the database.** ``secret_refs`` stores a name, provider,
   purpose, file name and the SHA-256 of the *ciphertext* — there is no column a value
   could be written into (``tests/test_migrations_v7.py`` asserts the column set).
2. **No plaintext at rest on disk.** Each secret is its own file under
   ``<data_root>/secrets/<ref_id>.json`` written through :mod:`lexbrief.privatefile`
   (owner-only ACL, atomic replace). The ``ciphertext`` field is produced by Windows
   DPAPI (``CryptProtectData``) in the current user's scope with a fixed application
   entropy string, so copying the file to another account or machine does not decrypt it.
3. **No fake encryption.** On a platform without DPAPI (anything but Windows), storing
   a secret raises :class:`SecretVaultUnavailable`; nothing is written in plaintext and
   no home-grown cipher is substituted.

A small in-memory cache is deliberately absent: every read decrypts, so revoking a
secret or rotating it takes effect on the very next call.
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Any

from lexbrief import privatefile
from lexbrief.storage.migrations import deterministic_id
from lexbrief.studio import audit
from lexbrief.sysinfo import utc_now

__all__ = [
    "SecretNotFound",
    "SecretVaultError",
    "SecretVaultUnavailable",
    "delete_secret",
    "describe_secret",
    "get_secret",
    "list_secrets",
    "mask_value",
    "rotate_secret",
    "set_secret",
    "vault_root",
]

_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")
_ENTROPY = b"lexbrief.studio.vault.v1"
_CRYPTPROTECT_UI_FORBIDDEN = 0x01
_PROTECTION = "dpapi"
_MAX_SECRET_LENGTH = 65536


class SecretVaultError(Exception):
    """The vault could not perform the operation. Messages never include a value."""


class SecretVaultUnavailable(SecretVaultError):
    """This platform has no DPAPI, so nothing can be stored encrypted here."""


class SecretNotFound(SecretVaultError):
    """No active secret with that name exists."""


def vault_root(settings: Any) -> Path:
    """Where encrypted secret files live. Under the data root, which is gitignored."""
    return Path(settings.data_root) / "secrets"


def mask_value(value: str) -> str:
    """A display form: never reveals a short secret, shows only the last four of a long one."""
    text = str(value or "")
    if len(text) < 12:
        return "••••••••"
    return "••••••••" + text[-4:]


# -- DPAPI through ctypes ---------------------------------------------------


if os.name == "nt":  # pragma: no cover - structure shape is exercised through the calls below
    import ctypes.wintypes as _wintypes

    class _DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", _wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_char)),
        ]


def _blob(data: bytes) -> tuple[Any, Any]:
    buffer = ctypes.create_string_buffer(data, len(data))
    struct = _DATA_BLOB()  # type: ignore[name-defined]
    struct.cbData = len(data)
    struct.pbData = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))
    return struct, buffer


def _dpapi(protect: bool, data: bytes) -> bytes:
    if os.name != "nt":
        raise SecretVaultUnavailable(
            "DPAPI is a Windows facility and is unavailable here; no secret was stored"
        )
    crypt32 = ctypes.windll.crypt32  # type: ignore[attr-defined]
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    in_blob, in_keep = _blob(data)
    entropy_blob, entropy_keep = _blob(_ENTROPY)
    out_blob = _DATA_BLOB()  # type: ignore[name-defined]
    function = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    function.argtypes = [
        ctypes.POINTER(_DATA_BLOB),  # type: ignore[name-defined]
        ctypes.c_void_p,
        ctypes.POINTER(_DATA_BLOB),  # type: ignore[name-defined]
        ctypes.c_void_p,
        ctypes.c_void_p,
        _wintypes.DWORD if os.name == "nt" else ctypes.c_uint32,
        ctypes.POINTER(_DATA_BLOB),  # type: ignore[name-defined]
    ]
    function.restype = ctypes.c_int
    ok = function(
        ctypes.byref(in_blob),
        None,
        ctypes.byref(entropy_blob),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    # Keep the input buffers alive until after the call returns.
    _ = (in_keep, entropy_keep)
    if not ok:
        raise SecretVaultError(
            "DPAPI failed to "
            + ("protect" if protect else "unprotect")
            + " the secret"
        )
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _protect(value: str) -> bytes:
    return _dpapi(True, value.encode("utf-8"))


def _unprotect(ciphertext: bytes) -> str:
    raw = _dpapi(False, ciphertext)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SecretVaultError("the decrypted secret is not valid UTF-8") from exc


# -- row helpers ------------------------------------------------------------


def _validate_name(name: str) -> str:
    text = str(name or "").strip()
    if not _NAME_RE.match(text):
        raise ValueError(
            "secret name must be 1-80 characters of letters, digits, '.', '_' or '-'"
        )
    return text


def _validate_value(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("secret value must be text")
    if not value.strip():
        raise ValueError("secret value must not be empty")
    if len(value) > _MAX_SECRET_LENGTH:
        raise ValueError("secret value is too long")
    return value


def _row(connection: sqlite3.Connection, name: str) -> Any:
    return connection.execute(
        "SELECT ref_id, name, provider, purpose, storage, file_name, fingerprint, status,"
        " rotated_at, revoked_at, created_at, updated_at"
        " FROM secret_refs WHERE name = ?",
        (name,),
    ).fetchone()


def _view(row: Any, settings: Any) -> dict[str, Any]:
    file_name = str(row[5] or "")
    present = bool(file_name) and (vault_root(settings) / file_name).is_file()
    return {
        "ref_id": str(row[0]),
        "name": str(row[1]),
        "provider": str(row[2] or ""),
        "purpose": str(row[3] or ""),
        "storage": str(row[4] or ""),
        "fingerprint": str(row[6] or ""),
        "status": str(row[7] or ""),
        "rotated_at": str(row[8] or ""),
        "revoked_at": str(row[9] or ""),
        "created_at": str(row[10] or ""),
        "updated_at": str(row[11] or ""),
        "file_present": present,
    }


def _store(
    connection: sqlite3.Connection,
    settings: Any,
    name: str,
    value: str,
    *,
    provider: str = "",
    purpose: str = "",
    actor: str = "owner",
    rotating: bool,
) -> dict[str, Any]:
    ciphertext = _protect(value)
    digest = hashlib.sha256(ciphertext).hexdigest()
    existing = _row(connection, name)
    ref_id = str(existing[0]) if existing is not None else deterministic_id("sec", name)
    file_name = f"{ref_id}.json"
    target = vault_root(settings) / file_name
    created_new_file = not target.exists()
    payload = {
        "version": 1,
        "protection": _PROTECTION,
        "name": name,
        "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
        "fingerprint": digest,
    }
    protection_report = privatefile.write_private_json(target, payload)
    now = utc_now()
    try:
        if existing is None:
            connection.execute(
                """
                INSERT INTO secret_refs (
                    ref_id, name, provider, purpose, storage, file_name, fingerprint,
                    status, rotated_at, revoked_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'dpapi_file', ?, ?, 'active', '', '', ?, ?)
                """,
                (
                    ref_id,
                    name,
                    str(provider or ""),
                    str(purpose or ""),
                    file_name,
                    digest,
                    now,
                    now,
                ),
            )
        else:
            connection.execute(
                """
                UPDATE secret_refs
                   SET provider = ?, purpose = ?, storage = 'dpapi_file', file_name = ?,
                       fingerprint = ?, status = 'active', rotated_at = ?, revoked_at = '',
                       updated_at = ?
                 WHERE ref_id = ?
                """,
                (
                    str(provider or existing[2] or ""),
                    str(purpose or existing[3] or ""),
                    file_name,
                    digest,
                    now,
                    now,
                    ref_id,
                ),
            )
    except Exception:
        if created_new_file:
            try:
                target.unlink()
            except OSError:
                pass
        raise
    audit.record(
        connection,
        "secret.rotate" if (rotating and existing is not None) else "secret.set",
        actor=actor,
        entity_type="secret_ref",
        entity_id=ref_id,
        detail={"name": name, "provider": str(provider or ""), "fingerprint": digest[:16]},
    )
    row = _row(connection, name)
    view = _view(row, settings)
    view["masked"] = mask_value(value)
    view["protection"] = protection_report
    return view


# -- public operations ------------------------------------------------------


def set_secret(
    connection: sqlite3.Connection,
    settings: Any,
    name: str,
    value: str,
    *,
    provider: str = "",
    purpose: str = "",
    actor: str = "owner",
) -> dict[str, Any]:
    """Store or replace a secret. Returns its masked view; the value never leaves this call."""
    name_text = _validate_name(name)
    value_text = _validate_value(value)
    return _store(
        connection,
        settings,
        name_text,
        value_text,
        provider=provider,
        purpose=purpose,
        actor=actor,
        rotating=False,
    )


def rotate_secret(
    connection: sqlite3.Connection,
    settings: Any,
    name: str,
    new_value: str,
    *,
    actor: str = "owner",
) -> dict[str, Any]:
    """Replace the value of an existing active secret and stamp ``rotated_at``."""
    name_text = _validate_name(name)
    existing = _row(connection, name_text)
    if existing is None or str(existing[7]) != "active":
        raise SecretNotFound(f"no active secret named {name_text}")
    value_text = _validate_value(new_value)
    return _store(
        connection,
        settings,
        name_text,
        value_text,
        provider=str(existing[2] or ""),
        purpose=str(existing[3] or ""),
        actor=actor,
        rotating=True,
    )


def get_secret(connection: sqlite3.Connection, settings: Any, name: str) -> str:
    """Decrypt and return one active secret. Raises :class:`SecretNotFound` otherwise."""
    name_text = str(name or "").strip()
    existing = _row(connection, name_text)
    if existing is None or str(existing[7]) != "active":
        raise SecretNotFound(f"no active secret named {name_text}")
    file_name = str(existing[5] or "")
    target = vault_root(settings) / file_name
    if not file_name or not target.is_file():
        raise SecretVaultError(f"the encrypted file for {name_text} is missing")
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SecretVaultError(f"the encrypted file for {name_text} is unreadable") from exc
    if payload.get("protection") != _PROTECTION:
        raise SecretVaultError(f"the file for {name_text} is not a DPAPI secret")
    try:
        ciphertext = base64.b64decode(str(payload.get("ciphertext") or ""), validate=True)
    except ValueError as exc:
        raise SecretVaultError(f"the ciphertext for {name_text} is malformed") from exc
    if hashlib.sha256(ciphertext).hexdigest() != str(existing[6] or ""):
        raise SecretVaultError(
            f"the ciphertext for {name_text} does not match its stored fingerprint"
        )
    return _unprotect(ciphertext)


def delete_secret(
    connection: sqlite3.Connection,
    settings: Any,
    name: str,
    *,
    actor: str = "owner",
) -> dict[str, Any]:
    """Revoke a secret: remove its ciphertext file and mark the reference revoked."""
    name_text = str(name or "").strip()
    existing = _row(connection, name_text)
    if existing is None:
        raise SecretNotFound(f"no secret named {name_text}")
    ref_id = str(existing[0])
    file_name = str(existing[5] or "")
    if existing is not None and str(existing[7]) == "active":
        target = vault_root(settings) / file_name if file_name else None
        if target is not None:
            try:
                target.unlink()
            except FileNotFoundError:
                pass
    now = utc_now()
    connection.execute(
        "UPDATE secret_refs SET status = 'revoked', revoked_at = ?, fingerprint = '',"
        " updated_at = ? WHERE ref_id = ?",
        (now, now, ref_id),
    )
    audit.record(
        connection,
        "secret.revoke",
        actor=actor,
        entity_type="secret_ref",
        entity_id=ref_id,
        detail={"name": name_text},
    )
    updated = _row(connection, name_text)
    view = _view(updated, settings)
    view["masked"] = ""
    return view


def list_secrets(connection: sqlite3.Connection, settings: Any) -> list[dict[str, Any]]:
    """Every reference with whether its ciphertext file is present. Never decrypts."""
    rows = connection.execute(
        "SELECT ref_id, name, provider, purpose, storage, file_name, fingerprint, status,"
        " rotated_at, revoked_at, created_at, updated_at FROM secret_refs ORDER BY name"
    ).fetchall()
    views = []
    for row in rows:
        view = _view(row, settings)
        view["masked"] = "••••••••" if view["status"] == "active" else ""
        views.append(view)
    return views


def describe_secret(
    connection: sqlite3.Connection, settings: Any, name: str
) -> dict[str, Any]:
    """One secret's reference plus a masked display; decrypts only to build the mask."""
    row = _row(connection, str(name or "").strip())
    if row is None:
        raise SecretNotFound(f"no secret named {name}")
    view = _view(row, settings)
    view["masked"] = ""
    if view["status"] == "active":
        try:
            view["masked"] = mask_value(get_secret(connection, settings, str(row[1])))
        except SecretVaultError:
            view["masked"] = "••••••••"
            view["decryptable"] = False
            return view
    view["decryptable"] = True
    return view
