"""The website channel: run the owner's own push, then read the page back.

Cloudflare's Pages documentation describes uploading a prebuilt directory as *"Wrangler or drag and
drop"* and publishes no REST API for it
(`developers.cloudflare.com/pages/get-started/direct-upload/`, read 2026-12-12). Writing a client
for the endpoints behind that CLI would be reverse-engineering an undocumented interface, which the
brief forbids — so this module does the documented thing instead: it runs the vendor's command over
the export directory, and then it *verifies* the result by asking the deployed site for the page.

That division is the whole design:

* **The push is whatever the owner configured** — ``LEXBRIEF_DEPLOY_MODE=cloudflare`` for the
  wrangler route, or one of the git / netlify / custom modes :mod:`lexbrief.deploy` already
  supported. The pre-existing route is not replaced: :func:`push` calls the same
  :func:`lexbrief.deploy.resolve_command`, so an install that publishes by ``git push`` today keeps
  doing it exactly as before, and now also gets a ledger row and a read-back.
* **A deploy is not a publish until the site says so.** ``published`` with ``verified = 0`` is a
  state this module really returns: the command exited 0 and nobody has confirmed the page exists.
  That is visibly different from ``verified = 1``, and only the latter is a fact about the internet.
* **An unavailable tool is reported, not worked around.** No wrangler and no npx means the channel
  defers with the install step; nothing is uploaded by an invented path.

Nothing here can spend money. The command is local configuration read from the environment — never
a string that arrived from the web panel — and the read-back is a GET to the owner's own site,
allowed only for hosts already on ``policy.PUBLISH_HOSTS``.
"""

from __future__ import annotations

import sqlite3
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from lexbrief.config import Settings
from lexbrief.deploy import exports_directory, resolve_command
from lexbrief.distribute import controls, credentials, http, pieces, store
from lexbrief.providers.catalogue import NOT_EXPOSED, spec_for
from lexbrief.providers.registry import CallOutcome, ProviderRegistry
from lexbrief.storage.repo import utc_now

PLATFORM = "website"

#: The declared route this channel acts through. Read once so a rename breaks a test, not a deploy.
PROVIDER_ID = "website-deploy"

#: A static-directory upload on a 2-core laptop over a home connection. Long enough for a real
#: deploy; short enough that a hung CLI cannot hold the publish lock until the next morning.
DEFAULT_TIMEOUT_SECONDS = 900.0

#: How much of the tool's own output is kept. It is the finding, and a CLI reports its errors at the
#: end, so the tail is what survives the cut.
OUTPUT_LIMIT = 4000

Runner = Callable[[str, Path, float], tuple[int, str]]


@dataclass
class PushResult:
    """What happened, in the same vocabulary the ledger uses."""

    state: str
    ok: bool = False
    url: str = ""
    verified: bool = False
    route: str = ""
    command: str = ""
    detail: str = ""
    error: str = ""
    quota_reported: str = NOT_EXPOSED
    exit_code: int | None = None
    seconds: float = 0.0
    files: int = 0
    payload_bytes: int = 0
    #: The deploy tool's own words, scrubbed of credential values. Kept separate from ``detail``,
    #: which is this build's sentence about the outcome — the two disagree often enough to matter.
    output: str = ""
    checks: list[dict[str, Any]] = field(default_factory=list)
    attempts: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "platform": PLATFORM,
            "provider_id": PROVIDER_ID,
            "state": self.state,
            "ok": self.ok,
            "url": self.url,
            "verified": self.verified,
            "route": self.route,
            "command": http.redact(self.command),
            "detail": self.detail,
            "error": self.error,
            "quota_reported": self.quota_reported,
            "exit_code": self.exit_code,
            "seconds": round(float(self.seconds), 3),
            "files": self.files,
            "bytes": self.payload_bytes,
            "output": self.output,
            "checks": self.checks,
            "attempts": self.attempts,
            "cost_inr": 0.0,
        }


