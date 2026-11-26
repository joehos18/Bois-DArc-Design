"""Run with FreeCAD's Python; no engine service is needed."""

import os

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import copy
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest

OUT = Path(__file__).resolve().parents[1]
ROOT = OUT.parent
sys.path.insert(0, str(OUT))

try:
    from PySide import QtCore, QtGui, QtWidgets
except ImportError:
    from PySide6 import QtCore, QtGui, QtWidgets

from panels.relief_library import ReliefLibrary
from panels.relief_tools import ReliefTools
from panels.cozy_create import CozyCreate


class FakeClient:
    def __init__(self, directory):
        fixture = (OUT.parent.parent / "tests" / "data" / "ctx") / "relief_library.json"
        self.library = json.loads(fixture.read_text(encoding="utf-8"))
        self.png = str(Path(directory) / "preview.png")
        image = QtGui.QImage(8, 8, QtGui.QImage.Format_ARGB32)
        image.fill(QtGui.QColor("gray"))
        if not image.save(self.png, "PNG"):
            raise RuntimeError("Could not save the test PNG.")
        self.library[0]["thumb"] = self.png
        self.library[1]["thumb"] = None
        self.calls = []
        self.threads = []
        self.history = []
        self.ticks = 0
        self.cancelled = False
        self.fail_thumb = False

    def record(self, command, **arguments):
        self.calls.append((command, arguments))
        self.threads.append(threading.get_ident())

    def relief_library(self, query="", limit=200):
        self.record("relief_library", query=query)
        query = query.casefold()
        matches = [
            entry for entry in self.library
            if query in (entry["name"] + " " + " ".join(entry["tags"])).casefold()
        ]
        return copy.deepcopy(matches[:limit])

    def relief_thumb(self, id):
        self.record("relief_thumb", id=id)
        if self.fail_thumb:
            raise RuntimeError("Thumbnail unavailable")
        return self.png

    def relief_place(self, **arguments):
        self.record("relief_place", **arguments)
        return {
            "slot": arguments["slot"], "asset": arguments["id"], "version": 1
        }

    def relief_slots(self, doc):
        self.record("relief_slots", doc=doc)
        return [{
            "slot": "door_field", "asset": "a1b2c3d4",
            "w_in": 3.6365, "h_in": 11.25, "depth_in": 0.1848,
            "history": copy.deepcopy(self.history),
        }]

    def relief_edit(self, **arguments):
        self.record("relief_edit", **arguments)
        self.history.append({"op": arguments["op"], "version": len(self.history) + 1})
        return {
            "slot": arguments["slot"], "asset": "edited",
            "version": len(self.history),
        }

    def relief_preview(self, **arguments):
        self.record("relief_preview", **arguments)
        return self.png

    def create_options(self):
        self.record("create_options")
        return [
            dict(engine="local", label="Local", cost_text="free",
                 local=True, allowed=True, why_not=""),
            dict(engine="hi3d", label="Hi3D", cost_text="1 Hi3D credit",
                 local=False, allowed=True, why_not=""),
            dict(engine="locked", label="Locked", cost_text="free",
                 local=True, allowed=False, why_not="Engine is unavailable"),
        ]

    def cozy_create(self, **arguments):
        self.record("cozy_create", **arguments)
        self.ticks = 0
        self.cancelled = False
        return "job-1"

    def job_status(self, job_id):
        self.record("job_status", job_id=job_id)
        self.ticks += 1
        if self.cancelled:
            return dict(status="cancelled", progress=0, step="Cancelled", error=None)
        if self.ticks == 1:
            return dict(status="running", progress=40, step="Building", error=None)
        return dict(
            status="done", progress=100, step="Complete", error=None,
            result=dict(
                id="new-relief", path=self.png, preview=self.png,
                gate={"pass": True, "notes": ["Ready to review"]},
            ),
        )

    def cancel(self, job_id):
        self.record("cancel", job_id=job_id)
        self.cancelled = True
        return {"status": "requested"}


class ReliefPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.client = FakeClient(self.directory.name)
        self.windows = []
        self.gui_thread = threading.get_ident()

    def wait_for(self, predicate, timeout=5):
        deadline = time.monotonic() + timeout
        while not predicate():
            if time.monotonic() >= deadline:
                self.fail("Timed out waiting for asynchronous panel work.")
            self.app.processEvents(QtCore.QEventLoop.AllEvents, 20)
            time.sleep(0.005)

    def panel(self, panel_type, **arguments):
        widget = panel_type(self.client, **arguments)
        self.windows.append(widget)
        widget.show()
        self.wait_for(lambda: not widget._calls.pending)
        return widget

    def settle(self, widget):
        self.wait_for(lambda: not widget._calls.pending)

    def tearDown(self):
        try:
            for widget in self.windows:
                if hasattr(widget, "timer"):
                    widget.timer.stop()
                self.settle(widget)
                if hasattr(widget, "timer"):
                    widget.timer.stop()
                widget.close()
                widget.deleteLater()
            self.app.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)
            self.assertNotIn(self.gui_thread, self.client.threads)
        finally:
            self.directory.cleanup()

    def test_library_items_and_search(self):
        widget = self.panel(ReliefLibrary)
        self.assertEqual(widget.items.count(), 2)
        self.assertIn(("relief_thumb", {"id": "e5f6a7b8"}), self.client.calls)
        self.assertFalse(widget.items.item(0).icon().isNull())
        self.assertFalse(widget.place_button.isEnabled())
        widget.search_box.setText("horse")
        widget.search_box.returnPressed.emit()
        self.settle(widget)
        self.assertIn(("relief_library", {"query": "horse"}), self.client.calls)
        self.assertEqual(widget.items.count(), 1)

    def test_library_place_and_double_click(self):
        widget = self.panel(ReliefLibrary, doc="Door", slot="door_field")
        placed = []
        widget.placed.connect(placed.append)
        self.assertFalse(widget.place_button.isEnabled())
        widget.items.setCurrentRow(0)
        self.assertTrue(widget.place_button.isEnabled())
        widget.place_button.click()
        self.wait_for(lambda: len(placed) == 1)
        self.assertIn(("relief_place", {
            "doc": "Door", "id": "a1b2c3d4", "slot": "door_field",
        }), self.client.calls)
        self.assertEqual(placed[0]["asset"], "a1b2c3d4")
        widget.items.itemDoubleClicked.emit(widget.items.item(1))
        self.wait_for(lambda: len(placed) == 2)
        self.assertEqual(placed[1]["asset"], "e5f6a7b8")

    def test_thumbnail_failure_uses_placeholder(self):
        self.client.fail_thumb = True
        widget = self.panel(ReliefLibrary)
        self.assertEqual(widget.items.count(), 2)
        self.assertFalse(widget.items.item(1).icon().isNull())

    def test_depth_and_mirror_refresh_history_and_preview(self):
        widget = self.panel(ReliefTools, doc="Door")
        widget.depth_factor.setValue(1.7)
        widget.depth_apply.click()
        self.settle(widget)
        self.assertIn(("relief_edit", {
            "doc": "Door", "slot": "door_field",
            "op": "scale_depth", "factor": 1.7,
        }), self.client.calls)
        self.assertEqual(widget.history.count(), 1)
        widget.mirror_axis.setCurrentText("y")
        widget.mirror_apply.click()
        self.settle(widget)
        self.assertIn(("relief_edit", {
            "doc": "Door", "slot": "door_field", "op": "mirror", "axis": "y",
        }), self.client.calls)
        self.assertEqual(widget.history.count(), 2)
        self.assertFalse(widget.preview.original.isNull())
        previews = [call for call in self.client.calls if call[0] == "relief_preview"]
        self.assertEqual(len(previews), 3)

    def start_creation(self, widget):
        widget.picture.setText(self.client.png)
        widget.name.setText("Horse relief")
        widget.engine_buttons["hi3d"].setChecked(True)
        widget.make_button.click()
        self.wait_for(lambda: widget.job_id == "job-1")
        widget.timer.stop()

    def test_creation_options_submission_and_two_ticks(self):
        widget = self.panel(CozyCreate)
        self.assertEqual(len(widget.engine_buttons), 3)
        self.assertIn("free", widget.engine_buttons["local"].text())
        self.assertIn("1 Hi3D credit", widget.engine_buttons["hi3d"].text())
        self.assertFalse(widget.engine_buttons["locked"].isEnabled())
        self.assertIn("Engine is unavailable", widget.engine_buttons["locked"].text())
        created = []
        widget.created.connect(created.append)
        self.start_creation(widget)
        self.assertIn(("cozy_create", {
            "picture": self.client.png, "engine": "hi3d",
            "width_in": 6.0, "depth_in": 0.5, "name": "Horse relief",
        }), self.client.calls)
        self.assertEqual(widget.timer.interval(), 1000)
        widget.timer.timeout.emit()
        self.settle(widget)
        self.assertEqual(widget.progress.value(), 40)
        self.assertEqual(widget.step.text(), "Building")
        widget.timer.timeout.emit()
        self.wait_for(lambda: len(created) == 1)
        self.assertEqual(self.client.ticks, 2)
        self.assertEqual(created[0]["id"], "new-relief")
        self.assertIn("PASS", widget.gate.text())
        self.assertIn("Ready to review", widget.gate.text())
        self.assertFalse(widget.preview.original.isNull())
        self.assertFalse(widget.timer.isActive())

    def test_cancel_waits_for_terminal_status(self):
        widget = self.panel(CozyCreate)
        self.start_creation(widget)
        widget.cancel_button.click()
        self.settle(widget)
        self.assertIn(("cancel", {"job_id": "job-1"}), self.client.calls)
        self.assertTrue(widget.timer.isActive())
        widget.timer.stop()
        widget.timer.timeout.emit()
        self.settle(widget)
        self.assertIsNone(widget.job_id)
        self.assertEqual(widget.step.text(), "Cancelled")
        self.assertFalse(widget.timer.isActive())


if __name__ == "__main__":
    unittest.main()
