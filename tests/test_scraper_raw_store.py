"""The persisted corpus contract: absolute paths, bare lists, incremental merge."""

from __future__ import annotations

import json

from lexbrief.scraper import raw_store


def test_source_files_are_absolute_and_named(tmp_path):
    articles, failed = raw_store.source_files(tmp_path / "raw", "mint")
    assert articles.is_absolute()
    assert failed.is_absolute()
    assert articles.name == "articles.json"
    assert failed.name == "failed.json"
    assert articles.parent.name == "mint"


def test_resolve_output_path_prefers_explicit_value(tmp_path):
    target = tmp_path / "custom.json"
    assert raw_store.resolve_output_path(target, tmp_path) == target.resolve()
    assert raw_store.resolve_output_path(None, tmp_path, "raw", "x") == (
        tmp_path / "raw" / "x"
    ).resolve()


def test_load_accepts_bare_list_and_legacy_envelope(tmp_path):
    bare = tmp_path / "bare.json"
    bare.write_text(json.dumps([{"url": "a"}, "junk", {"url": "b"}]), encoding="utf-8")
    assert [item["url"] for item in raw_store.load_articles(bare)] == ["a", "b"]

    legacy = tmp_path / "legacy.json"
    legacy.write_text(json.dumps({"articles": [{"url": "c"}]}), encoding="utf-8")
    assert raw_store.load_articles(legacy) == [{"url": "c"}]


def test_load_tolerates_missing_and_corrupt_files(tmp_path):
    assert raw_store.load_articles(tmp_path / "missing.json") == []
    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("{not json", encoding="utf-8")
    assert raw_store.load_articles(corrupt) == []


def test_merge_overwrites_same_url_and_sorts_newest_first():
    existing = raw_store.index_by_url(
        [
            {"url": "https://x/old", "title": "Old", "published_at": "2026-01-01"},
            {"url": "https://x/same", "title": "Before", "published_at": "2026-05-01"},
        ]
    )
    merged = raw_store.merge_and_sort(
        existing,
        [
            {"url": "https://x/same", "title": "After", "published_at": "2026-06-01"},
            {"url": "https://x/new", "title": "New", "published_at": "2026-07-01"},
        ],
    )
    assert [item["title"] for item in merged] == ["New", "After", "Old"]
    assert len(merged) == 3


def test_save_articles_writes_a_bare_list(tmp_path):
    path = tmp_path / "out" / "articles.json"
    raw_store.save_articles(path, [{"url": "https://x/1"}])
    assert json.loads(path.read_text(encoding="utf-8")) == [{"url": "https://x/1"}]


def test_save_failures_normalises_entries(tmp_path):
    path = tmp_path / "failed.json"
    raw_store.save_failures(
        path,
        [
            {"url": "https://x/1", "stage": "article", "error": "HTTP 500"},
            {"url": "https://x/2", "reason": "no title extracted", "category": "news"},
        ],
    )
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload[0] == {
        "stage": "article",
        "url": "https://x/1",
        "category": "",
        "reason": "HTTP 500",
    }
    assert payload[1]["category"] == "news"


def test_url_key_falls_back_to_canonical_then_title():
    assert raw_store.url_key({"url": " u "}) == "u"
    assert raw_store.url_key({"canonical_url": "c"}) == "c"
    assert raw_store.url_key({"title": " T "}) == "T"
    assert raw_store.url_key({}) is None
