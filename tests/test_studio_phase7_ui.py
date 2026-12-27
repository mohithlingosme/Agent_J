"""Phase 7 UI and HTTP API: Goals & KPI, experiments and performance comparisons.

* ``/studio/goals`` and ``/studio/performance`` require login, write nothing on GET, use
  labelled controls with no inline style or script, and render missing values as missing.
* Goal, measurement, from-analytics and experiment forms validate through the module and
  flash honest messages.
* ``/studio/api/goals``, ``/studio/api/experiments`` and ``/studio/api/performance``
  enforce auth, CSRF, validation (422), conflicts (409), not-found (404) and envelopes.
* The legacy ``/studio/analytics`` page and the newsroom empty state still render.
"""

from __future__ import annotations

import json
import re
import sqlite3
from html.parser import HTMLParser
from pathlib import Path

import pytest

from lexbrief.admin import auth
from lexbrief.admin.panel import SESSION_COOKIE, create_app
from lexbrief.analytics import store as analytics_store
from lexbrief.config import Settings
from lexbrief.storage.repo import connect

PASSWORD = "correct horse battery"
NOW = "2026-12-16T09:00:00+00:00"


def _client(settings: Settings):
    app = create_app(settings)
    app.testing = True
    app.config["STUDIO_ENV_PATH"] = str(Path(settings.data_root) / "studio.env")
    client = app.test_client()
    client.environ_base["REMOTE_ADDR"] = "127.0.0.1"
    return client


def _token(html: str) -> str:
    match = re.search(r'name="csrf" value="([^"]+)"', html)
    assert match, "csrf token missing"
    return match.group(1)


def _login(client, settings: Settings) -> None:
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    page = client.get("/login")
    response = client.post(
        "/login",
        data={"csrf": _token(page.text), "admin_id": "editor", "password": PASSWORD},
    )
    assert response.status_code == 302
    assert client.get_cookie(SESSION_COOKIE) is not None


def _logged_in(monkeypatch, tmp_path):
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(tmp_path / "test.db"))
    monkeypatch.setenv("LEXBRIEF_MEDIA_ROOT", str(tmp_path / "media"))
    monkeypatch.setenv("LEXBRIEF_LOGS_ROOT", str(tmp_path / "logs"))
    monkeypatch.setenv("LEXBRIEF_REPORTS_ROOT", str(tmp_path / "reports"))
    monkeypatch.setenv("LEXBRIEF_EXPORTS_ROOT", str(tmp_path / "exports"))
    monkeypatch.setenv("LEXBRIEF_SOCIAL_ROOT", str(tmp_path / "social"))
    monkeypatch.setenv("LEXBRIEF_BACKUPS_ROOT", str(tmp_path / "backups"))
    monkeypatch.setenv("LEXBRIEF_ADMIN_ROOT", str(tmp_path / "admin"))
    monkeypatch.setenv("LEXBRIEF_DEPLOY_MODE", "none")
    settings = Settings.from_env()
    client = _client(settings)
    _login(client, settings)
    return settings, client


def _counts(settings: Settings, tables: list[str]) -> dict[str, int]:
    connection = sqlite3.connect(settings.database_file)
    try:
        return {
            table: connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            for table in tables
        }
    finally:
        connection.close()


class Auditor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.label_for = set()
        self.controls = []
        self.stack = []
        self.positive_tabindex = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "label" and values.get("for"):
            self.label_for.add(values["for"])
        if tag in {"input", "select", "textarea"} and values.get("type") not in {
            "hidden",
            "submit",
            "button",
        }:
            self.controls.append(
                (tag, values.get("id", ""), values.get("aria-label", ""), "label" in self.stack)
            )
        if "tabindex" in values and int(values["tabindex"]) > 0:
            self.positive_tabindex.append(tag)
        if tag not in {"input", "br", "img", "hr", "meta", "link"}:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index] == tag:
                del self.stack[index:]
                break


def _audit_page(html: str) -> None:
    assert "style=" not in html
    assert "<script>" not in html
    auditor = Auditor()
    auditor.feed(html)
    assert auditor.positive_tabindex == []
    unlabeled = [
        control
        for control in auditor.controls
        if not control[2]
        and not (control[1] and control[1] in auditor.label_for)
        and not control[3]
    ]
    assert unlabeled == []


