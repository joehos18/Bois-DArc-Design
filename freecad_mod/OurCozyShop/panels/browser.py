"""(Drafted by GPT/Codex 10-17-2026 from Rowan's brief; reviewed + tested by Rowan.) Component browser driven by dictionaries and callbacks."""

try:
    from PySide import QtCore, QtGui, QtWidgets
except ImportError:
    from PySide6 import QtCore, QtGui, QtWidgets


PATH_ROLE = int(QtCore.Qt.ItemDataRole.UserRole)
KIND_ROLE = PATH_ROLE + 1
CHECKED = QtCore.Qt.CheckState.Checked
UNCHECKED = QtCore.Qt.CheckState.Unchecked


class BrowserTree(QtWidgets.QWidget):
    def __init__(
        self, on_visible=None, on_isolate=None, on_select=None, parent=None
    ):
        super().__init__(parent)
        self.on_visible = on_visible
        self.on_isolate = on_isolate
        self.on_select = on_select

        self.search = QtWidgets.QLineEdit(self)
        self.search.setPlaceholderText("Search parts")

        self.tree = QtWidgets.QTreeWidget(self)
        self.tree.setHeaderLabels(["Name", "Info"])
        self.tree.setSelectionMode(
            QtWidgets.QAbstractItemView.SelectionMode.SingleSelection
        )
        self.tree.setContextMenuPolicy(
            QtCore.Qt.ContextMenuPolicy.CustomContextMenu
        )
        self.tree.header().setSectionResizeMode(
            0, QtWidgets.QHeaderView.ResizeMode.ResizeToContents
        )
        self.tree.header().setStretchLastSection(True)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.search)
        layout.addWidget(self.tree)

        self.search.textChanged.connect(self._filter)
        self.tree.itemChanged.connect(self._visibility_changed)
        self.tree.itemSelectionChanged.connect(self._selection_changed)
        self.tree.customContextMenuRequested.connect(self._show_context_menu)

    def set_tree(self, tree: dict):
        blocker = QtCore.QSignalBlocker(self.tree)
        try:
            self.tree.clear()
            if tree:
                self._add_node(self.tree.invisibleRootItem(), tree)
            self.tree.expandAll()
        finally:
            del blocker
        self._filter(self.search.text())

    def _add_node(self, parent, node):
        kind = node.get("kind", "part")
        info = []
        if node.get("side"):
            info.append(str(node["side"]))
        elif node.get("mirrored"):
            info.append(f"mirror {node['mirrored']}")
        if node.get("linked"):
            info.append("linked")

        item = QtWidgets.QTreeWidgetItem(
            parent, [str(node.get("name", "")), ", ".join(info)]
        )
        item.setData(0, PATH_ROLE, node["path"])
        item.setData(0, KIND_ROLE, kind)
        item.setFlags(
            item.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable
        )
        item.setCheckState(0, CHECKED)

        if kind == "assembly":
            for child in node.get("children", []):
                self._add_node(item, child)
            if "joints" in node:
                joints = node.get("joints") or []
                folder = QtWidgets.QTreeWidgetItem(
                    item, [f"Joints ({len(joints)})", ""]
                )
                for joint in joints:
                    QtWidgets.QTreeWidgetItem(
                        folder,
                        [
                            f"{joint.get('a', '')} - "
                            f"{joint.get('b', '')}: "
                            f"{joint.get('kind', '')}",
                            "",
                        ],
                    )
        else:
            bodies = node.get("bodies") or {}
            QtWidgets.QTreeWidgetItem(
                item, [f"Bodies ({bodies.get('wood', 1)})", ""]
            )
            QtWidgets.QTreeWidgetItem(
                item, [f"Tools ({bodies.get('tool', 0)})", ""]
            )
            shop = QtWidgets.QTreeWidgetItem(item, ["Shop", ""])
            values = node.get("shop") or {}
            for key in ("species", "grain", "setup"):
                QtWidgets.QTreeWidgetItem(
                    shop, [key, str(values.get(key, ""))]
                )
        return item

    @staticmethod
    def _walk(item):
        yield item
        for index in range(item.childCount()):
            yield from BrowserTree._walk(item.child(index))

    def _set_visibility(self, items, visible):
        """Update silently, then notify once for every affected part."""
        items = list(items)
        paths = []
        blocker = QtCore.QSignalBlocker(self.tree)
        try:
            for item in items:
                kind = item.data(0, KIND_ROLE)
                if kind in ("assembly", "part"):
                    item.setCheckState(0, CHECKED if visible else UNCHECKED)
                if kind == "part":
                    paths.append(item.data(0, PATH_ROLE))
        finally:
            del blocker

        if self.on_visible is not None:
            for path in paths:
                self.on_visible(path, visible)

    def _visibility_changed(self, item, column):
        if column != 0:
            return
        kind = item.data(0, KIND_ROLE)
        visible = item.checkState(0) == CHECKED
        if kind == "assembly":
            self._set_visibility(self._walk(item), visible)
        elif kind == "part" and self.on_visible is not None:
            self.on_visible(item.data(0, PATH_ROLE), visible)

    def _selection_changed(self):
        selected = self.tree.selectedItems()
        if selected and selected[0].data(0, KIND_ROLE) == "part":
            if self.on_select is not None:
                self.on_select(selected[0].data(0, PATH_ROLE))

    def _filter(self, text):
        needle = text.casefold().strip()

        def visit(item):
            descendant_matches = False
            for index in range(item.childCount()):
                if visit(item.child(index)):
                    descendant_matches = True
            matches = not needle or needle in item.text(0).casefold()
            visible = matches or descendant_matches
            item.setHidden(not visible)
            if needle and descendant_matches:
                item.setExpanded(True)
            return visible

        for index in range(self.tree.topLevelItemCount()):
            visit(self.tree.topLevelItem(index))

    def _isolate(self, path):
        if self.on_isolate is not None:
            self.on_isolate(path)

    def _show_all(self):
        self._set_visibility(
            self._walk(self.tree.invisibleRootItem()), True
        )
        self._isolate(None)

    def _make_context_menu(self, item):
        if item is None or item.data(0, KIND_ROLE) != "part":
            return None
        path = item.data(0, PATH_ROLE)
        menu = QtWidgets.QMenu(self)
        isolate = menu.addAction("Isolate")
        isolate.triggered.connect(
            lambda checked=False, path=path: self._isolate(path)
        )
        show_all = menu.addAction("Show all")
        show_all.triggered.connect(lambda checked=False: self._show_all())
        return menu

    def _show_context_menu(self, position):
        menu = self._make_context_menu(self.tree.itemAt(position))
        if menu is not None:
            menu.aboutToHide.connect(menu.deleteLater)
            menu.popup(self.tree.viewport().mapToGlobal(position))
