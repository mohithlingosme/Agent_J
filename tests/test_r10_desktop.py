"""R10: native desktop control centre — controller layer, PySide6 widgets, actions, FR-008.

Every test runs on a temporary data root and temporary database; the live database
is never opened. Widgets run under the Qt ``offscreen`` platform plugin.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone

import pytest

# Must be set before PySide6 is imported so no Windows desktop session is needed.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from lexbrief import watchlists
from lexbrief.config import Settings
from lexbrief.desktop import app as desktop_app
from lexbrief.desktop.controllers import (
    ACTION_SPECS,
    CONTROL_ROOM_SECTIONS,
    DESTINATIONS,
    DesktopController,
    apply_view,
    filter_items,
    loading_view,
)
from lexbrief.jobs import JobStore
from lexbrief.storage.repo import connect
from lexbrief.studio import audit, newsroom, publishing, schedules

NOW_DT = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
NOW = "2026-12-18T12:00:00+00:00"

EXPECTED_TITLES = [
    "Autopilot Control Room",
    "Brand Studio",
    "News and Trend Intelligence",
    "Legal Intelligence",
    "Research and Evidence",
    "Expert Knowledge / RAG",
    "Editorial Studio",
    "Website Management",
    "SEO and Search Console",
    "LinkedIn Studio",
    "Instagram Studio",
    "Facebook Studio",
    "YouTube and Video Studio",
    "X and Threads Studio",
    "Publishing Calendar and Queue",
    "Analytics and ML Studio",
    "API, Cost, Security and System Health",
]


@pytest.fixture()
def env(monkeypatch, tmp_path):
    data_root = tmp_path / "data"
    data_root.mkdir()
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(data_root))
    monkeypatch.setenv("LEXBRIEF_RAW_ROOT", str(data_root / "raw"))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(data_root / "lexbrief.db"))
    monkeypatch.setenv("LEXBRIEF_LOGS_ROOT", str(data_root / "logs"))
    monkeypatch.setenv("LEXBRIEF_REPORTS_ROOT", str(data_root / "reports"))
    monkeypatch.setenv("LEXBRIEF_EXPORTS_ROOT", str(data_root / "exports"))
    monkeypatch.setenv("LEXBRIEF_SOCIAL_ROOT", str(data_root / "social"))
    monkeypatch.setenv("LEXBRIEF_MEDIA_ROOT", str(data_root / "media"))
    monkeypatch.setenv("LEXBRIEF_ADMIN_ROOT", str(data_root / "admin"))
    monkeypatch.setenv("LEXBRIEF_BACKUPS_ROOT", str(data_root / "backups"))
    monkeypatch.setenv("LEXBRIEF_DEPLOY_MODE", "none")
    monkeypatch.delenv("LEXBRIEF_OFFSITE_ROOT", raising=False)
    settings = Settings.from_env()
    connection = connect(settings.database_file)
    try:
        yield settings, connection
    finally:
        connection.close()


@pytest.fixture()
def controller(env):
    settings, connection = env
    return DesktopController(connection, settings, clock=lambda: NOW_DT)


@pytest.fixture(scope="session")
def qapp():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


# -- seeding helpers -----------------------------------------------------------


def _seed_jobs(connection):
    store = JobStore(connection)
    store.create("render", "Failed render job", job_id="job_failed", now=NOW)
    store.start("job_failed", worker="w1", now=NOW, lease_seconds=60)
    store.finish("job_failed", "error", error="ffmpeg exited 1", now=NOW)
    store.create("render", "Queued render job", job_id="job_queued", now=NOW)
    store.create("render", "Stale render job", job_id="job_stale", now="2026-12-18T09:00:00+00:00")
    store.start(
        "job_stale",
        worker="w1",
        now="2026-12-18T09:00:00+00:00",
        lease_seconds=60,
    )
    return store


def _seed_blocked_run(connection):
    created = newsroom.create_run(connection, actor="owner", trigger="manual", input={"topic": "x"})
    run_id = created["run"]["run_id"]
    connection.execute(
        "UPDATE workflow_runs SET status = 'blocked', error = 'stage blocked' WHERE run_id = ?",
        (run_id,),
    )
    connection.execute(
        "UPDATE workflow_stages SET status = 'blocked', error = 'source blocked'"
        " WHERE run_id = ? AND sequence = 1",
        (run_id,),
    )
    return run_id


def _seed_partial_report(settings):
    folder = settings.reports_root / "journalist"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "latest.json").write_text(
        json.dumps(
            {
                "status": "partial",
                "run_id": "run_partial",
                "errors": ["scrape failed"],
                "finished_at": NOW,
            }
        ),
        encoding="utf-8",
    )


def _seed_alert(connection, alert_id="alrt_r10", title="Supreme Court judgment on X"):
    connection.execute(
        """
        INSERT INTO legal_alerts(
            alert_id, watchlist_id, instrument_id, event_id, priority, kind,
            update_of, title, summary, status, dedupe_key, created_at, updated_at
        ) VALUES (?, 'wl_r10', 'ins_r10', 'ev_r10', 'High', 'new', '', ?, 'summary',
                  'new', ?, ?, ?)
        """,
        (alert_id, title, f"dk_{alert_id}", NOW, NOW),
    )
    return alert_id


def _seed_publication(connection, publication_id="pub_r10", state="scheduled", title="Scheduled post"):
    connection.execute(
        "INSERT OR IGNORE INTO campaigns (campaign_id, title, pillar_slug, state, created_at, updated_at)"
        " VALUES ('cmp_r10', 'R10 campaign', 'law', 'DISCOVERED', ?, ?)",
        (NOW, NOW),
    )
    connection.execute(
        "INSERT INTO publication_records (publication_id, campaign_id, platform, title, schedule_at,"
        " state, idempotency_key, created_at, updated_at)"
        " VALUES (?, 'cmp_r10', 'linkedin', ?, '2026-12-20T05:00:00+00:00', ?, ?, ?, ?)",
        (publication_id, title, state, f"idem_{publication_id}", NOW, NOW),
    )
    return publication_id


def _seed_schedule(connection, settings):
    created = schedules.create_schedule(
        connection,
        task="discovery",
        at_local="06:00",
        tz="Asia/Kolkata",
        name="morning discovery",
        settings=settings,
        now="2026-12-18T03:00:00+00:00",
    )
    return created["schedule"]["schedule_id"]


def _section(view, section_id):
    return next(section for section in view["sections"] if section["id"] == section_id)


def _audit_actions(connection):
    return [row["action"] for row in audit.recent(connection, limit=200)]


# -- destination contract ------------------------------------------------------


def test_seventeen_destinations_exact_titles_and_order(controller):
    assert [d["title"] for d in DESTINATIONS] == EXPECTED_TITLES
    assert [d["order"] for d in DESTINATIONS] == list(range(1, 18))
    assert len({d["id"] for d in DESTINATIONS}) == 17
    assert [d["id"] for d in controller.destinations()] == [d["id"] for d in DESTINATIONS]


def test_every_destination_builds_on_empty_install(controller):
    for destination in DESTINATIONS:
        view = controller.destination(destination["id"])
        assert view["id"] == destination["id"]
        assert view["state"] in ("ok", "empty", "warning")
        assert view["state_label"] == {"ok": "OK", "empty": "Empty", "warning": "Warning"}[view["state"]]
        assert view["sections"], destination["id"]
        for section in view["sections"]:
            assert section["state"] != "error", (destination["id"], section["id"], section["error"])
    with pytest.raises(KeyError):
        controller.destination("no-such-workspace")


def test_control_room_has_all_fourteen_sections(controller):
    view = controller.destination("autopilot")
    expected_ids = [sid for sid, _title in CONTROL_ROOM_SECTIONS]
    assert [section["id"] for section in view["sections"]] == expected_ids
    assert expected_ids == [
        "global",
        "channels",
        "scheduled",
        "tasks",
        "legal_alerts",
        "drafts",
        "calendar",
        "publications",
        "sources",
        "api_spend",
        "hosting_spend",
        "providers_connectors",
        "incidents_notifications",
        "health",
    ]
    titles = [section["title"] for section in view["sections"]]
    assert "Today's and next scheduled jobs" in titles
    assert "Running, blocked, failed, partial and stale tasks" in titles
    assert "Source health and data freshness" in titles
    assert "API spend, warning and hard-stop state" in titles
    assert "Hosting spend" in titles
    assert "Provider and connector health" in titles
    assert "Incidents and notifications" in titles


def test_control_room_global_and_channel_cards(controller, env):
    _settings, connection = env
    view = controller.destination("autopilot")
    global_section = _section(view, "global")
    assert global_section["items"]
    assert global_section["actions"] or global_section["items"][0]["actions"]
    channels = _section(view, "channels")
    platforms = {item["platform"] for item in channels["items"]}
    for name in ("youtube", "linkedin", "instagram", "facebook", "x", "threads", "website"):
        assert name in platforms
    linkedin = next(item for item in channels["items"] if item["platform"] == "linkedin")
    assert linkedin["actions"][0]["id"] == "channel.pause"


# -- FR-008: failed, blocked, partial, stale visible ---------------------------


def test_fr008_failed_blocked_partial_stale_tasks_are_visible(env, controller):
    settings, connection = env
    _seed_jobs(connection)
    run_id = _seed_blocked_run(connection)
    _seed_partial_report(settings)
    view = controller.destination("autopilot")
    tasks = _section(view, "tasks")
    kinds = {item["kind"] for item in tasks["items"]}
    assert {"failed", "blocked", "partial", "stale"} <= kinds
    titles = {item["title"] for item in tasks["items"]}
    assert "Failed render job" in titles
    assert "Queued render job" in titles
    assert f"Newsroom run {run_id}" in titles
    assert "Journalist run run_partial" in titles
    assert "Stale render job" in titles
    # failed job is not open -> no cancel action; queued job is open -> cancel action
    failed = next(item for item in tasks["items"] if item["id"] == "job:job_failed")
    queued = next(item for item in tasks["items"] if item["id"] == "job:job_queued")
    stale = next(item for item in tasks["items"] if item["id"] == "job:job_stale")
    assert failed["actions"] == []
    assert [a["id"] for a in queued["actions"]] == ["job.cancel"]
    assert [a["id"] for a in stale["actions"]] == ["job.cancel"]
    assert "ffmpeg exited 1" in failed["error"]
    assert tasks["state"] == "warning"
    # failed rows sort before running/queued rows
    order = [item["kind"] for item in tasks["items"]]
    assert order.index("failed") < order.index("queued")


# -- actions: every visible control invokes a real, tested action ----------------


def test_all_defined_actions_are_reachable_from_control_room(env, controller):
    settings, connection = env
    _seed_jobs(connection)
    _seed_alert(connection)
    _seed_publication(connection)
    _seed_schedule(connection, settings)
    view = controller.destination("autopilot")
    seen = set()
    for section in view["sections"]:
        for action in section["actions"]:
            seen.add(action["id"])
        for item in section["items"]:
            for action in item["actions"]:
                seen.add(action["id"])
    # pause master and one channel so the resume controls appear as well
    assert controller.perform_action("emergency.pause")["ok"] is True
    assert controller.perform_action("channel.pause", {"platform": "linkedin"})["ok"] is True
    paused_view = controller.destination("autopilot")
    for section in paused_view["sections"]:
        for action in section["actions"]:
            seen.add(action["id"])
        for item in section["items"]:
            for action in item["actions"]:
                seen.add(action["id"])
    assert seen == set(ACTION_SPECS)
    for action_id, spec in ACTION_SPECS.items():
        assert spec["label"]
        if spec["destructive"]:
            assert spec["requires_confirm"] is True


def test_action_emergency_pause_and_resume(env, controller):
    _settings, connection = env
    paused = controller.perform_action("emergency.pause", reason="drill")
    assert paused["ok"] is True
    assert paused["audit_action"] == "desktop.emergency.pause"
    state = publishing.controls_state(connection)
    assert state["paused"] is True
    assert state["actor"] == "owner"
    resumed = controller.perform_action("emergency.resume")
    assert resumed["ok"] is True
    assert publishing.controls_state(connection)["paused"] is False
    actions = _audit_actions(connection)
    assert "desktop.emergency.pause" in actions
    assert "desktop.emergency.resume" in actions
    assert audit.verify_chain(connection)["ok"] is True
    view = controller.destination("autopilot")
    global_section = _section(view, "global")
    assert any(a["id"] == "emergency.pause" for a in global_section["actions"])


def test_action_channel_pause_and_resume(controller, env):
    _settings, connection = env
    result = controller.perform_action("channel.pause", {"platform": "linkedin"})
    assert result["ok"] is True
    platforms = publishing.controls_state(connection)["platforms"]
    assert platforms["linkedin"]["paused"] is True
    back = controller.perform_action("channel.resume", {"platform": "linkedin"})
    assert back["ok"] is True
    assert publishing.controls_state(connection)["platforms"]["linkedin"]["paused"] is False
    bad = controller.perform_action("channel.pause", {"platform": "myspace"})
    assert bad["ok"] is False
    assert bad["error"]
    assert "desktop.channel.pause" in _audit_actions(connection)
    assert "desktop.channel.resume" in _audit_actions(connection)


def test_action_job_cancel(controller, env):
    _settings, connection = env
    store = _seed_jobs(connection)
    result = controller.perform_action("job.cancel", {"job_id": "job_queued"}, reason="operator stop")
    assert result["ok"] is True
    assert store.get("job_queued")["status"] == "cancelled"
    again = controller.perform_action("job.cancel", {"job_id": "job_queued"})
    assert again["ok"] is False
    missing = controller.perform_action("job.cancel", {"job_id": "job_missing"})
    assert missing["ok"] is False
    assert "desktop.job.cancel" in _audit_actions(connection)


def test_action_alert_acknowledge(controller, env):
    _settings, connection = env
    alert_id = _seed_alert(connection)
    result = controller.perform_action("alert.acknowledge", {"alert_id": alert_id})
    assert result["ok"] is True
    alerts = watchlists.list_alerts(connection, status="acknowledged")
    assert any(alert["alert_id"] == alert_id for alert in alerts)
    again = controller.perform_action("alert.acknowledge", {"alert_id": "missing"})
    assert again["ok"] is False
    assert "desktop.alert.acknowledge" in _audit_actions(connection)


def test_action_publication_cancel(controller, env):
    _settings, connection = env
    publication_id = _seed_publication(connection)
    result = controller.perform_action("publication.cancel", {"publication_id": publication_id})
    assert result["ok"] is True
    record = publishing.get_publication(connection, publication_id)
    assert record["state"] == "cancelled"
    assert "desktop.publication.cancel" in _audit_actions(connection)


def test_action_schedule_toggle(controller, env):
    settings, connection = env
    schedule_id = _seed_schedule(connection, settings)
    result = controller.perform_action("schedule.toggle", {"schedule_id": schedule_id, "enabled": False})
    assert result["ok"] is True
    listed = {row["schedule_id"]: row for row in schedules.list_schedules(connection, actor="owner")}
    assert bool(listed[schedule_id]["enabled"]) is False
    back = controller.perform_action("schedule.toggle", {"schedule_id": schedule_id, "enabled": True})
    assert back["ok"] is True
    listed = {row["schedule_id"]: row for row in schedules.list_schedules(connection, actor="owner")}
    assert bool(listed[schedule_id]["enabled"]) is True
    bad = controller.perform_action("schedule.toggle", {"schedule_id": schedule_id})
    assert bad["ok"] is False
    assert "desktop.schedule.toggle" in _audit_actions(connection)


def test_unknown_action_is_refused_and_not_audited(controller, env):
    _settings, connection = env
    result = controller.perform_action("rm.rf", {})
    assert result["ok"] is False
    assert "unknown action" in result["error"]
    assert result["audit_action"] == ""
    assert _audit_actions(connection) == []


def test_reads_do_not_write(controller, env):
    _settings, connection = env
    _seed_jobs(connection)
    before_changes = connection.total_changes
    for destination in DESTINATIONS:
        controller.destination(destination["id"])
    assert connection.total_changes == before_changes


# -- search / filter / sort and states -----------------------------------------


def test_filter_items_search_filter_and_sort():
    items = [
        {"id": "a", "title": "Alpha failed", "state": "failed", "kind": "failed", "detail": []},
        {"id": "b", "title": "Beta queued", "state": "queued", "kind": "queued", "detail": []},
        {"id": "c", "title": "Gamma failed", "state": "failed", "kind": "failed", "detail": []},
    ]
    assert [i["id"] for i in filter_items(items, query="beta")] == ["b"]
    assert [i["id"] for i in filter_items(items, filters={"kind": "failed"})] == ["a", "c"]
    assert [i["id"] for i in filter_items(items, sort_key="title", descending=True)] == ["c", "b", "a"]
    assert [i["id"] for i in filter_items(items, query="failed", sort_key="title")] == ["a", "c"]
    # filter value "all" / "" is not a filter
    assert len(filter_items(items, filters={"kind": "all"})) == 3


def test_apply_view_marks_filtered_empty_and_totals(controller, env):
    _settings, connection = env
    _seed_jobs(connection)
    view = controller.destination("autopilot")
    filtered = apply_view(view, query="no-such-text-anywhere")
    assert all(section["shown"] == 0 for section in filtered["sections"])
    tasks = _section(filtered, "tasks")
    assert tasks["total"] == len(_section(view, "tasks")["items"])
    assert tasks["filtered_empty"] is True
    matched = apply_view(view, query="Queued render job")
    assert [item["id"] for item in _section(matched, "tasks")["items"]] == ["job:job_queued"]
    assert _section(matched, "tasks")["filtered_empty"] is False


def test_workspace_states_loading_empty_warning_ok_and_error(env, monkeypatch):
    settings, connection = env
    controller = DesktopController(connection, settings, clock=lambda: NOW_DT)
    loading = loading_view("autopilot")
    assert loading["state"] == "loading"
    assert loading["state_label"] == "Loading"
    assert "Loading" in loading["status_text"]
    assert controller.destination("brand")["state"] == "empty"
    assert controller.destination("autopilot")["state"] == "warning"  # health alert on fresh install
    assert controller.destination("knowledge")["state"] == "ok"

    # one broken area is isolated: the other sections still load and return real data
    import lexbrief.watchlists as watchlists_module

    def boom(*_args, **_kwargs):
        raise RuntimeError("legal store unavailable")

    monkeypatch.setattr(watchlists_module, "list_alerts", boom)
    view = controller.destination("autopilot")
    missing = _section(view, "legal_alerts")
    assert missing["state"] == "error"
    assert "legal store unavailable" in missing["error"]
    assert _section(view, "global")["state"] != "error"
    assert view["state"] == "warning"
    monkeypatch.undo()

    connection.close()
    broken = DesktopController(connection, settings, clock=lambda: NOW_DT)
    view = broken.destination("autopilot")
    assert view["state"] in ("error", "warning")
    assert view["state_label"] == {"error": "Error", "warning": "Warning"}[view["state"]]
    assert _section(view, "global")["state"] == "error"
    assert "closed database" in _section(view, "global")["error"]
    assert any(section["state"] == "error" for section in view["sections"])


# -- architecture: thin widgets, service layer, no embedded browser ------------


def test_controllers_hold_no_qt_and_widgets_hold_no_sql():
    from pathlib import Path

    import lexbrief.desktop as desktop_pkg

    folder = Path(desktop_pkg.__file__).parent
    controllers_src = (folder / "controllers.py").read_text(encoding="utf-8")
    app_src = (folder / "app.py").read_text(encoding="utf-8")
    for token in ("PySide6", "QtWidgets", "QApplication", "QWebEngine"):
        assert token not in controllers_src, token
    for token in (
        "sqlite3",
        "SELECT ",
        "INSERT ",
        "UPDATE ",
        "DELETE FROM",
        "QtWebEngine",
        "QWebEngineView",
        "ollama",
    ):
        assert token not in app_src, token
    # app.py only imports the controller layer (plus app bootstrap in main)
    for line in app_src.splitlines():
        if line.strip().startswith(("from lexbrief.", "import lexbrief.")):
            assert (
                "lexbrief.desktop.controllers" in line
                or "lexbrief.config" in line
                or "lexbrief.storage.repo" in line
            ), line
    # every defined action has a dispatch branch
    for action_id in ACTION_SPECS:
        assert f'"{action_id}"' in controllers_src, action_id
    requirements = (folder.parent.parent / "requirements.txt").read_text(encoding="utf-8")
    assert "PySide6-Essentials==6.12.1" in requirements


def test_cli_check_payload_lists_seventeen_destinations(qapp, capsys):
    assert desktop_app.main(["--check"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["app"] == desktop_app.APP_TITLE
    assert [d["title"] for d in payload["destinations"]] == EXPECTED_TITLES
    assert payload["pyside_version"]
    assert "qt_platform" in payload


# -- offscreen GUI -------------------------------------------------------------


def _window(controller, *, async_load=False, start="autopilot"):
    window = desktop_app.MainWindow(controller, async_load=async_load, start=start)
    window.show()
    return window


def test_gui_navigation_has_seventeen_titled_destinations(env, controller, qapp):
    window = _window(controller)
    try:
        assert window.nav.count() == 17
        texts = [window.nav.item(i).text() for i in range(window.nav.count())]
        assert texts == [f"{i}. {title}" for i, title in enumerate(EXPECTED_TITLES, start=1)]
        assert window.nav.accessibleName() == "Destinations"
        seen = []
        for row in range(window.nav.count()):
            window.nav.setCurrentRow(row)
            page = window.pages[window.destination_ids()[row]]
            assert window.stack.currentWidget() is page
            assert page.view() is not None
            assert page.view()["state"] != "loading"
            seen.append(page.destination_id)
        assert len(set(seen)) == 17
    finally:
        window.close()


def test_gui_control_room_renders_sections_and_filters(env, controller, qapp):
    from PySide6.QtCore import Qt

    _settings, connection = env
    _seed_jobs(connection)
    window = _window(controller, start="autopilot")
    try:
        page = window.pages["autopilot"]
        assert len(page._section_widgets) == 14
        tasks_table = page._tables["tasks"]
        assert tasks_table.rowCount() >= 3
        # search filters every table and the "no match" label appears when nothing matches
        page.search_edit.setText("Queued render job")
        assert page._tables["tasks"].rowCount() == 1
        page.search_edit.setText("no-such-text-anywhere")
        assert page._tables["tasks"].rowCount() == 0
        assert page.filtered_empty_label.isVisible() is True or not window.isVisible()
        assert page.filtered_empty_label.text()
        page.search_edit.clear()
        assert page._tables["tasks"].rowCount() >= 3
        # kind filter combo populated from view["filters"]
        assert "kind" in page._filter_combos
        combo = page._filter_combos["kind"]
        index = combo.findData("failed")
        assert index >= 0
        combo.setCurrentIndex(index)
        filtered_kinds = {
            page._tables["tasks"].item(row, 0).text() for row in range(page._tables["tasks"].rowCount())
        }
        assert filtered_kinds == {"Failed render job"}
        combo.setCurrentIndex(0)
        # sort combo + order combo work
        assert page.sort_combo.count() >= 2
        page.order_combo.setCurrentIndex(1)
        assert page.view()["descending"] is True
    finally:
        window.close()


def test_gui_destructive_button_confirms_then_audits(env, controller, monkeypatch, qapp):
    from PySide6.QtWidgets import QMessageBox

    _settings, connection = env
    window = _window(controller, start="autopilot")
    try:
        page = window.pages["autopilot"]

        def buttons(section_id, action_id):
            return [
                b
                for b in page._section_widgets[section_id].findChildren(desktop_app.QPushButton)
                if b.property("action_id") == action_id
            ]

        answer = {"value": QMessageBox.StandardButton.No}
        monkeypatch.setattr(
            desktop_app.QMessageBox,
            "question",
            staticmethod(lambda *a, **k: answer["value"]),
        )
        pause_buttons = buttons("global", "emergency.pause")
        assert len(pause_buttons) == 1
        pause_buttons[0].click()
        assert window.last_action_result is None
        assert publishing.controls_state(connection)["paused"] is False
        assert "desktop.emergency.pause" not in _audit_actions(connection)

        answer["value"] = QMessageBox.StandardButton.Yes
        buttons("global", "emergency.pause")[0].click()
        assert window.last_action_result is not None
        assert window.last_action_result["ok"] is True
        assert publishing.controls_state(connection)["paused"] is True
        assert "desktop.emergency.pause" in _audit_actions(connection)
        # the refreshed page now offers resume instead of pause
        assert buttons("global", "emergency.resume")
        assert not buttons("global", "emergency.pause")
    finally:
        window.close()


def test_gui_item_detail_actions_only_for_items_that_have_them(env, controller, monkeypatch, qapp):
    from PySide6.QtWidgets import QMessageBox

    _settings, connection = env
    store = _seed_jobs(connection)
    window = _window(controller, start="autopilot")
    try:
        page = window.pages["autopilot"]
        table = page._tables["tasks"]
        row_for_queued = None
        for row in range(table.rowCount()):
            if table.item(row, 0).text() == "Queued render job":
                row_for_queued = row
        assert row_for_queued is not None
        table.selectRow(row_for_queued)
        assert page.selected_item_id == "job:job_queued"
        ids = [b.property("action_id") for b in page.item_action_buttons()]
        assert ids == ["job.cancel"]
        assert "Cancel job" in page.detail_title.text() or page.selected_item["title"] == "Queued render job"
        monkeypatch.setattr(
            desktop_app.QMessageBox,
            "question",
            staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes),
        )
        page.item_action_buttons()[0].click()
        assert window.last_action_result["ok"] is True
        assert store.get("job_queued")["status"] == "cancelled"
        # every visible action button names a defined action
        for button in window.findChildren(desktop_app.QPushButton):
            action_id = button.property("action_id")
            if action_id:
                assert action_id in ACTION_SPECS
    finally:
        window.close()


def test_gui_shows_loading_and_error_states_without_crashing(env, qapp):
    settings, connection = env
    controller = DesktopController(connection, settings, clock=lambda: NOW_DT)
    window = _window(controller, start="research")
    try:
        page = window.pages["research"]
        page.show_loading()
        assert page.banner.isVisible()
        assert page.banner.property("state") == "loading"
        assert "Loading" in page.banner.text()
        assert page.state_label.text() == "Loading"
    finally:
        window.close()

    connection.close()
    broken = DesktopController(connection, settings, clock=lambda: NOW_DT)
    window = _window(broken, start="research", async_load=False)
    try:
        page = window.pages["research"]
        assert page.view()["state"] == "error"
        assert page.state_label.text() == "Error"
        assert page.banner.isVisible()
        assert page.banner.property("state") == "error"
        assert page.banner.text().startswith("Error:")
        assert page._section_widgets
    finally:
        window.close()


def test_gui_async_load_completes_off_the_gui_thread(env, controller, qapp):
    window = _window(controller, async_load=True, start="system")
    try:
        page = window.pages["system"]
        assert page.view()["state"] == "loading"
        assert window.wait_for_idle(10000) is True
        assert page.view()["state"] in ("ok", "warning", "empty")
        assert page.view()["state"] != "loading"
        assert page._section_widgets
    finally:
        window.close()
