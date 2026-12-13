"""Article extraction contract: JSON-LD first, then meta/selectors, then feed."""

from __future__ import annotations

from lexbrief.scraper.base import DiscoveredItem, SourceSpec
from lexbrief.scraper.extract import extract_article


def _spec(**overrides) -> SourceSpec:
    values = dict(
        name="example",
        domain="law",
        display_name="Example",
        base_url="https://example.com",
        kind="html",
        hosts=("example.com",),
        url_patterns=(r"/story/\d+$",),
        body_selectors=("article",),
        content_min_chars=120,
    )
    values.update(overrides)
    return SourceSpec(**values)


def test_json_ld_supplies_title_author_date_and_body():
    html = """
    <html><head>
      <meta property="og:url" content="https://example.com/story/1?utm=1">
      <script type="application/ld+json">
      {"@context":"https://schema.org","@type":"NewsArticle",
       "headline":"LD headline",
       "author":{"@type":"Person","givenName":"Asha","familyName":"Rao"},
       "datePublished":"2026-11-04T10:00:00Z",
       "articleBody":"%s"}
      </script>
    </head><body><h1>Page headline</h1></body></html>
    """ % ("Body sentence. " * 30)

    record = extract_article(_spec(), html, "https://example.com/story/1")

    assert record is not None
    assert record["title"] == "LD headline"
    assert record["author"] == "Asha Rao"
    assert record["published_at"] == "2026-11-04T10:00:00+00:00"
    assert record["content_source"] == "json_ld"
    assert record["canonical_url"] == "https://example.com/story/1"
    assert record["article_id"]
    assert record["source"] == "example"


def test_social_media_posting_still_supplies_metadata():
    html = """
    <html><head><script type="application/ld+json">
    {"@type":"SocialMediaPosting","headline":"Community post",
     "author":[{"name":"First Author"},{"name":"Second Author"}],
     "datePublished":"2026-11-04T17:50:10Z"}
    </script></head>
    <body><article><p>%s</p></article></body></html>
    """ % ("Long enough body text. " * 20)

    record = extract_article(_spec(), html, "https://example.com/story/2")

    assert record is not None
    assert record["title"] == "Community post"
    assert record["author"] == "First Author, Second Author"
    assert record["published_at"].startswith("2026-11-04T17:50:10")


def test_meta_and_selector_fallback_unescape_entities():
    html = """
    <html><head>
      <meta name="author" content="Meta Author">
      <meta name="article:published_time" content="2026-11-02">
    </head><body>
      <h1>Page headline</h1>
      <article><p>Dr Reddy&#39;s said &amp; confirmed: %s</p></article>
    </body></html>
    """ % ("More detail. " * 20)

    record = extract_article(_spec(), html, "https://example.com/story/3")

    assert record is not None
    assert record["title"] == "Page headline"
    assert record["author"] == "Meta Author"
    assert record["content_source"] == "selector:article"
    assert "Dr Reddy's said & confirmed" in record["content"]


def test_specific_selector_beats_a_longer_outer_container():
    html = """
    <html><body><h1>Title</h1>
      <div class="specific"><p>%s</p></div>
      <main><p>NAVIGATION %s</p></main>
    </body></html>
    """ % ("Short specific body. " * 12, "long outer text. " * 200)

    record = extract_article(
        _spec(body_selectors=(".specific", "main")),
        html,
        "https://example.com/story/4",
    )

    assert record is not None
    assert record["content_source"] == "selector:.specific"
    assert "NAVIGATION" not in record["content"]


def test_noise_lines_are_removed():
    html = """
    <html><body><h1>Title</h1><article>
      <p>Advertisement</p>
      <p>Share</p>
      <p>1.5x</p>
      <p>Image Credits: Someone</p>
      <p>%s</p>
    </article></body></html>
    """ % ("Real reporting sentence. " * 15)

    record = extract_article(_spec(), html, "https://example.com/story/5")

    assert record is not None
    for noise in ("Advertisement", "Share", "1.5x", "Image Credits"):
        assert noise not in record["content"]
    assert "Real reporting sentence" in record["content"]


def test_feed_content_is_the_final_fallback():
    html = "<html><body><h1>Only a title</h1></body></html>"
    fallback = DiscoveredItem(url="https://example.com/story/6", content="Feed body. " * 30)

    record = extract_article(_spec(), html, fallback.url, fallback=fallback)

    assert record is not None
    assert record["content_source"] == "feed_content"
    assert record["content"].startswith("Feed body.")


def test_attachments_include_custom_and_body_pdfs_but_not_footer():
    def parse(soup, url):
        return {
            "title": "Circular",
            "content": "Metadata only. " * 20,
            "attachments": ["https://cdn.example.com/circular.pdf"],
        }

    html = """
    <html><body>
      <h1>Circular</h1>
      <article><p>Body text.</p>
        <a href="/files/judgment.pdf">Judgment</a>
        <a href="/web/?file=https://cdn.example.com/viewer.pdf">Viewer</a>
      </article>
      <footer><a href="/accessibility.pdf">Accessibility</a></footer>
    </body></html>
    """

    record = extract_article(_spec(custom_parse=parse), html, "https://example.com/story/7")

    assert record is not None
    assert record["attachments"] == [
        "https://cdn.example.com/circular.pdf",
        "https://example.com/files/judgment.pdf",
    ]


def test_page_without_a_title_is_rejected():
    record = extract_article(_spec(), "<html><body><p>No heading</p></body></html>", "https://example.com/story/8")
    assert record is None