def _item(conn, item_id, *, fmt="", campaign_id="", kind="video_script"):
    envelope = {
        "format": fmt,
        "payload": {},
        "generated_from": {"campaign_id": campaign_id} if campaign_id else {},
    }
    conn.execute(
        "INSERT INTO content_items (item_id, kind, state, current_version, title, created_at,"
        " updated_at) VALUES (?, ?, 'approved', 1, ?, ?, ?)",
        (item_id, kind, item_id, NOW, NOW),
    )
    conn.execute(
        "INSERT INTO content_versions (item_id, version, state, what_happened, prompt_version,"
        " created_at) VALUES (?, 1, 'approved', ?, ?, ?)",
        (item_id, json.dumps(envelope), f"formats-v1:{fmt}" if fmt else "", NOW),
    )
    conn.commit()


def _obs(conn, *, day, metric, value, platform, item_id="", source="api"):
    return analytics_store.record(
        conn, day=day, metric=metric, value=value, source=source, platform=platform, item_id=item_id
    )


def _seed_format_rows(settings: Settings) -> None:
    connection = connect(settings.database_file)
    try:
        _item(connection, "itm_s1", fmt="youtube_shorts")
        _item(connection, "itm_s2", fmt="youtube_shorts")
        _item(connection, "itm_d1", fmt="youtube_documentary")
        _item(connection, "itm_d2", fmt="youtube_documentary")
        for day in ("2026-12-01", "2026-12-02", "2026-12-03"):
            for item_id in ("itm_s1", "itm_s2"):
                _obs(
                    connection,
                    day=day,
                    metric="views",
                    value=25,
                    platform="youtube",
                    item_id=item_id,
                )
            for item_id in ("itm_d1", "itm_d2"):
                _obs(
                    connection,
                    day=day,
                    metric="views",
                    value=12.5,
                    platform="youtube",
                    item_id=item_id,
                )
    finally:
        connection.close()


# -- pages ---------------------------------------------------------------------


