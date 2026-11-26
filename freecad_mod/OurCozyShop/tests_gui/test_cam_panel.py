"""GUI tests using the supplied context fixture; no engine or River access."""
import copy
import json
import os
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

WB = Path(__file__).resolve().parents[1]                      # the workbench folder (panels/ lives here)
REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(WB))
sys.path.insert(0, str(REPO))
CTX = REPO / "tests" / "data" / "ctx"

from cozy.client import CozyError
from panels.cam_panel import CamPanel, QtCore, QtGui, QtWidgets


class FakeClient:
    def __init__(self):
        fixture = CTX / "cam_tree.json"
        self.tree = json.loads(fixture.read_text(encoding="utf-8"))
        self.calls = []
        self.thread_ids = []
        self.polls = 0
        self.generate_error = None

    def _record(self, command, kwargs):
        self.calls.append((command, dict(kwargs)))
        self.thread_ids.append(threading.get_ident())

    def cam_tree(self, **kwargs):
        self._record("cam_tree", kwargs)
        return copy.deepcopy(self.tree)

    def cam_set(self, **kwargs):
        self._record("cam_set", kwargs)
        for setup in self.tree["setups"]:
            for op in setup["ops"]:
                if op["id"] == kwargs["op_id"]:
                    target = op if kwargs["field"] == "tool" else op["feeds"]
                    target[kwargs["field"]] = kwargs["value"]
                    return
        raise CozyError("Unknown operation")

    def cam_generate(self, **kwargs):
        self._record("cam_generate", kwargs)
        if self.generate_error is not None:
            raise self.generate_error
        self.polls = 0
        return "job-1"

    def job_status(self, **kwargs):
        self._record("job_status", kwargs)
        self.polls += 1
        done = self.polls >= 2
        return {
            "status": "done" if done else "running",
            "progress": 100 if done else 40,
            "step": "Finished" if done else "Toolpaths",
            "error": None,
            "result": {"programs": 1} if done else None,
        }

    def cancel(self, **kwargs):
        self._record("cancel", kwargs)
        return {"ok": True}

    def cam_publish(self, **kwargs):
        self._record("cam_publish", kwargs)
        return {"count": 10}


class CamPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance()
        if cls.app is None:
            cls.app = QtWidgets.QApplication([])

    def setUp(self):
        self.client = FakeClient()
        self.warning_patch = patch.object(QtWidgets.QMessageBox, "warning")
        self.warning = self.warning_patch.start()
        self.addCleanup(self.warning_patch.stop)
        self.panel = CamPanel(self.client, "Dresser Door")
        self.wait_idle()
        self.warning.assert_not_called()

    def tearDown(self):
        self.panel.timer.stop()
        self.wait_idle()
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def wait_idle(self):
        """Pump Qt events while asynchronous client callbacks finish."""
        loop = QtCore.QEventLoop()
        check = QtCore.QTimer()
        deadline = QtCore.QTimer()
        deadline.setSingleShot(True)

        def check_idle():
            if (self.panel._task is None
                    and not self.panel._pending_refresh):
                loop.quit()

        check.timeout.connect(check_idle)
        deadline.timeout.connect(loop.quit)
        check.start(5)
        deadline.start(5000)
        loop.exec()
        check.stop()
        deadline.stop()
        self.assertIsNone(self.panel._task, "Client request did not finish")
        self.assertFalse(self.panel._pending_refresh)

    def calls(self, name):
        return [kwargs for command, kwargs in self.client.calls
                if command == name]

    def select(self, identifier):
        self.panel.tree.setCurrentItem(self.panel.items[identifier])

    def test_tree_counts_labels_and_colored_dots(self):
        tree = self.panel.tree
        self.assertEqual(tree.headerItem().text(0), "Setups")
        self.assertEqual(tree.topLevelItemCount(), 6)
        tops = [tree.topLevelItem(i) for i in range(6)]
        self.assertEqual(sum(item.childCount() for item in tops), 10)
        self.assertEqual(self.panel.items["S-panel"].childCount(), 5)

        for setup in self.client.tree["setups"]:
            item = self.panel.items[setup["id"]]
            self.assertEqual(
                item.text(0), f'{setup["label"]}  [{setup["type"]}]')
            self.assertFalse(item.icon(0).isNull())
            pixel = item.icon(0).pixmap(16, 16).toImage().pixel(8, 8)
            self.assertEqual(
                QtGui.QColor(pixel).name(), CamPanel.COLORS[setup["light"]])
            for op in setup["ops"]:
                child = self.panel.items[op["id"]]
                self.assertEqual(
                    child.text(0), f'{op["label"]} - T{op["tool"]}')
                self.assertFalse(child.icon(0).isNull())

    def test_selection_and_apply_only_changed_feed(self):
        self.select("S-tenons/1")
        self.assertEqual(self.panel.editors["feed"].value(), 70.0)
        self.assertEqual(self.panel.editors["finish_feed"].value(), 60.0)
        self.assertEqual(self.panel.read_only["Masso minutes"].text(), "2.2")
        self.assertIn("Rail Tenons.nc", self.panel.read_only["File"].text())

        self.panel.editors["feed"].setValue(65)
        self.panel.apply_button.click()
        self.wait_idle()
        changes = self.calls("cam_set")
        self.assertEqual(changes, [{
            "doc": "Dresser Door", "op_id": "S-tenons/1",
            "field": "feed", "value": 65.0,
        }])
        self.assertIsInstance(changes[0]["value"], float)
        self.assertEqual(self.panel.op["id"], "S-tenons/1")
        self.assertEqual(self.panel.editors["feed"].value(), 65.0)

        self.panel.apply_button.click()
        self.assertEqual(len(self.calls("cam_set")), 1)

    def test_only_present_feed_fields_and_setup_text(self):
        self.select("S-panel/R")
        self.assertEqual(set(self.panel.editors), {"tool", "feed", "plunge"})
        self.select("S-stile-L")
        self.assertFalse(self.panel.apply_button.isEnabled())
        self.assertIn("INNER edge up", self.panel.read_only["Zero"].text())
        self.assertIn("PARE", self.panel.read_only["Setup"].text())

    def test_why_text_is_escaped(self):
        op = self.client.tree["setups"][0]["ops"][0]
        op["why"] = {"<choice>": "<script> & plain text"}
        self.panel.refresh()
        self.wait_idle()
        self.select("S-tenons/1")
        self.assertEqual(
            self.panel.why.toPlainText(), "<choice>: <script> & plain text")

    def test_publish_requires_literal_true(self):
        self.assertFalse(self.panel.publish_button.isEnabled())
        for value, enabled in ((True, True), (1, False), (False, False)):
            self.client.tree["all_green"] = value
            self.panel.refresh()
            self.wait_idle()
            self.assertEqual(self.panel.publish_button.isEnabled(), enabled)

    def test_generate_setup_poll_twice_and_refresh(self):
        self.select("S-stile-L")
        refreshes = len(self.calls("cam_tree"))
        self.panel.generate_setup.click()
        self.wait_idle()
        self.assertEqual(self.calls("cam_generate"), [{
            "doc": "Dresser Door", "setup_id": "S-stile-L",
        }])
        self.assertTrue(self.panel.timer.isActive())
        self.assertFalse(self.panel.generate_setup.isEnabled())
        self.assertFalse(self.panel.generate_all.isEnabled())
        self.assertTrue(self.panel.cancel_button.isEnabled())

        # Drive the timer's slot explicitly for deterministic test timing.
        self.panel.timer.stop()
        self.panel._poll()
        self.wait_idle()
        self.assertEqual(self.panel.job_id, "job-1")
        self.assertEqual(self.panel.progress.value(), 40)
        self.panel._poll()
        self.wait_idle()

        self.assertEqual(len(self.calls("job_status")), 2)
        self.assertIsNone(self.panel.job_id)
        self.assertFalse(self.panel.timer.isActive())
        self.assertEqual(self.panel.progress.value(), 100)
        self.assertEqual(len(self.calls("cam_tree")), refreshes + 1)
        self.assertEqual(self.panel.setup["id"], "S-stile-L")
        self.assertTrue(self.panel.generate_setup.isEnabled())
        self.assertTrue(self.panel.generate_all.isEnabled())

    def test_operation_generates_its_parent_setup(self):
        self.select("S-panel/F")
        self.panel.generate_setup.click()
        self.wait_idle()
        self.assertEqual(self.calls("cam_generate"), [{
            "doc": "Dresser Door", "setup_id": "S-panel",
        }])

    def test_generate_all_and_cancel(self):
        self.panel.generate_all.click()
        self.wait_idle()
        self.assertEqual(self.calls("cam_generate"), [
            {"doc": "Dresser Door"}])
        self.panel.cancel_button.click()
        self.wait_idle()
        self.assertEqual(self.calls("cancel"), [{"job_id": "job-1"}])
        self.assertEqual(self.panel.status.text(), "Cancellation requested")

    def test_generate_cozy_error_shows_warning(self):
        message = "one piece at a time: S-tenons must PASS before S-stile-L"
        self.client.generate_error = CozyError(message)
        self.select("S-stile-L")
        self.panel.generate_setup.click()
        self.wait_idle()
        self.warning.assert_called_once_with(self.panel, "Bois D'Arc Design", message)
        self.assertIsNone(self.panel.job_id)
        self.assertFalse(self.panel.timer.isActive())
        self.assertTrue(self.panel.generate_setup.isEnabled())

    def test_publish_uses_selected_folder_and_reports_count(self):
        self.client.tree["all_green"] = True
        self.panel.refresh()
        self.wait_idle()
        folder = str(REPO / "unused-publish-destination")
        with patch.object(
                QtWidgets.QFileDialog, "getExistingDirectory",
                return_value=folder) as dialog:
            with patch.object(QtWidgets.QMessageBox, "information") as info:
                self.panel.publish_button.click()
                self.wait_idle()
                dialog.assert_called_once_with(
                    self.panel, "Publish to River",
                    r"/path/to/shop-drive\River\Fusion 360 Post")
                self.assertEqual(self.calls("cam_publish"), [{
                    "doc": "Dresser Door",
                    "dest_nc": os.path.join(folder, "NC"),
                }])
                info.assert_called_once_with(
                    self.panel, "Bois D'Arc Design", "Published 10 programs.")

    def test_client_calls_run_off_gui_thread(self):
        self.assertTrue(self.client.thread_ids)
        self.assertNotIn(threading.get_ident(), self.client.thread_ids)


if __name__ == "__main__":
    unittest.main()
