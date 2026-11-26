"""Toolbar commands for the Our Cozy Shop workbench (thin client of the Cozy engine service). Drafted by the Area51 coder,
reviewed + fixed by Rowan (10-17-2026): FreeCAD toolbar API, timers kept alive, bools shown as text, no geometry in the GUI thread."""
import datetime

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtWidgets

from cozy import client as cz

DOOR_MAP = r"/path/to/workspace\Claude\designs\welsh_dresser\carvings\hi3d\WD_door_hm16.png"
DOOR_RECIPE = {"name": "Frame and panel door", "units": "in", "params": {}, "components": {"door": {"type": "frame_panel_door"}},
               "root": "door", "reliefs": {"door_field": DOOR_MAP}}
_keep = []          # dialogs + timers that must outlive Activated()

# DARK is the default on every Bois D'Arc Design screen (Joe 10-17, plan 3b-4). Every Cozy dialog is a child of one hidden dark host,
# so Qt cascades this style sheet to it. (FreeCAD's own windows get the full dark Fusion-style theme in M2.)
DARK = """
QWidget { background-color: #1e1f22; color: #e6e6e6; font-size: 10pt; }
QLineEdit, QDoubleSpinBox, QSpinBox, QComboBox, QTreeWidget, QTableWidget, QListWidget {
    background-color: #2b2d31; color: #f0f0f0; border: 1px solid #4a4d55; selection-background-color: #e8833a; selection-color: #000; }
QHeaderView::section { background-color: #303238; color: #e6e6e6; border: 1px solid #4a4d55; padding: 3px; }
QPushButton { background-color: #34373d; color: #f0f0f0; border: 1px solid #5a5e66; padding: 5px 14px; border-radius: 3px; }
QPushButton:hover { background-color: #44484f; } QPushButton:default { border: 1px solid #e8833a; }
QProgressBar { background-color: #2b2d31; border: 1px solid #4a4d55; color: #f0f0f0; } QProgressBar::chunk { background-color: #e8833a; }
QToolTip { background-color: #2b2d31; color: #f0f0f0; border: 1px solid #e8833a; }
"""
_dark_host = None


def _host():
    global _dark_host
    if _dark_host is None:
        _dark_host = QtWidgets.QWidget(FreeCADGui.getMainWindow())
        _dark_host.setStyleSheet(DARK)
        _dark_host.hide()
    return _dark_host
_c = None


def _cozy():
    global _c
    cz.ensure_engine()
    if _c is None:
        _c = cz.Client("Joe")
    return _c


def _error(e):
    QtWidgets.QMessageBox.warning(_host(), "Bois D'Arc Design", str(e))


def _pick_doc(c):
    import workspace_ui
    cur = workspace_ui.current_doc()                   # one hand: the open Cozy document needs no picking
    if cur:
        return cur
    docs = [d["name"] for d in c.documents()]
    if not docs:
        _error("no Cozy documents yet - make one with New Door")
        return None
    doc, ok = QtWidgets.QInputDialog.getItem(_host(), "Bois D'Arc Design", "Document:", docs, 0, False)
    return doc if ok else None


class _Cmd:
    menu, tip = "", ""

    def GetResources(self):
        return {"MenuText": self.menu, "ToolTip": self.tip}

    def IsActive(self):
        return True

    def Activated(self):
        try:
            self.run()
        except Exception as e:
            _error(e)


class NewDoor(_Cmd):
    menu, tip = "New Door", "A new frame-and-panel door (the dresser door) - parametric, from the parameter sheet"

    def run(self):
        c = _cozy()
        name, ok = QtWidgets.QInputDialog.getText(_host(), "New Door", "Document name:", text="New Door")
        if not ok or not name:
            return
        c.create(doc=name, recipe=DOOR_RECIPE)
        FreeCAD.openDocument(c.save_fcstd(doc=name)["path"])


