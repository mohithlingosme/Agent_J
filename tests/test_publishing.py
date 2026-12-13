"""Approve/reject publishing: export, deploy rollback, deletion and audit log."""

from __future__ import annotations

import json
import sys

from lexbrief.actionlog import read_actions, append_action
from lexbrief.config import Settings
from lexbrief.publish_cli import main as publish_main
from lexbrief.publishing import PublishError, approve_brief, reject_brief
from lexbrief.storage.repo import Repository, connect

NOW = "2026-11-08T09:00:00+00:00"


def _set_env(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(tmp_path / "test.db"))
    monkeypatch.setenv("LEXBRIEF_LOGS_ROOT", str(tmp_path / "logs"))
    monkeypatch.setenv("LEXBRIEF_REPORTS_ROOT", str(tmp_path / "reports"))
    monkeypatch.setenv("LEXBRIEF_EXPORTS_ROOT", str(tmp_path / "exports"))
    monkeypatch.setenv("LEXBRIEF_SOCIAL_ROOT", str(tmp_path / "social"))
    monkeypatch.setenv("LEXBRIEF_BACKUPS_ROOT", str(tmp_path / "backups"))
    monkeypatch.setenv("LEXBRIEF_DEPLOY_MODE", "none")


def _record(article_id: str = "a1", source: str = "barandbench") -> dict:
    return {
        "article_id": article_id,
        "source": source,
        "domain": "law",
        "url": f"https://example.test/{article_id}",
        "canonical_url": f"https://example.test/{article_id}",
        "title": "Court holds founder liable",
        "author": "",
        "published_at": "2026-11-08T08:00:00+00:00",
        "summary": "",
        "cleaned_text": "The court held the founder liable for fraudulent trading.",
        "content_hash": f"hash-{article_id}",
        "content_chars": 60,
        "fetched_at": NOW,
        "ingested_at": NOW,
        "raw_json": "{}",
    }


def _brief(event_id: str = "evt_1", *, status: str = "ok") -> dict:
    return {
        "brief_id": f"brf_{event_id}",
        "event_id": event_id,
        "model": "deepseek-r1:latest",
        "prompt_version": "extract-v3+brief-v3",
        "status": status,
        "headline": "Court holds founder liable for fraudulent trading",
        "lead": "A court held the founder liable.",
        "what_happened": "The judgment followed a long investigation.",
        "body": (
            "A court held the founder liable.\n\n"
            "The judgment followed a long investigation.\n\n"
            "The ruling changes how the group is wound up."
        ),
        "why_it_matters": "The ruling changes how the group is wound up.",
        "key_points": ["Liability established"],
        "caveats": ["The final award is pending."],
        "word_count": 22,
        "source_count": 0,
        "context": {"summary": "x"},
        "raw_output": "{}",
        "error": "",
        "created_at": NOW,
        "updated_at": NOW,
    }


def _seed(repo: Repository) -> None:
    repo.insert_article(_record())
    repo.create_event(event_id="evt_1", domain="law", title="T", event_date=NOW, now=NOW)
    repo.attach_article(event_id="evt_1", article=_record(), similarity=1.0, now=NOW)
    assert repo.upsert_brief(_brief()) is True


def _repo(monkeypatch, tmp_path) -> Repository:
    _set_env(monkeypatch, tmp_path)
    return Repository(connect(tmp_path / "test.db"))


