"""What each channel needs before it can act, answered as presence — never as a value.

Every adapter in this package has to answer the same question before it opens a socket:
*do I actually have what this platform requires?* Getting that answer wrong is how a tool ends
up either lying ("published!") about a call it could not make, or printing a token into a log
while explaining why it could not make one. This module is the only place that question is
answered, and it is written so that neither outcome is available:

* A :class:`Finding` records **that** something exists and **what shape** it has — set / not set,
  a file's JSON wrapper, the number of redirect URIs. A credential's value is never read into a
  returned structure, a row, or a printed line. Where a file is inspected, the keys are named and
  the values are not.
* Every failing requirement carries its own ``setup`` string: the exact step the owner takes, with
  the variable name and a pointer to where the value comes from. Nothing is invented on the
  owner's behalf — there is no code path here that could conjure a token, because a tool that
  could would eventually do it unprompted.
* The requirements are declared data, one tuple per platform. ``scripts\\distribute.cmd status``
  prints them verbatim, so what an owner reads is what the adapters enforce rather than a
  paraphrase of it written somewhere else.

Note the asymmetry with ``lexbrief/providers/checks.py``. That module asks whether a *route*
exists on this machine and stores the answer as a provider state. This one asks whether the
*owner has configured* a route, and deliberately does not cache the answer: an environment
variable set five minutes ago should not require a re-probe, and a revoked token should not keep
looking valid. Readiness is computed at the moment of use.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

from lexbrief import privatefile
from lexbrief.config import Settings
from lexbrief.distribute.store import (
    PLATFORMS,
    PLATFORM_PROVIDERS,
    DistributionError,
    list_rows,
    require_platform,
)
from lexbrief.providers.catalogue import spec_for

#: Where an owner-supplied OAuth client description lives. Google's own console calls this
#: "OAuth client ID → Desktop app" and hands down a JSON file with one wrapper key.
YT_CREDENTIALS_ENV = "LEXBRIEF_YT_CREDENTIALS"

#: The Instagram Graph bearer token and the professional account's id. Both come from the owner's
#: own Meta app; neither can be obtained by this code.
IG_TOKEN_ENV = "LEXBRIEF_IG_ACCESS_TOKEN"
IG_USER_ENV = "LEXBRIEF_IG_USER_ID"

#: Cloudflare Pages, reached through the vendor's own CLI. These are wrangler's documented
#: variable names — ``developers.cloudflare.com/workers/wrangler/system-environment-variables/``,
#: read 2026-12-12. LexBrief does not call the Pages upload API itself, because that interface is
#: not documented (see the note in ``lexbrief/policy.py``).
CF_TOKEN_ENV = "CLOUDFLARE_API_TOKEN"
CF_ACCOUNT_ENV = "CLOUDFLARE_ACCOUNT_ID"

#: Optional override for the deploy command. Its default is the one form the Pages documentation
#: actually shows — ``wrangler pages deploy <directory>`` — and project, branch and preview
#: settings are left to the owner's wrangler configuration rather than to flags this build cannot
#: verify exist. ``{exports}`` is replaced with the quoted export directory.
CF_COMMAND_ENV = "LEXBRIEF_PAGES_COMMAND"
DEFAULT_PAGES_COMMAND = "wrangler pages deploy {exports}"

#: The origin the deployed site is reachable at, used to read a publish back. Without it a
#: successful deploy could be recorded but not verified, and "the platform accepted it, nobody
#: checked" is a worse answer than asking the owner for one variable.
PUBLIC_BASE_ENV = "LEXBRIEF_PUBLIC_BASE_URL"

#: Files this build may write credentials into, under ``settings.admin_root``. The name is derived
#: from the platform so no caller can pass an arbitrary path into the gitignored credential
#: directory.
TOKEN_FILES: dict[str, str] = {"youtube": "youtube_oauth.json"}

#: Google's documented token endpoint for an installed application. Read from the credentials file
#: when it declares one; this value is the fallback, not the authority.
GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"


@dataclass(frozen=True)
class Requirement:
    """One thing that must be true before a channel can send anything."""

    key: str
    kind: str  # "env" | "file" | "token_store" | "manual"
    name: str
    label: str
    why: str
    setup: str
    optional: bool = False
    #: Which platform's token store a ``token_store`` requirement reads. Kept separate from
    #: ``name`` so the printed name can be the human-meaningful file path.
    platform: str = ""
    #: An alternative way to satisfy the channel. Requirements sharing an ``option`` are all
    #: needed for that option, and any one satisfied option is enough; a requirement with no
    #: option is needed outright. Website uses this because a Pages project can be pushed by
    #: Cloudflare's own CLI *or* by whichever ``LEXBRIEF_DEPLOY_MODE`` command the owner already
    #: runs — the second path must not look like a missing credential.
    option: str = ""
    #: For a ``binary`` requirement, other names that stand in for it. Wrangler can be reached
    #: through ``npx`` on a machine that has Node but not the global install, and both are the
    #: vendor's own tool rather than a route LexBrief invented.
    alternatives: tuple[str, ...] = ()
    #: Whether this thing holds a credential *value* rather than a plain setting. Drives
    #: :func:`secret_values`, which is how the transport learns what to scrub out of a platform's or
    #: a CLI's own error message. Printing the flag is safe; printing the value is not, and no code
    #: path here does.
    secret: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "kind": self.kind,
            "name": self.name,
            "label": self.label,
            "why": self.why,
            "setup": self.setup,
            "optional": self.optional,
            "platform": self.platform,
            "option": self.option,
            "alternatives": list(self.alternatives),
            "secret": self.secret,
        }


@dataclass(frozen=True)
class Finding:
    """The observed state of one requirement. ``detail`` is safe to print."""

    requirement: Requirement
    present: bool
    detail: str
    blocking: bool = True

    @property
    def key(self) -> str:
        return self.requirement.key

    @property
    def name(self) -> str:
        return self.requirement.name

    @property
    def kind(self) -> str:
        return self.requirement.kind

    @property
    def label(self) -> str:
        return self.requirement.label

    @property
    def setup(self) -> str:
        return self.requirement.setup

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "kind": self.requirement.kind,
            "name": self.requirement.name,
            "present": self.present,
            "detail": self.detail,
            "blocking": self.blocking and not self.requirement.optional,
            "setup": self.requirement.setup,
            "optional": self.requirement.optional,
        }


@dataclass
class Readiness:
    """Everything one channel needs, and what is missing right now."""

    platform: str
    provider_id: str
    findings: list[Finding] = field(default_factory=list)

    #: Channels that have to have gone first. ``rss`` is a file inside the website export, so a
    #: feed nobody can reach is not a distribution win; it inherits the website channel's state.
    depends_on: str = ""

    #: The alternative the owner's configuration already points at, where there is a choice. Used
    #: only to decide which unfinished route a refusal names.
    preferred_option: str = ""

    # -- grouping ------------------------------------------------------------
    def _buckets(self) -> tuple[list[Finding], dict[str, list[Finding]]]:
        required: list[Finding] = []
        options: dict[str, list[Finding]] = {}
        for finding in self.findings:
            name = finding.requirement.option
            if name:
                options.setdefault(name, []).append(finding)
            else:
                required.append(finding)
        return required, options

    @staticmethod
    def _holds(finding: Finding) -> bool:
        return finding.present or finding.requirement.optional

    # -- state ---------------------------------------------------------------
    @property
    def missing(self) -> list[Finding]:
        """Blocking, absent, and not covered by another option.

        An optional requirement can never make a channel unusable. When a channel has several
        alternative ways to work and none of them is complete, the report names the route the
        owner's settings already point at — failing that, the one closest to finished. An owner
        mid-way through a Cloudflare setup should be told which of the three variables is still
        unset, not shown every route at once.
        """
        required, options = self._buckets()
        out = [f for f in required if f.blocking and not self._holds(f)]
        if not options:
            return out
        satisfied = [
            name for name, members in options.items() if all(self._holds(f) for f in members)
        ]
        if satisfied:
            return out
        members = options.get(self.preferred_option)
        if members is None:
            members = min(
                options.values(),
                key=lambda group: sum(1 for f in group if not self._holds(f)),
            )
        return out + [f for f in members if f.blocking and not self._holds(f)]

    @property
    def ready(self) -> bool:
        """True only when every blocking requirement was observed. Absence is not readiness."""
        return not self.missing

    @property
    def route(self) -> str:
        """The satisfied option that makes this channel work, when options exist."""
        _, options = self._buckets()
        for name, members in options.items():
            if all(self._holds(f) for f in members):
                return name
        return ""

    @property
    def manual_only(self) -> bool:
        """Every requirement here is the owner's own action, so there is nothing to configure."""
        return bool(self.findings) and all(
            f.requirement.kind == "manual" for f in self.findings
        )

    @property
    def setup_steps(self) -> list[str]:
        """What an owner does next.

        A manual channel is never "missing" anything, but its instruction still has to be printed
        — otherwise the panel would show a green row and no way to act on it.
        """
        if self.manual_only:
            return [f.setup for f in self.findings if f.setup]
        return [f.setup for f in self.missing if f.setup]

    @property
    def summary(self) -> str:
        if self.manual_only:
            return (
                "manual by design: the owner posts from the ready-to-post package, so there is no "
                "credential to set and nothing to wait on"
            )
        if not self.ready:
            tokens: list[str] = []
            for finding in self.missing:
                token = finding.name or finding.key
                # Two requirements can share one variable (the deploy mode names both a route and
                # its command), so a repeated name carries its key rather than duplicating.
                tokens.append(token if token not in tokens else f"{token}:{finding.key}")
            return f"not configured: missing {', '.join(tokens)}"
        if self.route:
            return f"configured — route: {self.route}"
        if self.depends_on:
            return f"configured locally; it goes out with the {self.depends_on} channel"
        return "configured"

    def as_dict(self) -> dict[str, Any]:
        return {
            "platform": self.platform,
            "provider_id": self.provider_id,
            "ready": self.ready,
            "manual_only": self.manual_only,
            "route": self.route,
            "depends_on": self.depends_on,
            "preferred_option": self.preferred_option,
            "summary": self.summary,
            "missing": [f.key for f in self.missing],
            "setup_steps": self.setup_steps,
            "findings": [f.as_dict() for f in self.findings],
        }


