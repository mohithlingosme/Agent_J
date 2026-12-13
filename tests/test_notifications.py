"""The pending-brief nudge file and its optional Windows desktop toast."""

from __future__ import annotations

from lexbrief import notifications
from lexbrief.config import Settings
from lexbrief.storage.repo import Repository, connect

NOW = "2026-11-08T11:00:00+00:00"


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
    monkeypatch.delenv("LEXBRIEF_DESKTOP_NOTIFY", raising=False)
    return Settings.from_env()


def _seed_pending(settings: Settings, count: int = 1) -> Repository:
    repo = Repository(connect(settings.database_file))
    for index in range(1, count + 1):
        article = {
            "article_id": f"a{index}",
            "source": "barandbench",
            "domain": "law",
            "url": f"https://example.test/a{index}",
            "canonical_url": f"https://example.test/a{index}",
            "title": f"Court ruling {index}",
            "author": "",
            "published_at": NOW,
            "summary": "",
            "cleaned_text": "The court held the founder liable for fraudulent trading.",
            "content_hash": f"hash-a{index}",
            "content_chars": 60,
            "fetched_at": NOW,
            "ingested_at": NOW,
            "raw_json": "{}",
        }
        repo.insert_article(article)
        repo.create_event(
            event_id=f"evt_{index}", domain="law", title="T", event_date=NOW, now=NOW
        )
        repo.attach_article(
            event_id=f"evt_{index}", article=article, similarity=1.0, now=NOW
        )
        repo.upsert_brief(
            {
                "brief_id": f"brf_evt_{index}",
                "event_id": f"evt_{index}",
                "model": "deepseek-r1:latest",
                "prompt_version": "v3",
                "status": "ok",
                "headline": f"Court holds founder liable {index}",
                "lead": "A court held the founder liable.",
                "what_happened": "The judgment followed an investigation.",
                "body": "A court held the founder liable.",
                "why_it_matters": "The ruling changes the winding up.",
                "key_points": ["Liability established"],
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
    return repo


def test_writes_pending_file_with_count_and_admin_url(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    repo = _seed_pending(settings, count=2)
    path = notifications.write_pending_notification(
        settings, repo, new_count=2, run_id="run_x"
    )
    assert path == notifications.pending_path(settings)
    assert path.is_file()
    text = path.read_text(encoding="utf-8")
    assert "Pending briefs: 2" in text
    assert "New this run: 2" in text
    assert "Run: run_x" in text
    assert notifications.admin_review_url(settings) in text
    assert "/cms" in text
    assert "brf_evt_1" in text
    assert "brf_evt_2" in text
    assert "Nothing is published until you approve it" in text
    # No half-written temporary file is left behind.
    assert not path.with_name(".pending.txt.tmp").exists()
    repo.conn.close()


def test_removes_file_when_nothing_is_pending(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    repo = _seed_pending(settings, count=1)
    path = notifications.write_pending_notification(settings, repo)
    assert path is not None and path.is_file()

    repo.set_publish_status("brf_evt_1", "published")
    result = notifications.write_pending_notification(settings, repo)
    assert result is None
    assert not notifications.pending_path(settings).exists()
    repo.conn.close()


def test_empty_queue_writes_nothing(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    repo = _seed_pending(settings, count=0)
    assert notifications.write_pending_notification(settings, repo) is None
    assert not notifications.pending_path(settings).exists()
    repo.conn.close()


def test_long_queue_is_truncated_with_a_more_line(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    repo = _seed_pending(settings, count=15)
    path = notifications.write_pending_notification(settings, repo)
    text = path.read_text(encoding="utf-8")
    assert "Pending briefs: 15" in text
    assert "and 3 more" in text
    assert text.count("  - brf_evt_") == notifications.MAX_LISTED
    repo.conn.close()


def test_desktop_toast_is_off_unless_enabled(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    repo = _seed_pending(settings, count=1)
    calls: list[tuple] = []
    monkeypatch.setattr(
        notifications, "_desktop_toast", lambda *a, **k: calls.append(a) or True
    )
    notifications.write_pending_notification(settings, repo)
    assert calls == []

    monkeypatch.setenv("LEXBRIEF_DESKTOP_NOTIFY", "1")
    notifications.write_pending_notification(settings, repo)
    assert len(calls) == 1
    assert "waiting for review" in calls[0][0]
    repo.conn.close()


def test_desktop_toast_skipped_on_non_windows(monkeypatch):
    monkeypatch.setattr(notifications.sys, "platform", "linux")
    ran: list = []
    monkeypatch.setattr(
        notifications.subprocess, "run", lambda *a, **k: ran.append(a)
    )
    assert notifications._desktop_toast("title", "body") is False
    assert ran == []


def test_desktop_toast_runs_powershell_on_windows(monkeypatch):
    monkeypatch.setattr(notifications.sys, "platform", "win32")
    captured: dict = {}

    class Result:
        returncode = 0

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        return Result()

    monkeypatch.setattr(notifications.subprocess, "run", fake_run)
    assert notifications._desktop_toast("LexBrief: it's ready", "2 pending") is True
    assert captured["cmd"][0] == "powershell"
    script = captured["cmd"][-1]
    assert "it''s ready" in script  # single quotes are doubled for PowerShell
    assert "ToastNotificationManager" in script