class Parameters(_Cmd):
    menu, tip = "Parameters", "Change the door's sizes (the model proves it moved)"

    def run(self):
        c = _cozy()
        doc = _pick_doc(c)
        if not doc:
            return
        params = c.parameters(doc=doc)
        dlg = QtWidgets.QDialog(_host())
        dlg.setWindowTitle(f"Parameters - {doc}")
        form = QtWidgets.QFormLayout(dlg)
        spins = {}
        for name, info in params.items():
            sp = QtWidgets.QDoubleSpinBox()
            sp.setDecimals(4); sp.setRange(0.0, 200.0); sp.setValue(info["value"]); sp.setToolTip(info["note"])
            form.addRow(name, sp)
            spins[name] = sp
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept); bb.rejected.connect(dlg.reject)
        form.addRow(bb)
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return
        changed = [(n, s.value()) for n, s in spins.items() if abs(s.value() - params[n]["value"]) > 1e-9]
        if not changed:
            return
        c.lock(doc=doc, note="parameters from the toolbar")
        try:
            moved = [c.set_parameter(doc=doc, name=n, value=v)["changed_parts"] for n, v in changed]
            path = c.save_fcstd(doc=doc)["path"]
        finally:
            c.unlock(doc=doc)
        QtWidgets.QMessageBox.information(_host(), "Bois D'Arc Design", f"{len(changed)} parameter(s) changed; parts moved: {moved}.\nModel saved: {path}")


class Tree(_Cmd):
    menu, tip = "Component Tree", "Components, linked and mirrored (LEFT) instances, world boxes, volumes"

    def run(self):
        c = _cozy()
        doc = _pick_doc(c)
        if not doc:
            return
        tree = c.tree(doc=doc)
        dlg = QtWidgets.QDialog(_host())
        dlg.setWindowTitle(f"Component tree - {doc}")
        dlg.resize(980, 520)
        lay = QtWidgets.QVBoxLayout(dlg)
        w = QtWidgets.QTreeWidget()
        w.setHeaderLabels(["Name", "Component", "Linked", "Mirror / side", "World box (in)", "Volume (cu in)"])
        lay.addWidget(w)

        def fill(parent, n):
            it = QtWidgets.QTreeWidgetItem(parent)
            b = n.get("world_box")
            it.setText(0, n["name"]); it.setText(1, n.get("component", ""))
            it.setText(2, "linked" if n.get("linked") else "")
            it.setText(3, " ".join(x for x in (n.get("mirrored") and f"mirror {n['mirrored']}", n.get("side")) if x))
            it.setText(4, ", ".join(f"{v:.3f}" for v in b) if b else "")
            it.setText(5, f"{n['volume']:.3f}" if n.get("volume") is not None else "")
            for ch in n.get("children", []):
                fill(it, ch)
        fill(w, tree)
        w.expandAll()
        for i in range(6):
            w.resizeColumnToContents(i)
        dlg.exec()


class CutList(_Cmd):
    menu, tip = "Cut List", "Cut list from the components (quantities from the instances)"

    def run(self):
        c = _cozy()
        doc = _pick_doc(c)
        if not doc:
            return
        rows = c.cut_list(doc=doc)
        cols = ["part", "qty", "T", "W", "L", "species", "grain", "setup"]
        dlg = QtWidgets.QDialog(_host())
        dlg.setWindowTitle(f"Cut list - {doc}")
        dlg.resize(760, 300)
        lay = QtWidgets.QVBoxLayout(dlg)
        t = QtWidgets.QTableWidget(len(rows), len(cols))
        t.setHorizontalHeaderLabels([x.capitalize() if len(x) > 1 else x for x in cols])
        for i, r in enumerate(rows):
            for j, k in enumerate(cols):
                t.setItem(i, j, QtWidgets.QTableWidgetItem(str(r[k])))
        lay.addWidget(t)
        dlg.exec()


