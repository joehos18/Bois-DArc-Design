"""The Fusion-style workspace (plan 3b): tabs Solid | Relief | Joinery | CAM | Verify, the browser tree on the left, the timeline across
the bottom, the CAM workspace on the right, a right-drag pie menu on the 3D view, and the Cozy look (FreeCAD's own dark theme, Fusion-
like mouse, Cozy as the start workbench). Screens talk to the engine only (thin client); FreeCAD objects are only shown / hidden here."""
import os
import shutil

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtWidgets

TABS = ["Solid", "Relief", "Joinery", "CAM", "Verify"]
PREF = "User parameter:BaseApp/Preferences"
_ui = {}


# ------------------------------------------------------------------------------------------------- which Cozy document is open
def current_doc():
    """the Cozy document behind the active FreeCAD document (projects/<doc>/<doc>.FCStd), or None"""
    d = FreeCAD.ActiveDocument
    if d is None or not d.FileName:
        return None
    folder = os.path.dirname(d.FileName)
    if os.path.exists(os.path.join(folder, "recipe.json")):
        return os.path.basename(folder)
    return None


def reload_doc(client, doc):
    """the engine rebuilt the model: save its FCStd and reopen it here (closing the old copy)"""
    path = client.save_fcstd(doc=doc)["path"]
    for d in list(FreeCAD.listDocuments().values()):
        if d.FileName and os.path.normcase(d.FileName) == os.path.normcase(path):
            FreeCAD.closeDocument(d.Name)
    FreeCAD.openDocument(path)
    FreeCADGui.SendMsgToActiveView("ViewFit")
    refresh(client)


# ------------------------------------------------------------------------------------------------- tabs
def _toolbars():
    mw = FreeCADGui.getMainWindow()
    return {tb.windowTitle(): tb for tb in mw.findChildren(QtWidgets.QToolBar) if tb.windowTitle().startswith("Cozy ")}


def install_tabs():
    mw = FreeCADGui.getMainWindow()
    if _ui.get("tabs"):
        return _ui["tabs"]
    bar = QtWidgets.QToolBar("Cozy tabs", mw)
    bar.setObjectName("CozyTabs")
    tabs = QtWidgets.QTabBar(bar)
    for t in TABS:
        tabs.addTab(t)
    tabs.setExpanding(False)
    tabs.setUsesScrollButtons(False)
    tabs.setMinimumWidth(420)

    def show(i):
        name = TABS[i]
        for title, tb in _toolbars().items():
            tb.setVisible(title in (f"Cozy {name}", "Cozy tabs"))
    tabs.currentChanged.connect(show)
    bar.addWidget(tabs)
    mw.addToolBar(QtCore.Qt.TopToolBarArea, bar)
    mw.insertToolBarBreak(bar)
    _ui["tabs"], _ui["tabs_bar"] = tabs, bar
    QtCore.QTimer.singleShot(0, lambda: show(tabs.currentIndex()))
    return tabs


# ------------------------------------------------------------------------------------------------- docks
def _dock(key, title, widget, area):
    mw = FreeCADGui.getMainWindow()
    if key in _ui:
        _ui[key].setVisible(True)
        return _ui[key]
    d = QtWidgets.QDockWidget(title, mw)
    d.setObjectName("Cozy" + key)
    d.setWidget(widget)
    mw.addDockWidget(area, d)
    _ui[key] = d
    return d


def show_browser(client):
    from panels.browser import BrowserTree
    if "browser" not in _ui:
        w = BrowserTree(on_visible=_set_visible, on_isolate=_isolate, on_select=_select)
        _dock("browser", "Cozy - Browser", w, QtCore.Qt.LeftDockWidgetArea)
    _ui["browser"].setVisible(True)
    refresh(client)


def show_timeline(client):
    from panels.timeline import Timeline
    if "timeline" not in _ui:
        w = Timeline(on_restore=lambda n: _restore(client, n))
        _dock("timeline", "Cozy - Timeline", w, QtCore.Qt.BottomDockWidgetArea)
    _ui["timeline"].setVisible(True)
    refresh(client)


