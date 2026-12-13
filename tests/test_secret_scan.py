"""The secret scan must fail on a leak and must not print the value.

Synthetic values are assembled with concatenation so this file does not itself
contain a token-shaped literal that the scan would have to allowlist.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCANNER = ROOT / "scripts" / "secret_scan.py"


def _run(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCANNER), "--root", str(root)],
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_a_clean_tree_passes(tmp_path):
    (tmp_path / "ok.py").write_text("value = 1\n", encoding="utf-8")
    result = _run(tmp_path)
    assert result.returncode == 0, result.stderr
    assert "clean" in result.stdout


def test_an_aws_key_fails_and_the_value_is_redacted(tmp_path):
    key = "AKIA" + "ABCDEFGHIJKLMNOP"
    (tmp_path / "leak.py").write_text(f'key = "{key}"\n', encoding="utf-8")
    result = _run(tmp_path)
    assert result.returncode == 1
    assert "aws-access-key" in result.stdout
    assert key not in result.stdout
    assert key not in result.stderr
    assert "AKIA…" in result.stdout


def test_a_private_key_block_fails(tmp_path):
    (tmp_path / "block.txt").write_text(
        "-----BEGIN " + "RSA PRIVATE KEY-----\n", encoding="utf-8"
    )
    result = _run(tmp_path)
    assert result.returncode == 1
    assert "private-key-block" in result.stdout


def test_a_credential_filename_fails_but_an_env_template_passes(tmp_path):
    (tmp_path / ".env").write_text("LEXBRIEF_ADMIN_PORT=8790\n", encoding="utf-8")
    (tmp_path / ".env.example").write_text("LEXBRIEF_ADMIN_PORT=8790\n", encoding="utf-8")
    result = _run(tmp_path)
    assert result.returncode == 1
    assert "credential-filename" in result.stdout
    assert ".env.example" not in result.stdout


def test_an_allowlisted_fixture_passes(tmp_path):
    value = "ya29." + "faked-access-token-value-long-enough"
    (tmp_path / "fixture.py").write_text(f'ACCESS = "{value}"\n', encoding="utf-8")
    result = _run(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr