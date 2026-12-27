"""Registry invariants, URL rules, discovery engines and source-specific parsers."""

from __future__ import annotations

import pytest
from bs4 import BeautifulSoup

from lexbrief.scraper.base import SourceSpec
from lexbrief.scraper.html import HtmlScraper
from lexbrief.scraper.http import FetchError
from lexbrief.scraper.registry import (
    DOMAIN_SOURCES,
    DOMAINS,
    SOURCES,
    names_for_domain,
    resolve_selection,
)
from lexbrief.scraper.rss import RssScraper
from lexbrief.scraper.sources import googleai, huggingface, indiankanoon, sebi


def test_registry_is_complete_and_consistent():
    assert len(SOURCES) == 13
    assert set(DOMAINS) == {"law", "business", "finance", "technology", "ai"}
    for name, spec in SOURCES.items():
        assert spec.name == name
        assert spec.domain in DOMAINS
        assert spec.base_url.startswith("https://")
        assert spec.hosts
        assert spec.url_patterns
        if spec.kind == "rss":
            assert spec.feeds
        else:
            assert spec.listings or spec.custom_discover
    assert names_for_domain("law") == ("livelaw", "barandbench", "indiankanoon")
    assert names_for_domain("ai") == ("huggingface", "openai", "googleai")


def test_selection_by_name_domain_and_comma_list():
    assert [spec.name for spec in resolve_selection(["mint", "rbi"])] == ["mint", "rbi"]
    assert [spec.name for spec in resolve_selection(["livelaw,mint"])] == ["livelaw", "mint"]
    with pytest.raises(ValueError):
        # A domain is not a source name; --source law is a typo, not a wildcard.
        resolve_selection(["law"])
    finance = [spec.name for spec in resolve_selection([], ["finance"])]
    assert finance == ["rbi", "sebi"]
    assert len(resolve_selection([], [], select_all=True)) == 13
    with pytest.raises(ValueError):
        resolve_selection(["does-not-exist"])
    with pytest.raises(ValueError):
        resolve_selection([], ["astrology"])
    with pytest.raises(ValueError):
        resolve_selection()


def test_canonical_url_strips_tracking_and_trailing_slash():
    spec = SOURCES["mint"]
    assert spec.canonical_url("https://www.livemint.com/market/x.html?utm=1") == (
        "https://www.livemint.com/market/x.html"
    )
    assert spec.is_article_url("https://www.livemint.com/market/x.html")
    assert not spec.is_article_url("https://other.example/x.html")


def test_rbi_keeps_ids_and_drops_unlisted_query_parameters():
    spec = SOURCES["rbi"]
    url = spec.canonical_url(
        "https://www.rbi.org.in/scripts/NotificationUser.aspx?Id=13750&Mode=0"
    )
    assert url == "https://www.rbi.org.in/scripts/NotificationUser.aspx?Id=13750"
    assert spec.is_article_url(url)


def test_livelaw_requires_a_section_path():
    spec = SOURCES["livelaw"]
    assert spec.is_article_url("https://www.livelaw.in/top-stories/story-123456")
    assert not spec.is_article_url("https://www.livelaw.in/Namdev-Singh-890576")


def test_barandbench_accepts_sections_not_authors():
    spec = SOURCES["barandbench"]
    assert spec.is_article_url("https://www.barandbench.com/news/story-slug")
    assert not spec.is_article_url("https://www.barandbench.com/authors/asha-rao")


class FeedSession:
    def __init__(self, payload: bytes):
        self.payload = payload

    def get_bytes(self, url: str, *, accept: str | None = None) -> bytes:
        return self.payload


def _feed_spec(**overrides) -> SourceSpec:
    values = dict(
        name="feed",
        domain="law",
        display_name="Feed",
        base_url="https://example.com",
        kind="rss",
        feeds=("https://example.com/feed",),
        hosts=("example.com",),
        url_patterns=(r"/news/\d+$",),
    )
    values.update(overrides)
    return SourceSpec(**values)


def test_rss_discovery_filters_and_deduplicates():
    xml = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Test</title>
      <item><title>One</title><link>https://example.com/news/1</link>
        <pubDate>Wed, 04 Nov 2026 10:00:00 GMT</pubDate>
        <description>&lt;p&gt;Summary one&lt;/p&gt;</description>
        <category>Law</category><author>Asha</author></item>
      <item><title>External</title><link>https://other.example/news/2</link></item>
      <item><title>Duplicate</title><link>https://example.com/news/1/</link></item>
      <item><title>Two</title><link>https://example.com/news/2</link></item>
    </channel></rss>"""
    scraper = RssScraper(_feed_spec(), FeedSession(xml), limit=10)

    items = scraper.discover()

    assert [item.url for item in items] == [
        "https://example.com/news/1",
        "https://example.com/news/2",
    ]
    assert items[0].title == "One"
    assert items[0].summary == "Summary one"
    assert items[0].category == "Law"
    assert items[0].author == "Asha"
    assert items[0].published_at.startswith("Wed, 04 Nov 2026")


def test_rss_failure_raises_fetch_error():
    class Broken:
        def get_bytes(self, url, *, accept=None):
            raise FetchError(url, "HTTP 403")

    with pytest.raises(FetchError):
        RssScraper(_feed_spec(), Broken(), limit=5).discover()


class PageSession:
    def __init__(self, pages: dict[str, str]):
        self.pages = pages

    def get_text(self, url: str, *, accept: str | None = None) -> str:
        return self.pages[url]


def test_html_discovery_filters_links_and_deduplicates():
    listing = """
    <html><body>
      <a href="/news/1">One</a>
      <a href="/news/2?utm=1">Two</a>
      <a href="/news/1">One again</a>
      <a href="/about">About</a>
      <a href="https://other.example/news/3">External</a>
    </body></html>
    """
    spec = _feed_spec(kind="html", feeds=(), listings=("https://example.com/list",))
    scraper = HtmlScraper(spec, PageSession({"https://example.com/list": listing}), limit=10)

    items = scraper.discover()

    assert [item.url for item in items] == [
        "https://example.com/news/1",
        "https://example.com/news/2",
    ]
    assert items[0].title == "One"


def test_indian_kanoon_discovery_reads_result_blocks():
    search = """
    <html><body>
      <article class="result">
        <h4 class="result_title"><a href="/docfragment/123456/">Case v State on 27 May, 2026</a></h4>
        <a href="/doc/123456/">Full</a>
        <span class="docsource">Supreme Court of India</span>
      </article>
    </body></html>
    """
    session = PageSession({})  # replaced below
    session.pages = {
        url: search
        for url in [
            "https://indiankanoon.org/search/?formInput=x&sortby=date",
        ]
    }

    # The search URL is built with an encoded query, so match any URL.
    class AnySearch:
        def get_text(self, url, *, accept=None):
            assert "doctypes%3Asupremecourt" in url
            return search

    items = indiankanoon.discover(AnySearch(), indiankanoon.SOURCE, 1, 5)

    assert [item.url for item in items] == ["https://indiankanoon.org/doc/123456"]
    assert items[0].title == "Case v State"
    assert items[0].published_at == "2026-05-27T00:00:00+00:00"


def test_sebi_parser_extracts_pdf_attachment():
    html = """
    <html><body>
      <h1>Review of KYC process</h1>
      <div class="id_area">Circular No.: HO/38/2026</div>
      <p>Date: Nov 04, 2026</p>
      <iframe src="/sebiweb/view?file=https%3A%2F%2Fwww.sebi.gov.in%2Fsebi_data%2Fattachdocs%2Fnov-2026%2Fcircular.pdf"></iframe>
    </body></html>
    """
    result = sebi.parse(BeautifulSoup(html, "html.parser"), "https://www.sebi.gov.in/legal/circulars/x_1.html")

    assert result["title"] == "Review of KYC process"
    assert result["published_at"].startswith("2026-11-04")
    assert result["attachments"] == [
        "https://www.sebi.gov.in/sebi_data/attachdocs/nov-2026/circular.pdf"
    ]


def test_google_ai_parser_joins_paragraphs_and_skips_share_widget():
    html = """
    <html><body>
      <div class="share-bar">x.com Facebook LinkedIn</div>
      <div class="uni-article-paragraph"><p>First paragraph.</p></div>
      <div class="uni-article-paragraph"><p>Second paragraph.</p></div>
    </body></html>
    """
    result = googleai.parse(BeautifulSoup(html, "html.parser"), "https://blog.google/x")

    assert "First paragraph." in result["content"]
    assert "Second paragraph." in result["content"]
    assert "x.com" not in result["content"]


def test_huggingface_parser_takes_the_largest_content_child():
    html = """
    <html><body>
      <div class="blog-content">
        <div class="byline">Upvote +12 Follow</div>
        <div class="post-body"><p>%s</p></div>
      </div>
    </body></html>
    """ % ("Post body sentence. " * 20)
    result = huggingface.parse(BeautifulSoup(html, "html.parser"), "https://huggingface.co/blog/x")

    assert result["content"].startswith("Post body sentence.")
    assert "Upvote" not in result["content"]