# --------------------------------------------------------------------------- the declarations

def _env(
    key: str,
    name: str,
    label: str,
    why: str,
    setup: str,
    *,
    optional: bool = False,
    option: str = "",
    secret: bool = False,
):
    return Requirement(
        key,
        "env",
        name,
        label,
        why,
        setup,
        optional=optional,
        option=option,
        secret=secret,
    )


REQUIREMENTS: dict[str, tuple[Requirement, ...]] = {
    # The website is a directory of files; the only external thing is the push, and there are two
    # honest ways to do it. Both are declared, so a report says *which* route is live rather than
    # claiming a Cloudflare setup the owner never asked for.
    "website": (
        _env(
            CF_TOKEN_ENV,
            CF_TOKEN_ENV,
            "Cloudflare API token",
            "wrangler authenticates with this variable. The narrowest token that can publish a "
            "Pages project is 'Cloudflare Pages: Edit' scoped to that project.",
            f"Cloudflare Dash → My Profile → API Tokens → create 'Edit Cloudflare Pages', then "
            f"set {CF_TOKEN_ENV} in the environment the panel runs in. The value is read per call "
            "and never written to disk by LexBrief.",
            option="cloudflare",
            secret=True,
        ),
        _env(
            CF_ACCOUNT_ENV,
            CF_ACCOUNT_ENV,
            "Cloudflare account id",
            "Wrangler's documented account selector; without it the CLI asks interactively, which "
            "a background job cannot answer.",
            f"Copy the account id from any Cloudflare Dash Pages project page and set "
            f"{CF_ACCOUNT_ENV}.",
            option="cloudflare",
            # Not a credential in Cloudflare's own terms — an account id alone grants nothing. It is
            # listed here because an identifier of the owner's account has no business appearing in
            # a deploy log either, and the cost of masking it is zero.
            secret=True,
        ),
        Requirement(
            "wrangler",
            "binary",
            "wrangler",
            "Cloudflare's own Pages CLI",
            "Pages direct upload has no documented REST API, so the documented route is the "
            "vendor's command line. LexBrief runs it; it does not reimplement it.",
            "Install wrangler (npm install -g wrangler, or use npx). This is a separate toolchain "
            "decision and LexBrief never installs it for you. If you publish some other way, set "
            "LEXBRIEF_DEPLOY_MODE to git, netlify or custom instead.",
            option="cloudflare",
            alternatives=("npx",),
        ),
        Requirement(
            "route_selected",
            "deploy_mode",
            "LEXBRIEF_DEPLOY_MODE",
            "A push route is selected",
            "The export is always written to disk; this only says whether anything is meant to "
            "carry it off the machine. 'none' is a deliberate setting, not a missing credential, "
            "and it is reported as 'nothing will be pushed'.",
            "Set LEXBRIEF_DEPLOY_MODE to cloudflare (wrangler pages deploy) or to an existing "
            "git/netlify/custom command.",
        ),
        _env(
            PUBLIC_BASE_ENV,
            PUBLIC_BASE_ENV,
            "Public base URL of the deployed site",
            "A publish is only recorded as verified when the page can be read back from this "
            "origin. Nothing is composed from a pattern: without it the row says 'the platform "
            "accepted it, nobody checked'.",
            f"Set {PUBLIC_BASE_ENV} to the site origin, e.g. https://your-project.pages.dev.",
        ),
        Requirement(
            "existing_route",
            "existing_route",
            "LEXBRIEF_DEPLOY_MODE",
            "The existing deploy command",
            "The route this platform shipped before the Cloudflare adapter: git, netlify or "
            "custom runs the owner's own command over the export directory. If it works, the "
            "website channel is configured and the Cloudflare rows are simply unused.",
            "Either set LEXBRIEF_DEPLOY_MODE to git, netlify or custom (with "
            "LEXBRIEF_DEPLOY_COMMAND for 'custom'), or set it to cloudflare and configure the "
            "three wrangler rows.",
            option="existing-deploy",
        ),
    ),
    # YouTube needs an app the owner registered *and* a consent they personally gave to it.
    "youtube": (
        Requirement(
            "yt_client",
            "file",
            YT_CREDENTIALS_ENV,
            "Google OAuth client (Desktop app)",
            "Identifies this machine to Google. Without it there is no API call to authorise.",
            f"Google Cloud Console → APIs & Services → OAuth consent screen (External) → "
            f"create a 'Desktop app' client, download the JSON, and set {YT_CREDENTIALS_ENV} to "
            "its path. Uploading costs nothing: quota is a free 10,000 units/day.",
        ),
        Requirement(
            "yt_token",
            "token_store",
            "data/admin/youtube_oauth.json",
            "Owner's YouTube authorisation",
            "A client id alone cannot upload. Google requires the account holder to approve the "
            "upload scope in a browser, once.",
            "Run scripts\\distribute.cmd youtube-authorize and follow the browser prompt. The "
            "refresh token is written to data/admin/youtube_oauth.json, which is gitignored.",
            platform="youtube",
        ),
    ),
    # Declared manual in the catalogue. Its requirements exist so the panel can say what *would*
    # be needed, not so the adapter can act on them unprompted.
    "instagram": (
        _env(
            IG_USER_ENV,
            IG_USER_ENV,
            "Instagram business account id",
            "The container is created against one account. Graph returns it under 'me' for an "
            "approved Business/Creator account.",
            f"Set {IG_USER_ENV} to the professional account's id from the Graph API 'me' endpoint.",
        ),
        _env(
            IG_TOKEN_ENV,
            IG_TOKEN_ENV,
            "Graph API access token",
            "A long-lived token from the owner's own app, with instagram_content_publish.",
            f"Set {IG_TOKEN_ENV}. Requires Advanced Access approval on the Meta app, which is an "
            "owner step this platform cannot do on their behalf.",
            secret=True,
        ),
        _env(
            PUBLIC_BASE_ENV,
            PUBLIC_BASE_ENV,
            "Public base URL of the deployed site",
            "Content Publishing takes a media URL, not bytes. The image must already be reachable "
            "on the deployed site, so the website deploy is a dependency of this channel.",
            f"Set {PUBLIC_BASE_ENV} to the deployed site origin, e.g. "
            "https://your-project.pages.dev, after the first successful website deploy.",
        ),
    ),
    # No API an individual can obtain. Nothing to configure, and saying so is the point.
    "linkedin": (
        Requirement(
            "linkedin_manual",
            "manual",
            "",
            "Owner posts from the package",
            "LinkedIn's Community Management API review is limited to registered legal "
            "organisations with a verified Page, so there is no credential this build can use. "
            "The deliverable is the ready-to-post folder.",
            "Open linkedin.com, paste the prepared text and attach the carousel PDF. Then mark "
            "the pack posted so the ledger stops showing it as outstanding.",
        ),
    ),
    # The feed is a file inside the export; the push is the website channel's problem.
    "rss": (
        _env(
            PUBLIC_BASE_ENV,
            PUBLIC_BASE_ENV,
            "Public base URL of the deployed site",
            "Every <link> in the feed has to be absolute. Without the origin the feed is written "
            "with relative links and readers show nothing.",
            f"Set {PUBLIC_BASE_ENV} to the deployed site origin.",
            optional=True,
        ),
    ),
}


