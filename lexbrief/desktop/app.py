"""PySide6 / Qt Widgets window for the LexBrief desktop control centre (R10, §4.5, §19).

Widgets never touch the database or the services directly: they render the view
models produced by :class:`lexbrief.desktop.controllers.DesktopController` and
send user actions back through ``DesktopController.perform_action``. No Qt
WebEngine, no Electron and no model inference run in this process.
"""

from __future__ import annotations

import argparse
import sys
from typing import Any, Callable, Mapping

from PySide6 import __version__ as PYSIDE_VERSION
from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from lexbrief.desktop.controllers import (
    ACTION_SPECS,
    DESTINATIONS,
    DesktopController,
    apply_view,
    loading_view,
)

APP_TITLE = "LexBrief Desktop Control Centre"
SEARCH_PLACEHOLDER = "Search this workspace"
DETAIL_PLACEHOLDER = "Select an item to see its detail."
FILTERED_EMPTY_TEXT = "No items match the current search or filters."


class _TaskSignals(QObject):
    done = Signal(object)


class _CallTask(QRunnable):
    """Runs one controller call off the GUI thread (§19.3: no blocking long jobs)."""

    def __init__(self, fn: Callable[[], Any]) -> None:
        super().__init__()
        self.fn = fn
        self.signals = _TaskSignals()

    def run(self) -> None:  # pragma: no cover - exercised through the event loop
        try:
            result = self.fn()
        except Exception as exc:  # noqa: BLE001 - surfaced to the user, never lost
            result = {
                "ok": False,
                "action": "",
                "message": f"Unexpected failure: {exc}",
                "error": f"{type(exc).__name__}: {exc}",
                "audit_action": "",
                "data": {},
            }
        self.signals.done.emit(result)


def _action_text(action: Mapping[str, Any]) -> str:
    spec = ACTION_SPECS.get(str(action.get("id") or ""), {})
    return str(action.get("label") or spec.get("label") or action.get("id") or "Action")


