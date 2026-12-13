"""Look at and drive the creative layer from the command line.

    .venv\\Scripts\\python.exe scripts\\creative.py probe
    .venv\\Scripts\\python.exe scripts\\creative.py templates
    .venv\\Scripts\\python.exe scripts\\creative.py plan --brief brf_xxxxxxxxxxxx
    .venv\\Scripts\\python.exe scripts\\creative.py make --brief brf_xxxxxxxxxxxx
    .venv\\Scripts\\python.exe scripts\\creative.py make --item itm_xxxxxxxxxxxx --apply
    .venv\\Scripts\\python.exe scripts\\creative.py gallery --item itm_xxxxxxxxxxxx --out data\\gallery.md
    .venv\\Scripts\\python.exe scripts\\creative.py library
    .venv\\Scripts\\python.exe scripts\\creative.py show --asset ast_xxxxxxxxxxxxxxxx
    .venv\\Scripts\\python.exe scripts\\creative.py select --asset ast_xxxxxxxxxxxxxxxx
    .venv\\Scripts\\python.exe scripts\\creative.py review --asset ast_xxxxxxxxxxxxxxxx --licence "own photo"
    .venv\\Scripts\\python.exe scripts\\creative.py note --asset ast_xxxxxxxxxxxxxxxx --error "re-shoot needed"
    .venv\\Scripts\\python.exe scripts\\creative.py verify
    .venv\\Scripts\\python.exe scripts\\creative.py incoming
    .venv\\Scripts\\python.exe scripts\\creative.py incoming --apply
    .venv\\Scripts\\python.exe scripts\\creative.py prune --older-than-days 30 --keep-per-item 2
    .venv\\Scripts\\python.exe scripts\\creative.py flux-probe
    .venv\\Scripts\\python.exe scripts\\creative.py flux --item itm_xxx --prompt "a courthouse at dusk"

What the commands are: ``probe``/``templates``/``plan``/``library``/``show``/``verify``/``incoming``/
``prune``/``flux-probe`` read and report. ``make --apply``, ``select``, ``review``, ``note``,
``incoming --apply``, ``prune --apply`` and ``flux --apply`` change things. The four that touch the
disk outside the database (``make``, ``incoming``, ``prune``, ``flux``) are dry runs unless told
otherwise, and every one of them takes a verified database backup first, the way ``seo.py``,
``evidence.py`` and ``content.py`` do.

What this script never does: call the language model. Cards are drawn from words already stored in
``briefs`` and ``content_versions``, so generating pictures here cannot take the single inference
slot or the RAM behind it. And nothing publishes: at most this writes a file into ``data/media`` and
selects it for an item, which the ready-to-post pack then reads.

``flux`` is the only command that reaches the internet. It is off by default in two senses — it
needs ``--apply`` to actually ask the Space, and it needs ``HF_TOKEN`` to be set in the environment
at call time. The token is never stored, logged or printed. A Hugging Face free account is capped at
a daily ZeroGPU allocation, so an unbounded loop of ``flux`` calls is not this platform's use of the
quota; one deliberate call per image is.

Exit codes: ``0`` the command did what it was told; ``1`` it ran and the answer was no (a failed
render, a blocked selection, a refused generation); ``2`` it could not be carried out as typed
(unknown asset, unknown template, missing identifier).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lexbrief import policy  # noqa: E402
from lexbrief.backup import backup_database  # noqa: E402
from lexbrief.config import Settings  # noqa: E402
from lexbrief.creative import library, render, studio, templates  # noqa: E402
from lexbrief.providers import flux, registry as provider_registry  # noqa: E402
from lexbrief.providers.checks import ProbeEnvironment, check_all  # noqa: E402
from lexbrief.storage.repo import connect  # noqa: E402

EXIT_OK = 0
EXIT_NO = 1
EXIT_USAGE = 2


def _configure_console() -> None:
    """Keep ₹, en-dashes and the → arrows printable from a cp1252 console."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (LookupError, ValueError, OSError):
            pass


def _note(args: argparse.Namespace, message: str) -> None:
    """A progress line that must not corrupt ``--json`` on stdout."""
    print(message, file=sys.stderr if getattr(args, "json", False) else sys.stdout)


