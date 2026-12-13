"""The files an owner uploads by hand, measured on disk — the manual half of Phase 6.

``docs/IMPLEMENTATION_PLAN.md`` §Phase 6 is explicit about what each channel ships. Website and
YouTube are automated. Instagram is automated only after app review, and only once the card is already
public. LinkedIn is never automated here — ``providers/catalogue.py`` declares it
``cost=none, automation=none``, because the Community Management API is reviewed only for registered
legal entities — and RSS is the same file the website deploy already uploads. For those channels the
deliverable is *a package that verifiably exists*, and an owner who cannot see which folders are
finished will post from a half-built one. That is what this module answers.

Three rules keep it useful:

* **Measured, never remembered.** Every fact about a package — the folder, the file count, the byte
  total, whether ``carousel.pdf`` is there — comes from :meth:`pathlib.Path.stat` on the directory the
  channel's own module writes. A ``publications`` row claiming ``package_ready`` for a folder somebody
  deleted is a wrong fact about this machine, so :func:`contents` reads the disk and :func:`refresh`
  moves the row to match it. The row is the index; the files are the truth.
* **Delegated, never duplicated.** This module writes two things: the LinkedIn deck, through
  :func:`lexbrief.distribute.carousel.build`, and Instagram's chosen card into the export tree
  (:func:`stage_card`), because the Graph API fetches the picture by URL and nothing else in the build
  ever put the card where a deploy would upload it. The card and the script packs themselves stay with
  :mod:`lexbrief.social.instagram` and :mod:`lexbrief.social.youtube`, and where each one lives is asked
  from :func:`lexbrief.distribute.instagram.pack_for_brief` /
  :func:`lexbrief.distribute.youtube.pack_for_brief` rather than re-derived by counting ``.parent``
  calls. Redrawing a card here would be a second opinion about the owner's brand, and the panel's
  existing buttons would immediately disagree with it.
* **Not gated, on purpose.** Building a deck opens no socket and spends no money; it writes files into
  ``data/social/linkedin``. The master pause in :mod:`lexbrief.distribute.controls` exists to stop
  things *leaving the machine*, and a paused install still wants its packages ready for the moment the
  owner resumes — the same reason :func:`lexbrief.distribute.website.plan` inventories the export tree
  while paused. The gate is therefore applied by the ship path (task 87) and by every adapter's
  ``publish``/``push``/``upload``, not here; :func:`build` says so in its report instead of silently
  consulting it.

Nothing in here invents a URL. The address that goes on the closing slide comes from
:meth:`lexbrief.distribute.pieces.Piece.target_url` against
:func:`lexbrief.distribute.credentials.public_base`, so an install with no configured origin produces a
deck whose last page says "read the full brief" and no link, which is the truth rather than a guess at
the owner's domain.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from lexbrief.config import Settings
from lexbrief.creative import templates
from lexbrief.deploy import exports_directory
from lexbrief.distribute import carousel, credentials, instagram, pieces, store, youtube
from lexbrief.social.common import clean_text, pack_slug

#: Shorthand so a refusal and the ledger both speak the type the rest of the package raises.
DistributionError = store.DistributionError

#: The two channels whose files this module writes: the LinkedIn deck, through
#: :func:`lexbrief.distribute.carousel.build`, and Instagram's card into the export tree, through
#: :func:`stage_card`. Every other row in :data:`KIND` is measured here and built somewhere else, which
#: is what :data:`BUILDER` records.
BUILDERS: tuple[str, ...] = ("linkedin", "instagram")

#: What a package *is* for each channel, in the words an owner reads. The sentence names the files
#: because the point of the listing is knowing what to look for in the folder.
KIND: dict[str, str] = {
    "linkedin": "carousel deck, its slide manifest and its alt text",
    "instagram": (
        "the chosen card and its caption in the pack's ready folder, plus the card copied into the"
        " export tree so Instagram can fetch it"
    ),
    "youtube": "the weekly script pack and its ready-to-record folder",
    "website": "the exported brief inside the tree the deployer uploads",
    "rss": "feed.xml beside the exported briefs",
}

#: The files that make a package count as finished, relative to its directory. ``*`` appears where the
#: name is chosen elsewhere on purpose: :func:`lexbrief.social.instagram.build_ready_pack` keeps the
#: chosen image's own suffix, so the card is ``post.jpg`` or ``post.png`` and a required literal
#: ``post.jpg`` would call a complete pack incomplete.
#:
#: ``website`` is empty because its package is one file per brief, named by
#: :func:`lexbrief.pipeline_cli._brief_filename` and resolved through
#: :meth:`lexbrief.distribute.pieces.Piece.export_file`; :func:`contents` checks that name directly
#: rather than pretending a fixed filename covers every brief.
REQUIRED: dict[str, tuple[str, ...]] = {
    "linkedin": ("carousel.pdf", "slides.json", "alt.txt"),
    "instagram": ("pack.json", "ready/caption.txt", "ready/hashtags.txt", "ready/post.*"),
    "youtube": ("pack.json", "script.md", "ready/script.md", "ready/description.txt"),
    "website": (),
    "rss": ("feed.xml",),
}

#: The action that produces each package, named the way the owner reaches it. A refusal without a next
#: step is the kind of error message that ends an evening. Two channels are partly this module's work,
#: and their entries say which part is not: the pack itself is the panel's, the staging is here.
BUILDER: dict[str, str] = {
    "instagram": (
        "the panel's Instagram page to generate a pack and choose an image; this module then copies the"
        " card into the export tree"
    ),
    "youtube": "scripts\\video.cmd for the recording, then the panel's YouTube page for the pack",
    "website": "python -m lexbrief.pipeline_cli export-briefs, then the deploy step",
    "rss": "python -m lexbrief.pipeline_cli export-briefs writes feed.xml beside the briefs",
    "linkedin": "this module — lexbrief.distribute.packages.build",
}

#: The folder the LinkedIn decks live in, under the same ``data/social`` root the other manual channels
#: use, so one "open the packages" action finds everything a person uploads by hand.
LINKEDIN_SUBDIR = "linkedin"

#: Which required files a buildable channel's :func:`build` actually produces. Instagram is the empty
#: case, and the reason :func:`steps` needs it: the pack and its chosen card come from the panel, this
#: module only copies the card into the export tree, so telling an owner to ``build`` a pack with no
#: card would point them at a command that raises.
MADE_BY_BUILD: dict[str, tuple[str, ...]] = {
    "linkedin": ("carousel.pdf", "slides.json", "alt.txt"),
    "instagram": (),
}

#: What "there was nothing to do" means for each buildable channel. A re-run has to say something true
#: about that particular folder, and "the deck is already on disk" is a lie about a card copy.
ALREADY: dict[str, str] = {
    "linkedin": "the deck is already on disk and reads back clean — pass force=True to rebuild it",
    "instagram": (
        "the card is already in the export tree at the same size — pass force=True to copy it again"
    ),
}


# ------------------------------------------------------------------------------------ where things are


def _env(environ: Mapping[str, str] | None) -> dict[str, str]:
    """The environment a report reads: the caller's, or this process's when none was given.

    Every adapter in Phase 6 treats a missing ``environ`` as the live environment, and this module has
    to match that or it fails quietly in the one direction that matters. A CLI that forgets the keyword
    would otherwise read an empty mapping, and an empty mapping means no configured origin — so the
    deck it builds would carry no link back to the article, and nothing in the report would say so. An
    explicit empty dict is still an explicit empty dict: :func:`contents` callers that want to prove the
    no-origin case pass one.
    """
    return dict(os.environ if environ is None else environ)


def linkedin_root(settings: Settings) -> Path:
    """``data/social/linkedin`` — the deck root, beside the Instagram and YouTube roots."""
    return (Path(settings.social_root) / LINKEDIN_SUBDIR).resolve()


def deck_directory(settings: Settings, brief_id: str) -> Path:
    """One brief's deck folder: ``data/social/linkedin/<pack slug of the brief>``.

    The slug is :func:`lexbrief.social.common.pack_slug`, the same token
    :func:`lexbrief.distribute.carousel.build` records as ``pack_slug``, so the folder an owner opens and
    the folder the manifest names cannot drift apart.
    """
    wanted = str(brief_id or "").strip()
    if not wanted:
        raise DistributionError(
            "a package needs the brief it belongs to", kind="missing_brief"
        )
    return linkedin_root(settings) / pack_slug(wanted)


def location(
    settings: Settings,
    platform: str,
    *,
    brief_id: str = "",
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Where this channel's package for this brief lives — asked from the module that writes it.

    The folder is reported whether or not it exists, because "the pack is at X and X is not there" is
    the useful answer: it is the difference between a channel that was never used and a folder somebody
    cleaned up. Nothing here creates a directory.
    """
    name = store.require_platform(platform)
    env = _env(environ)
    if name == "linkedin":
        root = deck_directory(settings, brief_id)
        return {
            "platform": name,
            "directory": str(root),
            "exists": root.is_dir(),
            "pack": pack_slug(str(brief_id or "")),
            "why": (
                "the deck folder this module writes"
                if root.is_dir()
                else "no deck has been built for this brief yet"
            ),
        }
    if name == "instagram":
        pack = instagram.pack_for_brief(settings, str(brief_id or ""), environ=env)
        found = str(pack.get("directory") or "").strip()
        return {
            "platform": name,
            "directory": found,
            "exists": bool(found) and Path(found).is_dir(),
            "pack": str(pack.get("pack_id") or ""),
            "why": (
                "this brief's Instagram pack folder"
                if found
                else "no Instagram pack exists for this brief, so there is no card folder to measure"
            ),
        }
    if name == "youtube":
        pack = youtube.pack_for_brief(settings, str(brief_id or ""), environ=env)
        found = str(pack.get("directory") or pack.get("pack_name") or "").strip()
        return {
            "platform": name,
            "directory": found,
            "exists": bool(found) and Path(found).is_dir(),
            "pack": str(pack.get("pack_name") or ""),
            "why": (
                "the weekly pack that lists this brief"
                if found
                else "no weekly YouTube pack claims this brief"
            ),
        }
    root = exports_directory(settings)
    return {
        "platform": name,
        "directory": str(root),
        "exists": root.is_dir(),
        "pack": "",
        "why": (
            "the export tree the website channel uploads"
            if root.is_dir()
            else "nothing has been exported yet: the export directory does not exist"
        ),
    }


