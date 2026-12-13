"""Run the configured deploy command after a brief is approved.

The command is local configuration (environment), never user input from the web
panel. Supported presets:

``none``      no deployment; the export is already on disk
``git``       commit and push the repository (only in a git checkout)
``netlify``   ``netlify deploy --prod --dir <exports>``
``custom``    ``LEXBRIEF_DEPLOY_COMMAND`` with ``{brief_id}``/``{exports}``

Every one of those presets interpolates the brief id into a string handed to a shell, so
:func:`resolve_command` refuses an id that is not a plain token first. The id is never
attacker-supplied on the normal path -- ``approve_brief`` passes the ``brief_id`` column,
which this platform mints as ``brf_<12 hex>`` -- which is exactly why the check belongs
here rather than at the form: the shell is the last place it can still be data, and a
hand-edited row or a restored backup can put anything in that column.
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from lexbrief.config import PROJECT_ROOT, Settings

MODES = ("none", "git", "netlify", "custom")

#: What a brief id may contain once it is about to be quoted inside a shell command.
SAFE_BRIEF_ID = re.compile(r"[A-Za-z0-9._-]+\Z")


@dataclass
class DeployResult:
    ok: bool
    mode: str
    command: str
    output: str = ""
    error: str = ""
    seconds: float = 0.0

    def as_dict(self) -> dict[str, object]:
        return {
            "ok": self.ok,
            "mode": self.mode,
            "command": self.command,
            "output": self.output,
            "error": self.error,
            "seconds": round(self.seconds, 2),
        }


def exports_directory(settings: Settings) -> Path:
    return (settings.exports_root / "briefs").resolve()


def resolve_command(
    settings: Settings, *, brief_id: str = "", mode: str | None = None
) -> tuple[str, str]:
    """Return ``(mode, shell command)`` for this deployment."""
    selected = (mode or settings.deploy_mode or "none").strip().lower()
    if selected not in MODES:
        raise ValueError(f"unknown deploy mode: {selected}")
    exports = str(exports_directory(settings))
    if selected == "none":
        # No command is built, so nothing can reach a shell: a row with an unusable id is
        # an anomaly to notice, not a deployment failure to report.
        return selected, ""
    if brief_id and SAFE_BRIEF_ID.match(str(brief_id)) is None:
        # Checked for every mode that builds a command, not only the two that interpolate the id
        # today: a preset that grows a ``{brief_id}`` tomorrow must not have to remember to ask.
        raise ValueError(
            f"refusing to put brief id {str(brief_id)[:32]!r} in a deploy command: "
            "a deployable id is letters, digits, dot, underscore or dash"
        )
    if selected == "git":
        # data/ is gitignored so credentials and the database never leave the
        # machine; -f adds only the export directory that is being published.
        return selected, (
            f'git add -f "{exports}" && '
            f'(git diff --cached --quiet || git commit -m "Publish LexBrief {brief_id}") '
            "&& git push"
        )
    if selected == "netlify":
        return selected, f'netlify deploy --prod --dir "{exports}"'
    command = settings.deploy_command.strip()
    if not command:
        raise ValueError(
            "LEXBRIEF_DEPLOY_COMMAND is empty for deploy mode 'custom'"
        )
    command = command.replace("{brief_id}", brief_id).replace("{exports}", exports)
    return selected, command


def run_deploy(
    settings: Settings, *, brief_id: str = "", mode: str | None = None
) -> DeployResult:
    """Run the deploy command with a timeout and captured output."""
    selected = (mode or settings.deploy_mode or "none").strip().lower()
    started = time.monotonic()
    try:
        resolved_mode, command = resolve_command(
            settings, brief_id=brief_id, mode=selected
        )
    except ValueError as exc:
        return DeployResult(ok=False, mode=selected, command="", error=str(exc))
    if resolved_mode == "none":
        return DeployResult(
            ok=True,
            mode="none",
            command="",
            output="no deploy configured",
            seconds=time.monotonic() - started,
        )

    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        completed = subprocess.run(
            command,
            shell=True,
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            timeout=settings.deploy_timeout_seconds,
            creationflags=flags,
        )
    except subprocess.TimeoutExpired:
        return DeployResult(
            ok=False,
            mode=resolved_mode,
            command=command,
            error=f"deploy timed out after {settings.deploy_timeout_seconds:.0f}s",
            seconds=time.monotonic() - started,
        )
    except OSError as exc:
        return DeployResult(
            ok=False,
            mode=resolved_mode,
            command=command,
            error=f"cannot run deploy: {exc}",
            seconds=time.monotonic() - started,
        )

    output = ((completed.stdout or "") + (completed.stderr or "")).strip()
    if len(output) > 4000:
        output = output[-4000:]
    return DeployResult(
        ok=completed.returncode == 0,
        mode=resolved_mode,
        command=command,
        output=output,
        error="" if completed.returncode == 0 else f"exit code {completed.returncode}",
        seconds=time.monotonic() - started,
    )