def show_cam(client, doc):
    from panels.cam_panel import CamPanel
    old = _ui.pop("cam", None)
    if old is not None:
        old.close(); old.deleteLater()
    d = _dock("cam", f"Cozy - CAM workspace ({doc})", CamPanel(client, doc), QtCore.Qt.RightDockWidgetArea)
    d.setMinimumWidth(560)
    return d


def refresh(client):
    doc = current_doc()
    if doc is None:
        return
    if "browser" in _ui:
        _ui["browser"].widget().set_tree(client.tree(doc=doc))
        _ui["browser"].setWindowTitle(f"Cozy - Browser ({doc})")
    if "timeline" in _ui:
        _ui["timeline"].widget().set_history(client.versions(doc=doc), client.history(doc=doc, last=200))


def _restore(client, n):
    doc = current_doc()
    if doc:
        client.lock(doc=doc, note="timeline roll back")
        try:
            client.restore_version(doc=doc, version=n)
        finally:
            client.unlock(doc=doc)
        reload_doc(client, doc)


# ------------------------------------------------------------------------------------------------- browser callbacks -> the 3D view
def _objects_for(path):
    """FreeCAD objects that show the occurrence `path` (its own App::Part or its link), by the CozyUse name written at build time"""
    d = FreeCAD.ActiveDocument
    if d is None:
        return []
    name = path.split("/")[-1]
    return [o for o in d.Objects if getattr(o, "CozyUse", None) == name]


def _set_visible(path, on):
    for o in _objects_for(path):
        o.ViewObject.Visibility = bool(on)


def _isolate(path):
    d = FreeCAD.ActiveDocument
    if d is None:
        return
    uses = [o for o in d.Objects if getattr(o, "CozyUse", None)]
    keep = set(id(o) for o in _objects_for(path)) if path else set(id(o) for o in uses)
    for o in uses:
        o.ViewObject.Visibility = id(o) in keep


def _select(path):
    FreeCADGui.Selection.clearSelection()
    for o in _objects_for(path):
        FreeCADGui.Selection.addSelection(o)


# ------------------------------------------------------------------------------------------------- pie menu on the 3D view
def install_pie(make_items):
    from panels.pie import install_right_drag
    try:
        view = FreeCADGui.ActiveDocument.ActiveView.graphicsView()
    except Exception:
        return None
    vp = view.viewport()
    if getattr(vp, "_cozy_pie", None):
        return vp._cozy_pie
    vp._cozy_pie = install_right_drag(vp, make_items)
    return vp._cozy_pie


# ------------------------------------------------------------------------------------------------- the Cozy look
def user_cfg():
    return os.path.join(FreeCAD.getUserConfigDir(), "user.cfg")


def apply_look():
    """FreeCAD's own dark theme + Fusion-like mouse (Revit style: middle = pan, Shift+middle = orbit, wheel = zoom) + Cozy as the
    start workbench. Backs Joe's settings up first (user.before-cozy-look.cfg); undo_look() puts them back."""
    bak = os.path.join(FreeCAD.getUserConfigDir(), "user.before-cozy-look.cfg")
    if not os.path.exists(bak) and os.path.exists(user_cfg()):
        FreeCAD.saveParameter()
        shutil.copy2(user_cfg(), bak)
    mw = FreeCAD.ParamGet(PREF + "/MainWindow")
    old = dict(StyleSheet=mw.GetString("StyleSheet"), Theme=mw.GetString("Theme"), QtStyle=mw.GetString("QtStyle"),
               OverlayActiveStyleSheet=mw.GetString("OverlayActiveStyleSheet"),
               NavigationStyle=FreeCAD.ParamGet(PREF + "/View").GetString("NavigationStyle"),
               AutoloadModule=FreeCAD.ParamGet(PREF + "/General").GetString("AutoloadModule"))
    import json
    cz = FreeCAD.ParamGet(PREF + "/Mod/OurCozyShop")
    first = not cz.GetString("LookBefore")
    if first:
        cz.SetString("LookBefore", json.dumps(old))
    pack = os.path.join(FreeCAD.getResourceDir(), "Gui", "PreferencePacks", "FreeCAD Dark", "FreeCAD Dark.cfg")
    if os.path.exists(pack):
        before = apply_pack(pack)
        side = os.path.join(FreeCAD.getUserConfigDir(), "cozy_look_before.json")
        if first or not os.path.exists(side):                 # what Joe had, value by value - undo_look() puts it back exactly
            with open(side, "w") as f:
                json.dump(before, f)
    mw.SetString("StyleSheet", "FreeCAD.qss"); mw.SetString("Theme", "FreeCAD Dark"); mw.SetString("QtStyle", "FreeCAD")
    mw.SetString("OverlayActiveStyleSheet", "Freecad Overlay.qss")
    FreeCAD.ParamGet(PREF + "/View").SetString("NavigationStyle", "Gui::RevitNavigationStyle")
    FreeCAD.ParamGet(PREF + "/General").SetString("AutoloadModule", "OurCozyShopWorkbench")
    cz.SetBool("LookApplied", True)
    FreeCAD.saveParameter()
    return old