# ------------------------------------------------------------------------------------ measuring a folder


def _matches(root: Path, pattern: str) -> list[Path]:
    """The files under ``root`` a package-relative pattern names, in name order.

    A pattern without a wildcard is a plain existence test — no ``glob`` call, so a filename that
    happens to hold ``[`` still resolves. With a wildcard the parent directory is walked, because
    ``Path("ready/post.*").glob`` is not a thing.
    """
    if not root.is_dir():
        return []
    parts = Path(str(pattern)).parts
    if not parts:
        return []
    *parents, leaf = parts
    base = root.joinpath(*parents) if parents else root
    if not base.is_dir():
        return []
    if not any(ch in leaf for ch in "*?"):
        direct = base / leaf
        return [direct] if direct.is_file() else []
    return sorted(path for path in base.glob(leaf) if path.is_file())


def _measure(path: Path) -> dict[str, Any]:
    """Size and modification time of one file, or a zero entry that still says where it was looked for."""
    try:
        info = path.stat()
    except OSError:
        return {"name": path.name, "bytes": 0, "missing": True}
    return {"name": path.name, "bytes": info.st_size, "missing": False}


def check_directory(root: Path, patterns: Sequence[str]) -> dict[str, Any]:
    """Which of ``patterns`` are on disk under ``root``, and what they weigh.

    Returns the per-pattern result as well as the summary, because an owner needs to be told
    *which* half of the package is missing, not that the package is incomplete.
    """
    entries: list[dict[str, Any]] = []
    missing: list[str] = []
    total = 0
    for pattern in patterns:
        found = _matches(root, pattern)
        weight = sum(_measure(path)["bytes"] for path in found)
        total += weight
        entries.append(
            {
                "pattern": pattern,
                "present": bool(found),
                "files": [str(path.relative_to(root)).replace("\\", "/") for path in found],
                "bytes": weight,
            }
        )
        if not found:
            missing.append(pattern)
    return {
        "directory": str(root),
        "exists": root.is_dir(),
        "checked": len(entries),
        "present": len(entries) - len(missing),
        "missing": missing,
        "bytes": total,
        "complete": bool(patterns) and not missing,
        "entries": entries,
    }


