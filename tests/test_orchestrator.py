"""Orchestrator contract: locks, stage skipping, reports and exit codes."""

from __future__ import annotations

import json
import os

import pytest

from lexbrief import orchestrator
from lexbrief.ai.client import InsufficientMemory, ModelResult, OllamaUnavailable
from lexbrief.config import Settings
from lexbrief.locks import LockHeld, acquire, release
from lexbrief.orchestrator import RunOptions, main, run_journalist
from lexbrief.storage.repo import connect

NOW = "2026-11-05T08:00:00+00:00"
DEAD_PID = 2_000_000_000
CONTEXT = {
    "summary": "Crude oil fell after the US midterm elections.",
    "facts": ["Brent fell below $94 a barrel."],
    "numbers": ["$94 a barrel", "8.7%"],
    "dates": [],
    "quotes": [],
    "parties": ["Brent", "US"],
    "legal_or_policy_points": [],
    "uncertainties": [],
}
BRIEF = {
    "headline": "Oil falls as US midterms shift the war outlook",
    "lead": "Crude prices fell after the US midterm elections.",
    "what_happened": " ".join(f"detail{i}" for i in range(295)),
    "why_it_matters": "Lower crude prices could ease fuel costs for consumers.",
    "key_points": ["Brent below $94", "Markets price de-escalation"],
    "caveats": ["The political effect is unconfirmed."],
    "source_article_ids": ["mint1", "mint2"],
}


@pytest.fixture()
def settings(tmp_path, monkeypatch) -> Settings:
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(tmp_path / "test.db"))
    monkeypatch.setenv("LEXBRIEF_RAW_ROOT", str(tmp_path / "raw"))
    monkeypatch.setenv("LEXBRIEF_REPORTS_ROOT", str(tmp_path / "reports"))
    monkeypatch.setenv("LEXBRIEF_LOGS_ROOT", str(tmp_path / "logs"))
    return Settings.from_env()


class FakeOllama:
    def __init__(
        self,
        *,
        ready_error: Exception | None = None,
        memory_error: Exception | None = None,
    ) -> None:
        self.ready_error = ready_error
        self.memory_error = memory_error

    def ensure_ready(self):
        if self.ready_error:
            raise self.ready_error
        return {
            "base_url": "http://localhost:11434",
            "version": "test",
            "model": "deepseek-r1:latest",
        }

    def check_memory(self):
        if self.memory_error:
            raise self.memory_error
        return 4000.0

    def generate_json(self, prompt, *, system, num_predict, attempts=2, **labels):
        payload = CONTEXT if "fact extractor" in system else BRIEF
        return ModelResult(
            payload=payload,
            raw=json.dumps(payload),
            thinking="",
            metrics={},
            attempts=1,
        )


def _use_client(monkeypatch, **kwargs) -> FakeOllama:
    client = FakeOllama(**kwargs)
    monkeypatch.setattr(orchestrator, "model_client", lambda settings, **_: client)
    return client


def _fake_scrape(stored: int = 0, status: str = "ok") -> dict:
    return {
        "run_id": "scrape-test",
        "report_file": "reports/scraper/scrape-test.json",
        "report_error": "",
        "sources": [
            {
                "name": "mint",
                "domain": "business",
                "status": status,
                "discovered": stored,
                "stored": stored,
                "failures": [],
            }
        ],
    }


def _use_scrape(monkeypatch, report: dict) -> None:
    monkeypatch.setattr(
        orchestrator.scraper_controller,
        "run_selection",
        lambda *args, **kwargs: report,
    )


def _write_corpus(settings: Settings) -> None:
    source = settings.raw_root / "mint"
    source.mkdir(parents=True)
    articles = [
        {
            "article_id": "mint1",
            "source": "mint",
            "domain": "business",
            "url": "https://x/1",
            "canonical_url": "https://x/1",
            "title": "US midterm election results: Impact on crude oil prices after Trump's loss",
            "author": "Livemint",
            "published_at": "2026-11-05T05:20:12+00:00",
            "summary": "Crude fell below $94 a barrel.",
            "content": "Brent crude fell below $94 a barrel after the midterm elections. "
            "Markets weighed an end to the Iran war and its effect on oil supplies. " * 3,
            "fetched_at": NOW,
        },
        {
            "article_id": "mint2",
            "source": "mint",
            "domain": "business",
            "url": "https://x/2",
            "canonical_url": "https://x/2",
            "title": "US midterm election results: Can Trump's setback ease gasoline prices as oil markets bet on Iran war de-escalation?",
            "author": "Livemint",
            "published_at": "2026-11-05T06:41:21+00:00",
            "summary": "Gasoline prices could ease after crude slumped.",
            "content": "US motorists could get relief as crude oil declined after the midterm elections. "
            "The prospect of lower fuel costs follows the Republican Party's losses. " * 3,
            "fetched_at": NOW,
        },
    ]
    (source / "articles.json").write_text(json.dumps(articles), encoding="utf-8")