# --------------------------------------------------------------------------- the observations

def _environ(environ: Mapping[str, str] | None) -> Mapping[str, str]:
    return os.environ if environ is None else environ


def _value(env: Mapping[str, str], name: str) -> str:
    return str(env.get(name, "") or "").strip()


def _see_env(requirement: Requirement, env: Mapping[str, str]) -> Finding:
    value = _value(env, requirement.name)
    return Finding(
        requirement=requirement,
        present=bool(value),
        # Presence only. Length would still leak something about a secret, so it is not reported.
        detail="set in the environment" if value else "not set",
    )


def _client_file(requirement: Requirement, env: Mapping[str, str]) -> Finding:
    """Inspect the OAuth client JSON for its *shape*, and report key names only."""
    raw = _value(env, requirement.name)
    if not raw:
        return Finding(requirement, False, "not set")
    path = Path(raw)
    if not path.exists():
        return Finding(requirement, False, f"{path.name} does not exist at the configured path")
    if not path.is_file():
        return Finding(requirement, False, f"{path.name} is not a file")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return Finding(requirement, False, f"{path.name} could not be read as JSON: "
                                           f"{type(exc).__name__}")
    if not isinstance(payload, dict):
        return Finding(requirement, False, f"{path.name} is not a JSON object")
    inner: Any = None
    wrapper = ""
    for candidate in ("installed", "web"):
        if isinstance(payload.get(candidate), dict):
            inner, wrapper = payload[candidate], candidate
            break
    if inner is None:
        return Finding(
            requirement, False,
            f"{path.name} has no 'installed' or 'web' wrapper — it is not a Google OAuth client "
            "file of the shape the console downloads",
        )
    wanted = ("client_id", "client_secret", "auth_uri", "token_uri", "redirect_uris")
    have = [name for name in wanted if name in inner]
    absent = [name for name in wanted if name not in inner]
    if not {"client_id", "client_secret"}.issubset(have):
        return Finding(
            requirement, False,
            f"{path.name} ({wrapper}) is missing {', '.join(absent) or 'client_id/client_secret'}",
        )
    redirects = inner.get("redirect_uris")
    count = len(redirects) if isinstance(redirects, (list, tuple)) else 0
    return Finding(
        requirement, True,
        f"{path.name} ({wrapper}): {', '.join(have)}"
        + (f", {count} redirect uri(s)" if count else ""),
    )