class DoorCAM(_Cmd):
    menu, tip = "Door CAM", "Programs for the door from the model: joinery + carving, then CozyCheck (runs in the engine, FreeCAD stays free)"

    def run(self):
        c = _cozy()
        doc = _pick_doc(c)
        if not doc:
            return
        today = datetime.date.today().strftime("%m-%d-%Y")
        date, ok = QtWidgets.QInputDialog.getText(_host(), "Door CAM", "Program date (MM-DD-YYYY):", text=today)
        if not ok:
            return
        c.lock(doc=doc, note="door CAM")
        job = c.run_door_cam(doc=doc, date=date)
        dlg = QtWidgets.QProgressDialog("Door CAM running in the Cozy engine...", "Cancel", 0, 0, _host())
        dlg.setWindowTitle("Bois D'Arc Design")
        dlg.setWindowModality(QtCore.Qt.NonModal)
        timer = QtCore.QTimer()

        def poll():
            st = c.job_status(job_id=job)
            dlg.setLabelText(f"Door CAM: {st['status']} {st['progress']:.0f} %  {st['step']}")
            if st["status"] in ("done", "failed", "cancelled", "timeout"):
                timer.stop(); dlg.close()
                try:
                    c.unlock(doc=doc)
                except Exception:
                    pass
                if st["status"] == "done":
                    r = st["result"]
                    QtWidgets.QMessageBox.information(_host(), "Bois D'Arc Design", f"{'ALL PASS' if r['all_pass'] else 'NOT ALL PASS'} - {len(r['files'])} programs\n{r['nc_dir']}")
                else:
                    _error(f"Door CAM {st['status']}: {st.get('error') or ''}")
                _keep.remove((dlg, timer))

        dlg.canceled.connect(lambda: c.cancel(job_id=job))
        timer.timeout.connect(poll)
        _keep.append((dlg, timer))
        dlg.show()
        timer.start(1000)


def _open_file(path):
    import os
    os.startfile(path)                                  # the PDF / picture opens in Joe's own viewer


def _in_background(title, work, done):
    """run work() off the GUI thread (FreeCAD never freezes); done(result) or the error box when it finishes"""
    import threading
    box = {}

    def go():
        try:
            box["r"] = work()
        except Exception as e:
            box["e"] = e

    t = threading.Thread(target=go, daemon=True)
    dlg = QtWidgets.QProgressDialog(title, None, 0, 0, _host())
    dlg.setWindowTitle("Bois D'Arc Design")
    dlg.setWindowModality(QtCore.Qt.NonModal)
    timer = QtCore.QTimer()

    def poll():
        if t.is_alive():
            return
        timer.stop(); dlg.close()
        _keep.remove((dlg, timer))
        _error(box["e"]) if "e" in box else done(box["r"])

    timer.timeout.connect(poll)
    _keep.append((dlg, timer))
    dlg.show()
    t.start()
    timer.start(300)


class ShopPacket(_Cmd):
    menu, tip = "Shop Packet", "The printable shop packet from the model: cover, cut list, a drawing per part, assembly order, clamps, READ FIRST"

    def run(self):
        c = _cozy()
        doc = _pick_doc(c)
        if doc:
            _in_background(f"Building the shop packet for {doc}...", lambda: c.packet(doc=doc), lambda r: _open_file(r["path"]))


class Render(_Cmd):
    menu, tip = "Render", "A photoreal picture of the design (Blender on GOLF_SIM - the golf sim always has priority)"

    def run(self):
        c = _cozy()
        doc = _pick_doc(c)
        if not doc:
            return
        wood, ok = QtWidgets.QInputDialog.getItem(_host(), "Render", "Wood:", ["pine", "walnut", "oak"], 0, False)
        if not ok:
            return
        job = c.render(doc=doc, wood=wood)
        dlg = QtWidgets.QProgressDialog("Rendering on GOLF_SIM...", "Cancel", 0, 0, _host())
        dlg.setWindowTitle("Bois D'Arc Design")
        dlg.setWindowModality(QtCore.Qt.NonModal)
        timer = QtCore.QTimer()

        def poll():
            st = c.job_status(job_id=job)
            dlg.setLabelText(f"Render: {st['status']}  {st['step']}")
            if st["status"] in ("done", "failed", "cancelled", "timeout"):
                timer.stop(); dlg.close()
                _keep.remove((dlg, timer))
                if st["status"] == "done":
                    _open_file(st["result"]["picture"])
                else:
                    _error(f"Render {st['status']}: {st.get('error') or ''}")

        dlg.canceled.connect(lambda: c.cancel(job_id=job))
        timer.timeout.connect(poll)
        _keep.append((dlg, timer))
        dlg.show()
        timer.start(2000)