def _emit(args: argparse.Namespace, payload: object, text: str) -> None:
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, ensure_ascii=False, default=str))
    else:
        print(text)


def _backup_or_refuse(
    args: argparse.Namespace, settings: Settings, *, reason: str, verb: str
) -> int | None:
    """Snapshot the database before anything writes, or hand back the refusal code."""
    try:
        path = backup_database(settings, reason=reason)
    except Exception as exc:  # noqa: BLE001 - refusing to write is the correct outcome
        print(f"backup failed, refusing to {verb}: {exc}", file=sys.stderr)
        return EXIT_NO
    _note(args, f"backup: {path.name}")
    return None


def _resolve_item(conn, args) -> str:  # noqa: ANN001 - sqlite3.Connection
    item = str(getattr(args, "item", "") or "")
    if item:
        return item
    brief = str(getattr(args, "brief", "") or "")
    if not brief:
        return ""
    row = conn.execute(
        "SELECT item_id FROM content_items WHERE brief_id = ?", (brief,)
    ).fetchone() or conn.execute(
        "SELECT i.item_id FROM content_items i JOIN briefs b ON b.event_id = i.event_id"
        " WHERE b.brief_id = ?",
        (brief,),
    ).fetchone()
    return str(row[0]) if row else ""


def _names(args: argparse.Namespace) -> list[str] | None:
    raw = str(getattr(args, "templates", "") or "").strip()
    if not raw:
        return None
    parts = [chunk.strip() for chunk in raw.replace(" ", ",").split(",") if chunk.strip()]
    return parts or None


# -- commands ---------------------------------------------------------------


def _cmd_probe(conn, args, settings: Settings) -> int:  # noqa: ANN001
    if args.check:
        # The table holds the last observation, which may predate this code. Re-observing is a
        # deliberate act (``--check``) rather than a side effect of asking a question, and it is
        # the same ``check_all`` the provider script runs, so both say the same thing.
        results = check_all(
            env=ProbeEnvironment.for_settings(settings), allow_network=bool(args.remote)
        )
        provider_registry.ProviderRegistry(conn).apply_checks(results)
        conn.commit()
        _note(args, f"re-observed {len(results)} route(s)")
    facts = render.probe(settings=settings)
    rows = provider_registry.ProviderRegistry(conn).rows(capability="image")
    payload = {"engine": facts, "image_providers": rows, "cost_inr": 0.0}
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False, default=str))
        return EXIT_OK
    print("Rendering engine on this machine")
    print(f"  engine      {facts.get('engine')}")
    print(f"  available   {'yes' if facts.get('available') else 'no'}")
    print(f"  playwright  {'importable' if facts.get('playwright') else 'not installed'}")
    if facts.get("browser_exe"):
        print(f"  browser     {facts.get('browser_exe')}")
    if facts.get("free_mb") is not None:
        print(
            f"  memory      {round(facts['free_mb'])} MB free, floor "
            f"{facts.get('min_free_mb')} MB"
        )
    print(f"  detail      {facts.get('detail')}")
    print(f"  cost        ₹{facts.get('cost_inr', 0.0):.2f}")
    print("\nImage routes (what a real check observed, not what is possible in principle)")
    for row in rows:
        print(f"  {row['provider_id']:18} {row['state']:26} {str(row['detail'])[:96]}")
    if not rows:
        print("  none yet — run scripts\\providers.cmd to observe them.")
    if not args.check:
        print(
            "\nThose are the last recorded observations, not a fresh measurement. --check re-runs"
            " them (add --remote to ask a free route about itself), which is what a route's state"
            " is supposed to mean."
        )
    return EXIT_OK if facts.get("available") else EXIT_NO


def _cmd_templates(conn, args, settings: Settings) -> int:  # noqa: ANN001
    rows = [tpl.as_dict() for tpl in templates.TEMPLATES]
    for row in rows:
        row["role"] = studio.ROLE_BY_TEMPLATE.get(row["id"], "other")
    if args.json:
        print(json.dumps({"templates": rows}, indent=2, ensure_ascii=False))
        return EXIT_OK
    print(f"{len(rows)} card template(s), all drawn by local code from stored text:\n")
    for row in rows:
        print(f"  {row['id']:8} {row['label']:22} {row['width']}x{row['height']}")
        print(f"           role {row['role']} · slots {', '.join(row['slots'])}")
        print(f"           {row['purpose']}")
    print("\nEvery card fits its text by shrinking it or dropping a slot, and says which it did.")
    return EXIT_OK