def test_full_run_writes_report_and_is_idempotent(settings, monkeypatch):
    _write_corpus(settings)
    _use_scrape(monkeypatch, _fake_scrape(stored=2))
    _use_client(monkeypatch)

    report = run_journalist(settings, RunOptions(keep_awake=False))

    assert report["status"] == "ok"
    assert report["exit_code"] == 0
    assert report["stages"]["scrape"]["status"] == "ok"
    assert report["stages"]["process"]["new"] == 2
    assert report["stages"]["process"]["events_created"] == 1
    assert report["stages"]["briefs"]["requested"] == 1
    assert report["stages"]["briefs"]["generated"] == 1
    assert report["stages"]["briefs"]["events"][0]["status"] == "ok"

    report_path = settings.reports_root / "journalist" / f"{report['run_id']}.json"
    latest = settings.reports_root / "journalist" / "latest.json"
    assert report_path.exists()
    assert latest.exists()
    assert report["report_file"] == str(report_path)
    assert json.loads(latest.read_text(encoding="utf-8"))["status"] == "ok"
    assert not (settings.logs_root / "journalist" / "journalist.lock").exists()
    assert not (settings.logs_root / "ai" / "generate.lock").exists()
    assert "status=ok" in (settings.logs_root / "journalist.log").read_text(encoding="utf-8")

    connection = connect(settings.database_file)
    row = connection.execute(
        "SELECT status, error FROM runs WHERE run_id = ?", (report["run_id"],)
    ).fetchone()
    connection.close()
    assert row is not None
    assert row["status"] == "ok"
    assert row["error"] == ""

    second = run_journalist(
        settings, RunOptions(keep_awake=False, skip_scrape=True)
    )
    assert second["status"] == "ok"
    assert second["stages"]["process"]["new"] == 0
    assert second["stages"]["process"]["duplicates"] == 2
    assert second["stages"]["briefs"]["requested"] == 0
    assert second["stages"]["briefs"]["status"] == "empty"


def test_overlapping_run_is_ignored(settings, monkeypatch):
    lock = settings.logs_root / "journalist" / "journalist.lock"
    acquire(lock)
    monkeypatch.setattr(
        orchestrator.scraper_controller,
        "run_selection",
        lambda *args, **kwargs: pytest.fail("an overlapping run must not crawl"),
    )

    report = run_journalist(settings, RunOptions(keep_awake=False))

    assert report["status"] == "ignored"
    assert report["exit_code"] == 0
    assert "another journalist run holds" in report["error"]
    assert not (settings.reports_root / "journalist").exists()
    assert "ignored" in (settings.logs_root / "journalist.log").read_text(encoding="utf-8")


def test_stale_journalist_lock_is_reclaimed(settings, monkeypatch):
    lock = settings.logs_root / "journalist" / "journalist.lock"
    lock.parent.mkdir(parents=True)
    lock.write_text(
        json.dumps({"pid": DEAD_PID, "started_at": NOW}), encoding="utf-8"
    )
    _use_client(monkeypatch)

    report = run_journalist(
        settings,
        RunOptions(keep_awake=False, skip_scrape=True, skip_process=True),
    )

    assert report["status"] == "ok"
    assert report["exit_code"] == 0
    assert not lock.exists()


def test_low_ram_defers_briefs_and_releases_locks(settings, monkeypatch):
    _use_client(monkeypatch, memory_error=InsufficientMemory("only 300 MB free"))

    report = run_journalist(
        settings,
        RunOptions(keep_awake=False, skip_scrape=True, skip_process=True),
    )

    assert report["status"] == "skipped"
    assert report["exit_code"] == 0
    assert report["stages"]["briefs"]["status"] == "skipped_low_ram"
    assert "300 MB" in report["stages"]["briefs"]["error"]
    assert not (settings.logs_root / "ai" / "generate.lock").exists()
    assert not (settings.logs_root / "journalist" / "journalist.lock").exists()
    assert (settings.reports_root / "journalist" / "latest.json").exists()


