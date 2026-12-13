"""SEO where it actually ships: inside ``export-briefs`` and inside ``approve``.

The other four SEO suites test the modules. This one tests the seam, because a bundle nobody
renders into a file is a library and not a feature:

* the front matter and the ``<script>`` block arrive in the same Markdown page the site serves, and
  the URL inside the block is the URL the feed and the sitemap give that page;
* the sitemap and the feed are built from one list, so they cannot disagree about which pages exist;
* a defect in the SEO layer cannot stop a brief being written — the export is the thing the owner
  has relied on for months, and metadata added this week is never worth losing a page over;
* and a directory the real exporter produced passes the real audit, which is the phase's acceptance
  line read the only way it can be read: against the artefacts, not against fixtures.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import unquote

import pytest

from lexbrief.pipeline_cli import _brief_filename, _render_brief_markdown, main
from lexbrief.seo import audit, structured
from lexbrief.storage.repo import Repository, connect

NOW = "2026-12-11T12:00:00+00:00"
BASE = "https://mohitsbrief.example"


def _set_env(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(tmp_path / "test.db"))
    monkeypatch.setenv("LEXBRIEF_LOGS_ROOT", str(tmp_path / "logs"))
    monkeypatch.setenv("LEXBRIEF_REPORTS_ROOT", str(tmp_path / "reports"))
    monkeypatch.setenv("LEXBRIEF_EXPORTS_ROOT", str(tmp_path / "exports"))
    monkeypatch.setenv("LEXBRIEF_BACKUPS_ROOT", str(tmp_path / "backups"))
    monkeypatch.setenv("LEXBRIEF_SOCIAL_ROOT", str(tmp_path / "social"))
    monkeypatch.setenv("LEXBRIEF_FEED_URL", BASE)
    monkeypatch.setenv("LEXBRIEF_DEPLOY_MODE", "none")


#: One story, one brief written from it. The brief may not assert anything its own source does not
#: contain, because ``approve`` runs the verification gate and a fixture that trips it would be a
#: fixture that needs an override — which is a different test with a different name.
STORIES = {
    1: {
        "publisher": "pti",
        "headline": "Bombay High Court upholds the arbitral award",
        "lead": (
            "A division bench of the Bombay High Court refused to set aside the award of"
            " Rs 4.2 crore, reading Section 37 of the Arbitration and Conciliation Act, 1996."
        ),
        "text": (
            "MUMBAI: A division bench of the Bombay High Court on 11 December 2026 read Section 37"
            " of the Arbitration and Conciliation Act, 1996 and refused to set aside the award of"
            " Rs 4.2 crore in Meridian Ships Ltd v. Port of Mumbai Trust (2024) 3 SCR 456, saying"
            " the tribunal was not guilty of misconduct. An appeal may follow."
        ),
    },
    2: {
        "publisher": "barandbench",
        "headline": "Tribunal upholds the supply contract and awards costs",
        "lead": (
            "A single-member tribunal upheld the supply contract under Section 71 of the"
            " Arbitration and Conciliation Act, 1996 and awarded costs of Rs 1.1 crore."
        ),
        "text": (
            "NEW DELHI: A single-member tribunal on 11 December 2026 upheld the supply contract"
            " under Section 71 of the Arbitration and Conciliation Act, 1996 and awarded costs of"
            " Rs 1.1 crore to the supplier in Delta Rail Supplies Ltd v. National Freight Corp"
            " (2025) 2 SCR 210, rejecting the plea of force majeure."
        ),
    },
}


def _article(n: int) -> dict:
    story = STORIES[n]
    return {
        "article_id": f"art_{n}",
        "source": story["publisher"],
        "domain": "law",
        "url": f"https://source.example/story-{n}",
        "canonical_url": f"https://source.example/story-{n}",
        "title": story["headline"],
        "author": "",
        "published_at": f"2026-12-11T0{n}:00:00+00:00",
        "summary": "",
        "cleaned_text": story["text"],
        "content_hash": f"hash-{n}",
        "content_chars": len(story["text"]),
        "fetched_at": NOW,
        "ingested_at": NOW,
        "raw_json": "{}",
    }


def _brief(n: int) -> dict:
    story = STORIES[n]
    return {
        "brief_id": f"brf_evt_{n}",
        "event_id": f"evt_{n}",
        "model": "deepseek-r1:latest",
        "prompt_version": "extract-v3+brief-v3",
        "status": "ok",
        "headline": story["headline"],
        "lead": story["lead"],
        "what_happened": story["text"].split(". ")[0] + ".",
        "body": f"{story['lead']}\n\n{story['text']}",
        "why_it_matters": (
            "The award stands, and a challenge on the merits of the contract is not one of the"
            " grounds Section 37 of the Arbitration and Conciliation Act, 1996 provides."
        ),
        "key_points": ["The award stands", "The petition was dismissed"],
        "caveats": ["An appeal may follow."],
        "word_count": len(story["text"].split()),
        "source_count": 1,
        "context": {"summary": "x"},
        "raw_output": "{}",
        "error": "",
        "created_at": NOW,
        "updated_at": NOW,
    }


def _seed(repo: Repository, n: int) -> None:
    article = _article(n)
    repo.insert_article(article)
    repo.create_event(
        event_id=f"evt_{n}", domain="law", title=f"Event {n}", event_date=NOW, now=NOW
    )
    repo.attach_article(event_id=f"evt_{n}", article=article, similarity=1.0, now=NOW)
    assert repo.upsert_brief(_brief(n)) is True
    repo.set_review_status(f"evt_{n}", "approved")


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    """A database holding two approved briefs, each stored with the article it was written from."""
    _set_env(monkeypatch, tmp_path)
    connection = connect(tmp_path / "test.db")
    instance = Repository(connection)
    _seed(instance, 1)
    _seed(instance, 2)
    yield instance
    connection.close()


@pytest.fixture()
def exports_dir(repo, tmp_path):
    """The directory ``export-briefs`` leaves behind for the two approved briefs."""
    assert main(["export-briefs", "--json", "--review", "approved"]) == 0
    return tmp_path / "exports" / "briefs"


def _pages(directory: Path) -> list[Path]:
    return sorted(p for p in directory.glob("*.md") if not p.name.startswith("index"))


def _feed_links(feed: str) -> set[str]:
    """Item links only — the channel itself carries the site's base URL as its ``<link>``."""
    return {
        link
        for item in re.findall(r"<item>(.*?)</item>", feed, re.S)
        for link in re.findall(r"<link>(.*?)</link>", item)
    }


