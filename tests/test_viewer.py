"""Offline viewer: front matter, Markdown rendering and index pages."""

from __future__ import annotations

from pathlib import Path

from lexbrief.viewer import (
    _find_entry,
    load_entries,
    parse_front_matter,
    read_feed,
    render_detail,
    render_index,
    render_markdown,
)

SAMPLE = """---
brief_id: "brf_1"
event_id: "evt_1"
domain: "law"
event_date: "2026-11-07"
headline: "Court holds founder liable"
word_count: 22
source_count: 2
multi_source: true
model: "deepseek-r1:latest"
prompt_version: "extract-v3+brief-v3"
review_status: "approved"
reviewed_at: "2026-11-07T13:00:00+00:00"
generated_at: "2026-11-07T12:00:00+00:00"
exported_at: "2026-11-07T14:00:00+00:00"
sources:
  - source: "barandbench"
    title: "Court order"
    url: "https://example.test/a1"
    published_at: "2026-11-07T11:00:00+00:00"
---
# Court holds founder liable

A court held the **founder** liable. See [the order](https://example.test/a1).

## What happened

The judgment followed a long investigation with <script>alert(1)</script>.

## Key points

- Liability established
- Final award pending

---

Generated 2026-11-07 12:00 UTC · LexBrief
"""


def _write(directory: Path, name: str = "brief.md", text: str = SAMPLE) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(text, encoding="utf-8")
    return path


def test_parse_front_matter_reads_scalars_and_skips_sources():
    meta, body = parse_front_matter(SAMPLE)
    assert meta["brief_id"] == "brf_1"
    assert meta["headline"] == "Court holds founder liable"
    assert meta["review_status"] == "approved"
    assert body.startswith("# Court holds founder liable")


def test_render_markdown_handles_headings_lists_links_and_escapes_html():
    rendered = render_markdown(parse_front_matter(SAMPLE)[1])
    assert "<h1>Court holds founder liable</h1>" in rendered
    assert "<h2>What happened</h2>" in rendered
    assert "<strong>founder</strong>" in rendered
    assert 'href="https://example.test/a1"' in rendered
    assert rendered.count("<li>") == 2
    assert "<hr>" in rendered
    assert "&lt;script&gt;" in rendered
    assert "<script>" not in rendered


def test_load_entries_skips_indexes_and_sorts_newest_first(tmp_path):
    _write(tmp_path, "2026-11-07-old.md", SAMPLE.replace("brf_1", "brf_old").replace(
        "2026-11-07", "2026-11-05"
    ))
    _write(tmp_path, "2026-11-07-new.md", SAMPLE.replace("brf_1", "brf_new"))
    _write(tmp_path, "index.md", "# LexBrief")
    entries = load_entries(tmp_path)
    assert [entry.meta["brief_id"] for entry in entries] == ["brf_new", "brf_old"]


def test_index_and_detail_pages_link_and_show_metadata(tmp_path):
    _write(tmp_path)
    entries = load_entries(tmp_path)
    index = render_index(entries)
    assert "Court holds founder liable" in index
    assert "/brief/brief.md" in index
    assert "approved" in index
    assert "2026-11-07" in index
    assert "Multiple sources" in index

    detail = render_detail(entries[0])
    assert "Generated" in detail
    assert "deepseek-r1:latest" in detail
    assert "extract-v3+brief-v3" in detail
    assert 'href="https://example.test/a1"' in detail
    assert "Multiple sources" in detail
    assert "View raw Markdown" in detail


def test_empty_index_gives_the_export_command():
    page = render_index([])
    assert "No exported briefs yet" in page
    assert "export-briefs" in page


def test_find_entry_rejects_path_traversal(tmp_path):
    _write(tmp_path)
    assert _find_entry(tmp_path, "../brief.md") is None
    assert _find_entry(tmp_path, "missing.md") is None
    assert _find_entry(tmp_path, "brief.md") is not None


def test_read_feed_returns_the_exported_document(tmp_path):
    assert read_feed(tmp_path) is None
    (tmp_path / "feed.xml").write_text("<rss/>", encoding="utf-8")
    assert read_feed(tmp_path) == "<rss/>"
