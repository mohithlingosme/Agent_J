"""RSS 2.0 rendering for exported briefs."""

from __future__ import annotations

from lexbrief.feed import render_feed

ITEMS = [
    {
        "title": "Court & order",
        "link": "http://127.0.0.1:8765/brief/a.md",
        "guid": "brf_1",
        "pub_date": "2026-11-07T12:00:00+00:00",
        "description": "Lead <text>.",
        "domain": "law",
        "source_count": 2,
        "sources": [
            {"source": "livelaw"},
            {"source": "barandbench"},
            {"source": "barandbench"},
        ],
    }
]


def test_feed_escapes_text_and_marks_multi_source_items():
    xml = render_feed(
        ITEMS,
        base_url="http://127.0.0.1:8765/",
        generated_at="2026-11-07T14:00:00+00:00",
    )
    assert '<rss version="2.0">' in xml
    assert "<title>Court &amp; order</title>" in xml
    assert "Lead &lt;text&gt;." in xml
    assert "<category>law</category>" in xml
    assert "<category>multi-source</category>" in xml
    assert "Multiple sources: 2 articles from livelaw, barandbench." in xml
    assert "http://127.0.0.1:8765/brief/a.md" in xml
    assert '<guid isPermaLink="false">brf_1</guid>' in xml
    assert "<lastBuildDate>" in xml


def test_single_source_item_has_no_multi_marker():
    item = dict(ITEMS[0], source_count=1, sources=[{"source": "livelaw"}])
    xml = render_feed(
        [item],
        base_url="http://127.0.0.1:8765",
        generated_at="2026-11-07T14:00:00+00:00",
    )
    assert "multi-source" not in xml
    assert "Multiple sources" not in xml


def test_empty_feed_is_a_complete_document():
    xml = render_feed([], base_url="http://127.0.0.1:8765")
    assert xml.startswith('<?xml version="1.0"')
    assert "<channel>" in xml
    assert "</rss>" in xml
    assert "<item>" not in xml
