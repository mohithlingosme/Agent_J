"""The Instagram channel: publish a card that is already living on the deployed site.

One fact about the platform shapes this whole module, and it is the reason the channel is declared
``manual`` in the catalogue rather than quietly automated: **Content Publishing takes a URL, not
bytes.** Meta's documented flow is ``POST /{ig-id}/media`` with ``image_url``, then
``POST /{ig-id}/media_publish`` with the ``creation_id`` the first call returned
(`developers.facebook.com/documentation/instagram-platform/content-publishing`, read 2026-12-12).
Instagram fetches the picture from the open internet, so a card that exists only on this laptop
cannot be published however good the token is. That makes the website channel a real dependency,
and it is why :data:`lexbrief.distribute.credentials.DEPENDS_ON` lists instagram under website.

Because of that, this adapter's design follows the site rather than the file:

* **Nothing is claimed reachable that was not read.** Before a container is created the image URL is
  fetched through the same guarded transport, and a 404 defers the publish with the address that
  failed. "It should be up there by now" is not something a ledger row should be built on.
* **The allowance is read, never assumed.** ``GET /{ig-id}/content_publishing_limit`` answers
  ``quota_usage`` with the account's own ``config``, and those two numbers are the only ones this
  module will state. A spent allowance defers the push; an unread one does not stop it, and the
  difference between those two sentences is recorded as ``not exposed by provider`` rather than as a
  guessed zero.
* **The words are LexBrief's words.** The caption comes from the pack, or from an owner's override,
  or from the brief's own headline — in that order, with the source named — and the pack's hashtags
  are appended because the ready-to-post folder keeps them in a separate file and the API has one
  text field. A cut is reported in ``notes``, never taken silently.
* **The proof is the platform's.** ``published`` needs an id from ``media_publish``; ``verified``
  needs the media object read back with a ``permalink`` in it. No URL is composed from a pattern
  here: ``https://instagram.com/p/…`` comes from Meta or it does not appear.

A reel is deliberately absent. The same two calls with ``media_type=REELS`` and ``video_url`` would
be a dozen lines, but the video this project makes goes to YouTube as bytes and no publicly
reachable video URL exists on this install, so the branch would be code with no possible input.
When the site starts serving a render, that is the moment to add it.

Nothing here can spend money. Publishing is free-tier and inside a per-account allowance the
platform enforces; the token is read from the owner's environment at the moment of use, sent only to
the two Graph hosts on ``policy.PUBLISH_HOSTS``, and scrubbed — along with every other known
credential value — from anything this module stores, returns or prints.
"""

from __future__ import annotations

import sqlite3
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from lexbrief.config import Settings
from lexbrief.deploy import exports_directory
from lexbrief.distribute import controls, credentials, http, pieces, store
from lexbrief.providers.catalogue import NOT_EXPOSED
from lexbrief.providers.registry import CallOutcome, ProviderRegistry, spec_for
from lexbrief.storage.repo import utc_now

PLATFORM = "instagram"

#: The declared route this channel acts through.
PROVIDER_ID = "instagram-graph"

#: The two hosts Meta documents for the Instagram publishing endpoints. The first is the Instagram
#: API (logged in with the Instagram account itself), the second the Graph API reached through a
#: Facebook business login; ``policy.PUBLISH_HOSTS`` carries both for that reason. An owner may pick
#: one, and no other host is offered — an allow-list this short is the point of the guard.
GRAPH_HOSTS = ("https://graph.instagram.com", "https://graph.facebook.com")
DEFAULT_GRAPH_HOST = GRAPH_HOSTS[0]
GRAPH_HOST_ENV = "LEXBRIEF_IG_GRAPH_HOST"

#: The version segment Meta's own example URL carries on the day this was written:
#: ``https://graph.instagram.com/v27.0/<ig-id>/media``. It is a constant with an override rather than
#: a string in a URL because Graph adds a version every few months and an owner should be able to
#: follow it without a code edit.
API_VERSION = "v27.0"
API_VERSION_ENV = "LEXBRIEF_IG_API_VERSION"

#: Owner-set overrides for the three things that go out: which picture(s), and the words.
IMAGE_URL_ENV = "LEXBRIEF_IG_IMAGE_URL"
IMAGE_URLS_ENV = "LEXBRIEF_IG_IMAGE_URLS"
CAPTION_ENV = "LEXBRIEF_IG_CAPTION"
HASHTAGS_ENV = "LEXBRIEF_IG_HASHTAGS"
PACK_ENV = "LEXBRIEF_IG_PACK"

#: Instagram's own caption limit, the same figure :func:`lexbrief.social.instagram._normalise_caption`
#: already clips a generated caption to. Over-length is truncated and reported, not resent.
CAPTION_LIMIT = 2200

#: Fields read back from the media object. ``permalink`` is the load-bearing one: it is the only
#: address the platform itself gives for the post, so it is the only one stored on the row.
MEDIA_FIELDS = "id,caption,permalink,media_type,timestamp"

#: The allowance endpoint's documented fields — usage against the account's own config.
LIMIT_FIELDS = "quota_usage,config"

#: Where a deployed card lives under the site's own origin. :mod:`lexbrief.distribute` writes the
#: export directory; this prefix is the convention the packer and this reader agree on, named once so
#: a rename breaks a test rather than publishing a 404.
ASSET_ROOT = "assets/instagram"

#: The post image's filename inside a pack's ``ready`` folder — :func:`lexbrief.social.instagram
#: .build_ready_pack` is what writes it, and its listing is where this module reads the real name
#: rather than restating the rule.
READY_PREFIX = "post"

#: A card fetch is a couple of hundred kilobytes on a home connection.
PROBE_TIMEOUT_SECONDS = 20.0


def log(*lines: str) -> None:  # pragma: no cover - console helper
    for line in lines:
        print(line)