def apply_pack(path):
    """set every value of a FreeCAD preference pack (.cfg XML: Root/BaseApp/...) into the user parameters, one by one"""
    import xml.etree.ElementTree as ET
    setters = {"FCText": lambda g, n, v: g.SetString(n, v or ""), "FCUInt": lambda g, n, v: g.SetUnsigned(n, int(v)),
               "FCInt": lambda g, n, v: g.SetInt(n, int(v)), "FCBool": lambda g, n, v: g.SetBool(n, v in ("1", "true", "True")),
               "FCFloat": lambda g, n, v: g.SetFloat(n, float(v))}
    kinds = {"FCText": "String", "FCUInt": "Unsigned", "FCInt": "Integer", "FCBool": "Boolean", "FCFloat": "Float"}
    before = []                                            # (group path, type, name, old value or None if it did not exist)

    def walk(el, path):
        for ch in el:
            if ch.tag == "FCParamGroup":
                walk(ch, path + [ch.get("Name")])
            elif ch.tag in setters and path:
                gp = "/".join(path)
                g = FreeCAD.ParamGet("User parameter:" + gp)
                old = next((v for t, n, v in g.GetContents() or [] if n == ch.get("Name") and t == kinds[ch.tag]), None)
                before.append((gp, ch.tag, ch.get("Name"), old))
                setters[ch.tag](g, ch.get("Name"), ch.text if ch.tag == "FCText" else ch.get("Value"))
    root = ET.parse(path).getroot()
    top = root.find("FCParamGroup")                       # "Root"
    walk(top if top is not None and top.get("Name") == "Root" else root, [])
    return before


def _restore_pack(before):
    removers = {"FCText": "RemString", "FCUInt": "RemUnsigned", "FCInt": "RemInt", "FCBool": "RemBool", "FCFloat": "RemFloat"}
    setters = {"FCText": "SetString", "FCUInt": "SetUnsigned", "FCInt": "SetInt", "FCBool": "SetBool", "FCFloat": "SetFloat"}
    for gp, tag, name, old in reversed(before):
        g = FreeCAD.ParamGet("User parameter:" + gp)
        if old is None:
            getattr(g, removers[tag])(name)
        else:
            getattr(g, setters[tag])(name, old)


def undo_look():
    import json
    cz = FreeCAD.ParamGet(PREF + "/Mod/OurCozyShop")
    before = json.loads(cz.GetString("LookBefore") or "{}")
    side = os.path.join(FreeCAD.getUserConfigDir(), "cozy_look_before.json")
    if os.path.exists(side):
        with open(side) as f:
            _restore_pack(json.load(f))
    mw = FreeCAD.ParamGet(PREF + "/MainWindow")
    for k in ("StyleSheet", "Theme", "QtStyle", "OverlayActiveStyleSheet"):
        if k in before:
            mw.SetString(k, before[k])
    if "NavigationStyle" in before:
        FreeCAD.ParamGet(PREF + "/View").SetString("NavigationStyle", before["NavigationStyle"])
    if "AutoloadModule" in before:
        FreeCAD.ParamGet(PREF + "/General").SetString("AutoloadModule", before["AutoloadModule"])
    cz.SetBool("LookApplied", False)
    FreeCAD.saveParameter()
    return before
