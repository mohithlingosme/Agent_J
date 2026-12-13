"""Creative assets for published briefs: cards, renders and the media library.

Four modules, one rule each.

``templates`` composes SVG cards from fields a brief actually holds. It measures its own text and
reports what it had to shorten; it never invents a headline, a number or a quote to fill a slot.

``render`` turns that SVG into a PNG through the headless browser this machine already has, and
answers honestly when it cannot: a low-memory or missing-engine result is a state, not a fake image.

``library`` registers the result in ``media_assets`` with the dimensions read back from the file, so
the database describes what is on disk instead of what the template intended.

``studio`` joins them: brief row in, planned or made cards out, with the database write and the
provenance handled in one call.

Nothing here uploads, posts, or calls a paid endpoint. Generation only happens on an explicit
operator action.
"""

from lexbrief.creative.library import (
    FINDINGS,
    INCOMING,
    KINDS,
    ROLES,
    STATUSES,
    LibraryError,
    adopt_incoming,
    asset_id_for,
    assets_for_item,
    card_identity,
    find_by_hash,
    get_asset,
    inside_media_root,
    list_assets,
    mark_reviewed,
    media_root,
    measure,
    path_for_asset,
    prune_assets,
    register_asset,
    relocate,
    selected_for,
    select_asset,
    sha256_file,
    stats as library_stats,
    summary as library_summary,
    untracked_files,
    update_note,
    verify as verify_library,
)
from lexbrief.creative.render import (
    STATUS_DEFERRED,
    STATUS_FAILED,
    STATUS_READY,
    STATUS_UNAVAILABLE,
    RenderResult,
    chromium_path,
    image_facts,
    page_document,
)
from lexbrief.creative.render import probe as render_probe
from lexbrief.creative.render import render_card, render_plan, render_svg
from lexbrief.creative.studio import (
    DEFAULT_TEMPLATES,
    LOCAL_LICENCE,
    PACK_TEMPLATES,
    ROLE_BY_TEMPLATE,
    StudioError,
    make_cards,
    pack_images,
    plan_cards,
    render_gallery,
    render_report,
    register_existing,
    source_line,
    values_for_item,
)
from lexbrief.creative.templates import (
    BY_ID as TEMPLATE_BY_ID,
    DEFAULT_PALETTE,
    DEFAULT_TEMPLATE,
    PALETTES,
    TEMPLATES,
    WORDMARK,
    Card,
    TemplateError,
    alt_text,
    card,
    chars_per_line,
    fit_headline,
    template,
    values_from_brief,
    wrap,
)

__all__ = [
    "Card",
    "DEFAULT_PALETTE",
    "DEFAULT_TEMPLATES",
    "DEFAULT_TEMPLATE",
    "FINDINGS",
    "INCOMING",
    "KINDS",
    "LibraryError",
    "PALETTES",
    "ROLE_BY_TEMPLATE",
    "ROLES",
    "RenderResult",
    "STATUSES",
    "STATUS_DEFERRED",
    "STATUS_FAILED",
    "STATUS_READY",
    "STATUS_UNAVAILABLE",
    "StudioError",
    "TEMPLATES",
    "TEMPLATE_BY_ID",
    "TemplateError",
    "WORDMARK",
    "adopt_incoming",
    "alt_text",
    "asset_id_for",
    "assets_for_item",
    "card",
    "card_identity",
    "chars_per_line",
    "chromium_path",
    "find_by_hash",
    "fit_headline",
    "get_asset",
    "image_facts",
    "inside_media_root",
    "library_stats",
    "library_summary",
    "list_assets",
    "make_cards",
    "mark_reviewed",
    "measure",
    "media_root",
    "page_document",
    "path_for_asset",
    "plan_cards",
    "prune_assets",
    "register_asset",
    "register_existing",
    "relocate",
    "render_card",
    "render_gallery",
    "render_probe",
    "render_report",
    "render_plan",
    "render_svg",
    "selected_for",
    "select_asset",
    "sha256_file",
    "source_line",
    "template",
    "untracked_files",
    "update_note",
    "values_for_item",
    "values_from_brief",
    "verify_library",
    "wrap",
]