def test_ollama_unavailable_is_attention_not_a_crash(settings, monkeypatch):
    _use_client(
        monkeypatch,
        ready_error=OllamaUnavailable("Ollama is not reachable at http://localhost:11434"),
    )

    report = run_journalist(
        settings,
        RunOptions(keep_awake=False, skip_scrape=True, skip_process=True),
    )

    assert report["status"] == "partial"
    assert report["exit_code"] == 1
    assert report["stages"]["briefs"]["status"] == "skipped"
    assert "not reachable" in report["stages"]["briefs"]["error"]
    assert any("Ollama is not reachable" in error for error in report["errors"])
    assert not (settings.logs_root / "ai" / "generate.lock").exists()


def test_scrape_failure_is_reported_and_later_stages_still_run(settings, monkeypatch):
    _write_corpus(settings)

    def explode(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(orchestrator.scraper_controller, "run_selection", explode)
    _use_client(monkeypatch)

    report = run_journalist(settings, RunOptions(keep_awake=False))

    assert report["status"] == "failed"
    assert report["exit_code"] == 1
    assert report["stages"]["scrape"]["status"] == "failed"
    assert report["stages"]["process"]["status"] == "ok"
    assert report["stages"]["briefs"]["generated"] == 1
    assert any("scrape: RuntimeError: boom" in error for error in report["errors"])


def test_ai_lock_held_skips_briefs_without_failing_the_run(settings, monkeypatch):
    acquire(settings.logs_root / "ai" / "generate.lock")
    monkeypatch.setattr(
        orchestrator,
        "model_client",
        lambda settings, **_: pytest.fail("a held AI lock must not construct a client"),
    )

    report = run_journalist(
        settings,
        RunOptions(keep_awake=False, skip_scrape=True, skip_process=True),
    )

    assert report["status"] == "skipped"
    assert report["exit_code"] == 0
    assert report["stages"]["briefs"]["status"] == "skipped"
    assert "another brief job holds" in report["stages"]["briefs"]["reason"]
    assert (settings.logs_root / "ai" / "generate.lock").exists()


def test_dry_run_writes_nothing(settings):
    report = run_journalist(
        settings,
        RunOptions(dry_run=True, domains=("law",), keep_awake=False),
    )

    assert report["status"] == "dry_run"
    assert report["exit_code"] == 0
    assert report["plan"]["sources"] == ["livelaw", "barandbench", "indiankanoon"]
    assert not (settings.reports_root / "journalist").exists()
    assert not settings.logs_root.exists()


def test_force_lock_replaces_the_journalist_lock(settings, monkeypatch):
    acquire(settings.logs_root / "journalist" / "journalist.lock")
    _use_client(monkeypatch)

    report = run_journalist(
        settings,
        RunOptions(keep_awake=False, skip_scrape=True, skip_process=True, force_lock=True),
    )

    assert report["status"] == "ok"
    assert report["stages"]["briefs"]["status"] == "empty"
    assert report["exit_code"] == 0
    assert not (settings.logs_root / "journalist" / "journalist.lock").exists()


def test_bad_source_selection_exits_usage(settings, capsys):
    assert main(["--source", "nope", "--dry-run"]) == 2
    assert "unknown source" in capsys.readouterr().out


def test_limit_must_be_positive(settings, capsys):
    assert main(["--limit", "0"]) == 2
    assert "--limit must be at least 1" in capsys.readouterr().err


def test_lock_utility_round_trip(tmp_path):
    path = tmp_path / "locks" / "test.lock"
    acquire(path)
    assert json.loads(path.read_text(encoding="utf-8"))["pid"] == os.getpid()

    with pytest.raises(LockHeld):
        acquire(path)

    acquire(path, force=True)
    assert path.exists()
    release(path)
    assert not path.exists()
    release(path)


def test_lock_utility_reclaims_only_a_dead_pid(tmp_path):
    path = tmp_path / "locks" / "stale.lock"
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps({"pid": DEAD_PID, "started_at": NOW}), encoding="utf-8"
    )

    with pytest.raises(LockHeld):
        acquire(path)
    acquire(path, reclaim_stale=True)
    assert json.loads(path.read_text(encoding="utf-8"))["pid"] == os.getpid()

    with pytest.raises(LockHeld):
        acquire(path, reclaim_stale=True)
    release(path)
