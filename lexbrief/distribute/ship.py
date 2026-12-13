"""Ship: take one brief as far as this machine is allowed to take it, and say what it refused.

Phase 6's adapters each walk their own ladder — the owner's controls, then the configuration, then the
payload, then the platform — and each writes its own ``publications`` row. That is enough to run one
channel and not enough for the owner who approved a brief this morning and wants one answer to "what is
out now, what is waiting on a credential, and what only I can do?". This module is that answer, in the
order the channels genuinely depend on each other.

Four rules, and each one exists because the alternative is a report that reads well and is wrong:

* **Ordered by dependency, not by enthusiasm.** The website deploy goes first because it is the only
  thing that puts bytes where a remote service can reach them: the Instagram API is handed a URL and
  never a file (:func:`lexbrief.distribute.instagram.publish` refuses a card it cannot fetch), and
  ``feed.xml`` is a file inside the same export tree, so RSS has no send of its own to make. YouTube
  does not wait on the site. LinkedIn never waits on anyone because it never sends anything —
  ``providers/catalogue.py`` declares ``automation=none`` — so shipping it means a deck a person can
  verify and upload.
* **The gate belongs to the adapters.** :func:`decide` walks the same rungs read-only so a report can say
  what *would* happen, but :func:`ship` still calls the adapter instead of acting on its own prediction,
  because the row written at the moment of use is the fact and this preview is an opinion about it. When
  they disagree, the report says so rather than quietly quoting the prediction.
* **A refusal is not a skip.** A channel the master pause stops reaches its adapter and records ``held``;
  a channel with no credentials reaches its adapter and records ``deferred``. Only a channel this module
  can prove is unusable from the disk is skipped without being asked — starting a deploy or spending one
  of Meta's calls on a package this build has already measured as incomplete buys a confusing row for a
  fact that was already on the filesystem.
* **One channel's bad news does not stop the others**, except where the dependency is real. A failed
  website push makes the Instagram push pointless rather than merely late, so instagram is skipped with
  the reason; a missing YouTube consent changes nothing about the LinkedIn deck.

Nothing is automatic by default, and this module is the place that rule is enforced rather than merely
described: :func:`ship` takes ``automatic=False`` unless a caller says a schedule is asking, and even
then a channel needs the owner's opt-in *and* a catalogue declaration that the route can be trusted to
act alone. :func:`after_approval` — the hook in :func:`lexbrief.publishing.approve_brief` — does the
local half only: it cannot turn a published brief into a failed publish, and drawing a carousel deck is
up to eight Chromium launches on an 8 GB machine, which is not something to add silently to the path an
owner is standing on.
"""

from __future__ import annotations

import re
import sqlite3
from typing import Any, Callable, Mapping, Sequence

from lexbrief.config import Settings
from lexbrief.deploy import exports_directory
from lexbrief.distribute import (
    carousel,
    controls,
    credentials,
    http,
    instagram,
    packages,
    pieces,
    store,
    website,
    youtube,
)
from lexbrief.distribute.store import DistributionError, require_platform
from lexbrief.storage.repo import utc_now

#: The order :func:`ship` works in. Not a preference: see the module docstring's first rule.
ORDER: tuple[str, ...] = ("website", "instagram", "youtube", "linkedin", "rss")

#: What shipping means for each channel. ``push`` sends bytes, ``package`` writes files and sends
#: nothing, ``measure`` records what a push that already happened put on disk.
ACTION: dict[str, str] = {
    "website": "push",
    "instagram": "push",
    "youtube": "push",
    "linkedin": "package",
    "rss": "measure",
}

#: The function that reaches each platform, named in the form an error message prints. Channels
#: absent here have no send: linkedin's deliverable is a file and rss is a byte inside the
#: website deploy's payload, so pretending otherwise would be a second, unhonest deploy.
PUSH: dict[str, str] = {
    "website": "lexbrief.distribute.website.push",
    "instagram": "lexbrief.distribute.instagram.publish",
    "youtube": "lexbrief.distribute.youtube.upload",
}

#: "May this route ever run without a person?" asked from the module that owns the route, because
#: the declaration lives in the catalogue and a copy of it here would be a second opinion. A channel
#: missing from this map cannot be automatic, which is the safe reading of "we have no adapter".
_AUTOMATION: dict[str, Callable[[], bool]] = {
    "website": website.automation_allowed,
    "instagram": instagram.automation_allowed,
    "youtube": youtube.automation_allowed,
}

#: The per-channel renderers, so a ship report describes a push in the same words the adapter's own
#: ``status`` output uses. ``packages`` covers the two channels whose artifact is a folder.
_RENDERER: dict[str, Callable[[Any], list[str]]] = {
    "website": website.render_markdown,
    "instagram": instagram.render_markdown,
    "youtube": youtube.render_markdown,
    "linkedin": packages.render_markdown,
    "rss": packages.render_markdown,
}


#: The exceptions a channel is allowed to answer with. Anything else propagates out of
#: :func:`ship`, because an unexpected type means a bug in this build and a bug filed under
#: "instagram deferred" is how an owner comes to trust a row that never happened.
REFUSALS: tuple[type[BaseException], ...] = (
    DistributionError,
    carousel.CarouselError,
    http.TransportError,
    OSError,
    sqlite3.Error,
)


def action_for(platform: str) -> str:
    """``push`` / ``package`` / ``measure`` for one channel."""
    return ACTION[require_platform(platform)]


def pushable(platform: str) -> bool:
    return action_for(platform) == "push"


def automation_allowed(platform: str) -> bool:
    """Whether the catalogue still declares this route trustworthy enough to act alone."""
    probe = _AUTOMATION.get(require_platform(platform))
    if probe is None:
        return False
    try:
        return bool(probe())
    except LookupError:
        # A provider id that is no longer in the catalogue is not "automatic"; it is unknown.
        return False


# ---------------------------------------------------------------------------- the preview ladder


