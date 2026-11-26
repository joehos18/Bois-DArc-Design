import os

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import copy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

try:
    from PySide import QtCore, QtGui, QtWidgets
except ImportError:
    from PySide6 import QtCore, QtGui, QtWidgets

from panels.browser import BrowserTree, KIND_ROLE, PATH_ROLE
from panels.timeline import Timeline
from panels.pie import PieMenu, install_right_drag


# Expected layout: context/*.json alongside the out/ directory.
CONTEXT = Path(__file__).resolve().parents[3] / "tests" / "data" / "ctx"
APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def load_context(name):
    with (CONTEXT / name).open(encoding="utf-8") as source:
        return json.load(source)


def walk(item):
    yield item
    for index in range(item.childCount()):
        yield from walk(item.child(index))


def effectively_visible(item):
    while item is not None:
        if item.isHidden():
            return False
        item = item.parent()
    return True


def mouse_event(event_type, widget, position, button, buttons):
    return QtGui.QMouseEvent(
        event_type,
        QtCore.QPointF(position),
        QtCore.QPointF(widget.mapToGlobal(position)),
        button,
        buttons,
        QtCore.Qt.KeyboardModifier.NoModifier,
    )


class WidgetTest(unittest.TestCase):
    def setUp(self):
        self.widgets = []

    def keep(self, widget):
        self.widgets.append(widget)
        return widget

    def tearDown(self):
        for widget in reversed(self.widgets):
            widget.close()
            widget.deleteLater()
        APP.processEvents()
        QtCore.QCoreApplication.sendPostedEvents(
            None, QtCore.QEvent.Type.DeferredDelete
        )


class BrowserTests(WidgetTest):
    def setUp(self):
        super().setUp()
        self.visible_calls = []
        self.isolate_calls = []
        self.select_calls = []
        self.browser = self.keep(
            BrowserTree(
                on_visible=lambda path, visible: self.visible_calls.append(
                    (path, visible)
                ),
                on_isolate=self.isolate_calls.append,
                on_select=self.select_calls.append,
            )
        )
        self.data = load_context("tree.json")
        self.browser.set_tree(self.data)

    def parts(self):
        root = self.browser.tree.invisibleRootItem()
        return [
            item for item in walk(root)
            if item.data(0, KIND_ROLE) == "part"
        ]

    def part(self, name):
        return next(item for item in self.parts() if item.text(0) == name)

    def test_five_parts_and_details(self):
        self.assertEqual(
            {item.text(0) for item in self.parts()},
            {"stile_L", "stile_R", "rail_bot", "rail_top", "panel"},
        )
        self.assertEqual(self.visible_calls, [])
        self.assertEqual(self.part("stile_L").text(1), "LEFT, linked")
        self.assertEqual(self.part("rail_top").text(1), "mirror z, linked")
        self.assertEqual(self.part("panel").text(1), "")

        names = [item.text(0) for item in walk(self.part("stile_L"))]
        self.assertIn("Bodies (1)", names)
        self.assertIn("Tools (3)", names)
        self.assertIn("Shop", names)

        root = self.browser.tree.topLevelItem(0)
        joints = next(
            root.child(i) for i in range(root.childCount())
            if root.child(i).text(0) == "Joints (5)"
        )
        self.assertEqual(joints.child(0).text(0), "rail_bot - stile_L: M&T")
        for item in walk(root):
            if item.data(0, KIND_ROLE) in ("assembly", "part"):
                self.assertEqual(
                    item.checkState(0), QtCore.Qt.CheckState.Checked
                )

    def test_search_and_clear(self):
        self.browser.search.setText("STILE")
        self.assertEqual(
            {item.text(0) for item in self.parts()
             if effectively_visible(item)},
            {"stile_L", "stile_R"},
        )
        self.assertFalse(self.browser.tree.topLevelItem(0).isHidden())
        self.browser.search.clear()
        self.assertEqual(
            sum(effectively_visible(item) for item in self.parts()), 5
        )

    def test_part_visibility(self):
        self.part("stile_L").setCheckState(
            0, QtCore.Qt.CheckState.Unchecked
        )
        self.assertEqual(self.visible_calls, [("door/stile_L", False)])

    def test_root_visibility_calls_all_parts_even_if_already_unchecked(self):
        self.part("stile_L").setCheckState(
            0, QtCore.Qt.CheckState.Unchecked
        )
        self.visible_calls.clear()
        root = self.browser.tree.topLevelItem(0)
        root.setCheckState(0, QtCore.Qt.CheckState.Unchecked)
        self.assertCountEqual(
            self.visible_calls,
            [(item.data(0, PATH_ROLE), False) for item in self.parts()],
        )
        self.assertEqual(len(self.visible_calls), 5)
        self.assertTrue(all(
            item.checkState(0) == QtCore.Qt.CheckState.Unchecked
            for item in self.parts()
        ))

    def test_nested_assembly_cascade(self):
        nested = {
            "name": "outer",
            "path": "outer",
            "kind": "assembly",
            "children": [copy.deepcopy(self.data)],
        }
        self.browser.set_tree(nested)
        self.browser.tree.topLevelItem(0).setCheckState(
            0, QtCore.Qt.CheckState.Unchecked
        )
        self.assertEqual(len(self.visible_calls), 5)
        self.assertTrue(all(
            path.startswith("door/") and visible is False
            for path, visible in self.visible_calls
        ))

    def test_isolate_show_all_and_select(self):
        part = self.part("stile_L")
        self.browser.tree.setCurrentItem(part)
        self.assertEqual(self.select_calls, ["door/stile_L"])

        menu = self.browser._make_context_menu(part)
        actions = {action.text(): action for action in menu.actions()}
        actions["Isolate"].trigger()
        self.assertEqual(self.isolate_calls, ["door/stile_L"])

        self.browser.tree.topLevelItem(0).setCheckState(
            0, QtCore.Qt.CheckState.Unchecked
        )
        actions["Show all"].trigger()
        self.assertEqual(self.isolate_calls, ["door/stile_L", None])
        self.assertTrue(all(
            item.checkState(0) == QtCore.Qt.CheckState.Checked
            for item in self.parts()
        ))


