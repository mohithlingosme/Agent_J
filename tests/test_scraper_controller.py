"""Controller contract: dry-run is offline, runs merge, failures are recorded."""

from __future__ import annotations

import json

import pytest

from lexbrief.config import Settings
from lexbrief.scraper import controller, raw_store
from lexbrief.scraper.base import SourceSpec
from lexbrief.scraper.http import FetchError


FEED_XML = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Test</title>
  <item><title>Story one</title><link>https://www.livemint.com/news/story-1.html</link>
    <pubDate>Wed, 04 Nov 2026 10:00:00 GMT</pubDate>
    <description>Summary one</description></item>
</channel></rss>"""

ARTICLE_HTML = """
<html><head><script type="application/ld+json">
{"@type":"NewsArticle","headline":"Story one",
 "datePublished":"2026-11-04T10:00:00Z",
 "articleBody":"%s"}
</script></head><body><h1>Story one</h1></body></html>
""" % ("Body sentence. " * 30)


@pytest.fixture()
def settings(tmp_path, monkeypatch) -> Settings:
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path / "data"))
    return Settings.from_env()


class FakeSession:
    def __init__(self, feed: bytes = FEED_XML, pages: dict[str, str] | None = None):
        self.feed = feed
        self.pages = pages or {"https://www.livemint.com/news/story-1.html": ARTICLE_HTML}
        self.closed = False

    def get_bytes(self, url: str, *, accept: str | None = None) -> bytes:
        return self.feed

    def get_text(self, url: str, *, accept: str | None = None) -> str:
        return self.pages[url]

    def close(self) -> None:
        self.closed = True


def test_dry_run_is_offline_absolute_and_writes_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path / "data"))
    monkeypatch.setattr(
        controller,
        "PoliteSession",
        lambda **kwargs: pytest.fail("dry-run must not create an HTTP session"),
    )

    code = controller.main(["--all", "--dry-run", "--json"])

    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["dry_run"] is True
    assert len(payload["sources"]) == 13
    for source in payload["sources"]:
        assert source["articles_file"].startswith(str(tmp_path))
        assert source["failed_file"].endswith("failed.json")
    assert not (tmp_path / "data").exists()


def test_dry_run_rejects_unknown_source(capsys):
    assert controller.main(["--source", "nope", "--dry-run"]) == 2
    assert "unknown source" in capsys.readouterr().err


def test_list_sources(capsys):
    assert controller.main(["--list-sources"]) == 0
    output = capsys.readouterr().out
    assert "livelaw" in output
    assert "techcrunch" in output


def test_main_runs_one_source_and_writes_files(settings, monkeypatch, capsys):
    session = FakeSession()
    monkeypatch.setattr(controller, "PoliteSession", lambda **kwargs: session)

    code = controller.main(
        ["--source", "mint", "--limit", "1", "--delay", "0", "--timeout", "5", "--json"]
    )

    assert code == 0
    report = json.loads(capsys.readouterr().out)
    entry = report["sources"][0]
    assert entry["status"] == "ok"
    assert entry["stored"] == 1

    articles, failed = raw_store.source_files(settings.raw_root, "mint")
    assert len(json.loads(articles.read_text(encoding="utf-8"))) == 1
    assert json.loads(failed.read_text(encoding="utf-8")) == []
    report_dir = settings.reports_root / "scraper"
    assert len(list(report_dir.glob("*.json"))) == 1
    assert not (settings.logs_root / "scraper" / "controller.lock").exists()
    assert session.closed is True


def test_existing_lock_blocks_a_run(settings, monkeypatch, capsys):
    lock = settings.logs_root / "scraper" / "controller.lock"
    lock.parent.mkdir(parents=True)
    lock.write_text(json.dumps({"pid": 123, "started_at": "2026-11-05T00:00:00Z"}), encoding="utf-8")
    monkeypatch.setattr(
        controller, "PoliteSession", lambda **kwargs: pytest.fail("must not crawl")
    )

    assert controller.main(["--source", "mint"]) == 2
    assert "another scrape holds" in capsys.readouterr().err
    assert lock.exists()


def test_force_lock_replaces_a_stale_lock(settings, monkeypatch, capsys):
    lock = settings.logs_root / "scraper" / "controller.lock"
    lock.parent.mkdir(parents=True)
    lock.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(controller, "PoliteSession", lambda **kwargs: FakeSession())

    assert controller.main(["--source", "mint", "--limit", "1", "--force-lock"]) == 0
    assert not lock.exists()


def _spec(**overrides) -> SourceSpec:
    values = dict(
        name="example",
        domain="law",
        display_name="Example",
        base_url="https://example.com",
        kind="html",
        hosts=("example.com",),
        url_patterns=(r"/news/\d+$",),
        listings=("https://example.com/list",),
        body_selectors=("article",),
        content_min_chars=120,
    )
    values.update(overrides)
    return SourceSpec(**values)


class ListingSession:
    def __init__(self, pages: dict[str, str], feed: bytes = b""):
        self.pages = pages
        self.feed = feed
        self.closed = False

    def get_text(self, url: str, *, accept: str | None = None) -> str:
        page = self.pages.get(url)
        if page is None:
            raise FetchError(url, "HTTP 404", status=404)
        return page

    def get_bytes(self, url: str, *, accept: str | None = None) -> bytes:
        return self.feed

    def close(self) -> None:
        self.closed = True


def _article(title: str, url: str) -> str:
    return f"<html><body><h1>{title}</h1><article><p>{'Body text. ' * 30}</p></article></body></html>"


def test_run_source_merges_backs_up_and_records_failures(settings):
    articles_path, failed_path = raw_store.source_files(settings.raw_root, "example")
    raw_store.save_articles(
        articles_path,
        [{"url": "https://example.com/news/0", "title": "Old", "published_at": "2026-01-01"}],
    )
    listing = '<html><body><a href="/news/1">One</a><a href="/news/2">Two</a></body></html>'
    session = ListingSession(
        {
            "https://example.com/list": listing,
            "https://example.com/news/1": _article("One", "https://example.com/news/1"),
        }
    )

    entry = controller.run_source(
        _spec(),
        settings,
        run_id="test-run",
        limit=5,
        max_pages=1,
        delay=0,
        timeout=5,
        retries=1,
        session=session,
    )

    assert entry["status"] == "partial"
    assert entry["stored"] == 1
    assert entry["merged_total"] == 2
    assert [failure["url"] for failure in entry["failures"]] == ["https://example.com/news/2"]
    assert entry["backup_file"]
    assert len(json.loads(articles_path.read_text(encoding="utf-8"))) == 2
    failures = json.loads(failed_path.read_text(encoding="utf-8"))
    assert failures[0]["stage"] == "article"
    assert "HTTP 404" in failures[0]["reason"]


def test_empty_feed_falls_back_to_the_listing(settings):
    listing = '<html><body><a href="/news/1">One</a></body></html>'
    session = ListingSession(
        {
            "https://example.com/list": listing,
            "https://example.com/news/1": _article("One", "https://example.com/news/1"),
        },
        feed=b'<?xml version="1.0"?><rss version="2.0"><channel><title>x</title></channel></rss>',
    )
    spec = _spec(kind="rss", feeds=("https://example.com/feed",))

    entry = controller.run_source(
        spec,
        settings,
        run_id="fallback",
        limit=5,
        max_pages=1,
        delay=0,
        timeout=5,
        retries=1,
        session=session,
    )

    assert entry["engine"] == "html_fallback"
    assert entry["status"] == "ok"
    assert entry["stored"] == 1


def test_a_source_with_nothing_new_is_empty_not_ok(settings):
    empty_feed = b'<?xml version="1.0"?><rss version="2.0"><channel><title>x</title></channel></rss>'
    spec = _spec(kind="rss", listings=(), feeds=("https://example.com/feed",))

    entry = controller.run_source(
        spec,
        settings,
        run_id="empty",
        limit=5,
        max_pages=1,
        delay=0,
        timeout=5,
        retries=1,
        session=ListingSession({}, feed=empty_feed),
    )

    assert entry["status"] == "empty"
    assert entry["stored"] == 0
