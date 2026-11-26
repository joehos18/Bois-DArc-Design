"""(Drafted by GPT/Codex 10-17-2026 from Rowan's brief; reviewed + tested by Rowan.) Non-destructive relief tools for the selected design slot."""

import json

try:
    from PySide import QtCore, QtGui, QtWidgets
except ImportError:
    from PySide6 import QtCore, QtGui, QtWidgets

from .relief_library import _Calls, _Preview


def _spin(minimum, maximum, value, suffix=""):
    spin = QtWidgets.QDoubleSpinBox()
    spin.setDecimals(3)
    spin.setRange(minimum, maximum)
    spin.setValue(value)
    spin.setSingleStep(0.01)
    spin.setSuffix(suffix)
    return spin


class ReliefTools(QtWidgets.QWidget):
    def __init__(self, client, doc, parent=None):
        super().__init__(parent)
        self.client, self.doc = client, doc
        self._calls = _Calls(self)
        self._busy = False

        layout = QtWidgets.QVBoxLayout(self)
        self.slot_picker = QtWidgets.QComboBox()
        layout.addWidget(self.slot_picker)
        self.preview = _Preview()
        layout.addWidget(self.preview, 1)

        self.tools = QtWidgets.QWidget()
        self.tool_rows = QtWidgets.QVBoxLayout(self.tools)
        self.tool_rows.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.tools)

        self.depth_factor = _spin(0.1, 3.0, 1.0)
        self.depth_apply = self._row(
            "Depth x", [self.depth_factor], "scale_depth",
            lambda: {"factor": self.depth_factor.value()},
        )
        self.smooth_sigma = _spin(0, 0.25, 0.02, " in")
        self._row(
            "Smooth", [self.smooth_sigma], "smooth",
            lambda: {"sigma_in": self.smooth_sigma.value()},
        )
        self.flatten_power = _spin(0.3, 1.0, 1.0)
        self._row(
            "Flatten", [self.flatten_power], "flatten",
            lambda: {"power": self.flatten_power.value()},
        )
        self.lift_amount = _spin(0, 0.1, 0, " in")
        self._row(
            "Lift background", [self.lift_amount], "lift_background",
            lambda: {"amount": self.lift_amount.value()},
        )
        self.feather_width = _spin(0, 1.0, 0.1, " in")
        self._row(
            "Feather edges", [self.feather_width], "feather",
            lambda: {"width_in": self.feather_width.value()},
        )
        self.mirror_axis = QtWidgets.QComboBox()
        self.mirror_axis.addItems(["x", "y"])
        self.mirror_apply = self._row(
            "Mirror", [self.mirror_axis], "mirror",
            lambda: {"axis": self.mirror_axis.currentText()},
        )

        self.crop_spins = {}
        crop_controls = []
        for name, default in (("x0", 0), ("y0", 0), ("x1", 1), ("y1", 1)):
            spin = _spin(0, 1, default)
            spin.setAccessibleName(name)
            self.crop_spins[name] = spin
            crop_controls.extend([QtWidgets.QLabel(name), spin])
        self._row(
            "Crop", crop_controls, "crop",
            lambda: {name: spin.value() for name, spin in self.crop_spins.items()},
        )

        self.combine_id = QtWidgets.QLineEdit()
        self.combine_id.setPlaceholderText("Library id")
        self.combine_mode = QtWidgets.QComboBox()
        self.combine_mode.addItems(["add", "max", "subtract"])
        self.combine_weight = _spin(0, 10, 1)
        self._row(
            "Combine with",
            [self.combine_id, self.combine_mode,
             QtWidgets.QLabel("Weight"), self.combine_weight],
            "combine",
            lambda: {
                "other_id": self.combine_id.text().strip(),
                "mode": self.combine_mode.currentText(),
                "weight": self.combine_weight.value(),
            },
        )

        layout.addWidget(QtWidgets.QLabel("History"))
        self.history = QtWidgets.QListWidget()
        layout.addWidget(self.history)
        self.message = QtWidgets.QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.slot_picker.currentIndexChanged.connect(self._slot_changed)
        self.refresh()

    def _row(self, label, controls, op, parameters):
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel(label))
        for control in controls:
            row.addWidget(control)
        button = QtWidgets.QPushButton("Apply")
        button.clicked.connect(
            lambda checked=False: self.apply(op, parameters())
        )
        row.addWidget(button)
        self.tool_rows.addLayout(row)
        return button

    def _set_busy(self, busy):
        self._busy = busy
        self.slot_picker.setEnabled(not busy and self.slot_picker.count() > 0)
        self.tools.setEnabled(not busy and self.slot_picker.currentData() is not None)

    def _slot_changed(self, index):
        if index >= 0 and not self._busy:
            self.refresh()

    def apply(self, op, parameters):
        if self._busy or self.slot_picker.currentData() is None:
            return
        if op == "crop" and (
            parameters["x0"] >= parameters["x1"]
            or parameters["y0"] >= parameters["y1"]
        ):
            self.message.setText("Crop needs x0 < x1 and y0 < y1.")
            return
        if op == "combine" and not parameters["other_id"]:
            self.message.setText("Enter a library id to combine.")
            return
        self.refresh((op, parameters))

    def refresh(self, edit=None):
        if self._busy:
            return
        client, doc = self.client, self.doc
        selected = self.slot_picker.currentData()
        self._set_busy(True)
        self.message.setText("Updating relief...")
        self.preview.set_image(None)

        def fetch():
            if edit is not None:
                op, parameters = edit
                client.relief_edit(doc=doc, slot=selected, op=op, **parameters)
            slots = client.relief_slots(doc=doc)
            current = next(
                (entry for entry in slots if entry["slot"] == selected),
                slots[0] if slots else None,
            )
            path, error = None, ""
            if current is not None:
                try:
                    path = client.relief_preview(doc=doc, slot=current["slot"])
                except Exception as exc:
                    error = str(exc) or type(exc).__name__
            return slots, current, path, error

        self._calls.run(fetch, self._loaded, self._failed)

    def _loaded(self, result):
        slots, current, path, error = result
        blocked = self.slot_picker.blockSignals(True)
        self.slot_picker.clear()
        for entry in slots:
            self.slot_picker.addItem(entry["slot"], entry["slot"])
        if current is not None:
            self.slot_picker.setCurrentIndex(
                self.slot_picker.findData(current["slot"])
            )
        self.slot_picker.blockSignals(blocked)
        self.history.clear()
        for entry in current.get("history", []) if current else []:
            text = json.dumps(entry, ensure_ascii=False) if isinstance(entry, dict) else str(entry)
            self.history.addItem(text)
        self.preview.set_image(path)
        self.message.setText(error or ("" if slots else "This design has no relief slots."))
        self._set_busy(False)

    def _failed(self, error):
        self.message.setText(error)
        self._set_busy(False)
