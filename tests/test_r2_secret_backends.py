"""R2: cloud secret backend adapter behind ``secret_refs`` (FR-072, spec §5.7).

The local DPAPI vault stays the default and unchanged. Cloud references hold only
metadata; the value is injected by the cloud secret manager at runtime (an environment
variable or a mounted file) and is never written to the database, an audit row, a view
or an error message. A missing injection fails closed.
"""

from __future__ import annotations

import dataclasses
import json
import os

import pytest

from lexbrief.config import Settings
from lexbrief.storage.repo import connect
from lexbrief.studio import secret_backends, secrets

WINDOWS_ONLY = pytest.mark.skipif(os.name != "nt", reason="DPAPI is a Windows facility")
SECRET = "cf_thisIsNotARealToken0123456789abcd"
ENV_NAME = "LEXBRIEF_SECRET_CLOUDFLARE_API_TOKEN"


def _settings(monkeypatch, tmp_path, *, backend: str = "local", secrets_dir: str = "") -> Settings:
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(tmp_path / "test.db"))
    monkeypatch.setenv("LEXBRIEF_LOGS_ROOT", str(tmp_path / "logs"))
    monkeypatch.setenv("LEXBRIEF_SECRET_BACKEND", backend)
    if secrets_dir:
        monkeypatch.setenv("LEXBRIEF_CLOUD_SECRETS_DIR", secrets_dir)
    else:
        monkeypatch.delenv("LEXBRIEF_CLOUD_SECRETS_DIR", raising=False)
    return Settings.from_env()


@pytest.fixture()
def conn(tmp_path):
    connection = connect(tmp_path / "test.db", shared=True)
    try:
        yield connection
    finally:
        connection.close()


def test_defaults_stay_local_and_parse_the_new_settings(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("LEXBRIEF_SECRET_BACKEND", raising=False)
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(tmp_path / "test.db"))
    default = Settings.from_env()
    assert default.secret_backend == "local"
    assert default.cloud_secrets_dir == ""
    data = default.as_dict()
    assert data["secret_backend"] == "local"
    assert "cloud_secrets_dir" in data
    assert secret_backends.backend(default) == "local"
    assert secret_backends.env_var_name("CLOUDFLARE_API_TOKEN") == ENV_NAME
    assert secret_backends.env_var_name("a.b-c") == "LEXBRIEF_SECRET_A_B_C"

    configured = _settings(monkeypatch, tmp_path, backend="cloud", secrets_dir=str(tmp_path / "mnt"))
    assert configured.secret_backend == "cloud"
    assert configured.cloud_secrets_dir == str(tmp_path / "mnt")
    bogus = dataclasses.replace(configured, secret_backend="magic")
    with pytest.raises(secret_backends.SecretBackendError):
        secret_backends.backend(bogus)


@WINDOWS_ONLY
def test_local_mode_delegates_to_the_dpapi_vault(monkeypatch, tmp_path, conn) -> None:
    settings = _settings(monkeypatch, tmp_path)
    view = secret_backends.store_secret(conn, settings, "IG_TOKEN", SECRET, provider="meta")
    assert view["storage"] == "dpapi_file"
    assert view["masked"] == "••••••••abcd"
    assert secret_backends.resolve_secret(conn, settings, "IG_TOKEN") == SECRET
    rotated = secret_backends.rotate_secret(conn, settings, "IG_TOKEN", SECRET + "-2")
    assert rotated["storage"] == "dpapi_file"
    assert secret_backends.resolve_secret(conn, settings, "IG_TOKEN") == SECRET + "-2"
    revoked = secret_backends.revoke_secret(conn, settings, "IG_TOKEN")
    assert revoked["status"] == "revoked"
    with pytest.raises(secrets.SecretNotFound):
        secret_backends.resolve_secret(conn, settings, "IG_TOKEN")


def test_cloud_mode_refuses_to_store_a_value_in_the_database(monkeypatch, tmp_path, conn) -> None:
    settings = _settings(monkeypatch, tmp_path, backend="cloud")
    with pytest.raises(secret_backends.SecretBackendError) as caught:
        secret_backends.store_secret(conn, settings, "CLOUDFLARE_API_TOKEN", SECRET)
    assert SECRET not in str(caught.value)
    assert conn.execute("SELECT COUNT(*) FROM secret_refs").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0] == 0


def test_cloud_env_reference_resolves_only_from_injection(monkeypatch, tmp_path, conn) -> None:
    settings = _settings(monkeypatch, tmp_path, backend="cloud")
    monkeypatch.delenv(ENV_NAME, raising=False)
    view = secret_backends.register_cloud_secret(
        conn,
        settings,
        "CLOUDFLARE_API_TOKEN",
        provider="cloudflare",
        purpose="site deploy",
        storage="cloud_env",
        actor="owner",
    )
    assert view["storage"] == "cloud_env"
    assert view["status"] == "active"
    assert view["source"] == ENV_NAME
    assert view["present"] is False
    assert DATABASE_HAS_NO_SECRET(conn, SECRET)

    # Missing injection fails closed with the name only.
    with pytest.raises(secrets.SecretNotFound) as missing:
        secret_backends.resolve_secret(conn, settings, "CLOUDFLARE_API_TOKEN")
    assert "CLOUDFLARE_API_TOKEN" in str(missing.value)
    assert ENV_NAME in str(missing.value)
    report = secret_backends.backend_report(conn, settings)
    assert report["backend"] == "cloud"
    assert report["unresolved"] == ["CLOUDFLARE_API_TOKEN"]
    assert report["counts"]["unresolved"] == 1
    assert report["secrets"][0]["present"] is False

    # The cloud secret manager injection makes the same reference resolve.
    monkeypatch.setenv(ENV_NAME, SECRET)
    assert secret_backends.resolve_secret(conn, settings, "CLOUDFLARE_API_TOKEN") == SECRET
    described = secret_backends.describe_secret(conn, settings, "CLOUDFLARE_API_TOKEN")
    assert described["present"] is True
    assert described["decryptable"] is True
    assert described["masked"] == "••••••••abcd"
    assert described["storage"] == "cloud_env"
    assert SECRET not in json.dumps(described)
    report = secret_backends.backend_report(conn, settings)
    assert report["unresolved"] == []
    assert report["counts"]["active"] == 1
    assert report["counts"]["cloud"] == 1
    assert SECRET not in json.dumps(report)

    # The reference row and audit trail never contain the value.
    row = conn.execute("SELECT * FROM secret_refs WHERE name = 'CLOUDFLARE_API_TOKEN'").fetchone()
    assert SECRET not in " ".join(str(col) for col in row)
    assert row["fingerprint"] == ""
    assert row["file_name"] == ""
    details = " ".join(
        str(item[0]) for item in conn.execute("SELECT detail_json FROM audit_logs").fetchall()
    )
    assert SECRET not in details
    actions = [r[0] for r in conn.execute("SELECT action FROM audit_logs").fetchall()]
    assert "secret.register_cloud" in actions


