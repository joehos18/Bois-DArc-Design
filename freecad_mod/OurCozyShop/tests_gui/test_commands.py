"""Toolbar commands that are not GPT panels (Notes, Shop Packet), driven offscreen with stand-ins for FreeCAD/FreeCADGui and the engine."""
import os

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import sys
import time
import types
import unittest
from unittest.mock import patch

try:
    from PySide import QtCore, QtWidgets
except ImportError:
    from PySide6 import QtCore, QtWidgets
    sys.modules.setdefault("PySide", types.SimpleNamespace(QtCore=QtCore, QtWidgets=QtWidgets))

APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
_MAIN = QtWidgets.QMainWindow()
sys.modules.setdefault("FreeCAD", types.ModuleType("FreeCAD"))
_gui = types.ModuleType("FreeCADGui")
_gui.getMainWindow = lambda: _MAIN
_gui.addCommand = lambda name, cmd: None
sys.modules["FreeCADGui"] = _gui
_ws = types.ModuleType("workspace_ui")
_ws.current_doc = lambda: "Door"
sys.modules["workspace_ui"] = _ws

import cozy_commands as cc  # noqa: E402


class FakeClient:
    def __init__(self):
        self.saved = []

    def parts(self, doc):
        return [{"path": "door/stile_L"}, {"path": "door/stile_R"}, {"path": "door/panel"}]

    def notes(self, doc):
        return list(self.saved)

    def add_note(self, doc, text, part=""):
        self.saved.append(dict(time="2026-10-17 15:00:00", caller="Joe", part=part, text=text))

    def packet(self, doc):
        time.sleep(0.2)                                      # off the GUI thread: the window keeps painting meanwhile
        return {"path": r"C:\x\10-17-2026 Door Shop Packet.pdf"}


def pump(until, seconds=5):
    end = time.time() + seconds
    while time.time() < end and not until():
        APP.processEvents()
        time.sleep(0.02)
    return until()


class Commands(unittest.TestCase):
    def setUp(self):
        self.fake = FakeClient()
        self.p = patch.object(cc, "_cozy", lambda: self.fake)
        self.p.start()

    def tearDown(self):
        self.p.stop()
        for w in list(cc._keep):
            (w[0] if isinstance(w, tuple) else w).close()
        cc._keep.clear()

    def test_notes_add_one_on_a_part(self):
        cc.Notes().run()
        dlg = cc._keep[-1]
        combo = dlg.findChild(QtWidgets.QComboBox)
        line = dlg.findChild(QtWidgets.QLineEdit)
        view = dlg.findChild(QtWidgets.QPlainTextEdit)
        self.assertIn("No notes yet", view.toPlainText())
        combo.setCurrentText("door/panel")
        line.setText("check the grain on the panel")
        line.returnPressed.emit()
        self.assertEqual(self.fake.saved[0]["part"], "door/panel")
        self.assertIn("door/panel:  check the grain", view.toPlainText())
        self.assertEqual(line.text(), "")

    def test_packet_runs_off_the_gui_thread_then_opens(self):
        opened = []
        with patch.object(cc, "_open_file", opened.append):
            cc.ShopPacket().run()
            self.assertEqual(opened, [])                      # returned at once; the packet is still building
            self.assertTrue(pump(lambda: opened))
        self.assertTrue(opened[0].endswith("Shop Packet.pdf"))
        self.assertEqual(cc._keep, [])                        # progress window + timer released

    def test_packet_error_shows_the_box(self):
        self.fake.packet = lambda doc: (_ for _ in ()).throw(RuntimeError("no such design"))
        errors = []
        with patch.object(cc, "_error", errors.append):
            cc.ShopPacket().run()
            self.assertTrue(pump(lambda: errors))
        self.assertIn("no such design", str(errors[0]))


if __name__ == "__main__":
    unittest.main()
