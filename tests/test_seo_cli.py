"""The ``seo`` command, run in-process against a sandbox database.

``scripts\\seo.cmd`` is what the owner types, so these tests call ``main()`` and assert on exit
codes, stdout and the ``--json`` contract rather than on the functions underneath.

Two invariants carry the phase: a preview writes nothing and backs nothing up, and no command
prints a keyword volume, a difficulty score or a rank — because the machine has no source for one.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

NOW = "2026-12-12T09:00:00+00:00"
URL = "https://pti.example/meridian-award"
SECOND_URL = "https://livelaw.example/order"
HEADLINE = "Bombay High Court upholds the arbitral award"
LEAD = (
    "A division bench of the Bombay High Court refused to set aside the award, reading Section 37"
    " of the Arbitration and Conciliation Act, 1996."
)


@pytest.fixture()
def script():
    spec = importlib.util.spec_from_file_location("lexbrief_seo_script", ROOT / "scripts" / "seo.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def sandbox(script, tmp_path, monkeypatch):  # noqa: ARG001 - loading the script is the point
    """A data root holding one published brief, its content item, and its exported page."""
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    from lexbrief.config import Settings
    from lexbrief.storage.repo import connect

    settings = Settings.from_env()
    conn = connect(settings.database_file)
    _seed(conn)
    conn.commit()
    conn.close()
    exports = settings.exports_root / "briefs"
    exports.mkdir(parents=True, exist_ok=True)
    path = _export(settings, exports, HEADLINE, LEAD, "brf_r", link="brf_second.md")
    return {
        "root": tmp_path,
        "settings": settings,
        "exports": exports,
        "filename": path.name,
    }


def _seed(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT INTO events (event_id, domain, title, event_date, article_count, status,"
        " created_at, updated_at) VALUES ('evt_r', 'courts', ?, '2026-12-11', 2, 'briefed', ?, ?)",
        (HEADLINE, NOW, NOW),
    )
    # Two sources with different publication times, because ``sources_for_brief`` orders by
    # published_at DESC and every list built from it — the record's outbound links, the JSON-LD
    # isBasedOn array — inherits that order. Equal timestamps would fall through to a URL sort and
    # the tests below would be asserting an accident.
    for article_id, url, published_at in (
        ("art_r", URL, "2026-12-12T08:00:00+00:00"),
        ("art_s", SECOND_URL, "2026-12-11T20:00:00+00:00"),
    ):
        conn.execute(
            "INSERT INTO articles (article_id, source, domain, url, title, cleaned_text,"
            " content_hash, content_chars, ingested_at, summary, fetched_at, published_at)"
            " VALUES (?, 'pti', 'courts', ?, ?, 'body', ?, 40, ?, '', ?, ?)",
            (article_id, url, HEADLINE, f"hash_{article_id}", NOW, NOW, published_at),
        )
        conn.execute(
            "INSERT INTO event_sources (event_id, article_id, url, source, title, similarity,"
            " added_at) VALUES ('evt_r', ?, ?, 'pti', ?, 0.9, ?)",
            (article_id, url, HEADLINE, NOW),
        )
    conn.execute(
        """
        INSERT INTO briefs (brief_id, event_id, model, prompt_version, status, headline, lead,
            what_happened, body, why_it_matters, key_points_json, caveats_json, publish_status,
            review_status, created_at, updated_at, published_at)
        VALUES ('brf_r', 'evt_r', 'deepseek-r1:latest', 'brief-v3', 'ok', ?, ?, ?, ?, ?, '[]', '[]',
            'published', 'approved', ?, ?, ?)
        """,
        (
            HEADLINE,
            LEAD,
            "The bench refused to set aside the award.",
            "The tribunal was not guilty of misconduct.",
            "Section 37 challenges rarely succeed.",
            NOW,
            NOW,
            NOW,
        ),
    )
    conn.execute(
        "INSERT INTO content_items (item_id, kind, domain, title, state, event_id, brief_id,"
        " created_at, updated_at) VALUES ('itm_r', 'brief', 'courts', ?, 'drafting', 'evt_r',"
        " 'brf_r', ?, ?)",
        (HEADLINE, NOW, NOW),
    )


def _export(settings, exports: Path, headline: str, lead: str, brief_id: str, *, link="") -> Path:
    """Write a page in the shape ``export-briefs`` writes, so the audit reads a real artefact."""
    from lexbrief.content.items import slugify
    from lexbrief.seo import structured

    body = f"# {headline}\n\n## What happened\n\n{lead}\n"
    if link:
        body += f"\nSee also [the companion piece](./{link}).\n"
    filename = f"2026-12-11-{slugify(headline, limit=40)}-{brief_id}.md"
    bundle = structured.export_bundle(
        {"brief_id": brief_id, "headline": headline, "lead": lead, "domain": "courts",
         "published_at": NOW},
        [{"url": URL, "source": "pti", "title": "Order copy"}],
        base_url=settings.feed_url,
        filename=filename,
        markdown=body,
        now=NOW,
    )
    lines = ["---", f"brief_id: {brief_id}", f"headline: {json.dumps(headline)}"]
    lines += list(bundle["front_matter"])
    lines += ["---", "", body.rstrip(), "", bundle["jsonld_block"], ""]
    path = exports / filename
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def _sitemap(sandbox, *filenames: str) -> None:
    """Write the sitemap the exporter would have written for exactly these pages."""
    from lexbrief.seo import structured

    entries = structured.sitemap_entries(
        [{"filename": name, "published_at": NOW} for name in filenames],
        base_url=sandbox["settings"].feed_url,
    )
    (sandbox["exports"] / "sitemap.xml").write_text(
        structured.sitemap(entries, base_url=sandbox["settings"].feed_url), encoding="utf-8"
    )


def _rows(sandbox, sql: str):  # noqa: ANN001 - sqlite3.Connection
    from lexbrief.storage.repo import connect

    conn = connect(sandbox["settings"].database_file)
    try:
        return [dict(row) for row in conn.execute(sql).fetchall()]
    finally:
        conn.close()


def _backups(sandbox) -> list[Path]:
    root = sandbox["settings"].backups_root
    return sorted(root.glob("*")) if root.is_dir() else []


# -- demand ------------------------------------------------------------------


def test_demand_says_what_is_not_connected_in_plain_words(script, sandbox, capsys):
    assert script.main(["demand"]) == 0
    out = capsys.readouterr().out
    assert "Search demand is not connected on this machine." in out
    for field in ("keyword_data", "ranking_data", "impressions", "clicks", "ctr", "positions"):
        assert re.search(rf"{field}\s+not_connected", out), field


def test_demand_prints_no_number_anywhere(script, sandbox, capsys):
    assert script.main(["demand", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert set(payload["counts_that_are_real"]) == {
        "focus term occurrences in this page",
        "shared focus terms between two stored pieces",
        "title/description character and byte lengths",
    }
    flat = json.dumps(payload)
    assert not re.search(r"\b\d{3,}\b", flat), "no volume-sized number may appear"


# -- summary -----------------------------------------------------------------


def test_summary_reports_an_empty_ledger_without_inventing_a_score(script, sandbox, capsys):
    assert script.main(["summary"]) == 0
    out = capsys.readouterr().out
    assert "Stored records: 0 of 1 content item(s) (1 without one)" in out
    assert "not connected" in out.lower()


def test_summary_json_carries_the_honest_flags(script, sandbox, capsys):
    script.main(["build", "--write"])
    capsys.readouterr()
    assert script.main(["summary", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["records"] == 1
    assert data["not_connected"] == {
        "keyword_data": "not_connected",
        "ranking_data": "not_connected",
        "note": data["not_connected"]["note"],
    }


def test_summary_markdown_writes_the_file_it_was_asked_to(script, sandbox, capsys, tmp_path):
    target = tmp_path / "seo-summary.md"
    assert script.main(["summary", "--markdown", str(target)]) == 0
    assert "not connected" in target.read_text(encoding="utf-8").lower()
    assert "written:" in capsys.readouterr().out


# -- build -------------------------------------------------------------------


def test_build_previews_and_leaves_the_database_and_the_backups_alone(script, sandbox, capsys):
    assert script.main(["build"]) == 0
    out = capsys.readouterr().out
    assert "would build 1 record(s)" in out
    assert "dry run: nothing was written" in out
    assert _rows(sandbox, "SELECT * FROM seo_records") == []
    assert _backups(sandbox) == [], "a preview must not scatter backup files"


def test_build_write_backs_up_first_then_stores(script, sandbox, capsys):
    assert script.main(["build", "--write"]) == 0
    assert _backups(sandbox), "a write path takes a snapshot first"
    rows = _rows(sandbox, "SELECT * FROM seo_records")
    assert len(rows) == 1
    assert rows[0]["keyword_data"] == "not_connected"
    assert rows[0]["ranking_data"] == "not_connected"
    assert rows[0]["measured_with"] == "local-deterministic"
    assert "created" in capsys.readouterr().out


def test_build_write_is_cheap_on_the_second_run(script, sandbox, capsys):
    script.main(["build", "--write"])
    capsys.readouterr()
    assert script.main(["build", "--write"]) == 0
    assert "unchanged" in capsys.readouterr().out


def test_build_refuses_to_write_when_the_backup_fails(script, sandbox, capsys, monkeypatch):
    def broken(*_a, **_k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(script, "backup_database", broken)
    assert script.main(["build", "--write"]) == 1
    assert "refusing to write" in capsys.readouterr().err
    assert _rows(sandbox, "SELECT * FROM seo_records") == []


def test_build_only_missing_skips_a_stored_item(script, sandbox, capsys):
    script.main(["build", "--write"])
    capsys.readouterr()
    assert script.main(["build", "--write", "--only-missing", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["items"] == 0


def test_build_reads_the_exported_file_so_links_describe_the_page(script, sandbox, capsys):
    assert script.main(["build", "--write", "--json"]) == 0
    record = _rows(sandbox, "SELECT headings_json, outbound_links_json FROM seo_records")[0]
    headings = json.loads(record["headings_json"])
    assert [h["level"] for h in headings] == [1, 2]
    assert json.loads(record["outbound_links_json"])[0]["url"] == URL


# -- show --------------------------------------------------------------------


def test_show_renders_one_record_and_stores_it_only_when_told(script, sandbox, capsys):
    assert script.main(["show", "--brief", "brf_r"]) == 0
    out = capsys.readouterr().out
    assert "# SEO record" in out
    assert "keyword_data: `not_connected`" in out
    assert _rows(sandbox, "SELECT * FROM seo_records") == []

    assert script.main(["show", "--brief", "brf_r", "--write"]) == 0
    # ``--json`` sends the notes to stderr so stdout stays parseable; without it a progress line
    # reads as part of the report, which is the convention every LexBrief CLI shares.
    assert "record: created" in capsys.readouterr().out
    assert len(_rows(sandbox, "SELECT * FROM seo_records")) == 1


def test_show_export_reads_the_deployed_page(script, sandbox, capsys):
    assert script.main(["show", "--item", "itm_r", "--export", "--json"]) == 0
    record = json.loads(capsys.readouterr().out)
    assert record["file_read"] is True
    assert record["filename"] == sandbox["filename"]
    assert record["canonical_url"].endswith(record["filename"])


def test_show_markdown_writes_the_rendered_record(script, sandbox, capsys, tmp_path):
    target = tmp_path / "one.md"
    assert script.main(["show", "--item", "itm_r", "--markdown", str(target)]) == 0
    assert "Focus terms" in target.read_text(encoding="utf-8")


def test_show_without_a_match_is_a_usage_error(script, sandbox, capsys):
    assert script.main(["show", "--brief", "brf_nope"]) == 2
    assert "no content item" in capsys.readouterr().err


# -- audit -------------------------------------------------------------------


def test_audit_passes_a_page_whose_companion_and_sitemap_are_both_there(script, sandbox, capsys):
    """The other half of the acceptance line: a clean export has to read as clean."""
    second = _export(
        sandbox["settings"],
        sandbox["exports"],
        "Tribunal upholds the contract",
        "A single-member tribunal upheld the contract and awarded costs.",
        "brf_second",
    )
    # Re-export the seeded page pointing at the companion's real filename — dated-prefix names are
    # what the exporter writes, and an audit that resolved "./brf_second.md" would be inventing a
    # file-naming scheme nobody uses.
    _export(sandbox["settings"], sandbox["exports"], HEADLINE, LEAD, "brf_r", link=second.name)
    _sitemap(sandbox, sandbox["filename"], second.name)
    assert script.main(["audit", "--json"]) == 0, capsys.readouterr().out
    report = json.loads(capsys.readouterr().out)
    # The companion has no published brief row, so it draws a warning — and a warning still leaves
    # the exit code at zero. Only the blocking set can refuse a deploy.
    assert report["summary"]["blockers"] == 0
    assert report["summary"]["warnings"] >= 1


def test_audit_flags_a_sitemap_that_lists_nothing(script, sandbox, capsys):
    (sandbox["exports"] / "sitemap.xml").write_text("<urlset></urlset>", encoding="utf-8")
    assert script.main(["audit", "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert "sitemap_unreadable" in {finding["code"] for finding in report["findings"]}


def test_audit_flags_a_sitemap_that_was_never_written(script, sandbox, capsys):
    assert script.main(["audit", "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert "sitemap_missing" in {finding["code"] for finding in report["findings"]}


def test_audit_finds_a_seeded_broken_link_and_exits_nonzero(script, sandbox, capsys):
    # The seeded page points at ./brf_second.md, and this sandbox has no such file — a link a
    # reader would follow into a 404, which is the one finding this phase must never miss.
    _sitemap(sandbox, sandbox["filename"])
    assert script.main(["audit", "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    broken = [f for f in report["findings"] if f["code"] == "broken_internal_link"]
    assert broken and broken[0]["severity"] == "blocker"
    assert broken[0]["path"] == sandbox["filename"]
    assert report["ok"] is False


def test_audit_names_the_blocking_codes_on_stderr(script, sandbox, capsys):
    (sandbox["exports"] / sandbox["filename"]).write_text(
        "# No front matter here\n", encoding="utf-8"
    )
    assert script.main(["audit"]) == 1
    err = capsys.readouterr().err
    assert "missing_front_matter" in err


def test_audit_exports_override_reads_another_directory(script, sandbox, capsys, tmp_path):
    other = tmp_path / "elsewhere"
    other.mkdir()
    assert script.main(["audit", "--exports", str(other)]) == 1
    out = capsys.readouterr().out
    assert "sitemap_missing" in out or "files: 0" in out


# -- sitemap and jsonld ------------------------------------------------------


def test_sitemap_lists_the_exported_pages_and_can_be_written(script, sandbox, capsys):
    assert script.main(["sitemap"]) == 0
    xml = capsys.readouterr().out
    assert "<loc>" in xml and sandbox["filename"] in xml
    target = sandbox["exports"] / "sitemap.xml"
    assert not target.exists()
    assert script.main(["sitemap", "--write"]) == 0
    assert target.is_file()
    assert target.read_text(encoding="utf-8").count("<url>") == 1


def test_sitemap_ignores_a_published_brief_that_was_never_exported(script, sandbox, capsys):
    conn = sqlite3.connect(sandbox["settings"].database_file)
    conn.execute(
        "INSERT INTO events (event_id, domain, title, event_date, article_count, status,"
        " created_at, updated_at) VALUES ('evt_x', 'courts', 'A ruling nobody exported',"
        " '2026-12-11', 1, 'briefed', ?, ?)",
        (NOW, NOW),
    )
    conn.execute(
        "INSERT INTO briefs (brief_id, event_id, model, prompt_version, status, headline,"
        " publish_status, created_at, updated_at) VALUES ('brf_x', 'evt_x',"
        " 'deepseek-r1:latest', 'brief-v3', 'ok', 'Unexported', 'published', ?, ?)",
        (NOW, NOW),
    )
    conn.commit()
    conn.close()
    assert script.main(["sitemap", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["entries"] == 1, "no file, no entry"


def test_jsonld_prints_the_script_block_or_writes_the_object(script, sandbox, capsys, tmp_path):
    assert script.main(["jsonld", "--brief", "brf_r"]) == 0
    out = capsys.readouterr().out
    assert out.startswith('<script type="application/ld+json">')
    assert "NewsArticle" in out

    target = tmp_path / "brf_r.json"
    assert script.main(["jsonld", "--item", "itm_r", "--out", str(target)]) == 0
    block = json.loads(target.read_text(encoding="utf-8"))
    assert block["@type"] == "NewsArticle"
    assert block["isBasedOn"] == [URL, SECOND_URL]
    assert "author" not in block and "image" not in block


def test_jsonld_for_an_unknown_brief_is_a_usage_error(script, sandbox, capsys):
    assert script.main(["jsonld", "--brief", "brf_nope"]) == 2


# -- overlaps, links, ready --------------------------------------------------


def test_overlaps_reports_nothing_when_only_one_piece_is_stored(script, sandbox, capsys):
    script.main(["build", "--write"])
    capsys.readouterr()
    assert script.main(["overlaps", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["overlaps"] == []
    assert script.main(["overlaps"]) == 0
    assert "candidate list, not a verdict" in capsys.readouterr().out


def test_links_for_an_unknown_item_is_a_usage_error_like_every_other_id(script, sandbox, capsys):
    assert script.main(["links", "--item", "itm_nope"]) == 2
    assert "seo:" in capsys.readouterr().err


def test_a_write_path_refuses_to_store_when_the_backup_fails(script, sandbox, capsys, monkeypatch):
    def broken(*_a, **_k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(script, "backup_database", broken)
    assert script.main(["show", "--brief", "brf_r", "--write"]) == 1
    assert "refusing to store the record" in capsys.readouterr().err
    assert _rows(sandbox, "SELECT * FROM seo_records") == []


def test_ready_walks_the_item_and_reports_the_hops(script, sandbox, capsys):
    script.main(["build", "--write"])
    capsys.readouterr()
    assert script.main(["ready", "--item", "itm_r", "--reason", "titles fixed", "--json"]) == 0
    outcome = json.loads(capsys.readouterr().out)
    assert outcome["moved"] is True
    assert [step["to"] for step in outcome["steps"]] == ["editing", "seo_ready"]
    assert _rows(sandbox, "SELECT state FROM content_items")[0]["state"] == "seo_ready"
    assert _backups(sandbox), "a lifecycle write takes a snapshot first"


def test_ready_refuses_a_published_item_with_a_nonzero_exit(script, sandbox, capsys):
    conn = sqlite3.connect(sandbox["settings"].database_file)
    conn.execute("UPDATE content_items SET state = 'published' WHERE item_id = 'itm_r'")
    conn.commit()
    conn.close()
    assert script.main(["ready", "--item", "itm_r"]) == 1
    assert "no forward route" in capsys.readouterr().out


def test_ready_treats_an_item_that_is_already_there_as_success(script, sandbox, capsys):
    conn = sqlite3.connect(sandbox["settings"].database_file)
    conn.execute("UPDATE content_items SET state = 'seo_ready' WHERE item_id = 'itm_r'")
    conn.commit()
    conn.close()
    assert script.main(["ready", "--item", "itm_r"]) == 0
    assert "already seo_ready" in capsys.readouterr().out


# -- the harness -------------------------------------------------------------


def test_every_documented_command_exists_in_the_handlers_map(script):
    assert set(script.HANDLERS) == {
        "summary", "show", "build", "ready", "audit", "sitemap", "jsonld", "overlaps",
        "links", "demand",
    }


def test_the_windows_shim_runs_the_script_with_utf8():
    shim = (ROOT / "scripts" / "seo.cmd").read_text(encoding="utf-8")
    assert '-X utf8 "scripts\\seo.py"' in shim
    assert ".venv\\Scripts\\python.exe" in shim


def test_a_bad_command_is_rejected_by_the_parser(script):
    with pytest.raises(SystemExit) as exit_info:
        script.main(["not-a-command"])
    assert exit_info.value.code == 2
