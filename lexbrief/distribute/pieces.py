"""The piece a publication row points at, read from the tables that already hold it.

Every adapter needs the same five facts before it can do anything: does this brief exist, has the
owner approved it, what is its headline (the only text a platform is allowed to see as a title),
where did the export write its file, and what does that file look like to the outside world. Read
from here rather than passed in from a caller, because the caller is usually a web form or a
scheduled job holding a dictionary built some minutes earlier.

The URL is the sensitive part. :meth:`Piece.target_url` composes it from the *same* filename the
RSS feed uses — :func:`lexbrief.pipeline_cli._brief_filename`, imported rather than restated so the
two can never disagree — against an origin the owner configured. Nothing here builds a slug from a
headline, guesses a path, or falls back to a plausible-looking domain: a URL that was invented is a
URL that will be stored as though the platform had returned it.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import quote

from lexbrief.config import Settings
from lexbrief.distribute.store import DistributionError
from lexbrief.pipeline_cli import _brief_filename

#: The two stored states that let a piece leave this machine, and where each lives.
#: ``review_status`` is the human decision — it only ever reaches ``approved`` through
#: :meth:`Repository.set_review_status`, which refuses a brief whose ``status`` is not ``ok``.
#: ``publish_status`` is set by the publish path. Note there is no ``approved`` value in
#: ``publish_status`` (:data:`repo.PUBLISH_STATUSES` is ``("pending", "published")``), so a gate
#: written against that column alone would reject every approved piece this project has ever made.
APPROVED_REVIEW = "approved"
PUBLISHED_STATE = "published"
SHIPABLE = (APPROVED_REVIEW, PUBLISHED_STATE)

#: The one place the site's URL layout is stated. :mod:`lexbrief.viewer` serves the export directory
#: under ``/brief/``, and :mod:`lexbrief.publishing` and :mod:`lexbrief.seo.audit` write links with the
#: same prefix, so every address this package composes for a deployed file comes through here. A card
#: URL built some other way would be a second opinion about the owner's site layout.
BRIEF_PATH_PREFIX = "brief"


def asset_url(base: str, relative: str) -> str:
    """The public address of a file inside the export directory, or ``""`` with no origin.

    ``relative`` is a path inside :func:`lexbrief.deploy.exports_directory` — the tree the website
    channel uploads — with ``/`` separators. Each segment is quoted, so a pack id can carry a
    character that is legal on disk and not in a URL. Nothing here guesses a host: an unset origin
    produces an empty string, which every caller reports as "not configured" rather than shipping a
    plausible-looking address.
    """
    origin = str(base or "").strip().rstrip("/")
    parts = [quote(part) for part in str(relative or "").replace("\\", "/").split("/") if part]
    if not origin or not parts:
        return ""
    return "/".join([origin, BRIEF_PATH_PREFIX, *parts])



@dataclass(frozen=True)
class Piece:
    """One approved brief, with the fields every channel asks for."""

    brief_id: str
    event_id: str
    item_id: str
    headline: str
    status: str
    review_status: str
    publish_status: str
    published_at: str
    word_count: int
    export_name: str

    @property
    def title(self) -> str:
        """The headline, collapsed to one line. Empty rather than invented."""
        return " ".join(str(self.headline or "").split()).strip()

    @property
    def shipable(self) -> bool:
        """Whether this piece may be distributed, as :func:`load` computes it."""
        return self.status == "ok" and (
            self.review_status == APPROVED_REVIEW
            or self.publish_status == PUBLISHED_STATE
        )

    def export_file(self, settings: Settings) -> Path:
        """Where :mod:`lexbrief.publishing` wrote this brief's Markdown."""
        return (Path(settings.exports_root) / "briefs" / self.export_name).resolve()

    def export_exists(self, settings: Settings) -> bool:
        return self.export_file(settings).is_file()

    def target_url(self, base: str) -> str:
        """The public URL of this piece under ``base``, or ``""`` when no origin is configured.

        This is :func:`asset_url` applied to the exported filename: the page and the pictures beside
        it are addressed by the same rule, so a card can never be published to a path the article is
        not on. Nothing here builds a slug from a headline or falls back to a domain.
        """
        return asset_url(base, self.export_name)

    def as_dict(self) -> dict[str, Any]:
        return {
            "brief_id": self.brief_id,
            "event_id": self.event_id,
            "item_id": self.item_id,
            "headline": self.headline,
            "status": self.status,
            "review_status": self.review_status,
            "publish_status": self.publish_status,
            "published_at": self.published_at,
            "word_count": self.word_count,
            "export_name": self.export_name,
        }


