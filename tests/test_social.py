"""Instagram and YouTube packs using a fake model and fake card renders."""

from __future__ import annotations

import base64
import json
import struct
import zlib
from pathlib import Path

import pytest

from lexbrief.ai.client import ModelResult
from lexbrief.config import Settings
from lexbrief.creative import library
from lexbrief.creative import render as rendering
from lexbrief.publishing import approve_brief
from lexbrief.social import images, instagram, youtube
from lexbrief.social.images import ImageError
from lexbrief.storage.repo import Repository, connect

NOW = "2026-11-08T11:00:00+00:00"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9Z0ZkAAAAASUVORK5CYII="
)


def png_bytes(width: int, height: int) -> bytes:
    """A PNG of exactly the pixels asked for, so the renderer's size check passes."""

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + b"\x10\x20\x30" * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 1))
        + chunk(b"IEND", b"")
    )


class FakeClient:
    def __init__(self, payloads: list[dict]):
        self.payloads = list(payloads)
        self.calls: list[str] = []

    def ensure_ready(self) -> dict:
        return {"reachable": True}

    def generate_json(self, prompt, *, system, num_predict, attempts=2, **labels):
        self.calls.append(prompt)
        payload = self.payloads.pop(0)
        return ModelResult(
            payload=payload,
            raw=json.dumps(payload),
            thinking="",
            metrics={"eval_count": 42, "total_duration": 1000},
            attempts=1,
        )


def _settings(monkeypatch, tmp_path) -> Settings:
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(tmp_path / "test.db"))
    monkeypatch.setenv("LEXBRIEF_LOGS_ROOT", str(tmp_path / "logs"))
    monkeypatch.setenv("LEXBRIEF_REPORTS_ROOT", str(tmp_path / "reports"))
    monkeypatch.setenv("LEXBRIEF_EXPORTS_ROOT", str(tmp_path / "exports"))
    monkeypatch.setenv("LEXBRIEF_SOCIAL_ROOT", str(tmp_path / "social"))
    monkeypatch.setenv("LEXBRIEF_BACKUPS_ROOT", str(tmp_path / "backups"))
    monkeypatch.setenv("LEXBRIEF_ADMIN_ROOT", str(tmp_path / "admin"))
    monkeypatch.setenv("LEXBRIEF_DEPLOY_MODE", "none")
    return Settings.from_env()


def _seed_published(settings: Settings, deployment: bool = False) -> Repository:
    repo = Repository(connect(settings.database_file))
    article = {
        "article_id": "a1",
        "source": "barandbench",
        "domain": "law",
        "url": "https://example.test/a1",
        "canonical_url": "https://example.test/a1",
        "title": "Court holds founder liable",
        "author": "",
        "published_at": NOW,
        "summary": "",
        "cleaned_text": "The court held the founder liable for fraudulent trading.",
        "content_hash": "hash-a1",
        "content_chars": 60,
        "fetched_at": NOW,
        "ingested_at": NOW,
        "raw_json": "{}",
    }
    repo.insert_article(article)
    repo.create_event(event_id="evt_1", domain="law", title="T", event_date=NOW, now=NOW)
    repo.attach_article(event_id="evt_1", article=article, similarity=1.0, now=NOW)
    repo.upsert_brief(
        {
            "brief_id": "brf_evt_1",
            "event_id": "evt_1",
            "model": "deepseek-r1:latest",
            "prompt_version": "v3",
            "status": "ok",
            "headline": "Court holds founder liable for fraudulent trading",
            "lead": "A court held the founder liable.",
            "what_happened": "The judgment followed an investigation.",
            "body": "A court held the founder liable.",
            "why_it_matters": "The ruling changes the winding up.",
            "key_points": ["Liability established", "Final award pending"],
            "caveats": [],
            "word_count": 20,
            "source_count": 1,
            "context": {},
            "raw_output": "{}",
            "error": "",
            "created_at": NOW,
            "updated_at": NOW,
        }
    )
    if deployment:
        approve_brief(settings, repo, "brf_evt_1", deploy=False)
    return repo