def _token_store(settings: Settings | None, requirement: Requirement) -> Finding:
    if settings is None:
        return Finding(requirement, False, "no data root to read the authorisation from")
    if not requirement.platform:
        return Finding(
            requirement, False, "this requirement names no platform token store to read"
        )
    path = token_file(settings, requirement.platform)
    if not path.is_file():
        return Finding(requirement, False, f"{path.name} not written yet")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return Finding(requirement, False, f"{path.name} could not be read: {type(exc).__name__}")
    scopes = payload.get("scopes") if isinstance(payload, dict) else None
    has_refresh = bool(isinstance(payload, dict) and str(payload.get("refresh_token") or "").strip())
    if not has_refresh:
        return Finding(requirement, False, f"{path.name} holds no refresh token")
    return Finding(
        requirement, True,
        f"{path.name} present"
        + (f", scopes: {', '.join(str(s) for s in scopes)}" if isinstance(scopes, list) and scopes else "")
        + " — values never read into a report",
    )


def _manual(requirement: Requirement) -> Finding:
    """A manual channel is "configured" in the only sense that word has here: the owner is the
    actor. It still can never be automatic, which ``ship.py`` enforces from the catalogue."""
    return Finding(
        requirement, True, "the owner performs this step; no credential exists to set"
    )