def _cmd_plan(conn, args, settings: Settings) -> int:  # noqa: ANN001
    item_id = _resolve_item(conn, args)
    data = studio.plan_cards(
        conn,
        item_id=item_id or args.item,
        brief_id=args.brief,
        template_names=_names(args),
        settings=settings,
        scale=float(args.scale),
    )
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
        return EXIT_OK
    piece = data["item"]
    print(f"Cards for {piece.get('item_id') or '(no item)'} — {str(piece.get('headline'))[:70]}")
    print(f"  kind      {piece.get('kind')} · state {piece.get('state')}")
    print(f"  sources   {piece.get('source_line') or 'none recorded'}")
    print(f"  media     {data['media_root']}")
    engine = data["engine"]
    print(f"  engine    {'ready' if engine.get('available') else 'not ready'}: {engine.get('detail')}")
    print()
    for card in data["cards"]:
        print(f"  {card['template']:8} {str(card.get('pixels', '')):11} {card.get('role'):9} {card['status']}")
        if card.get("detail"):
            print(f"           {card['detail']}")
        if card.get("used"):
            print(f"           used    {', '.join(card['used'])}")
        if card.get("omitted"):
            print(f"           omitted {', '.join(card['omitted'])}")
        if card.get("registered"):
            print(f"           row     {card['asset_id']}{' (selected)' if card.get('selected') else ''}")
    print("\nNothing was written and no file was opened for writing. make --apply does that.")
    return EXIT_OK


def _cmd_make(conn, args, settings: Settings) -> int:  # noqa: ANN001
    apply = bool(args.apply)
    if apply:
        refused = _backup_or_refuse(args, settings, reason="before-creative-make", verb="render cards")
        if refused is not None:
            return refused
    data = studio.make_cards(
        conn,
        item_id=_resolve_item(conn, args) or args.item,
        brief_id=args.brief,
        template_names=_names(args),
        settings=settings,
        apply=apply,
        scale=float(args.scale),
        select=not args.no_select,
        timeout_ms=float(args.timeout_ms),
    )
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
    else:
        print(studio.render_report(data))
        if not apply:
            print("\ndry run: nothing was rendered. Add --apply to write the files.")
    if args.gallery:
        sheet = studio.render_gallery(data)
        target = Path(args.gallery)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(sheet, encoding="utf-8")
        _note(args, f"gallery: {target}")
    if apply and data.get("failed"):
        return EXIT_NO
    return EXIT_OK


def _cmd_gallery(conn, args, settings: Settings) -> int:  # noqa: ANN001
    plan = studio.plan_cards(
        conn,
        item_id=_resolve_item(conn, args) or args.item,
        brief_id=args.brief,
        template_names=_names(args),
        settings=settings,
    )
    sheet = studio.render_gallery(plan)
    if args.out:
        target = Path(args.out)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(sheet, encoding="utf-8")
        print(f"written: {target}")
        return EXIT_OK
    print(sheet, end="")
    return EXIT_OK


def _cmd_library(conn, args, settings: Settings) -> int:  # noqa: ANN001
    data = library.summary(conn, settings=settings, item_id=args.item or "")
    text = library.render_summary(data)
    if args.markdown:
        Path(args.markdown).write_text(text, encoding="utf-8")
        _note(args, f"written: {args.markdown}")
    _emit(args, data, text)
    return EXIT_OK


def _cmd_show(conn, args, settings: Settings) -> int:  # noqa: ANN001
    asset = library.get_asset(conn, args.asset)
    if asset is None:
        print(f"no media row {args.asset}", file=sys.stderr)
        return EXIT_USAGE
    payload = dict(asset)
    payload["similar"] = [
        {"asset_id": row["asset_id"], "item_id": row["item_id"], "role": row["role"]}
        for row in library.find_by_hash(conn, str(asset.get("sha256") or ""))
        if row["asset_id"] != asset["asset_id"]
    ]
    _emit(args, payload, library.render_markdown(asset))
    return EXIT_OK