class Notes(_Cmd):
    menu, tip = "Notes", "Notes on this design or one part (also from the phone page and Esme) - a note never changes the model"

    def run(self):
        c = _cozy()
        doc = _pick_doc(c)
        if not doc:
            return
        dlg = QtWidgets.QDialog(_host())
        dlg.setWindowTitle(f"Notes - {doc}")
        dlg.resize(760, 460)
        lay = QtWidgets.QVBoxLayout(dlg)
        view = QtWidgets.QPlainTextEdit(); view.setReadOnly(True)
        lay.addWidget(view)
        row = QtWidgets.QHBoxLayout()
        part = QtWidgets.QComboBox(); part.addItem("(whole design)")
        part.addItems(sorted({p["path"] for p in c.parts(doc=doc)}))
        text = QtWidgets.QLineEdit(); text.setPlaceholderText("Type a note and press Add")
        add = QtWidgets.QPushButton("Add")
        row.addWidget(part); row.addWidget(text, 1); row.addWidget(add)
        lay.addLayout(row)

        def refresh():
            view.setPlainText("\n".join(f"{n['time']}  {n['caller']}  {n['part'] or 'design'}:  {n['text']}" for n in c.notes(doc=doc))
                              or "No notes yet.")

        def go():
            if text.text().strip():
                c.add_note(doc=doc, text=text.text(), part="" if part.currentIndex() == 0 else part.currentText())
                text.clear()
                refresh()

        add.clicked.connect(go); text.returnPressed.connect(go)
        refresh()
        _show(dlg)


class Plugins(_Cmd):
    menu, tip = "Plugins", "Installed plugins (each runs in its own worker process)"

    def run(self):
        from panels.plugins_screen import open_plugins
        _show(open_plugins(_cozy(), _host()))


class Health(_Cmd):
    menu, tip = "Engine Health", "Proves the engine can compute (FreeCAD boolean + numpy), not just answer"

    def run(self):
        h = _cozy().health()
        QtWidgets.QMessageBox.information(_host(), "Cozy engine", "\n".join(f"{k}: {v}" for k, v in h.items()))


class SpaceMouse(_Cmd):
    menu, tip = "SpaceMouse", "Which SpaceMouse path FreeCAD uses (native 1.1 or the 3DxWare driver) - switch it; FreeCAD restarts to apply"

    def run(self):
        p = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/View")
        legacy = p.GetBool("LegacySpaceMouseDevices", False)
        now = "the 3DxWare driver (legacy)" if legacy else "FreeCAD's own native input"
        other = "FreeCAD's own native input" if legacy else "the 3DxWare driver (legacy)"
        ans = QtWidgets.QMessageBox.question(_host(), "Bois D'Arc Design - SpaceMouse",
                                             f"The SpaceMouse Pro now goes through {now}.\n\nIf the view does not ROTATE with the cap, "
                                             f"switch to {other}?\n(FreeCAD must be closed and opened again for it to take effect.)")
        if ans == QtWidgets.QMessageBox.Yes:
            p.SetBool("LegacySpaceMouseDevices", not legacy)
            QtWidgets.QMessageBox.information(_host(), "Bois D'Arc Design", f"Switched to {other}. Close and reopen FreeCAD, then try the cap.")


def _show(dlg):
    """a non-modal Cozy window that stays alive while open"""
    _keep.append(dlg)
    if hasattr(dlg, "finished"):
        dlg.finished.connect(lambda *_: _keep.remove(dlg) if dlg in _keep else None)
    dlg.show()
    return dlg


def _wrap(widget, title, w=900, h=600):
    dlg = QtWidgets.QDialog(_host())
    dlg.setWindowTitle(title)
    dlg.resize(w, h)
    QtWidgets.QVBoxLayout(dlg).addWidget(widget)
    return _show(dlg)


