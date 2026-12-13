"""The gate in front of an approval: publishing, the panel and the CLI all obey one rule.

§11 says the verification report is generated *before* approval is possible, and that approving a
material claim the ledger has not verified needs an explicit, logged override. That makes this the
one place in the project where a test can prove something real: an approval either cannot happen
without the owner writing down that they are doing it anyway, or it can.

The cases worth pinning are therefore the four that decide an approval —

* a clean piece publishes, and the report that cleared it is stored first;
* an invented case name refuses, and says so as ``fabrication_risk``;
* an unsourced material claim refuses, and says so as ``unverified_claims``;
* an override publishes and the reason is written to the action log.

plus the asymmetry that keeps the system usable: a report that cannot be built is recorded as a
failure and does not wedge the owner's ability to publish their own work.
"""

from __future__ import annotations

import re

import pytest

from lexbrief.actionlog import read_actions
from lexbrief.admin import auth
from lexbrief.admin.panel import SESSION_COOKIE, create_app
from lexbrief.config import Settings
from lexbrief.evidence.ledger import EvidenceLedger
from lexbrief.publish_cli import main as publish_main
from lexbrief.publishing import PublishError, approve_brief
from lexbrief.storage import migrations
from lexbrief.storage.repo import Repository, connect

NOW = "2026-11-08T09:00:00+00:00"
PASSWORD = "correct horse battery"
ORDER_URL = "https://example.test/orders/meridian-ships"

SOURCE_TEXT = (
    "The Bombay High Court on Monday in Meridian Ships Ltd v. Port of Mumbai Trust (2024) 3 SCR"
    " 456 read Section 37 of the Arbitration and Conciliation Act, 1996 and refused to set aside"
    " the award, saying: \u201cThe tribunal was not guilty of misconduct.\u201d A copy of the order is"
    f" at {ORDER_URL}."
)
CLEAN_LEAD = (
    "The Bombay High Court refused to interfere with an award in Meridian Ships Ltd v. Port of"
    " Mumbai Trust (2024) 3 SCR 456, reading Section 37 of the Arbitration and Conciliation"
    " Act, 1996."
)
FABRICATED_LEAD = (
    "The Bombay High Court refused to interfere with an award in Vodafone Satellite Ltd v."
    " Indian Railways Finance Corp (2031) 9 SCR 999, reading Section 99 of the Arbitration and"
    " Conciliation Act, 1996."
)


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
    return Settings.from_env()


def _record() -> dict:
    return {
        "article_id": "a1",
        "source": "barandbench",
        "domain": "law",
        "url": ORDER_URL,
        "canonical_url": ORDER_URL,
        "title": "Bombay HC upholds arbitral award",
        "author": "",
        "published_at": NOW,
        "summary": "",
        "cleaned_text": SOURCE_TEXT,
        "content_hash": "hash-a1",
        "content_chars": len(SOURCE_TEXT),
        "fetched_at": NOW,
        "ingested_at": NOW,
        "raw_json": "{}",
    }