def _cmd_select(conn, args, settings: Settings) -> int:  # noqa: ANN001
    refused = _backup_or_refuse(args, settings, reason="before-creative-select", verb="select an asset")
    if refused is not None:
        return refused
    try:
        outcome = library.select_asset(conn, args.asset, reason=args.reason)
    except library.LibraryError as exc:
        print(f"not selected: {exc}", file=sys.stderr)
        return EXIT_NO
    if args.json:
        print(json.dumps(outcome, indent=2, ensure_ascii=False, default=str))
        return EXIT_OK
    print(f"{outcome['asset_id']} is now the {outcome['role']} asset for {outcome['item_id']}.")
    for row in outcome.get("cleared") or []:
        print(f"  deselected {row}")
    print("Selection is what a ready pack reads; nothing was published or uploaded.")
    return EXIT_OK


def _cmd_review(conn, args, settings: Settings) -> int:  # noqa: ANN001
    refused = _backup_or_refuse(args, settings, reason="before-creative-review", verb="record a rights review")
    if refused is not None:
        return refused
    try:
        row = library.mark_reviewed(
            conn,
            args.asset,
            reviewed=not args.unmark,
            licence=args.licence or None,
            licence_url=args.url or None,
            attribution=args.attribution or None,
        )
    except library.LibraryError as exc:
        print(f"not reviewed: {exc}", file=sys.stderr)
        return EXIT_NO
    _emit(args, row, library.render_markdown(row))
    return EXIT_OK


def _cmd_note(conn, args, settings: Settings) -> int:  # noqa: ANN001
    refused = _backup_or_refuse(args, settings, reason="before-creative-note", verb="correct a media row")
    if refused is not None:
        return refused
    try:
        row = library.update_note(
            conn,
            args.asset,
            prompt=args.prompt or None,
            error=args.error or None,
            status=args.status or None,
            provider_state=args.provider_state or None,
            model=args.model or None,
        )
    except library.LibraryError as exc:
        print(f"not updated: {exc}", file=sys.stderr)
        return EXIT_NO
    _emit(args, row, library.render_markdown(row))
    return EXIT_OK


def _cmd_verify(conn, args, settings: Settings) -> int:  # noqa: ANN001
    if args.repair:
        refused = _backup_or_refuse(args, settings, reason="before-creative-verify", verb="repair media rows")
        if refused is not None:
            return refused
    data = library.verify(
        conn, item_id=args.item or "", settings=settings, repair=bool(args.repair)
    )
    text_lines = [
        f"Media library verification over {data['checked']} row(s)",
        f"  root     {data['media_root']}",
        f"  repaired {data.get('repaired', 0)} row(s)" if args.repair else "",
    ]
    counts = data.get("counts") or {}
    findings = [row for row in data.get("findings") or [] if isinstance(row, dict)]
    text_lines.append(
        "  findings " + (", ".join(f"{code}={n}" for code, n in sorted(counts.items()) if n) or "none")
    )
    for finding in findings[:40]:
        text_lines.append(
            f"    {finding.get('code'):22} {finding.get('asset_id')} {str(finding.get('detail'))[:90]}"
        )
    if not findings:
        text_lines.append("    every row's file exists, measures the same size and stays inside the media root")
    _emit(args, data, "\n".join(line for line in text_lines if line))
    return EXIT_NO if findings else EXIT_OK


