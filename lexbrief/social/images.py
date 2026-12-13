"""Pack images, drawn on this machine from the brief itself.

Until Phase 4 this module drove the Perchance text-to-image page with Playwright: it opened a visible
browser, hid ``navigator.webdriver``, injected the ``Referer`` header the site's own iframe omits so
Cloudflare would serve the embed, clicked *Generate* and scraped base64 tiles out of nested iframes.
That code is gone, and the reasons are worth writing down rather than quietly deleting:

* the page sits behind a human check, and scripting past one is bypassing a control the site puts up
  on purpose — the platform brief forbids exactly that ("do not bypass website controls");
* it had never once worked here. Every pack that asked for images ended ``image_failed``, so the
  feature the panel advertised depended on a route that did not exist;
* Phase 4 built a graphics engine that needs no account, no quota and no network, and draws from the
  numbers and quotes the brief already stores — which is the kind of picture a news desk can stand
  behind, because every figure on it came from the reporting.

What is left here is the seam the packs call: :func:`generate_images` renders the piece's cards
through :func:`lexbrief.creative.studio.pack_images` and returns the same list of dicts a pack has
always stored in ``pack.json``.

The owner may still make a picture by hand in a browser. Perchance therefore stays in the provider
catalogue as ``MANUAL_BROWSER_REQUIRED`` — a documented manual step, never an automated one — and
:data:`MANUAL_STEPS` is the wording the panel shows. A file produced that way belongs in
``data\\media\\<item_id>\\incoming`` and is adopted by ``scripts\\creative.cmd incoming --apply``, which
registers it as ``provider="manual"`` with the rights review left outstanding — closed by ``review``,
then chosen for its slot by ``select``, both CLI commands for now. A chosen file goes to the **front of
the pack**, ahead of the cards the engine draws, so the route ends in the folder the owner posts from
rather than in a ledger row nobody reads.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from lexbrief.creative import studio

PERCHANCE_URL = "https://perchance.org/ai-text-to-image-generator"

#: What the owner can do instead of waiting on a route that was never automatable. Kept here so the
#: pack, the panel and the provider catalogue say the same thing about the one image route that stays
#: manual — and so the commands it names are the ones that exist.
MANUAL_STEPS: tuple[str, ...] = (
    f"Open {PERCHANCE_URL} in a browser and drive it yourself.",
    "Save the picture you want into data\\media\\<item_id>\\incoming\\.",
    r"Adopt it: scripts\creative.cmd incoming --item <item_id> --apply.",
    r"State its rights: scripts\creative.cmd review --asset <asset_id> --licence <terms>.",
    r"Choose the slot: scripts\creative.cmd select --asset <asset_id>, then press Regenerate images.",
)

#: A carousel has always offered four tiles. The engine draws fewer rather than pad a story with
#: decoration, so this is a ceiling and not a promise.
IMAGE_COUNT = 4


class ImageError(RuntimeError):
    """The pack has no images. The sentence explaining why is the point of raising it."""


def manual_note() -> str:
    """The one honest sentence about the manual route, for a pack error or a panel card."""
    return " ".join(MANUAL_STEPS)


def generate_images(
    conn: Any,
    out_dir: Path | str,
    *,
    item_id: str = "",
    brief_id: str = "",
    count: int = IMAGE_COUNT,
    settings: Any = None,
    scale: float = 1.0,
    screenshot: Any = None,
    on_progress: Callable[[str], None] | None = None,
) -> list[dict[str, Any]]:
    """Draw up to ``count`` cards for one piece into ``out_dir``; return pack-shaped metadata.

    The arguments are the piece and a folder, not a prompt: the picture now comes from the stored
    rows, so an empty pack means the writing needs work or this machine cannot render right now —
    both of which are said in the raised :exc:`ImageError` rather than papered over with a placeholder.

    Each entry keeps the keys a pack has always written (``name``, ``path``, ``index``, ``width``,
    ``height``, ``bytes``, ``alt``, ``licence``) and adds the ones the new engine can honestly supply
    (``template``, ``role``, ``asset_id``, ``original``). Fewer than ``count`` entries is normal and is
    not an error: a piece with no figures simply has no chart card.
    """
    progress = on_progress or (lambda _message: None)
    if conn is None or not (item_id or brief_id):
        raise ImageError(
            "cards are drawn from stored rows, so a pack needs the database and the piece the "
            "images belong to. Nothing was written."
        )
    try:
        piece = studio.values_for_item(conn, item_id=item_id, brief_id=brief_id)
    except studio.StudioError as exc:
        # A piece that cannot be found is an editing problem, not a rendering one. The message says
        # which; the pack layer is where the manual route gets offered, so it is not repeated here.
        raise ImageError(str(exc)) from exc
    if not piece["item_id"]:
        # §21 addresses every media file under its item. A brief the mirror has not reached yet has no
        # such address, and quietly filing its cards under a placeholder folder would put real files in
        # a place the library's own prune and integrity passes cannot explain.
        raise ImageError(
            f"the piece {brief_id or item_id} has no content item, so its cards have no address in"
            r" the media library. Run scripts\content.py backfill, then regenerate the pack."
        )
    progress("drawing cards on this machine (₹0)")
    try:
        pack = studio.pack_images(
            conn,
            item_id=piece["item_id"],
            brief_id=str(piece.get("brief_id") or brief_id),
            out_dir=out_dir,
            count=count,
            settings=settings,
            scale=scale,
            screenshot=screenshot,
        )
    except studio.StudioError as exc:
        raise ImageError(str(exc)) from exc
    if not pack["images"]:
        raise ImageError(" ".join(pack["notes"])[:600] or "no card could be drawn")
    progress(f"{len(pack['images'])} card(s) drawn at ₹0")
    return pack["images"]