def test_approve_exports_feed_and_logs(monkeypatch, tmp_path):
    repo = _repo(monkeypatch, tmp_path)
    _seed(repo)
    settings = Settings.from_env()
    assert repo.list_pending() and repo.list_published() == []

    result = approve_brief(settings, repo, "evt_1", deploy=False)
    assert result["status"] == "published"
    assert repo.resolve_brief("evt_1")["publish_status"] == "published"
    assert repo.resolve_brief("evt_1")["published_at"]

    exports = tmp_path / "exports" / "briefs"
    files = [p for p in exports.glob("*.md") if not p.name.startswith("index")]
    assert len(files) == 1
    text = files[0].read_text(encoding="utf-8")
    assert "publish_status: published" in text
    assert "published_at:" in text
    assert (exports / "feed.xml").is_file()
    assert (exports / "index.md").is_file()

    actions = read_actions(settings, limit=5)
    # Phase 6 added one line after the publish: the distribution hook records what it did, and the audit
    # trail is newest-first, so "publish" is now the second row rather than the first. Both are looked up
    # by name here because the promise is that approving writes them, not the order they happen to land in.
    publish = next(row for row in actions if row["action"] == "publish")
    assert publish["status"] == "published"
    assert publish["brief_id"] == "brf_evt_1"
    ship_row = next(row for row in actions if row["action"] == "ship")
    assert ship_row["brief_id"] == "brf_evt_1"
    assert "ship after approval for brf_evt_1" in ship_row["detail"]
    assert result["backup"]["ok"] is True

    assert repo.list_pending() == []
    assert len(repo.list_published()) == 1


def test_approving_twice_is_refused(monkeypatch, tmp_path):
    repo = _repo(monkeypatch, tmp_path)
    _seed(repo)
    settings = Settings.from_env()
    approve_brief(settings, repo, "evt_1", deploy=False)
    try:
        approve_brief(settings, repo, "evt_1", deploy=False)
    except PublishError as exc:
        assert "already published" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("second approve should fail")


def test_failed_deploy_rolls_back_to_pending(monkeypatch, tmp_path):
    repo = _repo(monkeypatch, tmp_path)
    _seed(repo)
    command = f'"{sys.executable}" -c "import sys; sys.exit(3)"'
    monkeypatch.setenv("LEXBRIEF_DEPLOY_MODE", "custom")
    monkeypatch.setenv("LEXBRIEF_DEPLOY_COMMAND", command)
    settings = Settings.from_env()

    result = approve_brief(settings, repo, "evt_1")
    assert result["status"] == "deploy_failed"
    row = repo.resolve_brief("evt_1")
    assert row["publish_status"] == "pending"
    assert row["published_at"] == ""
    exports = tmp_path / "exports" / "briefs"
    assert not [p for p in exports.glob("*.md") if not p.name.startswith("index")]
    assert "No published briefs" in (exports / "index.md").read_text(encoding="utf-8")
    actions = read_actions(settings, limit=5)
    assert actions[0]["status"] == "deploy_failed"


def test_custom_deploy_success_is_recorded(monkeypatch, tmp_path):
    repo = _repo(monkeypatch, tmp_path)
    _seed(repo)
    monkeypatch.setenv("LEXBRIEF_DEPLOY_MODE", "custom")
    monkeypatch.setenv(
        "LEXBRIEF_DEPLOY_COMMAND",
        f'"{sys.executable}" -c "print(\'deployed {{brief_id}}\')"',
    )
    settings = Settings.from_env()
    result = approve_brief(settings, repo, "evt_1")
    assert result["status"] == "published"
    assert result["deploy"]["mode"] == "custom"
    assert "deployed brf_evt_1" in result["deploy"]["output"]


def test_reject_deletes_brief_exports_social_and_tombstones_event(monkeypatch, tmp_path):
    repo = _repo(monkeypatch, tmp_path)
    _seed(repo)
    settings = Settings.from_env()
    approve_brief(settings, repo, "evt_1", deploy=False)

    pack = tmp_path / "social" / "instagram" / "brf_evt_1" / "20261108T090000Z"
    pack.mkdir(parents=True)
    (pack / "caption.md").write_text("caption", encoding="utf-8")
    youtube = tmp_path / "social" / "youtube" / "2026-W45"
    youtube.mkdir(parents=True)
    (youtube / "pack.json").write_text(
        json.dumps({"source_brief_ids": ["brf_evt_1"]}), encoding="utf-8"
    )

    result = reject_brief(settings, repo, "evt_1", reason="wrong cluster")
    assert result["status"] == "rejected"
    assert repo.resolve_brief("evt_1") is None
    assert repo.list_pending() == []
    assert not pack.exists()
    assert not youtube.exists()
    exports = tmp_path / "exports" / "briefs"
    assert not [p for p in exports.glob("*.md") if not p.name.startswith("index")]
    assert "No published briefs" in (exports / "index.md").read_text(encoding="utf-8")
    status = repo.conn.execute(
        "SELECT status FROM events WHERE event_id='evt_1'"
    ).fetchone()[0]
    assert status == "rejected"
    assert repo.pending_events(limit=10) == []

    actions = read_actions(settings, limit=5)
    assert actions[0]["action"] == "reject"
    assert actions[0]["status"] == "deleted"


