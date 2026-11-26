"""(Drafted by GPT/Codex 10-17-2026 from Rowan's brief; reviewed + tested by Rowan.) Version chips and confirmation-based restore requests."""

from datetime import datetime

try:
    from PySide import QtCore, QtGui, QtWidgets
except ImportError:
    from PySide6 import QtCore, QtGui, QtWidgets


class Timeline(QtWidgets.QWidget):
    def __init__(self, on_restore=None, parent=None):
        super().__init__(parent)
        self.on_restore = on_restore
        self.buttons = []
        self._current_button = None
        self._current_number = None

        self._group = QtWidgets.QButtonGroup(self)
        self._group.setExclusive(True)

        self.scroll = QtWidgets.QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(
            QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self.scroll.setVerticalScrollBarPolicy(
            QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )

        self._strip = QtWidgets.QWidget()
        self._row = QtWidgets.QHBoxLayout(self._strip)
        self._row.setContentsMargins(4, 4, 4, 4)
        self._row.setSpacing(4)
        self._row.setSizeConstraint(
            QtWidgets.QLayout.SizeConstraint.SetMinimumSize
        )
        self._row.addStretch()
        self.scroll.setWidget(self._strip)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.scroll)
        self.setFixedHeight(64)

    def sizeHint(self):
        return QtCore.QSize(480, 64)

    @staticmethod
    def _saved_text(saved):
        if isinstance(saved, (int, float)):
            return datetime.fromtimestamp(saved).strftime("%Y-%m-%d %H:%M:%S")
        return "" if saved is None else str(saved)

    def set_history(self, versions: list, history: list):
        for button in self.buttons:
            self._group.removeButton(button)
            self._row.removeWidget(button)
            button.hide()
            button.deleteLater()
        self.buttons.clear()
        self._current_button = None
        self._current_number = None

        for version in sorted(versions, key=lambda row: int(row["version"])):
            number = int(version["version"])
            version_hash = str(version.get("hash", ""))
            tooltip = self._saved_text(version.get("saved"))

            # The first matching entry is deterministic when many commands
            # record the same recipe hash.
            for entry in history:
                after = entry.get("after") or {}
                recipe = after.get("recipe")
                if isinstance(recipe, str) and recipe:
                    if version_hash.startswith(recipe):
                        tooltip += (
                            f" - {entry.get('command', '')}"
                            f" by {entry.get('caller', '')}"
                        )
                        break

            button = QtWidgets.QToolButton(self._strip)
            button.setText(f"v{number}")
            button.setToolTip(tooltip)
            button.setCheckable(True)
            button.setMinimumWidth(44)
            button.setFixedHeight(30)
            button.clicked.connect(
                lambda checked=False, n=number: self._request_restore(n)
            )
            self._group.addButton(button)
            self._row.insertWidget(self._row.count() - 1, button)
            self.buttons.append(button)
            self._current_button = button
            self._current_number = number

        if self._current_button is not None:
            self._current_button.setChecked(True)

    def _request_restore(self, number):
        # A click requests a restore; only new history changes the current chip.
        if self._current_button is not None:
            self._current_button.setChecked(True)
        if number == self._current_number:
            return

        answer = QtWidgets.QMessageBox.question(
            self,
            "Roll back",
            f"Go back to v{number}? A NEW version is made; nothing is lost.",
        )
        if answer == QtWidgets.QMessageBox.StandardButton.Yes:
            if self.on_restore is not None:
                self.on_restore(number)
