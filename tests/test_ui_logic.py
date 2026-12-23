# vim: set fileencoding=utf-8 :
# vim: set et ts=4 sw=4:
'''
manapak is a desktop application for checking and applying Flatpak updates based on ManaTools AUI python

License: GPLv3

Author:  Angelo Naselli <anaselli@linux.it>

@package manapak
'''
from __future__ import annotations

import queue
from types import SimpleNamespace

import manapak.app as app_module
import manapak.ui as ui_module
from manapak.flatpak_api import FlatpakAppDetails
from manapak.ui import ApplicationInformationDialog, ManapakDialog


class _FakeItem:
    def __init__(self, text: str):
        self._text = text

    def label(self):
        return self._text


class _FakeCombo:
    def __init__(self, text: str):
        self._item = _FakeItem(text)

    def selectedItem(self):
        return self._item


class _FakeRow:
    def __init__(self, app_id: str):
        self._app_id = app_id

    def label(self, index: int):
        return self._app_id if index == 0 else ""


class _FakeTable:
    def __init__(self, app_id: str | None):
        self._row = _FakeRow(app_id) if app_id else None

    def selectedItem(self):
        return self._row


class _FakeUpdateTable:
    def __init__(self):
        self.rows = []

    def deleteAllItems(self):
        self.rows.clear()

    def addItem(self, item):
        self.rows.append(item)


def test_selected_updatable_app_ids_filters_non_updatable():
    dialog = object.__new__(ManapakDialog)
    dialog._update_ids = {"org.example.One", "org.example.Three"}
    dialog._selected_app_ids = lambda: ["org.example.One", "org.example.Two"]

    assert dialog._selected_updatable_app_ids() == ["org.example.One"]


def test_selected_view_mode_reads_combo_label():
    dialog = object.__new__(ManapakDialog)
    dialog._view_mode_combo = _FakeCombo(ui_module._("All applications"))

    assert dialog._selected_view_mode() == "all"


def test_updatable_text_depends_on_update_set():
    dialog = object.__new__(ManapakDialog)
    dialog._update_ids = {"org.example.One"}

    assert dialog._updatable_text("org.example.One") == ui_module._("Yes")
    assert dialog._updatable_text("org.example.Two") == ui_module._("No")


def test_collect_update_targets_sorted():
    dialog = object.__new__(ManapakDialog)
    dialog._update_ids = {"org.example.B", "org.example.A"}

    assert dialog._collect_update_targets() == ["org.example.A", "org.example.B"]


def test_selected_app_id_reads_current_table_row():
    dialog = object.__new__(ManapakDialog)
    dialog._apps_table = _FakeTable("org.example.App")

    assert dialog._selected_app_id() == "org.example.App"


def test_format_app_information_uses_safe_readable_markup():
    details = FlatpakAppDetails(
        app_id="org.example.<App>",
        installed_version="1.0",
        branch="stable",
        arch="x86_64",
        origin="flathub",
        runtime="org.freedesktop.Platform/x86_64/26.08",
        sdk="org.freedesktop.Sdk/x86_64/26.08",
        base="n/a",
        installed_commit="old-commit",
        available_commit="new-commit",
        update_available=True,
    )

    markup = ManapakDialog._format_app_information(details)

    assert "<p><b>" in markup
    assert "org.example.&lt;App&gt;" in markup
    assert "org.freedesktop.Platform/x86_64/26.08" in markup


def test_information_dialog_close_only_exits_popup_loop():
    dialog = object.__new__(ApplicationInformationDialog)
    called = []
    dialog.ExitLoop = lambda: called.append("closed")

    dialog._close()

    assert called == ["closed"]


def test_show_error_once_suppresses_duplicate_popups(monkeypatch):
    dialog = object.__new__(ManapakDialog)
    dialog._reported_errors = set()
    calls = []
    monkeypatch.setattr(ui_module.ui_common, "warningMsgBox", lambda info: calls.append(info))

    dialog._show_error_once("same failure")
    dialog._show_error_once("same failure")

    assert len(calls) == 1


