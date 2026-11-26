"""(Drafted by GPT/Codex 10-17-2026 from Rowan's brief; reviewed + tested by Rowan.) Shop library dialogs; the engine remains the source of truth."""

import json
import math

try:
    from PySide import QtCore, QtGui, QtWidgets
except ImportError:
    from PySide6 import QtCore, QtGui, QtWidgets


FEED_FIELDS = ("feed", "plunge", "depth_per_pass", "stepover", "rpm")


def _text(value):
    return "" if value is None else str(value)


def _number(value):
    return "" if value is None else f"{float(value):.4f}"


def _cell(value, editable=False):
    item = QtWidgets.QTableWidgetItem(_text(value))
    if not editable:
        item.setFlags(item.flags() & ~QtCore.Qt.ItemIsEditable)
    return item


def _table(headers, name):
    table = QtWidgets.QTableWidget(0, len(headers))
    table.setObjectName(name)
    table.setHorizontalHeaderLabels(headers)
    table.horizontalHeader().setStretchLastSection(True)
    table.setAlternatingRowColors(True)
    return table


def _fill(table, rows):
    rows = list(rows)
    blocker = QtCore.QSignalBlocker(table)
    try:
        table.setRowCount(len(rows))
        for row, values in enumerate(rows):
            for column, value in enumerate(values):
                table.setItem(row, column, _cell(value))
    finally:
        del blocker


def _tree(parent, data):
    entries = data.items() if isinstance(data, dict) else enumerate(data)
    for key, value in entries:
        nested = isinstance(value, (dict, list))
        item = QtWidgets.QTreeWidgetItem(
            parent, [str(key), "" if nested else _text(value)]
        )
        if nested:
            _tree(item, value)


