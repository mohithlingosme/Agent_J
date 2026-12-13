"""End-to-end CLI behaviour with a temporary corpus and database."""

from __future__ import annotations

import json

from lexbrief.ai.client import ModelResult
from lexbrief.pipeline_cli import main
from lexbrief.storage.repo import Repository, connect

NOW = "2026-11-05T08:00:00+00:00"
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


class FakeOllama:
    def __init__(self, settings) -> None:
        self.settings = settings

    def ensure_ready(self):
        return {
            "base_url": "http://localhost:11434",
            "version": "test",
            "model": "deepseek-r1:latest",
        }

    def generate_json(self, prompt, *, system, num_predict, attempts=2, **labels):
        payload = CONTEXT if "fact extractor" in system else BRIEF
        return ModelResult(
            payload=payload,
            raw=json.dumps(payload),
            thinking="",
            metrics={},
            attempts=1,
        )


def _set_env(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(tmp_path / "test.db"))
    monkeypatch.setenv("LEXBRIEF_RAW_ROOT", str(tmp_path / "raw"))
    monkeypatch.setenv("LEXBRIEF_REPORTS_ROOT", str(tmp_path / "reports"))
    monkeypatch.setenv("LEXBRIEF_LOGS_ROOT", str(tmp_path / "logs"))


def _write_corpus(tmp_path) -> None:
    source = tmp_path / "raw" / "mint"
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


def test_process_new_is_incremental_and_writes_a_report(monkeypatch, tmp_path, capsys):
    _set_env(monkeypatch, tmp_path)
    _write_corpus(tmp_path)

    assert main(["process-new", "--json"]) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["totals"]["seen"] == 2
    assert first["totals"]["new"] == 2
    assert first["totals"]["events_created"] == 1
    assert first["totals"]["attached_existing"] == 1

    reports = list((tmp_path / "reports" / "pipeline").glob("*process.json"))
    assert len(reports) == 1

    assert main(["process-new", "--json"]) == 0
    second = json.loads(capsys.readouterr().out)
    assert second["totals"]["new"] == 0
    assert second["totals"]["duplicates"] == 2
    assert second["totals"]["events_created"] == 0
    assert second["totals"]["articles_clustered"] == 0

    repo = Repository(connect(tmp_path / "test.db"))
    assert repo.article_count() == 2
    assert repo.event_count() == 1
    assert repo.get_event(repo.pending_events(1)[0]["event_id"])["article_count"] == 2


def test_list_briefs_on_an_empty_database(monkeypatch, tmp_path, capsys):
    _set_env(monkeypatch, tmp_path)
    assert main(["list-briefs"]) == 0
    assert capsys.readouterr().out.strip() == "no briefs"


def test_generate_dry_run_does_not_call_the_model(monkeypatch, tmp_path, capsys):
    _set_env(monkeypatch, tmp_path)
    _write_corpus(tmp_path)
    assert main(["process-new"]) == 0
    capsys.readouterr()

    assert main(["generate-briefs", "--dry-run", "--limit", "2"]) == 0
    output = capsys.readouterr().out
    assert "dry run: 1 pending event(s)" in output
    assert "planned" in output
    assert "US midterm election results" in output


def test_generate_briefs_stores_one_brief_and_is_idempotent(
    monkeypatch, tmp_path, capsys
):
    _set_env(monkeypatch, tmp_path)
    _write_corpus(tmp_path)
    monkeypatch.setattr(
        "lexbrief.pipeline_cli.model_client", lambda settings, **_: FakeOllama(settings)
    )
    assert main(["process-new"]) == 0
    capsys.readouterr()

    assert main(["generate-briefs", "--limit", "1", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["generated"] == 1
    assert report["events"][0]["status"] == "ok"
    assert not (tmp_path / "logs" / "ai" / "generate.lock").exists()

    assert main(["generate-briefs", "--limit", "1", "--json"]) == 0
    second = json.loads(capsys.readouterr().out)
    assert second["requested"] == 0
    assert second["generated"] == 0

    assert main(["list-briefs", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert len(rows) == 1
    assert rows[0]["status"] == "ok"
    assert rows[0]["article_count"] == 2


def test_second_generate_process_is_refused_by_the_lock(monkeypatch, tmp_path, capsys):
    _set_env(monkeypatch, tmp_path)
    _write_corpus(tmp_path)
    monkeypatch.setattr(
        "lexbrief.pipeline_cli.model_client", lambda settings, **_: FakeOllama(settings)
    )
    assert main(["process-new"]) == 0
    capsys.readouterr()

    lock = tmp_path / "logs" / "ai" / "generate.lock"
    lock.parent.mkdir(parents=True)
    lock.write_text(json.dumps({"pid": 1, "started_at": NOW}), encoding="utf-8")

    assert main(["generate-briefs", "--limit", "1"]) == 2
    assert "another brief job holds" in capsys.readouterr().err