def _doc_or_pick(c):
    import workspace_ui
    return workspace_ui.current_doc() or _pick_doc(c)


class Browser(_Cmd):
    menu, tip = "Browser", "The Fusion-style browser tree: components, bodies, tools, joints; eyes, isolate, search"

    def run(self):
        import workspace_ui
        workspace_ui.show_browser(_cozy())


class TimelineCmd(_Cmd):
    menu, tip = "Timeline", "Every saved version across the bottom; click one to roll back (a NEW version is made, nothing is lost)"

    def run(self):
        import workspace_ui
        workspace_ui.show_timeline(_cozy())


class CAM(_Cmd):
    menu, tip = "CAM", "The CAM workspace: setups, operations, Why lines, your choices, status lights, generate, publish"

    def run(self):
        import workspace_ui
        c = _cozy()
        doc = _doc_or_pick(c)
        if doc:
            workspace_ui.show_cam(c, doc)


class Libraries(_Cmd):
    menu, tip = "Libraries", "Machines, tools, feeds (your edits always win), materials, posts"

    def run(self):
        from panels.library import open_library
        _show(open_library(_cozy(), _host()))


class ReliefLibrary(_Cmd):
    menu, tip = "Relief Library", "Search our relief folders (read in place) and place a copy in the design"

    def run(self):
        import workspace_ui
        from panels.relief_library import ReliefLibrary as RL
        c = _cozy()
        doc = workspace_ui.current_doc()
        slots = c.relief_slots(doc=doc) if doc else []
        w = RL(c, doc=doc, slot=slots[0]["slot"] if slots else None)
        if doc:
            w.placed.connect(lambda *_: workspace_ui.reload_doc(c, doc))
        title = "Bois D'Arc Design - Relief Library" + (f" (placing into {doc} / {slots[0]['slot']})" if slots else "")
        _wrap(w, title, 980, 680)


class ReliefToolsCmd(_Cmd):
    menu, tip = "Relief Tools", "Depth, smooth, flatten, lift, feather, mirror, crop, combine - every change is a new version"

    def run(self):
        import workspace_ui
        from panels.relief_tools import ReliefTools
        c = _cozy()
        doc = _doc_or_pick(c)
        if not doc:
            return
        dlg = _wrap(ReliefTools(c, doc), f"Bois D'Arc Design - Relief Tools ({doc})", 900, 700)
        dlg.finished.connect(lambda *_: workspace_ui.reload_doc(c, doc))


class CozyCreateCmd(_Cmd):
    menu, tip = "Cozy Create", "Picture -> relief (local engines first; the cost is shown before it runs) -> gate -> library"

    def run(self):
        from panels.cozy_create import CozyCreate
        _wrap(CozyCreate(_cozy()), "Bois D'Arc Design - Cozy Create", 760, 620)


class Joints(_Cmd):
    menu, tip = "Joints + Motion", "Doors and drawers: sweep each joint through its range and check it hits nothing"

    def run(self):
        c = _cozy()
        doc = _doc_or_pick(c)
        if not doc:
            return
        js = c.joints(doc=doc)
        if not js:
            QtWidgets.QMessageBox.information(_host(), "Bois D'Arc Design", f"{doc} has no moving joints (its glued joints are Fixed).")
            return
        lines = []
        for j in js:
            r = c.motion_check(doc=doc, joint_id=j["id"], steps=12)
            u = r["unit"]
            if r["clear"]:
                lines.append(f"{j['id']} ({j['kind']} {r['limits'][0]}-{r['limits'][1]} {u}): CLEAR through the whole range")
            else:
                lines.append(f"{j['id']}: HITS {r['first_hit']['other']} at {r['first_hit']['at']} {u} (clear up to {r['clear_up_to']} {u})")
        QtWidgets.QMessageBox.information(_host(), f"Bois D'Arc Design - motion check ({doc})", "\n".join(lines))