#: Modes ``lexbrief/deploy.py`` recognises as running a command of their own. ``cloudflare`` is
#: listed separately because it is the adapter in this package, not a shell command.
DEPLOY_ROUTES = ("git", "netlify", "custom")
UPLOAD_ROUTES = ("cloudflare",)


def _deploy_mode(requirement: Requirement, env: Mapping[str, str]) -> Finding:
    """Is any route selected at all? ``none`` is a choice, and it is reported as one."""
    mode = _value(env, requirement.name) or "none"
    if mode in DEPLOY_ROUTES + UPLOAD_ROUTES:
        return Finding(requirement, True, f"LEXBRIEF_DEPLOY_MODE={mode}")
    return Finding(
        requirement, False,
        f"LEXBRIEF_DEPLOY_MODE={mode}: the export is written to disk and nothing pushes it",
    )


def _existing_route(requirement: Requirement, env: Mapping[str, str]) -> Finding:
    """The git/netlify/custom path, which lives outside this package but ships with the product."""
    mode = _value(env, "LEXBRIEF_DEPLOY_MODE") or "none"
    if mode not in DEPLOY_ROUTES:
        return Finding(requirement, False, f"LEXBRIEF_DEPLOY_MODE={mode}, so no command runs")
    if mode == "custom" and not _value(env, "LEXBRIEF_DEPLOY_COMMAND"):
        return Finding(
            requirement, False,
            "mode is 'custom' but LEXBRIEF_DEPLOY_COMMAND is empty, so deploy would raise",
        )
    return Finding(requirement, True, f"mode {mode} runs the owner's own deploy command")


#: Channels that only reach the world through another channel's push.
#:
#: Instagram belongs here for a reason that is easy to miss: its API is given an image *URL*, so the
#: card has to be on the deployed site before Meta will fetch it. A channel whose own requirements are
#: all satisfied and whose pictures are still on this laptop is not ready to act, and a report that
#: said otherwise would be the one kind of green light that costs the owner a confusing API error.
DEPENDS_ON: dict[str, str] = {"rss": "website", "instagram": "website"}


#: Bound at module level so a test can replace it: whether a developer happens to have Node on
#: their laptop must not decide whether a test passes.
def _which(name: str) -> str:
    return shutil.which(name) or ""


def _binary(requirement: Requirement) -> Finding:
    """Is the vendor's own tool on PATH? Presence of the *name*, never a version claim."""
    candidates = (requirement.name,) + tuple(requirement.alternatives)
    for candidate in candidates:
        if candidate and _which(candidate):
            return Finding(requirement, True, f"{candidate} is on PATH")
    return Finding(
        requirement, False,
        f"{', '.join(c for c in candidates if c)} not found on PATH",
    )