def test_about_uses_manapak_metadata_and_restores_host_metadata(monkeypatch):
    class FakeApp:
        application_name = "Host application"
        version = "host-version"
        license = "host-license"
        description = "Host description"
        authors = "Host authors"
        credits = "Host credits"
        information = "Host information"
        logo = "host-logo"

        def __init__(self):
            self.icon = "host-icon"

        def applicationIcon(self):
            return self.icon

        def setApplicationIcon(self, icon):
            self.icon = icon

    app = FakeApp()
    monkeypatch.setattr(ui_module.MUI.YUI, "app", lambda: app)
    monkeypatch.setattr(app_module.MUI.YUI, "backend_name", lambda: "qt", raising=False)
    about_metadata = {}

    def show_about(**kwargs):
        about_metadata.update(
            {field: getattr(app, field) for field in (
                "application_name",
                "version",
                "license",
                "description",
                "authors",
                "credits",
                "information",
                "logo",
            )}
        )
        about_metadata["icon"] = app.icon

    monkeypatch.setattr(ui_module.ui_common, "AboutDialog", show_about)

    dialog = object.__new__(ManapakDialog)
    dialog._on_about()

    assert about_metadata["application_name"] == app_module._(app_module.APP_DISPLAY_NAME)
    assert about_metadata["credits"] == ""
    assert about_metadata["logo"] == app_module.APP_ICON_PATH
    assert about_metadata["icon"] == app_module.APP_ICON_NAME
    assert "python-manatools:" in about_metadata["information"]
    assert app.application_name == "Host application"
    assert app.credits == "Host credits"
    assert app.logo == "host-logo"
    assert app.icon == "host-icon"


def test_update_failure_refreshes_catalog_before_error_is_queued():
    remaining_update = SimpleNamespace(app_id="org.example.Remaining")

    class FakeManager:
        def update_app(self, app_id, status_callback=None):
            raise RuntimeError("transaction failed")

        def get_installed_apps(self):
            return [SimpleNamespace(app_id="org.example.Installed")]

        def check_updates(self):
            return [remaining_update]

    dialog = object.__new__(ManapakDialog)
    dialog._queue = queue.Queue()
    dialog._stop_event = SimpleNamespace(is_set=lambda: False)
    dialog._manager = FakeManager()

    dialog._thread_entry(
        "update_selected",
        dialog._worker_update_selected,
        (["org.example.Failed"],),
    )
    events = []
    while not dialog._queue.empty():
        events.append(dialog._queue.get_nowait())

    catalog_index = next(i for i, event in enumerate(events) if event["type"] == "catalog_data")
    error_index = next(i for i, event in enumerate(events) if event["type"] == "error")
    assert catalog_index < error_index
    assert events[catalog_index]["installed_apps"][0].app_id == "org.example.Installed"
    assert events[catalog_index]["update_apps"] == [remaining_update]


def test_update_and_catalog_refresh_failures_report_both_errors():
    class FakeManager:
        def update_app(self, app_id, status_callback=None):
            raise RuntimeError("transaction failed")

        def get_installed_apps(self):
            raise RuntimeError("catalog unavailable")

    dialog = object.__new__(ManapakDialog)
    dialog._queue = queue.Queue()
    dialog._stop_event = SimpleNamespace(is_set=lambda: False)
    dialog._manager = FakeManager()

    dialog._thread_entry(
        "update_selected",
        dialog._worker_update_selected,
        (["org.example.Failed"],),
    )
    events = []
    while not dialog._queue.empty():
        events.append(dialog._queue.get_nowait())

    unavailable_index = next(i for i, event in enumerate(events) if event["type"] == "catalog_unavailable")
    error_index = next(i for i, event in enumerate(events) if event["type"] == "error")
    assert unavailable_index < error_index
    assert "transaction failed" in events[error_index]["message"]
    assert "catalog unavailable" in events[error_index]["message"]


def test_catalog_refresh_failure_invalidates_stale_rows():
    dialog = object.__new__(ManapakDialog)
    dialog._installed_rows = [SimpleNamespace(app_id="org.example.Old")]
    dialog._update_rows = [SimpleNamespace(app_id="org.example.Old")]
    dialog._update_ids = {"org.example.Old"}
    dialog._show_updates_only = True
    dialog._apps_table = _FakeUpdateTable()
    dialog._update_button = SimpleNamespace(setEnabled=lambda enabled: None)
    dialog._pending_tasks = 0
    dialog._append_log = lambda message: None
    dialog._fill_table = lambda rows: dialog._apps_table.rows.extend(rows)

    dialog._invalidate_catalog("catalog refresh failed")

    assert dialog._installed_rows == []
    assert dialog._update_rows == []
    assert dialog._update_ids == set()
    assert dialog._current_rows == []