def confirm_action(parent: QWidget, action: Mapping[str, Any]) -> bool:
    """Ask before a destructive / confirming action (§19.3). Tests may monkeypatch this."""
    spec = ACTION_SPECS.get(str(action.get("id") or ""), {})
    label = _action_text(action)
    description = str(action.get("description") or spec.get("description") or "")
    destructive = bool(action.get("destructive")) or bool(spec.get("destructive"))
    lines = [f"{label}", ""]
    if description:
        lines.append(description)
        lines.append("")
    if destructive:
        lines.append("This action is recorded in the audit trail.")
    lines.append("Proceed?")
    answer = QMessageBox.question(
        parent,
        "Confirm action" if not destructive else "Confirm destructive action",
        "\n".join(lines),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    return answer == QMessageBox.StandardButton.Yes


def _make_button(action: Mapping[str, Any], *, object_prefix: str) -> QPushButton:
    button = QPushButton(_action_text(action))
    action_id = str(action.get("id") or "")
    button.setObjectName(f"{object_prefix}_{action_id}")
    button.setProperty("action_id", action_id)
    button.setProperty("action_payload", dict(action.get("payload") or {}))
    button.setProperty("requires_confirm", bool(action.get("requires_confirm")))
    button.setProperty("destructive", bool(action.get("destructive")))
    if action.get("description"):
        button.setToolTip(str(action.get("description")))
    return button


def _cell_text(item: Mapping[str, Any], key: str) -> str:
    if key == "detail":
        return str(item.get("note", ""))
    value = item.get(key, "")
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    return str(value)


class WorkspacePage(QWidget):
    """One top-level destination rendered from a workspace view model."""

    action_requested = Signal(str, object)
    refresh_requested = Signal()

    def __init__(self, destination: Mapping[str, Any], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.destination_id = str(destination["id"])
        self.setObjectName(f"workspace_{self.destination_id}")
        self._base_view: dict[str, Any] | None = None
        self._view: dict[str, Any] | None = None
        self._filter_combos: dict[str, QComboBox] = {}
        self._section_widgets: dict[str, QGroupBox] = {}
        self._section_messages: dict[str, QLabel] = {}
        self._section_actions: dict[str, list[QPushButton]] = {}
        self._tables: dict[str, QTableWidget] = {}
        self._item_actions: list[QPushButton] = []
        self._section_action_buttons: list[QPushButton] = []
        self._filter_controls_row: QWidget | None = None
        self.selected_item_id = ""
        self.selected_item: dict[str, Any] | None = None
        self._build(destination)

    # -- construction ----------------------------------------------------------

    def _build(self, destination: Mapping[str, Any]) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        header = QHBoxLayout()
        self.title_label = QLabel(str(destination.get("title") or self.destination_id))
        self.title_label.setObjectName("workspaceTitle")
        self.title_label.setStyleSheet("font-size: 18px; font-weight: 600;")
        self.state_label = QLabel("Loading")
        self.state_label.setObjectName("workspaceState")
        header.addWidget(self.title_label)
        header.addStretch(1)
        header.addWidget(self.state_label)
        layout.addLayout(header)

        self.description_label = QLabel(str(destination.get("description") or ""))
        self.description_label.setObjectName("workspaceDescription")
        self.description_label.setWordWrap(True)
        layout.addWidget(self.description_label)

        self.meta_label = QLabel("")
        self.meta_label.setObjectName("workspaceMeta")
        self.meta_label.setWordWrap(True)
        layout.addWidget(self.meta_label)

        self.banner = QLabel("")
        self.banner.setObjectName("stateBanner")
        self.banner.setWordWrap(True)
        self.banner.setVisible(False)
        layout.addWidget(self.banner)

        toolbar = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setObjectName("searchEdit")
        self.search_edit.setPlaceholderText(SEARCH_PLACEHOLDER)
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._controls_changed)
        toolbar.addWidget(self.search_edit, 1)

        self.filter_controls_row = QWidget()
        self.filter_controls_layout = QHBoxLayout(self.filter_controls_row)
        self.filter_controls_layout.setContentsMargins(0, 0, 0, 0)
        self.filter_controls_layout.setSpacing(6)
        toolbar.addWidget(self.filter_controls_row)

        self.sort_combo = QComboBox()
        self.sort_combo.setObjectName("sortCombo")
        self.sort_combo.currentIndexChanged.connect(self._controls_changed)
        toolbar.addWidget(self.sort_combo)

        self.order_combo = QComboBox()
        self.order_combo.setObjectName("orderCombo")
        self.order_combo.addItem("Ascending", False)
        self.order_combo.addItem("Descending", True)
        self.order_combo.currentIndexChanged.connect(self._controls_changed)
        toolbar.addWidget(self.order_combo)

        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.setObjectName("refreshButton")
        self.refresh_button.clicked.connect(self.refresh_requested.emit)
        toolbar.addWidget(self.refresh_button)
        layout.addLayout(toolbar)

        self.filtered_empty_label = QLabel(FILTERED_EMPTY_TEXT)
        self.filtered_empty_label.setObjectName("filteredEmptyLabel")
        self.filtered_empty_label.setVisible(False)
        layout.addWidget(self.filtered_empty_label)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setObjectName("sectionsScroll")
        self.sections_container = QWidget()
        self.sections_layout = QVBoxLayout(self.sections_container)
        self.sections_layout.setContentsMargins(0, 0, 0, 0)
        self.sections_layout.setSpacing(10)
        self.sections_layout.addStretch(1)
        self.scroll_area.setWidget(self.sections_container)
        splitter.addWidget(self.scroll_area)

        self.detail_panel = QWidget()
        self.detail_panel.setObjectName("detailPanel")
        detail_layout = QVBoxLayout(self.detail_panel)
        detail_layout.setContentsMargins(8, 0, 0, 0)
        self.detail_title = QLabel(DETAIL_PLACEHOLDER)
        self.detail_title.setObjectName("detailTitle")
        self.detail_title.setWordWrap(True)
        self.detail_title.setStyleSheet("font-weight: 600;")
        self.detail_text = QLabel("")
        self.detail_text.setObjectName("detailText")
        self.detail_text.setWordWrap(True)
        self.detail_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.detail_actions_widget = QWidget()
        self.detail_actions_layout = QVBoxLayout(self.detail_actions_widget)
        self.detail_actions_layout.setContentsMargins(0, 0, 0, 0)
        self.detail_actions_layout.setSpacing(6)
        detail_layout.addWidget(self.detail_title)
        detail_layout.addWidget(self.detail_text)
        detail_layout.addWidget(self.detail_actions_widget)
        detail_layout.addStretch(1)
        splitter.addWidget(self.detail_panel)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        layout.addWidget(splitter, 1)

    # -- view state ------------------------------------------------------------

    def show_loading(self) -> None:
        view = loading_view(self.destination_id)
        self._base_view = None
        self._view = view
        self._render(view)
        self.banner.setText(f"{view['title']}: Loading…")
        self.banner.setProperty("state", "loading")
        self.banner.setVisible(True)

    def set_view(self, view: Mapping[str, Any], *, reset_controls: bool = True) -> None:
        self._base_view = dict(view)
        if reset_controls:
            self._reset_controls(view)
        self._rerender()

    def base_view(self) -> dict[str, Any] | None:
        return self._base_view

    def view(self) -> dict[str, Any] | None:
        return self._view

    def _reset_controls(self, view: Mapping[str, Any]) -> None:
        widgets = [self.search_edit, self.sort_combo, self.order_combo, *self._filter_combos.values()]
        for widget in widgets:
            widget.blockSignals(True)
        try:
            self.search_edit.clear()
            while self.filter_controls_layout.count():
                entry = self.filter_controls_layout.takeAt(0)
                widget = entry.widget()
                if widget is not None:
                    widget.deleteLater()
            self._filter_combos = {}
            for spec in view.get("filters", []):
                combo = QComboBox()
                key = str(spec.get("key") or spec.get("id"))
                combo.setObjectName(f"filter_{key}")
                combo.setProperty("filter_key", key)
                combo.addItem(f"All {str(spec.get('label') or key).lower()}", "")
                for option in spec.get("options", []):
                    combo.addItem(str(option.get("label") or option.get("value")), str(option.get("value")))
                combo.currentIndexChanged.connect(self._controls_changed)
                self._filter_combos[key] = combo
                self.filter_controls_layout.addWidget(QLabel(str(spec.get("label") or key)))
                self.filter_controls_layout.addWidget(combo)
            self.sort_combo.clear()
            self.sort_combo.addItem("Default order", "")
            for option in view.get("sort_options", []):
                self.sort_combo.addItem(str(option.get("label") or option.get("id")), str(option.get("id")))
            self.order_combo.setCurrentIndex(0)
        finally:
            for widget in widgets:
                widget.blockSignals(False)

    def active_filters(self) -> dict[str, str]:
        return {
            key: str(combo.currentData() or "")
            for key, combo in self._filter_combos.items()
            if str(combo.currentData() or "")
        }

    def _controls_changed(self, *_args: Any) -> None:
        self._rerender()

    def _rerender(self) -> None:
        if self._base_view is None:
            return
        view = apply_view(
            self._base_view,
            query=self.search_edit.text(),
            filters=self.active_filters(),
            sort_key=str(self.sort_combo.currentData() or ""),
            descending=bool(self.order_combo.currentData()),
        )
        self._view = view
        self._render(view)

    # -- rendering -------------------------------------------------------------

    def _clear_sections(self) -> None:
        for table in self._tables.values():
            table.blockSignals(True)
        while self.sections_layout.count():
            entry = self.sections_layout.takeAt(0)
            widget = entry.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self._section_widgets = {}
        self._section_messages = {}
        self._section_actions = {}
        self._tables = {}
        self._section_action_buttons = []

    def _render(self, view: Mapping[str, Any]) -> None:
        state = str(view.get("state") or "")
        self.title_label.setText(str(view.get("title") or self.destination_id))
        self.state_label.setText(str(view.get("state_label") or state))
        self.state_label.setProperty("state", state)
        meta_parts = []
        if view.get("generated_at"):
            meta_parts.append(f"Updated {view['generated_at']}")
        if view.get("source"):
            meta_parts.append(f"Source: {view['source']}")
        self.meta_label.setText(" · ".join(meta_parts))
        banner_text = ""
        if state == "loading":
            banner_text = str(view.get("status_text") or "Loading…")
        elif state == "error":
            banner_text = f"Error: {view.get('error_message') or 'this workspace could not be read'}"
        elif state == "warning":
            banner_text = f"Warning: {view.get('warning_message') or 'some areas need attention'}"
        elif state == "empty":
            banner_text = str(view.get("empty_message") or "Nothing has been recorded yet.")
        self.banner.setText(banner_text)
        self.banner.setProperty("state", state)
        self.banner.setVisible(bool(banner_text))

        self._clear_sections()
        filtered_empty = False
        for section in view.get("sections", []):
            panel = self._build_section(section)
            self._section_widgets[str(section["id"])] = panel
            self.sections_layout.addWidget(panel)
            if section.get("filtered_empty"):
                filtered_empty = True
        self.sections_layout.addStretch(1)
        self.filtered_empty_label.setVisible(filtered_empty)
        self._restore_selection(view)

    def _build_section(self, section: Mapping[str, Any]) -> QGroupBox:
        section_id = str(section["id"])
        group = QGroupBox(str(section.get("title") or section_id))
        group.setObjectName(f"section_{section_id}")
        group.setProperty("section_state", str(section.get("state") or ""))
        outer = QVBoxLayout(group)
        outer.setContentsMargins(10, 8, 10, 8)
        outer.setSpacing(6)

        head = QHBoxLayout()
        badge = QLabel(str(section.get("state_label") or section.get("state") or ""))
        badge.setObjectName("sectionState")
        badge.setProperty("state", str(section.get("state") or ""))
        head.addWidget(badge)
        summary = QLabel(str(section.get("summary") or ""))
        summary.setObjectName("sectionSummary")
        summary.setWordWrap(True)
        head.addWidget(summary, 1)
        buttons: list[QPushButton] = []
        for action in section.get("actions", []):
            button = _make_button(action, object_prefix=f"sectionAction_{section_id}")
            button.clicked.connect(lambda _checked=False, act=dict(action): self._request_action(act))
            head.addWidget(button)
            buttons.append(button)
            self._section_action_buttons.append(button)
        outer.addLayout(head)
        self._section_actions[section_id] = buttons

        message = QLabel(str(section.get("message") or ""))
        message.setObjectName("sectionMessage")
        message.setWordWrap(True)
        message.setVisible(bool(section.get("message")))
        message.setProperty("state", str(section.get("state") or ""))
        outer.addWidget(message)
        self._section_messages[section_id] = message

        columns = list(section.get("columns") or [])
        items = list(section.get("items") or [])
        table = QTableWidget(len(items), 2 + len(columns))
        table.setObjectName(f"table_{section_id}")
        table.setProperty("section_id", section_id)
        headers = ["Title", "State"] + [str(column.get("label") or column.get("key")) for column in columns]
        table.setHorizontalHeaderLabels(headers)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setStretchLastSection(True)
        for row, item in enumerate(items):
            values = [str(item.get("title") or ""), str(item.get("state") or "")] + [
                _cell_text(item, str(column.get("key") or "")) for column in columns
            ]
            for column_index, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if column_index == 0:
                    cell.setData(Qt.ItemDataRole.UserRole, str(item.get("id") or ""))
                table.setItem(row, column_index, cell)
        table.resizeColumnsToContents()
        table.itemSelectionChanged.connect(lambda sid=section_id, tbl=table: self._table_selected(sid, tbl))
        table.setVisible(bool(items))
        outer.addWidget(table)
        self._tables[section_id] = table
        return group

    # -- selection & detail ----------------------------------------------------

    def _restore_selection(self, view: Mapping[str, Any]) -> None:
        target = self.selected_item_id
        if not target:
            self._update_detail(None)
            return
        for section_id, table in self._tables.items():
            section = next((s for s in view.get("sections", []) if str(s.get("id")) == section_id), None)
            items = list((section or {}).get("items") or [])
            for row, item in enumerate(items):
                if str(item.get("id") or "") == target:
                    table.blockSignals(True)
                    table.selectRow(row)
                    table.blockSignals(False)
                    self._update_detail(item)
                    return
        self.selected_item_id = ""
        self._update_detail(None)

    def _table_selected(self, section_id: str, table: QTableWidget) -> None:
        rows = table.selectionModel().selectedRows()
        if not rows or self._view is None:
            return
        row = rows[0].row()
        section = next((s for s in self._view.get("sections", []) if str(s.get("id")) == section_id), None)
        items = list((section or {}).get("items") or [])
        if row >= len(items):
            return
        item = items[row]
        self.selected_item_id = str(item.get("id") or "")
        for other_id, other_table in self._tables.items():
            if other_id != section_id:
                other_table.blockSignals(True)
                other_table.clearSelection()
                other_table.blockSignals(False)
        self._update_detail(item)

    def _clear_detail_actions(self) -> None:
        while self.detail_actions_layout.count():
            entry = self.detail_actions_layout.takeAt(0)
            widget = entry.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self._item_actions = []

    def _update_detail(self, item: Mapping[str, Any] | None) -> None:
        self._clear_detail_actions()
        if item is None:
            self.selected_item = None
            self.detail_title.setText(DETAIL_PLACEHOLDER)
            self.detail_text.setText("")
            return
        self.selected_item = dict(item)
        self.detail_title.setText(str(item.get("title") or item.get("id") or ""))
        lines = []
        if item.get("state"):
            lines.append(f"State: {item['state']}")
        for entry in item.get("detail") or []:
            if isinstance(entry, Mapping):
                lines.append(f"{entry.get('label', '')}: {entry.get('value', '')}")
        self.detail_text.setText("\n".join(lines))
        for action in item.get("actions", []):
            button = _make_button(action, object_prefix="itemAction")
            button.clicked.connect(lambda _checked=False, act=dict(action): self._request_action(act))
            self.detail_actions_layout.addWidget(button)
            self._item_actions.append(button)

    def item_action_buttons(self) -> list[QPushButton]:
        return list(self._item_actions)

    def _request_action(self, action: Mapping[str, Any]) -> None:
        requires_confirm = bool(action.get("requires_confirm")) or bool(
            ACTION_SPECS.get(str(action.get("id") or ""), {}).get("requires_confirm")
        )
        if requires_confirm and not confirm_action(self, action):
            self.action_requested.emit("", {"cancelled": True})
            return
        self.action_requested.emit(str(action.get("id") or ""), dict(action.get("payload") or {}))


class MainWindow(QMainWindow):
    """Left navigation over the 17 §19.1 destinations and a stacked workspace area."""

    def __init__(
        self,
        controller: DesktopController,
        *,
        async_load: bool = True,
        start: str = "autopilot",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.controller = controller
        self.async_load = bool(async_load)
        self.last_action_result: dict[str, Any] | None = None
        self._loaded: set[str] = set()
        self._active_tasks: set[_CallTask] = set()
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self.setWindowTitle(APP_TITLE)
        self.resize(1280, 800)

        self.nav = QListWidget()
        self.nav.setObjectName("destinationNav")
        self.nav.setAccessibleName("Destinations")
        self.nav.setMinimumWidth(290)
        self.nav.setMaximumWidth(340)
        for destination in DESTINATIONS:
            entry = QListWidgetItem(f"{destination['order']}. {destination['title']}")
            entry.setData(Qt.ItemDataRole.UserRole, destination["id"])
            entry.setToolTip(str(destination.get("description") or ""))
            self.nav.addItem(entry)
        self.nav.currentRowChanged.connect(self._nav_changed)

        self.stack = QStackedWidget()
        self.stack.setObjectName("workspaceStack")
        self.pages: dict[str, WorkspacePage] = {}
        self._page_index: dict[str, int] = {}
        for destination in DESTINATIONS:
            page = WorkspacePage(destination)
            page.action_requested.connect(self._action_requested)
            page.refresh_requested.connect(self.refresh_current)
            self.pages[str(destination["id"])] = page
            self._page_index[str(destination["id"])] = self.stack.addWidget(page)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self.nav)
        splitter.addWidget(self.stack)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([300, 980])
        self.setCentralWidget(splitter)
        self.statusBar().showMessage("Ready")

        menu = self.menuBar().addMenu("&File")
        refresh_action = menu.addAction("&Refresh")
        refresh_action.setShortcut("F5")
        refresh_action.triggered.connect(self.refresh_current)
        quit_action = menu.addAction("&Quit")
        quit_action.triggered.connect(self.close)

        start_id = start if start in self.pages else "autopilot"
        self.current_destination = start_id
        self.nav.blockSignals(True)
        self.nav.setCurrentRow(self._page_index[start_id] if start_id in self._page_index else 0)
        self.nav.blockSignals(False)
        self._show_destination(start_id)

    # -- navigation ------------------------------------------------------------

    def destination_ids(self) -> list[str]:
        return [
            str(self.nav.item(index).data(Qt.ItemDataRole.UserRole)) for index in range(self.nav.count())
        ]

    def _nav_changed(self, row: int) -> None:
        if row < 0:
            return
        entry = self.nav.item(row)
        dest_id = str(entry.data(Qt.ItemDataRole.UserRole))
        self._show_destination(dest_id)

    def _show_destination(self, dest_id: str) -> None:
        self.current_destination = dest_id
        page = self.pages[dest_id]
        self.stack.setCurrentIndex(self._page_index[dest_id])
        if dest_id not in self._loaded:
            self.load_destination(dest_id)

    def refresh_current(self) -> None:
        self._loaded.discard(self.current_destination)
        self.load_destination(self.current_destination)

    def load_destination(self, dest_id: str) -> None:
        page = self.pages[dest_id]
        page.show_loading()
        self.statusBar().showMessage(f"{page.title_label.text()}: loading…")

        def finish(view: Any) -> None:
            if not isinstance(view, Mapping):
                view = {
                    **loading_view(dest_id),
                    "state": "error",
                    "state_label": "Error",
                    "error_message": str(view),
                    "status_text": f"{dest_id}: Error",
                }
            page.set_view(view, reset_controls=True)
            self._loaded.add(dest_id)
            self.statusBar().showMessage(str(view.get("status_text") or "Ready"), 5000)

        if not self.async_load:
            finish(self.controller.destination(dest_id))
            return
        self._submit(lambda: self.controller.destination(dest_id), finish)

    def _submit(self, fn: Callable[[], Any], on_done: Callable[[Any], None]) -> None:
        task = _CallTask(fn)
        self._active_tasks.add(task)

        def completed(result: Any) -> None:
            self._active_tasks.discard(task)
            on_done(result)

        task.signals.done.connect(completed)
        self._pool.start(task)

    def wait_for_idle(self, timeout_ms: int = 10000) -> bool:
        """Process events until background controller calls finish (used by tests)."""
        from PySide6.QtCore import QCoreApplication, QElapsedTimer

        timer = QElapsedTimer()
        timer.start()
        while self._active_tasks and timer.elapsed() < timeout_ms:
            QCoreApplication.processEvents()
            self._pool.waitForDone(20)
        QCoreApplication.processEvents()
        return not self._active_tasks

    # -- actions ---------------------------------------------------------------

    def _action_requested(self, action_id: str, payload: Any) -> None:
        if action_id and not (isinstance(payload, Mapping) and payload.get("cancelled")):
            self.perform_action(action_id, dict(payload or {}))

    def perform_action(self, action_id: str, payload: Mapping[str, Any] | None = None, *, reason: str = "") -> dict[str, Any]:
        """Run one action through the controller, then reload the current workspace."""
        result = self.controller.perform_action(action_id, dict(payload or {}), reason=reason)
        self.last_action_result = result
        self.statusBar().showMessage(str(result.get("message") or ""), 8000)
        self._loaded.discard(self.current_destination)
        self.load_destination(self.current_destination)
        return result


def check_payload(controller: DesktopController | None = None) -> dict[str, Any]:
    """Deterministic description of the desktop shell used by ``--check`` and the evaluation."""
    return {
        "app": APP_TITLE,
        "pyside_version": PYSIDE_VERSION,
        "destinations": [dict(destination) for destination in DESTINATIONS],
        "actions": sorted(ACTION_SPECS),
        "workspaces": [str(entry.get("id") or "") for entry in controller.destinations()]
        if controller is not None
        else [],
    }


def main(argv: list[str] | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(prog="lexbrief-desktop", description=APP_TITLE)
    parser.add_argument("--workspace", default="autopilot", help="Destination id to open first.")
    parser.add_argument("--check", action="store_true", help="Print the shell description as JSON and exit.")
    parser.add_argument("--sync", action="store_true", help="Load workspaces synchronously (debugging).")
    known, _ = parser.parse_known_args(args_list)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName(APP_TITLE)
    if known.check:
        import json

        payload = check_payload()
        payload["qt_platform"] = app.platformName()
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    from lexbrief.config import Settings
    from lexbrief.storage.repo import connect

    settings = Settings.from_env()
    connection = connect(settings.database_file)
    try:
        controller = DesktopController(connection, settings)
        window = MainWindow(controller, async_load=not known.sync, start=known.workspace)
        window.show()
        return int(app.exec())
    finally:
        connection.close()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