def decide(
    conn: sqlite3.Connection | None,
    settings: Settings,
    *,
    platform: str,
    brief_id: str,
    automatic: bool = False,
    environ: Mapping[str, str] | None = None,
    piece: pieces.Piece | None = None,
    package: Mapping[str, Any] | None = None,
    done: Sequence[str] = (),
    asked: Sequence[str] = (),
    force: bool = False,
) -> dict[str, Any]:
    """One channel, rung by rung, without writing or sending anything.

    Two decisions come out of it, and keeping them apart is the whole design:

    * ``local`` — what happens to the *files*: ``build`` (this module can make what is missing),
      ``measure`` (record what the disk already holds) or ``none``. The master pause never stops this,
      because a paused install still wants its packages ready for the moment it resumes.
    * ``send`` — whether the channel is *reached*: ``reach``, ``skip`` or ``none`` for a channel that
      has no send at all. ``reaches`` is the same fact as a boolean, and ``refusal`` is the state this
      module expects the adapter to record when the run is stopped short of the platform — ``held`` for
      the pause, ``deferred`` for a control or a credential.

    A paused channel is still reached, because the ``held`` row is the ledger telling the truth about
    tonight; a channel with no export file is not, because that answer is already on the disk and
    asking the platform for it costs a deploy or one of Meta's calls.

    ``done`` and ``asked`` describe this :func:`ship` call: which channels have already gone out, and
    which were part of the run at all. That is what lets instagram follow a website push inside one
    command without waiting for a row that has not been written yet, and what keeps a lone
    ``push --platform instagram`` from refusing a card the owner deployed by hand — with no row and no
    parent in the run the dependency reads ``unknown``, and the adapter's own reachability probe
    decides.
    """
    name = require_platform(platform)
    wanted = str(brief_id or "").strip()
    if not wanted:
        raise DistributionError("shipping needs the brief it belongs to", kind="missing_brief")
    is_push = pushable(name)
    measured = dict(
        package
        if package is not None
        else packages.contents(
            settings, name, brief_id=wanted, piece=piece, conn=conn, environ=environ
        )
    )
    row = store.get(conn, name, wanted) if conn is not None else None
    row_state = str((row or {}).get("state") or "")
    gate = (
        controls.check(conn, name)
        if conn is not None
        else {"allowed": True, "kind": "clear", "why": "", "automatic": False}
    )
    readiness = credentials.check(name, settings=settings, environ=environ)
    parent = str(credentials.DEPENDS_ON.get(name) or "")
    dependency = (
        _parent_state(conn, parent, wanted, done=done, asked=asked) if parent else "met"
    )

    answer: dict[str, Any] = {
        "platform": name,
        "action": ACTION[name],
        "step": "measure",
        "kind": "clear",
        "refusal": "",
        "why": "",
        "local": "measure",
        "send": "none" if not is_push else "skip",
        "reaches": False,
        "brief_id": wanted,
        "automatic_asked": bool(automatic),
        "opted_in": bool(gate.get("automatic")),
        "route_is_automatic": automation_allowed(name),
        "paused": bool(gate.get("kind") == "paused"),
        "pause_why": str(gate.get("why") or ""),
        "ready": bool(readiness.ready),
        "route_summary": readiness.summary,
        "setup_steps": list(readiness.setup_steps),
        "depends_on": parent,
        "dependency": dependency,
        "package_complete": bool(measured.get("complete")),
        "missing": list(measured.get("missing") or []),
        "buildable": bool(measured.get("buildable")),
        "builder": str(measured.get("builder") or ""),
        "kind_of_package": str(measured.get("kind") or ""),
        "directory": str(measured.get("directory") or ""),
        "row_state": row_state,
        "row_url": str((row or {}).get("url") or ""),
        "already_out": row_state in store.OUT_STATES,
        "cost_inr": 0.0,
    }

    # ---- the local half: files, which the master pause does not stop (packages.py's third rule)
    if not answer["package_complete"]:
        answer["local"] = "build" if measured.get("buildable") else "measure"
    elif force and name in packages.BUILDERS:
        answer["local"] = "build"
    else:
        answer["local"] = "none" if is_push else "measure"

    # ---- the send half, rung by rung, in the order the adapters themselves check
    if not is_push:
        answer["kind"] = "ready" if answer["package_complete"] else "incomplete"
        answer["why"] = (
            f"{name} is shipped as files, not as a request"
            + (
                "; the owner posts from the folder, and this build records it when they say so"
                f" (scripts\\distribute.cmd mark-posted --platform {name} --brief {wanted})"
                if answer["package_complete"]
                else f" — missing {', '.join(measured.get('missing') or ['the package'])}"
            )
        )
        return _finish(answer)

    if answer["already_out"] and not force:
        answer["kind"] = "already_out"
        answer["why"] = (
            f"{name} is already recorded as {row_state} for this brief"
            + (f" at {answer['row_url']}" if answer["row_url"] else "")
            + "; pass force=True (--force) to send it again. Nothing was reached."
        )
        return _finish(answer)

    if not gate.get("allowed"):
        answer["send"] = "reach"
        answer["kind"] = "paused"
        answer["refusal"] = "held"
        answer["why"] = str(gate.get("why") or controls.PAUSE_MESSAGE)
        return _finish(answer)

    if automatic and not answer["opted_in"]:
        answer["send"] = "reach"
        answer["kind"] = "not_opted_in"
        answer["refusal"] = "deferred"
        answer["why"] = (
            f"{name} is configured but no schedule may press it. Opt it in with:"
            f" scripts\\distribute.cmd auto --platform {name} --on --i-understand"
            ' --reason "..."'
        )
        return _finish(answer)

    if automatic and not answer["route_is_automatic"]:
        answer["send"] = "reach"
        answer["kind"] = "manual_route"
        answer["refusal"] = "deferred"
        answer["why"] = (
            f"the catalogue declares {name} a manual route, so a schedule does not act on it;"
            f" an owner's press still does — scripts\\distribute.cmd push {name}"
            f" --brief {wanted}"
        )
        return _finish(answer)

    if not answer["ready"]:
        answer["send"] = "reach"
        answer["kind"] = "needs_setup"
        answer["refusal"] = "deferred"
        answer["why"] = " ".join(readiness.setup_steps) or readiness.summary
        return _finish(answer)

    # The payload rung. Where the package is incomplete this module can say so from the disk, so a
    # deploy or a Meta call would buy a row that repeats a fact already in front of it.
    if not answer["package_complete"] and not measured.get("buildable"):
        answer["kind"] = "no_package"
        answer["why"] = (
            f"{name} has nothing to send: "
            + ", ".join(measured.get("missing") or ["the package is not built"])
            + f" — it is made by {measured.get('builder') or 'another module'}"
        )
        return _finish(answer)

    if dependency == "unmet":
        answer["kind"] = "waiting_on_dependency"
        answer["why"] = (
            f"{name} goes out through {parent}'s upload, and {parent} did not carry this brief in"
            f" this run — ship {parent} first (scripts\\distribute.cmd push {parent}"
            f" --brief {wanted}), then {name}."
        )
        return _finish(answer)

    answer["send"] = "reach"
    answer["kind"] = "incomplete" if not answer["package_complete"] else "clear"
    answer["why"] = "" if answer["kind"] == "clear" else (
        f"{name}'s package needs " + ", ".join(measured.get("missing") or ["its files"])
        + " built first"
    )
    if dependency == "unknown":
        answer["notes"] = (
            f"{parent} has no published row here, so the channel itself decides: "
            "Instagram is handed a URL and will be refused unless the card is really up."
        )
    return _finish(answer)


def _finish(answer: dict[str, Any]) -> dict[str, Any]:
    """Set the one word a report leads with, from the two decisions that were actually made."""
    if answer["local"] == "build":
        answer["step"] = "package"
    elif answer["local"] == "measure":
        answer["step"] = "measure"
    else:
        answer["step"] = "push" if answer["send"] == "reach" else "skip"
    answer["reaches"] = answer["send"] == "reach"
    return answer


def _parent_state(
    conn: sqlite3.Connection | None,
    parent: str,
    brief_id: str,
    *,
    done: Sequence[str] = (),
    asked: Sequence[str] = (),
) -> str:
    """``met`` / ``unmet`` / ``unknown`` for the channel another one rides along on.

    "Met" is :data:`lexbrief.distribute.store.OUT_STATES`, which includes the owner's own word: a site
    they deployed by hand is a site where the card really is, and refusing to post on the strength of a
    missing row would be this build believing its ledger over its owner.

    ``unknown`` is the case that matters and is deliberately not a refusal. When the parent was not part
    of this run and has no row, this module does not know whether the file is public — but the channel
    does: :func:`lexbrief.distribute.instagram.publish` fetches the card's URL before it builds a
    container, and that answer beats any guess made from a laptop.
    """
    if not parent:
        return "met"
    if parent in {str(entry) for entry in done}:
        return "met"
    row = store.get(conn, parent, brief_id) if conn is not None else None
    if row is not None and str(row.get("state") or "") in store.OUT_STATES:
        return "met"
    if parent in {str(entry) for entry in asked}:
        return "unmet"
    return "unknown"