@dataclass
class PublishResult:
    """What the channel did, in the vocabulary the ledger uses."""

    state: str
    ok: bool = False
    media_id: str = ""
    container_id: str = ""
    url: str = ""
    permalink: str = ""
    verified: bool = False
    media_type: str = ""
    caption: str = ""
    caption_source: str = ""
    images: list[str] = field(default_factory=list)
    pack_id: str = ""
    endpoint: str = ""
    status: int = 0
    seconds: float = 0.0
    quota_reported: str = NOT_EXPOSED
    detail: str = ""
    error: str = ""
    checks: list[dict[str, Any]] = field(default_factory=list)
    attempts: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "platform": PLATFORM,
            "provider_id": PROVIDER_ID,
            "state": self.state,
            "ok": self.ok,
            "media_id": self.media_id,
            "container_id": self.container_id,
            "url": self.url,
            "permalink": self.permalink,
            "verified": self.verified,
            "media_type": self.media_type,
            "caption": self.caption,
            "caption_source": self.caption_source,
            "images": list(self.images),
            "pack": self.pack_id,
            "endpoint": http.redact_url(self.endpoint),
            "status": self.status,
            "seconds": round(float(self.seconds), 3),
            "detail": self.detail,
            "error": self.error,
            "quota_reported": self.quota_reported,
            "checks": self.checks,
            "attempts": self.attempts,
            "cost_inr": 0.0,
        }


# ---------------------------------------------------------------------------- the endpoints

def graph_root(environ: Mapping[str, str] | None = None) -> str:
    """``https://graph.instagram.com/v27.0`` — host from the owner, version from the constant.

    The host is checked against :data:`GRAPH_HOSTS` rather than passed through: an override that
    points the channel at some other origin would be refused by the policy guard mid-publish, and a
    refusal that names the two real hosts is a better finding than one that quotes a URL back.
    """
    env = dict(environ or {})
    raw = str(env.get(GRAPH_HOST_ENV) or "").strip().rstrip("/")
    host = raw or DEFAULT_GRAPH_HOST
    if "://" not in host:
        host = f"https://{host}"
    if host not in GRAPH_HOSTS:
        raise store.DistributionError(
            f"{GRAPH_HOST_ENV}={host!r} is not one of the two Graph hosts this channel is allowed "
            f"to talk to ({', '.join(GRAPH_HOSTS)}); nothing was sent",
            kind="needs_setup",
        )
    version = str(env.get(API_VERSION_ENV) or API_VERSION).strip().lstrip("/")
    return f"{host}/{version}"


def media_endpoint(root: str, account: str) -> str:
    return f"{root}/{account}/media"


def publish_endpoint(root: str, account: str) -> str:
    return f"{root}/{account}/media_publish"


def limit_endpoint(root: str, account: str) -> str:
    return f"{root}/{account}/content_publishing_limit"


def object_endpoint(root: str, media_id: str) -> str:
    return f"{root}/{media_id}"


def automation_allowed() -> bool:
    """Whether the catalogue still declares this route automatic. It does not, and that is a fact
    about the platform's review process rather than about this build: an unattended run must refuse,
    an owner's press may proceed."""
    return not spec_for(PROVIDER_ID).manual_only


def account_id(environ: Mapping[str, str] | None = None) -> str:
    """The professional account's id the owner read from the Graph ``me`` endpoint."""
    return str(dict(environ or {}).get(credentials.IG_USER_ENV) or "").strip()


def access_token(settings: Settings | None = None, environ: Mapping[str, str] | None = None) -> str:
    """The bearer token, read at the moment of use through the one function that returns a secret."""
    return credentials.value(PLATFORM, credentials.IG_TOKEN_ENV, environ=environ)


# ------------------------------------------------------------------------------- the pack

def _packs(settings: Settings) -> list[dict[str, Any]]:
    """This install's Instagram packs, newest first, through the loader that owns their format."""
    try:
        from lexbrief.social import list_packs
    except ImportError:  # pragma: no cover - the package ships together
        return []
    return [dict(entry) for entry in list_packs(settings) or [] if isinstance(entry, Mapping)]


def pack_for_brief(
    settings: Settings, brief_id: str, *, pack: str = "", environ: Mapping[str, str] | None = None
) -> dict[str, Any]:
    """The pack for this brief, or ``{}``.

    ``LEXBRIEF_IG_PACK`` (or the ``pack`` argument) picks one by id, which is what an owner wants when
    a brief has three packs and only one has a chosen card. A named pack that is not on disk yields
    ``{}`` and stays visible in the refusal rather than falling through to a different picture.
    """
    env = dict(environ or {})
    wanted = str(pack or env.get(PACK_ENV) or "").strip()
    packs = _packs(settings)
    if wanted:
        for entry in packs:
            if str(entry.get("pack_id") or "") == wanted:
                return entry
        return {}
    for entry in packs:
        if str(entry.get("brief_id") or "") == str(brief_id or ""):
            return entry
    return {}


def ready_directory(settings: Settings, pack: Mapping[str, Any]) -> Path:
    """A pack's ``ready`` folder, by the one rule this module uses to look inside it.

    ``ready_dir`` exists only on a pack read through :func:`~lexbrief.social.instagram.load_pack`, so
    the listing's ``directory`` is the fallback — without it a pack found by the listing would look
    like a pack with no card, which is a wrong fact about the owner's disk.

    Public because :func:`lexbrief.distribute.packages.stage_card` has to name the source file it
    copies, and a second copy of this rule would be two rules.
    """
    data = dict(pack or {})
    named = str(data.get("ready_dir") or "").strip()
    return Path(named) if named else Path(str(data.get("directory") or "")) / "ready"


def ready_files(settings: Settings, pack: Mapping[str, Any]) -> list[str]:
    """The card names in a pack's ``ready`` folder, as written.

    Read from disk rather than composed: :func:`lexbrief.social.instagram.build_ready_pack` keeps the
    chosen image's own suffix, so the deployed filename is whatever it wrote, not ``post.jpg`` by
    assumption. Sorted, so a two-card pack has a stable order across runs.
    """
    root = ready_directory(settings, pack)
    if not root.is_dir():
        return []
    return sorted(
        path.name for path in root.iterdir() if path.is_file() and path.name.startswith(READY_PREFIX)
    )


