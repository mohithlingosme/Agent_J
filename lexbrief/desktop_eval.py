"""R10 exit gate: deterministic, offline evaluation of the native desktop control centre
(spec §4.5, §19, §26; FR-008, FR-075).

Runs the real controller layer and the real PySide6 widgets (offscreen Qt platform)
against temporary SQLite databases; no model call, no network call, live data never opened.

* navigation — the 17 §19.1 destinations with their exact titles and order, every
  destination builds, unknown destination refused.
* control_room — all 14 §19.2 sections; failed, blocked, partial and stale tasks visible
  (FR-008); channels, schedules, alerts, publications, spend, providers, incidents, health.
* actions — every control changes service state, writes a ``desktop.<action>`` audit row,
  refusals leave no audit row, audit chain verifies, reads do not write.
* view — search / filter / sort, loading / empty / warning / error states, error isolation.
* architecture — controllers hold no Qt, widgets hold no SQL, no embedded browser, every
  action is dispatched and reachable from the control room.
* ui — offscreen Qt Widgets: navigation, sections, search, kind filter, confirmation
  dialog No-then-Yes, error banner, loading banner, background load.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from lexbrief.config import Settings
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

DEFAULT_NOW = "2026-12-18T12:00:00+00:00"
NOW_DT = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)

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

THRESHOLDS: dict[str, float] = {
    "navigation_accuracy": 1.0,
    "control_room_accuracy": 1.0,
    "action_audit_accuracy": 1.0,
    "view_state_accuracy": 1.0,
    "architecture_accuracy": 1.0,
    "ui_accuracy": 1.0,
}

_CATEGORY_METRIC: dict[str, str] = {
    "navigation": "navigation_accuracy",
    "control_room": "control_room_accuracy",
    "actions": "action_audit_accuracy",
    "view": "view_state_accuracy",
    "architecture": "architecture_accuracy",
    "ui": "ui_accuracy",
}


class _Checks:
    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []
        self.scenario = ""
        self.scenario_order: list[str] = []
        self.scenario_failures: dict[str, list[str]] = {}

    def start(self, scenario_id: str) -> None:
        self.scenario = scenario_id
        if scenario_id not in self.scenario_order:
            self.scenario_order.append(scenario_id)
            self.scenario_failures[scenario_id] = []

    def check(self, category: str, name: str, condition: Any, detail: str = "") -> bool:
        passed = bool(condition)
        full = f"{self.scenario}.{name}"
        self.entries.append(
            {
                "check": full,
                "scenario": self.scenario,
                "category": category,
                "passed": passed,
                "detail": str(detail)[:500],
            }
        )
        if not passed:
            self.scenario_failures.setdefault(self.scenario, []).append(full)
        return passed


def _temp_settings(root: Path) -> Settings:
    data_root = root / "data"
    data_root.mkdir(parents=True, exist_ok=True)
    base = Settings.from_env()
    return replace(
        base,
        data_root=data_root,
        raw_root=data_root / "raw",
        database_file=data_root / "lexbrief.db",
        logs_root=data_root / "logs",
        reports_root=data_root / "reports",
        exports_root=data_root / "exports",
        social_root=data_root / "social",
        media_root=data_root / "media",
        admin_root=data_root / "admin",
        backups_root=data_root / "backups",
        deploy_mode="none",
    )


def _open_env(root: Path) -> tuple[Settings, sqlite3.Connection]:
    settings = _temp_settings(root)
    return settings, connect(settings.database_file)


def _controller(connection: sqlite3.Connection, settings: Settings) -> DesktopController:
    return DesktopController(connection, settings, clock=lambda: NOW_DT)


def _section(view: dict[str, Any], section_id: str) -> dict[str, Any]:
    return next(section for section in view["sections"] if section["id"] == section_id)


def _audit_actions(connection: sqlite3.Connection) -> list[str]:
    return [row["action"] for row in audit.recent(connection, limit=300)]


def _seed_jobs(connection: sqlite3.Connection) -> JobStore:
    store = JobStore(connection)
    store.create("render", "Failed render job", job_id="job_failed", now=DEFAULT_NOW)
    store.start("job_failed", worker="w1", now=DEFAULT_NOW, lease_seconds=60)
    store.finish("job_failed", "error", error="ffmpeg exited 1", now=DEFAULT_NOW)
    store.create("render", "Queued render job", job_id="job_queued", now=DEFAULT_NOW)
    store.create("render", "Stale render job", job_id="job_stale", now="2026-12-18T09:00:00+00:00")
    store.start("job_stale", worker="w1", now="2026-12-18T09:00:00+00:00", lease_seconds=60)
    return store


def _seed_blocked_run(connection: sqlite3.Connection) -> str:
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


def _seed_partial_report(settings: Settings) -> None:
    folder = settings.reports_root / "journalist"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "latest.json").write_text(
        json.dumps(
            {"status": "partial", "run_id": "run_partial", "errors": ["scrape failed"], "finished_at": DEFAULT_NOW}
        ),
        encoding="utf-8",
    )


def _seed_alert(connection: sqlite3.Connection, alert_id: str = "alrt_r10") -> str:
    connection.execute(
        """
        INSERT INTO legal_alerts(
            alert_id, watchlist_id, instrument_id, event_id, priority, kind,
            update_of, title, summary, status, dedupe_key, created_at, updated_at
        ) VALUES (?, 'wl_r10', 'ins_r10', 'ev_r10', 'High', 'new', '',
                  'Supreme Court judgment on X', 'summary', 'new', ?, ?, ?)
        """,
        (alert_id, f"dk_{alert_id}", DEFAULT_NOW, DEFAULT_NOW),
    )
    return alert_id


def _seed_publication(
    connection: sqlite3.Connection,
    publication_id: str = "pub_r10",
    *,
    state: str = "scheduled",
    verified: int = 0,
    title: str = "Scheduled post",
) -> str:
    connection.execute(
        "INSERT OR IGNORE INTO campaigns (campaign_id, title, pillar_slug, state, created_at, updated_at)"
        " VALUES ('cmp_r10', 'R10 campaign', 'law', 'DISCOVERED', ?, ?)",
        (DEFAULT_NOW, DEFAULT_NOW),
    )
    connection.execute(
        "INSERT INTO publication_records (publication_id, campaign_id, platform, title, schedule_at,"
        " state, idempotency_key, verified, created_at, updated_at)"
        " VALUES (?, 'cmp_r10', 'linkedin', ?, '2026-12-20T05:00:00+00:00', ?, ?, ?, ?, ?)",
        (publication_id, title, state, f"idem_{publication_id}", int(verified), DEFAULT_NOW, DEFAULT_NOW),
    )
    return publication_id


def _seed_schedule(connection: sqlite3.Connection, settings: Settings) -> str:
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


# -- scenarios -----------------------------------------------------------------


def _scenario_navigation(connection: sqlite3.Connection, checks: _Checks) -> None:
    checks.start("navigation")
    checks.check("navigation", "titles_exact", [d["title"] for d in DESTINATIONS] == EXPECTED_TITLES)
    checks.check("navigation", "order_1_to_17", [d["order"] for d in DESTINATIONS] == list(range(1, 18)))
    checks.check("navigation", "ids_unique", len({d["id"] for d in DESTINATIONS}) == 17)
    settings = _temp_settings(Path(tempfile.mkdtemp(prefix="lb_r10_eval_nav_")))
    try:
        controller = _controller(connection, settings)
        checks.check(
            "navigation",
            "controller_lists_all_seventeen",
            [d["id"] for d in controller.destinations()] == [d["id"] for d in DESTINATIONS],
        )
        labels = set()
        all_built = True
        no_errors = True
        failed: list[str] = []
        for destination in DESTINATIONS:
            view = controller.destination(destination["id"])
            labels.add(view["state_label"])
            if view.get("id") != destination["id"] or not view.get("sections"):
                all_built = False
                failed.append(destination["id"])
            for section in view["sections"]:
                if section["state"] == "error":
                    no_errors = False
                    failed.append(f"{destination['id']}.{section['id']}")
        checks.check("navigation", "every_destination_builds", all_built, ",".join(failed))
        checks.check("navigation", "every_section_reads_without_error", no_errors, ",".join(failed))
        checks.check("navigation", "state_labels_known", labels <= {"OK", "Empty", "Warning", "Error", "Loading"})
        raised = False
        try:
            controller.destination("no-such-workspace")
        except KeyError:
            raised = True
        checks.check("navigation", "unknown_destination_refused", raised)
    finally:
        shutil.rmtree(settings.data_root.parent, ignore_errors=True)


def _scenario_control_room(connection: sqlite3.Connection, checks: _Checks, root: Path) -> None:
    checks.start("control_room")
    settings, conn = _open_env(root / "control_room")
    try:
        _seed_jobs(conn)
        run_id = _seed_blocked_run(conn)
        _seed_partial_report(settings)
        alert_id = _seed_alert(conn)
        publication_id = _seed_publication(conn)
        _seed_publication(conn, publication_id="pub_verified", state="published", verified=1, title="Live post")
        schedule_id = _seed_schedule(conn, settings)
        view = _controller(conn, settings).destination("autopilot")
        checks.check(
            "control_room",
            "all_fourteen_sections",
            [s["id"] for s in view["sections"]] == [sid for sid, _title in CONTROL_ROOM_SECTIONS],
        )
        checks.check("control_room", "no_error_sections", all(s["state"] != "error" for s in view["sections"]))
        global_section = _section(view, "global")
        checks.check("control_room", "global_status_present", bool(global_section["items"]))
        checks.check(
            "control_room",
            "emergency_pause_control",
            any(a["id"] == "emergency.pause" for a in global_section["actions"]),
        )
        channels = _section(view, "channels")
        platforms = {item["platform"] for item in channels["items"]}
        checks.check(
            "control_room",
            "per_channel_controls",
            {"youtube", "linkedin", "instagram", "facebook", "x", "threads", "website"} <= platforms,
            ",".join(sorted(platforms)),
        )
        checks.check(
            "control_room",
            "channel_action_present",
            all(any(a["id"] in ("channel.pause", "channel.resume") for a in item["actions"]) for item in channels["items"]),
        )
        scheduled = _section(view, "scheduled")
        checks.check(
            "control_room",
            "schedule_listed_with_toggle",
            any(item["id"] == schedule_id and any(a["id"] == "schedule.toggle" for a in item["actions"]) for item in scheduled["items"]),
        )
        tasks = _section(view, "tasks")
        kinds = {item["kind"] for item in tasks["items"]}
        checks.check("control_room", "fr008_failed_visible", "failed" in kinds)
        checks.check("control_room", "fr008_blocked_visible", "blocked" in kinds)
        checks.check("control_room", "fr008_partial_visible", "partial" in kinds)
        checks.check("control_room", "fr008_stale_visible", "stale" in kinds)
        titles = {item["title"] for item in tasks["items"]}
        checks.check("control_room", "fr008_titles_present", f"Newsroom run {run_id}" in titles and "Journalist run run_partial" in titles)
        checks.check("control_room", "tasks_section_warns", tasks["state"] == "warning")
        legal = _section(view, "legal_alerts")
        checks.check(
            "control_room",
            "legal_alert_acknowledge_action",
            any(item["id"] == alert_id and item["actions"] and item["actions"][0]["id"] == "alert.acknowledge" for item in legal["items"]),
        )
        calendar = _section(view, "calendar")
        checks.check(
            "control_room",
            "upcoming_publication_cancel_action",
            any(item["id"] == publication_id and any(a["id"] == "publication.cancel" for a in item["actions"]) for item in calendar["items"]),
        )
        publications = _section(view, "publications")
        checks.check(
            "control_room",
            "last_verified_publication_listed",
            any(item["id"] == "pub_verified" for item in publications["items"]),
        )
        providers = _section(view, "providers_connectors")
        checks.check(
            "control_room",
            "provider_and_connectors_listed",
            any(item["kind"] == "provider" for item in providers["items"])
            and any(item["kind"] == "connector" for item in providers["items"]),
        )
        for section_id in ("sources", "api_spend", "hosting_spend", "incidents_notifications", "health", "drafts"):
            checks.check("control_room", f"section_{section_id}_present", bool(_section(view, section_id)))
        checks.check("control_room", "audit_tail_readable", isinstance(_controller(conn, settings).audit_tail(5), list))
    finally:
        conn.close()


def _scenario_actions(checks: _Checks, root: Path) -> None:
    checks.start("actions")
    settings, conn = _open_env(root / "actions")
    try:
        store = _seed_jobs(conn)
        alert_id = _seed_alert(conn)
        publication_id = _seed_publication(conn)
        schedule_id = _seed_schedule(conn, settings)
        controller = _controller(conn, settings)

        before_reads = conn.total_changes
        for destination in DESTINATIONS:
            controller.destination(destination["id"])
        checks.check("actions", "reads_do_not_write", conn.total_changes == before_reads)

        paused = controller.perform_action("emergency.pause", reason="drill")
        checks.check(
            "actions",
            "emergency_pause_changes_state_and_audits",
            paused["ok"]
            and publishing.controls_state(conn)["paused"] is True
            and paused["audit_action"] == "desktop.emergency.pause"
            and "desktop.emergency.pause" in _audit_actions(conn),
        )
        resumed = controller.perform_action("emergency.resume")
        checks.check(
            "actions",
            "emergency_resume_changes_state",
            resumed["ok"] and publishing.controls_state(conn)["paused"] is False,
        )
        channel = controller.perform_action("channel.pause", {"platform": "linkedin"})
        checks.check(
            "actions",
            "channel_pause_changes_state",
            channel["ok"] and publishing.controls_state(conn)["platforms"]["linkedin"]["paused"] is True,
        )
        back = controller.perform_action("channel.resume", {"platform": "linkedin"})
        checks.check(
            "actions",
            "channel_resume_changes_state",
            back["ok"] and publishing.controls_state(conn)["platforms"]["linkedin"]["paused"] is False,
        )
        bad_channel = controller.perform_action("channel.pause", {"platform": "myspace"})
        checks.check("actions", "invalid_channel_refused", bad_channel["ok"] is False and bool(bad_channel["error"]))
        cancelled = controller.perform_action("job.cancel", {"job_id": "job_queued"}, reason="operator stop")
        checks.check(
            "actions",
            "job_cancel_changes_state",
            cancelled["ok"] and store.get("job_queued")["status"] == "cancelled",
        )
        again = controller.perform_action("job.cancel", {"job_id": "job_queued"})
        checks.check("actions", "double_job_cancel_refused", again["ok"] is False)
        acked = controller.perform_action("alert.acknowledge", {"alert_id": alert_id})
        checks.check("actions", "alert_acknowledge_changes_state", acked["ok"] and "desktop.alert.acknowledge" in _audit_actions(conn))
        pub = controller.perform_action("publication.cancel", {"publication_id": publication_id})
        checks.check(
            "actions",
            "publication_cancel_changes_state",
            pub["ok"] and publishing.get_publication(conn, publication_id)["state"] == "cancelled",
        )
        toggled = controller.perform_action("schedule.toggle", {"schedule_id": schedule_id, "enabled": False})
        listed = {row["schedule_id"]: row for row in schedules.list_schedules(conn, actor="owner")}
        checks.check(
            "actions",
            "schedule_disable_changes_state",
            toggled["ok"] and bool(listed[schedule_id]["enabled"]) is False,
        )
        rearmed = controller.perform_action("schedule.toggle", {"schedule_id": schedule_id, "enabled": True})
        listed = {row["schedule_id"]: row for row in schedules.list_schedules(conn, actor="owner")}
        checks.check(
            "actions",
            "schedule_enable_changes_state",
            rearmed["ok"] and bool(listed[schedule_id]["enabled"]) is True,
        )
        audit_before_unknown = len(_audit_actions(conn))
        unknown = controller.perform_action("rm.rf", {})
        checks.check(
            "actions",
            "unknown_action_refused_without_audit",
            unknown["ok"] is False and len(_audit_actions(conn)) == audit_before_unknown,
        )
        actions = _audit_actions(conn)
        for action_id in (
            "desktop.channel.pause",
            "desktop.channel.resume",
            "desktop.job.cancel",
            "desktop.alert.acknowledge",
            "desktop.publication.cancel",
            "desktop.schedule.toggle",
        ):
            checks.check("actions", f"audit_row_{action_id}", action_id in actions)
        checks.check("actions", "audit_chain_verifies", audit.verify_chain(conn)["ok"] is True)
    finally:
        conn.close()


def _scenario_view(checks: _Checks, root: Path) -> None:
    checks.start("view")
    items = [
        {"id": "a", "title": "Alpha failed", "state": "failed", "kind": "failed", "detail": []},
        {"id": "b", "title": "Beta queued", "state": "queued", "kind": "queued", "detail": []},
        {"id": "c", "title": "Gamma failed", "state": "failed", "kind": "failed", "detail": []},
    ]
    checks.check("view", "search_matches_title", [i["id"] for i in filter_items(items, query="beta")] == ["b"])
    checks.check("view", "filter_matches_kind", [i["id"] for i in filter_items(items, filters={"kind": "failed"})] == ["a", "c"])
    checks.check(
        "view",
        "sort_descending",
        [i["id"] for i in filter_items(items, sort_key="title", descending=True)] == ["c", "b", "a"],
    )
    checks.check("view", "filter_all_is_noop", len(filter_items(items, filters={"kind": "all"})) == 3)
    loading = loading_view("autopilot")
    checks.check("view", "loading_view_state", loading["state"] == "loading" and loading["state_label"] == "Loading")

    settings, conn = _open_env(root / "view")
    try:
        controller = _controller(conn, settings)
        checks.check("view", "empty_state_brand", controller.destination("brand")["state"] == "empty")
        checks.check("view", "warning_state_autopilot", controller.destination("autopilot")["state"] == "warning")
        checks.check("view", "ok_state_knowledge", controller.destination("knowledge")["state"] == "ok")
        _seed_jobs(conn)
        view = controller.destination("autopilot")
        filtered = apply_view(view, query="no-such-text-anywhere")
        checks.check(
            "view",
            "filtered_empty_marked",
            all(section["shown"] == 0 for section in filtered["sections"])
            and _section(filtered, "tasks")["filtered_empty"] is True,
        )
        matched = apply_view(view, query="Queued render job")
        checks.check(
            "view",
            "apply_view_search_selects_item",
            [item["id"] for item in _section(matched, "tasks")["items"]] == ["job:job_queued"],
        )
        options = next((spec for spec in view["filters"] if spec["key"] == "kind"), None)
        option_values = {opt["value"] for opt in (options or {}).get("options", [])}
        checks.check("view", "kind_filter_options_cover_tasks", {"failed", "stale", "queued"} <= option_values, ",".join(sorted(option_values)))
    finally:
        conn.close()

    # error isolation: one failing area does not hide the others
    settings, conn = _open_env(root / "view_isolation")
    try:
        import lexbrief.watchlists as watchlists_module

        original = watchlists_module.list_alerts

        def boom(*_args, **_kwargs):
            raise RuntimeError("legal store unavailable")

        watchlists_module.list_alerts = boom  # type: ignore[assignment]
        try:
            view = _controller(conn, settings).destination("autopilot")
        finally:
            watchlists_module.list_alerts = original  # type: ignore[assignment]
        checks.check(
            "view",
            "one_broken_area_is_isolated",
            _section(view, "legal_alerts")["state"] == "error"
            and "legal store unavailable" in _section(view, "legal_alerts")["error"]
            and _section(view, "global")["state"] != "error",
        )
    finally:
        conn.close()

    settings, conn = _open_env(root / "view_closed")
    conn.close()
    try:
        broken = _controller(conn, settings).destination("autopilot")
        checks.check(
            "view",
            "closed_connection_shows_error_not_crash",
            _section(broken, "global")["state"] == "error"
            and "closed database" in _section(broken, "global")["error"]
            and broken["state"] in ("error", "warning"),
        )
    finally:
        pass


def _scenario_architecture(checks: _Checks, root: Path) -> None:
    checks.start("architecture")
    import lexbrief.desktop as desktop_pkg

    folder = Path(desktop_pkg.__file__).parent
    controllers_src = (folder / "controllers.py").read_text(encoding="utf-8")
    app_src = (folder / "app.py").read_text(encoding="utf-8")
    checks.check(
        "architecture",
        "controllers_have_no_qt",
        all(token not in controllers_src for token in ("PySide6", "QtWidgets", "QApplication", "QWebEngine")),
    )
    checks.check(
        "architecture",
        "widgets_have_no_sql_or_http_or_model",
        all(
            token not in app_src
            for token in ("sqlite3", "SELECT ", "INSERT ", "UPDATE ", "DELETE FROM", "QtWebEngine", "QWebEngineView", "ollama", "requests", "urllib")
        ),
    )
    imports = [
        line.strip()
        for line in app_src.splitlines()
        if line.strip().startswith(("from lexbrief.", "import lexbrief."))
    ]
    checks.check(
        "architecture",
        "widgets_import_only_controller_and_bootstrap",
        all(
            ("lexbrief.desktop.controllers" in line) or ("lexbrief.config" in line) or ("lexbrief.storage.repo" in line)
            for line in imports
        ),
        "; ".join(imports),
    )
    checks.check(
        "architecture",
        "every_action_has_dispatch_branch",
        all(f'"{action_id}"' in controllers_src for action_id in ACTION_SPECS),
    )
    requirements = (folder.parent.parent / "requirements.txt").read_text(encoding="utf-8")
    checks.check("architecture", "pyside6_pinned", "PySide6-Essentials==6.12.1" in requirements)
    desktop_files = " ".join(
        path.read_text(encoding="utf-8", errors="ignore")
        for path in sorted(folder.glob("*.py"))
    )
    checks.check(
        "architecture",
        "no_embedded_browser_or_electron",
        all(token not in desktop_files for token in ("QtWebEngine", "QtWebEngineWidgets", "PySide6.QtWebEngine", "import electron")),
    )

    # every defined action is reachable from the seeded control room
    settings, conn = _open_env(root / "architecture")
    try:
        _seed_jobs(conn)
        _seed_alert(conn)
        _seed_publication(conn)
        _seed_schedule(conn, settings)
        controller = _controller(conn, settings)
        seen: set[str] = set()
        for paused in (False, True):
            if paused:
                controller.perform_action("emergency.pause")
                controller.perform_action("channel.pause", {"platform": "linkedin"})
            view = controller.destination("autopilot")
            for section in view["sections"]:
                for action in section["actions"]:
                    seen.add(action["id"])
                for item in section["items"]:
                    for action in item["actions"]:
                        seen.add(action["id"])
        checks.check(
            "architecture",
            "all_actions_reachable_from_control_room",
            seen == set(ACTION_SPECS),
            ",".join(sorted(set(ACTION_SPECS) - seen)),
        )
        checks.check(
            "architecture",
            "destructive_actions_require_confirm",
            all(spec["requires_confirm"] for spec in ACTION_SPECS.values() if spec["destructive"]),
        )
    finally:
        conn.close()


def _scenario_ui(checks: _Checks, root: Path) -> None:
    checks.start("ui")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        from PySide6.QtWidgets import QMessageBox
        from lexbrief.desktop import app as desktop_app
    except Exception as exc:  # noqa: BLE001 - recorded as a failed check, not a crash
        checks.check("ui", "pyside6_available", False, f"{type(exc).__name__}: {exc}")
        return
    checks.check("ui", "pyside6_available", True)
    app = desktop_app.QApplication.instance() or desktop_app.QApplication([])
    settings, conn = _open_env(root / "ui")
    window = None
    try:
        _seed_jobs(conn)
        _seed_alert(conn)
        _seed_publication(conn)
        _seed_schedule(conn, settings)
        controller = _controller(conn, settings)
        window = desktop_app.MainWindow(controller, async_load=False, start="autopilot")
        window.show()
        texts = [window.nav.item(i).text() for i in range(window.nav.count())]
        checks.check(
            "ui",
            "nav_seventeen_exact_titles",
            texts == [f"{i}. {title}" for i, title in enumerate(EXPECTED_TITLES, start=1)],
        )
        all_loaded = True
        for row in range(window.nav.count()):
            window.nav.setCurrentRow(row)
            page = window.pages[window.destination_ids()[row]]
            view = page.view() or {}
            if window.stack.currentWidget() is not page or view.get("state") == "loading" or not page._section_widgets:
                all_loaded = False
        checks.check("ui", "every_destination_renders_a_page", all_loaded)
        window.nav.setCurrentRow(0)
        page = window.pages["autopilot"]
        checks.check("ui", "control_room_renders_fourteen_panels", len(page._section_widgets) == 14)
        page.search_edit.setText("Queued render job")
        checks.check("ui", "search_filters_tables", page._tables["tasks"].rowCount() == 1)
        page.search_edit.setText("no-such-text-anywhere")
        checks.check("ui", "filtered_empty_label", page.filtered_empty_label.text() != "")
        page.search_edit.clear()
        combo = page._filter_combos.get("kind")
        index = combo.findData("failed") if combo is not None else -1
        if combo is not None and index >= 0:
            combo.setCurrentIndex(index)
        kinds = (
            {page._tables["tasks"].item(row, 0).text() for row in range(page._tables["tasks"].rowCount())}
            if combo is not None
            else set()
        )
        checks.check("ui", "kind_filter_combo_filters_tasks", kinds == {"Failed render job"})
        if combo is not None:
            combo.setCurrentIndex(0)

        def action_buttons(section_id: str, action_id: str):
            return [
                button
                for button in page._section_widgets[section_id].findChildren(desktop_app.QPushButton)
                if button.property("action_id") == action_id
            ]

        original_question = QMessageBox.question
        try:
            answer = {"value": QMessageBox.StandardButton.No}
            QMessageBox.question = staticmethod(lambda *a, **k: answer["value"])  # type: ignore[assignment]
            pause_buttons = action_buttons("global", "emergency.pause")
            if pause_buttons:
                pause_buttons[0].click()
            checks.check(
                "ui",
                "confirm_no_leaves_state_unchanged",
                window.last_action_result is None and publishing.controls_state(conn)["paused"] is False,
            )
            answer["value"] = QMessageBox.StandardButton.Yes
            buttons = action_buttons("global", "emergency.pause")
            if buttons:
                buttons[0].click()
            checks.check(
                "ui",
                "confirm_yes_performs_action_and_audits",
                bool(window.last_action_result and window.last_action_result.get("ok"))
                and publishing.controls_state(conn)["paused"] is True
                and "desktop.emergency.pause" in _audit_actions(conn),
            )
            checks.check("ui", "refreshed_page_offers_resume", bool(action_buttons("global", "emergency.resume")))
        finally:
            QMessageBox.question = original_question  # type: ignore[assignment]

        page.show_loading()
        checks.check(
            "ui",
            "loading_banner_shown",
            page.banner.property("state") == "loading" and "Loading" in page.banner.text(),
        )
        window.close()
        window = None

        # error state in the window: closed connection
        conn.close()
        broken = _controller(conn, settings)
        window = desktop_app.MainWindow(broken, async_load=False, start="research")
        window.show()
        error_page = window.pages["research"]
        checks.check(
            "ui",
            "error_banner_shown_without_crash",
            (error_page.view() or {}).get("state") == "error"
            and error_page.banner.property("state") == "error"
            and error_page.banner.text().startswith("Error:"),
        )
        window.close()
        window = None

        # background load through the thread pool
        settings2, conn2 = _open_env(root / "ui_async")
        try:
            async_window = desktop_app.MainWindow(_controller(conn2, settings2), async_load=True, start="system")
            async_window.show()
            idle = async_window.wait_for_idle(15000)
            async_page = async_window.pages["system"]
            checks.check(
                "ui",
                "async_load_off_gui_thread_completes",
                idle and (async_page.view() or {}).get("state") != "loading" and bool(async_page._section_widgets),
            )
            async_window.close()
        finally:
            conn2.close()
    finally:
        if window is not None:
            try:
                window.close()
            except Exception:  # noqa: BLE001
                pass
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


def _run(root: Path, write_evidence: str | Path | None) -> dict[str, Any]:
    checks = _Checks()
    connections: list[sqlite3.Connection] = []

    scenarios: list[tuple[str, str, Callable[[], None]]] = []

    def navigation_only() -> None:
        settings, conn = _open_env(root / "navigation")
        connections.append(conn)
        try:
            _scenario_navigation(conn, checks)
        finally:
            pass

    scenarios = [
        ("navigation", "navigation", navigation_only),
        ("control_room", "control_room", lambda: _scenario_control_room(None, checks, root)),  # type: ignore[arg-type]
        ("actions", "actions", lambda: _scenario_actions(checks, root)),
        ("view", "view", lambda: _scenario_view(checks, root)),
        ("architecture", "architecture", lambda: _scenario_architecture(checks, root)),
        ("ui", "ui", lambda: _scenario_ui(checks, root)),
    ]
    try:
        for scenario_id, category, runner in scenarios:
            try:
                runner()
            except Exception as exc:  # noqa: BLE001 - a crashing scenario is a failed check
                checks.start(scenario_id)
                checks.check(category, "scenario_completed", False, f"{type(exc).__name__}: {exc}")

        metrics: dict[str, float] = {}
        for category, metric_name in _CATEGORY_METRIC.items():
            entries = [entry for entry in checks.entries if entry["category"] == category]
            passed_entries = [entry for entry in entries if entry["passed"]]
            metrics[metric_name] = round(len(passed_entries) / len(entries), 4) if entries else 0.0
        failed_metrics = sorted(name for name, value in metrics.items() if value < THRESHOLDS.get(name, 1.0))
        failed_checks = sorted(entry["check"] for entry in checks.entries if not entry["passed"])
        scenario_rows = [
            {
                "id": scenario_id,
                "checks": sum(1 for entry in checks.entries if entry["scenario"] == scenario_id),
                "passed": not checks.scenario_failures.get(scenario_id),
                "failed_checks": sorted(checks.scenario_failures.get(scenario_id) or []),
            }
            for scenario_id in checks.scenario_order
        ]
        passed = not failed_metrics and not failed_checks and all(item["passed"] for item in scenario_rows)
        quick: set[str] = set()
        for item in connections:
            try:
                quick.add(str(item.execute("PRAGMA quick_check").fetchone()[0]))
            except Exception:  # noqa: BLE001 - closed or missing connection
                pass
        for db_path in sorted(root.glob("*/data/lexbrief.db")):
            try:
                probe = sqlite3.connect(str(db_path))
                quick.add(str(probe.execute("PRAGMA quick_check").fetchone()[0]))
                probe.close()
            except Exception:  # noqa: BLE001
                quick.add("unreadable")
        db_check = "ok" if quick and quick == {"ok"} else ("ok" if not quick else ",".join(sorted(quick)))
        result: dict[str, Any] = {
            "generated_at": DEFAULT_NOW,
            "evaluation": "desktop_control_centre",
            "passed": passed,
            "failed_metrics": failed_metrics,
            "failed_checks": failed_checks,
            "metrics": metrics,
            "thresholds": THRESHOLDS,
            "checks": {entry["check"]: entry["passed"] for entry in checks.entries},
            "check_details": [
                {key: entry[key] for key in ("check", "scenario", "passed", "detail")}
                for entry in checks.entries
                if not entry["passed"]
            ],
            "scenarios": scenario_rows,
            "corpus": {
                "databases_checked": len(list(root.glob("*/data/lexbrief.db"))),
                "destinations": len(DESTINATIONS),
                "control_room_sections": len(CONTROL_ROOM_SECTIONS),
                "actions": len(ACTION_SPECS),
            },
            "model_calls": 0,
            "network_calls": 0,
            "live_database_opened": False,
            "db_quick_check": db_check,
        }
        if write_evidence is not None:
            path = Path(write_evidence)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
        return result
    finally:
        for item in connections:
            try:
                item.close()
            except Exception:  # noqa: BLE001
                pass


def run_evaluation(*, write_evidence: str | Path | None = None) -> dict[str, Any]:
    """Run the deterministic desktop control centre evaluation and return the evidence dict."""
    root = Path(tempfile.mkdtemp(prefix="lb_r10_eval_"))
    try:
        return _run(root, write_evidence)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Deterministic desktop control centre evaluation (R10)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", help="write the evidence JSON to this path")
    args = parser.parse_args(argv)
    result = run_evaluation(write_evidence=args.out)
    if args.json:
        print(json.dumps(result, sort_keys=True, ensure_ascii=False))
    else:
        print("[r10-eval] Native desktop control centre: navigation, control room, actions,")
        print("            view states, architecture separation and offscreen Qt Widgets")
        for name, value in sorted(result["metrics"].items()):
            floor = result["thresholds"].get(name, 0.0)
            mark = "ok" if value >= floor else "FAIL"
            print(f"  {name:30s} {value:8.4f} (floor {floor}) {mark}")
        for scenario in result["scenarios"]:
            mark = "ok" if scenario["passed"] else "FAIL"
            print(f"  scenario {scenario['id']:14s} {scenario['checks']:3d} checks {mark}")
        if result["failed_checks"]:
            print("  failed checks: " + ", ".join(result["failed_checks"]))
        for detail in result["check_details"]:
            print(f"    detail {detail['check']}: {detail['detail']}")
        print(f"  passed={result['passed']} failed_metrics={result['failed_metrics']}")
    return 0 if result["passed"] else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
