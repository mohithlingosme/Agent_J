"""DPAPI secret vault: encrypted at rest, masked in views, revocable, and honest off-Windows."""

from __future__ import annotations

import base64
import json
import os
import sqlite3

import pytest

from lexbrief import privatefile
from lexbrief.config import Settings
from lexbrief.storage.repo import connect
from lexbrief.studio import secrets

WINDOWS_ONLY = pytest.mark.skipif(os.name != "nt", reason="DPAPI is a Windows facility")
# Token-shaped so the vault, masking and fingerprint paths are exercised as they would be
# for a real provider credential, but deliberately unmatched by any secret scanner: the
# hyphens and the "not-a-real" marker break the vendor prefix patterns (ghp_/sk-/AKIA) that
# GitHub push protection and pre-commit scanners key on. Nothing here is, or can become, a
# live credential - see docs/reconciliation/UNTRACKED_WORK_SCAN.md.
SECRET = "ghp_not-a-real-token_0123456789_abcd"


def _settings(monkeypatch, tmp_path) -> Settings:
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(tmp_path / "test.db"))
    monkeypatch.setenv("LEXBRIEF_LOGS_ROOT", str(tmp_path / "logs"))
    return Settings.from_env()


def test_mask_value_never_shows_a_short_secret():
    assert secrets.mask_value("short") == "••••••••"
    assert secrets.mask_value("") == "••••••••"
    assert secrets.mask_value("12345678901") == "••••••••"
    assert secrets.mask_value(SECRET) == "••••••••abcd"
    assert SECRET not in secrets.mask_value(SECRET)