class TimelineTests(WidgetTest):
    def setUp(self):
        super().setUp()
        self.restores = []
        self.timeline = self.keep(Timeline(self.restores.append))
        self.versions = load_context("versions.json")
        self.history = load_context("history.json")

    def add_newer_version(self):
        newest = max(self.versions, key=lambda row: row["version"])
        return self.versions + [{
            "version": newest["version"] + 1,
            "hash": "f" * 64,
            "saved": newest["saved"] + 60,
        }]

    def test_fixture_chips_and_tooltip(self):
        self.timeline.set_history(self.versions, self.history)
        self.assertEqual(len(self.timeline.buttons), len(self.versions))
        self.assertTrue(self.timeline.buttons[-1].isChecked())
        self.assertTrue(
            self.timeline.buttons[0].toolTip().endswith(
                " - create by Rowan"
            )
        )
        self.assertEqual(self.timeline.sizeHint().height(), 64)

    def test_older_version_restore_yes(self):
        versions = self.add_newer_version()
        self.timeline.set_history(list(reversed(versions)), self.history)
        number = min(row["version"] for row in versions)
        with patch.object(
            QtWidgets.QMessageBox,
            "question",
            return_value=QtWidgets.QMessageBox.StandardButton.Yes,
        ) as question:
            self.timeline.buttons[0].click()

        self.assertEqual(self.restores, [number])
        question.assert_called_once_with(
            self.timeline,
            "Roll back",
            f"Go back to v{number}? A NEW version is made; nothing is lost.",
        )
        self.assertTrue(self.timeline.buttons[-1].isChecked())
        self.assertFalse(self.timeline.buttons[0].isChecked())
        self.assertNotIn(" - ", self.timeline.buttons[-1].toolTip())

    def test_no_and_current_version_do_not_restore(self):
        self.timeline.set_history(self.add_newer_version(), self.history)
        with patch.object(
            QtWidgets.QMessageBox,
            "question",
            return_value=QtWidgets.QMessageBox.StandardButton.No,
        ) as question:
            self.timeline.buttons[0].click()
            self.timeline.buttons[-1].click()
        self.assertEqual(question.call_count, 1)
        self.assertEqual(self.restores, [])
        self.assertTrue(self.timeline.buttons[-1].isChecked())

    def test_replacing_history_and_empty_history(self):
        self.timeline.set_history(self.add_newer_version(), self.history)
        self.timeline.set_history(self.versions, self.history)
        self.assertEqual(len(self.timeline.buttons), len(self.versions))
        self.timeline.set_history([], [])
        self.assertEqual(self.timeline.buttons, [])