def inventory(settings: Settings) -> dict[str, Any]:
    """What is about to be uploaded, measured from disk.

    The count and byte total go on the ledger row because they are the two numbers that explain a
    slow deploy — and because an empty directory is a mistake worth catching before a network call.
    """
    root = exports_directory(settings)
    files = 0
    total = 0
    if root.is_dir():
        for path in root.rglob("*"):
            if path.is_file():
                files += 1
                total += path.stat().st_size
    return {"directory": str(root), "exists": root.is_dir(), "files": files, "bytes": total}


def selected_mode(settings: Settings, environ: Mapping[str, str] | None = None) -> str:
    """The deploy mode in force, environment first, exactly as :mod:`lexbrief.deploy` reads it."""
    env = dict(environ or {})
    return str(env.get("LEXBRIEF_DEPLOY_MODE") or settings.deploy_mode or "none").strip().lower()


def command_for(
    settings: Settings,
    *,
    mode: str = "",
    brief_id: str = "",
    environ: Mapping[str, str] | None = None,
) -> tuple[str, str]:
    """``(route, command)`` for the selected mode — ``("", "")`` when nothing would run.

    ``cloudflare`` is this module's own route and builds from the documented wrangler form. Every
    other mode defers to :func:`lexbrief.deploy.resolve_command` so the older path keeps behaving
    precisely as it did before Phase 6 existed.
    """
    env = dict(environ or {})
    chosen = str(mode or selected_mode(settings, env)).strip().lower() or "none"
    if chosen == "none":
        return "none", ""
    exports = str(exports_directory(settings))
    if chosen == "cloudflare":
        template = credentials.deploy_command(env)
        if not template:
            return "cloudflare", ""
        return "cloudflare", template.replace("{exports}", f'"{exports}"')
    try:
        _, command = resolve_command(settings, brief_id=brief_id, mode=chosen)
    except ValueError:
        # An unusable custom mode is a configuration finding, not a crash in a publish path.
        return chosen, ""
    return chosen, command