def _cmd_incoming(conn, args, settings: Settings) -> int:  # noqa: ANN001
    untracked = library.untracked_files(conn, settings=settings, limit=int(args.limit))
    if args.apply:
        refused = _backup_or_refuse(args, settings, reason="before-creative-incoming", verb="adopt files")
        if refused is not None:
            return refused
    adoption = library.adopt_incoming(
        conn,
        settings=settings,
        item_id=args.item or "",
        role=args.role,
        apply=bool(args.apply),
    )
    payload = {"untracked": untracked, "adopt": adoption}
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False, default=str))
        return EXIT_OK
    print(f"Files under {untracked.get('root')} that no row describes: {untracked.get('count', 0)}")
    for row in untracked.get("files") or []:
        print(f"  {row.get('path')}  {row.get('bytes')} bytes")
    if untracked.get("note"):
        print(f"  note: {untracked['note']}")
    print(f"\n{library.INCOMING} folders: {'adopted' if adoption['applied'] else 'would adopt'} "
          f"{adoption.get('planned_count', 0)} file(s) as role '{args.role}'")
    for row in adoption.get("planned") or []:
        print(f"  {row.get('from')} → {row.get('asset_id')} [{row.get('role')}]")
    for note in adoption.get("errors") or []:
        print(f"  refused: {note}")
    if not adoption["applied"]:
        print("\ndry run: add --apply to move them into their addressed paths.")
    planned = adoption.get("planned") or []
    if len(planned) == 1:
        # One file, one id: print the two commands with that id in them rather than a placeholder the
        # owner has to copy around.
        only = str(planned[0].get("asset_id") or "")
        print(
            f"\nnext: scripts\\creative.cmd review --asset {only} --licence <terms>,"
            f" then scripts\\creative.cmd select --asset {only}."
        )
    elif planned:
        print(
            "\nnext: scripts\\creative.cmd review --asset <asset_id> --licence <terms>,"
            " then scripts\\creative.cmd select --asset <asset_id> — one pair per id above."
        )
    return EXIT_OK


def _cmd_prune(conn, args, settings: Settings) -> int:  # noqa: ANN001
    if not args.older_than_days and not args.keep_per_item:
        print(
            "prune needs a bound: --older-than-days N, --keep-per-item N, or both.\n"
            "With neither, 'unused assets' would mean every asset, and the library will not "
            "offer that as a one-keystroke mistake.",
            file=sys.stderr,
        )
        return EXIT_USAGE
    if args.apply:
        refused = _backup_or_refuse(args, settings, reason="before-creative-prune", verb="delete media")
        if refused is not None:
            return refused
    data = library.prune_assets(
        conn,
        settings=settings,
        older_than_days=int(args.older_than_days),
        keep_per_item=int(args.keep_per_item),
        keep_selected=not args.include_selected,
        dry_run=not args.apply,
    )
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
        return EXIT_OK
    verb = "deleting" if data.get("applied") else "would delete"
    kept = data.get("kept") or {}
    print(f"Assets {verb}: {len(data.get('candidates') or [])}")
    total = sum(int(row.get("bytes") or 0) for row in data.get("candidates") or [])
    print(f"  space     {total / 1_048_576:.1f} MB")
    print(
        "  kept      "
        + ", ".join(f"{key}={value}" for key, value in sorted(kept.items()))
        + " row(s) protected"
    )
    if data.get("detail"):
        print(f"  note      {data['detail']}")
    for row in (data.get("candidates") or [])[:40]:
        print(
            f"  {row['asset_id']} {row['item_id'] or '(unbound)'} {row['role']} "
            f"{int(row.get('bytes') or 0) // 1024} KB {row.get('created_at', '')}"
        )
    if not data.get("applied"):
        print("\ndry run: nothing was deleted. Add --apply, and the database is backed up first.")
    return EXIT_OK


def _cmd_flux_probe(conn, args, settings: Settings) -> int:  # noqa: ANN001
    shape = flux.read_shape(token=flux.token_value(), with_licence=not args.no_licence)
    payload = {**shape, "drift": flux.compare_shape(shape), "token_present": flux.token_present()}
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False, default=str))
    else:
        print(flux.render_shape_report(shape))
        print(f"Token      : {'set in the environment' if flux.token_present() else 'NOT set'}")
        if not args.no_licence:
            print(f"           : (read from {flux.TOKEN_VARIABLES[0]} at call time, never stored)")
    return EXIT_OK if shape.get("ok") else EXIT_NO


