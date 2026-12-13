"""Tests for :mod:`lexbrief.distribute.pieces` — the gate, and the only address rules.

Two promises matter here. The first is the approval gate: this module is what stands between
"the owner said yes" and "bytes left the machine", and it has to read the columns the pipeline
actually writes (``review_status`` / ``publish_status``) rather than a plausible-looking one. The
second is the URL. ``/brief/<file>`` is the layout :mod:`lexbrief.viewer` serves and
:mod:`lexbrief.publishing` writes into the feed, so every address in the distribution package is
composed through :func:`pieces.asset_url` — an article and the card beside it cannot be published
to different roots, and an origin that was never configured produces ``""`` instead of a guess.
"""

from __future__ import annotations

import pytest

from lexbrief.config import Settings
from lexbrief.distribute import pieces, store
from lexbrief.storage.repo import connect

STAMP = "2026-12-12T09:00:00+00:00"
HEADLINE = "Supreme Court hears the first AI liability case"


@pytest.fixture()
def settings(tmp_path, monkeypatch):
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path / "data"))
    return Settings.from_env()


@pytest.fixture()
def conn():
    connection = connect(":memory:")
    yield connection
    connection.close()


def add_brief(conn, brief_id, *, review="approved", publish="pending", status="ok"):
    event = f"evt_{brief_id}"
    conn.execute(
        "INSERT INTO events (event_id, domain, title, article_count, status, event_date,"
        " created_at, updated_at) VALUES (?, 'courts', 'x', 1, 'new', '2026-12-12', ?, ?)",
        (event, STAMP, STAMP),
    )
    conn.execute(
        "INSERT INTO briefs (brief_id, event_id, model, prompt_version, status, headline, body,"
        " review_status, publish_status, published_at, word_count, created_at, updated_at)"
        " VALUES (?, ?, 'deepseek-r1', 'v3', ?, ?, 'Body.', ?, ?, ?, 588, ?, ?)",
        (
            brief_id,
            event,
            status,
            HEADLINE,
            review,
            publish,
            STAMP if publish == "published" else "",
            STAMP,
            STAMP,
        ),
    )
    conn.commit()
    return brief_id


# ---------------------------------------------------------------------------- the approval gate


def test_an_approved_brief_loads_with_the_fields_every_channel_asks_for(conn):
    add_brief(conn, "brf_p1")
    piece = pieces.load(conn, "brf_p1")
    assert piece.brief_id == "brf_p1"
    assert piece.title == HEADLINE
    assert piece.shipable is True
    assert piece.word_count == 588
    # The export filename is the pipeline's own helper, dated from the *event*, not from created_at.
    assert piece.export_name.startswith("2026-12-12-")
    assert piece.export_name.endswith(".md")


def test_a_draft_the_owner_never_approved_raises_and_says_which_column_said_no(conn):
    add_brief(conn, "brf_p2", review="pending")
    with pytest.raises(store.DistributionError) as excinfo:
        pieces.load(conn, "brf_p2")
    assert excinfo.value.kind == "not_approved"
    assert "review pending" in str(excinfo.value)
    assert "only a successful brief that the owner approved" in str(excinfo.value)


def test_a_failed_generation_is_not_shipable_even_after_approval(conn):
    """``review_status = approved`` is only reachable through a status of ``ok`` today; the gate does
    not rely on that, because a future caller could write the column directly."""
    add_brief(conn, "brf_p3", status="failed")
    with pytest.raises(store.DistributionError):
        pieces.load(conn, "brf_p3")


def test_a_brief_already_marked_published_needs_no_review_row(conn):
    add_brief(conn, "brf_p4", review="pending", publish="published")
    assert pieces.load(conn, "brf_p4").shipable is True


def test_the_gate_can_be_read_without_being_enforced(conn):
    """A report has to be able to describe a piece it is refusing; only the action raises."""
    add_brief(conn, "brf_p5", review="pending")
    piece = pieces.load(conn, "brf_p5", require_shippable=False)
    assert piece.shipable is False and piece.brief_id == "brf_p5"


def test_a_brief_that_is_not_in_the_database_is_named_as_missing(conn):
    with pytest.raises(store.DistributionError) as excinfo:
        pieces.load(conn, "brf_ghost")
    assert excinfo.value.kind == "missing_brief"


def test_no_brief_id_is_its_own_answer_rather_than_a_database_error(conn):
    with pytest.raises(store.DistributionError) as excinfo:
        pieces.load(conn, "  ")
    assert excinfo.value.kind == "missing_brief"


# ------------------------------------------------------------------------------------- the URL


def test_the_article_and_a_card_beside_it_share_one_address_rule(settings):
    """The layout lives in exactly one place, so the two cannot drift to different roots."""
    origin = "https://mohiths-brief.pages.dev"
    assert pieces.BRIEF_PATH_PREFIX == "brief"
    assert pieces.asset_url(origin, "index.md") == f"{origin}/brief/index.md"
    assert pieces.asset_url(
        origin, "assets/instagram/brf_p1-2026/card.jpg"
    ) == f"{origin}/brief/assets/instagram/brf_p1-2026/card.jpg"


def test_a_trailing_slash_and_an_extra_path_segment_are_both_harmless():
    assert pieces.asset_url("https://x.example/", "briefs/a.md") == (
        "https://x.example/brief/briefs/a.md"
    )


def test_no_origin_means_no_url_rather_than_a_plausible_one():
    for base in ("", "   ", None):
        assert pieces.asset_url(base, "assets/a.jpg") == ""
    assert pieces.asset_url("https://x.example", "") == ""
    assert pieces.asset_url("https://x.example", "//") == ""


def test_the_filename_is_quoted_the_way_a_url_needs_it():
    url = pieces.asset_url("https://x.example", "assets/a b#c.jpg")
    assert url == "https://x.example/brief/assets/a%20b%23c.jpg"


def test_target_url_uses_the_same_helper_as_the_asset_address(conn, settings):
    add_brief(conn, "brf_p6")
    piece = pieces.load(conn, "brf_p6")
    assert piece.target_url("https://x.example") == pieces.asset_url(
        "https://x.example", piece.export_name
    )
    assert piece.target_url("") == ""


def test_a_piece_rebuilt_from_a_row_keeps_its_filename(conn, settings):
    add_brief(conn, "brf_p7")
    loaded = pieces.load(conn, "brf_p7")
    rebuilt = pieces.from_mapping(loaded.as_dict())
    assert rebuilt == loaded
    # No stored filename and no brief row: the name is empty, and so is every URL built from it.
    assert pieces.from_mapping({"brief_id": ""}).export_name == ""


def test_describe_reports_the_file_that_is_actually_on_disk(conn, settings):
    add_brief(conn, "brf_p8")
    piece = pieces.load(conn, "brf_p8")
    data = pieces.describe(piece, settings=settings)
    assert data["export_present"] is False and data["export_bytes"] == 0
    path = piece.export_file(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# Headline\n\nBody.", encoding="utf-8")
    again = pieces.describe(piece, settings=settings)
    assert again["export_present"] is True and again["export_bytes"] > 0
