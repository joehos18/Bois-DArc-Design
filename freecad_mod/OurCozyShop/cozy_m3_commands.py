"""M3 buttons for the Our Cozy Shop workbench (the FreeCAD backup front end; SolidCraft's COZY tab is the main one - R2).
Each button opens ONE generic command panel for its group of engine commands: pick a command, its arguments are read from the
engine's own /api (so a new engine command shows up without a screen change), Run sends it to the engine OFF the GUI thread, the
answer is shown as text, and a returned picture / file path can be opened. Jobs are polled until they finish."""
import json

import FreeCADGui
from PySide import QtCore, QtWidgets

import cozy_commands as cc

PANELS = {
    "Cozy_VectorJob": ("Vector Job", "a sign / plaque: blank, text, shapes, DXF/SVG/PDF import, hold-down"),
    "Cozy_VectorCAM": ("Vector CAM", "toolpaths with Why lines + lights: profile, pocket, drill, V-carve, engrave; generate one piece at a time; publish"),
    "Cozy_Import": ("Import", "File > Import for every type: what a file is and what is in it"),
    "Cozy_Nest": ("Nesting", "parts onto sheets / real boards: grain lock, fences, dog holes, VacuDog lanes, yield"),
    "Cozy_Tile": ("Tiling", "parts and reliefs bigger than the bed, registered on the fences + 4 in dog grid"),
    "Cozy_Quote": ("Quote", "hours and 18-hour shop days from the model"),
    "Cozy_Fixtures": ("Fixtures", "rail jaws, VacuDog pads, dog stops - files only"),
    "Cozy_ExportMesh": ("Export STL/3MF", "a relief or a carved blank as STL / 3MF for the K1 Max"),
    "Cozy_ReliefVectors": ("Relief from Vectors", "Carveco shape editor: dome / round / angle / flat from vectors, combine, picture -> relief"),
}


class CommandPanel(QtWidgets.QWidget):
    def __init__(self, panel, parent=None):
        super().__init__(parent)
        self.panel = panel
        c = cc._cozy()
        api = c.api()["commands"]
        self.cmds = {n: x for n, x in sorted(api.items()) if x.get("panel") == panel}
        lay = QtWidgets.QVBoxLayout(self)
        self.pick = QtWidgets.QComboBox()
        self.pick.addItems(list(self.cmds))
        self.help = QtWidgets.QLabel()
        self.help.setWordWrap(True)
        self.form = QtWidgets.QFormLayout()
        self.fields = {}
        box = QtWidgets.QWidget()
        box.setLayout(self.form)
        self.run_btn = QtWidgets.QPushButton("Run")
        self.out = QtWidgets.QPlainTextEdit()
        self.out.setReadOnly(True)
        self.open_btn = QtWidgets.QPushButton("Open the file it made")
        self.open_btn.setEnabled(False)
        for w in (self.pick, self.help, box, self.run_btn, self.out, self.open_btn):
            lay.addWidget(w)
        self.pick.currentTextChanged.connect(self._fill)
        self.run_btn.clicked.connect(self._run)
        self.open_btn.clicked.connect(lambda: cc._open_file(self._path))
        self._path = None
        self._fill(self.pick.currentText())

    def _fill(self, name):
        while self.form.rowCount():
            self.form.removeRow(0)
        self.fields = {}
        x = self.cmds.get(name)
        if not x:
            return
        self.help.setText(f"[{x['kind']}] {x['help']}")
        for a in x["args"]:
            if a in ("params", "kw"):
                continue
            e = QtWidgets.QLineEdit()
            if a == "doc":
                import workspace_ui
                e.setText(workspace_ui.current_doc() or "")
            e.setPlaceholderText("JSON or text (lists: [1, 2]); empty = the helper's choice")
            self.form.addRow(a, e)
            self.fields[a] = e

    def _args(self):
        out = {}
        for a, e in self.fields.items():
            t = e.text().strip()
            if not t:
                continue
            try:
                out[a] = json.loads(t)
            except ValueError:
                out[a] = t
        return out

    def _run(self):
        name = self.pick.currentText()
        x = self.cmds[name]
        args = self._args()
        c = cc._cozy()
        if x["kind"] == "write" and args.get("doc"):
            try:
                c.lock(doc=args["doc"])
            except Exception:
                pass

        def work():
            r = c.call(name, **args)
            if x.get("job") and isinstance(r, str):
                import time
                while True:
                    s = c.job_status(job_id=r)
                    if s["status"] not in ("queued", "running"):
                        return s
                    time.sleep(1.0)
            return r

        def done(r):
            txt = json.dumps(r, indent=1, default=str)
            self.out.setPlainText(txt[:200000])
            self._path = _first_path(r)
            self.open_btn.setEnabled(bool(self._path))
        cc._in_background(f"{name} ...", work, done)


def _first_path(r):
    keys = ("picture", "path", "png", "file", "stl", "out")
    if isinstance(r, dict):
        for k in keys:
            v = r.get(k)
            if isinstance(v, str) and (":\\" in v or v.startswith("/")):
                return v
        for v in r.values():
            p = _first_path(v)
            if p:
                return p
    if isinstance(r, list):
        for v in r[:20]:
            p = _first_path(v)
            if p:
                return p
    return None


class _Panel(cc._Cmd):
    def __init__(self, key):
        self.key = key
        self.menu, self.tip = PANELS[key]

    def run(self):
        w = CommandPanel(self.key)
        cc._wrap(w, f"Bois D'Arc Design - {self.menu}", 820, 640)


for _name in PANELS:
    FreeCADGui.addCommand(_name, _Panel(_name))
del QtCore