def _cmd_flux(conn, args, settings: Settings) -> int:  # noqa: ANN001
    prompt = str(args.prompt or "").strip()
    if not prompt:
        print("flux needs --prompt. Nothing was asked of the Space.", file=sys.stderr)
        return EXIT_USAGE
    item_id = _resolve_item(conn, args)
    if not args.apply:
        print("This would ask the Hugging Face Space for one image. It has not been asked.")
        print(f"  prompt : {prompt[:200]}")
        print(f"  size   : {args.width}x{args.height} at {args.steps} steps"
              f" · seed {'random' if args.seed is None else args.seed}")
        print(f"  item   : {item_id or '(none — the file would not be filed in the library)'}")
        print(f"  role   : {args.role}")
        print(f"  token  : {'present' if flux.token_present() else 'NOT set — the call would stop here'}")
        print(f"  quota  : {flux.quota_text()}")
        print("\nNothing was sent, so no GPU minutes were spent. Add --apply to make the call.")
        return EXIT_OK
    refused = _backup_or_refuse(args, settings, reason="before-creative-flux", verb="generate an image")
    if refused is not None:
        return refused
    result = flux.generate(
        prompt,
        conn=conn if item_id else None,
        item_id=item_id,
        role=args.role,
        settings=settings,
        width=int(args.width),
        height=int(args.height),
        steps=int(args.steps),
        seed=args.seed,
        randomize=args.seed is None,
        allow_anonymous=bool(args.anonymous),
        require_registry=not args.skip_registry,
        save_dir=args.out or "",
        select=bool(args.select),
        timeout=float(args.timeout),
    )
    if args.json:
        print(json.dumps(result.as_dict(), indent=2, ensure_ascii=False, default=str))
    else:
        print(flux.render_report(result))
    return EXIT_OK if result.ok else EXIT_NO


HANDLERS = {
    "probe": _cmd_probe,
    "templates": _cmd_templates,
    "plan": _cmd_plan,
    "make": _cmd_make,
    "gallery": _cmd_gallery,
    "library": _cmd_library,
    "show": _cmd_show,
    "select": _cmd_select,
    "review": _cmd_review,
    "note": _cmd_note,
    "verify": _cmd_verify,
    "incoming": _cmd_incoming,
    "prune": _cmd_prune,
    "flux-probe": _cmd_flux_probe,
    "flux": _cmd_flux,
}