def folder_summary(root: Path, *, skip: Sequence[str] = ()) -> dict[str, Any]:
    """How many files a package folder actually holds and how big they are.

    ``skip`` names subtrees not to walk: an Instagram pack's ``images/`` folder can hold a dozen
    regenerations of one card, and the count would then describe the generation history rather than
    the package the owner uploads.
    """
    if not root.is_dir():
        return {"files": 0, "bytes": 0, "exists": False}
    skipset = {str(part).replace("\\", "/").strip("/") for part in skip}
    files = 0
    total = 0
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        relative = str(path.relative_to(root)).replace("\\", "/")
        if relative.split("/")[0] in skipset:
            continue
        facts = _measure(path)
        if facts["missing"]:
            continue
        files += 1
        total += int(facts["bytes"])
    return {"files": files, "bytes": total, "exists": True}


def _pdf_report(path: Path) -> dict[str, Any]:
    """Does the deck on disk actually open? :func:`lexbrief.distribute.carousel.inspect_pdf` answers.

    This is the read-back that makes ``package_ready`` mean something. A PDF cut short by a full disk or
    an interrupted rebuild looks like a file, has a size, and shows an error dialog at LinkedIn — which
    is the owner's problem, not the platform's, and the only way to catch it before the upload is to
    parse the cross-reference table again after the writer closed the file.
    """
    try:
        payload = path.read_bytes()
    except OSError as exc:
        return {"readable": False, "valid": False, "detail": f"the file could not be read: {exc}"}
    report = carousel.inspect_pdf(payload)
    return {
        "readable": True,
        "valid": bool(report.get("ok")),
        "detail": str(report.get("detail") or "the cross-reference table reads back clean"),
        "pages": int(report.get("pages") or 0),
        "bytes": len(payload),
    }