def _jsonld_pages(directory: Path) -> list[dict]:
    out = []
    for path in _pages(directory):
        block = re.search(
            r'<script type="application/ld\+json">(.*?)</script>',
            path.read_text(encoding="utf-8"),
            re.S,
        )
        out.append(json.loads(block.group(1)) if block else {})
    return out


# -- the renderer ------------------------------------------------------------


def test_a_rendered_page_carries_the_front_matter_the_studio_stores(repo):
    row = dict(repo.resolve_brief("evt_1"))
    text = _render_brief_markdown(
        row, repo.brief_sources("evt_1"), exported_at=NOW, base_url=BASE
    )
    for key in (
        "seo_slug:",
        "seo_canonical:",
        "seo_title:",
        "seo_description:",
        "seo_focus_terms:",
        "seo_keyword_data: not_connected",
        "seo_ranking_data: not_connected",
    ):
        assert key in text, key
    assert '<script type="application/ld+json">' in text
    # Front matter first, page second, block last — the order a static site generator expects.
    assert text.index("---") < text.index("# ") < text.index("<script")


def test_the_brief_itself_is_unchanged_by_the_extra_metadata(repo):
    row = dict(repo.resolve_brief("evt_1"))
    sources = repo.brief_sources("evt_1")
    with_seo = _render_brief_markdown(row, sources, exported_at=NOW, base_url=BASE)
    without = _render_brief_markdown(row, sources, exported_at=NOW, base_url=BASE, seo=False)
    body = with_seo[with_seo.index("---", 4) + 3 :]
    assert "# Bombay High Court upholds the arbitral award" in without
    assert "## Sources" in without
    assert "https://source.example/story-1" in without
    assert body.startswith("\n\n# Bombay")


def test_seo_false_is_the_documented_way_to_ship_the_old_page(repo):
    row = dict(repo.resolve_brief("evt_1"))
    text = _render_brief_markdown(
        row, repo.brief_sources("evt_1"), exported_at=NOW, base_url=BASE, seo=False
    )
    assert "seo_" not in text
    assert "ld+json" not in text