class PieTests(WidgetTest):
    def setUp(self):
        super().setUp()
        self.calls = []
        self.items = [
            (f"Item {number}", lambda n=number: self.calls.append(n))
            for number in range(1, 7)
        ]

    def open_pie(self):
        pie = self.keep(PieMenu(self.items))
        pie.popup(QtCore.QPoint(400, 400))
        APP.processEvents()
        return pie

    @staticmethod
    def send_key(widget, key, text=""):
        event = QtGui.QKeyEvent(
            QtCore.QEvent.Type.KeyPress,
            key,
            QtCore.Qt.KeyboardModifier.NoModifier,
            text,
        )
        QtWidgets.QApplication.sendEvent(widget, event)

    def test_key_three_runs_once(self):
        pie = self.open_pie()
        self.assertEqual(len(pie.items), 6)
        self.send_key(pie, QtCore.Qt.Key.Key_3, "3")
        self.send_key(pie, QtCore.Qt.Key.Key_3, "3")
        self.assertEqual(self.calls, [3])
        self.assertFalse(pie.isVisible())

    def test_escape_runs_nothing(self):
        pie = self.open_pie()
        self.send_key(pie, QtCore.Qt.Key.Key_Escape)
        self.assertEqual(self.calls, [])
        self.assertFalse(pie.isVisible())

    def test_press_and_release_run_once(self):
        pie = self.open_pie()
        position = QtCore.QPoint(130, 50)
        for event_type, buttons in (
            (QtCore.QEvent.Type.MouseButtonPress,
             QtCore.Qt.MouseButton.LeftButton),
            (QtCore.QEvent.Type.MouseButtonRelease,
             QtCore.Qt.MouseButton.NoButton),
        ):
            event = mouse_event(
                event_type, pie, position,
                QtCore.Qt.MouseButton.LeftButton, buttons,
            )
            QtWidgets.QApplication.sendEvent(pie, event)
        self.assertEqual(self.calls, [1])

    def test_center_cancels(self):
        pie = self.open_pie()
        event = mouse_event(
            QtCore.QEvent.Type.MouseButtonRelease,
            pie,
            QtCore.QPoint(130, 130),
            QtCore.Qt.MouseButton.RightButton,
            QtCore.Qt.MouseButton.NoButton,
        )
        QtWidgets.QApplication.sendEvent(pie, event)
        self.assertEqual(self.calls, [])
        self.assertFalse(pie.isVisible())

    def test_release_alone_selects_wedge(self):
        pie = self.open_pie()
        event = mouse_event(
            QtCore.QEvent.Type.MouseButtonRelease,
            pie,
            QtCore.QPoint(130, 50),
            QtCore.Qt.MouseButton.RightButton,
            QtCore.Qt.MouseButton.NoButton,
        )
        QtWidgets.QApplication.sendEvent(pie, event)
        self.assertEqual(self.calls, [1])

    def test_quick_right_click_passes_through(self):
        widget = self.keep(QtWidgets.QWidget())
        handler = install_right_drag(widget, lambda: self.items)
        position = QtCore.QPoint(20, 20)
        press = mouse_event(
            QtCore.QEvent.Type.MouseButtonPress, widget, position,
            QtCore.Qt.MouseButton.RightButton,
            QtCore.Qt.MouseButton.RightButton,
        )
        release = mouse_event(
            QtCore.QEvent.Type.MouseButtonRelease, widget, position,
            QtCore.Qt.MouseButton.RightButton,
            QtCore.Qt.MouseButton.NoButton,
        )
        self.assertFalse(handler.eventFilter(widget, press))
        self.assertTrue(handler._timer.isActive())
        self.assertFalse(handler.eventFilter(widget, release))
        self.assertFalse(handler._timer.isActive())
        self.assertIsNone(handler._pie)

        context = QtGui.QContextMenuEvent(
            QtGui.QContextMenuEvent.Reason.Mouse,
            position,
            widget.mapToGlobal(position),
        )
        self.assertFalse(handler.eventFilter(widget, context))

    def test_right_drag_opens_pie(self):
        widget = self.keep(QtWidgets.QWidget())
        widget.resize(300, 300)
        widget.show()
        APP.processEvents()
        handler = install_right_drag(widget, lambda: self.items)

        press = mouse_event(
            QtCore.QEvent.Type.MouseButtonPress,
            widget, QtCore.QPoint(20, 20),
            QtCore.Qt.MouseButton.RightButton,
            QtCore.Qt.MouseButton.RightButton,
        )
        handler.eventFilter(widget, press)

        move = mouse_event(
            QtCore.QEvent.Type.MouseMove,
            widget, QtCore.QPoint(33, 20),
            QtCore.Qt.MouseButton.NoButton,
            QtCore.Qt.MouseButton.RightButton,
        )
        self.assertTrue(handler.eventFilter(widget, move))
        self.assertIsNotNone(handler._pie)
        self.assertTrue(handler._pie.isVisible())
        self.assertFalse(handler._timer.isActive())
        self.assertEqual(
            handler._pie.mapToGlobal(QtCore.QPoint(130, 130)),
            widget.mapToGlobal(QtCore.QPoint(33, 20)),
        )

    def test_hold_timeout_opens_pie(self):
        widget = self.keep(QtWidgets.QWidget())
        handler = install_right_drag(widget, lambda: self.items, hold_ms=250)
        press = mouse_event(
            QtCore.QEvent.Type.MouseButtonPress,
            widget, QtCore.QPoint(20, 20),
            QtCore.Qt.MouseButton.RightButton,
            QtCore.Qt.MouseButton.RightButton,
        )
        handler.eventFilter(widget, press)
        self.assertEqual(handler._timer.interval(), 250)
        self.assertTrue(handler._timer.isActive())
        # Exercise timeout dispatch without a timing-sensitive sleep.
        handler._timer.timeout.emit()
        self.assertTrue(handler._pie.isVisible())
        self.assertFalse(handler._timer.isActive())


if __name__ == "__main__":
    unittest.main()