def test_phase7_pages_require_login_render_empty_states_and_write_nothing(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    anon = _client(settings)
    for path in ("/studio/goals", "/studio/performance"):
        assert anon.get(path).status_code in (302, 401)

    before = _counts(
        settings, ["goals", "goal_measurements", "experiments", "audit_logs"]
    )
    goals_page = client.get("/studio/goals")
    assert goals_page.status_code == 200
    text = goals_page.text
    assert "Goals &amp; KPI" in text
    assert "No goals match this filter" in text
    assert "Create a goal" in text
    assert "Create experiment" in text
    assert "No experiments recorded yet" in text
    assert "Nothing is seeded automatically" in text
    _audit_page(text)

    perf_page = client.get("/studio/performance")
    assert perf_page.status_code == 200
    text = perf_page.text
    assert "Analytics &amp; Performance" in text
    assert "No metric selected" in text
    assert "Compare stored performance" in text
    _audit_page(text)

    assert 'href="/studio/goals"' in goals_page.text
    assert 'href="/studio/performance"' in goals_page.text
    after = _counts(
        settings, ["goals", "goal_measurements", "experiments", "audit_logs"]
    )
    assert after == before


def test_phase7_ui_goal_forms_pages_history_and_missing_values(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    csrf = _token(client.get("/studio/goals").text)

    missing_source = client.post(
        "/studio/goals/create",
        data={
            "csrf": csrf,
            "title": "Newsletter growth",
            "goal_type": "outcome",
            "scope": "newsletter",
            "owner": "owner",
            "metric": "newsletter_subscribers",
            "unit": "subscribers",
            "measurement_source": "",
        },
    )
    assert missing_source.status_code == 302
    assert "level=error" in missing_source.headers["Location"]
    assert _counts(settings, ["goals"])["goals"] == 0

    created = client.post(
        "/studio/goals/create",
        data={
            "csrf": csrf,
            "title": "Newsletter growth",
            "description": "Grow the weekly newsletter readership",
            "goal_type": "outcome",
            "scope": "newsletter",
            "owner": "owner",
            "metric": "newsletter_subscribers",
            "unit": "subscribers",
            "baseline_value": "",
            "target_value": "",
            "deadline": "",
            "measurement_source": "Newsletter provider export, first Monday of the month",
        },
    )
    assert created.status_code == 302
    assert "level=ok" in created.headers["Location"]
    goal_id = re.search(r"goal=([a-z0-9_]+)", created.headers["Location"]).group(1)

    connection = connect(settings.database_file)
    try:
        row = connection.execute(
            "SELECT title, goal_type, current_value, target_value, baseline_value, status,"
            " measurement_source FROM goals WHERE goal_id = ?",
            (goal_id,),
        ).fetchone()
    finally:
        connection.close()
    assert row["title"] == "Newsletter growth"
    assert row["goal_type"] == "outcome"
    assert row["current_value"] is None
    assert row["target_value"] is None
    assert row["baseline_value"] is None
    assert row["status"] == "unset"
    assert "Newsletter provider export" in row["measurement_source"]

    page = client.get(f"/studio/goals?goal={goal_id}")
    assert page.status_code == 200
    text = page.text
    assert "Newsletter growth" in text
    assert "not measured — missing, not zero" in text
    assert "No measurements recorded yet" in text
    assert "Update history" in text
    assert "Newsletter provider export" in text
    _audit_page(text)

    blank_value = client.post(
        f"/studio/goals/{goal_id}/measurements",
        data={"csrf": csrf, "value": "", "method": "manual"},
    )
    assert blank_value.status_code == 302
    assert "level=error" in blank_value.headers["Location"]
    counts = _counts(settings, ["goal_measurements"])
    assert counts["goal_measurements"] == 0

    recorded = client.post(
        f"/studio/goals/{goal_id}/measurements",
        data={
            "csrf": csrf,
            "value": "25",
            "method": "manual",
            "period_start": "2026-12-01",
            "period_end": "2026-12-15",
            "formula": "as shown in the provider export",
            "source_ref": "export-2026-12",
            "notes": "first count",
        },
    )
    assert recorded.status_code == 302
    assert "level=ok" in recorded.headers["Location"]
    connection = connect(settings.database_file)
    try:
        row = connection.execute(
            "SELECT current_value, status, source_status FROM goals WHERE goal_id = ?", (goal_id,)
        ).fetchone()
    finally:
        connection.close()
    assert row["current_value"] == 25.0
    assert row["source_status"] == "manual"

    page = client.get(f"/studio/goals?goal={goal_id}")
    assert "as shown in the provider export" in page.text
    assert "export-2026-12" in page.text
    assert "25" in page.text

    updated = client.post(
        f"/studio/goals/{goal_id}/update",
        data={
            "csrf": csrf,
            "is_demo_present": "1",
            "title": "Newsletter growth 2027",
            "description": "Grow the weekly newsletter readership",
            "goal_type": "outcome",
            "scope": "newsletter",
            "owner": "owner",
            "metric": "newsletter_subscribers",
            "unit": "subscribers",
            "baseline_value": "",
            "target_value": "500",
            "deadline": "",
            "measurement_source": "Newsletter provider export, first Monday of the month",
        },
    )
    assert updated.status_code == 302
    assert "level=ok" in updated.headers["Location"]
    connection = connect(settings.database_file)
    try:
        row = connection.execute(
            "SELECT title, target_value, detail_json FROM goals WHERE goal_id = ?", (goal_id,)
        ).fetchone()
    finally:
        connection.close()
    assert row["title"] == "Newsletter growth 2027"
    assert row["target_value"] == 500.0
    history = json.loads(row["detail_json"])["history"]
    assert any(entry.get("action") == "updated" for entry in history)

    unchanged = client.post(
        f"/studio/goals/{goal_id}/update",
        data={
            "csrf": csrf,
            "is_demo_present": "1",
            "title": "Newsletter growth 2027",
            "description": "Grow the weekly newsletter readership",
            "goal_type": "outcome",
            "scope": "newsletter",
            "owner": "owner",
            "metric": "newsletter_subscribers",
            "unit": "subscribers",
            "baseline_value": "",
            "target_value": "500",
            "deadline": "",
            "measurement_source": "Newsletter provider export, first Monday of the month",
        },
    )
    assert unchanged.status_code == 302
    assert "level=error" in unchanged.headers["Location"]

    missing = client.post(
        f"/studio/goals/{goal_id}/measurements/from-analytics",
        data={"csrf": csrf, "metric": "views", "platform": "youtube"},
    )
    assert missing.status_code == 302
    assert "level=warn" in missing.headers["Location"]
    assert _counts(settings, ["goal_measurements"])["goal_measurements"] == 1
    connection = connect(settings.database_file)
    try:
        row = connection.execute(
            "SELECT current_value FROM goals WHERE goal_id = ?", (goal_id,)
        ).fetchone()
    finally:
        connection.close()
    assert row["current_value"] == 25.0

    connection = connect(settings.database_file)
    try:
        _item(connection, "itm_goal_views", fmt="youtube_documentary")
        for day in ("2026-12-01", "2026-12-02"):
            _obs(
                connection,
                day=day,
                metric="views",
                value=20,
                platform="youtube",
                item_id="itm_goal_views",
            )
    finally:
        connection.close()
    derived = client.post(
        f"/studio/goals/{goal_id}/measurements/from-analytics",
        data={
            "csrf": csrf,
            "metric": "views",
            "platform": "youtube",
            "day_from": "2026-12-01",
            "day_to": "2026-12-02",
        },
    )
    assert derived.status_code == 302
    assert "level=ok" in derived.headers["Location"]
    assert _counts(settings, ["goal_measurements"])["goal_measurements"] == 2
    connection = connect(settings.database_file)
    try:
        row = connection.execute(
            "SELECT current_value FROM goals WHERE goal_id = ?", (goal_id,)
        ).fetchone()
        latest = connection.execute(
            "SELECT method, formula, source_ref, period_start, period_end FROM goal_measurements"
            " ORDER BY created_at DESC, rowid DESC LIMIT 1"
        ).fetchone()
    finally:
        connection.close()
    assert row["current_value"] == 40.0
    assert latest["method"] == "api"
    assert "sum of 2 stored views observation" in latest["formula"]
    assert latest["source_ref"] == "analytics_observations:views:youtube"
    assert latest["period_start"] == "2026-12-01"
    assert latest["period_end"] == "2026-12-02"

    deleted = client.post(f"/studio/goals/{goal_id}/delete", data={"csrf": csrf})
    assert deleted.status_code == 302
    assert "level=ok" in deleted.headers["Location"]
    assert _counts(settings, ["goals", "goal_measurements"]) == {
        "goals": 0,
        "goal_measurements": 0,
    }


def test_phase7_ui_experiment_forms(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    csrf = _token(client.get("/studio/goals").text)

    invalid = client.post(
        "/studio/experiments/create",
        data={"csrf": csrf, "name": "Bad format", "format": "tiktok_ads", "minimum_n": "5"},
    )
    assert invalid.status_code == 302
    assert "level=error" in invalid.headers["Location"]
    assert _counts(settings, ["experiments"])["experiments"] == 0

    created = client.post(
        "/studio/experiments/create",
        data={
            "csrf": csrf,
            "name": "Shorts hook versus documentary opening",
            "hypothesis": "A question hook in the first line lifts average view duration",
            "status": "planned",
            "pillar_slug": "ai-technology",
            "format": "youtube_shorts",
            "platform": "youtube",
            "metric": "average_view_duration_seconds",
            "minimum_n": "6",
            "variant_a": "question hook",
            "variant_b": "documentary opening",
        },
    )
    assert created.status_code == 302
    assert "level=ok" in created.headers["Location"]

    connection = connect(settings.database_file)
    try:
        row = connection.execute(
            "SELECT experiment_id, status, minimum_n, format, platform, metric FROM experiments"
        ).fetchone()
    finally:
        connection.close()
    experiment_id = row["experiment_id"]
    assert row["status"] == "planned"
    assert row["minimum_n"] == 6
    assert row["format"] == "youtube_shorts"

    page = client.get("/studio/goals")
    assert "Shorts hook versus documentary opening" in page.text
    assert "Planned" in page.text
    assert "A question hook in the first line" in page.text
    _audit_page(page.text)

    running = client.post(
        f"/studio/experiments/{experiment_id}/update",
        data={
            "csrf": csrf,
            "status": "running",
            "outcome": "in progress",
            "conclusion": "",
        },
    )
    assert running.status_code == 302
    assert "level=ok" in running.headers["Location"]
    connection = connect(settings.database_file)
    try:
        row = connection.execute(
            "SELECT status, started_at, outcome FROM experiments WHERE experiment_id = ?",
            (experiment_id,),
        ).fetchone()
    finally:
        connection.close()
    assert row["status"] == "running"
    assert row["started_at"] != ""
    assert row["outcome"] == "in progress"

    unchanged = client.post(
        f"/studio/experiments/{experiment_id}/update",
        data={
            "csrf": csrf,
            "status": "running",
            "outcome": "in progress",
            "conclusion": "",
        },
    )
    assert unchanged.status_code == 302
    assert "level=error" in unchanged.headers["Location"]

    deleted = client.post(
        f"/studio/experiments/{experiment_id}/delete", data={"csrf": csrf}
    )
    assert deleted.status_code == 302
    assert "level=ok" in deleted.headers["Location"]
    assert _counts(settings, ["experiments"])["experiments"] == 0


def test_phase7_ui_performance_gate_comparison_and_read_only(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    _seed_format_rows(settings)

    before = _counts(settings, ["analytics_observations", "audit_logs", "goals", "experiments"])
    passed = client.get("/studio/performance?metric=views&dimension=format&minimum_n=5")
    assert passed.status_code == 200
    text = passed.text
    assert "views by Content format" in text
    assert "passed the gate: 2" in text
    assert "YouTube Shorts script" in text
    assert "YouTube documentary script" in text
    assert "YouTube Shorts script leads on views" in text
    assert "sum of 150.0" in text
    assert "-50.0%" in text
    assert "No group was withheld." in text
    _audit_page(text)

    gated = client.get("/studio/performance?metric=views&dimension=format&minimum_n=10")
    assert gated.status_code == 200
    text = gated.text
    assert "passed the gate: 0" in text
    assert "needs 10 before it recommends anything" in text
    assert "No group passed the gate" in text
    assert "No recommendation is made from this data." in text
    assert "0 group(s) passed the gate" in text

    bad_metric = client.get("/studio/performance?metric=not_a_metric")
    assert bad_metric.status_code == 200
    assert 'role="alert"' in bad_metric.text
    assert "not_a_metric" in bad_metric.text
    assert "No metric selected" in bad_metric.text

    bad_dimension = client.get("/studio/performance?metric=views&dimension=topic")
    assert bad_dimension.status_code == 200
    assert 'role="alert"' in bad_dimension.text
    assert "dimension must be one of" in bad_dimension.text

    bad_minimum = client.get("/studio/performance?metric=views&minimum_n=lots")
    assert bad_minimum.status_code == 200
    assert "minimum_n must be a whole number" in bad_minimum.text

    after = _counts(settings, ["analytics_observations", "audit_logs", "goals", "experiments"])
    assert after == before


def test_phase7_legacy_analytics_and_newsroom_still_render(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    legacy = client.get("/studio/analytics")
    assert legacy.status_code == 200
    newsroom = client.get("/studio/newsroom")
    assert newsroom.status_code == 200
    assert "No goals configured" in newsroom.text


# -- JSON API ------------------------------------------------------------------


def test_phase7_api_auth_csrf_validation_and_flow(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    csrf = _token(client.get("/studio/newsroom").text)
    headers = {"X-CSRF-Token": csrf}

    anon = _client(settings)
    assert anon.get("/studio/api/goals").status_code in (302, 401)
    no_csrf = client.post("/studio/api/goals", json={"title": "x"})
    assert no_csrf.status_code == 400

    listed = client.get("/studio/api/goals")
    assert listed.status_code == 200
    body = listed.get_json()
    assert body["ok"] is True and body["error"] is None
    assert body["data"]["goals"] == []
    assert body["data"]["count"] == 0
    assert body["data"]["summary"]["total"] == 0

    omitted = client.post("/studio/api/goals", json={"title": "No source"}, headers=headers)
    assert omitted.status_code == 422
    assert omitted.get_json()["ok"] is False
    blank_source = client.post(
        "/studio/api/goals",
        json={"title": "No source", "metric": "views", "measurement_source": ""},
        headers=headers,
    )
    assert blank_source.status_code == 422
    extra = client.post(
        "/studio/api/goals",
        json={
            "title": "Extra",
            "metric": "views",
            "measurement_source": "manual log",
            "extra_field": 1,
        },
        headers=headers,
    )
    assert extra.status_code == 422

    created = client.post(
        "/studio/api/goals",
        json={
            "title": "API newsletter goal",
            "goal_type": "outcome",
            "scope": "newsletter",
            "metric": "newsletter_subscribers",
            "unit": "subscribers",
            "measurement_source": "newsletter provider export",
        },
        headers=headers,
    )
    assert created.status_code == 201
    payload = created.get_json()
    assert payload["ok"] is True
    goal = payload["data"]["goal"]
    goal_id = goal["goal_id"]
    assert goal["current_value"] is None
    assert goal["target_value"] is None
    assert goal["status"] == "unset"
    assert goal["is_demo"] is False

    fetched = client.get(f"/studio/api/goals/{goal_id}")
    assert fetched.status_code == 200
    assert fetched.get_json()["data"]["goal"]["goal_id"] == goal_id
    missing_goal = client.get("/studio/api/goals/goal_missing")
    assert missing_goal.status_code == 404
    assert missing_goal.get_json()["error"]["code"] == "not_found"

    empty_update = client.post(f"/studio/api/goals/{goal_id}/update", json={}, headers=headers)
    assert empty_update.status_code == 422
    changed = client.post(
        f"/studio/api/goals/{goal_id}/update",
        json={"target_value": 100},
        headers=headers,
    )
    assert changed.status_code == 200
    assert changed.get_json()["data"]["goal"]["target_value"] == 100.0
    same = client.post(
        f"/studio/api/goals/{goal_id}/update",
        json={"target_value": 100},
        headers=headers,
    )
    assert same.status_code == 422

    no_value = client.post(
        f"/studio/api/goals/{goal_id}/measurements", json={}, headers=headers
    )
    assert no_value.status_code == 422
    measured = client.post(
        f"/studio/api/goals/{goal_id}/measurements",
        json={
            "value": 0,
            "method": "manual",
            "period_start": "2026-12-01",
            "period_end": "2026-12-15",
            "formula": "counted by hand",
            "source_ref": "sheet-1",
            "retrieved_at": "2026-12-15T10:00:00+00:00",
        },
        headers=headers,
    )
    assert measured.status_code == 201
    result = measured.get_json()["data"]
    assert result["measurement"]["value"] == 0.0
    assert result["goal"]["current_value"] == 0.0
    assert result["goal"]["status"] != "unset"

    duplicate = client.post(
        f"/studio/api/goals/{goal_id}/measurements",
        json={
            "value": 0,
            "method": "manual",
            "period_start": "2026-12-01",
            "period_end": "2026-12-15",
            "formula": "counted by hand",
            "source_ref": "sheet-1",
            "retrieved_at": "2026-12-15T10:00:00+00:00",
        },
        headers=headers,
    )
    assert duplicate.status_code == 409
    assert duplicate.get_json()["error"]["code"] == "conflict"

    listed_measurements = client.get(f"/studio/api/goals/{goal_id}/measurements")
    assert listed_measurements.status_code == 200
    assert listed_measurements.get_json()["data"]["count"] == 1

    from_missing = client.post(
        f"/studio/api/goals/{goal_id}/measurements/from-analytics",
        json={"metric": "views", "platform": "youtube"},
        headers=headers,
    )
    assert from_missing.status_code == 200
    missing_payload = from_missing.get_json()["data"]
    assert missing_payload["recorded"] is False
    assert missing_payload["missing"] is True
    assert listed_measurements.get_json()["data"]["count"] == 1

    _seed_format_rows(settings)
    from_rows = client.post(
        f"/studio/api/goals/{goal_id}/measurements/from-analytics",
        json={"metric": "views", "platform": "youtube"},
        headers=headers,
    )
    assert from_rows.status_code == 201
    derived = from_rows.get_json()["data"]
    assert derived["recorded"] is True
    assert derived["aggregation"] == "sum"
    assert derived["n"] == 12
    assert derived["measurement"]["value"] == 225.0

    bad_experiment = client.post(
        "/studio/api/experiments",
        json={"name": "Bad", "format": "tiktok_ads"},
        headers=headers,
    )
    assert bad_experiment.status_code == 422
    experiment = client.post(
        "/studio/api/experiments",
        json={
            "name": "Shorts hook experiment",
            "hypothesis": "A question hook lifts watch time",
            "format": "youtube_shorts",
            "platform": "youtube",
            "metric": "views",
            "minimum_n": 5,
            "variant_a": "question hook",
            "variant_b": "statement hook",
        },
        headers=headers,
    )
    assert experiment.status_code == 201
    exp = experiment.get_json()["data"]["experiment"]
    experiment_id = exp["experiment_id"]
    assert exp["status"] == "planned"
    assert exp["minimum_n"] == 5

    experiments_listed = client.get("/studio/api/experiments")
    assert experiments_listed.get_json()["data"]["count"] == 1
    assert client.get(f"/studio/api/experiments/{experiment_id}").status_code == 200
    exp_update = client.post(
        f"/studio/api/experiments/{experiment_id}/update",
        json={"status": "running"},
        headers=headers,
    )
    assert exp_update.status_code == 200
    assert exp_update.get_json()["data"]["experiment"]["status"] == "running"
    assert exp_update.get_json()["data"]["experiment"]["started_at"] != ""
    assert (
        client.post(
            f"/studio/api/experiments/{experiment_id}/update", json={}, headers=headers
        ).status_code
        == 422
    )

    compared = client.get(
        "/studio/api/performance/compare?metric=views&dimension=format&minimum_n=5"
    )
    assert compared.status_code == 200
    comparison = compared.get_json()["data"]
    assert [entry["label"] for entry in comparison["entries"]] == [
        "YouTube Shorts script",
        "YouTube documentary script",
    ]
    assert comparison["withheld"] == []
    assert len(comparison["recommendations"]) == 1
    assert "YouTube Shorts script leads on views" in comparison["recommendations"][0]["text"]

    withheld = client.get("/studio/api/performance/compare?metric=views&minimum_n=10")
    assert withheld.status_code == 200
    gated = withheld.get_json()["data"]
    assert gated["entries"] == []
    assert len(gated["withheld"]) == 2
    assert gated["recommendations"] == []

    assert client.get("/studio/api/performance/compare?metric=not_a_metric").status_code == 422
    assert client.get("/studio/api/performance/compare?metric=views&minimum_n=0").status_code == 422
    assert (
        client.get("/studio/api/performance/compare?metric=views&dimension=topic").status_code
        == 422
    )
    assert client.get("/studio/api/performance/overview").status_code == 200
    overview_none = client.get("/studio/api/performance/overview").get_json()["data"]
    assert overview_none["comparison"] is None
    overview = client.get("/studio/api/performance/overview?metric=views").get_json()["data"]
    assert overview["comparison"]["metric"] == "views"
    assert [exp["experiment_id"] for exp in overview["experiments"]] == [experiment_id]

    deleted_exp = client.post(
        f"/studio/api/experiments/{experiment_id}/delete", json={}, headers=headers
    )
    assert deleted_exp.status_code == 200
    assert client.get(f"/studio/api/experiments/{experiment_id}").status_code == 404
    deleted_goal = client.post(f"/studio/api/goals/{goal_id}/delete", json={}, headers=headers)
    assert deleted_goal.status_code == 200
    assert client.get(f"/studio/api/goals/{goal_id}").status_code == 404