def deploy_command(env: Mapping[str, str] | None = None) -> str:
    """The command that would push the export, or ``""`` when nothing is configured to.

    Only two forms exist here, and both are the vendor's documented ones: an owner-written
    override, or ``wrangler pages deploy <directory>`` — the command that appears on the Pages
    direct-upload page. Flags this build has not verified (project name, branch, preview) are left
    to the owner's wrangler configuration rather than invented here.
    """
    environ = _environ(env)
    override = _value(environ, CF_COMMAND_ENV)
    if override:
        return override
    if _which("wrangler"):
        return DEFAULT_PAGES_COMMAND
    if _which("npx"):
        # The exact documented form. If npx wants to install wrangler first it will say so on
        # stderr, and that message is what the ledger records rather than a guess at a flag.
        return "npx wrangler pages deploy {exports}"
    return ""


def public_base(env: Mapping[str, str] | None = None) -> str:
    """The site origin, without a trailing slash. ``""`` when unset — never guessed."""
    return _value(_environ(env), PUBLIC_BASE_ENV).rstrip("/")


def _preferred_option(env: Mapping[str, str], platform: str) -> str:
    """Which alternative the owner has already asked for, so the report follows their choice.

    Without this, a half-finished Cloudflare setup would be reported as "set the deploy mode to
    git/netlify/custom" simply because that option needs one variable instead of three.
    """
    if platform != "website":
        return ""
    mode = _value(env, "LEXBRIEF_DEPLOY_MODE") or "none"
    if mode in UPLOAD_ROUTES:
        return "cloudflare"
    if mode in DEPLOY_ROUTES:
        return "existing-deploy"
    return ""


#: One observer per requirement kind. Keeps :func:`check` a loop instead of a ladder.
_OBSERVERS: dict[str, Callable[[Requirement, Mapping[str, str], Settings | None], Finding]] = {
    "env": lambda req, env, settings: _see_env(req, env),
    "file": lambda req, env, settings: _client_file(req, env),
    "token_store": lambda req, env, settings: _token_store(settings, req),
    "deploy_mode": lambda req, env, settings: _deploy_mode(req, env),
    "existing_route": lambda req, env, settings: _existing_route(req, env),
    "binary": lambda req, env, settings: _binary(req),
    "manual": lambda req, env, settings: _manual(req),
}


def check(
    platform: str,
    *,
    settings: Settings | None = None,
    environ: Mapping[str, str] | None = None,
) -> Readiness:
    """What ``platform`` needs, and which of it exists on this machine right now."""
    name = require_platform(platform)
    env = _environ(environ)
    readiness = Readiness(
        platform=name,
        provider_id=PLATFORM_PROVIDERS.get(name, ""),
        depends_on=DEPENDS_ON.get(name, ""),
        preferred_option=_preferred_option(env, name),
    )
    for requirement in REQUIREMENTS.get(name, ()):
        observer = _OBSERVERS.get(requirement.kind)
        if observer is None:  # a new kind without an observer is a bug, stated as one
            readiness.findings.append(
                Finding(requirement, False, f"no observer for requirement kind "
                                             f"{requirement.kind!r}")
            )
            continue
        readiness.findings.append(observer(requirement, env, settings))
    return readiness


def check_all(
    *,
    settings: Settings | None = None,
    environ: Mapping[str, str] | None = None,
    platforms: tuple[str, ...] = PLATFORMS,
) -> dict[str, Readiness]:
    return {
        platform: check(platform, settings=settings, environ=environ)
        for platform in platforms
    }


def require(platform: str, *, settings: Settings | None = None) -> Readiness:
    """:func:`check`, raising when the channel is not usable.

    The message lists the owner's steps rather than only the missing names, because the person
    reading it is the one who has to perform them.
    """
    readiness = check(platform, settings=settings)
    if not readiness.ready:
        raise DistributionError(
            f"{platform} is not configured. "
            + readiness.summary
            + " Steps: "
            + " ".join(readiness.setup_steps),
            kind="needs_setup",
        )
    return readiness


def value(platform: str, key: str, *, environ: Mapping[str, str] | None = None) -> str:
    """Read one credential's value, at the moment of use, for the adapter that needs it.

    This is the only function in the package that returns a secret, and it returns nothing the
    caller could have not obtained from the environment itself. Its existence is what lets every
    *reporting* path stay value-free: an adapter calls this exactly once, at the point of the
    request, and nothing hands the value back up to a row, a log line or a panel.
    """
    name = require_platform(platform)
    env = _environ(environ)
    for requirement in REQUIREMENTS.get(name, ()):
        if requirement.key == key:
            if requirement.kind in ("env", "file"):
                return _value(env, requirement.name)
            if requirement.kind == "token_store":
                raise DistributionError(
                    f"{key} is a stored authorisation, not an environment value; read it with "
                    "load_tokens()",
                    kind="needs_setup",
                )
            return ""
    raise DistributionError(
        f"{platform!r} has no requirement {key!r}", kind="unknown_requirement"
    )


# --------------------------------------------------------------------------- the token store