def DATABASE_HAS_NO_SECRET(conn, value: str) -> bool:
    # Registering a reference never writes a value; check every table's rows for it.
    tables = [
        str(row[0])
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    ]
    for table in tables:
        for row in conn.execute(f"SELECT * FROM {table}").fetchall():
            if value in " ".join(str(col) for col in row):
                return False
    return True


def test_cloud_file_reference_reads_a_mounted_secret_file(monkeypatch, tmp_path, conn) -> None:
    mounted = tmp_path / "mnt"
    mounted.mkdir()
    (mounted / "SITE_TOKEN").write_text(SECRET + "\n", encoding="utf-8")
    settings = _settings(monkeypatch, tmp_path, backend="cloud", secrets_dir=str(mounted))
    view = secret_backends.register_cloud_secret(
        conn, settings, "SITE_TOKEN", provider="cloudflare", storage="cloud_file"
    )
    assert view["storage"] == "cloud_file"
    assert view["source"] == str(mounted / "SITE_TOKEN")
    assert view["present"] is True
    assert secret_backends.resolve_secret(conn, settings, "SITE_TOKEN") == SECRET
    assert DATABASE_HAS_NO_SECRET(conn, SECRET)

    # Removing the mount fails closed instead of returning something stale.
    (mounted / "SITE_TOKEN").unlink()
    with pytest.raises(secrets.SecretNotFound):
        secret_backends.resolve_secret(conn, settings, "SITE_TOKEN")

    # A cloud_file reference without a configured directory is a configuration error.
    plain = _settings(monkeypatch, tmp_path, backend="cloud")
    (mounted / "SITE_TOKEN").write_text(SECRET, encoding="utf-8")
    with pytest.raises(secret_backends.SecretBackendError) as caught:
        secret_backends.resolve_secret(conn, plain, "SITE_TOKEN")
    assert SECRET not in str(caught.value)
    with pytest.raises(secret_backends.SecretBackendError):
        secret_backends.register_cloud_secret(conn, plain, "X_TOKEN", storage="plaintext_table")


def test_cloud_reference_rotation_is_refused_and_revoke_only_retires_it(
    monkeypatch, tmp_path, conn
) -> None:
    settings = _settings(monkeypatch, tmp_path, backend="cloud")
    monkeypatch.setenv(ENV_NAME, SECRET)
    secret_backends.register_cloud_secret(
        conn, settings, "CLOUDFLARE_API_TOKEN", provider="cloudflare"
    )
    with pytest.raises(secret_backends.SecretBackendError) as caught:
        secret_backends.rotate_secret(conn, settings, "CLOUDFLARE_API_TOKEN", "new-value")
    assert "cloud secret manager" in str(caught.value)
    assert secret_backends.resolve_secret(conn, settings, "CLOUDFLARE_API_TOKEN") == SECRET

    revoked = secret_backends.revoke_secret(conn, settings, "CLOUDFLARE_API_TOKEN")
    assert revoked["status"] == "revoked"
    assert revoked["storage"] == "cloud_env"
    with pytest.raises(secrets.SecretNotFound):
        secret_backends.resolve_secret(conn, settings, "CLOUDFLARE_API_TOKEN")


def test_gateway_resolves_a_cloud_credential_through_the_adapter(
    monkeypatch, tmp_path, conn
) -> None:
    from lexbrief.ai.cloud import CloudAuthError
    from lexbrief.ai.gateway import ModelGateway

    settings = dataclasses.replace(
        _settings(monkeypatch, tmp_path, backend="cloud"),
        model_provider="anthropic",
        cloud_model="claude-haiku-5.5",
        cloud_credential="ANTHROPIC_KEY",
    )
    secret_backends.register_cloud_secret(conn, settings, "ANTHROPIC_KEY", provider="anthropic")
    gate = ModelGateway(settings, connection=conn)
    try:
        monkeypatch.delenv("LEXBRIEF_SECRET_ANTHROPIC_KEY", raising=False)
        if os.name == "nt":
            with pytest.raises(CloudAuthError) as missing:
                gate._vault_credential()
            assert "ANTHROPIC_KEY" in str(missing.value)
            assert "LEXBRIEF_SECRET_ANTHROPIC_KEY" in str(missing.value)
        monkeypatch.setenv("LEXBRIEF_SECRET_ANTHROPIC_KEY", SECRET)
        assert gate._vault_credential() == SECRET
    finally:
        gate.close()