def contents(
    settings: Settings,
    platform: str,
    *,
    brief_id: str = "",
    piece: pieces.Piece | None = None,
    conn: Any = None,
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Everything measurable about one channel's package, and what is missing from it.

    The shape is the same for every channel — ``directory``, ``files``, ``bytes``, ``required``,
    ``missing``, ``complete``, ``notes`` — so the panel and the CLI render one table for five kinds of
    artifact. Each channel then adds the facts only it can have: the deck reports whether its PDF
    parses, the Instagram package reports whether its card is already inside the export tree (the
    Graph API fetches the picture by URL, so a card that exists only under ``data/social`` cannot be
    published), and RSS reports whether ``feed.xml`` actually lists this brief.
    """
    name = store.require_platform(platform)
    env = _env(environ)
    where = location(settings, name, brief_id=brief_id, environ=env)
    # Only the two export-tree channels need the piece at all, and only when the caller did not
    # already have it: a report that loaded the piece once should not pay for a second read.
    wanted = piece
    if wanted is None and name in {"website", "rss"}:
        wanted = _piece(conn, brief_id)
    patterns = list(REQUIRED[name])
    if name == "website":
        patterns = [wanted.export_name] if wanted is not None and wanted.export_name else []
    out: dict[str, Any] = {
        "platform": name,
        "kind": KIND[name],
        "directory": where["directory"],
        "exists": where["exists"],
        "why": where["why"],
        "pack": where["pack"],
        "builder": BUILDER[name],
        "buildable": name in BUILDERS,
        "notes": [] if where["exists"] else [where["why"]],
        "files": 0,
        "bytes": 0,
        "required": patterns,
        "missing": patterns,
        "complete": False,
    }
    if not where["exists"]:
        if patterns:
            out["notes"].append(
                "nothing is there to post — "
                + (
                    f"build it with {BUILDER[name]}"
                    if name in BUILDERS
                    else f"this package is made by {BUILDER[name]}"
                )
            )
        return out
    root = Path(where["directory"])

    if name == "linkedin":
        out.update(check_directory(root, REQUIRED[name]))
        out.update(folder_summary(root))
        pdf = root / "carousel.pdf"
        if pdf.is_file():
            out["pdf"] = _pdf_report(pdf)
            if not out["pdf"]["valid"]:
                out["complete"] = False
                out["missing"] = sorted(set(out["missing"]) | {"carousel.pdf"})
                out["notes"].append(
                    f"carousel.pdf is on disk but does not parse: {out['pdf']['detail']}"
                    " — rebuild the deck before uploading it"
                )
            else:
                out["notes"].append(
                    f"carousel.pdf read back as {out['pdf']['pages']} page(s): "
                    f"{out['pdf']['detail']}"
                )
        manifest = root / "slides.json"
        if manifest.is_file():
            out["slides"] = _count_slides(manifest)
        return out

    if name == "instagram":
        out.update(check_directory(root, REQUIRED[name]))
        out.update(folder_summary(root, skip=["images", "raw"]))
        try:
            pack = instagram.pack_for_brief(settings, str(brief_id or ""), environ=env)
        except DistributionError as exc:
            out["notes"].append(f"the pack could not be read: {exc}")
            return out
        names = instagram.ready_files(settings, pack) if pack else []
        out["ready_files"] = names
        paths = instagram.public_image_paths(settings, pack or {}, names)
        origin = credentials.public_base(env)
        out["in_export"] = [
            {
                "file": entry["file"],
                "relative": entry["relative"],
                "url": pieces.asset_url(origin, entry["relative"]),
                "deployed": bool(entry["exists"]),
                "bytes": int(entry["bytes"]),
            }
            for entry in paths
        ]
        absent = [entry["relative"] for entry in out["in_export"] if not entry["deployed"]]
        if absent:
            out["missing"] = sorted(set(out["missing"]) | set(absent))
            out["complete"] = False
            out["notes"].append(
                "the card(s) "
                + ", ".join(Path(part).name for part in absent)
                + " are not inside the export tree, so Instagram cannot fetch them — stage them with"
                " this module, then deploy the website channel"
            )
        elif names:
            out["notes"].append(
                f"{len(names)} card(s) staged in the export tree"
                + (f", public at {out['in_export'][0]['url']}" if origin else "")
            )
        return out

    if name == "youtube":
        out.update(check_directory(root, REQUIRED[name]))
        out.update(folder_summary(root))
        film = root / "video.mp4"
        adapter_path = ""
        if not film.is_file():
            # The recording may live outside the pack folder — ``LEXBRIEF_YT_VIDEO`` names it — and the
            # adapter's own ladder is the only thing that knows the order, so it is asked rather than
            # restated. A package that hid a findable recording would tell the owner to go record one.
            try:
                adapter_path = str(
                    youtube.video_file(settings, brief_id=str(brief_id or ""), environ=env)
                )
            except DistributionError:
                adapter_path = ""
        out["video"] = {
            "file": "video.mp4" if film.is_file() else "",
            "bytes": _measure(film)["bytes"],
            "adapter_path": adapter_path,
        }
        if not film.is_file():
            out["notes"].append(
                "no video.mp4 in the pack folder: the recording is the owner's step"
                + (
                    f", and the upload adapter will look at {adapter_path}"
                    if adapter_path and Path(adapter_path).is_file()
                    else " — the upload adapter refuses without a file it can measure"
                )
            )
        return out

    if name == "website":
        out.update(check_directory(root, patterns))
        inventory = {
            "directory": str(root),
            "exists": root.is_dir(),
            "files": 0,
            "bytes": 0,
        }
        if root.is_dir():
            count = 0
            weight = 0
            for path in root.iterdir():
                if path.is_file():
                    count += 1
                    weight += _measure(path)["bytes"]
            inventory["files"] = count
            inventory["bytes"] = weight
        out["inventory"] = inventory
        out["export"] = {
            "file": wanted.export_name if wanted is not None else "",
            "present": bool(wanted is not None and wanted.export_file(settings).is_file()),
            "bytes": (
                _measure(wanted.export_file(settings))["bytes"]
                if wanted is not None and wanted.export_file(settings).is_file()
                else 0
            ),
        }
        out["missing"] = [] if out["export"]["present"] else list(patterns)
        out["complete"] = out["export"]["present"]
        out["files"] = inventory["files"]
        out["bytes"] = int(out["export"]["bytes"])
        if not out["complete"]:
            out["notes"].append(
                "this brief has not been exported, so there is nothing in the deploy tree to publish"
                f" — run {BUILDER['website']}"
            )
        return out

    # rss — the one file the newsletter/feed readers consume.
    out.update(check_directory(root, REQUIRED[name]))
    feed = root / "feed.xml"
    out["feed"] = {"file": "feed.xml" if feed.is_file() else "", "bytes": _measure(feed)["bytes"]}
    if feed.is_file() and wanted is not None and wanted.export_name:
        try:
            body = feed.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            out["notes"].append(f"feed.xml could not be read to check this brief is listed: {exc}")
        else:
            listed = wanted.export_name in body
            out["feed"]["lists_brief"] = listed
            out["complete"] = bool(out["complete"] and listed)
            if not listed:
                out["missing"] = sorted(set(out["missing"]) | {wanted.export_name})
                out["notes"].append(
                    f"feed.xml exists but does not link {wanted.export_name} — re-run "
                    "export-briefs, which rewrites the feed from the approved rows"
                )
    out["files"] = 1 if feed.is_file() else 0
    out["bytes"] = int(out["feed"]["bytes"])
    return out


def _piece(conn: Any, brief_id: str) -> pieces.Piece | None:
    """The brief, or ``None`` when there is no database or no row to read.

    :func:`contents` is called from reports that must survive a brief the owner deleted, so the
    absence of a piece is a measured fact ("no export filename") rather than an exception in the
    middle of a listing.
    """
    if conn is None or not str(brief_id or "").strip():
        return None
    try:
        return pieces.load(conn, str(brief_id), require_shippable=False)
    except DistributionError:
        return None


def _count_slides(path: Path) -> dict[str, Any]:
    """How many pages the deck's own manifest says it has, and how each was made."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"slides": 0, "readable": False}
    if not isinstance(data, dict):
        return {"slides": 0, "readable": False}
    made = dict(data.get("made_by") or {})
    return {
        "slides": len(data.get("slides") or []),
        "readable": True,
        "image_slides": int(made.get("image_slides") or 0),
        "text_slides": int(made.get("text_slides") or 0),
        "engine": str(made.get("engine") or ""),
    }


# ------------------------------------------------------------------------------------ the four actions


# ------------------------------------------------------------------------------------ building


def stage_card(
    settings: Settings,
    *,
    brief_id: str,
    pack: str = "",
    environ: Mapping[str, str] | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Copy the chosen card into the export tree, at the address the API will be told.

    Instagram's endpoints take no picture. They take a URL and fetch it themselves, which is why the
    channel's own readiness says it depends on the website: a card that lives only under
    ``data/social/instagram`` cannot be published. This is the step that closes that gap — it copies
    ``ready/post.*`` to ``assets/instagram/<pack>/<file>`` inside
    :func:`lexbrief.deploy.exports_directory`, the tree the deployer uploads.

    The destination comes from :func:`lexbrief.distribute.instagram.public_image_paths` and the source
    from :func:`lexbrief.distribute.instagram.ready_directory`, both of which own their half of the
    convention, so a staged file cannot end up beside a URL that does not describe it. Each copy is
    confirmed by reading back the size rather than trusting the write; an identical file already in
    place is left alone unless ``force`` is set. ``urls`` carries only the addresses an origin actually
    produces, so a caller with no configured base reads an empty list rather than a list of blanks. No
    network, no credential, no cost.
    """
    env = _env(environ)
    wanted = str(brief_id or "").strip()
    if not wanted:
        raise DistributionError("a package needs the brief it belongs to", kind="missing_brief")
    entry = instagram.pack_for_brief(settings, wanted, pack=pack, environ=env)
    if not entry:
        raise DistributionError(
            f"instagram: no pack for brief {wanted} is on disk, so there is no card to stage."
            f" Start with {BUILDER['instagram']}",
            kind="missing_pack",
        )
    names = instagram.ready_files(settings, entry)
    if not names:
        raise DistributionError(
            f"instagram: pack {entry.get('pack_id')} has no post.* in its ready folder, so there is"
            f" no chosen card to stage. Start with {BUILDER['instagram']}",
            kind="missing_card",
        )
    source_dir = instagram.ready_directory(settings, entry)
    staged: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for target in instagram.public_image_paths(settings, entry, names):
        source = source_dir / target["file"]
        destination = Path(target["local"])
        if not source.is_file():
            skipped.append(
                {"file": target["file"], "why": f"the pack's ready folder no longer holds {source}"}
            )
            continue
        source_bytes = source.stat().st_size
        if (
            destination.is_file()
            and destination.stat().st_size == source_bytes
            and not force
        ):
            skipped.append(
                {"file": target["file"], "why": "already in the export tree at the same size"}
            )
            continue
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(source.read_bytes())
        except OSError as exc:
            skipped.append({"file": target["file"], "why": f"the copy failed: {exc}"})
            continue
        written = destination.stat().st_size if destination.is_file() else -1
        if written != source_bytes:
            skipped.append(
                {
                    "file": target["file"],
                    "why": f"the copy read back {written} bytes against {source_bytes} on disk",
                }
            )
            continue
        staged.append(
            {
                "file": target["file"],
                "relative": target["relative"],
                "local": str(destination),
                "bytes": written,
                "source": str(source),
            }
        )
    return {
        "platform": "instagram",
        "brief_id": wanted,
        "pack": str(entry.get("pack_id") or ""),
        "directory": str(exports_directory(settings)),
        "staged": staged,
        "skipped": skipped,
        "urls": [
            url
            for url in (
                pieces.asset_url(credentials.public_base(env), item["relative"]) for item in staged
            )
            if url
        ],
        "cost_inr": 0.0,
    }


def plan(
    conn: Any,
    settings: Settings,
    *,
    platform: str,
    brief_id: str,
    url: str = "",
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """What the package for this brief and channel is, would be, or lacks — reads only.

    No directory is created, no browser is launched, no ledger row is written. The ``action`` field is
    the module's own recommendation in one word, which is what a CLI prints and what the panel turns
    into a button label: ``build`` when this module can make the missing files, ``post`` when the
    owner's manual step is all that is left, ``create`` when the package belongs to another module.
    """
    name = store.require_platform(platform)
    wanted = str(brief_id or "").strip()
    if not wanted:
        raise DistributionError("a package needs the brief it belongs to", kind="missing_brief")
    piece = pieces.load(conn, wanted)
    env = _env(environ)
    resolved = clean_url(piece, url=url, environ=env)
    measured = contents(settings, name, brief_id=wanted, piece=piece, conn=conn, environ=env)
    row = store.get(conn, name, wanted) if conn is not None else None
    action = "post" if measured["complete"] else ("build" if measured["buildable"] else "create")
    return {
        "platform": name,
        "brief_id": piece.brief_id,
        "headline": piece.title,
        "kind": measured["kind"],
        "directory": measured["directory"],
        "complete": measured["complete"],
        "missing": measured["missing"],
        "notes": measured["notes"],
        "package": measured,
        "action": action,
        "builder": measured["builder"],
        "url_for_deck": resolved,
        "row": row,
        "row_state": str((row or {}).get("state") or ""),
        "row_disagrees": bool(row is not None and row.get("state") == "package_ready"
                              and not measured["complete"]),
        "cost_inr": 0.0,
    }


def clean_url(piece: pieces.Piece, *, url: str = "", environ: Mapping[str, str] | None = None) -> str:
    """The address a package should carry: the caller's, else the configured origin's, else ``""``.

    An explicit ``url`` wins because the owner may be posting a preview deployment. Otherwise this is
    :meth:`lexbrief.distribute.pieces.Piece.target_url` — the exported filename against the configured
    origin — so the deck's closing page and the RSS feed cannot point at different addresses for one
    brief. No origin configured means an empty string, never a guessed domain.
    """
    given = str(url or "").strip()
    if given:
        return given
    try:
        return piece.target_url(credentials.public_base(dict(environ or {})))
    except (store.DistributionError, ValueError):
        return ""


def build(
    conn: Any,
    settings: Settings,
    *,
    platform: str = "linkedin",
    brief_id: str,
    url: str = "",
    pack: str = "",
    force: bool = False,
    actor: str = "cli",
    limit: int = carousel.DEFAULT_SLIDE_LIMIT,
    template_name: str = carousel.DEFAULT_CARD_TEMPLATE,
    palette: str = templates.DEFAULT_PALETTE,
    brand: str = templates.WORDMARK,
    environ: Mapping[str, str] | None = None,
    render_svg: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Make the package and record what the disk then holds.

    Only :data:`BUILDERS` channels build here; anything else raises with the action that does build it,
    because silently returning an untouched YouTube folder as "built" is how a report starts lying.

    An existing, complete package is measured rather than remade unless ``force`` is set. That is not
    laziness: a deck is up to eight Chromium launches on an 8 GB machine
    (:func:`lexbrief.creative.render.probe`), and rebuilding a finished artifact to watch it come out
    the same is a way to lose a good file to a memory-pressure deferral.

    The row is written from the re-measurement, not from what the builder intended. A PDF that is on
    disk but does not parse, or a copy that came out short, moves the state to ``deferred`` with the
    parser's or the filesystem's own sentence as the reason. A channel with no pack at all is a missing
    dependency rather than a broken machine, so that refusal records ``deferred`` too and still raises.
    """
    name = store.require_platform(platform)
    wanted = str(brief_id or "").strip()
    if not wanted:
        raise DistributionError("a package needs the brief it belongs to", kind="missing_brief")
    piece = pieces.load(conn, wanted)
    env = _env(environ)
    if name not in BUILDERS:
        raise DistributionError(
            f"{name}: this build measures that channel's package, it does not make it."
            f" Build it through {BUILDER[name]}",
            kind="no_builder",
        )

    before = contents(settings, name, brief_id=piece.brief_id, piece=piece, conn=conn, environ=env)
    if before["complete"] and not force:
        stored = _record(
            conn,
            settings,
            name,
            piece,
            before,
            actor=actor,
            attempt=False,
            note="measured an existing package; nothing was rebuilt",
        )
        return {
            "platform": name,
            "brief_id": piece.brief_id,
            "ok": True,
            "built": False,
            "state": str(stored["state"]),
            "directory": before["directory"],
            "package": before,
            "made": None,
            "row": stored,
            "why": ALREADY[name],
            "url_for_deck": clean_url(piece, url=url, environ=env),
            "cost_inr": 0.0,
        }

    resolved = clean_url(piece, url=url, environ=env)
    try:
        if name == "linkedin":
            made = carousel.build(
                conn,
                settings,
                brief_id=piece.brief_id,
                out_dir=deck_directory(settings, piece.brief_id),
                url=resolved,
                limit=limit,
                template_name=template_name,
                palette=palette,
                brand=brand,
                render_svg=render_svg,
            )
            note = "assembled by lexbrief.distribute.carousel"
            extra: dict[str, Any] = {"engine": dict(made.get("made_by") or {})}
        else:
            made = stage_card(
                settings,
                brief_id=piece.brief_id,
                pack=pack,
                environ=env,
                force=force,
            )
            note = "card copied into the export tree by lexbrief.distribute.packages"
            extra = {"staged": list(made.get("staged") or []), "skipped": list(made.get("skipped") or [])}
    except DistributionError as exc:
        _refusal(conn, name, piece, before, exc, state="deferred", actor=actor)
        raise
    except (carousel.CarouselError, OSError) as exc:
        # A deck that never assembled is a fact about this machine, so the row says so and the caller
        # still gets the exception: a CLI that printed "package ready" after a refused build would be
        # the reason an owner shows up at LinkedIn with nothing to upload.
        _refusal(conn, name, piece, before, exc, state="failed", actor=actor)
        raise

    measured = contents(settings, name, brief_id=piece.brief_id, piece=piece, conn=conn, environ=env)
    stored = _record(
        conn,
        settings,
        name,
        piece,
        measured,
        actor=actor,
        attempt=True,
        note=note,
        extra=extra,
    )
    return {
        "platform": name,
        "brief_id": piece.brief_id,
        "ok": bool(measured["complete"]),
        "built": True,
        "state": str(stored["state"]),
        "directory": measured["directory"],
        "package": measured,
        "made": made,
        "row": stored,
        "why": (
            ("the deck was assembled and read back" if name == "linkedin" else "the card is in the"
             " export tree, waiting on the website deploy")
            if measured["complete"]
            else "the package was built but is not usable yet: " + ", ".join(measured["missing"])
        ),
        "url_for_deck": resolved,
        "cost_inr": 0.0,
    }


def _refusal(
    conn: Any,
    platform: str,
    piece: pieces.Piece,
    measured: Mapping[str, Any],
    error: Exception,
    *,
    state: str,
    actor: str,
) -> dict[str, Any]:
    """Record the row for a build that did not happen, then let the caller's exception through.

    Reaching for the disk and being refused by it is an attempt: :data:`attempts` is the number that
    tells an owner a channel is stuck rather than unused, so it counts the try, not only the success.
    """
    return store.record(
        conn,
        platform=platform,
        brief_id=piece.brief_id,
        event_id=piece.event_id,
        item_id=piece.item_id,
        state=state,
        package_path=str(dict(measured or {}).get("directory") or ""),
        error=str(error),
        verified=False,
        verify_detail="the package was never completed",
        attempt=True,
        detail={
            "kind": getattr(error, "kind", ""),
            "builder": BUILDER[platform],
            "actor": actor,
            "missing": list(dict(measured or {}).get("missing") or []),
        },
    )


def refresh(
    conn: Any,
    settings: Settings,
    *,
    platform: str,
    brief_id: str,
    actor: str = "cli",
    record: bool = True,
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Re-measure an existing package and make the ledger row agree with the disk.

    This is what runs after the owner says they moved a file, and after the panel's retention job has
    cleared a folder. Recording a measurement is not an attempt — no bytes left the machine — so
    ``attempt`` stays false and the row's ``attempts`` counter keeps meaning "times this channel
    reached out".
    """
    name = store.require_platform(platform)
    wanted = str(brief_id or "").strip()
    if not wanted:
        raise DistributionError("a package needs the brief it belongs to", kind="missing_brief")
    piece = _piece(conn, wanted)
    measured = contents(settings, name, brief_id=wanted, piece=piece, conn=conn, environ=environ)
    if not record or piece is None or conn is None:
        measured["row"] = None
        measured["recorded"] = False
        return measured
    row = _record(
        conn,
        settings,
        name,
        piece,
        measured,
        actor=actor,
        attempt=False,
        note="re-measured from disk by lexbrief.distribute.packages.refresh",
    )
    measured["row"] = row
    measured["recorded"] = True
    return measured


def _record(
    conn: Any,
    settings: Settings,
    platform: str,
    piece: pieces.Piece,
    measured: Mapping[str, Any],
    *,
    actor: str,
    attempt: bool,
    note: str,
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Write the one row a package produces, from the measurement alone.

    ``package_ready`` only when every required file is present and, for a deck, when the PDF parses.
    Anything else is ``deferred`` with the missing names as the reason — the state that means "nothing
    left this machine, and that was deliberate" (:data:`lexbrief.distribute.store.HELD_STATES`), which
    is exactly right: the owner's step is unfinished, not failed.
    """
    data = dict(measured or {})
    complete = bool(data.get("complete"))
    pdf = dict(data.get("pdf") or {})
    detail: dict[str, Any] = {
        "kind": KIND[platform],
        "directory": str(data.get("directory") or ""),
        "files": int(data.get("files") or 0),
        "bytes": int(data.get("bytes") or 0),
        "missing": list(data.get("missing") or []),
        "notes": list(data.get("notes") or []),
        "builder": BUILDER[platform],
        "buildable": platform in BUILDERS,
        "why": note,
        "actor": actor,
        "cost_inr": 0.0,
    }
    if pdf:
        detail["pdf"] = pdf
    if data.get("slides"):
        detail["slides"] = dict(data["slides"])
    if data.get("in_export"):
        detail["in_export"] = list(data["in_export"])
    if data.get("feed"):
        detail["feed"] = dict(data["feed"])
    if data.get("video"):
        detail["video"] = dict(data["video"])
    if extra:
        detail.update(dict(extra))
    verified = bool(complete and (not pdf or pdf.get("valid")))
    if pdf:
        # The parser's own sentence is the verification for a deck: it says the file opens, which is the
        # only property of the artifact that the owner cannot check without uploading it.
        evidence = str(pdf.get("detail"))
    elif complete:
        evidence = f"{detail['files']} file(s), {detail['bytes']} byte(s) measured on disk"
        staged = [entry for entry in list(data.get("in_export") or []) if entry.get("deployed")]
        if staged:
            evidence += f"; {len(staged)} card(s) in the export tree"
    else:
        evidence = "missing: " + ", ".join(detail["missing"])
    result = store.record(
        conn,
        platform=platform,
        brief_id=piece.brief_id,
        event_id=piece.event_id,
        item_id=piece.item_id,
        state="package_ready" if complete else "deferred",
        package_path=str(data.get("directory") or ""),
        verified=verified,
        verify_detail=evidence,
        error="" if complete else "package incomplete: " + ", ".join(detail["missing"]),
        attempt=attempt,
        detail=detail,
    )
    return dict(result.get("row") or {})


def status(
    conn: Any,
    settings: Settings,
    *,
    brief_id: str,
    url: str = "",
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Every channel's package for one brief — the "what do I still have to post" answer.

    Read-only, and deliberately tolerant: a brief that is not shippable still gets its folders measured,
    because an owner asking what exists should not be refused because the brief is unapproved. The
    approval state is reported as its own line instead.
    """
    wanted = str(brief_id or "").strip()
    if not wanted:
        raise DistributionError("a package listing needs the brief it belongs to", kind="missing_brief")
    piece = _piece(conn, wanted)
    env = _env(environ)
    rows: list[dict[str, Any]] = []
    for name in store.PLATFORMS:
        measured = contents(settings, name, brief_id=wanted, piece=piece, conn=conn, environ=env)
        row = store.get(conn, name, wanted) if conn is not None else None
        rows.append(
            {
                "platform": name,
                "kind": measured["kind"],
                "directory": measured["directory"],
                "exists": measured["exists"],
                "complete": measured["complete"],
                "missing": measured["missing"],
                "files": measured["files"],
                "bytes": measured["bytes"],
                "notes": measured["notes"],
                "buildable": measured["buildable"],
                "builder": measured["builder"],
                "row_state": str((row or {}).get("state") or ""),
                "stale_row": bool(
                    row is not None
                    and str(row.get("state") or "") == "package_ready"
                    and not measured["complete"]
                ),
            }
        )
    ready = [row["platform"] for row in rows if row["complete"]]
    return {
        "brief_id": wanted,
        "headline": piece.title if piece is not None else "",
        "shipable": bool(piece is not None and piece.shipable),
        "why": (
            ""
            if piece is not None
            else "this brief is not in the database, so no package can be named for it"
        ),
        "url": clean_url(piece, url=url, environ=env) if piece is not None else "",
        "channels": rows,
        "ready": ready,
        "outstanding": [row["platform"] for row in rows if not row["complete"]],
        "cost_inr": 0.0,
    }


def steps(
    conn: Any,
    settings: Settings,
    *,
    platform: str,
    brief_id: str,
    environ: Mapping[str, str] | None = None,
) -> list[str]:
    """What the owner does next, from the facts this module measured rather than from a template.

    Five lines that describe a package which is not there are worse than no lines, so an incomplete
    package says what is missing first. Every path printed is one :func:`contents` confirmed exists.
    """
    name = store.require_platform(platform)
    wanted = str(brief_id or "").strip()
    piece = _piece(conn, wanted)
    measured = contents(settings, name, brief_id=wanted, piece=piece, conn=conn, environ=environ)
    lines: list[str] = [f"{name} package — {KIND[name]}"]
    if not measured["exists"]:
        lines.append(
            f"nothing to post yet: {measured['why']}"
            if measured["buildable"]
            else f"nothing to post yet — build it through {measured['builder']}"
        )
        return lines
    lines.append(f"folder: {measured['directory']}")
    lines.append(f"{measured['files']} file(s), {measured['bytes']} byte(s) on disk")
    if not measured["complete"]:
        lines.append("incomplete, missing: " + ", ".join(measured["missing"]))
        # "run build" is only honest when build can make the thing that is missing. Instagram's card is
        # chosen on the panel, and a pack with no card is a pack build refuses to stage, so the line has
        # to name the step that produces it rather than send the owner to a command that errors.
        unstaged = {
            str(entry.get("relative") or "")
            for entry in list(measured.get("in_export") or [])
            if not entry.get("deployed")
        }
        makers = set(MADE_BY_BUILD.get(name, ())) | unstaged
        outside = [part for part in measured["missing"] if part not in makers]
        if measured["buildable"] and outside:
            lines.append(f"{', '.join(outside)} — not this module's to make: {measured['builder']}")
            if name == "instagram":
                lines.append(
                    "once the pack has its card, lexbrief.distribute.packages.build copies it into the"
                    " export tree — that copy, not the pack folder, is what Instagram fetches"
                )
        elif measured["buildable"]:
            lines.append("rebuild it with lexbrief.distribute.packages.build (or --force)")
        else:
            lines.append(f"finish it with {measured['builder']}")
        for note in measured["notes"]:
            lines.append(f"note: {note}")
        return lines

    if name == "linkedin":
        pdf = dict(measured.get("pdf") or {})
        slides = dict(measured.get("slides") or {})
        lines.append(
            "upload carousel.pdf as a LinkedIn document post"
            + (f" — {pdf.get('pages')} page(s), verified to parse" if pdf.get("valid") else "")
        )
        if slides:
            lines.append(
                f"{slides.get('image_slides', 0)} page(s) drawn by the graphics engine,"
                f" {slides.get('text_slides', 0)} laid out as text"
            )
        lines.append("paste the per-page alternative text from alt.txt into the post body")
        if measured.get("pack"):
            lines.append("slides.json beside it is the manifest; deleting the folder removes the deck")
    elif name == "instagram":
        lines.append("attach the card in ready/, then paste ready/caption.txt and ready/hashtags.txt")
        staged = [entry for entry in list(measured.get("in_export") or []) if entry.get("deployed")]
        if staged:
            lines.append(
                f"the card is also staged at {staged[0].get('relative')} inside the export tree, so the"
                " website deploy publishes the address the API route needs — staging is not publishing"
            )
    elif name == "youtube":
        lines.append("record from ready/script.md, then copy titles.txt, description.txt and tags.txt")
        video = dict(measured.get("video") or {})
        lines.append(
            f"video.mp4 is present ({video.get('bytes')} bytes)"
            if video.get("file")
            else "no video.mp4 in the pack folder yet — the upload adapter refuses without it"
        )
    elif name == "website":
        export = dict(measured.get("export") or {})
        lines.append(
            f"{export.get('file')} is in the export tree; the deploy step uploads the whole folder"
        )
        inventory = dict(measured.get("inventory") or {})
        lines.append(
            f"the tree holds {inventory.get('files', 0)} file(s),"
            f" {inventory.get('bytes', 0)} byte(s) — the free-tier budget in the provider notes"
        )
    else:
        feed = dict(measured.get("feed") or {})
        lines.append(
            f"feed.xml is in the export tree ({feed.get('bytes')} bytes) and lists this brief;"
            " the website deploy uploads it"
        )
    if name in BUILDERS:
        lines.append("cost: 0.00 INR")
    else:
        lines.append(f"made by: {measured['builder']}")
    return lines


# ------------------------------------------------------------------------------------ reporting


def render_markdown(payload: Mapping[str, Any]) -> list[str]:
    """A package listing, or one plan, in the words the ledger and the disk agreed on.

    Takes :func:`status`'s output or a single :func:`contents`/plan mapping, because the panel shows one
    brief's whole set and the CLI shows one channel's folder.
    """
    data = dict(payload or {})
    if "channels" in data:
        return _render_status(data)
    if "package" in data:
        return _render_plan(data)
    return _render_package(data)


def _render_status(data: Mapping[str, Any]) -> list[str]:
    lines = [
        f"**packages for {data.get('brief_id')}**"
        + (f" — {clean_text(data.get('headline'), 90)}" if data.get("headline") else ""),
    ]
    if not data.get("shipable"):
        lines.append(
            "- this brief is not approved-and-exported, so these folders are drafts: "
            + str(data.get("why") or "the piece is not shippable")
        )
    if data.get("url"):
        lines.append(f"- the address a package carries: {data['url']}")
    for row in data.get("channels") or []:
        entry = dict(row or {})
        mark = "ready" if entry.get("complete") else "incomplete"
        lines.append(
            f"- {entry.get('platform')}: {mark} · {int(entry.get('files') or 0)} file(s),"
            f" {int(entry.get('bytes') or 0)} byte(s) · {entry.get('directory') or '—'}"
        )
        if entry.get("stale_row"):
            lines.append("    · the row says package_ready but the files do not — run refresh")
        for note in entry.get("notes") or []:
            lines.append(f"    · {note}")
    ready = list(data.get("ready") or [])
    lines.append(
        "- ready to post: " + (", ".join(ready) if ready else "nothing yet")
    )
    lines.append("- cost: 0.00 INR")
    return lines


def _render_plan(data: Mapping[str, Any]) -> list[str]:
    package = dict(data.get("package") or {})
    lines = [
        f"**{data.get('platform')} package** — {data.get('kind')}",
        f"- folder: {data.get('directory') or '—'}",
        f"- action: {data.get('action')}",
        f"- state: {'complete' if data.get('complete') else 'incomplete'}"
        + (f", missing {', '.join(data.get('missing') or [])}" if data.get("missing") else ""),
        f"- files: {int(package.get('files') or 0)}, {int(package.get('bytes') or 0)} bytes",
        f"- ledger row: {data.get('row_state') or 'none'}"
        + (" (says package_ready; the disk disagrees)" if data.get("row_disagrees") else ""),
        f"- built by: {data.get('builder')}",
    ]
    for note in data.get("notes") or []:
        lines.append(f"- note: {note}")
    lines.append("- cost: 0.00 INR")
    return lines


def _render_package(data: Mapping[str, Any]) -> list[str]:
    lines = [
        f"**{data.get('platform')} package** — {data.get('kind')}",
        f"- folder: {data.get('directory') or '—'}"
        + ("" if data.get("exists") else f" (not there: {data.get('why')})"),
        f"- files: {int(data.get('files') or 0)}, {int(data.get('bytes') or 0)} bytes",
        f"- state: {'complete' if data.get('complete') else 'incomplete'}",
    ]
    for entry in data.get("entries") or []:
        item = dict(entry or {})
        lines.append(
            f"    · {item.get('pattern')}: "
            + (f"{', '.join(item.get('files') or [])} ({item.get('bytes')} bytes)"
               if item.get("present")
               else "missing")
        )
    pdf = dict(data.get("pdf") or {})
    if pdf:
        lines.append(
            f"- pdf read back: {'parses' if pdf.get('valid') else 'does not parse'}"
            f" — {pdf.get('pages', 0)} page(s): {pdf.get('detail')}"
        )
    for note in data.get("notes") or []:
        lines.append(f"- note: {note}")
    return lines