class Preflight(_Cmd):
    menu, tip = "Pre-flight", "The design checks before any CAM: sketches, one body per part, interference, joints touch"

    def run(self):
        c = _cozy()
        doc = _doc_or_pick(c)
        if not doc:
            return
        p = c.preflight(doc=doc)
        lines = [("PASS  " if x["pass_"] else "FIX   ") + x["name"] + ("" if x["pass_"] else ": " + str(x["detail"])) for x in p["checks"]]
        head = "ALL PASS - ready for CAM" if p["pass_"] else "FIX FIRST"
        QtWidgets.QMessageBox.information(_host(), f"Bois D'Arc Design - pre-flight ({doc})", head + "\n\n" + "\n".join(lines))


class Look(_Cmd):
    menu, tip = "Cozy Look", "Dark theme, Fusion-style mouse (middle = pan, Shift+middle = orbit), Cozy as the start workbench"

    def run(self):
        import workspace_ui
        workspace_ui.apply_look()
        QtWidgets.QMessageBox.information(_host(), "Bois D'Arc Design", "The Cozy look is on. Close and reopen FreeCAD to see all of it.\n"
                                          "Your old settings are saved; Undo Cozy Look puts them back.")


class UndoLook(_Cmd):
    menu, tip = "Undo Cozy Look", "Put back the FreeCAD look and mouse you had before the Cozy look"

    def run(self):
        import workspace_ui
        workspace_ui.undo_look()
        FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/OurCozyShop").SetBool("LookDeclined", True)
        QtWidgets.QMessageBox.information(_host(), "Bois D'Arc Design", "Your previous FreeCAD look is back after FreeCAD restarts.")


def _pie_items():
    def cmd(name):
        return lambda: FreeCADGui.runCommand(name)
    return [("Parameters", cmd("Cozy_Parameters")), ("CAM", cmd("Cozy_CAM")), ("Relief Tools", cmd("Cozy_ReliefTools")),
            ("Cut List", cmd("Cozy_CutList")), ("Fit all", lambda: FreeCADGui.SendMsgToActiveView("ViewFit")),
            ("Front", lambda: FreeCADGui.SendMsgToActiveView("ViewFront")), ("Iso", lambda: FreeCADGui.SendMsgToActiveView("ViewAxo")),
            ("Pre-flight", cmd("Cozy_Preflight"))]


def on_activated():
    """workbench activated: tabs, the dark Cozy look on first use (backed up, undoable), the pie menu"""
    import workspace_ui
    workspace_ui.install_tabs()
    p = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/OurCozyShop")
    if not p.GetBool("LookApplied", False) and not p.GetBool("LookDeclined", False):
        workspace_ui.apply_look()
        FreeCAD.Console.PrintMessage("Bois D'Arc Design: the dark Cozy look is on (fully after a restart). Undo: Verify tab > Undo Cozy Look.\n")
    workspace_ui.install_pie(_pie_items)
    try:
        FreeCADGui.getMainWindow().statusBar().showMessage("Bois D'Arc Design ready - right-drag in the 3D view for the pie menu", 8000)
    except Exception:
        pass


for _name, _cls in (("Cozy_NewDoor", NewDoor), ("Cozy_Parameters", Parameters), ("Cozy_Tree", Tree), ("Cozy_CutList", CutList),
                    ("Cozy_DoorCAM", DoorCAM), ("Cozy_Plugins", Plugins), ("Cozy_Health", Health), ("Cozy_SpaceMouse", SpaceMouse),
                    ("Cozy_Browser", Browser), ("Cozy_Timeline", TimelineCmd), ("Cozy_CAM", CAM), ("Cozy_Libraries", Libraries),
                    ("Cozy_ReliefLibrary", ReliefLibrary), ("Cozy_ReliefTools", ReliefToolsCmd), ("Cozy_CozyCreate", CozyCreateCmd),
                    ("Cozy_Joints", Joints), ("Cozy_Preflight", Preflight), ("Cozy_Look", Look), ("Cozy_UndoLook", UndoLook),
                    ("Cozy_ShopPacket", ShopPacket), ("Cozy_Render", Render), ("Cozy_Notes", Notes)):
    FreeCADGui.addCommand(_name, _cls())