def token_file(settings: Settings, platform: str) -> Path:
    """The gitignored path where an owner's authorisation for ``platform`` is kept."""
    name = require_platform(platform)
    filename = TOKEN_FILES.get(name)
    if not filename:
        raise DistributionError(
            f"{name} keeps no authorisation on this machine; only "
            f"{', '.join(sorted(TOKEN_FILES))} do",
            kind="no_token_store",
        )
    return (Path(settings.admin_root) / filename).resolve()


def load_tokens(settings: Settings, platform: str) -> dict[str, Any]:
    """Read a stored authorisation, or ``{}``. Contents are for the adapter, never for a report."""
    path = token_file(settings, platform)
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def save_tokens(settings: Settings, platform: str, payload: Mapping[str, Any]) -> Path:
    """Write an authorisation into the credential directory, replacing any earlier one.

    The directory lives under ``data/``, which is gitignored so the file is never
    published, and :func:`lexbrief.privatefile.write_private` tightens its NTFS access
    control list so the same directory does not hand it to every other principal on the
    machine. Nothing here copies the payload anywhere else, returns it in a message, or
    logs it.
    """
    path = token_file(settings, platform)
    clean = {str(k): v for k, v in dict(payload or {}).items()}
    if not clean:
        raise DistributionError("refusing to write an empty authorisation", kind="needs_setup")
    privatefile.write_private_json(path, clean)
    return path