def _seed(
    settings: Settings,
    *,
    lead: str = CLEAN_LEAD,
    quote: str = "The tribunal was not guilty of misconduct.",
    unverified_claim: str = "",
) -> None:
    """Article, event, brief, the content item that ties them, and any claim asked for."""
    repo = Repository(connect(settings.database_file))
    try:
        repo.insert_article(_record())
        repo.create_event(event_id="evt_1", domain="law", title="T", event_date=NOW, now=NOW)
        repo.attach_article(event_id="evt_1", article=_record(), similarity=1.0, now=NOW)
        repo.upsert_brief(
            {
                "brief_id": "brf_evt_1",
                "event_id": "evt_1",
                "model": "deepseek-r1:latest",
                "prompt_version": "extract-v3+brief-v3",
                "status": "ok",
                "headline": "High Court upholds award in Meridian Ships case",
                "lead": lead,
                "what_happened": f"\u201c{quote}\u201d, the bench said, per {ORDER_URL}.",
                "body": "The award stands.",
                "why_it_matters": "It narrows the grounds on which an award is set aside.",
                "key_points": ["The bench read Section 37 of the 1996 Act"],
                "caveats": ["Only one source was stored"],
                "word_count": 40,
                "source_count": 1,
                "context": {},
                "raw_output": "{}",
                "error": "",
                "created_at": NOW,
                "updated_at": NOW,
            }
        )
        # ``upsert_brief`` keeps the content item in step, so the backfill has nothing to create;
        # calling it anyway proves the report does not depend on the newer sync path.
        assert migrations.backfill_items(repo.conn)["briefs_seen"] == 1
        item_row = repo.conn.execute(
            "SELECT item_id FROM content_items WHERE brief_id = 'brf_evt_1'"
        ).fetchone()
        assert item_row is not None, "the ledger attaches to a content item, not a brief"
        item_id = str(item_row[0])
        store = EvidenceLedger(repo.conn, now=NOW)
        claim = store.add_claim(item_id=item_id, kind="quote", text=quote)["claim_id"]
        store.verify_claim(claim)
        if unverified_claim:
            loose = store.add_claim(item_id=item_id, kind="factual", text=unverified_claim)
            store.verify_claim(loose["claim_id"])
        repo.conn.commit()
    finally:
        repo.conn.close()


def _reports(settings: Settings) -> list[tuple]:
    conn = connect(settings.database_file)
    try:
        return conn.execute(
            "SELECT report_id, verdict, ready_for_approval, override_for, cost_inr"
            " FROM verification_reports"
        ).fetchall()
    finally:
        conn.close()


def _statuses(settings: Settings) -> list[str]:
    return [str(row["status"]) for row in read_actions(settings, limit=20)]


# -- the rule, at the publishing layer ------------------------------------