def _target(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--item", default="", help="content item id")
    parser.add_argument("--brief", default="", help="brief id (resolved to its content item)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="creative",
        description="LexBrief creative layer: card templates, the media library, image providers.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    probe = sub.add_parser("probe", help="what this machine can render, and what the routes observed")
    probe.add_argument(
        "--check",
        action="store_true",
        help="re-observe every route first, instead of reading the last recorded state",
    )
    probe.add_argument(
        "--remote", action="store_true", help="with --check, also ask a free route about itself"
    )
    probe.add_argument("--json", action="store_true")

    tpl = sub.add_parser("templates", help="the card templates and the slots each one uses")
    tpl.add_argument("--json", action="store_true")

    plan = sub.add_parser("plan", help="what would be made for one piece, without making it")
    _target(plan)
    plan.add_argument("--templates", default="", help="comma-separated template ids")
    plan.add_argument("--scale", type=float, default=1.0)
    plan.add_argument("--json", action="store_true")

    make = sub.add_parser("make", help="render the cards (dry-run unless --apply)")
    _target(make)
    make.add_argument("--templates", default="")
    make.add_argument("--scale", type=float, default=1.0)
    make.add_argument("--timeout-ms", type=float, default=15000.0)
    make.add_argument("--no-select", action="store_true", help="leave an empty role empty")
    make.add_argument("--gallery", metavar="PATH", help="also write the Markdown contact sheet")
    make.add_argument("--apply", action="store_true")
    make.add_argument("--json", action="store_true")

    gallery = sub.add_parser("gallery", help="the Markdown contact sheet of one item's cards")
    _target(gallery)
    gallery.add_argument("--templates", default="")
    gallery.add_argument("--out", metavar="PATH", help="where to write it (else stdout)")
    gallery.add_argument("--json", action="store_true")

    lib = sub.add_parser("library", help="the whole media library on one screen")
    lib.add_argument("--item", default="")
    lib.add_argument("--markdown", metavar="PATH")
    lib.add_argument("--json", action="store_true")

    show = sub.add_parser("show", help="one asset, with the facts measured from its file")
    show.add_argument("--asset", required=True)
    show.add_argument("--json", action="store_true")

    select = sub.add_parser("select", help="make one asset the chosen one for its item and role")
    select.add_argument("--asset", required=True)
    select.add_argument("--reason", default="")
    select.add_argument("--json", action="store_true")

    review = sub.add_parser("review", help="record the owner's rights decision on an asset")
    review.add_argument("--asset", required=True)
    review.add_argument("--licence", default="")
    review.add_argument("--url", default="", help="where the licence is written")
    review.add_argument("--attribution", default="")
    review.add_argument("--unmark", action="store_true", help="put it back in the queue")
    review.add_argument("--json", action="store_true")

    note = sub.add_parser("note", help="correct one field of an asset row")
    note.add_argument("--asset", required=True)
    note.add_argument("--prompt", default="")
    note.add_argument("--error", default="")
    note.add_argument("--status", default="")
    note.add_argument("--provider-state", dest="provider_state", default="")
    note.add_argument("--model", default="")
    note.add_argument("--json", action="store_true")

    verify = sub.add_parser("verify", help="compare every row with the file it claims")
    verify.add_argument("--item", default="")
    verify.add_argument("--repair", action="store_true", help="re-measure the rows that drifted")
    verify.add_argument("--json", action="store_true")

    incoming = sub.add_parser(
        "incoming", help="files the owner dropped in, and adopting them (dry-run unless --apply)"
    )
    incoming.add_argument("--item", default="")
    incoming.add_argument("--role", default="featured")
    incoming.add_argument("--limit", type=int, default=50)
    incoming.add_argument("--apply", action="store_true")
    incoming.add_argument("--json", action="store_true")

    prune = sub.add_parser("prune", help="retention: old or surplus assets (dry-run unless --apply)")
    prune.add_argument("--older-than-days", type=int, default=0)
    prune.add_argument("--keep-per-item", type=int, default=0)
    prune.add_argument("--include-selected", action="store_true", help="do not protect selected rows")
    prune.add_argument("--apply", action="store_true")
    prune.add_argument("--json", action="store_true")

    flux_probe = sub.add_parser("flux-probe", help="ask the FLUX Space what API it actually has")
    flux_probe.add_argument("--no-licence", action="store_true", help="skip the hub metadata read")
    flux_probe.add_argument("--json", action="store_true")

    flux_cmd = sub.add_parser("flux", help="one image from FLUX.1 Schnell (dry-run unless --apply)")
    _target(flux_cmd)
    flux_cmd.add_argument("--prompt", required=True)
    flux_cmd.add_argument("--role", default="featured")
    flux_cmd.add_argument("--width", type=int, default=1024)
    flux_cmd.add_argument("--height", type=int, default=1024)
    flux_cmd.add_argument("--steps", type=int, default=4)
    flux_cmd.add_argument("--seed", type=int, default=None)
    flux_cmd.add_argument("--out", metavar="DIR", help="also keep the file here")
    flux_cmd.add_argument("--select", action="store_true", help="make it the asset for its role")
    flux_cmd.add_argument("--anonymous", action="store_true", help="ask without a token (2-minute cap)")
    flux_cmd.add_argument("--skip-registry", action="store_true", help="do not consult the provider table")
    flux_cmd.add_argument("--timeout", type=float, default=flux.DEFAULT_TIMEOUT)
    flux_cmd.add_argument("--apply", action="store_true")
    flux_cmd.add_argument("--json", action="store_true")

    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_console()
    args = build_parser().parse_args(argv)
    settings = Settings.from_env()
    connection = connect(settings.database_file)
    try:
        return HANDLERS[args.command](connection, args, settings)
    except (library.LibraryError, studio.StudioError, templates.TemplateError) as exc:
        print(f"creative: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except policy.PolicyViolation as exc:
        print(f"creative: refused by the zero-cost policy — {exc}", file=sys.stderr)
        return EXIT_NO
    except flux.FluxError as exc:
        print(f"flux: {exc}", file=sys.stderr)
        return EXIT_NO
    except Exception as exc:  # noqa: BLE001 - a CLI should print one clean line, not a traceback
        if getattr(args, "json", False):
            print(json.dumps({"error": str(exc)}, indent=2))
        print(f"creative: {exc}", file=sys.stderr)
        return EXIT_NO
    finally:
        connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