CAPTION = {
    "caption": (
        "A court held a founder liable for fraudulent trading, ending a long dispute "
        "over how the business was run and how its debts were recorded. The judgment "
        "sets out what the bench found, why the conduct mattered and what happens to "
        "the group as it is wound up. For creditors, the ruling clarifies who can be "
        "pursued and on what basis. For founders, it is a reminder that control "
        "carries duties that survive insolvency. LexBrief explains the facts, the "
        "reasoning and the practical next steps in plain language, with the caveats "
        "that remain open on appeal."
    ),
    "hashtags": ["law", "#India", "insolvency"],
    "image_prompt": "A square editorial photograph of a closed ledger on a courtroom desk, no text.",
    "alt_text": "A closed ledger on a wooden desk",
}
REVIEW = {
    "relevance": 8,
    "quality": 9,
    "instagram_suitability": 7,
    "problems": ["Hashtags could be more specific"],
    "verdict": "publish",
}


def _fake_images(conn, out_dir, *, count=4, **kwargs):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    saved = []
    for index in range(1, min(count, 2) + 1):
        path = out_dir / f"{index:02d}.png"
        path.write_bytes(PNG)
        saved.append(
            {
                "name": path.name,
                "path": str(path),
                "index": index,
                "width": 1024,
                "height": 1024,
                "template": "square",
                "role": "square",
                "expected": [1024, 1024],
            }
        )
    return saved