def test_a_clean_piece_publishes_with_its_report_stored_first(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _seed(settings)
    repo = Repository(connect(settings.database_file))
    try:
        result = approve_brief(settings, repo, "evt_1", deploy=False)
    finally:
        repo.conn.close()
    assert result["status"] == "published"
    check = result["verification"]
    assert check["status"] == "ok" and check["ready_for_approval"] is True
    assert check["override_for"] == "" and check["overridden"] is False
    assert check["claims"] == 1, "the quotation was entered and earned its status"
    stored = _reports(settings)
    assert len(stored) == 1 and stored[0][2] == 1
    assert float(stored[0][4]) == 0.0, "the gate is local, so it is free"
    assert "published" in _statuses(settings)


def test_an_invented_cause_title_refuses_the_approval(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _seed(settings, lead=FABRICATED_LEAD)
    repo = Repository(connect(settings.database_file))
    try:
        with pytest.raises(PublishError) as refused:
            approve_brief(settings, repo, "evt_1", deploy=False)
    finally:
        repo.conn.close()
    message = str(refused.value)
    assert "verification blocks this approval" in message
    assert refused.value.kind == "verification_blocked", (
        "callers must be able to tell a refusal from a breakdown without reading prose"
    )
    assert "case_name" in message, "the owner is told which kind of identifier to go and check"
    assert "--override-reason" in message, "the way through is stated, not hidden"

    conn = connect(settings.database_file)
    try:
        row = conn.execute(
            "SELECT publish_status FROM briefs WHERE brief_id = 'brf_evt_1'"
        ).fetchone()
    finally:
        conn.close()
    assert row[0] == "pending", "a refused approval changes nothing about the brief"
    assert (tmp_path / "exports" / "briefs" / "feed.xml").exists() is False
    stored = _reports(settings)
    assert len(stored) == 1 and stored[0][1] == "blocked" and stored[0][2] == 0
    assert stored[0][3] == "fabrication_risk"
    assert "verification_blocked" in _statuses(settings)


def test_an_override_publishes_and_logs_the_reason_it_gave(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _seed(settings, lead=FABRICATED_LEAD)
    repo = Repository(connect(settings.database_file))
    try:
        result = approve_brief(
            settings, repo, "evt_1", deploy=False,
            override_reason="Cause title confirmed against the certified copy",
        )
    finally:
        repo.conn.close()
    assert result["status"] == "published"
    check = result["verification"]
    assert check["overridden"] is True and check["ready_for_approval"] is False
    assert check["override_for"] == "fabrication_risk"
    assert check["override_reason"] == "Cause title confirmed against the certified copy"
    actions = read_actions(settings, limit=20)
    override = [row for row in actions if row["status"] == "verification_overridden"]
    assert override and override[0]["detail"] == (
        "Cause title confirmed against the certified copy"
    )
    assert override[0]["brief_id"] == "brf_evt_1"


def test_an_unverified_material_claim_refuses_as_a_different_question(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _seed(settings, unverified_claim="The bench sat for four hours before the order.")
    repo = Repository(connect(settings.database_file))
    try:
        with pytest.raises(PublishError) as refused:
            approve_brief(settings, repo, "evt_1", deploy=False)
    finally:
        repo.conn.close()
    assert "material claim" in str(refused.value)
    assert _reports(settings)[0][3] == "unverified_claims", (
        "an unsourced claim is not reported as a fabricated identifier"
    )


def test_an_empty_ledger_does_not_stand_between_the_owner_and_their_site(
    monkeypatch, tmp_path
):
    settings = _settings(monkeypatch, tmp_path)
    _seed(settings)
    conn = connect(settings.database_file)
    conn.execute("DELETE FROM evidence_links")
    conn.execute("DELETE FROM evidence_claims")
    conn.execute("DELETE FROM citations")
    conn.commit()
    repo = Repository(conn)
    try:
        result = approve_brief(settings, repo, "evt_1", deploy=False)
    finally:
        repo.conn.close()
    assert result["status"] == "published"
    assert "no claim is recorded" in result["verification"]["reason"]


def test_a_check_that_cannot_run_is_reported_rather_than_wedging_the_publish(
    monkeypatch, tmp_path
):
    settings = _settings(monkeypatch, tmp_path)
    _seed(settings)

    def broken(*args, **kwargs):
        raise RuntimeError("the checker itself is out of memory")

    monkeypatch.setattr("lexbrief.publishing.report_for_brief", broken)
    repo = Repository(connect(settings.database_file))
    try:
        result = approve_brief(settings, repo, "evt_1", deploy=False)
    finally:
        repo.conn.close()
    assert result["status"] == "published", "a broken checker must not own the site"
    assert result["verification"]["status"] == "failed"
    assert "nothing was checked" in result["verification"]["reason"]
    assert _reports(settings) == [], "a report that never ran is not stored as if it had"
    assert "verification_failed" in _statuses(settings)


# -- the panel ------------------------------------------------------------


def _client(settings: Settings):
    app = create_app(settings)
    app.testing = True
    client = app.test_client()
    client.environ_base["REMOTE_ADDR"] = "127.0.0.1"
    return client


def _token(html: str) -> str:
    match = re.search(r'name="csrf" value="([^"]+)"', html)
    assert match, "csrf token missing"
    return match.group(1)


def _logged_in_client(monkeypatch, tmp_path, **seed_kwargs):
    settings = _settings(monkeypatch, tmp_path)
    _seed(settings, **seed_kwargs)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    client = _client(settings)
    page = client.get("/login")
    assert client.post(
        "/login",
        data={"csrf": _token(page.text), "admin_id": "editor", "password": PASSWORD},
    ).status_code == 302
    return settings, client, _token(client.get("/cms").text)


def test_the_verify_route_stores_a_report_and_says_what_it_found(monkeypatch, tmp_path):
    settings, client, token = _logged_in_client(monkeypatch, tmp_path)
    response = client.post("/cms/brf_evt_1/verify", data={"csrf": token})
    assert response.status_code == 302
    follow = client.get(response.headers["Location"], follow_redirects=False)
    assert follow.status_code == 200
    assert _reports(settings)[0][2] == 1, "the clean piece is stored as ready"
    assert "verification" in client.get("/cms").text.lower()


def test_the_verify_route_needs_the_same_csrf_as_an_approval(monkeypatch, tmp_path):
    _, client, _ = _logged_in_client(monkeypatch, tmp_path)
    assert client.post("/cms/brf_evt_1/verify", data={}).status_code == 400


def test_the_verify_route_names_a_brief_that_is_not_there(monkeypatch, tmp_path):
    settings, client, token = _logged_in_client(monkeypatch, tmp_path)
    response = client.post("/cms/brf_none/verify", data={"csrf": token})
    assert response.status_code == 302
    assert _reports(settings) == [], "no brief means no report row"


def test_the_report_is_readable_as_plain_text_without_storing_anything(
    monkeypatch, tmp_path
):
    settings, client, _ = _logged_in_client(monkeypatch, tmp_path)
    response = client.get("/cms/brf_evt_1/report.md")
    assert response.status_code == 200
    assert response.mimetype == "text/plain"
    text = response.get_data(as_text=True)
    assert text.startswith("# Verification report")
    assert "## Blockers (0)" in text
    assert _reports(settings) == [], "reading a report is not the same as approving to one"
    assert client.get("/cms/brf_none/report.md").status_code == 404


def test_a_blocked_piece_cannot_be_approved_from_the_panel_until_the_box_is_filled(
    monkeypatch, tmp_path
):
    settings, client, token = _logged_in_client(monkeypatch, tmp_path, lead=FABRICATED_LEAD)
    refused = client.post("/cms/brf_evt_1/approve", data={"csrf": token})
    follow = client.get(refused.headers["Location"])
    assert "Cannot publish: verification blocks this approval" in follow.text
    refusals = [
        row for row in read_actions(settings, limit=20)
        if row["action"] == "publish" and row["brief_id"] == "brf_evt_1"
    ]
    assert [row["status"] for row in refusals] == ["verification_blocked"], (
        "one entry, filed as the refusal it is — the panel does not add a second row as 'failed'"
    )
    assert client.get("/cms/brf_evt_1/report.md").get_data(as_text=True).count("BLOCK") == 0
    assert "case_name" in client.get("/cms/brf_evt_1/report.md").get_data(as_text=True)

    approved = client.post(
        "/cms/brf_evt_1/approve",
        data={"csrf": token, "override_reason": "Checked against the certified copy"},
    )
    assert approved.status_code == 302
    flash = client.get(approved.headers["Location"]).text
    assert "Published brf_evt_1" in flash
    assert "Verification said no (fabrication_risk)" in flash
    conn = connect(settings.database_file)
    try:
        assert conn.execute(
            "SELECT publish_status FROM briefs"
        ).fetchone()[0] == "published"
    finally:
        conn.close()


def test_the_cms_page_shows_the_last_report_for_each_brief(monkeypatch, tmp_path):
    _, client, token = _logged_in_client(monkeypatch, tmp_path, lead=FABRICATED_LEAD)
    assert "verification blocked" not in client.get("/cms").text, "not checked yet"
    client.post("/cms/brf_evt_1/verify", data={"csrf": token})
    page = client.get("/cms").text
    assert "verification blocked" in page
    assert "full report" in page, "the owner can always open what the verdict is made of"


# -- the CLI --------------------------------------------------------------


def test_publish_cli_refuses_then_accepts_with_a_reason(monkeypatch, tmp_path, capsys):
    settings = _settings(monkeypatch, tmp_path)
    _seed(settings, lead=FABRICATED_LEAD)
    repo = Repository(connect(settings.database_file))
    try:
        assert publish_main(["approve", "evt_1", "--no-deploy"]) == 1
        err = capsys.readouterr().err
        assert "verification blocks this approval" in err
        assert "Traceback" not in err
        assert publish_main(
            ["approve", "evt_1", "--no-deploy", "--override-reason", "verified by hand"]
        ) == 0
        out = capsys.readouterr().out
    finally:
        repo.conn.close()
    assert "overridden: verified by hand" in out
    assert "published brf_evt_1" in out
