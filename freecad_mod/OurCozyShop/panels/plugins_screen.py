"""(Drafted by GPT/Codex 10-17-2026 from Rowan's brief; reviewed + tested by Rowan.) Plugin inventory, enablement, and installation."""

try:
    from PySide import QtCore, QtGui, QtWidgets
except ImportError:
    from PySide6 import QtCore, QtGui, QtWidgets


def _messages(value):
    if isinstance(value, str):
        return [value] if value else []
    return [str(message) for message in (value or [])]


class _PluginsDialog(QtWidgets.QDialog):
    def __init__(self, client, parent=None):
        super().__init__(parent)
        self.client = client
        self.entries = {}
        self.setWindowTitle("Bois D'Arc Design - Plugins")
        self.resize(900, 500)
        layout = QtWidgets.QVBoxLayout(self)
        self.table = QtWidgets.QTableWidget(0, 7)
        self.table.setObjectName("plugins_table")
        self.table.setHorizontalHeaderLabels(
            ["Enabled", "Plugin", "Label", "Version", "Author",
             "Permissions", "Status"]
        )
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setAlternatingRowColors(True)
        layout.addWidget(self.table)

        buttons = QtWidgets.QHBoxLayout()
        folder = QtWidgets.QPushButton("Install from folder...")
        archive = QtWidgets.QPushButton("Install from .zip...")
        refresh = QtWidgets.QPushButton("Refresh")
        folder.setObjectName("install_folder")
        archive.setObjectName("install_zip")
        refresh.setObjectName("refresh_plugins")
        folder.clicked.connect(self._choose_folder)
        archive.clicked.connect(self._choose_zip)
        refresh.clicked.connect(self.refresh)
        for button in (folder, archive, refresh):
            buttons.addWidget(button)
        buttons.addStretch()
        layout.addLayout(buttons)
        note = QtWidgets.QLabel(
            "Plugins run in their own worker process and can never reach the Masso."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        self.table.itemChanged.connect(self._toggle)
        self.refresh()

    def _warn(self, error):
        QtWidgets.QMessageBox.warning(self, "Bois D'Arc Design", str(error))

    def refresh(self):
        try:
            entries = self.client.plugins()
        except Exception as error:
            self._warn(error)
            return
        self.entries = {name: dict(data) for name, data in entries.items()}
        blocker = QtCore.QSignalBlocker(self.table)
        try:
            self.table.setRowCount(len(entries))
            for row, (name, data) in enumerate(sorted(entries.items())):
                manifest = data.get("manifest") or {}
                errors = _messages(data.get("errors"))
                warnings = _messages(data.get("warnings"))
                status = "OK" if data.get("ok") else (
                    "BROKEN: " + (errors[0] if errors else "Unknown error")
                )
                if warnings:
                    status += " / warning: " + warnings[0]
                values = [
                    "", name, data.get("label", manifest.get("label", "")),
                    manifest.get("version", ""), manifest.get("author", ""),
                    ", ".join(_messages(manifest.get("permissions"))), status
                ]
                for column, value in enumerate(values):
                    item = QtWidgets.QTableWidgetItem(
                        "" if value is None else str(value)
                    )
                    item.setFlags(item.flags() & ~QtCore.Qt.ItemIsEditable)
                    if column == 0:
                        item.setFlags(item.flags() | QtCore.Qt.ItemIsUserCheckable)
                        item.setData(QtCore.Qt.UserRole, name)
                        item.setCheckState(
                            QtCore.Qt.Checked if data.get("enabled")
                            else QtCore.Qt.Unchecked
                        )
                        if not data.get("ok"):
                            item.setFlags(item.flags() & ~QtCore.Qt.ItemIsEnabled)
                    self.table.setItem(row, column, item)
        finally:
            del blocker

    def _toggle(self, item):
        if item.column() != 0:
            return
        name = item.data(QtCore.Qt.UserRole)
        entry = self.entries[name]
        if not entry.get("ok"):
            return
        enabled = item.checkState() == QtCore.Qt.Checked
        previous = bool(entry.get("enabled"))
        if enabled == previous:
            return
        try:
            self.client.set_plugin_enabled(name=name, enabled=enabled)
        except Exception as error:
            blocker = QtCore.QSignalBlocker(self.table)
            try:
                item.setCheckState(
                    QtCore.Qt.Checked if previous else QtCore.Qt.Unchecked
                )
            finally:
                del blocker
            self._warn(error)
            return
        entry["enabled"] = enabled

    def _choose_folder(self):
        path = QtWidgets.QFileDialog.getExistingDirectory(
            self, "Install plugin from folder"
        )
        self._install(path)

    def _choose_zip(self):
        path, _selected_filter = QtWidgets.QFileDialog.getOpenFileName(
            self, "Install plugin from .zip", "", "ZIP archives (*.zip)"
        )
        self._install(path)

    def _install(self, path):
        if not path:
            return
        try:
            result = self.client.install_plugin(source=path)
        except Exception as error:
            self._warn(error)
            return
        self.refresh()
        warnings = _messages((result or {}).get("warnings"))
        if warnings:
            self._warn("\n".join(warnings))


def open_plugins(client, parent=None) -> QtWidgets.QDialog:
    return _PluginsDialog(client, parent)
