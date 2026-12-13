"""The media library's five promises, tested as promises rather than as lines of code.

A registration measures the file; paths are addressed by content id; provenance is stored and an
empty licence means *unstated*, never *free to use*; selection is one row per (item, role) and
refuses a broken candidate; nothing is deleted quietly. Each of those is a behaviour an owner
depends on when a pack is built weeks later, so each gets its own test rather than a smoke check.
"""

from __future__ import annotations

import hashlib
import sqlite3
import struct
import zlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from lexbrief.creative import library
from lexbrief.storage.repo import connect

NOW = "2026-12-12T09:00:00+00:00"
LATER = "2026-12-20T09:00:00+00:00"


# -- fixtures and file makers ------------------------------------------------


@pytest.fixture()
def conn():
    connection = connect(":memory:")
    yield connection
    connection.close()


@pytest.fixture()
def settings(tmp_path):
    """A stand-in :class:`~lexbrief.config.Settings` — the library only reads roots."""
    root = tmp_path / "media"
    root.mkdir(parents=True, exist_ok=True)
    return SimpleNamespace(media_root=root, data_root=tmp_path)


def png_bytes(width: int = 8, height: int = 8, colour: tuple[int, int, int] = (10, 60, 120)) -> bytes:
    """A real PNG, written by hand so the test needs no imaging package."""

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + bytes(colour) * width for _ in range(height))
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def write_file(path: Path, payload: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return path


def asset_path(settings, item_id: str, name: str, kind: str = "png") -> Path:
    return Path(settings.media_root) / item_id / f"{name}.{kind}"


def seed_item(conn, item_id: str, *, state: str = "drafting") -> str:
    """The content item an asset hangs on.

    ``media_assets.item_id`` is a foreign key and :func:`~lexbrief.storage.repo.connect` turns
    enforcement on, so a row for a piece that does not exist is rejected by the database — which is
    the behaviour §20 wants, and the reason every binding test creates the item first. Production
    does the same: a card is made for an item the content layer already wrote.

    ``INSERT OR IGNORE`` because a test registers several assets for one item, and a second call
    must not fail on the primary key.
    """
    conn.execute(
        "INSERT OR IGNORE INTO content_items (item_id, kind, domain, title, slug, state,"
        " created_at, updated_at) VALUES (?, 'brief', 'courts', ?, ?, ?, ?, ?)",
        (item_id, f"The matter of {item_id}", item_id.replace("itm_", "matter-"), state, NOW, NOW),
    )
    conn.commit()
    return item_id


def register(conn, path, **kwargs):
    """Register against an item that exists, which is the ordinary case.

    A wrapper rather than a line in every test: the seeding is a precondition, not the thing under
    test, and repeating it thirty times would hide what each case is about.
    """
    if kwargs.get("item_id"):
        seed_item(conn, str(kwargs["item_id"]))
    return library.register_asset(conn, path, **kwargs)  # noqa: B023 - the call under test


# -- where things live -------------------------------------------------------


def test_the_media_root_follows_settings_and_otherwise_sits_under_data(tmp_path):
    assert library.media_root(SimpleNamespace(media_root=tmp_path / "m")) == tmp_path / "m"
    assert library.media_root(SimpleNamespace(data_root=tmp_path / "d")) == tmp_path / "d" / "media"
    assert library.media_root(None).name == "media"


def test_ids_are_deterministic_and_differ_when_the_identity_differs():
    first = library.asset_id_for(item_id="itm_a", role="square", path="x/y.png")
    again = library.asset_id_for(item_id="itm_a", role="square", path="x/y.png")
    assert first == again and first.startswith("ast_")
    assert library.asset_id_for(item_id="itm_a", role="story", path="x/y.png") != first
    assert library.card_identity(item_id="itm_a", role="square", template_name="wide") != (
        library.card_identity(item_id="itm_a", role="square", template_name="square")
    )


def test_a_file_is_addressed_by_content_id_not_by_headline(settings):
    path = library.path_for_asset(item_id="itm_a", asset_id="ast_1", kind="png", settings=settings)
    assert path == Path(settings.media_root) / "itm_a" / "ast_1.png"
    assert "headline" not in str(path)


def test_only_paths_under_the_media_root_may_be_deleted(settings):
    inside = Path(settings.media_root) / "itm_a" / "ast_1.png"
    assert library.inside_media_root(inside, settings) is True
    assert library.inside_media_root(Path(settings.data_root) / "briefs.sqlite3", settings) is False
    assert library.inside_media_root(settings.data_root, settings) is False


# -- measuring ----------------------------------------------------------------


def test_measuring_reads_the_file_not_the_claim(settings):
    path = write_file(asset_path(settings, "itm_m", "img"), png_bytes(21, 9))
    facts = library.measure(path)
    assert facts["kind"] == "png" and facts["mime"] == "image/png"
    assert (facts["width"], facts["height"]) == (21, 9)
    assert facts["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()


def test_measuring_a_missing_file_says_so_rather_than_raising(settings):
    facts = library.measure(Path(settings.media_root) / "gone.png")
    assert facts["exists"] is False and facts["bytes"] == 0 and facts["sha256"] == ""


def test_an_unknown_header_is_reported_as_unknown_kind(settings):
    path = write_file(asset_path(settings, "itm_m", "mystery", "bin"), b"not an image at all")
    facts = library.measure(path)
    assert facts["kind"] not in ("png", "jpg")
    assert facts["detail"]


# -- registering -------------------------------------------------------------


def test_registering_measures_the_file_and_stores_the_provenance(conn, settings):
    path = write_file(asset_path(settings, "itm_a", "first"), png_bytes(12, 6))
    row = register(
        conn,
        path,
        item_id="itm_a",
        role="square",
        provider="local-graphics",
        licence="",
        model="square",
        detail={"fit": {"headline": {"lines": 3}}},
        settings=settings,
        now=NOW,
    )
    assert row["action"] == "created"
    assert (row["width"], row["height"], row["kind"]) == (12, 6, "png")
    assert row["rights_reviewed"] == 0 and row["selected"] == 0
    assert row["detail"]["fit"]["headline"]["lines"] == 3


def test_an_empty_licence_means_unstated_and_is_reported_that_way(conn, settings):
    path = write_file(asset_path(settings, "itm_l", "licensed"), png_bytes())
    row = register(conn, path, item_id="itm_l", role="other", licence="", settings=settings)
    text = library.render_markdown(row)
    assert "unstated" in text
    assert row["licence"] == ""


def test_re_registering_the_same_triple_updates_in_place_and_keeps_selection(conn, settings):
    path = write_file(asset_path(settings, "itm_u", "one"), png_bytes(10, 10))
    first = register(
        conn, path, item_id="itm_u", role="square", settings=settings, now=NOW
    )
    library.select_asset(conn, first["asset_id"], now=NOW)
    path.write_bytes(png_bytes(10, 10, (200, 10, 10)))
    again = register(
        conn, path, item_id="itm_u", role="square", settings=settings, now=LATER
    )
    assert again["action"] == "updated" and again["changed"] is True
    assert again["created_at"] == NOW and again["updated_at"] == LATER
    assert again["selected"] == 1, "re-measuring a file must not lose the owner's choice"


def test_a_re_render_does_not_undo_a_rights_review(conn, settings):
    path = write_file(asset_path(settings, "itm_r", "reviewed"), png_bytes(10, 10))
    first = register(
        conn,
        path,
        item_id="itm_r",
        role="square",
        provider="local-graphics",
        licence="",
        settings=settings,
        now=NOW,
    )
    library.mark_reviewed(
        conn, first["asset_id"], licence="Owner's own photograph", now=NOW
    )
    path.write_bytes(png_bytes(10, 10, (200, 10, 10)))
    again = register(
        conn,
        path,
        item_id="itm_r",
        role="square",
        provider="local-graphics",
        licence="",
        rights_reviewed=False,
        settings=settings,
        now=LATER,
    )
    assert again["rights_reviewed"] == 1, "the second draw knows the bytes, not the decision"
    assert again["licence"] == "Owner's own photograph"


def test_a_blank_registration_cannot_erase_a_licence_that_was_stated(conn, settings):
    path = write_file(asset_path(settings, "itm_e", "licenced"), png_bytes(10, 10))
    first = register(
        conn,
        path,
        item_id="itm_e",
        role="featured",
        licence="CC0 — verified on the source page",
        attribution="photo by A. Owner",
        settings=settings,
        now=NOW,
    )
    assert first["rights_reviewed"] == 0
    again = register(
        conn, path, item_id="itm_e", role="featured", settings=settings, now=LATER
    )
    assert again["licence"] == "CC0 — verified on the source page"
    assert again["attribution"] == "photo by A. Owner"
    assert again["rights_reviewed"] == 0, "keeping a licence is not the same as reviewing one"


def test_a_human_can_still_withdraw_a_review_after_a_re_render(conn, settings):
    path = write_file(asset_path(settings, "itm_w", "withdraw"), png_bytes(10, 10))
    first = register(
        conn, path, item_id="itm_w", role="square", settings=settings, now=NOW
    )
    library.mark_reviewed(conn, first["asset_id"], licence="Free use", now=NOW)
    register(conn, path, item_id="itm_w", role="square", settings=settings, now=LATER)
    back = library.mark_reviewed(conn, first["asset_id"], reviewed=False, now=LATER)
    assert back["rights_reviewed"] is False
    assert back["licence"] == "Free use", "a withdrawn review keeps what it recorded"


def test_a_registration_cannot_claim_a_file_that_is_not_there(conn, settings):
    missing = asset_path(settings, "itm_x", "absent")
    with pytest.raises(library.LibraryError):
        register(conn, missing, item_id="itm_x", role="square", settings=settings)
    row = register(
        conn,
        missing,
        item_id="itm_x",
        role="square",
        status=library.STATUS_DEFERRED,
        allow_missing=True,
        settings=settings,
    )
    assert row["bytes"] == 0 and row["status"] == library.STATUS_DEFERRED


def test_an_unknown_status_is_refused_at_the_door(conn, settings):
    path = write_file(asset_path(settings, "itm_s", "ok"), png_bytes())
    with pytest.raises(library.LibraryError, match="unknown asset status"):
        register(conn, path, item_id="itm_s", role="other", status="lovely")


def test_two_roles_for_one_item_are_two_rows_and_deduplication_finds_the_same_bytes(conn, settings):
    blob = png_bytes(16, 16)
    square = write_file(asset_path(settings, "itm_d", "sq"), blob)
    wide = write_file(asset_path(settings, "itm_d", "wd"), blob)
    a = register(conn, square, item_id="itm_d", role="square", settings=settings)
    b = register(conn, wide, item_id="itm_d", role="featured", settings=settings)
    assert a["asset_id"] != b["asset_id"]
    hits = library.find_by_hash(conn, a["sha256"])
    assert {row["asset_id"] for row in hits} == {a["asset_id"], b["asset_id"]}


def test_an_asset_for_a_piece_that_does_not_exist_is_rejected_by_the_database(conn, settings):
    """The foreign key is the guarantee, so the test asserts it bites.

    A row pointing at a deleted content item would be a card nobody can publish and nobody can
    find, and the library's own reporting calls it "without live item" — but it should never be
    created in the first place, which is what ON DELETE CASCADE plus enforcement gives §20.
    """
    path = write_file(asset_path(settings, "itm_ghost", "g"), png_bytes())
    with pytest.raises(sqlite3.IntegrityError):
        library.register_asset(conn, path, item_id="itm_ghost", role="square", settings=settings)


def test_an_unbound_asset_is_storable_and_counted_as_unassigned(conn, settings):
    """No piece yet is a real state: a failed generation still owes §28 a row.

    That is why ``item_id`` is written NULL rather than "": an empty string is a value the parent
    table would have to contain, and NULL is the absence a foreign key accepts.
    """
    path = write_file(Path(settings.media_root) / "unassigned" / "attempt.png", b"")
    row = library.register_asset(
        conn,
        path,
        item_id="",
        role="other",
        status=library.STATUS_UNAVAILABLE,
        error="no HF_TOKEN on this machine",
        allow_missing=True,
        settings=settings,
    )
    assert row["item_id"] == "" and row["bytes"] == 0
    stored = conn.execute(
        "SELECT item_id IS NULL AS is_null FROM media_assets WHERE asset_id = ?",
        (row["asset_id"],),
    ).fetchone()
    assert stored["is_null"] == 1, "the row is unbound in the database, not bound to an empty id"
    assert library.stats(conn)["unassigned"] == 1
    again = library.get_asset(conn, row["asset_id"])
    assert again["item_id"] == "", "NULL reads back as the empty string every caller filters on"
    # Re-registering the same attempt updates its own row rather than starting a second one.
    assert library.register_asset(
        conn,
        path,
        item_id="",
        role="other",
        status=library.STATUS_UNAVAILABLE,
        allow_missing=True,
        settings=settings,
    )["action"] == "updated"


# -- selecting ---------------------------------------------------------------


def test_selecting_one_asset_clears_the_other_for_that_slot_only(conn, settings):
    blob = png_bytes(9, 9)
    one = register(
        conn, write_file(asset_path(settings, "itm_sel", "one"), blob),
        item_id="itm_sel", role="square", settings=settings,
    )
    two = register(
        conn, write_file(asset_path(settings, "itm_sel", "two"), blob),
        item_id="itm_sel", role="square", settings=settings,
    )
    other = register(
        conn, write_file(asset_path(settings, "itm_sel", "story"), blob),
        item_id="itm_sel", role="story", settings=settings,
    )
    library.select_asset(conn, one["asset_id"], now=NOW)
    outcome = library.select_asset(conn, two["asset_id"], now=NOW, reason="sharper")
    assert outcome["cleared"] == [one["asset_id"]]
    assert library.get_asset(conn, two["asset_id"])["selected"] == 1
    assert library.get_asset(conn, other["asset_id"])["selected"] == 0
    assert library.selected_for(conn, "itm_sel", "square")["asset_id"] == two["asset_id"]
    assert library.selected_for(conn, "itm_sel", "story") is None


def test_selection_refuses_a_broken_candidate_rather_than_blessing_it(conn, settings):
    deferred = register(
        conn,
        asset_path(settings, "itm_b", "gone"),
        item_id="itm_b",
        role="square",
        status=library.STATUS_FAILED,
        error="the renderer was not available",
        allow_missing=True,
        settings=settings,
    )
    with pytest.raises(library.LibraryError, match="not ready"):
        library.select_asset(conn, deferred["asset_id"])
    ready = register(
        conn, write_file(asset_path(settings, "itm_b", "here"), png_bytes()),
        item_id="itm_b", role="square", settings=settings,
    )
    Path(ready["path"]).unlink()
    with pytest.raises(library.LibraryError, match="no longer on disk"):
        library.select_asset(conn, ready["asset_id"])
    with pytest.raises(library.LibraryError):
        library.select_asset(conn, "ast_nobody")


# -- correcting and reviewing -------------------------------------------------


def test_a_note_corrects_fields_without_touching_the_file_measurement(conn, settings):
    row = register(
        conn, write_file(asset_path(settings, "itm_n", "n"), png_bytes(7, 7)),
        item_id="itm_n", role="chart", model="chart", settings=settings, now=NOW,
    )
    updated = library.update_note(
        conn,
        row["asset_id"],
        prompt="quarterly figure",
        error="axis labels clipped",
        status=library.STATUS_FAILED,
        provider_state="FREE_QUOTA_EXHAUSTED",
        now=LATER,
    )
    assert updated["prompt"] == "quarterly figure"
    assert updated["status"] == library.STATUS_FAILED
    assert updated["error"] == "axis labels clipped"
    assert updated["width"] == 7 and (updated["bytes"] > 0)
    assert updated["created_at"] == NOW and updated["updated_at"] == LATER


def test_rights_review_is_recorded_and_can_be_put_back(conn, settings):
    row = register(
        conn, write_file(asset_path(settings, "itm_r", "r"), png_bytes()),
        item_id="itm_r", role="other", licence="", settings=settings,
    )
    reviewed = library.mark_reviewed(
        conn,
        row["asset_id"],
        licence="own photograph",
        licence_url="https://example/licence",
        attribution="LexBrief",
    )
    assert reviewed["rights_reviewed"] == 1
    assert reviewed["licence"] == "own photograph"
    back = library.mark_reviewed(conn, row["asset_id"], reviewed=False)
    assert back["rights_reviewed"] == 0


def test_reviewing_a_row_that_does_not_exist_is_refused(conn):
    with pytest.raises(library.LibraryError):
        library.mark_reviewed(conn, "ast_missing")


# -- verifying ---------------------------------------------------------------


def test_a_healthy_library_verifies_with_no_findings(conn, settings):
    row = register(
        conn, write_file(asset_path(settings, "itm_v", "v"), png_bytes(11, 5)),
        item_id="itm_v", role="square", settings=settings,
    )
    unchosen = library.verify(conn, settings=settings)
    assert [f["code"] for f in unchosen["findings"]] == [library.FINDING_UNSELECTED]
    library.select_asset(conn, row["asset_id"], now=NOW)
    result = library.verify(conn, settings=settings)
    assert result["checked"] == 1
    assert result["findings"] == []
    assert sum(result["counts"].values()) == 0


def test_a_ready_row_whose_file_vanished_is_a_finding_but_a_deferred_row_is_not(conn, settings):
    ready = register(
        conn, write_file(asset_path(settings, "itm_v2", "a"), png_bytes()),
        item_id="itm_v2", role="square", settings=settings,
    )
    deferred = register(
        conn,
        asset_path(settings, "itm_v2", "b"),
        item_id="itm_v2",
        role="story",
        status=library.STATUS_DEFERRED,
        error="not enough free memory",
        allow_missing=True,
        settings=settings,
    )
    Path(ready["path"]).unlink()
    result = library.verify(conn, settings=settings)
    codes = {finding["code"] for finding in result["findings"]}
    assert library.FINDING_MISSING in codes
    assert deferred["asset_id"] not in {f["asset_id"] for f in result["findings"]}, (
        "an honest deferred row must not be counted as broken"
    )
    # The other code is the slot with no choice in it, which is a real finding about the ready row.
    assert codes == {library.FINDING_MISSING, library.FINDING_UNSELECTED}


def test_a_changed_file_a_wrong_size_and_a_wrong_kind_are_each_named(conn, settings):
    changed = write_file(asset_path(settings, "itm_v3", "changed"), png_bytes(4, 4))
    wrong_size = write_file(asset_path(settings, "itm_v3", "size"), png_bytes(6, 6))
    lying_kind = write_file(asset_path(settings, "itm_v3", "kind"), png_bytes(5, 5))
    register(conn, changed, item_id="itm_v3", role="a", settings=settings)
    register(conn, wrong_size, item_id="itm_v3", role="b", settings=settings)
    register(
        conn, lying_kind, item_id="itm_v3", role="c", settings=settings
    )
    conn.execute(
        "UPDATE media_assets SET kind = 'mp4' WHERE path = ?", (str(lying_kind),)
    )
    conn.execute(
        "UPDATE media_assets SET width = 99 WHERE path = ?", (str(wrong_size),)
    )
    changed.write_bytes(png_bytes(4, 4, (1, 2, 3)))
    result = library.verify(conn, settings=settings)
    codes = {finding["code"] for finding in result["findings"]}
    assert {library.FINDING_CHANGED, library.FINDING_SIZE, library.FINDING_KIND} <= codes


def test_verifying_catches_a_row_pointing_outside_the_media_root(conn, settings, tmp_path):
    elsewhere = tmp_path / "somewhere_else.png"
    write_file(elsewhere, png_bytes())
    register(conn, elsewhere, item_id="itm_v4", role="other", settings=settings)
    result = library.verify(conn, settings=settings)
    # Same note as above: the row is also a ready slot nobody has chosen, which verify reports
    # separately rather than letting one finding mask another.
    assert {finding["code"] for finding in result["findings"]} == {
        library.FINDING_OUTSIDE,
        library.FINDING_UNSELECTED,
    }
    outside = [f for f in result["findings"] if f["code"] == library.FINDING_OUTSIDE]
    assert "somewhere_else.png" in outside[0]["detail"]


def test_a_slot_with_ready_assets_and_no_choice_is_reported(conn, settings):
    for name in ("one", "two"):
        register(
            conn, write_file(asset_path(settings, "itm_v5", name), png_bytes()),
            item_id="itm_v5", role="square", settings=settings,
        )
    result = library.verify(conn, settings=settings)
    assert result["counts"][library.FINDING_UNSELECTED] == 1


def test_repair_re_measures_a_drifted_row_and_remembers_the_old_hash(conn, settings):
    path = write_file(asset_path(settings, "itm_v6", "r"), png_bytes(3, 3))
    row = register(conn, path, item_id="itm_v6", role="square", settings=settings)
    path.write_bytes(png_bytes(3, 3, (250, 4, 4)))
    result = library.verify(conn, settings=settings, repair=True)
    after = library.get_asset(conn, row["asset_id"])
    assert after["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert after["detail"]["previous_sha256"] == row["sha256"]
    assert result["repaired"] == 1


def test_a_repair_corrects_the_row_it_measured_even_when_its_id_came_from_a_template(conn, settings):
    """A re-registration has to land on the row being measured, whatever that row is called.

    :func:`~lexbrief.creative.studio` files a rendered card under :func:`card_identity`, which hashes
    the id from the *template* rather than from the file, because §21's rule is that an id cannot be
    hashed from its own name. A repair that re-registers with no id derives one from
    ``(item_id, role, path)`` instead -- a different string for the same file -- so the write looked
    like a *second* asset in the same slot and the UNIQUE index over that triple answered
    ``IntegrityError``. The drifted row stayed drifted, and ``scripts\\creative.cmd verify --repair``
    raised at the owner instead of reporting to them. That is the case below: repaired, same id, no
    twin, and the choice that was made on the row still standing.
    """
    path = write_file(asset_path(settings, "itm_v7", "card"), png_bytes(4, 4))
    identity = library.card_identity(
        item_id="itm_v7", role="square", template_name="headline-square"
    )
    row = register(
        conn,
        path,
        item_id="itm_v7",
        role="square",
        asset_id=identity,
        provider="local-graphics",
        settings=settings,
    )
    assert row["asset_id"] != library.asset_id_for(
        item_id="itm_v7", role="square", path=str(path)
    ), "the premise: a template card is not filed under its path"
    library.select_asset(conn, identity, now=NOW)
    path.write_bytes(png_bytes(9, 5, (4, 250, 4)))
    result = library.verify(conn, settings=settings, repair=True)
    assert result["repaired"] == 1, result
    after = library.get_asset(conn, identity)
    assert after["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert after["detail"]["previous_sha256"] == row["sha256"]
    assert after["selected"] is True, "a repair updates the row; a second row would lose the choice"
    assert after["created_at"] == row["created_at"]
    assert [a["asset_id"] for a in library.list_assets(conn, item_id="itm_v7")] == [identity], (
        "the repair opened a twin in the same slot instead of correcting the row it measured"
    )


# -- untracked files, adoption and retention ----------------------------------


def test_files_with_no_row_are_listed_as_untracked(conn, settings):
    write_file(asset_path(settings, "itm_w", "surprise"), png_bytes())
    register(
        conn, write_file(asset_path(settings, "itm_w", "known"), png_bytes()),
        item_id="itm_w", role="square", settings=settings,
    )
    result = library.untracked_files(conn, settings=settings)
    names = [Path(row["path"]).name for row in result["files"]]
    assert any("surprise" in name for name in names)
    assert not any("known" in name for name in names)


def test_adopting_moves_a_dropped_file_into_its_addressed_path_and_registers_it(conn, settings):
    dropped = write_file(library.incoming_directory("itm_i", settings) / "photo.png", png_bytes(13, 7))
    # First with no such content item: adoption names the problem instead of moving the owner's
    # file out of incoming and then having the database reject the row.
    stranded = library.adopt_incoming(
        conn, settings=settings, item_id="itm_i", role="featured", apply=True
    )
    assert stranded["adopted"] == [] and stranded["planned_count"] == 0
    assert "no content item itm_i" in stranded["errors"][0]["detail"]
    assert dropped.exists(), "a refusal leaves the owner's file where they dropped it"
    seed_item(conn, "itm_i")
    plan = library.adopt_incoming(conn, settings=settings, item_id="itm_i", role="featured")
    assert plan["applied"] is False and plan["planned_count"] == 1
    assert Path(plan["planned"][0]["to"]).parent == library.item_directory("itm_i", settings)
    planned_id = plan["planned"][0]["asset_id"]
    assert Path(plan["planned"][0]["to"]).name == f"{planned_id}.png", "the address names the id"
    done = library.adopt_incoming(conn, settings=settings, item_id="itm_i", role="featured", apply=True)
    assert done["adopted"], "the file was dropped there to be adopted"
    assert not dropped.exists(), "adopting moves it; it does not leave a copy in incoming"
    asset = library.get_asset(conn, done["adopted"][0])
    # One id, not two: the dry run's printed id is the row's id and the file's name, which is what
    # makes "adopt it, then review --asset <that id>" a sequence that actually works.
    assert done["adopted"] == [planned_id] and asset["asset_id"] == planned_id
    assert Path(asset["path"]).name == f"{planned_id}.png"
    assert (asset["width"], asset["height"]) == (13, 7)
    assert asset["role"] == "featured"
    assert asset["provider"] == "manual" and asset["detail"]["manual"] is True
    assert asset["rights_reviewed"] is False, "an owner-supplied file is not thereby licensed"


def test_pruning_needs_a_bound_and_protects_selected_rows(conn, settings):
    keep = register(
        conn, write_file(asset_path(settings, "itm_p", "keep"), png_bytes()),
        item_id="itm_p", role="square", settings=settings, now=NOW,
    )
    library.select_asset(conn, keep["asset_id"], now=NOW)
    surplus = register(
        conn, write_file(asset_path(settings, "itm_p", "surplus"), png_bytes()),
        item_id="itm_p", role="square", settings=settings, now=NOW,
    )
    unbounded = library.prune_assets(conn, settings=settings, now=LATER)
    assert unbounded["bound_required"] is True and unbounded["candidates"] == []

    plan = library.prune_assets(
        conn, settings=settings, older_than_days=1, keep_per_item=1, now=LATER
    )
    assert plan["dry_run"] is True
    assert Path(keep["path"]).is_file() and Path(surplus["path"]).is_file()
    assert surplus["asset_id"] not in {row["asset_id"] for row in plan["candidates"]}

    applied = library.prune_assets(
        conn, settings=settings, older_than_days=1, keep_selected=False, now=LATER, dry_run=False
    )
    assert applied["applied"] is True
    assert not Path(surplus["path"]).exists() or not Path(keep["path"]).exists()
    assert library.get_asset(conn, keep["asset_id"]) is None or not Path(keep["path"]).exists()


def test_prune_never_touches_a_file_outside_the_media_root(conn, settings, tmp_path):
    outside = write_file(tmp_path / "briefs.sqlite3-journal.png", png_bytes())
    register(conn, outside, item_id="itm_o", role="other", settings=settings, now=NOW)
    result = library.prune_assets(
        conn, settings=settings, older_than_days=1, keep_selected=False, now=LATER, dry_run=False
    )
    assert outside.is_file(), "a file outside the media root is not this module's to delete"
    assert all(Path(row["path"]) != outside for row in result["candidates"])


def test_rows_are_only_removed_when_their_files_were(conn, settings):
    path = write_file(asset_path(settings, "itm_z", "z"), png_bytes())
    row = register(conn, path, item_id="itm_z", role="other", settings=settings, now=NOW)
    library.prune_assets(
        conn, settings=settings, older_than_days=1, keep_selected=False, now=LATER, dry_run=False
    )
    assert library.get_asset(conn, row["asset_id"]) is None
    assert not path.exists()


# -- reporting ----------------------------------------------------------------


def test_the_summary_counts_every_asset_and_names_the_engine_once(conn, settings):
    register(
        conn, write_file(asset_path(settings, "itm_g", "g"), png_bytes()),
        item_id="itm_g", role="square", settings=settings,
    )
    data = library.summary(conn, settings=settings)
    assert data["assets"] == 1
    assert data["by_role"]["square"] == 1
    assert data["engine"]["engine"] == "chromium-headless"
    assert data["media_root"] == str(settings.media_root)
    text = library.render_summary(data)
    assert "Cost: ₹0" in text
    assert "uploaded" in text.lower()


def test_the_rights_list_carries_what_a_review_has_to_be_made_from(conn, settings):
    """Rows a person is being asked to decide about have to say what they are.

    ``summary`` once trimmed each outstanding row to four keys -- enough for a paragraph of prose, not
    enough for a screen. The panel lists these rows with a review form beside each, so a row needs its
    slot (``role``), the piece it belongs to (``item_id``), and the third of the three columns
    :func:`mark_reviewed` writes (``attribution``), or the page can name an asset nobody can place.
    The cap and the *unreviewed* filter are the other half: the count stays the library's, the list
    stays the newest work, and a row leaves it the moment its decision is recorded.
    """
    for index in range(13):
        register(
            conn,
            write_file(asset_path(settings, "itm_r", f"card{index}"), png_bytes(5 + index, 5)),
            item_id="itm_r",
            role="square",
            provider="local-graphics",
            settings=settings,
            now=NOW,
        )
    data = library.summary(conn, settings=settings)
    assert data["needs_rights_review_count"] == 13
    listed = data["needs_rights_review"]
    assert len(listed) == 12, "the list is the newest twelve, the count is the whole library"
    for row in listed:
        assert {"asset_id", "provider", "kind", "licence", "role", "item_id", "attribution",
                "rights_reviewed"} <= set(row), row
        assert row["item_id"] == "itm_r" and row["role"] == "square"
        assert row["rights_reviewed"] is False and row["licence"] == ""
    # One decision, and the row is gone from the list while the count moves with it.
    library.mark_reviewed(conn, listed[0]["asset_id"], licence="drawn here", now=LATER)
    again = library.summary(conn, settings=settings)
    assert again["needs_rights_review_count"] == 12
    assert listed[0]["asset_id"] not in {row["asset_id"] for row in again["needs_rights_review"]}
    assert library.render_summary(data).count("Assets with no content item") == 1, (
        "the CLI prints the count, not the widened rows"
    )


def test_no_query_reaches_the_media_root_through_an_id_that_is_not_an_id(conn, settings):
    sneaky = library.item_directory("../escape", settings)
    assert Path(settings.media_root) in sneaky.parents
    assert library._safe("../../x") == "x"