def test_a_defect_in_the_seo_layer_cannot_stop_a_page_being_written(repo, monkeypatch):
    """The export is the owner's daily tool; a new module may degrade it, never break it."""
    from lexbrief.seo import structured as seo_structured

    def broken(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(seo_structured, "export_bundle", broken)
    row = dict(repo.resolve_brief("evt_1"))
    text = _render_brief_markdown(
        row, repo.brief_sources("evt_1"), exported_at=NOW, base_url=BASE
    )
    assert "# Bombay High Court upholds the arbitral award" in text
    assert "seo_" not in text and "ld+json" not in text


# -- the two documents that list the site ------------------------------------


def test_the_sitemap_and_the_feed_agree_about_which_pages_exist(exports_dir):
    sitemap = (exports_dir / "sitemap.xml").read_text(encoding="utf-8")
    feed = (exports_dir / "feed.xml").read_text(encoding="utf-8")
    listed = {entry["loc"] for entry in structured.parse_sitemap(sitemap)}
    in_feed = _feed_links(feed)
    names = {p.name for p in _pages(exports_dir)}
    assert listed == in_feed, "the two documents are built from one list"
    assert len(in_feed) == 2
    assert {unquote(loc.rsplit("/", 1)[-1]) for loc in listed} == names


def test_every_page_the_exporter_writes_passes_the_seo_checks(exports_dir):
    """The acceptance line, read against the artefacts rather than against a fixture."""
    report = audit.audit_exports(exports_dir, base_url=BASE)
    assert report["files_checked"] == 2
    blockers = [f for f in report["findings"] if f["severity"] == "blocker"]
    assert blockers == [], json.dumps(blockers, indent=2)


def test_the_jsonld_on_every_page_is_the_page_the_sitemap_lists(exports_dir):
    listed = {
        entry["loc"]
        for entry in structured.parse_sitemap(
            (exports_dir / "sitemap.xml").read_text(encoding="utf-8")
        )
    }
    blocks = _jsonld_pages(exports_dir)
    assert len(blocks) == 2
    assert {block["url"] for block in blocks} == listed
    assert all(block["@type"] == "NewsArticle" for block in blocks)


def test_re_running_the_export_changes_nothing_it_already_wrote(exports_dir):
    before = {p.name: p.read_text(encoding="utf-8") for p in _pages(exports_dir)}
    assert main(["export-briefs", "--json", "--review", "approved"]) == 0
    after = {p.name: p.read_text(encoding="utf-8") for p in _pages(exports_dir)}
    assert before.keys() == after.keys()
    # The files are skipped, not rewritten: an unchanged export must not churn the deploy.
    assert before == after


# -- the publish path --------------------------------------------------------


def test_approving_a_brief_ships_the_bundle_and_the_sitemap(repo, tmp_path):
    from lexbrief.config import Settings
    from lexbrief.publishing import approve_brief

    settings = Settings.from_env()
    result = approve_brief(settings, repo, "evt_1", deploy=False)
    assert result["status"] == "published"

    directory = tmp_path / "exports" / "briefs"
    page = directory / _brief_filename(dict(repo.resolve_brief("evt_1")))
    text = page.read_text(encoding="utf-8")
    assert "seo_canonical:" in text and "seo_keyword_data: not_connected" in text
    assert text.count('<script type="application/ld+json">') == 1

    entries = structured.parse_sitemap((directory / "sitemap.xml").read_text(encoding="utf-8"))
    assert [entry["loc"] for entry in entries] == [
        f"{BASE}/brief/{page.name}"
    ], "the published page is listed where a crawler will look"

    report = audit.audit_exports(
        directory, base_url=BASE, briefs=[dict(r) for r in repo.list_published()]
    )
    assert [f for f in report["findings"] if f["severity"] == "blocker"] == []
    assert report["ok"] is True


def test_the_front_matter_promises_no_number_the_machine_cannot_know(exports_dir):
    """A shipped page may state a score; it may not state a volume, a difficulty or a rank."""
    for path in _pages(exports_dir):
        lines = [
            line
            for line in path.read_text(encoding="utf-8").split("\n")
            if line.startswith("seo_")
        ]
        joined = "\n".join(lines)
        keys = {line.split(":", 1)[0] for line in lines}
        assert keys == {
            "seo_slug",
            "seo_canonical",
            "seo_title",
            "seo_description",
            "seo_focus_terms",
            "seo_score",
            "seo_measured_with",
            "seo_keyword_data",
            "seo_ranking_data",
        }, "a shipped page carries only the fields this build can support"
        assert "seo_keyword_data: not_connected" in joined
        assert "seo_ranking_data: not_connected" in joined
        for line in lines:
            key, _, value = line.partition(":")
            if key == "seo_score":
                continue  # 0-100, computed from these checks — the one number the page may state
            assert not re.fullmatch(r"\s*\d{3,}\s*", value), line