def channels(
    conn: sqlite3.Connection,
    settings: Settings,
    *,
    brief_id: str,
    automatic: bool = False,
    environ: Mapping[str, str] | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """The whole plan for one brief, in ship order, read-only. This is what ``plan`` prints.

    Deliberately tolerant of a brief that cannot ship: an owner asking "what would happen" wants the
    five rows and their reasons, not an exception about review status. The refusal to say so is
    reported as :attr:`pieces.Piece.shipable` instead.
    """
    wanted = str(brief_id or "").strip()
    if not wanted:
        raise DistributionError("a shipping plan needs the brief it belongs to", kind="missing_brief")
    piece = pieces.load(conn, wanted, require_shippable=False)
    env = dict(environ) if environ is not None else None
    rows = []
    for name in ORDER:
        measured = packages.contents(
            settings, name, brief_id=wanted, piece=piece, conn=conn, environ=env
        )
        rows.append(
            decide(
                conn,
                settings,
                platform=name,
                brief_id=wanted,
                automatic=automatic,
                environ=env,
                piece=piece,
                package=measured,
                asked=ORDER,
                force=force,
            )
        )
    shipable = bool(piece is not None and piece.shipable)
    return {
        "brief_id": wanted,
        "headline": piece.title if piece is not None else "",
        "shipable": shipable,
        "why_not": (
            ""
            if shipable
            else "this brief is not approved and published, so shipping it would send a piece the"
                 " owner has not said yes to"
        ),
        "automatic": bool(automatic),
        "paused": bool(controls.state(conn)["paused"]) if conn is not None else False,
        "plan": rows,
        "would_build": [row["platform"] for row in rows if row["local"] == "build"],
        "would_measure": [row["platform"] for row in rows if row["local"] == "measure"],
        # "reach", not "send": this is the list of channels whose adapter gets called, and an adapter
        # that is called is an adapter that may still say no. A plan that promised a send would be the
        # one thing an owner could quote back at this build when the platform had not heard of them.
        "would_reach": [row["platform"] for row in rows if row["send"] == "reach" and shipable],
        "would_not_reach": [
            f"{row['platform']}: {row['why'] or row['kind']}"
            for row in rows
            if row["action"] == "push" and row["send"] != "reach"
        ],
        "cost_inr": 0.0,
    }


# -------------------------------------------------------------------------------- the ship itself


def ship(
    conn: sqlite3.Connection,
    settings: Settings,
    *,
    brief_id: str,
    platforms: Sequence[str] = (),
    actor: str = "cli",
    automatic: bool = False,
    environ: Mapping[str, str] | None = None,
    url: str = "",
    pack: str = "",
    video: str = "",
    force: bool = False,
    deck: bool = True,
    runner: Any = None,
    transport: http.Transport | None = None,
    sender: Any = None,
    token_provider: Any = None,
    render_svg: Callable[..., Any] | None = None,
    at: str = "",
) -> dict[str, Any]:
    """Work down :data:`ORDER` for one brief and return what each channel did.

    Every channel is attempted, and every attempt is described by the module that owns it: this
    function packages, then calls :func:`lexbrief.distribute.website.push` /
    :func:`lexbrief.distribute.instagram.publish` / :func:`lexbrief.distribute.youtube.upload`, which
    consult the master pause, the opt-in and the platform in their own order and write their own rows.
    A channel is only passed over when the disk already proves the answer (:func:`decide`), and the
    reason is part of the report rather than an absence in it.

    ``automatic`` says a schedule is asking, and changes which channels may be reached — never whether
    the owner's controls are honoured. ``deck=False`` skips drawing the LinkedIn carousel, which is the
    expensive local step; :func:`ensure_packages` is what ``package`` calls with it on.

    A known refusal (no credentials, no pack, the pause, a platform's own "no") is recorded per channel
    and the run continues. Anything outside that set propagates: it means this build has a bug, and a
    bug quietly filed under "instagram deferred" is how an owner ends up believing a post went out.
    """
    wanted = str(brief_id or "").strip()
    piece = pieces.load(conn, wanted)
    chosen = {require_platform(name) for name in (tuple(platforms) or ORDER)}
    ordered = [name for name in ORDER if name in chosen]
    env = dict(environ) if environ is not None else None
    stamp = at or ""

    results: list[dict[str, Any]] = []
    sent: list[str] = []
    for name in ordered:
        measured = packages.contents(
            settings, name, brief_id=piece.brief_id, piece=piece, conn=conn, environ=env
        )
        decision = decide(
            conn,
            settings,
            platform=name,
            brief_id=piece.brief_id,
            automatic=automatic,
            environ=env,
            piece=piece,
            package=measured,
            done=sent,
            asked=ordered,
            force=force,
        )
        results.append(
            _step(
                conn,
                settings,
                decision,
                piece=piece,
                measured=measured,
                actor=actor,
                automatic=automatic,
                environ=env,
                url=url,
                pack=pack,
                video=video,
                force=force,
                deck=deck,
                runner=runner,
                transport=transport,
                sender=sender,
                token_provider=token_provider,
                render_svg=render_svg,
                at=stamp,
            )
        )
        entry = results[-1]
        if entry.get("ok") and entry.get("reached"):
            sent.append(name)

    out = [entry["platform"] for entry in results if entry.get("ok") and entry.get("reached")]
    ready = [entry["platform"] for entry in results if entry.get("ok") and not entry.get("reached")]
    held = [entry["platform"] for entry in results if entry.get("state") == "held"]
    deferred = [entry["platform"] for entry in results if entry.get("state") == "deferred"]
    failed = [entry["platform"] for entry in results if entry.get("state") == "failed"]
    skipped = [entry["platform"] for entry in results if not entry.get("reached")
               and entry.get("state") == ""]
    paused = bool(controls.state(conn)["paused"])
    rows = store.for_brief(conn, piece.brief_id)
    return {
        "brief_id": piece.brief_id,
        "headline": piece.title,
        "actor": actor,
        "automatic": bool(automatic),
        "paused": paused,
        "order": ordered,
        "results": results,
        "out": out,
        "ready": ready,
        "held": held,
        "deferred": deferred,
        "failed": failed,
        "skipped": skipped,
        "rows": rows,
        "summary": _summary_line(piece, out=out, ready=ready, held=held, deferred=deferred,
                                 failed=failed, skipped=skipped, paused=paused,
                                 automatic=automatic),
        "next": follow_up(conn, settings, results, piece=piece, environ=env),
        "cost_inr": 0.0,
    }


def _sentences(text: Any) -> list[str]:
    """Split a message into the units an owner reads as separate facts.

    Splitting after terminal punctuation is deliberately crude: these strings are written by this build,
    not by a model, and the only job is to give :func:`_add_detail` something smaller than the whole
    message to compare, so a refusal that repeats the predicted reason and then adds a new one keeps the
    new part instead of being dropped or duplicating the old.
    """
    body = " ".join(str(text or "").split())
    if not body:
        return []
    return [piece.strip() for piece in re.split(r"(?<=[.!?])\s+", body) if piece.strip()]


def _add_detail(entry: dict[str, Any], text: Any) -> None:
    """Append whatever an entry's detail does not already say, sentence by sentence.

    The adapters raise the very message :func:`decide` predicted, so a paused channel would print the
    pause text twice — once from the preview and once from the refusal — and an owner who reads one
    reason as two cannot tell how many things actually went wrong. Comparing whole strings is not
    enough: a refusal repeats the predicted first sentence and then appends the step the preview could
    not know, so the test has to run per sentence.
    """
    existing = " ".join(str(entry.get("detail") or "").split())
    added: list[str] = []
    for sentence in _sentences(text):
        low = sentence.lower()
        if low in existing.lower() or any(low in done.lower() for done in added):
            continue
        added.append(sentence)
    if added:
        entry["detail"] = " ".join([existing, *added]).strip()


def _step(
    conn: sqlite3.Connection,
    settings: Settings,
    decision: Mapping[str, Any],
    *,
    piece: pieces.Piece,
    measured: Mapping[str, Any],
    actor: str,
    automatic: bool,
    environ: Mapping[str, str] | None,
    url: str,
    pack: str,
    video: str,
    force: bool,
    deck: bool,
    runner: Any,
    transport: http.Transport | None,
    sender: Any,
    token_provider: Any,
    render_svg: Callable[..., Any] | None,
    at: str,
) -> dict[str, Any]:
    """Carry one channel's two decided halves, and describe the result in the ledger's vocabulary."""
    name = str(decision["platform"])
    local = str(decision.get("local") or "measure")
    send = str(decision.get("send") or "skip")
    entry: dict[str, Any] = {
        "platform": name,
        "action": decision["action"],
        "step": str(decision.get("step") or ""),
        "local": local,
        "send": send,
        "kind": decision["kind"],
        "reached": False,
        "state": "",
        "ok": False,
        "url": "",
        "detail": str(decision.get("why") or ""),
        "error": "",
        "expected": str(decision.get("refusal") or ""),
        "package": {
            "complete": bool(measured.get("complete")),
            "missing": list(measured.get("missing") or []),
            "directory": str(measured.get("directory") or ""),
            "builder": str(measured.get("builder") or ""),
        },
        "result": None,
        "row_state": str(decision.get("row_state") or ""),
        "cost_inr": 0.0,
    }

    # ---- the files. A refusal here is reported and ends this channel; a success continues to the send.
    if local == "build" and name in packages.BUILDERS:
        if name == "linkedin" and not deck:
            entry["kind"] = "deck_skipped"
            _add_detail(
                entry,
                "the deck was not drawn (deck=False); `package --deck` is the command that draws it",
            )
            local = "measure"
        else:
            try:
                built = packages.build(
                    conn,
                    settings,
                    platform=name,
                    brief_id=piece.brief_id,
                    url=url,
                    pack=pack,
                    force=force,
                    actor=actor,
                    environ=environ,
                    render_svg=render_svg,
                )
                built = dict(built or {})
                pkg = dict(built.get("package") or {})
                entry["built"] = bool(built.get("built"))
                entry["package"] = {
                    "complete": bool(pkg.get("complete")),
                    "missing": list(pkg.get("missing") or []),
                    "directory": str(built.get("directory") or ""),
                    "builder": str(measured.get("builder") or ""),
                }
                entry["row_state"] = str(dict(built.get("row") or {}).get("state") or "")
                if not entry["package"]["complete"]:
                    entry["state"] = entry["row_state"] or "deferred"
                    _add_detail(entry, str(built.get("why") or ""))
                    return entry
                # ``packages.build`` filed its own row for the files it just wrote, so the row is the
                # entry's state and the channel counts as ready rather than as untouched.
                entry["state"] = entry["row_state"] or "package_ready"
                entry["ok"] = True
                local = "none"
                # The preview's sentence described the folder *before* these files existed. Keeping it
                # would put "missing carousel.pdf" on the same line as ``package_ready``, which is the
                # kind of contradiction that makes an owner re-run the build to find out which is true.
                entry["detail"] = ""
                _add_detail(
                    entry,
                    f"{str(built.get('why') or 'the package is complete on disk')} —"
                    f" {int(pkg.get('files') or 0)} file(s),"
                    f" {int(pkg.get('bytes') or 0)} byte(s) in {entry['package']['directory'] or '—'}",
                )
            except REFUSALS as exc:
                # ``packages.build`` has already written the row for its own refusal, so read that back
                # rather than inventing a state this module did not measure.
                stored = store.get(conn, name, piece.brief_id) or {}
                entry["state"] = str(stored.get("state") or "deferred")
                entry["error"] = str(exc)[:500]
                reason = str(exc)[:400]
                builder = str(packages.BUILDER.get(name) or "")
                # The builder phrase is a complement ("made by <this>"), and the refusal from
                # :mod:`lexbrief.distribute.packages` already carries it for a channel it builds. Adding
                # it a second time reads as two different owners of the same folder.
                if builder and builder.lower() not in reason.lower():
                    reason = f"{reason} — it is made by {builder}"
                _add_detail(entry, reason)
                entry["row_state"] = entry["state"]
                return entry

    # ---- the send half. The order is the point: a channel this run does not reach takes the state that
    # already exists for it, and measuring the folder first would file a fresh ``deferred`` over a post
    # the platform or the owner already reported. That is the one downgrade this build may never make.
    if send != "reach":
        if not entry["state"]:
            _settle(
                conn,
                settings,
                entry,
                decision,
                name=name,
                piece=piece,
                actor=actor,
                environ=environ,
            )
        return entry

    # There is no measurement to take on the way to a push. :func:`decide` only leaves ``local="measure"``
    # for a channel whose package is missing and unbuildable, and that is the ``no_package`` rung, which
    # does not reach — so a channel that gets here either has its files or is about to have them built.
    # Measuring anyway would file a ``deferred`` row a moment before the adapter wrote its own.
    entry["reached"] = True
    try:
        result = _push(
            conn,
            settings,
            name,
            piece=piece,
            actor=actor,
            automatic=automatic,
            environ=environ,
            pack=pack,
            video=video,
            runner=runner,
            transport=transport,
            token_provider=token_provider,
            sender=sender,
            at=at,
        )
    except REFUSALS as exc:
        stored = store.get(conn, name, piece.brief_id) or {}
        entry["state"] = str(stored.get("state") or "failed")
        entry["error"] = str(exc)[:500]
        reason = str(exc)[:400]
        if reason not in str(entry.get("detail") or ""):
            _add_detail(entry, f"the {name} adapter stopped before an outcome: {reason}")
        entry["row_state"] = entry["state"]
        return entry

    data = result.as_dict() if hasattr(result, "as_dict") else dict(result or {})
    entry["result"] = data
    entry["state"] = str(data.get("state") or "")
    entry["ok"] = bool(data.get("ok"))
    entry["url"] = str(data.get("url") or "")
    entry["row_state"] = entry["state"]
    _add_detail(entry, str(data.get("detail") or data.get("error") or ""))
    if entry["expected"] and entry["state"] != entry["expected"]:
        entry["disagreed"] = (
            f"this preview expected {entry['expected']!r} and the channel recorded {entry['state']!r};"
            " the row is the fact"
        )
    return entry


def _push(
    conn: sqlite3.Connection,
    settings: Settings,
    name: str,
    *,
    piece: pieces.Piece,
    actor: str,
    automatic: bool,
    environ: Mapping[str, str] | None,
    pack: str,
    video: str,
    runner: Any,
    transport: http.Transport | None,
    token_provider: Any,
    sender: Any,
    at: str,
) -> Any:
    """Hand the channel to the module that owns it, with only what that module takes."""
    common: dict[str, Any] = {
        "brief_id": piece.brief_id,
        "actor": actor,
        "environ": environ,
        "automatic": automatic,
    }
    if at:
        common["at"] = at
    if name == "website":
        return website.push(
            conn, settings, runner=runner, transport=transport, **common
        )
    if name == "instagram":
        return instagram.publish(conn, settings, pack=pack, transport=transport, **common)
    if name == "youtube":
        return youtube.upload(
            conn,
            settings,
            video=video,
            sender=sender,
            token_provider=token_provider,
            **common,
        )
    raise DistributionError(
        f"{name} has no send function; shipping it means {ACTION.get(name)!r}, which this module"
        " does not turn into a request",
        kind="no_builder",
    )


def _measure(
    conn: sqlite3.Connection,
    settings: Settings,
    entry: dict[str, Any],
    name: str,
    piece: pieces.Piece,
    *,
    actor: str,
    environ: Mapping[str, str] | None,
) -> dict[str, Any]:
    """Re-measure and let ``packages.refresh`` move the row, which is the only honest "sent" here."""
    try:
        refreshed = packages.refresh(
            conn, settings, platform=name, brief_id=piece.brief_id, actor=actor, environ=environ
        )
    except (DistributionError, OSError, sqlite3.Error) as exc:
        entry["error"] = str(exc)[:500]
        entry["state"] = entry.get("state") or "deferred"
        return entry
    row = dict(refreshed.get("row") or {})
    entry["package"] = {
        "complete": bool(refreshed.get("complete")),
        "missing": list(refreshed.get("missing") or []),
        "directory": str(refreshed.get("directory") or entry["package"]["directory"]),
        "builder": str(refreshed.get("builder") or entry["package"]["builder"]),
    }
    entry["state"] = str(row.get("state") or ("package_ready" if refreshed.get("complete") else "deferred"))
    entry["ok"] = entry["package"]["complete"]
    entry["url"] = str(row.get("url") or "")
    entry["row_state"] = entry["state"]
    _add_detail(
        entry,
        "measured on disk: the package is complete"
        if entry["ok"]
        else "measured on disk, still missing "
        + ", ".join(refreshed.get("missing") or ["—"]),
    )
    entry["reached"] = False
    return entry


def _settle(
    conn: sqlite3.Connection,
    settings: Settings,
    entry: dict[str, Any],
    decision: Mapping[str, Any],
    name: str,
    piece: pieces.Piece,
    *,
    actor: str,
    environ: Mapping[str, str] | None,
) -> dict[str, Any]:
    """Give a channel this run did not reach the state that already exists for it.

    The order is the point. A row written by a platform or by the owner's own word is the fact, and
    re-measuring the folder would file ``package_ready`` over ``published`` — the one downgrade this
    build must never make, because it turns a live post into a to-do. Only with no such row is the
    disk asked, and there measuring is the honest answer: "the deck is finished" belongs in the ledger
    even though nothing left the machine.
    """
    row_state = str(decision.get("row_state") or "")
    if row_state in store.OUT_STATES:
        entry["state"] = row_state
        entry["url"] = str(decision.get("row_url") or "")
        entry["ok"] = True
        _add_detail(
            entry,
            "the row already says this channel is out, so this build left it alone",
        )
        return entry
    return _measure(conn, settings, entry, name, piece, actor=actor, environ=environ)


def _summary_line(
    piece: pieces.Piece,
    *,
    out: Sequence[str],
    ready: Sequence[str],
    held: Sequence[str],
    deferred: Sequence[str],
    failed: Sequence[str],
    skipped: Sequence[str],
    paused: bool,
    automatic: bool,
) -> str:
    """The one sentence a terminal or a notification prints, in the order an owner cares about.

    "sent" and "ready" stay separate words because they describe different claims: one says a platform
    answered, the other says a folder is finished on this machine. A summary that merged them would be
    the difference between an owner checking LinkedIn and an owner believing they are posted.
    """
    who = "on a schedule" if automatic else "on request"
    parts = [f"sent {', '.join(out) or 'nothing'} {who} for {piece.brief_id}"]
    if ready:
        parts.append(f"ready to post by hand: {', '.join(ready)}")
    if paused:
        parts.append("the master pause is on, so nothing left this machine")
    if held:
        parts.append(f"held: {', '.join(held)}")
    if deferred:
        parts.append(f"waiting: {', '.join(deferred)}")
    if failed:
        parts.append(f"failed: {', '.join(failed)}")
    if skipped:
        parts.append(f"not reached: {', '.join(skipped)}")
    return "; ".join(parts)


def _step_line(name: str, text: str) -> str:
    """One "next" line, with the channel's own name said once.

    Every adapter already leads its messages with the platform ("instagram: pack … has no post.*"),
    and this function adds the name when a message does not carry it. Saying it twice is the small
    dishonesty that makes a list read like a stack trace.
    """
    body = " ".join(str(text or "").split())
    if not body:
        return f"{name}"
    lowered = body.lower()
    if lowered.startswith(f"{name.lower()}:") or lowered.startswith(f"{name.lower()} "):
        return body
    return f"{name}: {body}"


def follow_up(
    conn: sqlite3.Connection,
    settings: Settings,
    results: Sequence[Mapping[str, Any]],
    *,
    piece: pieces.Piece | None = None,
    environ: Mapping[str, str] | None = None,
) -> list[str]:
    """What the owner does next, assembled from the modules that know, never restated here."""
    steps: list[str] = []
    state = controls.state(conn)
    if state["paused"]:
        steps.extend(controls.setup_steps(state))
    for entry in results:
        name = str(entry.get("platform") or "")
        if entry.get("ok") and entry.get("reached"):
            continue
        if entry.get("error"):
            steps.append(_step_line(name, str(entry["error"])))
            continue
        if str(entry.get("kind") or "") == "needs_setup":
            readiness = credentials.check(name, settings=settings, environ=environ)
            steps.extend(_step_line(name, step) for step in readiness.setup_steps)
            continue
        if not entry.get("ok"):
            steps.append(_step_line(name, str(entry.get("detail") or "")))
    if piece is not None and steps:
        steps.append(
            f"Re-ask any time with: scripts\\distribute.cmd plan --brief {piece.brief_id}"
        )
    return [line for line in steps if line.strip()]


# --------------------------------------------------------------------- packages, without shipping


def ensure_packages(
    conn: sqlite3.Connection,
    settings: Settings,
    *,
    brief_id: str,
    actor: str = "cli",
    environ: Mapping[str, str] | None = None,
    platforms: Sequence[str] = (),
    deck: bool = True,
    url: str = "",
    pack: str = "",
    force: bool = False,
    render_svg: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Make every package this build can make, and record what the disk then holds. Sends nothing.

    This is the local half of shipping, and it is the half that runs inside an approval: it opens no
    socket, so the master pause does not stop it, and it cannot cost anything. A channel whose files
    belong to another module is still measured, because "youtube has no pack yet" is a fact the owner
    needs in the same place as "the deck is ready".
    """
    wanted = str(brief_id or "").strip()
    piece = pieces.load(conn, wanted)
    chosen = {require_platform(name) for name in (tuple(platforms) or store.PLATFORMS)}
    env = dict(environ) if environ is not None else None
    rows: list[dict[str, Any]] = []
    for name in ORDER:
        if name not in chosen:
            continue
        before = packages.contents(
            settings, name, brief_id=piece.brief_id, piece=piece, conn=conn, environ=env
        )
        try:
            if name in packages.BUILDERS and (name != "linkedin" or deck):
                made = packages.build(
                    conn,
                    settings,
                    platform=name,
                    brief_id=piece.brief_id,
                    url=url,
                    pack=pack,
                    force=force,
                    actor=actor,
                    environ=env,
                    render_svg=render_svg,
                )
                measured = dict(made.get("package") or {})
                state = str(made.get("state") or "")
                why = str(made.get("why") or "")
                built = bool(made.get("built"))
            else:
                refreshed = packages.refresh(
                    conn,
                    settings,
                    platform=name,
                    brief_id=piece.brief_id,
                    actor=actor,
                    environ=env,
                )
                measured = dict(refreshed or {})
                state = str(dict(refreshed.get("row") or {}).get("state") or "")
                notes = [str(note) for note in (measured.get("notes") or []) if note]
                why = (
                    "the deck was not drawn: pass deck=True, or run the package verb without --no-deck"
                    if name == "linkedin"
                    else (notes[0] if notes else "")
                )
                built = False
        except REFUSALS as exc:
            stored = store.get(conn, name, piece.brief_id) or {}
            rows.append(
                {
                    "platform": name,
                    "complete": False,
                    "state": str(stored.get("state") or "deferred"),
                    "missing": list(before.get("missing") or []),
                    "directory": str(before.get("directory") or ""),
                    "builder": packages.BUILDER.get(name, ""),
                    "why": str(exc)[:400],
                    "error": str(exc)[:400],
                    "built": False,
                    "cost_inr": 0.0,
                }
            )
            continue
        rows.append(
            {
                "platform": name,
                "complete": bool(measured.get("complete")),
                "state": state,
                "missing": list(measured.get("missing") or []),
                "directory": str(measured.get("directory") or ""),
                "builder": str(measured.get("builder") or packages.BUILDER.get(name, "")),
                "why": why,
                "error": "",
                "built": built,
                "cost_inr": 0.0,
            }
        )
    ready = [row["platform"] for row in rows if row["complete"]]
    return {
        "brief_id": piece.brief_id,
        "headline": piece.title,
        "actor": actor,
        "deck": bool(deck),
        "channels": rows,
        "ready": ready,
        "outstanding": [row["platform"] for row in rows if not row["complete"]],
        "sent": False,
        "cost_inr": 0.0,
    }


# ---------------------------------------------------------------------------- the owner's own word


def mark_posted(
    conn: sqlite3.Connection,
    settings: Settings,
    *,
    platform: str,
    brief_id: str,
    url: str = "",
    note: str = "",
    actor: str = "owner",
    force: bool = False,
    at: str = "",
) -> dict[str, Any]:
    """Record that the owner posted a manual channel themselves, from the package this build made.

    The row's difference between ``published`` and ``marked_posted`` is the whole point: one is the
    platform's answer and the other is a person's word, and a report that blurs them is how an owner
    ends up trusting a state that was never checked. So this writes ``verified`` false — the schema's
    meaning is "this build checked the fact", and the fact here is a post on someone else's service
    that this machine did not read — never bumps ``attempts`` (this machine reached nothing), and
    refuses to overwrite a row the platform already answered for unless ``force`` says the owner knows
    better — which is a real case, since a channel can come back ``published`` with a permalink that has
    since been deleted.

    The false is deliberate even when the row being replaced was verified: a LinkedIn deck whose PDF
    parses is a checked *file*, and it stays in ``detail.package``. Carrying that 1 onto a publication
    claim is how a ledger ends up counting four verified posts when one of them is a person's memory.
    """
    name = require_platform(platform)
    wanted = str(brief_id or "").strip()
    if not wanted:
        raise DistributionError("marking a post needs the brief it belongs to", kind="missing_brief")
    speaker = str(actor or "").strip()
    if not speaker:
        raise DistributionError(
            "marking a post needs the person who did it", kind="missing_actor"
        )
    piece = pieces.load(conn, wanted)
    row = store.get(conn, name, wanted) or {}
    state = str(row.get("state") or "")
    if state == "published" and not force:
        raise DistributionError(
            f"{name} for {wanted} is already recorded as published by the platform"
            + (f" at {row.get('url')}" if row.get("url") else "")
            + ". Pass --force if that post is gone and this one replaces it; nothing was changed.",
            kind="already_published",
        )
    measured = packages.contents(settings, name, brief_id=wanted, piece=piece, conn=conn)
    record = store.record(
        conn,
        platform=name,
        brief_id=piece.brief_id,
        event_id=piece.event_id,
        item_id=piece.item_id,
        state="marked_posted",
        url=str(url or "").strip() or None,
        package_path=str(measured.get("directory") or ""),
        # The owner's word is the publication time: a marked post went out, and leaving the stamp blank
        # would make :func:`lexbrief.distribute.store.monthly_outbound` report "nothing has gone out"
        # over a ledger that says otherwise. ``at`` lets an owner say when, and this is now if they
        # do not, which is the honest reading of a person who has just told you they posted it.
        published_at=str(at or "").strip() or utc_now(),
        attempt=False,
        verified=False,
        verify_detail="the owner's own statement; this build did not read the post back",
        error="",
        automatic=False,
        detail={
            "note": str(note or "")[:400],
            "actor": speaker,
            "replaces": state,
            "package": {
                "complete": bool(measured.get("complete")),
                "files": int(measured.get("files") or 0),
                "bytes": int(measured.get("bytes") or 0),
                "directory": str(measured.get("directory") or ""),
            },
            "url_given": bool(str(url or "").strip()),
        },
    )
    return {
        "platform": name,
        "brief_id": piece.brief_id,
        "state": "marked_posted",
        "ok": True,
        "url": str((record.get("row") or {}).get("url") or url or ""),
        "previous": state,
        "package_complete": bool(measured.get("complete")),
        "row": record.get("row"),
        "created": bool(record.get("created")),
        "note": str(note or "")[:400],
        "cost_inr": 0.0,
    }


# ---------------------------------------------------------------------- the approve / reject hooks


def website_row_from_deploy(
    conn: sqlite3.Connection,
    settings: Settings,
    brief_id: str,
    *,
    mode: str = "",
    ok: bool = False,
    error: str = "",
    output: str = "",
    seconds: float = 0.0,
    actor: str = "publisher",
    environ: Mapping[str, str] | None = None,
    at: str = "",
) -> dict[str, Any]:
    """Record what ``approve``'s own deploy command already did, on the website channel's row.

    :func:`lexbrief.publishing.approve_brief` runs :func:`lexbrief.deploy.run_deploy`, which is the
    legacy shell path and knows nothing about ``publications``. Left unrecorded, the ledger would say a
    published brief had never gone anywhere — and ``instagram`` would refuse its push on a dependency
    that was in fact satisfied. This writes the deploy's own outcome, with a ``verify_detail`` that says
    plainly that no read-back was taken, so the row cannot be mistaken for the verified answer
    :func:`lexbrief.distribute.website.push` produces.

    ``mode="none"`` and ``mode="skipped"`` are not successes to record: the first is a deploy this
    install has no command for and the second is ``approve --no-deploy``, and in both cases the result
    object reports ``ok`` about a command that never ran. An upload that did not happen cannot be the
    reason a dependency is considered met.
    """
    wanted = str(brief_id or "").strip()
    piece = pieces.load(conn, wanted)
    selected = str(mode or "").strip().lower()
    if selected in ("none", "skipped"):
        state, verified, detail = (
            "planned",
            False,
            "the brief is approved and exported, but nothing was uploaded — "
            + (
                "this approval asked for --no-deploy"
                if selected == "skipped"
                else "no deploy command is configured (LEXBRIEF_DEPLOY_MODE)"
            ),
        )
    elif ok:
        state, verified, detail = (
            "published",
            False,
            "the deploy command that `approve` ran exited 0; this build did not read the page"
            " back — `scripts\\distribute.cmd push website --brief ...` verifies it",
        )
    else:
        state, verified, detail = "failed", False, "the deploy command that `approve` ran failed"
    base = credentials.public_base(dict(environ) if environ is not None else None)
    return store.record(
        conn,
        platform="website",
        brief_id=piece.brief_id,
        event_id=piece.event_id,
        item_id=piece.item_id,
        provider_id=store.PLATFORM_PROVIDERS["website"],
        state=state,
        url=piece.target_url(base) if state == "published" else None,
        package_path=str(exports_directory(settings)),
        published_at=at if state == "published" else "",
        verified=verified,
        verify_detail=detail,
        error=str(error or "")[:500] if state == "failed" else "",
        automatic=False,
        attempt=False,
        detail={
            "route": f"approve deploy mode={selected or 'unset'}",
            "seconds": round(float(seconds or 0.0), 3),
            "output": " ".join(str(output or "").split())[-400:],
            "actor": actor,
            "read_back": False,
        },
        at=at,
    )


def after_approval(
    settings: Settings,
    conn: sqlite3.Connection,
    brief_id: str,
    *,
    actor: str = "cli",
    deploy: Mapping[str, Any] | None = None,
    environ: Mapping[str, str] | None = None,
    deck: bool = False,
    ship_opted_in: bool = True,
    log: Callable[[str, str], None] | None = None,
    **ship_kwargs: Any,
) -> dict[str, Any]:
    """The hook :func:`lexbrief.publishing.approve_brief` calls once a brief is published and deployed.

    It does three things, in this order: file the deploy that already happened on the website row, so
    the ledger and Instagram's dependency see the truth; build what this build can build locally; and
    reach only the channels that are configured, opted in and declared automatic, which is the same
    rule :func:`ship` enforces everywhere else.

    It cannot raise. The brief is published and the deploy has run by the time this is called, and an
    owner whose approval turns red because a LinkedIn deck would not assemble has lost information, not
    gained a guard rail. Every exception is folded into the returned report and written to the action
    log by the caller, which is also why the local work is measured rather than assumed.
    """
    wanted = str(brief_id or "").strip()
    report: dict[str, Any] = {
        "brief_id": wanted,
        "actor": actor,
        "status": "ok",
        "website": None,
        "packages": None,
        "ship": None,
        "notes": [],
        "cost_inr": 0.0,
    }
    try:
        if deploy is not None:
            data = dict(deploy or {})
            report["website"] = website_row_from_deploy(
                conn,
                settings,
                wanted,
                mode=str(data.get("mode") or ""),
                ok=bool(data.get("ok")),
                error=str(data.get("error") or ""),
                output=str(data.get("output") or ""),
                seconds=float(data.get("seconds") or 0.0),
                actor=actor,
                environ=environ,
            ).get("row")
        report["packages"] = ensure_packages(
            conn, settings, brief_id=wanted, actor=actor, environ=environ, deck=deck
        )
        if ship_opted_in:
            report["ship"] = ship(
                conn,
                settings,
                brief_id=wanted,
                actor=actor,
                automatic=True,
                environ=environ,
                **ship_kwargs,
            )
        report["notes"] = [
            str(entry.get("why") or entry.get("error") or "")
            for entry in list((report["packages"] or {}).get("channels") or [])
            if not entry.get("complete")
        ]
    except Exception as exc:  # noqa: BLE001 - the publish has already happened; see the docstring
        report["status"] = "hook_failed"
        report["error"] = f"{type(exc).__name__}: {exc}"[:500]
    if log is not None:
        try:
            log("ship", _hook_line(report))
        except Exception:  # noqa: BLE001 - a log line cannot be allowed to fail an approval either
            pass
    return report


def _hook_line(report: Mapping[str, Any]) -> str:
    ship_data = dict(report.get("ship") or {})
    packages_data = dict(report.get("packages") or {})
    return " ".join(
        [
            f"ship after approval for {report.get('brief_id') or '?'}:",
            f"out={','.join(ship_data.get('out') or []) or '-'}",
            f"waiting={','.join(ship_data.get('deferred') or []) or '-'}",
            f"held={','.join(ship_data.get('held') or []) or '-'}",
            f"packages_ready={','.join(packages_data.get('ready') or []) or '-'}",
            f"packages_outstanding={','.join(packages_data.get('outstanding') or []) or '-'}",
            f"status={report.get('status') or '?'}",
        ]
    )


def after_rejection(
    settings: Settings,
    conn: sqlite3.Connection,
    brief_id: str,
    *,
    actor: str = "cli",
    reason: str = "",
) -> dict[str, Any]:
    """Drop every publication row for a brief the owner deleted, and never fail the deletion.

    :func:`lexbrief.publishing.reject_brief` removes the brief, its exports and its packs for good, so a
    row left behind would point at a piece that no longer exists and count towards a total nobody can
    open. There is nothing to verify here — the absence is the point — and the ledger is the only thing
    this touches, which is why it runs after the files are gone rather than before.
    """
    wanted = str(brief_id or "").strip()
    try:
        removed = store.remove_for_brief(conn, wanted) if wanted else []
        return {
            "brief_id": wanted,
            "removed_rows": removed,
            "actor": actor,
            "reason": str(reason or "")[:400],
            "status": "ok",
            "cost_inr": 0.0,
        }
    except Exception as exc:  # noqa: BLE001 - the brief is already deleted; report, do not raise
        return {
            "brief_id": wanted,
            "removed_rows": [],
            "actor": actor,
            "reason": str(reason or "")[:400],
            "status": "hook_failed",
            "error": f"{type(exc).__name__}: {exc}"[:500],
            "cost_inr": 0.0,
        }


# -------------------------------------------------------------------------------- the morning view


def overview(
    conn: sqlite3.Connection,
    settings: Settings,
    *,
    brief_id: str = "",
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Everything an owner checks before pressing anything: the pause, the channels, the ledger.

    Assembled from the modules that own each fact — :func:`lexbrief.distribute.controls.state`,
    :func:`lexbrief.distribute.credentials.status_block`, :func:`lexbrief.distribute.store.counts` —
    because a second implementation of "is instagram configured" is a second thing that can be wrong.
    """
    state = controls.state(conn)
    block = credentials.status_block(settings=settings, environ=environ, conn=conn)
    counts = store.counts(conn)
    month = {name: store.monthly_outbound(conn, name) for name in store.PLATFORMS}
    return {
        "paused": bool(state["paused"]),
        "pause": state,
        "channels": block["channels"],
        "configured": block["configured"],
        "can_act": block["can_act"],
        "total": block["total"],
        "manual_channels": block["manual_channels"],
        "needs_setup": block["needs_setup"],
        "ledger": counts,
        "monthly_outbound": month,
        "brief": (
            packages.status(conn, settings, brief_id=brief_id, environ=environ)
            if str(brief_id or "").strip()
            else None
        ),
        "plan": (
            channels(conn, settings, brief_id=brief_id, environ=environ)["plan"]
            if str(brief_id or "").strip()
            else None
        ),
        "next": controls.setup_steps(state)
        + [
            f"{row['platform']}: " + " ".join(row.get("setup_steps") or [])
            for row in block["channels"]
            if not row["ready"] and row.get("setup_steps")
        ],
        "cost_inr": 0.0,
    }


def render_markdown(payload: Mapping[str, Any]) -> list[str]:
    """The ship result, the plan, the package run or the morning view, in reading order.

    Dispatch is on a marker each of those outputs uniquely carries rather than on the first key that
    happens to be present: ``overview`` and ``ensure_packages`` both have a ``channels`` list, and
    rendering one with the other's template would put real facts under a wrong heading.
    """
    data = dict(payload or {})
    if "results" in data:
        return _render_ship(data)
    if "ledger" in data:
        return _render_overview(data)
    if "plan" in data:
        return _render_plan(data)
    if "channels" in data:
        return _render_packages(data)
    return [str(data.get("summary") or "nothing to report")]


def _render_ship(data: Mapping[str, Any]) -> list[str]:
    lines = [f"ship {data.get('brief_id') or '?'} — {str(data.get('headline') or '')[:70]}"]
    lines.append(
        f"as {str(data.get('actor') or '?')[:30]}"
        + (", asked by a schedule" if data.get("automatic") else ", asked by a person")
        + (", master pause ON" if data.get("paused") else "")
    )
    lines.append("")
    lines.append(f"{'platform':<10} {'step':<8} {'state':<14} {'reached':<8} detail")
    for entry in list(data.get("results") or []):
        row = dict(entry or {})
        detail = str(row.get("error") or row.get("detail") or "")
        lines.append(
            f"{str(row.get('platform') or ''):<10} "
            f"{str(row.get('step') or ''):<8} "
            f"{str(row.get('state') or '—'):<14} "
            f"{'yes' if row.get('reached') else 'no':<8} "
            f"{' '.join(detail.split())[:120]}"
        )
        if row.get("url"):
            lines.append(f"{'':<42}url: {row['url']}")
        if row.get("disagreed"):
            lines.append(f"{'':<42}{row['disagreed']}")
    lines.append("")
    lines.append(str(data.get("summary") or ""))
    if data.get("next"):
        lines.append("")
        lines.append("next:")
        lines.extend(f"  {step}" for step in list(data.get("next") or [])[:8])
    lines.append("cost: 0.00 INR — nothing here is billable; a platform's own quota is its own meter")
    return lines


def _render_overview(data: Mapping[str, Any]) -> list[str]:
    state = dict(data.get("pause") or {})
    lines = [f"master pause: {'ON' if data.get('paused') else 'off'}"]
    lines.append(f"  {str(state.get('summary') or '')[:400]}")
    if data.get("paused"):
        lines.append(f"  reason: {str(state.get('reason') or 'none given')[:200]}")
    lines.append(
        f"channels: {data.get('configured')}/{data.get('total')} configured,"
        f" {data.get('can_act')}/{data.get('total')} able to act unattended"
        + (f" (manual: {', '.join(data.get('manual_channels') or [])})"
           if data.get("manual_channels") else "")
    )
    lines.append("")
    lines.append(f"{'platform':<10} {'ready':<6} {'act':<5} {'rows':>5} {'waiting':>8} state")
    for row in list(data.get("channels") or []):
        entry = dict(row or {})
        lines.append(
            f"{str(entry.get('platform') or ''):<10} "
            f"{'yes' if entry.get('ready') else 'no':<6} "
            f"{'yes' if entry.get('can_act') else 'no':<5} "
            f"{int(entry.get('rows') or 0):>5} "
            f"{int(entry.get('outstanding') or 0):>8} "
            f"{str(entry.get('summary') or '')[:90]}"
        )
    counts = dict(data.get("ledger") or {})
    lines.append("")
    # "checked", not "verified": in the ledger the flag means this build measured the row's own claim
    # (:mod:`lexbrief.distribute.store` module docstring), which for a package row is a file on disk and
    # for a published row is a page read back. One word for both is how an owner starts believing a
    # deck folder is a live post.
    lines.append(
        f"ledger: {int(counts.get('total') or 0)} row(s), out {int(counts.get('out') or 0)},"
        f" held {int(counts.get('held') or 0)}, failed {int(counts.get('failed') or 0)},"
        f" checked {int(counts.get('verified') or 0)}"
        " (a file measured here or a page read back)"
    )
    month = dict(data.get("monthly_outbound") or {})
    lines.append(
        "this month, by this machine: "
        + ", ".join(f"{name} {count}" for name, count in sorted(month.items()) if count)
        + ("" if any(month.values()) else " — nothing has gone out")
    )
    if data.get("brief"):
        lines.append("")
        # ``packages.render_markdown`` leads with its own "packages for …" heading built from the
        # measured facts; restating it here would put a second, weaker sentence above the real one.
        lines.extend(
            f"  {step}" for step in packages.render_markdown(dict(data["brief"]))[-12:]
        )
    plan = list(data.get("plan") or [])
    if plan:
        lines.append("")
        lines.append("if ship ran for this brief now:")
        for row in plan:
            entry = dict(row or {})
            lines.append(
                f"  {str(entry.get('platform') or ''):<10}"
                f" files {str(entry.get('local') or '-'):<8}"
                f" send {str(entry.get('send') or '-'):<6}"
                f" {str(entry.get('kind') or ''):<17}"
                f" {' '.join(str(entry.get('why') or '').split())[:80]}"
            )
    if data.get("next"):
        lines.append("")
        lines.append("next:")
        lines.extend(f"  {step}" for step in list(data.get("next") or [])[:10])
    lines.append("cost: 0.00 INR")
    return lines


def _render_plan(data: Mapping[str, Any]) -> list[str]:
    lines = [f"plan for {data.get('brief_id') or '?'} — {str(data.get('headline') or '')[:70]}"]
    if not data.get("shipable"):
        lines.append(f"not shippable: {str(data.get('why_not') or '')[:200]}")
    if data.get("paused"):
        lines.append("the master pause is ON — no channel would be reached, which is what the pause is for")
    if data.get("automatic"):
        lines.append("read as an unattended schedule, so a route the catalogue declares manual only defers")
    lines.append("")
    lines.append(
        f"{'platform':<10} {'files':<8} {'send':<7} {'row':<15} {'kind':<17} why"
    )
    for row in list(data.get("plan") or []):
        entry = dict(row or {})
        lines.append(
            f"{str(entry.get('platform') or ''):<10} "
            f"{str(entry.get('local') or ''):<8} "
            f"{str(entry.get('send') or ''):<7} "
            f"{str(entry.get('row_state') or '—'):<15} "
            f"{str(entry.get('kind') or ''):<17} "
            f"{' '.join(str(entry.get('why') or entry.get('route_summary') or '').split())[:96]}"
        )
    lines.append("")
    lines.append(
        f"would build:  {', '.join(data.get('would_build') or []) or 'nothing'}"
    )
    lines.append(
        f"would check:  {', '.join(data.get('would_measure') or []) or 'nothing'}"
    )
    lines.append(
        f"would reach:  {', '.join(data.get('would_reach') or []) or 'nothing'}"
        "  (reached means asked; the channel's own row is the answer)"
    )
    for note in list(data.get("would_not_reach") or []):
        lines.append(f"  not reached — {' '.join(str(note).split())[:150]}")
    lines.append("cost: 0.00 INR — a plan is a read")
    return lines


def _render_packages(data: Mapping[str, Any]) -> list[str]:
    lines = [
        f"packages for {data.get('brief_id') or '?'} —"
        f" {str(data.get('headline') or '')[:70]}"
    ]
    for row in list(data.get("channels") or []):
        entry = dict(row or "")
        state = "complete" if entry.get("complete") else (
            "missing " + ", ".join(entry.get("missing") or ["?"])
        )
        lines.append(
            f"  {str(entry.get('platform') or ''):<10} "
            f"{str(entry.get('state') or ''):<14} "
            f"{state[:32]:<34}"
            f"{' '.join(str(entry.get('why') or entry.get('error') or '').split())[:90]}"
        )
    lines.append(
        f"ready: {', '.join(data.get('ready') or []) or 'nothing'};"
        f" outstanding: {', '.join(data.get('outstanding') or []) or 'nothing'}"
    )
    lines.append("nothing was sent; a package is bytes on this machine")
    lines.append("cost: 0.00 INR")
    return lines