def test_reject_removes_the_linkedin_deck_the_phase_six_builder_wrote(monkeypatch, tmp_path):
    """A rejected brief's deck folder goes with it — and another brief's deck does not.

    ``_remove_social_files`` was written for the Instagram pack and the YouTube week, and Phase 6 added a
    third folder per brief underneath ``social\\linkedin``. The live-copy smoke pass found the gap: a
    rejected brief left ``linkedin\\brf_d999c5aa0487\\slides.json`` behind, which is exactly the kind of
    reference the reject contract says must not survive.
    """
    from lexbrief.distribute import packages

    repo = _repo(monkeypatch, tmp_path)
    _seed(repo)
    settings = Settings.from_env()
    approve_brief(settings, repo, "evt_1", deploy=False)

    deck = packages.deck_directory(settings, "brf_evt_1")
    assert deck.is_dir(), "approve's distribution hook builds the deck it publishes"
    assert deck.parent == packages.linkedin_root(settings), "the deck lives under the linkedin root"
    other = packages.deck_directory(settings, "brf_other")
    for folder in (deck, other):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "slides.json").write_text("{}", encoding="utf-8")
        (folder / "carousel.pdf").write_bytes(b"%PDF-1.4")

    result = reject_brief(settings, repo, "evt_1", reason="wrong cluster")

    assert not deck.exists(), f"reject reported {result['removed_files']}"
    assert str(deck) in result["removed_files"]
    assert other.is_dir(), "a deck belonging to a brief nobody rejected is not this reject's business"
    assert (other / "carousel.pdf").is_file()


def test_publish_cli_lists_approves_and_rejects(monkeypatch, tmp_path, capsys):
    repo = _repo(monkeypatch, tmp_path)
    _seed(repo)
    repo.close() if hasattr(repo, "close") else repo.conn.close()

    assert publish_main(["list-pending", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [row["brief_id"] for row in rows] == ["brf_evt_1"]

    assert publish_main(["approve", "brf_evt_1", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "published"

    assert publish_main(["list-published", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [row["brief_id"] for row in rows] == ["brf_evt_1"]

    assert publish_main(["reject", "brf_evt_1", "--reason", "test"]) == 0
    out = capsys.readouterr().out
    # Two removals, not the one this test used to expect: approve's distribution hook builds a LinkedIn
    # deck folder under social/linkedin, and reject takes that folder with the exported page. #105's
    # live-copy smoke pass is what found the deck surviving a rejection.
    assert "2 file(s) removed" in out
    assert not (tmp_path / "social" / "linkedin" / "brf_evt_1").exists()

    assert publish_main(["log", "--json", "--limit", "3"]) == 0
    records = json.loads(capsys.readouterr().out)
    # Three lines for two commands: approving publishes and then runs the distribution hook, which is a
    # separate audit entry because it is a separate thing that can have gone wrong.
    assert [record["action"] for record in records] == ["reject", "ship", "publish"]


def test_action_log_survives_a_malformed_line(monkeypatch, tmp_path):
    _set_env(monkeypatch, tmp_path)
    settings = Settings.from_env()
    append_action(settings, "publish", actor="panel", status="published")
    path = tmp_path / "logs" / "actions.jsonl"
    with path.open("a", encoding="utf-8") as handle:
        handle.write("not json\n")
    records = read_actions(settings, limit=10)
    assert len(records) == 1
    assert records[0]["actor"] == "panel"