class _LibraryDialog(QtWidgets.QDialog):
    def __init__(self, client, parent=None):
        super().__init__(parent)
        self.client = client
        self.setWindowTitle("Bois D'Arc Design - Shop Libraries")
        self.resize(1100, 650)
        layout = QtWidgets.QVBoxLayout(self)
        tabs = QtWidgets.QTabWidget(self)
        layout.addWidget(tabs)

        machines = QtWidgets.QTreeWidget()
        machines.setObjectName("machines_tree")
        machines.setHeaderLabels(["Key", "Value"])
        machines.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        tabs.addTab(machines, "Machines")
        _tree(machines, self._library("machines", {}))
        machines.expandToDepth(0)

        tools_page = QtWidgets.QWidget()
        tools_layout = QtWidgets.QVBoxLayout(tools_page)
        self.search = QtWidgets.QLineEdit()
        self.search.setObjectName("tools_search")
        self.search.setPlaceholderText("Search tools...")
        tools_layout.addWidget(self.search)
        self.tools = _table(
            ["T#", "Shop ID", "Brand", "Model", "Type", "Dia (in)",
             "Flute (in)", "Shank (in)", "OAL (in)", "Notes"], "tools_table"
        )
        self.tools.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        tools_layout.addWidget(self.tools)
        tabs.addTab(tools_page, "Tools")
        self.tool_rows = []
        self.search.textChanged.connect(self._filter_tools)
        self.tools.cellDoubleClicked.connect(self._edit_tool)
        self._refresh_tools()

        self.feeds = _table(
            ["Tool", "Material", "Operation", "Feed (IPM)", "Plunge (IPM)",
             "Depth/pass (in)", "Stepover (in)", "RPM", "Source"], "feeds_table"
        )
        tabs.addTab(self.feeds, "Feeds")
        self.feed_rows = sorted(self._library("feeds", {}).items())
        self.feeds.setRowCount(len(self.feed_rows))
        for row in range(len(self.feed_rows)):
            self._paint_feed(row)
        self.feeds.itemChanged.connect(self._edit_feed)

        materials = _table(
            ["Key", "Name", "Tangential movement", "Radial movement",
             "Design MC swing %", "Density lb/ft3", "Carving notes"],
            "materials_table"
        )
        tabs.addTab(materials, "Materials")
        fields = ("name", "movement_tangential", "movement_radial",
                  "design_mc_swing", "density_lb_ft3", "carving")
        _fill(materials, (
            [key] + [data.get(field) for field in fields]
            for key, data in sorted(self._library("materials", {}).items())
        ))

        posts = QtWidgets.QPlainTextEdit()
        posts.setObjectName("posts_text")
        posts.setReadOnly(True)
        posts.setPlainText(json.dumps(self._library("posts", {}), indent=2))
        tabs.addTab(posts, "Posts")

    def _warn(self, error):
        QtWidgets.QMessageBox.warning(self, "Bois D'Arc Design", str(error))

    def _library(self, kind, default):
        try:
            return self.client.library(kind=kind)
        except Exception as error:
            self._warn(error)
            return default

    def _refresh_tools(self):
        self.tool_rows = sorted(
            self._library("tools", self.tool_rows),
            key=lambda tool: int(tool["number"])
        )
        rows = []
        for tool in self.tool_rows:
            values = [tool.get(key) for key in
                      ("number", "shop_id", "brand", "model", "type")]
            values.extend(_number(tool.get(key)) for key in
                          ("dia_in", "flute_in", "shank_in", "oal_in"))
            values.append(tool.get("note", tool.get("notes", "")))
            rows.append(values)
        _fill(self.tools, rows)
        self._filter_tools()

    def _filter_tools(self, _text_changed=None):
        query = self.search.text().casefold()
        for row in range(self.tools.rowCount()):
            matches = any(
                query in self.tools.item(row, column).text().casefold()
                for column in range(self.tools.columnCount())
            )
            self.tools.setRowHidden(row, not matches)

    def _edit_tool(self, row, _column):
        tool = dict(self.tool_rows[row])
        editor = QtWidgets.QDialog(self)
        editor.setObjectName("tool_editor")
        editor.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        editor.setWindowTitle(f"Edit tool T{tool['number']}")
        form = QtWidgets.QFormLayout(editor)
        spins, initial, touched = {}, {}, set()
        for field, label in (("dia_in", "Dia (in)"),
                             ("flute_in", "Flute (in)"),
                             ("oal_in", "OAL (in)")):
            spin = QtWidgets.QDoubleSpinBox()
            spin.setObjectName(field)
            spin.setRange(0, 10)
            spin.setDecimals(4)
            spin.setValue(tool.get(field) or 0)
            initial[field] = spin.value()
            if tool.get(field) is None:
                spin.lineEdit().clear()
            spin.valueChanged.connect(
                lambda _value, key=field: touched.add(key)
            )
            spin.lineEdit().textEdited.connect(
                lambda _value, key=field: touched.add(key)
            )
            spins[field] = spin
            form.addRow(label, spin)
        original_note = _text(tool.get("note", tool.get("notes", "")))
        note = QtWidgets.QLineEdit(original_note)
        note.setObjectName("note")
        form.addRow("Note", note)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel
        )
        form.addRow(buttons)

        def save():
            changes = {}
            for field, spin in spins.items():
                spin.interpretText()
                if field in touched and (
                    tool.get(field) is None or spin.value() != initial[field]
                ):
                    changes[field] = spin.value()
            if note.text() != original_note:
                changes["note"] = note.text()
            if changes:
                try:
                    self.client.set_tool(number=int(tool["number"]), **changes)
                except Exception as error:
                    self._warn(error)
                    return
                self._refresh_tools()
            editor.accept()

        buttons.accepted.connect(save)
        buttons.rejected.connect(editor.reject)
        editor.open()

    def _paint_feed(self, row):
        key, data = self.feed_rows[row]
        values = key.split("|", 2)
        values += [_number(data.get(field)) for field in FEED_FIELDS]
        values.append(data.get("source", ""))
        blocker = QtCore.QSignalBlocker(self.feeds)
        try:
            for column, value in enumerate(values):
                item = _cell(value, editable=3 <= column <= 7)
                if column == 8 and data.get("source") == "joe":
                    item.setBackground(QtGui.QColor("#3a2a1a"))
                    item.setToolTip("Joe's own feed - always wins")
                self.feeds.setItem(row, column, item)
        finally:
            del blocker

    def _edit_feed(self, item):
        row, column = item.row(), item.column()
        if not 3 <= column <= 7:
            return
        key, previous = self.feed_rows[row]
        tool, material, operation = key.split("|", 2)
        try:
            value = float(item.text())
            if not math.isfinite(value):
                raise ValueError("Enter a finite number.")
            result = self.client.set_feed(
                tool=int(tool.removeprefix("T")), material=material,
                op=operation, **{FEED_FIELDS[column - 3]: value}
            )
            self.feed_rows[row] = (key, {**previous, **result})
        except Exception as error:
            self._paint_feed(row)
            self._warn(error)
            return
        self._paint_feed(row)


def open_library(client, parent=None) -> QtWidgets.QDialog:
    return _LibraryDialog(client, parent)