def public_image_paths(
    settings: Settings, pack: Mapping[str, Any], names: Sequence[str]
) -> list[dict[str, Any]]:
    """Where each card must be on the deployed site, and whether it is on disk here.

    The path is ``assets/instagram/<pack>/<file>`` inside the export directory — the tree the website
    channel pushes — so the URL and the file the packer wrote are two views of one convention named in
    this module. The directory itself comes from :func:`lexbrief.deploy.exports_directory`, the same
    helper the deployer uploads, and the address comes from :func:`lexbrief.distribute.pieces.asset_url`,
    the same helper that addresses the article, so a card can never end up published beside a page it
    is not actually next to.
    """
    data = dict(pack or {})
    token = str(data.get("pack_id") or "").replace("/", "-").strip("-") or str(data.get("brief_id") or "")
    root = exports_directory(settings)
    out: list[dict[str, Any]] = []
    for name in names:
        clean = Path(str(name)).name
        relative = "/".join(part for part in (ASSET_ROOT, token, clean) if part)
        local = root / Path(*relative.split("/"))
        out.append(
            {
                "file": clean,
                "relative": relative,
                "local": str(local),
                "exists": local.is_file(),
                "bytes": local.stat().st_size if local.is_file() else 0,
            }
        )
    return out


def image_plan(
    settings: Settings,
    piece: pieces.Piece,
    pack: Mapping[str, Any],
    *,
    urls: Sequence[str] = (),
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """The picture(s) this push would send, and how each was arrived at.

    Order: an explicit argument, then ``LEXBRIEF_IG_IMAGE_URL(S)``, then the pack's own card under the
    deployed site. The last is *derived*, so it is only ever a candidate — :func:`publish` fetches it
    before it believes it, which is the difference between a guess and a check.
    """
    env = dict(environ or {})
    given = [str(u).strip() for u in (urls or []) if str(u).strip()]
    if not given:
        single = str(env.get(IMAGE_URL_ENV) or "").strip()
        listed = str(env.get(IMAGE_URLS_ENV) or "").strip()
        given = [part.strip() for part in listed.split(",") if part.strip()] or (
            [single] if single else []
        )
    base = credentials.public_base(env)
    if given:
        return {
            "source": "override",
            "urls": given,
            "files": [],
            "why": f"named by the caller or {IMAGE_URL_ENV}/{IMAGE_URLS_ENV}",
            "base": base,
        }
    names = ready_files(settings, pack)
    if not names:
        return {
            "source": "pack" if pack else "none",
            "urls": [],
            "files": [],
            "why": (
                "the pack has no ready folder, so there is no card to publish — choose an image and "
                "build the ready pack first"
                if pack
                else "no Instagram pack exists for this brief"
            ),
            "base": base,
        }
    if not base:
        return {
            "source": "pack",
            "urls": [],
            "files": public_image_paths(settings, pack, names),
            "why": f"the card is in the pack but no public origin is set: {credentials.PUBLIC_BASE_ENV}",
            "base": "",
        }
    files = public_image_paths(settings, pack, names)
    return {
        "source": "pack",
        "urls": [pieces.asset_url(base, entry["relative"]) for entry in files],
        "files": files,
        "why": "the pack's own card, at the address the website channel deploys it to",
        "base": base,
    }


def caption_plan(
    settings: Settings,
    piece: pieces.Piece,
    pack: Mapping[str, Any],
    *,
    caption: str = "",
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """The words that would go out, with their source and every cut reported.

    ``settings`` is unused today and kept in the signature so this function has the same shape as the
    other resolvers: a caller can hand all three the same three arguments.
    """
    env = dict(environ or {})
    data = dict(pack or {})
    notes: list[str] = []
    text = str(caption or "").strip() or str(env.get(CAPTION_ENV) or "").strip()
    source = "override" if text else ""
    if not text:
        text = " ".join(str(data.get("caption") or "").split()).strip()
        if text:
            source = "pack"
    if not text:
        text = piece.title
        if text:
            source = "headline"
            notes.append("the pack holds no caption, so the brief's headline was used")
    tags = [str(t).strip() for t in (data.get("hashtags") or []) if str(t).strip()]
    if str(env.get(HASHTAGS_ENV) or "").strip():
        tags = [t for t in str(env.get(HASHTAGS_ENV)).replace(",", " ").split() if t]
    if tags:
        line = " ".join(tags if tags[0].startswith("#") else [f"#{t}" for t in tags])
        # The ready folder keeps caption and hashtags in two files because that is how a person copies
        # them; the API has one field, so the join happens here — and only when the words are not
        # already in the caption, because a doubled tag block is what an owner would notice first.
        if line.split()[0] not in text:
            text = f"{text}\n\n{line}".strip()
            notes.append(f"the pack's {len(tags)} hashtag(s) were appended")
    original = len(text)
    if original > CAPTION_LIMIT:
        text = text[:CAPTION_LIMIT].rstrip()
        notes.append(
            f"the caption is Instagram's own limit ({CAPTION_LIMIT} characters), so "
            f"{original - len(text)} character(s) were cut from the end"
        )
    return {
        "text": text,
        "source": source or "none",
        "characters": len(text),
        "hashtags": tags,
        "notes": notes,
    }


# ---------------------------------------------------------------------------- read-only calls

def probe(
    url: str,
    *,
    conn: sqlite3.Connection | None = None,
    settings: Settings | None = None,
    environ: Mapping[str, str] | None = None,
    transport: http.Transport | None = None,
    timeout: float = PROBE_TIMEOUT_SECONDS,
    item_id: str = "",
) -> dict[str, Any]:
    """Ask the deployed site for the card, and report exactly what it said.

    A ``HEAD`` first, because a card is a few hundred kilobytes and the answer this call needs is a
    status; a site that answers ``405`` (or refuses the method in some other way) gets one ``GET``,
    since not every static host implements ``HEAD`` for every path. Either way this is the check that
    turns "the packer wrote a file" into "Instagram will be able to fetch it".
    """
    target = str(url or "")
    if not target:
        return {"checked": False, "reachable": False, "detail": "no URL to check"}
    secrets = credentials.secret_values(settings=settings, environ=environ)
    carrier = transport or http.Transport(
        provider_id=PROVIDER_ID,
        capability="publish",
        conn=conn,
        item_id=item_id,
        secrets=secrets,
        timeout=timeout,
    )
    response = carrier.request("HEAD", target)
    if response.status in (400, 405, 501):
        response = carrier.request("GET", target)
    length = ""
    kind = ""
    for name, value in response.headers.items():
        lowered = str(name).lower()
        if lowered == "content-length" and str(value or "").isdigit():
            length = str(value)
        if lowered == "content-type":
            kind = " ".join(str(value or "").split())
    if response.error == "policy_refused":
        return {
            "checked": True,
            "reachable": False,
            "status": 0,
            "url": http.redact_url(target),
            "detail": (
                f"{response.detail} — LexBrief fetches only hosts on its publish allow-list. Point "
                f"{credentials.PUBLIC_BASE_ENV} at the deployed site's own address."
            ),
        }
    if not response.ok:
        return {
            "checked": True,
            "reachable": False,
            "status": int(response.status or 0),
            "url": http.redact_url(target),
            "detail": http.redact(
                response.detail or f"the site answered {response.status}", secrets=secrets
            ),
        }
    return {
        "checked": True,
        "reachable": True,
        "status": int(response.status or 0),
        "url": http.redact_url(target),
        "content_type": kind,
        "bytes": int(length) if length else 0,
        "seconds": round(float(response.seconds), 3),
        "detail": f"the deployed site answers {response.status} for the card"
        + (f" as {kind}" if kind else ""),
    }


def _no_measurement(
    detail: str,
    *,
    checked: bool = False,
    reported: str = NOT_EXPOSED,
    status: int = 0,
) -> dict[str, Any]:
    """The allowance shape when there is no number: every key present, none invented."""
    return {
        "checked": checked,
        "status": status,
        "used": "",
        "total": "",
        "window_seconds": "",
        "spent": False,
        "reported": reported,
        "detail": detail,
    }


def quota(
    conn: sqlite3.Connection | None = None,
    *,
    settings: Settings | None = None,
    environ: Mapping[str, str] | None = None,
    transport: http.Transport | None = None,
    item_id: str = "",
) -> dict[str, Any]:
    """Instagram's own count of what this account may still publish.

    The numbers are the response's: ``data[0].quota_usage`` measured against the ``quota_total`` and
    ``quota_duration`` in the same answer's ``config``. None of them are filled in from the
    documented 100-per-24-hours figure, which belongs in the catalogue with its source and not in a
    row that reads like a measurement. An account that does not answer is reported as such, and —
    importantly — does not stop a publish, because refusing to act on an unread number would be
    inventing a limit.
    """
    env = dict(environ or {})
    wanted = account_id(env)
    token = access_token(settings, env)
    if not wanted or not token:
        return _no_measurement(
            f"nothing was asked: {credentials.IG_USER_ENV} and {credentials.IG_TOKEN_ENV} both "
            "have to be set for the limit endpoint"
        )
    try:
        root = graph_root(env)
    except store.DistributionError as exc:
        return _no_measurement(str(exc))
    carrier = transport or http.Transport(
        provider_id=PROVIDER_ID,
        capability="publish",
        conn=conn,
        item_id=item_id,
        secrets=credentials.secret_values(settings=settings, environ=env),
    )
    query = urllib.parse.urlencode(
        {"fields": LIMIT_FIELDS, "access_token": token}
    )
    response = carrier.request("GET", f"{limit_endpoint(root, wanted)}?{query}")
    headers = http._quota_reported(response)
    if not response.ok:
        return _no_measurement(
            response.detail or f"the API answered {response.status}",
            checked=True,
            reported=headers if headers != NOT_EXPOSED else NOT_EXPOSED,
            status=int(response.status or 0),
        )
    payload = response.json()
    entries = list(dict(payload or {}).get("data") or []) if isinstance(payload, Mapping) else []
    first = dict(entries[0]) if entries and isinstance(entries[0], Mapping) else {}
    config = dict(first.get("config") or {}) if isinstance(first, Mapping) else {}
    usage = first.get("quota_usage")
    total = config.get("quota_total")
    duration = config.get("quota_duration")
    parts = [f"quota_usage={usage}"] if usage is not None else []
    if total is not None:
        parts.append(f"of {total}")
    if duration is not None:
        parts.append(f"per {duration}s")
    reported = " ".join(str(p) for p in parts) if parts else headers
    spent = (
        isinstance(usage, (int, float))
        and isinstance(total, (int, float))
        and total >= 0
        and float(usage) >= float(total)
    )
    return {
        "checked": True,
        "status": 200,
        "used": usage if usage is not None else "",
        "total": total if total is not None else "",
        "window_seconds": duration if duration is not None else "",
        "spent": bool(spent),
        "reported": reported or NOT_EXPOSED,
        "detail": (
            f"the API says {reported}"
            if parts
            else "the API answered the limit endpoint without a usage figure, so no number is claimed"
        ),
    }


# ------------------------------------------------------------------------------- the publish

def publish(
    conn: sqlite3.Connection,
    settings: Settings,
    *,
    brief_id: str,
    caption: str = "",
    urls: Sequence[str] = (),
    pack: str = "",
    actor: str = "cli",
    environ: Mapping[str, str] | None = None,
    transport: http.Transport | None = None,
    timeout: float = http.DEFAULT_TIMEOUT_SECONDS,
    at: str = "",
    automatic: bool = False,
    clock: Callable[[], float] = time.time,
) -> PublishResult:
    """Create the container, publish it, read it back — and record whichever answer arrived.

    The ladder is the one every channel here uses: the owner's controls, then the configuration, then
    the payload, then the platform. Two extra rungs belong to this channel specifically: the
    catalogue's own ``manual`` declaration, which stops an unattended run while an owner's press
    still goes through, and the reachability probe, because Instagram fetches the picture itself and
    a container built on a 404 publishes an error rather than a card.
    """
    stamp = at or utc_now()
    env = dict(environ or {})
    secrets = credentials.secret_values(settings=settings, environ=env)
    piece = pieces.load(conn, brief_id)
    attempts: list[str] = []

    def settle(*, state: str, ok: bool = False, **kwargs: Any) -> PublishResult:
        for key in ("detail", "error"):
            if kwargs.get(key):
                kwargs[key] = http.redact(kwargs[key], secrets=secrets)
        if kwargs.get("checks"):
            kwargs["checks"] = [
                {**check, "detail": http.redact(check.get("detail"), secrets=secrets)}
                if isinstance(check, Mapping)
                else check
                for check in kwargs["checks"]
            ]
        result = PublishResult(state=state, ok=ok, attempts=attempts, **kwargs)
        images = list(result.images)
        checks = list(result.checks or [])
        store.record(
            conn,
            platform=PLATFORM,
            brief_id=piece.brief_id,
            event_id=piece.event_id,
            item_id=piece.item_id,
            provider_id=PROVIDER_ID,
            state=state,
            # ``None`` keeps the platform's earlier answer standing: a failed retry does not mean the
            # post came down, and an empty permalink is not evidence about the internet.
            url=result.url or None,
            external_id=result.media_id or None,
            package_path=str(Path(settings.social_root) / "instagram"),
            published_at=stamp if ok else "",
            verified=result.verified if ok else None,
            verify_detail=str(checks[-1].get("detail") or "") if checks else None,
            error=(result.error or None) if not ok else "",
            automatic=automatic,
            attempt=False,
            detail={
                "endpoint": http.redact_url(result.endpoint),
                "media_type": result.media_type,
                "images": images,
                "image_checks": checks,
                "pack": result.pack_id,
                "caption": result.caption,
                "caption_source": result.caption_source,
                "container_id": result.container_id,
                "media_id": result.media_id,
                "permalink": result.permalink,
                "status": result.status,
                "seconds": result.seconds,
                "checks": checks,
                "quota": result.quota_reported,
                "actor": actor,
            },
            at=stamp,
        )
        return result

    def carrier_for() -> http.Transport:
        return http.Transport(
            provider_id=PROVIDER_ID,
            capability="publish",
            conn=conn,
            item_id=piece.item_id,
            secrets=secrets,
            timeout=timeout,
        )

    # 1. The owner's controls, before anything else can matter.
    gate = controls.check(conn, PLATFORM)
    attempts.append("controls")
    if not gate["allowed"]:
        return settle(state="held", detail=controls.PAUSE_MESSAGE, error=f"held: {gate['why']}")

    # 2. Account, token, origin.
    readiness = credentials.check(PLATFORM, settings=settings, environ=env)
    attempts.append("credentials")
    if not readiness.ready:
        return settle(
            state="deferred",
            detail=" ".join(readiness.setup_steps) or readiness.summary,
            error=readiness.summary,
        )
    if automatic and not gate["automatic"]:
        return settle(
            state="deferred",
            detail=(
                "instagram is configured but not opted in to automatic publishing. Turn it on with:"
                " scripts\\distribute.cmd auto --platform instagram --on --i-understand --reason \"...\""
            ),
            error="automatic publishing is not opted in for instagram",
        )
    # 3. The catalogue's own declaration. An unattended run has to honour it even when the owner has
    #    opted the channel in, because the declaration is the statement that the route cannot be
    #    trusted to act alone; ``ship.py`` only calls with ``automatic=True`` from a schedule.
    if automatic and not automation_allowed():
        return settle(
            state="deferred",
            detail=(
                "the catalogue declares instagram-graph manual: content publishing needs Advanced "
                "Access review on the app, so this channel publishes when a person presses it. "
                "Nothing was sent."
            ),
            error="instagram is a manual route and was asked to run unattended",
        )

    chosen = pack_for_brief(settings, piece.brief_id, pack=pack, environ=env)
    wanted = account_id(env)
    token = access_token(settings, env)
    try:
        root = graph_root(env)
    except store.DistributionError as exc:
        return settle(state="deferred", detail=str(exc), error=str(exc))

    # 4. The words. An empty caption is a real possibility — a pack whose caption was never written —
    #    and posting a picture with nothing under it is not what the owner asked for.
    words = caption_plan(settings, piece, chosen, caption=caption, environ=env)
    attempts.append("caption")
    if not words["text"]:
        return settle(
            state="deferred",
            pack_id=str(chosen.get("pack_id") or ""),
            detail=(
                "there is no caption for this brief in the pack, the override or the headline, so "
                "nothing was sent rather than making one up."
            ),
            error="no honest caption available",
        )

    # 5. The picture, and the proof that Instagram can reach it.
    media = image_plan(settings, piece, chosen, urls=urls, environ=env)
    attempts.append("payload")
    if not media["urls"]:
        return settle(
            state="deferred",
            pack_id=str(chosen.get("pack_id") or ""),
            caption=words["text"],
            caption_source=words["source"],
            detail=(
                f"no card to publish: {media['why']}. Build the ready pack from the panel, set "
                f"{IMAGE_URL_ENV} to a URL on the deployed site, or run "
                "scripts\\distribute.cmd push website so the card goes up with the site."
            ),
            error="no reachable image for this pack",
        )
    on_disk = [entry for entry in media["files"] if not entry["exists"]]
    if media["source"] == "pack" and on_disk:
        missing = ", ".join(str(entry["file"]) for entry in on_disk)
        return settle(
            state="deferred",
            images=media["urls"],
            pack_id=str(chosen.get("pack_id") or ""),
            caption=words["text"],
            caption_source=words["source"],
            detail=(
                f"{missing} is not in the export directory, so the website deploy has nothing to "
                f"carry: run scripts\\distribute.cmd package --brief {piece.brief_id} first."
            ),
            error="the card is not in the export",
        )

    main = transport or carrier_for()
    checks: list[dict[str, Any]] = []
    attempts.append("card fetch")
    for target in media["urls"]:
        answer = probe(
            target,
            transport=main,
            settings=settings,
            environ=env,
            item_id=piece.item_id,
        )
        checks.append(answer)
        if not answer.get("reachable"):
            return settle(
                state="deferred",
                images=media["urls"],
                pack_id=str(chosen.get("pack_id") or ""),
                caption=words["text"],
                caption_source=words["source"],
                endpoint=f"{root}/{wanted}",
                checks=checks,
                detail=(
                    f"Instagram is given a URL, not a file, and this one does not answer: "
                    f"{answer.get('detail') or 'no response'}. Deploy the site with "
                    "scripts\\distribute.cmd push website and try again — nothing was sent to Meta."
                ),
                error="the card is not reachable on the deployed site",
            )
        # A URL that answers 200 with an HTML page is not a picture, and Meta would create a container
        # that fails at publish time with a message about media type. Refusing here costs nothing and
        # says something the platform would not say clearly. Absence of the header is not a
        # disagreement — a static host that answers HEAD without a content-type still serves the file —
        # so this only fires on what the site actually claimed.
        kind = str(answer.get("content_type") or "")
        if kind and not kind.lower().startswith("image/"):
            return settle(
                state="deferred",
                images=media["urls"],
                pack_id=str(chosen.get("pack_id") or ""),
                caption=words["text"],
                caption_source=words["source"],
                endpoint=f"{root}/{wanted}",
                checks=checks,
                detail=(
                    f"the deployed site serves {http.redact_url(target)} as {kind}, which is not an "
                    "image, so it is not what should be handed to Instagram. This adapter publishes "
                    "image posts and carousels only — a video card would need the reels path, which "
                    "needs a publicly reachable video URL this install does not have. Check that "
                    "scripts\\distribute.cmd package wrote the card into the export before "
                    "scripts\\distribute.cmd push website ran."
                ),
                error="the deployed card is not an image",
            )

    # 6. From here the push has reached for the platform, so it counts as one attempt — and only one,
    #    however many calls the flow makes. Containers, publish and read-back are three requests
    #    carrying one decision.
    store.record(
        conn,
        platform=PLATFORM,
        brief_id=piece.brief_id,
        event_id=piece.event_id,
        item_id=piece.item_id,
        provider_id=PROVIDER_ID,
        state="uploading",
        package_path=str(Path(settings.social_root) / "instagram"),
        automatic=automatic,
        attempt=True,
        detail={
            "endpoint": http.redact_url(f"{root}/{wanted}"),
            "images": media["urls"],
            "media_type": "CAROUSEL" if len(media["urls"]) > 1 else "IMAGE",
            "pack": str(chosen.get("pack_id") or ""),
            "caption_characters": len(words["text"]),
            "actor": actor,
        },
        at=stamp,
    )
    started = clock()

    def send(endpoint: str, fields: Mapping[str, Any]) -> tuple[dict[str, Any], http.Response]:
        """One form-encoded Graph POST. The transport writes the outcome row; the token stays in
        the body, where it does not become part of a URL that a ledger line has to redact."""
        body = urllib.parse.urlencode(dict(fields, access_token=token)).encode("utf-8")
        response = main.request(
            "POST", endpoint, body=body, content_type="application/x-www-form-urlencoded"
        )
        payload = response.json()
        return (dict(payload) if isinstance(payload, Mapping) else {}), response

    # 6a. The allowance, asked before the container exists. Meta answers its own number here; a spent
    #     allowance defers the push rather than sending a request the platform would reject.
    attempts.append("limit")
    allowance = quota(conn, settings=settings, environ=env, transport=main, item_id=piece.item_id)
    quota_line = str(allowance.get("reported") or NOT_EXPOSED)
    if allowance.get("spent"):
        return settle(
            state="deferred",
            images=media["urls"],
            pack_id=str(chosen.get("pack_id") or ""),
            caption=words["text"],
            caption_source=words["source"],
            endpoint=f"{root}/{wanted}",
            checks=checks,
            seconds=round(clock() - started, 3),
            quota_reported=quota_line,
            detail=(
                f"{allowance['detail']}, so this account has no API publishes left in its current "
                "window. Nothing was sent to Meta; the card is in the ready-to-post package if the "
                "post is wanted today."
            ),
            error="the content publishing allowance is spent",
        )

    media_type = "CAROUSEL" if len(media["urls"]) > 1 else "IMAGE"
    container_id = ""
    attempts.append("container")
    if media_type == "CAROUSEL":
        # Children carry no caption: the parent's is the post's text, and Meta ignores it on a child.
        children: list[str] = []
        for target in media["urls"]:
            payload, response = send(
                media_endpoint(root, wanted), {"image_url": target, "is_carousel_item": "true"}
            )
            if not response.ok or not payload.get("id"):
                return settle(
                    state="failed",
                    images=media["urls"],
                    media_type="CAROUSEL",
                    pack_id=str(chosen.get("pack_id") or ""),
                    caption=words["text"],
                    caption_source=words["source"],
                    endpoint=media_endpoint(root, wanted),
                    status=int(response.status or 0),
                    checks=checks,
                    seconds=round(clock() - started, 3),
                    quota_reported=quota_line,
                    detail=(
                        f"a carousel child was refused: "
                        f"{response.detail or 'the API returned no container id'}"
                    ),
                    error="the carousel child container could not be created",
                )
            children.append(str(payload["id"]))
        payload, response = send(
            media_endpoint(root, wanted),
            {
                "media_type": "CAROUSEL",
                "children": ",".join(children),
                "caption": words["text"],
            },
        )
        container_id = str(payload.get("id") or "")
        if not response.ok or not container_id:
            return settle(
                state="failed",
                images=media["urls"],
                media_type="CAROUSEL",
                pack_id=str(chosen.get("pack_id") or ""),
                caption=words["text"],
                caption_source=words["source"],
                endpoint=media_endpoint(root, wanted),
                status=int(response.status or 0),
                checks=checks,
                seconds=round(clock() - started, 3),
                quota_reported=quota_line,
                detail=(
                    f"the carousel container was refused: "
                    f"{response.detail or 'the API returned no container id'}"
                ),
                error="the carousel container could not be created",
            )
    else:
        payload, response = send(
            media_endpoint(root, wanted),
            {"image_url": media["urls"][0], "caption": words["text"]},
        )
        container_id = str(payload.get("id") or "")
        if not response.ok or not container_id:
            return settle(
                state="failed",
                images=media["urls"],
                media_type="IMAGE",
                pack_id=str(chosen.get("pack_id") or ""),
                caption=words["text"],
                caption_source=words["source"],
                endpoint=media_endpoint(root, wanted),
                status=int(response.status or 0),
                checks=checks,
                seconds=round(clock() - started, 3),
                quota_reported=quota_line,
                detail=(
                    "the container was refused: "
                    f"{response.detail or 'the API returned no container id'}. Nothing was published."
                ),
                error="the media container could not be created",
            )

    # 6b. Publish. The container is only a draft until this second call names it.
    attempts.append("media_publish")
    payload, response = send(
        publish_endpoint(root, wanted), {"creation_id": container_id}
    )
    media_id = str(payload.get("id") or "")
    if not response.ok or not media_id:
        return settle(
            state="failed",
            container_id=container_id,
            images=media["urls"],
            media_type=media_type,
            pack_id=str(chosen.get("pack_id") or ""),
            caption=words["text"],
            caption_source=words["source"],
            endpoint=publish_endpoint(root, wanted),
            status=int(response.status or 0),
            checks=checks,
            seconds=round(clock() - started, 3),
            quota_reported=quota_line,
            detail=(
                f"a container was created ({container_id}) but publishing it was refused: "
                f"{response.detail or 'the API returned no media id'}. The card is not live."
            ),
            error="media_publish did not return a media id",
        )

    # 6c. Read it back, and take only the platform's own permalink as an address.
    attempts.append("read-back")
    check = verify_publish(
        conn,
        media_id,
        expect_caption=words["text"],
        transport=main,
        settings=settings,
        environ=env,
        item_id=piece.item_id,
    )
    all_checks = checks + [check]
    verified = bool(check.get("verified"))
    permalink = str(check.get("permalink") or "")
    # The last call that actually stated a number wins. An endpoint that had nothing to say
    # ("not exposed by provider") must not overwrite the limit endpoint's real reading, or the row
    # would report less than the platform told this build.
    stated = str(check.get("quota_reported") or "")
    common = {
        "media_id": media_id,
        "container_id": container_id,
        "images": media["urls"],
        "media_type": media_type,
        "pack_id": str(chosen.get("pack_id") or ""),
        "caption": words["text"],
        "caption_source": words["source"],
        "endpoint": publish_endpoint(root, wanted),
        "status": 200,
        "checks": all_checks,
        "seconds": round(clock() - started, 3),
        "quota_reported": stated if stated and stated != NOT_EXPOSED else quota_line,
    }
    if verified:
        return settle(
            state="published",
            ok=True,
            verified=True,
            url=permalink,
            permalink=permalink,
            detail=(
                f"published through the Graph API and read back: {check.get('detail')}"
                + (" (" + "; ".join(words["notes"]) + ")" if words["notes"] else "")
            ),
            **common,
        )
    return settle(
        state="published",
        ok=True,
        verified=False,
        url=permalink,
        permalink=permalink,
        detail=(
            "the platform published it — media id "
            f"{media_id} — but the read-back did not confirm it: "
            f"{check.get('detail') or 'no answer'}. Recorded as published, unverified."
            + (" (" + "; ".join(words["notes"]) + ")" if words["notes"] else "")
        ),
        error="" if check.get("checked") else "the read-back could not be made",
        **common,
    )


def verify_publish(
    conn: sqlite3.Connection | None,
    media_id: str,
    *,
    expect_caption: str = "",
    transport: http.Transport | None = None,
    settings: Settings | None = None,
    environ: Mapping[str, str] | None = None,
    item_id: str = "",
) -> dict[str, Any]:
    """Read the media object back from Graph, and treat only its answer as proof the post is live.

    ``instagram.com`` is not fetched: the share page is not on the publish allow-list, and an HTML
    page that happens to contain words is weaker evidence than the API that owns the record. What
    counts here is the object's own ``id`` plus a ``permalink`` — the address the platform gives for
    the post, which is the only URL this module stores.
    """
    wanted = str(media_id or "").strip()
    if not wanted:
        return {"checked": False, "verified": False, "detail": "no media id to read back"}
    env = dict(environ or {})
    token = access_token(settings, env)
    if not token:
        return {
            "checked": False,
            "verified": False,
            "detail": "no access token was given, so the read-back was never attempted",
        }
    try:
        root = graph_root(env)
    except store.DistributionError as exc:
        return {"checked": False, "verified": False, "detail": str(exc)}
    carrier = transport or http.Transport(
        provider_id=PROVIDER_ID,
        capability="publish",
        conn=conn,
        item_id=item_id,
        secrets=credentials.secret_values(settings=settings, environ=env),
    )
    query = urllib.parse.urlencode({"fields": MEDIA_FIELDS, "access_token": token})
    response = carrier.request("GET", f"{object_endpoint(root, wanted)}?{query}")
    headers = http._quota_reported(response)
    if not response.ok:
        return {
            "checked": True,
            "verified": False,
            "status": int(response.status or 0),
            "detail": response.detail or f"the API answered {response.status}",
            "quota_reported": headers,
        }
    payload = response.json()
    data = dict(payload) if isinstance(payload, Mapping) else {}
    returned = str(data.get("id") or "").strip()
    permalink = str(data.get("permalink") or "").strip()
    caption = str(data.get("caption") or "")
    echoes = bool(expect_caption) and bool(caption)
    same_words = " ".join(caption.split()).casefold() == " ".join(
        str(expect_caption).split()
    ).casefold()
    detail: str
    verified = False
    if returned and returned != wanted:
        detail = (
            f"the API returned a record for {returned!r} rather than the {wanted!r} it was asked "
            "for, so nothing is claimed as verified"
        )
    elif not permalink:
        detail = (
            "the API returned the media object without a permalink, so the post has an id but no "
            "address — nothing is claimed as verified"
        )
    elif echoes and not same_words:
        detail = (
            "the API returned a permalink, but the caption on the record is not the words this "
            "build sent, so it is not claimed as verified"
        )
    else:
        verified = True
        detail = "the media object is readable and carries a permalink" + (
            ", caption matches" if echoes and same_words else ""
        ) + (
            "" if echoes else " (the API echoed no caption, so the words were not compared)"
        )
    return {
        "checked": True,
        "verified": verified,
        "status": 200,
        "media_id": returned or wanted,
        "permalink": permalink,
        "media_type": str(data.get("media_type") or ""),
        "timestamp": str(data.get("timestamp") or ""),
        "detail": detail,
        "quota_reported": headers,
    }


# ------------------------------------------------------------------------------- reporting

def plan(
    settings: Settings,
    *,
    brief_id: str = "",
    pack: str = "",
    environ: Mapping[str, str] | None = None,
    conn: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    """What would be sent, and what stops it — no writes, no sockets, no token.

    The account's id is printed because it is not a secret (it is the public profile's own number,
    and the owner had to read it out of the API to configure the channel). The token is reported as
    set or not set, like every other credential in this package.
    """
    env = dict(environ or {})
    readiness = credentials.check(PLATFORM, settings=settings, environ=env)
    media: dict[str, Any] = {
        "source": "",
        "urls": [],
        "files": [],
        "why": (
            "no brief was named"
            if not brief_id
            else "no database was given, so the brief's own pack was not read"
        ),
    }
    words: dict[str, Any] = {"text": "", "source": "", "characters": 0, "notes": []}
    chosen: dict[str, Any] = {}
    preview: dict[str, Any] = {
        "available": False, "why": "no database was given, so the brief's own words were not read"
    }
    if conn is not None and brief_id:
        try:
            piece = pieces.load(conn, brief_id)
        except store.DistributionError as exc:
            preview = {"available": False, "why": str(exc)}
        else:
            chosen = pack_for_brief(settings, piece.brief_id, pack=pack, environ=env)
            media = image_plan(settings, piece, chosen, environ=env)
            words = caption_plan(settings, piece, chosen, environ=env)
            preview = {
                "available": True,
                "brief_id": piece.brief_id,
                "headline": piece.title,
                "pack": str(chosen.get("pack_id") or ""),
                "caption_notes": words["notes"],
            }
    try:
        root = graph_root(env)
    except store.DistributionError as exc:
        root = f"<refused: {exc}>"
    return {
        "platform": PLATFORM,
        "provider_id": PROVIDER_ID,
        "brief_id": brief_id,
        "ready": readiness.ready,
        "summary": readiness.summary,
        "setup_steps": readiness.setup_steps,
        "depends_on": readiness.depends_on or "website",
        "automatic": automation_allowed(),
        "manual_only": spec_for(PROVIDER_ID).manual_only,
        "endpoint": root,
        "account": {
            "user_id": account_id(env),
            "token": "set in the environment"
            if str(env.get(credentials.IG_TOKEN_ENV) or "").strip()
            else "not set",
        },
        "media": media,
        "caption": words["text"],
        "caption_source": words["source"],
        "caption_characters": words["characters"],
        "media_type": "CAROUSEL" if len(media.get("urls") or []) > 1 else "IMAGE",
        "brief": preview,
        "quota_documented": spec_for(PROVIDER_ID).quota_documented,
        "cost_inr": 0.0,
    }


def render_markdown(result: PublishResult | Mapping[str, Any]) -> list[str]:
    """One publish, described in the words the ledger stores.

    Takes a fresh :class:`PublishResult` or a hydrated ``publications`` row, because the panel renders
    the push it just made and ``scripts\\distribute.cmd log`` renders the same facts hours later out of
    the database.
    """
    data = result.as_dict() if isinstance(result, PublishResult) else dict(result or {})
    stored = data.get("detail") if isinstance(data.get("detail"), Mapping) else {}

    def pick(key: str, default: Any = None) -> Any:
        value = data.get(key, default)
        return stored.get(key, default) if value in (None, "", default) else value

    state = str(pick("state") or "")
    verified = bool(pick("verified_flag") or pick("verified"))
    out = state in store.OUT_STATES
    images = [str(u) for u in (pick("images", []) or [])]
    lines = [
        f"**instagram** — {state}"
        + (", verified" if out and verified else ", not verified" if out else ""),
        f"- {pick('media_type') or 'IMAGE'} · {len(images)} image(s) · "
        f"{pick('seconds', 0)}s · {pick('status', 0) or '—'}",
    ]
    if pick("pack"):
        lines.append(f"- pack: `{pick('pack')}`")
    if pick("media_id") or pick("external_id"):
        lines.append(f"- media id: {pick('media_id') or pick('external_id')}")
    if pick("container_id"):
        lines.append(f"- container: {pick('container_id')}")
    if pick("url") or pick("permalink"):
        lines.append(f"- permalink: {pick('url') or pick('permalink')}")
    if pick("caption"):
        words = " ".join(str(pick("caption")).split())
        shown = words[:120] + ("…" if len(words) > 120 else "")
        lines.append(f"- caption ({pick('caption_source') or 'unknown'}): {shown}")
    for check in pick("image_checks", []) or pick("checks", []) or []:
        if isinstance(check, Mapping) and check.get("detail"):
            kind = "card fetch" if check.get("reachable") is not None else "read-back"
            lines.append(f"- {kind}: {check['detail']}")
    if pick("verify_detail"):
        lines.append(f"- last check: {pick('verify_detail')}")
    prose = data.get("detail") if isinstance(data.get("detail"), str) else ""
    if prose:
        lines.append(f"- {prose}")
    if pick("error"):
        lines.append(f"- {pick('error')}")
    quota_line = pick("quota") or pick("quota_reported") or ""
    if quota_line and quota_line != NOT_EXPOSED:
        lines.append(f"- allowance as the platform reported it: {quota_line}")
    if state in store.STATE_MEANING and state != "published":
        lines.append(f"- meaning: {store.STATE_MEANING[state]}")
    lines.append(f"- attempts: {pick('attempts', 0)} · last: {pick('last_attempt_at') or '—'}")
    lines.append("- cost: 0.00 INR")
    return lines


def setup_steps(values: Mapping[str, Any] | None = None) -> list[str]:
    """What the owner does next, derived from the same readiness the adapters enforce.

    Ordered the way the channel actually gets built: an account and an app first, then a site that
    serves the card, then the press. Skipping to the last step is the mistake this list exists to
    prevent — a token and an account id produce a confusing 400 when the image URL is still a local
    file.
    """
    data = dict(values or {})
    steps = list(data.get("setup_steps") or [])
    if steps:
        return steps
    if data.get("ready"):
        if not data.get("automatic"):
            steps.append(
                "The channel is configured and declared manual, which is correct: publish it with "
                "scripts\\distribute.cmd push instagram --brief <id> when you want the post live."
            )
        steps.append(
            "Confirm the card is on the deployed site first — scripts\\distribute.cmd push website "
            "— because Instagram fetches the image URL itself and will not read it off this laptop."
        )
        return steps
    steps.append(
        f"Convert the account to Professional or Business, get Advanced Access approved on your own "
        f"Meta app with instagram_content_publish, then set {credentials.IG_USER_ENV} to the account "
        f"id and {credentials.IG_TOKEN_ENV} to a long-lived token."
    )
    steps.append(
        f"Set {credentials.PUBLIC_BASE_ENV} to the deployed site's origin and deploy the card with "
        "scripts\\distribute.cmd push website — Content Publishing takes a URL, never bytes."
    )
    return steps