def test_instagram_pack_needs_a_published_brief(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    repo = _seed_published(settings, deployment=False)
    with pytest.raises(instagram.InstagramError):
        instagram.generate_pack(
            settings, repo, "brf_evt_1", images=False, client=FakeClient([CAPTION])
        )
    repo.conn.close()


def test_instagram_pack_generates_caption_images_and_review(
    monkeypatch, tmp_path
):
    settings = _settings(monkeypatch, tmp_path)
    repo = _seed_published(settings, deployment=True)
    monkeypatch.setattr(instagram, "generate_images", _fake_images)
    client = FakeClient([CAPTION, REVIEW])

    pack = instagram.generate_pack(settings, repo, "brf_evt_1", client=client)
    assert pack["status"] == "reviewed"
    assert pack["caption"].startswith("A court held")
    assert pack["hashtags"] == ["#law", "#India", "#insolvency"]
    assert len(pack["images"]) == 2
    assert pack["review"]["scores"] == {
        "relevance": 8,
        "quality": 9,
        "instagram_suitability": 7,
    }
    assert pack["review"]["average"] == 8.0
    assert pack["review"]["verdict"] == "publish"
    assert "cannot inspect pixels" in pack["review"]["limitation"]
    assert pack["review"]["per_image"]["01.png"]["score"] == 10
    assert len(client.calls) == 2

    directory = tmp_path / "social" / "instagram" / "brf_evt_1" / pack["pack_id"].split("/")[1]
    assert (directory / "pack.json").is_file()
    assert (directory / "caption.md").is_file()
    assert (directory / "review.json").is_file()
    assert len(list((directory / "images").glob("*.png"))) == 2

    listed = instagram.list_packs(settings)
    assert listed[0]["pack_id"] == pack["pack_id"]

    chosen = instagram.choose_image(settings, pack["pack_id"], "01.png")
    assert chosen["image"] == "01.png"
    assert instagram.load_pack(settings, pack["pack_id"])["chosen"]["image"] == "01.png"
    with pytest.raises(instagram.InstagramError):
        instagram.choose_image(settings, pack["pack_id"], "../../admin.json")

    regenerated = instagram.regenerate_images(
        settings, pack["pack_id"], client=FakeClient([REVIEW])
    )
    assert regenerated["status"] == "reviewed"
    assert regenerated["chosen"] == {}
    repo.conn.close()


def test_regenerate_reports_friendly_local_engine_failure(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    repo = _seed_published(settings, deployment=True)
    monkeypatch.setattr(instagram, "generate_images", _fake_images)
    pack = instagram.generate_pack(
        settings, repo, "brf_evt_1", client=FakeClient([CAPTION, REVIEW])
    )

    def fail(*_args, **_kwargs):
        raise ImageError(
            "square: deferred — 340 MB free, below the 1500 MB floor"
        )

    monkeypatch.setattr(instagram, "generate_images", fail)
    with pytest.raises(instagram.InstagramError, match="memory"):
        instagram.regenerate_images(
            settings, pack["pack_id"], client=FakeClient([]), repo=repo
        )

    reloaded = instagram.load_pack(settings, pack["pack_id"])
    assert reloaded["status"] == "image_failed"
    assert "Regenerate images" in reloaded["error"]
    assert "1500 MB floor" in reloaded["error_detail"]
    assert reloaded["images"] == []
    repo.conn.close()


def test_failed_generations_leave_no_pack_directory(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    repo = _seed_published(settings, deployment=True)

    with pytest.raises(instagram.InstagramError):
        instagram.generate_pack(
            settings, repo, "brf_evt_1", images=False, client=FakeClient([{}])
        )
    assert instagram.list_packs(settings) == []

    with pytest.raises(youtube.YouTubeError):
        youtube.generate_weekly_pack(
            settings,
            repo,
            client=FakeClient(
                [
                    {
                        "title_options": ["Only a title"],
                        "hook": "",
                        "outro": "",
                        "chapters": [],
                        "description": "",
                    }
                ]
            ),
        )
    assert youtube.list_youtube_packs(settings) == []
    repo.conn.close()


def test_image_error_mentions_playwright_install(monkeypatch):
    message, detail = instagram._image_error(
        ImageError(
            "square: unavailable — no Chromium build under "
            "C:\\Users\\m\\AppData\\Local\\ms-playwright (playwright install chromium "
            "downloads it — an owner decision, not automatic)"
        )
    )
    assert "playwright install chromium" in message
    assert "owner decision" in message
    assert detail.startswith("square: unavailable")


def test_image_error_names_the_engine_reasons_not_a_website():
    """Every local reason gets a local answer. Nothing here waits on a remote service."""
    nothing = instagram._image_error(
        ImageError(
            "square: skipped — nothing to draw for itm_1: the stored piece has no headline, "
            "no lead and no figures. Write or fix the brief first."
        )
    )
    assert "decoration" in nothing[0]
    assert "anti-bot" not in nothing[0].lower()
    assert "ai-text-to-image-generator" in nothing[0]  # the manual route is offered

    busy = instagram._image_error(ImageError("story: deferred — a render is already running: locked"))
    assert "one browser at a time" in busy[0]

    unmirrored = instagram._image_error(
        ImageError("no content item for brf_x. Cards are made from stored pieces.")
    )
    assert "Approve the brief first" in unmirrored[0]

    caller_bug = instagram._image_error(
        ImageError("cards are drawn from stored rows, so a pack needs the database. Nothing was written.")
    )
    assert "bug in the caller" in caller_bug[0]

    other = instagram._image_error(ImageError("could not write C:\\x\\y.png: disk full"))
    assert other[0].startswith("No cards could be drawn:")
    assert "disk full" in other[1]


def test_short_caption_gets_one_bounded_rewrite(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    repo = _seed_published(settings, deployment=True)
    monkeypatch.setattr(instagram, "generate_images", _fake_images)
    short = {**CAPTION, "caption": "A court held the founder liable."}
    long_caption = " ".join(
        ["The court held the founder liable for fraudulent trading."] * 12
    )
    client = FakeClient([short, {"caption": long_caption}, REVIEW])

    pack = instagram.generate_pack(settings, repo, "brf_evt_1", client=client)
    assert instagram._caption_words(pack["caption"]) == 108
    assert pack["hashtags"] == ["#law", "#India", "#insolvency"]
    assert "rewrite only the caption" in client.calls[1].lower()
    assert len(client.calls) == 3
    repo.conn.close()


def test_instagram_review_rejects_bad_scores(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    repo = _seed_published(settings, deployment=True)
    monkeypatch.setattr(instagram, "generate_images", _fake_images)
    pack = instagram.generate_pack(
        settings,
        repo,
        "brf_evt_1",
        client=FakeClient(
            [CAPTION, {"relevance": 4, "quality": 5, "instagram_suitability": 6,
                       "problems": ["off topic"], "verdict": "publish"}]
        ),
    )
    assert pack["review"]["verdict"] == "revise"
    assert pack["review"]["average"] == 5.0
    repo.conn.close()


def test_delete_instagram_pack(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    repo = _seed_published(settings, deployment=True)
    monkeypatch.setattr(instagram, "generate_images", _fake_images)
    pack = instagram.generate_pack(
        settings, repo, "brf_evt_1", client=FakeClient([CAPTION, REVIEW])
    )
    instagram.delete_pack(settings, pack["pack_id"])
    assert instagram.list_packs(settings) == []
    with pytest.raises(instagram.InstagramError):
        instagram.delete_pack(settings, pack["pack_id"])
    repo.conn.close()


YOUTUBE = {
    "title_options": ["The ruling that changes insolvency", "Founder liability explained", "What the court held"],
    "hook": "A founder is now personally liable. Here is why it matters.",
    "chapters": [
        {"title": "The judgment", "talking_points": ["The court held the founder liable", "The investigation took years"]},
        {"title": "What changes", "talking_points": ["Winding up rules shift"]},
    ],
    "outro": "Watch this space for the final award.",
    "description": "A short explainer on the founder-liability ruling and what it changes.",
    "tags": ["law", "insolvency", "india"],
    "thumbnail_idea": "A closed ledger beside a court seal.",
}


def test_youtube_pack_is_built_from_published_briefs(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    repo = _seed_published(settings, deployment=True)
    client = FakeClient([YOUTUBE])
    pack = youtube.generate_weekly_pack(
        settings, repo, label="2026-W45", client=client
    )
    assert pack["week"] == "2026-W45"
    assert pack["source_brief_ids"] == ["brf_evt_1"]
    assert pack["title_options"][0].startswith("The ruling")
    assert len(pack["chapters"]) == 2
    assert pack["status"] == "ready"
    assert len(client.calls) == 1
    assert "one model call" not in client.calls[0]

    directory = tmp_path / "social" / "youtube" / "2026-W45"
    assert (directory / "pack.json").is_file()
    script = (directory / "script.md").read_text(encoding="utf-8")
    assert "## Hook" in script
    assert "Chapter 1: The judgment" in script
    assert "insolvency" in script

    packs = youtube.list_youtube_packs(settings)
    assert packs[0]["pack_name"] == "2026-W45"
    youtube.delete_youtube_pack(settings, "2026-W45")
    assert youtube.list_youtube_packs(settings) == []
    repo.conn.close()


def test_youtube_without_published_briefs_is_refused(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    repo = _seed_published(settings, deployment=False)
    with pytest.raises(youtube.YouTubeError):
        youtube.generate_weekly_pack(
            settings, repo, label="2026-W45", client=FakeClient([YOUTUBE])
        )
    repo.conn.close()


def test_youtube_refuses_incomplete_outline(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    repo = _seed_published(settings, deployment=True)

    truncated = {**YOUTUBE, "description": "This description stops mid"}
    with pytest.raises(youtube.YouTubeError, match="truncated"):
        youtube.generate_weekly_pack(
            settings, repo, label="2026-W45", client=FakeClient([truncated])
        )
    no_tags = {**YOUTUBE, "tags": []}
    with pytest.raises(youtube.YouTubeError, match="no tags"):
        youtube.generate_weekly_pack(
            settings, repo, label="2026-W45", client=FakeClient([no_tags])
        )
    assert youtube.list_youtube_packs(settings) == []
    repo.conn.close()


def test_instagram_review_forces_revise_when_caption_is_short(
    monkeypatch, tmp_path
):
    settings = _settings(monkeypatch, tmp_path)
    repo = _seed_published(settings, deployment=True)
    monkeypatch.setattr(instagram, "generate_images", _fake_images)
    short = dict(CAPTION, caption="A court held a founder liable.")
    client = FakeClient(
        [short, {"caption": "Still too short."}, REVIEW]
    )
    pack = instagram.generate_pack(settings, repo, "brf_evt_1", client=client)
    # A rewrite that is still out of range is not accepted.
    assert pack["caption"] == "A court held a founder liable."
    assert pack["review"]["verdict"] == "revise"
    assert any("target is 90-160" in item for item in pack["review"]["problems"])
    assert len(client.calls) == 3
    repo.conn.close()


def test_image_checks_penalise_small_or_non_square_files():
    checks = instagram._image_checks(
        [
            {
                "name": "wide.jpg",
                "width": 512,
                "height": 512,
                "bytes": 1000,
            },
            {"name": "odd.jpg", "width": 1200, "height": 800, "bytes": 90000},
            {"name": "good.jpg", "width": 768, "height": 768, "bytes": 90000},
        ]
    )
    assert checks["wide.jpg"]["score"] < 8
    assert "small (512px)" in checks["wide.jpg"]["notes"]
    assert "not square" in checks["odd.jpg"]["notes"]
    assert checks["good.jpg"]["score"] == 10
    assert checks["good.jpg"]["notes"] == []


def test_generate_images_needs_a_database_and_a_piece(tmp_path):
    with pytest.raises(ImageError, match="needs the database"):
        images.generate_images(None, tmp_path / "images")
    with pytest.raises(ImageError, match="needs the database"):
        images.generate_images(object(), tmp_path / "images")
    assert list(tmp_path.iterdir()) == []


def test_generate_images_names_a_brief_the_mirror_has_not_reached(tmp_path, monkeypatch):
    """A brief with no content item has no media address, so nothing is written to "unnamed"."""
    settings = _settings(monkeypatch, tmp_path)
    repo = _seed_published(settings, deployment=True)
    repo.conn.execute("DELETE FROM content_items")
    with pytest.raises(ImageError, match="backfill"):
        images.generate_images(
            repo.conn, tmp_path / "images", brief_id="brf_evt_1", settings=settings
        )
    assert not (tmp_path / "images").exists()
    repo.conn.close()


def test_pack_images_are_the_library_files_copied_into_the_pack(monkeypatch, tmp_path):
    """The seam the pack calls, run end to end: files land, rows point at them, nothing costs money.

    The browser is the seam rather than a real Chromium because this laptop cannot always free
    1.5 GB for a launch; what is under test is the pack's own path — draw, register, copy, report.
    """
    settings = _settings(monkeypatch, tmp_path)
    repo = _seed_published(settings, deployment=True)
    # The memory gate protects a browser launch this test never starts, because the browser is a
    # seam. Patching the reading rather than the gate keeps the assertion about the pack, not the
    # amount of RAM the laptop happens to have free.
    monkeypatch.setattr(rendering, "_free_mb", lambda: 4096.0)
    out_dir = tmp_path / "social-images"
    seen: list[str] = []
    asked: list[tuple[int, int]] = []

    def browser(_html, width, height, _scale, _timeout):
        asked.append((int(width), int(height)))
        return png_bytes(int(width), int(height))

    made = images.generate_images(
        repo.conn,
        out_dir,
        brief_id="brf_evt_1",
        settings=settings,
        screenshot=browser,
        on_progress=seen.append,
    )
    assert made, "the engine reported success with no files"
    assert asked, "nothing was rendered"
    assert all(Path(record["path"]).is_file() for record in made)
    assert all(record["licence"].startswith("LexBrief original") for record in made)
    assert {record["source"] for record in made} == {"local-graphics"}
    assert [record["index"] for record in made] == list(range(1, len(made) + 1))
    assert any("₹0" in line for line in seen)
    for record in made:
        row = library.get_asset(repo.conn, record["asset_id"])
        assert row is not None and row["status"] == "ready"
        assert Path(row["path"]).is_file()
        # The pack copy is a copy; the addressed library file stays the record.
        assert Path(record["original"]).is_file()
        assert Path(record["path"]) != Path(record["original"])
        assert record["expected"] == [record["width"], record["height"]]
    assert len({record["template"] for record in made}) == len(made)
    repo.conn.close()


def test_pack_image_shape_checks_follow_the_slot_not_a_square():
    """A 9:16 story frame is correct for its slot and must not be scored as "not square"."""
    checks = instagram._image_checks(
        [
            {"name": "01.png", "width": 1080, "height": 1080, "bytes": 90_000,
             "expected": [1080, 1080], "role": "square"},
            {"name": "03.png", "width": 1080, "height": 1920, "bytes": 90_000,
             "expected": [1080, 1920], "role": "story"},
            {"name": "04.png", "width": 1080, "height": 1080, "bytes": 90_000,
             "expected": [1080, 1920], "role": "story"},
        ]
    )
    assert checks["01.png"]["notes"] == []
    assert checks["03.png"]["notes"] == []
    assert checks["04.png"]["notes"] == ["not the 1080x1920 shape it was drawn for"]
    assert instagram._technical_score(
        [{"width": 1080, "height": 1920, "bytes": 90_000, "expected": [1080, 1920]}]
    )["issues"] == ["fewer than two images to choose from"]


def test_instagram_ready_folder_and_mark_posted(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    repo = _seed_published(settings, deployment=True)
    monkeypatch.setattr(instagram, "generate_images", _fake_images)
    pack = instagram.generate_pack(
        settings, repo, "brf_evt_1", client=FakeClient([CAPTION, REVIEW])
    )
    # No ready folder and no posting until an image is chosen.
    assert instagram.load_pack(settings, pack["pack_id"])["ready_exists"] is False
    with pytest.raises(instagram.InstagramError):
        instagram.build_ready_pack(settings, pack["pack_id"])
    with pytest.raises(instagram.InstagramError):
        instagram.mark_posted(settings, pack["pack_id"])

    chosen = instagram.choose_image(settings, pack["pack_id"], "01.png")
    assert chosen["ready_dir"]
    ready = Path(chosen["ready_dir"])
    assert (ready / "caption.txt").read_text(encoding="utf-8").strip() == pack["caption"].strip()
    assert (ready / "hashtags.txt").read_text(encoding="utf-8").strip() == "#law #India #insolvency"
    assert (ready / "post.png").read_bytes() == PNG
    metadata = (ready / "metadata.txt").read_text(encoding="utf-8")
    assert "brf_evt_1" in metadata
    assert "relevance: 8/10" in metadata
    assert "Manual upload" in metadata

    loaded = instagram.load_pack(settings, pack["pack_id"])
    assert loaded["ready_exists"] is True
    assert loaded["posted"] == {}

    posted = instagram.mark_posted(settings, pack["pack_id"], actor="editor")
    assert posted["actor"] == "editor"
    assert posted["pack_id"] == pack["pack_id"]
    assert instagram.load_pack(settings, pack["pack_id"])["posted"]["actor"] == "editor"
    assert instagram.list_packs(settings)[0]["posted"]["actor"] == "editor"
    assert instagram.list_packs(settings)[0]["ready_exists"] is True

    # Regenerating images clears the choice, the ready folder and posted state.
    instagram.regenerate_images(settings, pack["pack_id"], client=FakeClient([REVIEW]))
    after = instagram.load_pack(settings, pack["pack_id"])
    assert after["chosen"] == {}
    assert after["posted"] == {}
    assert after["ready_exists"] is False
    assert not ready.exists()
    repo.conn.close()


def test_youtube_ready_folder_is_built_and_rebuildable(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    repo = _seed_published(settings, deployment=True)
    pack = youtube.generate_weekly_pack(
        settings, repo, label="2026-W45", client=FakeClient([YOUTUBE])
    )
    assert pack["ready_exists"] is True
    ready = Path(pack["ready_dir"])
    assert (ready / "script.md").read_text(encoding="utf-8").startswith("# YouTube pack")
    titles = (ready / "titles.txt").read_text(encoding="utf-8").strip().splitlines()
    assert titles == pack["title_options"]
    assert (ready / "description.txt").read_text(encoding="utf-8").strip() == pack["description"]
    assert (ready / "tags.txt").read_text(encoding="utf-8").strip() == "law, insolvency, india"
    assert "ledger" in (ready / "thumbnail.txt").read_text(encoding="utf-8")
    assert youtube.list_youtube_packs(settings)[0]["ready_exists"] is True

    # Rebuild overwrites cleanly, removing stale files.
    (ready / "stale.txt").write_text("old", encoding="utf-8")
    youtube.build_ready_pack(settings, "2026-W45")
    assert not (ready / "stale.txt").exists()
    assert (ready / "script.md").is_file()
    repo.conn.close()