def test_names_and_values_are_validated(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    connection = connect(settings.database_file)
    with pytest.raises(ValueError):
        secrets.set_secret(connection, settings, "bad name!", "value")
    with pytest.raises(ValueError):
        secrets.set_secret(connection, settings, "", "value")
    with pytest.raises(ValueError):
        secrets.set_secret(connection, settings, "GOOD_KEY", "   ")
    with pytest.raises(ValueError):
        secrets.set_secret(connection, settings, "GOOD_KEY", 12345)  # type: ignore[arg-type]


@WINDOWS_ONLY
def test_a_secret_round_trips_and_never_sits_in_plaintext(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    connection = connect(settings.database_file)
    view = secrets.set_secret(
        connection, settings, "IG_ACCESS_TOKEN", SECRET, provider="meta", purpose="instagram"
    )
    assert view["status"] == "active"
    assert view["masked"] == "••••••••abcd"
    assert view["file_present"] is True
    assert SECRET not in json.dumps(view)
    assert privatefile.is_protected(view["protection"])

    # the database row has no plaintext anywhere
    row = connection.execute("SELECT * FROM secret_refs WHERE name = 'IG_ACCESS_TOKEN'").fetchone()
    assert SECRET not in " ".join(str(col) for col in row)

    # the ciphertext file holds base64 DPAPI output, not the value, and is owner-only
    target = secrets.vault_root(settings) / f"{view['ref_id']}.json"
    raw = target.read_text(encoding="utf-8")
    assert SECRET not in raw
    payload = json.loads(raw)
    assert payload["protection"] == "dpapi"
    assert payload["ciphertext"] != SECRET
    base64.b64decode(payload["ciphertext"])
    assert privatefile.acl_state(target) == "owner-only"
    assert privatefile.is_protected(privatefile.protect(target))

    # and it decrypts back to the same value
    assert secrets.get_secret(connection, settings, "IG_ACCESS_TOKEN") == SECRET

    # listing never decrypts and only shows the mask
    listed = secrets.list_secrets(connection, settings)
    assert len(listed) == 1
    assert listed[0]["masked"] == "••••••••"
    assert SECRET not in json.dumps(listed)

    described = secrets.describe_secret(connection, settings, "IG_ACCESS_TOKEN")
    assert described["masked"] == "••••••••abcd"
    assert described["decryptable"] is True
    assert SECRET not in json.dumps(described)

    # the set is audited without the value
    actions = [r[0] for r in connection.execute("SELECT action FROM audit_logs").fetchall()]
    assert "secret.set" in actions
    details = " ".join(r[0] for r in connection.execute("SELECT detail_json FROM audit_logs").fetchall())
    assert SECRET not in details


@WINDOWS_ONLY
def test_rotate_replaces_the_value_and_stamps_rotated_at(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    connection = connect(settings.database_file)
    first = secrets.set_secret(connection, settings, "YT_TOKEN", SECRET)
    second_value = "yt_new_value_987654321_wxyz"
    rotated = secrets.rotate_secret(connection, settings, "YT_TOKEN", second_value)
    assert rotated["ref_id"] == first["ref_id"]
    assert rotated["rotated_at"] != ""
    assert rotated["masked"] == "••••••••wxyz"
    assert secrets.get_secret(connection, settings, "YT_TOKEN") == second_value
    actions = [r[0] for r in connection.execute("SELECT action FROM audit_logs ORDER BY seq").fetchall()]
    assert actions == ["secret.set", "secret.rotate"]


@WINDOWS_ONLY
def test_rotate_refuses_a_missing_or_revoked_secret(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    connection = connect(settings.database_file)
    with pytest.raises(secrets.SecretNotFound):
        secrets.rotate_secret(connection, settings, "NOPE", "value-1234567890")
    secrets.set_secret(connection, settings, "TEMP", SECRET)
    secrets.delete_secret(connection, settings, "TEMP")
    with pytest.raises(secrets.SecretNotFound):
        secrets.rotate_secret(connection, settings, "TEMP", "value-1234567890")


@WINDOWS_ONLY
def test_delete_revokes_and_removes_the_ciphertext_file(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    connection = connect(settings.database_file)
    view = secrets.set_secret(connection, settings, "GSC_KEY", SECRET)
    target = secrets.vault_root(settings) / f"{view['ref_id']}.json"
    assert target.is_file()
    revoked = secrets.delete_secret(connection, settings, "GSC_KEY")
    assert revoked["status"] == "revoked"
    assert revoked["revoked_at"] != ""
    assert revoked["fingerprint"] == ""
    assert revoked["file_present"] is False
    assert not target.exists()
    with pytest.raises(secrets.SecretNotFound):
        secrets.get_secret(connection, settings, "GSC_KEY")
    listed = secrets.list_secrets(connection, settings)
    assert listed[0]["masked"] == ""
    with pytest.raises(secrets.SecretNotFound):
        secrets.delete_secret(connection, settings, "GSC_KEY_MISSING")


@WINDOWS_ONLY
def test_a_tampered_ciphertext_fails_the_fingerprint_check(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    connection = connect(settings.database_file)
    view = secrets.set_secret(connection, settings, "SITE_KEY", SECRET)
    target = secrets.vault_root(settings) / f"{view['ref_id']}.json"
    payload = json.loads(target.read_text(encoding="utf-8"))
    raw = bytearray(base64.b64decode(payload["ciphertext"]))
    raw[0] ^= 0xFF
    payload["ciphertext"] = base64.b64encode(bytes(raw)).decode("ascii")
    privatefile.write_private_json(target, payload)
    with pytest.raises(secrets.SecretVaultError):
        secrets.get_secret(connection, settings, "SITE_KEY")


@WINDOWS_ONLY
def test_a_missing_ciphertext_file_is_reported_not_faked(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    connection = connect(settings.database_file)
    view = secrets.set_secret(connection, settings, "LONELY", SECRET)
    (secrets.vault_root(settings) / f"{view['ref_id']}.json").unlink()
    with pytest.raises(secrets.SecretVaultError):
        secrets.get_secret(connection, settings, "LONELY")
    described = secrets.describe_secret(connection, settings, "LONELY")
    assert described["decryptable"] is False
    assert described["file_present"] is False


def test_write_private_is_called_before_the_database_row_exists(monkeypatch, tmp_path):
    """If the private write fails, no secret_refs row is left behind."""
    settings = _settings(monkeypatch, tmp_path)
    connection = connect(settings.database_file)

    def boom(path, payload):
        raise OSError("disk full")

    monkeypatch.setattr(secrets.privatefile, "write_private_json", boom)
    with pytest.raises(OSError):
        secrets.set_secret(connection, settings, "WILL_FAIL", SECRET)
    if os.name != "nt":
        # on non-Windows _protect raises SecretVaultUnavailable first; either way no row
        pass
    assert connection.execute("SELECT COUNT(*) FROM secret_refs").fetchone()[0] == 0


@pytest.mark.skipif(os.name == "nt", reason="the non-Windows refusal is what is under test here")
def test_off_windows_the_vault_refuses_rather_than_falling_back(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    connection = connect(settings.database_file)
    with pytest.raises(secrets.SecretVaultUnavailable):
        secrets.set_secret(connection, settings, "ANY", SECRET)
    assert connection.execute("SELECT COUNT(*) FROM secret_refs").fetchone()[0] == 0
    assert not secrets.vault_root(settings).exists()