def client_credentials(
    settings: Settings | None = None,
    *,
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """The registered YouTube client description, or ``{}`` when absent or malformed."""
    env = _environ(environ)
    raw = _value(env, YT_CREDENTIALS_ENV)
    if not raw:
        return {}
    path = Path(raw)
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(payload, dict):
        return {}
    for wrapper in ("installed", "web"):
        inner = payload.get(wrapper)
        if isinstance(inner, dict):
            data = dict(inner)
            data["_wrapper"] = wrapper
            return data
    return {}


def token_uri(client: Mapping[str, Any]) -> str:
    """The endpoint the client file declares, falling back to Google's documented one."""
    return str(dict(client or {}).get("token_uri") or GOOGLE_TOKEN_URI).strip()


# ---------------------------------------------------------------- value-aware redaction

#: JSON keys whose *values* are credentials wherever they turn up — a stored authorisation, an
#: OAuth client description, a token exchange response.
SECRET_JSON_KEYS = (
    "access_token",
    "refresh_token",
    "id_token",
    "client_secret",
    "token",
    "password",
    "secret",
)

#: Below this length a value is too generic to mask: scrubbing a four-character setting out of every
#: log line would destroy the report while protecting nothing.
MIN_SECRET_LENGTH = 4


def secret_values(
    *, settings: Settings | None = None, environ: Mapping[str, str] | None = None
) -> tuple[str, ...]:
    """Every credential value this machine currently holds, longest first.

    Nothing that *reports* configuration needs this — that is what the presence-only findings are
    for, and they never read a value into a structure. This list exists for the one place a
    credential can arrive uninvited: text a platform or a vendor CLI wrote about itself. "ERROR:
    token cft_… rejected" matches no pattern; only the known value recognises itself.

    The result is passed to :func:`lexbrief.distribute.http.redact` and to
    :class:`~lexbrief.distribute.http.Transport`, which remove those literals from anything they
    return or record. It is never itself returned to a caller's caller, stored, or printed — so the
    one thing this function can leak is the length and shape of the list, and it is only ever
    consumed in the same call that produced it.

    Nothing is cached. A token revoked this minute should stop being treated as live, and the scan
    costs a few dictionary lookups plus two file reads per publish.
    """
    env = _environ(environ)
    found: set[str] = set()

    def keep(raw: object) -> None:
        text = str(raw or "").strip()
        if len(text) >= MIN_SECRET_LENGTH:
            found.add(text)

    for requirements in REQUIREMENTS.values():
        for requirement in requirements:
            if requirement.secret and requirement.kind in ("env", "file"):
                keep(_value(env, requirement.name))
    client = client_credentials(environ=env)
    for key in SECRET_JSON_KEYS:
        keep(client.get(key))
    if settings is not None:
        for platform in TOKEN_FILES:
            for key in SECRET_JSON_KEYS:
                keep(load_tokens(settings, platform).get(key))
    return tuple(sorted(found, key=len, reverse=True))


# --------------------------------------------------------------------------- reporting


def describe(readiness: Readiness | Mapping[str, Any]) -> list[str]:
    """Printable lines for one channel: state, then the steps that would change it."""
    data = readiness.as_dict() if isinstance(readiness, Readiness) else dict(readiness or {})
    lines = [f"{data.get('platform')}: {data.get('summary')}"]
    for finding in data.get("findings") or []:
        mark = "ok" if finding.get("present") else "missing"
        detail = f" — {finding.get('detail')}" if finding.get("detail") else ""
        lines.append(f"  [{mark}] {finding.get('label')} ({finding.get('name') or '—'}){detail}")
    for step in data.get("setup_steps") or []:
        lines.append(f"  → {step}")
    return lines


def render_markdown(status: Mapping[str, Any]) -> list[str]:
    """The channel table for a written report, with the steps under each failing row.

    Rendered from the same dictionaries the panel consumes, so a report and the screen cannot
    describe a channel differently — which is the usual way a "it looked ready in the log"
    argument starts.
    """
    data = dict(status or {})
    rows = list(data.get("channels") or [])
    lines = [
        f"Channels ready to act without a person: **{data.get('can_act', 0)} of "
        f"{data.get('total', len(rows))}**. Credentials are reported as present or absent only — "
        "no value is ever stored or printed by LexBrief.",
        "",
        "| channel | state | provider | outstanding |",
        "| --- | --- | --- | --- |",
    ]
    for row in rows:
        state = "ready" if row.get("ready") else "needs setup"
        if row.get("manual_only"):
            state = "manual step"
        elif row.get("can_act") is False and row.get("ready"):
            state = "ready, manual route"
        lines.append(
            f"| {row.get('platform')} | {state} | `{row.get('provider_id') or '—'}` "
            f"| {row.get('outstanding', '—')} |"
        )
    for row in rows:
        steps = list(row.get("setup_steps") or [])
        if row.get("ready") and not row.get("manual_only") and not steps:
            continue
        lines.extend(["", f"**{row.get('platform')}** — {row.get('summary')}"])
        for finding in row.get("findings") or []:
            mark = "✓" if finding.get("present") else "✗"
            lines.append(
                f"- {mark} {finding.get('label')} — {finding.get('detail') or '—'}"
            )
        for step in steps:
            lines.append(f"- → {step}")
    return lines


def status_block(
    *,
    settings: Settings | None = None,
    environ: Mapping[str, str] | None = None,
    conn: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    """Every channel at once, in the order the ledger uses.

    The aggregate counts are what the panel shows next to the pause control: an owner should see
    "2 of 5 channels can act" before they see any individual failure. ``configured`` counts the
    requirements that are met; ``can_act`` additionally excludes channels the catalogue declares
    manual. That is a statement about running *unattended*, not about the button being dead — a
    manual channel is exactly what an owner's explicit press is for, and ``ship.py`` allows it
    when a person asked.
    """
    readiness = check_all(settings=settings, environ=environ)
    rows = [readiness[p].as_dict() for p in PLATFORMS if p in readiness]
    if conn is not None:
        # Joined so a report can say "instagram is configured and 4 packs are still waiting",
        # which is the sentence that actually makes an owner press something.
        joined = {entry["platform"]: entry for entry in audit(conn, settings=settings)}
        for row in rows:
            entry = joined.get(str(row["platform"]), {})
            row["rows"] = int(entry.get("rows") or 0)
            row["outstanding"] = int(entry.get("outstanding") or 0)
    for row in rows:
        blocked_by = str(row.get("depends_on") or "")
        if blocked_by:
            parent = next((r for r in rows if r["platform"] == blocked_by), None)
            row["dependency_ready"] = bool(parent and parent["ready"])
            row["can_act"] = bool(row["ready"]) and row["dependency_ready"] and not _is_manual(
                row["provider_id"]
            )
        else:
            row["can_act"] = bool(row["ready"]) and not _is_manual(row["provider_id"])
    return {
        "channels": rows,
        "configured": sum(1 for row in rows if row["ready"]),
        "can_act": sum(1 for row in rows if row["can_act"]),
        "total": len(rows),
        "manual_channels": [row["platform"] for row in rows if _is_manual(row["provider_id"])],
        "needs_setup": [row["platform"] for row in rows if not row["ready"]],
    }


def _is_manual(provider_id: str) -> bool:
    """Whether the declared route for a provider can ever run without a person."""
    try:
        return bool(spec_for(str(provider_id or "")).manual_only)
    except LookupError:
        # An unmapped provider id is not "not manual"; it is unknown, and unknown stays shut.
        return True


def audit(conn: sqlite3.Connection, *, settings: Settings | None = None) -> list[dict[str, Any]]:
    """Readiness joined to the publication rows, for the panel's channel table.

    Joined rather than cached, so a channel that lost its token shows up as a problem on the
    rows that are still waiting for it.
    """
    out: list[dict[str, Any]] = []
    for platform in PLATFORMS:
        readiness = check(platform, settings=settings).as_dict()
        rows = list_rows(conn, platform=platform, limit=1000)
        outstanding = [
            row for row in rows
            if str(row.get("state") or "") not in {"published", "marked_posted", "cancelled"}
        ]
        out.append(
            {
                **readiness,
                "rows": len(rows),
                "outstanding": len(outstanding),
            }
        )
    return out
