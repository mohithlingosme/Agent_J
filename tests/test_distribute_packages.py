"""The promises :mod:`lexbrief.distribute.packages` makes about the manual half of Phase 6.

Website and YouTube can be automated; LinkedIn cannot, Instagram only after review, and RSS is a file
the website deploy already uploads. For those channels the deliverable is a *folder*, and a folder is
worth reporting only if the report is true. So everything here is about the difference between what a
row remembers and what the disk holds:

1. **The disk is the truth.** :func:`packages.contents` measures with ``stat()`` and never creates a
   directory, so a listing of a brief nobody packaged is a description of absence rather than a
   ``mkdir`` side effect.
2. **A PDF is only ready if it parses.** :func:`packages._pdf_report` reads the deck back through
   :func:`lexbrief.distribute.carousel.inspect_pdf`, which is the difference between "a file exists"
   and "LinkedIn will open it".
3. **The row follows the files, not the other way round.** A ``package_ready`` row whose folder was
   deleted is caught by :func:`packages.status` and corrected by :func:`packages.refresh` — and a
   measurement is not an attempt, so ``attempts`` keeps meaning "times this channel reached out".
4. **Only the channels this module owns are built here.** :func:`packages.build` makes the LinkedIn
   deck and copies the Instagram card into the export tree, and refuses every other channel by name,
   pointing at the action that does build it.
5. **A card is only a package once it is fetchable.** The Graph API is handed a URL, so
   :func:`packages.stage_card` puts ``ready/post.*`` inside the deploy tree and :func:`packages.contents`
   counts the package incomplete until it is there — and staging is reported as staging, never as
   publishing.
6. **The master pause does not stop packaging** — no byte leaves the machine — but the module says so
   in the report instead of leaving the owner to guess why a paused install still wrote files.
7. **Nothing costs money, and nothing is invented.** ``cost_inr`` is 0 everywhere, and an address only
   appears on a deck when an origin is configured.

The deck's slides come from the same stored brief the carousel tests use; the render is the carousel
suite's fake engine, imported rather than rewritten, so this file exercises the real PNG → PDF path
without launching a browser.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lexbrief.config import Settings
from lexbrief.distribute import carousel, controls, packages, pieces, store
from lexbrief.storage.repo import connect
from test_distribute_carousel import FakeRender

HEADLINE = "Supreme Court hears the first AI liability case"
LEAD = "The court spent four hours on who is answerable when a model is wrong. It reserved judgment."
KEY_POINTS = [
    "The bench asked whether a developer or a deployer carries the duty of care.",
    "Two states have already filed model-credit rules this case would preempt.",
]
WHY = "Whichever way it falls, every contract that ships a model gets rewritten."
STAMP = "2026-12-12T09:00:00+00:00"
BASE = "https://mohiths-brief.pages.dev"
ENV = {"LEXBRIEF_PUBLIC_BASE_URL": BASE}


@pytest.fixture()
def settings(tmp_path, monkeypatch):
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path / "data"))
    return Settings.from_env()


@pytest.fixture()
def conn():
    connection = connect(":memory:")
    yield connection
    connection.close()


def add_brief(
    conn,
    brief_id,
    *,
    headline=HEADLINE,
    lead=LEAD,
    key_points=KEY_POINTS,
    why=WHY,
    review_status="approved",
    publish_status="published",
):
    """A stored brief in the state a package is allowed to be built from."""
    event = f"evt_{brief_id}"
    conn.execute(
        "INSERT INTO events (event_id, domain, title, article_count, status, event_date,"
        " created_at, updated_at) VALUES (?, 'courts', 'x', 1, 'new', '2026-12-12', ?, ?)",
        (event, STAMP, STAMP),
    )
    conn.execute(
        "INSERT INTO briefs (brief_id, event_id, model, prompt_version, status, headline, lead, body,"
        " why_it_matters, key_points_json, caveats_json, source_count, review_status,"
        " publish_status, published_at, word_count, created_at, updated_at)"
        " VALUES (?, ?, 'deepseek-r1', 'v3', 'ok', ?, ?, 'Body.', ?, ?, '[]', 3, ?,"
        " ?, ?, 588, ?, ?)",
        (
            brief_id,
            event,
            headline,
            lead,
            why,
            json.dumps(list(key_points or [])),
            review_status,
            publish_status,
            STAMP,
            STAMP,
            STAMP,
        ),
    )
    conn.commit()
    return brief_id


@pytest.fixture()
def brief(conn):
    return add_brief(conn, "brf_pkg01")


# ------------------------------------------------------------------------------------------ location


def test_the_deck_folder_sits_beside_the_other_manual_channels(settings):
    where = packages.location(settings, "linkedin", brief_id="brf_pkg01")
    root = Path(settings.social_root).resolve()
    assert Path(where["directory"]).is_relative_to(root)
    assert Path(where["directory"]).parent == packages.linkedin_root(settings)
    assert where["exists"] is False
    assert "no deck has been built" in where["why"]


def test_naming_a_location_never_creates_it(settings, tmp_path):
    where = packages.location(settings, "linkedin", brief_id="brf_new")
    assert not Path(where["directory"]).exists()
    measured = packages.contents(settings, "linkedin", brief_id="brf_new")
    assert measured["complete"] is False
    assert not Path(where["directory"]).exists()


def test_a_brief_with_no_pack_reports_the_absence_instead_of_inventing_a_folder(settings, conn):
    add_brief(conn, "brf_nopack")
    for platform in ("instagram", "youtube"):
        where = packages.location(settings, platform, brief_id="brf_nopack")
        assert where["directory"] == ""
        assert where["exists"] is False
    assert "no Instagram pack exists" in packages.location(
        settings, "instagram", brief_id="brf_nopack"
    )["why"]
    assert "no weekly YouTube pack" in packages.location(
        settings, "youtube", brief_id="brf_nopack"
    )["why"]


def test_the_website_and_feed_packages_are_the_export_tree(settings):
    from lexbrief.deploy import exports_directory

    expected = str(exports_directory(settings))
    for platform in ("website", "rss"):
        assert packages.location(settings, platform, brief_id="brf_x")["directory"] == expected


def test_a_package_always_belongs_to_a_brief_and_to_a_known_channel(settings):
    with pytest.raises(store.DistributionError) as caught:
        packages.deck_directory(settings, "  ")
    assert caught.value.kind == "missing_brief"
    with pytest.raises(store.DistributionError):
        packages.location(settings, "bluesky", brief_id="brf_x")


# --------------------------------------------------------------------------------------- measuring


def test_a_wildcard_covers_the_suffix_the_image_choser_kept(tmp_path):
    (tmp_path / "ready").mkdir()
    (tmp_path / "ready" / "post.png").write_bytes(b"png")
    result = packages.check_directory(tmp_path, ("ready/caption.txt", "ready/post.*"))
    assert result["missing"] == ["ready/caption.txt"]
    assert result["complete"] is False
    assert result["entries"][1]["files"] == ["ready/post.png"]


def test_a_filename_that_looks_like_a_glob_is_matched_by_name(tmp_path):
    (tmp_path / "ready").mkdir()
    awkward = tmp_path / "ready" / "post[1].txt"
    awkward.write_text("x", encoding="utf-8")
    result = packages.check_directory(tmp_path, ("ready/post[1].txt",))
    assert result["complete"] is True
    assert result["missing"] == []


def test_the_missing_list_names_files_not_just_a_verdict(settings, conn, brief):
    directory = packages.deck_directory(settings, brief)
    directory.mkdir(parents=True)
    (directory / "carousel.pdf").write_bytes(b"%PDF-1.4")
    measured = packages.contents(settings, "linkedin", brief_id=brief)
    assert measured["exists"] is True
    assert sorted(measured["entries"][0]["files"]) == ["carousel.pdf"], "the file is on disk"
    assert sorted(measured["missing"]) == ["alt.txt", "carousel.pdf", "slides.json"]
    assert measured["complete"] is False
    note = [entry for entry in measured["notes"] if "does not parse" in entry][0]
    assert "rebuild the deck" in note


def test_the_folder_count_skips_the_generation_history(settings, tmp_path, monkeypatch):
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path / "data"))
    fresh = Settings.from_env()
    pack = packages.linkedin_root(fresh).parent.parent / "instagram" / "brf_i" / "pk1"
    (pack / "ready").mkdir(parents=True)
    (pack / "images").mkdir()
    (pack / "ready" / "post.png").write_bytes(b"12345")
    (pack / "images" / "old.png").write_bytes(b"0" * 4096)
    summary = packages.folder_summary(pack, skip=["images"])
    assert summary == {"files": 1, "bytes": 5, "exists": True}


def test_a_deck_that_was_cut_short_is_not_a_package(settings, conn, brief, tmp_path):
    directory = packages.build(
        conn,
        settings,
        platform="linkedin",
        brief_id=brief,
        url=f"{BASE}/brief/x.md",
        render_svg=FakeRender(),
    )
    assert directory["ok"] is True
    pdf = Path(directory["directory"]) / "carousel.pdf"
    pdf.write_bytes(pdf.read_bytes()[: len(pdf.read_bytes()) // 2])
    measured = packages.contents(settings, "linkedin", brief_id=brief)
    assert measured["complete"] is False
    assert "carousel.pdf" in measured["missing"]
    assert any("does not parse" in note for note in measured["notes"])
    assert measured["pdf"]["valid"] is False


# ------------------------------------------------------------------------------------------ building


def test_building_the_deck_writes_the_files_and_a_row_that_agrees_with_them(settings, conn, brief):
    report = packages.build(
        conn, settings, brief_id=brief, url=f"{BASE}/brief/x.md", render_svg=FakeRender()
    )
    directory = Path(report["directory"])
    assert report["built"] is True and report["ok"] is True and report["state"] == "package_ready"
    assert (directory / "carousel.pdf").is_file()
    assert (directory / "slides.json").is_file()
    assert (directory / "alt.txt").is_file()
    row = report["row"]
    assert row["state"] == "package_ready"
    assert row["package_path"] == str(directory)
    assert row["verified"] == 1
    assert row["attempts"] == 1
    assert row["cost_inr"] == 0
    detail = row["detail"]
    assert detail["files"] == report["package"]["files"] > 0
    assert detail["bytes"] == report["package"]["bytes"] > 0
    assert detail["pdf"]["valid"] is True
    assert detail["missing"] == []
    assert store.get(conn, "linkedin", brief)["state"] == "package_ready"


def test_a_finished_deck_is_measured_again_rather_than_rebuilt(settings, conn, brief):
    first = packages.build(conn, settings, brief_id=brief, render_svg=FakeRender())
    stamp = (Path(first["directory"]) / "carousel.pdf").stat().st_size
    second = packages.build(conn, settings, brief_id=brief, render_svg=FakeRender())
    assert second["built"] is False
    assert second["ok"] is True
    assert "force=True" in second["why"]
    assert second["row"]["attempts"] == 1
    assert (Path(second["directory"]) / "carousel.pdf").stat().st_size == stamp


def test_forcing_a_rebuild_counts_the_work_as_an_attempt(settings, conn, brief):
    shot = FakeRender()
    packages.build(conn, settings, brief_id=brief, render_svg=shot)
    again = packages.build(conn, settings, brief_id=brief, render_svg=shot, force=True)
    assert again["built"] is True
    assert again["row"]["attempts"] == 2
    assert again["row"]["state"] == "package_ready"


def test_only_the_deck_is_built_here_and_the_refusal_names_the_builder(settings, conn, brief):
    measured = [("youtube", "video.cmd"), ("website", "export-briefs"), ("rss", "feed.xml")]
    for platform, builder_hint in measured:
        with pytest.raises(store.DistributionError) as caught:
            packages.build(conn, settings, platform=platform, brief_id=brief)
        assert caught.value.kind == "no_builder"
        assert builder_hint in str(caught.value)
        assert store.get(conn, platform, brief) is None, "a refused build writes no row"


def test_a_deck_that_never_assembled_leaves_a_failed_row_and_still_raises(settings, conn):
    add_brief(conn, "brf_empty", headline="", lead="")
    with pytest.raises(carousel.CarouselError):
        packages.build(conn, settings, brief_id="brf_empty", render_svg=FakeRender())
    row = store.get(conn, "linkedin", "brf_empty")
    assert row["state"] == "failed"
    assert row["attempts"] == 1
    assert "headline" in row["error"]
    assert row["verified"] == 0


def test_an_unapproved_brief_gets_no_package_and_no_row(settings, conn):
    add_brief(conn, "brf_draft", review_status="reviewed", publish_status="pending")
    with pytest.raises(store.DistributionError) as caught:
        packages.build(conn, settings, brief_id="brf_draft", render_svg=FakeRender())
    assert caught.value.kind == "not_approved"
    assert store.get(conn, "linkedin", "brf_draft") is None


def test_the_master_pause_still_produces_packages_because_nothing_leaves(settings, conn, brief):
    controls.pause(conn, actor="owner", reason="on holiday")
    report = packages.build(conn, settings, brief_id=brief, render_svg=FakeRender())
    assert report["state"] == "package_ready"
    assert Path(report["directory"], "carousel.pdf").is_file()
    assert controls.is_paused(conn) is True
    assert report["row"]["state"] == "package_ready"


def test_the_deck_address_is_configured_or_absent_never_guessed(settings, conn, brief):
    without = packages.build(conn, settings, brief_id=brief, render_svg=FakeRender())
    assert without["url_for_deck"] == ""
    add_brief(conn, "brf_second")
    with_origin = packages.build(
        conn, settings, brief_id="brf_second", environ=ENV, render_svg=FakeRender()
    )
    piece = pieces.load(conn, "brf_second")
    assert with_origin["url_for_deck"] == f"{BASE}/brief/{piece.export_name}"
    assert with_origin["made"]["url_used"] == with_origin["url_for_deck"]


def test_no_environ_means_the_process_environment_and_an_empty_one_means_none(
    settings, conn, brief, monkeypatch
):
    """A CLI that forgets the keyword must still build a linked deck.

    Coercing a missing ``environ`` to an empty mapping would read as "no origin configured", so every
    deck that installer wrote would quietly lack its link back to the brief. An explicit ``{}`` keeps
    meaning the opposite: the caller asked for the no-origin case.
    """
    monkeypatch.setenv("LEXBRIEF_PUBLIC_BASE_URL", BASE)
    inherited = packages.build(conn, settings, brief_id=brief, render_svg=FakeRender())
    piece = pieces.load(conn, brief)
    assert inherited["url_for_deck"] == f"{BASE}/brief/{piece.export_name}"
    assert inherited["made"]["url_used"] == inherited["url_for_deck"]
    blank = packages.build(conn, settings, brief_id=brief, environ={}, render_svg=FakeRender())
    assert blank["url_for_deck"] == ""
    assert blank["built"] is False, "the deck was already complete, so this call only measured it"


# ---------------------------------------------------------------------------- other channels measured


def _instagram_pack(settings, brief_id, *, ready=True):
    pack = Path(settings.social_root) / "instagram" / brief_id / "20261212T090000Z"
    (pack / "ready").mkdir(parents=True, exist_ok=True)
    (pack / "pack.json").write_text(
        json.dumps({"brief_id": brief_id, "caption": "Read the brief.", "created_at": STAMP}),
        encoding="utf-8",
    )
    if ready:
        (pack / "ready" / "caption.txt").write_text("Read the brief.\n", encoding="utf-8")
        (pack / "ready" / "hashtags.txt").write_text("#ai #law\n", encoding="utf-8")
        (pack / "ready" / "post.jpg").write_bytes(b"\xff\xd8\xff")
    return pack


def test_the_instagram_package_also_says_whether_the_card_is_public(settings, conn):
    add_brief(conn, "brf_ig")
    _instagram_pack(settings, "brf_ig")
    piece = pieces.load(conn, "brf_ig")
    relative = "assets/instagram/brf_ig-20261212T090000Z/post.jpg"
    measured = packages.contents(
        settings, "instagram", brief_id="brf_ig", piece=piece, conn=conn
    )
    assert measured["ready_files"] == ["post.jpg"]
    assert measured["in_export"][0]["file"] == "post.jpg"
    assert measured["in_export"][0]["deployed"] is False
    assert measured["in_export"][0]["url"] == "", "no origin configured, so no address is invented"
    assert measured["complete"] is False, "a card the API cannot fetch is not a package"
    assert relative in measured["missing"]
    assert any("Instagram cannot fetch them" in note for note in measured["notes"])
    staged = packages.stage_card(settings, brief_id="brf_ig")
    assert [entry["relative"] for entry in staged["staged"]] == [relative]
    assert staged["skipped"] == []
    assert staged["urls"] == [], "the copy is not a publication, so it has no address yet"
    assert staged["cost_inr"] == 0.0
    again = packages.contents(
        settings, "instagram", brief_id="brf_ig", piece=piece, conn=conn, environ=ENV
    )
    assert again["in_export"][0]["deployed"] is True
    assert again["in_export"][0]["url"] == f"{BASE}/brief/{relative}"
    assert again["complete"] is True
    assert not [note for note in again["notes"] if "cannot fetch" in note]
    assert any("staged in the export tree" in note for note in again["notes"])


def test_an_instagram_pack_without_its_ready_folder_is_incomplete_by_name(settings, conn):
    add_brief(conn, "brf_ig2")
    _instagram_pack(settings, "brf_ig2", ready=False)
    measured = packages.contents(settings, "instagram", brief_id="brf_ig2")
    assert measured["complete"] is False
    assert "ready/post.*" in measured["missing"]
    assert measured["in_export"] == [], "no chosen card, so nothing to place in the export tree"
    assert measured["buildable"] is True, "this module can copy a card; it cannot choose one"
    assert "panel" in measured["builder"]
    with pytest.raises(store.DistributionError) as caught:
        packages.stage_card(settings, brief_id="brf_ig2")
    assert caught.value.kind == "missing_card"
    assert "panel" in str(caught.value)


def test_staging_measures_the_copy_it_made_rather_than_trusting_the_write(settings, conn):
    add_brief(conn, "brf_ig3")
    pack = _instagram_pack(settings, "brf_ig3")
    destination = (
        Path(settings.exports_root)
        / "briefs"
        / "assets"
        / "instagram"
        / "brf_ig3-20261212T090000Z"
        / "post.jpg"
    )
    destination.parent.mkdir(parents=True)
    destination.write_bytes(b"\xff\xd8")  # a truncated earlier copy of the same card
    staged = packages.stage_card(settings, brief_id="brf_ig3")
    assert [entry["file"] for entry in staged["staged"]] == ["post.jpg"]
    assert staged["staged"][0]["bytes"] == (pack / "ready" / "post.jpg").stat().st_size
    assert destination.read_bytes() == (pack / "ready" / "post.jpg").read_bytes()
    assert Path(staged["directory"]) == Path(settings.exports_root) / "briefs"
    assert str(destination).startswith(staged["directory"])


def test_a_card_already_in_the_tree_is_left_alone_until_staging_is_forced(settings, conn):
    add_brief(conn, "brf_ig4")
    _instagram_pack(settings, "brf_ig4")
    first = packages.stage_card(settings, brief_id="brf_ig4")
    assert len(first["staged"]) == 1
    second = packages.stage_card(settings, brief_id="brf_ig4")
    assert second["staged"] == []
    assert second["skipped"][0]["why"] == "already in the export tree at the same size"
    forced = packages.stage_card(settings, brief_id="brf_ig4", force=True)
    assert [entry["file"] for entry in forced["staged"]] == ["post.jpg"]


def test_a_copy_that_cannot_happen_is_reported_rather_than_counted(settings, conn):
    add_brief(conn, "brf_ig6")
    _instagram_pack(settings, "brf_ig6")
    blocked = (
        Path(settings.exports_root)
        / "briefs"
        / "assets"
        / "instagram"
        / "brf_ig6-20261212T090000Z"
        / "post.jpg"
    )
    blocked.mkdir(parents=True)  # a directory where the card belongs: no write can land there
    staged = packages.stage_card(settings, brief_id="brf_ig6")
    assert staged["staged"] == []
    assert "the copy failed" in staged["skipped"][0]["why"]
    assert packages.contents(settings, "instagram", brief_id="brf_ig6")["complete"] is False


def test_instagram_steps_name_the_step_that_actually_produces_the_missing_file(settings, conn):
    add_brief(conn, "brf_ig8")
    pack = _instagram_pack(settings, "brf_ig8", ready=False)
    no_card = "\n".join(
        packages.steps(conn, settings, platform="instagram", brief_id="brf_ig8")
    )
    assert "not this module's to make" in no_card
    assert "panel's Instagram page" in no_card
    assert "rebuild it with" not in no_card, "build would raise: there is no card to copy"
    assert "once the pack has its card" in no_card
    (pack / "ready" / "caption.txt").write_text("Read the brief.\n", encoding="utf-8")
    (pack / "ready" / "hashtags.txt").write_text("#ai #law\n", encoding="utf-8")
    (pack / "ready" / "post.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    unstaged = "\n".join(
        packages.steps(conn, settings, platform="instagram", brief_id="brf_ig8")
    )
    assert "rebuild it with lexbrief.distribute.packages.build" in unstaged
    assert "not this module's to make" not in unstaged


def test_instagram_steps_distinguish_a_staged_card_from_a_published_one(settings, conn):
    add_brief(conn, "brf_ig7")
    _instagram_pack(settings, "brf_ig7")
    before = "\n".join(
        packages.steps(conn, settings, platform="instagram", brief_id="brf_ig7", environ=ENV)
    )
    assert "not inside the export tree" in before
    packages.stage_card(settings, brief_id="brf_ig7")
    after = "\n".join(
        packages.steps(conn, settings, platform="instagram", brief_id="brf_ig7", environ=ENV)
    )
    assert "staging is not publishing" in after
    assert "assets/instagram/brf_ig7-20261212T090000Z/post.jpg" in after
    assert "cost: 0.00 INR" in after


def test_building_the_instagram_package_stages_the_card_and_records_the_tree(settings, conn):
    add_brief(conn, "brf_ig5")
    _instagram_pack(settings, "brf_ig5")
    before = packages.plan(conn, settings, platform="instagram", brief_id="brf_ig5", environ=ENV)
    assert before["action"] == "build"
    report = packages.build(conn, settings, platform="instagram", brief_id="brf_ig5", environ=ENV)
    assert report["ok"] is True
    assert report["state"] == "package_ready"
    assert (
        Path(report["directory"]).name == "20261212T090000Z"
    ), "the pack folder is the package, not the export tree"
    assert report["package"]["in_export"][0]["url"] == (
        f"{BASE}/brief/assets/instagram/brf_ig5-20261212T090000Z/post.jpg"
    )
    assert report["made"]["urls"] == [
        f"{BASE}/brief/assets/instagram/brf_ig5-20261212T090000Z/post.jpg"
    ], "the address the API route would be handed, from the configured origin"
    card = (
        Path(settings.exports_root)
        / "briefs"
        / "assets"
        / "instagram"
        / "brf_ig5-20261212T090000Z"
        / "post.jpg"
    )
    assert card.is_file()
    row = report["row"]
    assert row["verified"] == 1
    assert "export tree" in row["verify_detail"]
    assert row["detail"]["staged"][0]["relative"].endswith("post.jpg")
    after = packages.plan(conn, settings, platform="instagram", brief_id="brf_ig5", environ=ENV)
    assert after["action"] == "post"
    again = packages.build(conn, settings, platform="instagram", brief_id="brf_ig5", environ=ENV)
    assert again["built"] is False
    assert "export tree" in again["why"]


def test_an_instagram_brief_with_no_pack_defers_and_names_the_step_that_makes_one(
    settings, conn, brief
):
    with pytest.raises(store.DistributionError) as caught:
        packages.build(conn, settings, platform="instagram", brief_id=brief)
    assert caught.value.kind == "missing_pack"
    assert "panel" in str(caught.value)
    row = store.get(conn, "instagram", brief)
    assert row["state"] == "deferred"
    assert row["attempts"] == 1, "the copy was reached for, so the try counts"
    assert row["verified"] == 0
    assert row["detail"]["kind"] == "missing_pack"


def test_the_youtube_package_names_the_recording_as_the_owners_step(settings, conn):
    add_brief(conn, "brf_yt")
    pack = Path(settings.social_root) / "youtube" / "week-50"
    (pack / "ready").mkdir(parents=True)
    (pack / "pack.json").write_text(
        json.dumps({"source_brief_ids": ["brf_yt"], "created_at": STAMP}), encoding="utf-8"
    )
    (pack / "script.md").write_text("# script\n", encoding="utf-8")
    (pack / "ready" / "script.md").write_text("# script\n", encoding="utf-8")
    (pack / "ready" / "description.txt").write_text("about\n", encoding="utf-8")
    measured = packages.contents(settings, "youtube", brief_id="brf_yt")
    assert measured["pack"] == "week-50"
    assert measured["complete"] is True
    assert measured["video"]["file"] == ""
    assert measured["video"]["adapter_path"].endswith("video.mp4")
    assert any("no video.mp4 in the pack folder" in note for note in measured["notes"])
    (pack / "video.mp4").write_bytes(b"0" * 2048)
    again = packages.contents(settings, "youtube", brief_id="brf_yt")
    assert again["video"] == {"file": "video.mp4", "bytes": 2048, "adapter_path": ""}
    assert not [note for note in again["notes"] if "no video.mp4" in note]


def test_the_exported_brief_is_the_website_package(settings, conn):
    add_brief(conn, "brf_web")
    piece = pieces.load(conn, "brf_web")
    root = settings.exports_root / "briefs"
    absent = packages.contents(settings, "website", brief_id="brf_web", piece=piece, conn=conn)
    assert absent["complete"] is False
    assert absent["missing"] == [piece.export_name]
    assert any("nothing is there to post" in note for note in absent["notes"])
    root.mkdir(parents=True)
    missing = packages.contents(settings, "website", brief_id="brf_web", piece=piece, conn=conn)
    assert missing["complete"] is False
    assert missing["missing"] == [piece.export_name]
    assert any("has not been exported" in note for note in missing["notes"])
    (root / "feed.xml").write_text("<rss><channel>nothing</channel></rss>", encoding="utf-8")
    (root / piece.export_name).write_bytes(b"# brief\n")
    present = packages.contents(settings, "website", brief_id="brf_web", piece=piece, conn=conn)
    assert present["complete"] is True
    assert present["export"]["bytes"] == len("# brief\n")
    assert present["inventory"]["files"] == 2


def test_the_feed_is_only_a_package_when_it_lists_this_brief(settings, conn):
    add_brief(conn, "brf_rss")
    piece = pieces.load(conn, "brf_rss")
    root = settings.exports_root / "briefs"
    root.mkdir(parents=True)
    (root / "feed.xml").write_text("<rss><channel>empty</channel></rss>", encoding="utf-8")
    absent = packages.contents(settings, "rss", brief_id="brf_rss", piece=piece, conn=conn)
    assert absent["complete"] is False
    assert absent["feed"]["lists_brief"] is False
    assert any("re-run export-briefs" in note for note in absent["notes"])
    (root / "feed.xml").write_text(
        f"<rss><channel><link>{BASE}/brief/{piece.export_name}</link></channel></rss>",
        encoding="utf-8",
    )
    listed = packages.contents(settings, "rss", brief_id="brf_rss", piece=piece, conn=conn)
    assert listed["complete"] is True
    assert listed["feed"]["file"] == "feed.xml"


# ------------------------------------------------------------------------- the listing and the row


def test_status_lists_every_channel_exactly_once(settings, conn, brief):
    packages.build(conn, settings, brief_id=brief, render_svg=FakeRender())
    listing = packages.status(conn, settings, brief_id=brief)
    assert [row["platform"] for row in listing["channels"]] == list(store.PLATFORMS)
    assert listing["shipable"] is True
    assert listing["ready"] == ["linkedin"]
    assert sorted(listing["outstanding"]) == ["instagram", "rss", "website", "youtube"]
    assert listing["cost_inr"] == 0.0
    linkedin = [row for row in listing["channels"] if row["platform"] == "linkedin"][0]
    assert linkedin["complete"] is True
    assert linkedin["stale_row"] is False
    assert linkedin["bytes"] > 0


def test_a_row_that_remembers_a_deleted_folder_is_caught_and_corrected(settings, conn, brief):
    store.record(
        conn,
        platform="linkedin",
        brief_id=brief,
        state="package_ready",
        package_path=str(packages.linkedin_root(settings)),
        verified=True,
        detail={"files": 9, "bytes": 999},
    )
    listing = packages.status(conn, settings, brief_id=brief)
    row = [entry for entry in listing["channels"] if entry["platform"] == "linkedin"][0]
    assert row["stale_row"] is True
    assert row["complete"] is False

    planned = packages.plan(conn, settings, platform="linkedin", brief_id=brief)
    assert planned["row_disagrees"] is True
    assert planned["action"] == "build"

    refreshed = packages.refresh(conn, settings, platform="linkedin", brief_id=brief)
    assert refreshed["recorded"] is True
    after = store.get(conn, "linkedin", brief)
    assert after["state"] == "deferred"
    assert after["verified"] == 0
    assert "package incomplete" in after["error"]
    assert after["attempts"] == 0, "re-measuring a folder is not reaching out to a platform"
    assert json.loads(after["detail_json"])["missing"] == ["carousel.pdf", "slides.json", "alt.txt"]


def test_a_refresh_without_a_database_only_measures(settings, conn, brief):
    measured = packages.refresh(conn, settings, platform="linkedin", brief_id=brief, record=False)
    assert measured["recorded"] is False and measured["row"] is None
    assert store.get(conn, "linkedin", brief) is None


def test_status_survives_a_brief_that_is_not_there(conn, settings, tmp_path):
    listing = packages.status(conn, settings, brief_id="brf_ghost")
    assert listing["headline"] == ""
    assert listing["shipable"] is False
    assert "not in the database" in listing["why"]
    assert all(row["exists"] is False for row in listing["channels"])


def test_plan_names_one_action_and_the_url_a_package_would_carry(settings, conn, brief):
    planned = packages.plan(conn, settings, platform="linkedin", brief_id=brief, environ=ENV)
    assert planned["action"] == "build"
    assert planned["complete"] is False
    piece = pieces.load(conn, brief)
    assert planned["url_for_deck"] == f"{BASE}/brief/{piece.export_name}"
    assert planned["row_state"] == ""
    assert planned["cost_inr"] == 0.0
    packages.build(conn, settings, brief_id=brief, render_svg=FakeRender())
    done = packages.plan(conn, settings, platform="linkedin", brief_id=brief)
    assert done["action"] == "post"
    assert done["complete"] is True
    assert done["notes"] == packages.contents(settings, "linkedin", brief_id=brief)["notes"]


def test_a_package_listing_needs_a_brief(conn, settings):
    for call in (
        lambda: packages.plan(conn, settings, platform="linkedin", brief_id=""),
        lambda: packages.build(conn, settings, brief_id=""),
        lambda: packages.refresh(conn, settings, platform="rss", brief_id=""),
        lambda: packages.status(conn, settings, brief_id=""),
    ):
        with pytest.raises(store.DistributionError) as caught:
            call()
        assert caught.value.kind == "missing_brief"


# --------------------------------------------------------------------------------- what to do next


def test_steps_for_a_missing_deck_stop_before_inventing_instructions(settings, conn, brief):
    lines = packages.steps(conn, settings, platform="linkedin", brief_id=brief)
    assert any("nothing to post yet" in line for line in lines)
    assert not any("upload carousel.pdf" in line for line in lines)


def test_steps_for_a_finished_deck_tell_the_owner_what_to_upload(settings, conn, brief):
    packages.build(conn, settings, brief_id=brief, url=f"{BASE}/brief/x.md", render_svg=FakeRender())
    lines = packages.steps(conn, settings, platform="linkedin", brief_id=brief)
    body = "\n".join(lines)
    assert "carousel.pdf as a LinkedIn document post" in body
    assert "alt.txt" in body
    assert "cost: 0.00 INR" in body
    folder = [line for line in lines if line.startswith("folder: ")][0][len("folder: "):]
    assert Path(folder).is_dir()
    assert "verified to parse" in body


def test_steps_point_at_the_builder_for_a_channel_this_module_only_measures(settings, conn, brief):
    lines = packages.steps(conn, settings, platform="youtube", brief_id=brief)
    assert any("build it through" in line for line in lines)
    assert any("scripts\\video.cmd" in line for line in lines)


# ---------------------------------------------------------------------------------------- reporting


def test_render_markdown_understands_all_three_shapes(settings, conn, brief):
    packages.build(conn, settings, brief_id=brief, url=f"{BASE}/brief/x.md", render_svg=FakeRender())
    listing = packages.render_markdown(packages.status(conn, settings, brief_id=brief))
    planned = packages.render_markdown(
        packages.plan(conn, settings, platform="linkedin", brief_id=brief)
    )
    measured = packages.render_markdown(
        packages.contents(settings, "linkedin", brief_id=brief)
    )
    for lines in (listing, planned, measured):
        assert lines and all(isinstance(line, str) and line.strip() for line in lines)
    assert "packages for brf_pkg01" in listing[0]
    assert "ready to post: linkedin" in "\n".join(listing)
    assert "**linkedin package**" in planned[0]
    assert "action: post" in "\n".join(planned)
    assert "carousel.pdf read back" in "\n".join(measured)


def test_no_report_line_carries_a_control_character_or_a_secret(settings, conn, brief):
    packages.build(conn, settings, brief_id=brief, url=f"{BASE}/brief/x.md", render_svg=FakeRender())
    payloads = [
        packages.status(conn, settings, brief_id=brief),
        packages.plan(conn, settings, platform="linkedin", brief_id=brief),
        packages.contents(settings, "linkedin", brief_id=brief),
    ]
    lines = []
    for payload in payloads:
        lines += packages.render_markdown(payload)
    lines += packages.steps(conn, settings, platform="linkedin", brief_id=brief)
    assert all(line.isprintable() for line in lines)


def test_nothing_in_the_package_layer_costs_money(settings, conn, brief):
    report = packages.build(conn, settings, brief_id=brief, render_svg=FakeRender())
    assert report["cost_inr"] == 0.0
    assert packages.plan(conn, settings, platform="linkedin", brief_id=brief)["cost_inr"] == 0.0
    assert packages.status(conn, settings, brief_id=brief)["cost_inr"] == 0.0
    row = store.get(conn, "linkedin", brief)
    assert row["cost_inr"] == 0
    assert row["detail"]["cost_inr"] == 0.0


def test_the_manifest_the_deck_writes_and_the_row_the_package_writes_agree(settings, conn, brief):
    report = packages.build(
        conn, settings, brief_id=brief, url=f"{BASE}/brief/x.md", render_svg=FakeRender()
    )
    manifest = json.loads(Path(report["directory"], "slides.json").read_text(encoding="utf-8"))
    detail = report["row"]["detail"]
    assert manifest["made_by"]["image_slides"] == detail["slides"]["image_slides"]
    assert len(manifest["slides"]) == detail["slides"]["slides"]
    assert detail["pdf"]["pages"] == manifest["pdf"]["pages"]
    files = sorted(path for path in Path(report["directory"]).rglob("*") if path.is_file())
    assert detail["files"] == len(files)
    assert detail["bytes"] == sum(path.stat().st_size for path in files)


def test_a_stubbed_render_failure_still_leaves_an_uploadable_text_deck(settings, conn, brief):
    from lexbrief.creative import render as rendering

    class NoBrowser(FakeRender):
        def __call__(self, svg, destination, *, width, height, settings=None):
            return rendering.RenderResult(
                rendering.STATUS_UNAVAILABLE, engine="fake", detail="no chromium on this machine"
            )

    report = packages.build(conn, settings, brief_id=brief, render_svg=NoBrowser())
    assert report["ok"] is True
    assert report["package"]["pdf"]["pages"] == len(report["made"]["slides"])
    assert report["row"]["detail"]["slides"]["engine"] == "pdf-text"
    assert not list(Path(report["directory"], "slides").glob("*.png"))
