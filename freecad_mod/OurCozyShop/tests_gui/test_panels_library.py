"""Offscreen panel tests backed by the supplied JSON fixtures."""

import copy
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from panels import library, plugins_screen

QtCore = library.QtCore
QtWidgets = library.QtWidgets
CONTEXT = Path(__file__).resolve().parents[3] / "tests" / "data" / "ctx"


class FakeClient:
    def __init__(self):
        self.data = {}
        for kind in ("machines", "tools", "feeds", "materials", "posts", "plugins"):
            with (CONTEXT / f"{kind}.json").open(encoding="utf-8") as stream:
                self.data[kind] = json.load(stream)
        self.calls = []
        self.failures = {}
        self.install_result = {"warnings": []}

    def _record(self, command, **kwargs):
        self.calls.append((command, copy.deepcopy(kwargs)))
        if command in self.failures:
            raise RuntimeError(self.failures[command])

    def library(self, *, kind):
        self._record("library", kind=kind)
        return copy.deepcopy(self.data[kind])

    def set_tool(self, *, number, **changes):
        self._record("set_tool", number=number, **changes)
        tool = next(item for item in self.data["tools"] if item["number"] == number)
        for field, value in changes.items():
            tool["notes" if field == "note" else field] = value
        return copy.deepcopy(tool)

    def set_feed(self, *, tool, material, op, **changes):
        self._record("set_feed", tool=tool, material=material, op=op, **changes)
        entry = self.data["feeds"][f"T{tool}|{material}|{op}"]
        entry.update(changes)
        entry["source"] = "joe"
        return copy.deepcopy(entry)

    def plugins(self):
        self._record("plugins")
        return copy.deepcopy(self.data["plugins"])

    def set_plugin_enabled(self, *, name, enabled):
        self._record("set_plugin_enabled", name=name, enabled=enabled)
        self.data["plugins"][name]["enabled"] = enabled
        return copy.deepcopy(self.data["plugins"][name])

    def install_plugin(self, *, source):
        self._record("install_plugin", source=source)
        return copy.deepcopy(self.install_result)


class PanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        self.client = FakeClient()
        self.dialogs = []
        self.warning_patch = patch.object(QtWidgets.QMessageBox, "warning")
        self.warning = self.warning_patch.start()
        self.addCleanup(self.warning_patch.stop)

    def tearDown(self):
        for dialog in self.dialogs:
            dialog.close()
            dialog.deleteLater()
        QtCore.QCoreApplication.sendPostedEvents(
            None, QtCore.QEvent.DeferredDelete
        )
        self.app.processEvents()

    def make_dialog(self, plugins=False):
        factory = plugins_screen.open_plugins if plugins else library.open_library
        dialog = factory(self.client)
        self.dialogs.append(dialog)
        self.assertFalse(dialog.isVisible())
        return dialog

    def table(self, dialog, name):
        table = dialog.findChild(QtWidgets.QTableWidget, name)
        self.assertIsNotNone(table)
        return table

    def calls(self, command):
        return [kwargs for name, kwargs in self.client.calls if name == command]

    def test_tools_count_sort_and_dimensions(self):
        dialog = self.make_dialog()
        self.assertEqual(dialog.windowTitle(), "Bois D'Arc Design - Shop Libraries")
        self.assertEqual((dialog.width(), dialog.height()), (1100, 650))
        tabs = dialog.findChild(QtWidgets.QTabWidget)
        self.assertEqual(
            [tabs.tabText(i) for i in range(tabs.count())],
            ["Machines", "Tools", "Feeds", "Materials", "Posts"]
        )
        table = self.table(dialog, "tools_table")
        expected = sorted(self.client.data["tools"], key=lambda tool: tool["number"])
        self.assertEqual(table.rowCount(), len(expected))
        for row, tool in enumerate(expected):
            self.assertEqual(table.item(row, 0).text(), str(tool["number"]))
            value = tool["dia_in"]
            self.assertEqual(
                table.item(row, 5).text(), "" if value is None else f"{value:.4f}"
            )
            self.assertFalse(table.item(row, 5).flags() & QtCore.Qt.ItemIsEditable)
        self.assertEqual(self.calls("set_tool"), [])
        self.assertEqual(self.calls("set_feed"), [])

    def test_search_e218(self):
        # The supplied sample has no E218; add one only for this test.
        tool = copy.deepcopy(self.client.data["tools"][0])
        tool.update(number=999, model="E218", shop_id="TEST-E218")
        self.client.data["tools"].append(tool)
        dialog = self.make_dialog()
        table = self.table(dialog, "tools_table")
        search = dialog.findChild(QtWidgets.QLineEdit, "tools_search")
        search.setText("E218")
        visible = [row for row in range(table.rowCount()) if not table.isRowHidden(row)]
        self.assertEqual(len(visible), 1)
        self.assertEqual(table.item(visible[0], 3).text(), "E218")
        search.setText("e218")
        self.assertEqual(
            sum(not table.isRowHidden(row) for row in range(table.rowCount())), 1
        )
        search.clear()
        self.assertTrue(all(not table.isRowHidden(row) for row in range(table.rowCount())))

    def test_tool_note_edit_preserves_unknown_dimensions(self):
        dialog = self.make_dialog()
        table = self.table(dialog, "tools_table")
        row = next(row for row in range(table.rowCount()) if not table.item(row, 5).text())
        number = int(table.item(row, 0).text())
        table.cellDoubleClicked.emit(row, 0)
        editor = dialog.findChild(QtWidgets.QDialog, "tool_editor")
        editor.findChild(QtWidgets.QLineEdit, "note").setText("Updated note")
        buttons = editor.findChild(QtWidgets.QDialogButtonBox)
        buttons.button(QtWidgets.QDialogButtonBox.Ok).click()
        self.assertEqual(self.calls("set_tool"), [{"number": number, "note": "Updated note"}])
        self.assertEqual(table.item(row, 9).text(), "Updated note")
        self.assertEqual(table.item(row, 5).text(), "")

    def test_feed_edits_send_identity_and_only_changed_field(self):
        dialog = self.make_dialog()
        table = self.table(dialog, "feeds_table")
        tool = int(table.item(0, 0).text()[1:])
        material, operation = table.item(0, 1).text(), table.item(0, 2).text()
        for column, field, value in (
            (3, "feed", 123.5), (4, "plunge", 22.5),
            (5, "depth_per_pass", 0.2), (6, "stepover", 0.1), (7, "rpm", 17000.0)
        ):
            with self.subTest(field=field):
                before = len(self.calls("set_feed"))
                table.item(0, column).setText(str(value))
                self.assertEqual(len(self.calls("set_feed")), before + 1)
                self.assertEqual(self.calls("set_feed")[-1], {
                    "tool": tool, "material": material, "op": operation, field: value
                })
                self.assertIsInstance(self.calls("set_feed")[-1][field], float)
                self.assertEqual(table.item(0, column).text(), f"{value:.4f}")
                self.assertEqual(table.item(0, 8).text(), "joe")

    def test_existing_joe_source_has_tooltip_and_color(self):
        key = sorted(self.client.data["feeds"])[0]
        self.client.data["feeds"][key]["source"] = "joe"
        table = self.table(self.make_dialog(), "feeds_table")
        self.assertEqual(table.item(0, 8).toolTip(), "Joe's own feed - always wins")
        self.assertEqual(table.item(0, 8).background().color().name(), "#3a2a1a")

    def test_failed_feed_edit_restores_value(self):
        dialog = self.make_dialog()
        table = self.table(dialog, "feeds_table")
        original = table.item(0, 3).text()
        self.client.failures["set_feed"] = "Feed is locked"
        table.item(0, 3).setText("123.5")
        self.assertEqual(table.item(0, 3).text(), original)
        self.assertEqual(len(self.calls("set_feed")), 1)
        self.warning.assert_called_once_with(dialog, "Bois D'Arc Design", "Feed is locked")

    def test_invalid_feed_does_not_call_engine(self):
        table = self.table(self.make_dialog(), "feeds_table")
        original = table.item(0, 3).text()
        for value in ("invalid", "nan", "inf"):
            table.item(0, 3).setText(value)
            self.assertEqual(table.item(0, 3).text(), original)
        self.assertEqual(self.calls("set_feed"), [])
        self.assertEqual(self.warning.call_count, 3)

    def test_plugins_count_toggle_and_broken_checkbox(self):
        self.client.data["plugins"]["broken"] = {
            "ok": False, "enabled": False, "errors": ["Missing manifest"],
            "warnings": ["Needs repair"]
        }
        dialog = self.make_dialog(plugins=True)
        self.assertEqual(dialog.windowTitle(), "Bois D'Arc Design - Plugins")
        self.assertEqual((dialog.width(), dialog.height()), (900, 500))
        table = self.table(dialog, "plugins_table")
        self.assertEqual(table.rowCount(), len(self.client.data["plugins"]))
        self.assertEqual(self.calls("set_plugin_enabled"), [])
        rows = {table.item(row, 1).text(): row for row in range(table.rowCount())}
        broken = table.item(rows["broken"], 0)
        self.assertFalse(broken.flags() & QtCore.Qt.ItemIsEnabled)
        self.assertEqual(table.item(rows["broken"], 6).text(),
                         "BROKEN: Missing manifest / warning: Needs repair")
        checkbox = table.item(rows["cozycheck"], 0)
        self.assertTrue(checkbox.flags() & QtCore.Qt.ItemIsUserCheckable)
        checkbox.setCheckState(QtCore.Qt.Unchecked)
        self.assertEqual(self.calls("set_plugin_enabled"),
                         [{"name": "cozycheck", "enabled": False}])

    def test_failed_plugin_toggle_restores_checkbox(self):
        dialog = self.make_dialog(plugins=True)
        table = self.table(dialog, "plugins_table")
        self.client.failures["set_plugin_enabled"] = "Plugin is busy"
        table.item(0, 0).setCheckState(QtCore.Qt.Unchecked)
        self.assertEqual(table.item(0, 0).checkState(), QtCore.Qt.Checked)
        self.assertEqual(len(self.calls("set_plugin_enabled")), 1)
        self.warning.assert_called_once_with(dialog, "Bois D'Arc Design", "Plugin is busy")

    def test_install_folder_zip_warnings_refresh_and_cancel(self):
        dialog = self.make_dialog(plugins=True)
        self.client.install_result = {"warnings": ["Review permissions"]}
        with patch.object(QtWidgets.QFileDialog, "getExistingDirectory",
                          return_value="C:/test/plugin"):
            dialog.findChild(QtWidgets.QPushButton, "install_folder").click()
        with patch.object(QtWidgets.QFileDialog, "getOpenFileName",
                          return_value=("C:/test/plugin.zip", "ZIP archives (*.zip)")):
            dialog.findChild(QtWidgets.QPushButton, "install_zip").click()
        with patch.object(QtWidgets.QFileDialog, "getExistingDirectory", return_value=""):
            dialog.findChild(QtWidgets.QPushButton, "install_folder").click()
        self.assertEqual(self.calls("install_plugin"),
                         [{"source": "C:/test/plugin"}, {"source": "C:/test/plugin.zip"}])
        self.assertEqual(len(self.calls("plugins")), 3)
        self.assertEqual(self.warning.call_count, 2)
        self.warning.assert_called_with(dialog, "Bois D'Arc Design", "Review permissions")


if __name__ == "__main__":
    unittest.main()
