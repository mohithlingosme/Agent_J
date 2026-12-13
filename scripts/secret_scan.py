#!/usr/bin/env python
"""Fail when a tracked file contains a credential-shaped string.

Run from CI or by hand:

    python scripts/secret_scan.py
    python scripts/secret_scan.py --root <directory>

Inside a Git repository the scan reads ``git ls-files``, so an ignored database,
virtualenv or scratch tree is never opened. Outside one it walks the directory
and skips binary suffixes. The values are never printed in full: a finding shows
the file, the line, the pattern name and the first four characters plus a length,
which is enough to act on and not enough to use.

Allowlist policy
----------------
The seven fixtures below are test values that are deliberately shaped like real
tokens (a redaction test needs a string that looks real). They are listed
exactly, not by pattern, so that editing one is a visible change in review. Any
*new* token-shaped string fails the scan even inside ``tests/``; adding it to
this list is the deliberate act that says "this is a fixture". That friction is
the point.

Exit codes: 0 clean, 1 one or more findings, 2 usage or scan error.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

# Exact values allowed only because they are fixtures a test needs to look real.
# Do not widen these to a pattern; the value of the list is that each entry is
# individually visible and individually reviewable.
ALLOWLIST = frozenset(
    {
        "GOCSPX-a_fake_client_secret_value",
        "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e",
        "IGQVJx_long_lived_graph_bearer_token",
        "IGQVJZDfake-long-lived-access-token-value",
        "ya29.faked-access-token-value-long-enough",
        "ya29.a0AfB_completely_real",
        "ya29.brand-new-token-value-here",
        "1//0fake-refresh-token-value-long-enough",
        "1//0abcdefGHIJKrefresh-token-value",
        "4/0real-authorisation-code-value",
        "cft_9931zz_long_cloudflare_api_token_value",
    }
)

# (name, compiled pattern). Deliberately provider-specific: a generic
# "high entropy" rule would either miss the real thing or drown the scan in
# base64 hashes and generated IDs.
PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (name, re.compile(pattern))
    for name, pattern in (
        ("aws-access-key", r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
        (
            "github-token",
            r"\b(?:ghp|gho|ghu|ghs)_[A-Za-z0-9]{36}\b|\bgithub_pat_[A-Za-z0-9_]{60,}\b",
        ),
        ("openai-key", r"\bsk-[A-Za-z0-9_-]{32,}\b"),
        ("google-api-key", r"\bAIza[0-9A-Za-z_-]{35}\b"),
        ("google-oauth-token", r"\bya29\.[0-9A-Za-z_-]{20,}"),
        ("google-refresh-token", r"\b1//0[A-Za-z0-9_-]{20,}"),
        ("google-auth-code", r"\b4/0[A-Za-z0-9_-]{20,}"),
        ("google-client-secret", r"\bGOCSPX-[A-Za-z0-9_-]{20,}"),
        ("meta-access-token", r"\bEAA[A-Za-z0-9]{60,}\b"),
        ("instagram-token", r"\bIGQV[A-Za-z0-9_-]{30,}"),
        ("x-bearer-token", r"\bAAAAAAAAAAAAAAAAAAAAA[A-Za-z0-9%]{20,}\b"),
        ("slack-token", r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
        ("cloudflare-token", r"\bcft_[A-Za-z0-9_-]{20,}\b"),
        (
            "jwt",
            r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b",
        ),
        (
            "private-key-block",
            r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----",
        ),
    )
)

# A tracked file with one of these names is a credential by definition.
CREDENTIAL_FILENAMES = re.compile(
    r"^(?:\.env|id_rsa|id_ed25519|credentials\.json)$", re.IGNORECASE
)
CREDENTIAL_SUFFIXES = frozenset({".pem", ".key", ".p12", ".pfx", ".kdbx"})
ENV_TEMPLATES = frozenset({".env.example", ".env.sample", ".env.template"})

BINARY_SUFFIXES = frozenset(
    {
        ".exe", ".dll", ".pdf", ".png", ".jpg", ".jpeg", ".gif", ".ico",
        ".zip", ".gz", ".woff", ".woff2", ".ttf", ".otf", ".mp4", ".webm",
        ".pyc", ".pyd", ".so", ".dylib",
    }
)

SKIP_DIRS = frozenset(
    {".git", ".venv", "data", ".scratch", ".sandbox", ".pytest_cache", "__pycache__"}
)


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    label: str
    preview: str


def _preview(value: str) -> str:
    head = value[:4]
    return f"{head}…({len(value)} chars)"


def scan_text(text: str) -> list[tuple[int, str, str]]:
    """Return (line, pattern name, matched value) for every finding in text."""
    hits: list[tuple[int, str, str]] = []
    for name, rx in PATTERNS:
        for match in rx.finditer(text):
            value = match.group(0)
            if value in ALLOWLIST:
                continue
            line = text.count("\n", 0, match.start()) + 1
            hits.append((line, name, value))
    return hits


def _looks_binary(sample: bytes) -> bool:
    return b"\x00" in sample[:8192]


def tracked_files(root: Path) -> list[Path]:
    """Tracked files when root is a repository, otherwise a filtered walk."""
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z"],
            capture_output=True,
            check=False,
        )
    except OSError:
        result = None
    if result is not None and result.returncode == 0 and result.stdout:
        names = result.stdout.decode("utf-8", "surrogateescape").split("\x00")
        return [root / name for name in names if name]
    files: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            files.append(Path(dirpath) / name)
    return files


def scan_file(path: Path, root: Path) -> list[Finding]:
    relative = path.relative_to(root).as_posix()
    findings: list[Finding] = []
    name = path.name
    if (
        name.lower() not in ENV_TEMPLATES
        and (CREDENTIAL_FILENAMES.match(name) or path.suffix.lower() in CREDENTIAL_SUFFIXES)
    ):
        findings.append(Finding(relative, 0, "credential-filename", name))
    if path.suffix.lower() in BINARY_SUFFIXES:
        return findings
    try:
        data = path.read_bytes()
    except OSError as exc:
        findings.append(Finding(relative, 0, "unreadable", type(exc).__name__))
        return findings
    if _looks_binary(data):
        return findings
    text = data.decode("utf-8", "replace")
    for line, label, value in scan_text(text):
        findings.append(Finding(relative, line, label, _preview(value)))
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="secret_scan",
        description="Fail when a tracked file contains a credential-shaped string.",
    )
    parser.add_argument(
        "--root",
        default=str(Path(__file__).resolve().parents[1]),
        help="directory or repository to scan (default: the project root)",
    )
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"secret_scan: {root} is not a directory", file=sys.stderr)
        return 2
    findings: list[Finding] = []
    for path in tracked_files(root):
        if not path.is_file():
            continue
        findings.extend(scan_file(path, root))
    if findings:
        for item in sorted(findings, key=lambda f: (f.path, f.line, f.label)):
            where = f"{item.path}:{item.line}" if item.line else item.path
            print(f"FOUND {item.label:<20} {where}  {item.preview}")
        print(
            f"secret_scan: {len(findings)} finding(s). Remove the value; if it is a "
            "test fixture, add its exact string to ALLOWLIST deliberately.",
            file=sys.stderr,
        )
        return 1
    print(f"secret_scan: clean ({len(tracked_files(root))} files checked)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())