def plan(
    settings: Settings,
    *,
    brief_id: str = "",
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """What would run, and what stops it — without running or writing anything."""
    env = dict(environ or {})
    readiness = credentials.check(PLATFORM, settings=settings, environ=env)
    mode = selected_mode(settings, env)
    route, command = command_for(settings, mode=mode, brief_id=brief_id, environ=env)
    return {
        "platform": PLATFORM,
        "mode": mode,
        "route": route,
        "command": http.redact(
            command, secrets=credentials.secret_values(settings=settings, environ=env)
        ),
        "ready": readiness.ready,
        "summary": readiness.summary,
        "setup_steps": readiness.setup_steps,
        "export": inventory(settings),
        "public_base": credentials.public_base(env),
        "cost_inr": 0.0,
    }


def _run(command: str, cwd: Path, timeout: float) -> tuple[int, str]:
    """The real subprocess call. Kept this small so :func:`push` can be tested without it."""
    try:
        done = subprocess.run(  # noqa: S602 - a shell command from the owner's own environment
            command,
            shell=True,
            cwd=str(cwd if cwd.is_dir() else Path.cwd()),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        tail = exc.stdout if isinstance(exc.stdout, str) else ""
        return 124, f"the deploy command ran past {timeout:.0f} seconds and was stopped.{tail}"
    except OSError as exc:
        return 127, f"could not start the deploy command: {exc}"
    return int(done.returncode or 0), f"{done.stdout or ''}\n{done.stderr or ''}".strip()


def verify(
    conn: sqlite3.Connection | None,
    url: str,
    *,
    expect: str = "",
    item_id: str = "",
    transport: http.Transport | None = None,
    secrets: Sequence[str] = (),
) -> dict[str, Any]:
    """Ask the deployed site for the page it is supposed to have.

    ``expect`` is the headline: a 200 from a captive portal or a soft-error page is not proof this
    article is live, so the body has to contain the words. When policy refuses the host the result
    says so and names the fix rather than quietly reporting the publish as verified.
    """
    target = str(url or "")
    if not target:
        return {"checked": False, "verified": False, "detail": "no URL to read back"}
    carrier = transport or http.Transport(
        provider_id=PROVIDER_ID,
        capability="publish",
        conn=conn,
        item_id=item_id,
        secrets=secrets,
    )
    response = carrier.request("GET", target)
    body = response.text(limit=200000)
    wanted = " ".join(str(expect or "").split()).casefold()
    present = wanted and wanted in " ".join(body.split()).casefold()
    if not response.ok:
        return {
            "checked": True,
            "verified": False,
            "status": int(response.status or 0),
            "url": http.redact_url(target),
            "detail": http.redact(
                response.detail or f"the site answered {response.status}", secrets=secrets
            ),
        }
    if wanted and not present:
        return {
            "checked": True,
            "verified": False,
            "status": 200,
            "url": http.redact_url(target),
            "detail": (
                "the page answered 200 but does not contain the headline, so it is not this"
                " article — nothing is claimed as verified"
            ),
        }
    return {
        "checked": True,
        "verified": True,
        "status": 200,
        "url": http.redact_url(target),
        "bytes": len(body),
        "detail": "read back from the deployed site, headline present",
    }


def automation_allowed() -> bool:
    """Whether the catalogue still declares this route automatic.

    Read from the declaration rather than cached, so setting ``website-deploy`` to ``manual``
    immediately takes the channel out of every scheduled run.
    """
    return not spec_for(PROVIDER_ID).manual_only


def push(
    conn: sqlite3.Connection,
    settings: Settings,
    *,
    brief_id: str,
    actor: str = "cli",
    environ: Mapping[str, str] | None = None,
    runner: Runner | None = None,
    transport: http.Transport | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    at: str = "",
    automatic: bool = False,
) -> PushResult:
    """Take this brief's export to the website, record the outcome, try to prove it landed.

    ``automatic`` means "a schedule asked for this, nobody pressed a button". It is a parameter
    rather than something inferred from the call stack because the two paths genuinely differ: an
    automatic run additionally needs the owner's opt-in for this platform, and it must not act on a
    channel the catalogue declares manual.
    """
    stamp = at or utc_now()
    env = dict(environ or {})
    # The credential values themselves, so a CLI that prints one in its own error message cannot put
    # it in provider_calls. Read at the moment of use and never stored on a result.
    secrets = credentials.secret_values(settings=settings, environ=env)
    piece = pieces.load(conn, brief_id)
    attempts: list[str] = []
    payload = inventory(settings)

    def settle(*, state: str, ok: bool = False, **kwargs: Any) -> PushResult:
        """Write the row for this outcome.

        Never passes ``attempt``: the counter was already bumped by the ``uploading`` record when a
        real push started, and a held or deferred call never got that far. One push, one attempt.
        """
        result = PushResult(state=state, ok=ok, attempts=attempts, **kwargs)
        checks = list(result.checks or [])
        store.record(
            conn,
            platform=PLATFORM,
            brief_id=piece.brief_id,
            event_id=piece.event_id,
            item_id=piece.item_id,
            provider_id=PROVIDER_ID,
            state=state,
            # ``None`` means "whatever the platform already told us stands"; an empty result.url is
            # not evidence that a previously published page has gone away.
            url=result.url or None,
            package_path=str(exports_directory(settings)),
            published_at=stamp if ok else "",
            verified=result.verified if ok else None,
            verify_detail=str(checks[-1].get("detail") or "") if checks else None,
            # A success clears an earlier failure; a failure with no new message keeps the old one
            # rather than pretending the channel recovered.
            error=(result.error or None) if not ok else "",
            automatic=automatic,
            attempt=False,
            detail={
                "route": result.route,
                "command": result.command,
                "seconds": result.seconds,
                "files": result.files,
                "bytes": result.payload_bytes,
                "exit_code": result.exit_code,
                # Truncated here rather than at read time, so the row and the report cannot disagree
                # about how much of the tool's message was kept.
                "output": str(result.output or "")[:1200],
                "checks": checks,
                "actor": actor,
            },
            at=stamp,
        )
        return result

    # 1. The owner's controls, before anything else can matter.
    gate = controls.check(conn, PLATFORM)
    attempts.append("controls")
    if not gate["allowed"]:
        return settle(
            state="held", detail=controls.PAUSE_MESSAGE, error=f"held: {gate['why']}"
        )

    # 2. Is this channel actually configured?
    readiness = credentials.check(PLATFORM, settings=settings, environ=env)
    attempts.append("credentials")
    if not readiness.ready:
        return settle(
            state="deferred",
            detail=" ".join(readiness.setup_steps) or readiness.summary,
            error=readiness.summary,
        )
    # The mode the owner selected, resolved once and reused for the command and for every row below.
    if automatic and not gate["automatic"]:
        return settle(
            state="deferred",
            detail=(
                f"{PLATFORM} is configured but not opted in to automatic publishing. Turn it on"
                " with: scripts\\distribute.cmd auto --platform website --on --i-understand"
                " --reason \"...\""
            ),
            error="automatic publishing is not opted in for website",
        )

    # 3. The payload has to exist. Deploying an empty or stale directory would "succeed" and publish
    #    nothing, which is the worst possible outcome for a ledger.
    mode = selected_mode(settings, env)
    attempts.append("inventory")
    if not payload["exists"] or not payload["files"]:
        return settle(
            state="deferred",
            route=mode,
            files=payload["files"],
            payload_bytes=payload["bytes"],
            detail=(
                f"{payload['directory']} holds nothing. Run the export first:"
                " scripts\\publish.cmd export."
            ),
            error="the export directory is empty",
        )
    if not piece.export_exists(settings):
        return settle(
            state="deferred",
            route=mode,
            files=payload["files"],
            payload_bytes=payload["bytes"],
            detail=(
                f"{piece.export_name} is not in {payload['directory']}: this brief was never"
                " exported, so a deploy would publish everything except it."
            ),
            error="the brief's own export file is missing",
        )

    # 4. The push itself, through whichever route the owner selected. Note this resolves against the
    #    *mode*, not ``readiness.route``: readiness names the option that holds ("existing-deploy"),
    #    and passing that to :func:`lexbrief.deploy.resolve_command` would find no such mode and defer
    #    a working git or netlify deploy forever.
    route, command = command_for(
        settings, mode=mode, brief_id=piece.brief_id, environ=env
    )
    if not command:
        return settle(
            state="deferred",
            route=route,
            files=payload["files"],
            payload_bytes=payload["bytes"],
            detail=(
                f"mode {route or 'none'} resolves to no command. The export is on disk and nothing"
                " was sent."
            ),
            error="no deploy command could be resolved",
        )
    # Scrubbed once, here, so every later use of the command string — result, report, ledger row —
    # is already safe rather than depending on each consumer to remember.
    safe_command = http.redact(command, secrets=secrets)

    store.record(
        conn,
        platform=PLATFORM,
        brief_id=piece.brief_id,
        event_id=piece.event_id,
        item_id=piece.item_id,
        provider_id=PROVIDER_ID,
        state="uploading",
        package_path=str(exports_directory(settings)),
        automatic=automatic,
        # The one place this push counts as an attempt. Everything after it reports the outcome of
        # the *same* outbound action, so the settle calls below deliberately do not bump the counter:
        # two per push would make one deploy look like a retry, and ``attempts`` is the number an
        # owner reads when deciding whether to keep waiting on this channel.
        attempt=True,
        detail={"route": route, "command": safe_command, "actor": actor},
        at=stamp,
    )
    attempts.append("deploy")
    started = time.time()
    exit_code, output = (runner or _run)(command, exports_directory(settings), timeout)
    seconds = round(time.time() - started, 3)
    clean = http.redact(output, secrets=secrets)[-OUTPUT_LIMIT:]
    ProviderRegistry(conn).record_call(
        CallOutcome(
            provider_id=PROVIDER_ID,
            status="ok" if exit_code == 0 else "error",
            seconds=seconds,
            capability="publish",
            item_id=piece.item_id,
            # The tool's own words, already scrubbed: a CLI that prints an account id or a token in
            # its failure message must not have it survive into provider_calls.
            detail=clean[:400] or f"exit {exit_code}",
            cost_inr=0.0,
        ),
        at=stamp,
    )

    def after_deploy(**kwargs: Any) -> PushResult:
        """Report an outcome that followed a real attempt, with the same measurements each time.

        The five facts here — route, scrubbed command, exit, seconds, and the tool's own words —
        belong to *every* post-deploy outcome, so they are applied once. A row that says "failed"
        without saying what was run is the kind of ledger entry that starts an hour of guessing.
        """
        kwargs.setdefault("route", route)
        kwargs.setdefault("command", safe_command)
        kwargs.setdefault("exit_code", exit_code)
        kwargs.setdefault("seconds", seconds)
        kwargs.setdefault("files", payload["files"])
        kwargs.setdefault("payload_bytes", payload["bytes"])
        kwargs.setdefault("output", clean)
        return settle(**kwargs)

    if exit_code != 0:
        return after_deploy(
            state="failed",
            detail=clean or f"the deploy command exited {exit_code}",
            error=f"the deploy command exited {exit_code}",
        )

    # 5. Read it back. The URL is the owner's configured origin plus the same filename the RSS feed
    #    uses; nothing here composes a path from a headline.
    base = credentials.public_base(env)
    url = piece.target_url(base)
    attempts.append("read-back")
    result = verify(
        conn, url, expect=piece.title, item_id=piece.item_id, transport=transport,
        secrets=secrets,
    )
    checks = [result]

    if result.get("verified"):
        return after_deploy(
            state="published",
            ok=True,
            url=url,
            verified=True,
            checks=checks,
            detail=result["detail"],
        )

    # The command succeeded; the proof did not. Say both, in that order.
    note = str(result.get("detail") or "the read-back returned nothing")
    if not url:
        note += (
            " No public origin is configured, so nothing could be read back: set"
            " LEXBRIEF_PUBLIC_BASE_URL to the deployed site's address."
        )
    elif "not on the allow-list" in note:
        note += (
            " — LexBrief reads back only hosts on its publish allow-list. For a Pages project use"
            " the *.pages.dev origin, or add your own domain in lexbrief/policy.py."
        )
    return after_deploy(
        state="published",
        ok=True,
        url=url,
        verified=False,
        checks=checks,
        detail=(
            f"the deploy command succeeded but the page could not be confirmed: {note}."
            " Recorded as published, unverified."
        ),
    )


def render_markdown(result: PushResult | Mapping[str, Any]) -> list[str]:
    """One publish, described in the words the ledger stores.

    Takes either a fresh :class:`PushResult` or a hydrated ``publications`` row, because the panel
    renders a push it just made and ``scripts\\distribute.cmd log`` renders the same facts hours
    later out of the database. The two carry the numbers in different places — a row keeps the
    measurements inside ``detail_json`` — so they are read through one helper here rather than by
    making each caller know which shape it has.
    """
    data = result.as_dict() if isinstance(result, PushResult) else dict(result or {})
    stored = data.get("detail") if isinstance(data.get("detail"), Mapping) else {}

    def pick(key: str, default: Any = None) -> Any:
        value = data.get(key, default)
        return stored.get(key, default) if value in (None, "", default) else value

    state = str(pick("state") or "")
    verified = bool(pick("verified_flag") or pick("verified"))
    out = state in store.OUT_STATES
    lines = [
        f"**website** — {state}"
        + (", verified" if out and verified else ", not verified" if out else ""),
        f"- route: `{pick('route') or '—'}` · exit: {pick('exit_code')}"
        f" · {pick('seconds', 0)}s · {pick('files', 0)} file(s),"
        f" {pick('bytes', 0)} bytes",
    ]
    if pick("url"):
        lines.append(f"- url: {pick('url')}")
    if pick("command"):
        lines.append(f"- command: `{pick('command')}`")
    for check in pick("checks", []) or []:
        if isinstance(check, Mapping) and check.get("detail"):
            lines.append(f"- read-back: {check['detail']}")
    if pick("verify_detail"):
        lines.append(f"- last check: {pick('verify_detail')}")
    if pick("output"):
        lines.append(f"- the tool said: {pick('output')}")
    prose = data.get("detail") if isinstance(data.get("detail"), str) else ""
    if prose:
        lines.append(f"- {prose}")
    if pick("error"):
        lines.append(f"- {pick('error')}")
    if state in store.STATE_MEANING and state not in ("published",):
        lines.append(f"- meaning: {store.STATE_MEANING[state]}")
    lines.append(f"- attempts: {pick('attempts', 0)} · last: {pick('last_attempt_at') or '—'}")
    lines.append("- cost: 0.00 INR")
    return lines