def load(
    conn: sqlite3.Connection,
    brief_id: str,
    *,
    require_shippable: bool = True,
) -> Piece:
    """Read the brief, its content item if one exists, and its export filename.

    ``export_name`` is the reason the join is here and not just a ``SELECT`` on ``briefs``.
    ``_brief_filename`` prefixes the file with ``_brief_day``, which reads ``event_date`` from the
    event and only falls back to the brief's own ``created_at``. Without both columns the helper
    silently produces an ``undated-…`` name, and this module's whole promise — that the URL a
    channel verifies is the file the exporter wrote — would be quietly false.
    """
    wanted = str(brief_id or "").strip()
    if not wanted:
        raise DistributionError("no brief id given", kind="missing_brief")
    found = conn.execute(
        "SELECT b.brief_id, b.event_id, b.status, b.review_status, b.publish_status,"
        " b.published_at, b.headline, b.word_count, b.created_at, e.event_date"
        " FROM briefs b JOIN events e ON e.event_id = b.event_id"
        " WHERE b.brief_id = ?",
        (wanted,),
    ).fetchone()
    if found is None:
        raise DistributionError(
            f"brief {wanted} is not in this database with an event row, so nothing can be"
            " shipped for it",
            kind="missing_brief",
        )
    row = dict(found)
    item = conn.execute(
        "SELECT item_id FROM content_items WHERE brief_id = ?"
        " ORDER BY updated_at DESC LIMIT 1",
        (wanted,),
    ).fetchone()
    status = str(row.get("status") or "")
    review_status = str(row.get("review_status") or "")
    publish_status = str(row.get("publish_status") or "")
    if require_shippable and (
        status != "ok"
        or (review_status != APPROVED_REVIEW and publish_status != PUBLISHED_STATE)
    ):
        raise DistributionError(
            f"brief {wanted} is {status or 'unknown'} / review {review_status or 'unknown'}"
            f" / publish {publish_status or 'unknown'}; only a successful brief that the owner"
            " approved, or one already marked published, may be distributed",
            kind="not_approved",
        )
    return Piece(
        brief_id=str(row["brief_id"]),
        event_id=str(row.get("event_id") or ""),
        item_id=str(dict(item or {}).get("item_id") or ""),
        headline=str(row.get("headline") or ""),
        status=status,
        review_status=review_status,
        publish_status=publish_status,
        published_at=str(row.get("published_at") or ""),
        word_count=int(row.get("word_count") or 0),
        export_name=_brief_filename(row),
    )


def describe(piece: Piece, *, settings: Settings | None = None) -> dict[str, Any]:
    """What an owner sees in a report: title, state, and whether the file is really there."""
    out: dict[str, Any] = piece.as_dict()
    out["title"] = piece.title
    out["shipable"] = piece.shipable
    if settings is not None:
        path = piece.export_file(settings)
        out["export_path"] = str(path)
        out["export_present"] = path.is_file()
        out["export_bytes"] = path.stat().st_size if path.is_file() else 0
    return out


def from_mapping(row: Mapping[str, Any]) -> Piece:
    """Rebuild a piece from a stored mapping, for a CLI that already loaded it."""
    data = dict(row or {})
    return Piece(
        brief_id=str(data.get("brief_id") or ""),
        event_id=str(data.get("event_id") or ""),
        item_id=str(data.get("item_id") or ""),
        headline=str(data.get("headline") or ""),
        status=str(data.get("status") or ""),
        review_status=str(data.get("review_status") or ""),
        publish_status=str(data.get("publish_status") or ""),
        published_at=str(data.get("published_at") or ""),
        word_count=int(data.get("word_count") or 0),
        export_name=str(data.get("export_name") or "")
        or (_brief_filename(data) if data.get("brief_id") else ""),
    )
