"""(Drafted by GPT/Codex 10-17-2026 from Rowan's brief; reviewed + tested by Rowan.) Picture-to-relief creation with asynchronous submission and polling."""

try:
    from PySide import QtCore, QtGui, QtWidgets
except ImportError:
    from PySide6 import QtCore, QtGui, QtWidgets

from .relief_library import _Calls, _Preview


class CozyCreate(QtWidgets.QWidget):
    created = QtCore.Signal(dict)

    def __init__(self, client, parent=None):
        super().__init__(parent)
        self.client = client
        self._calls = _Calls(self)
        self.job_id = None
        self._active = False
        self._polling = False
        self._cancel_requested = False
        self.engine_buttons = {}

        layout = QtWidgets.QVBoxLayout(self)
        self.form = QtWidgets.QWidget()
        form = QtWidgets.QFormLayout(self.form)
        layout.addWidget(self.form)
        picture_row = QtWidgets.QHBoxLayout()
        self.picture = QtWidgets.QLineEdit()
        self.browse_button = QtWidgets.QPushButton("Browse...")
        picture_row.addWidget(self.picture)
        picture_row.addWidget(self.browse_button)
        form.addRow("Picture", picture_row)
        self.width = QtWidgets.QDoubleSpinBox()
        self.width.setDecimals(3)
        self.width.setRange(0.01, 1000)
        self.width.setValue(6)
        self.width.setSuffix(" in")
        self.depth = QtWidgets.QDoubleSpinBox()
        self.depth.setDecimals(3)
        self.depth.setRange(0.001, 100)
        self.depth.setValue(0.5)
        self.depth.setSingleStep(0.01)
        self.depth.setSuffix(" in")
        self.name = QtWidgets.QLineEdit()
        form.addRow("Width", self.width)
        form.addRow("Depth", self.depth)
        form.addRow("Name", self.name)
        self.engine_group = QtWidgets.QButtonGroup(self)
        self.engine_group.setExclusive(True)
        self.engine_rows = QtWidgets.QVBoxLayout()
        form.addRow("Engine", self.engine_rows)

        actions = QtWidgets.QHBoxLayout()
        self.make_button = QtWidgets.QPushButton("Make the relief")
        self.make_button.setEnabled(False)
        self.cancel_button = QtWidgets.QPushButton("Cancel")
        self.cancel_button.setEnabled(False)
        actions.addWidget(self.make_button)
        actions.addWidget(self.cancel_button)
        layout.addLayout(actions)
        self.progress = QtWidgets.QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        self.step = QtWidgets.QLabel("Loading engines...")
        self.step.setWordWrap(True)
        layout.addWidget(self.step)
        self.gate = QtWidgets.QLabel()
        self.gate.setWordWrap(True)
        layout.addWidget(self.gate)
        self.preview = _Preview()
        layout.addWidget(self.preview, 1)

        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.poll)
        self.browse_button.clicked.connect(self.browse)
        self.make_button.clicked.connect(self.make)
        self.cancel_button.clicked.connect(self.cancel)
        self._calls.run(client.create_options, self._options_loaded, self._options_failed)

    def _options_loaded(self, options):
        for option in options:
            text = f"{option['label']} — {option['cost_text']}"
            if not option["allowed"]:
                text += f"\n{option.get('why_not') or 'Unavailable'}"
            button = QtWidgets.QRadioButton(text)
            button.setEnabled(bool(option["allowed"]))
            button.setToolTip(option.get("why_not") or "")
            self.engine_group.addButton(button)
            self.engine_rows.addWidget(button)
            self.engine_buttons[option["engine"]] = button
            if option["allowed"] and self.engine_group.checkedButton() is None:
                button.setChecked(True)
        available = self.engine_group.checkedButton() is not None
        self.make_button.setEnabled(available)
        self.step.setText("Ready" if available else "No engines are available.")

    def _options_failed(self, error):
        self.step.setText(f"Could not load engines: {error}")

    def browse(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Choose a picture", self.picture.text(),
            "Pictures (*.png *.jpg *.jpeg *.webp)",
        )
        if path:
            self.picture.setText(path)

    def _set_active(self, active):
        self._active = active
        self.form.setEnabled(not active)
        self.make_button.setEnabled(
            not active and self.engine_group.checkedButton() is not None
        )

    def make(self):
        if self._active:
            return
        engine = next(
            (key for key, button in self.engine_buttons.items()
             if button.isChecked() and button.isEnabled()), None,
        )
        if engine is None:
            self.step.setText("Choose an available engine.")
            return
        if not self.picture.text().strip() or not self.name.text().strip():
            self.step.setText("Choose a picture and enter a name.")
            return
        arguments = dict(
            picture=self.picture.text().strip(), engine=engine,
            width_in=self.width.value(), depth_in=self.depth.value(),
            name=self.name.text().strip(),
        )
        client = self.client
        self._set_active(True)
        self.progress.setValue(0)
        self.gate.clear()
        self.preview.set_image(None)
        self.step.setText("Submitting...")
        self._calls.run(
            lambda: client.cozy_create(**arguments), self._started, self._start_failed
        )

    def _started(self, job_id):
        self.job_id = job_id
        self.cancel_button.setEnabled(True)
        self.step.setText("Waiting for the engine...")
        self.timer.start()

    def _start_failed(self, error):
        self._finish_active()
        self.step.setText(error)

    def poll(self):
        if self.job_id is None or self._polling or self._cancel_requested:
            return
        client, job_id = self.client, self.job_id
        self._polling = True
        self._calls.run(
            lambda: client.job_status(job_id=job_id), self._polled, self._poll_failed
        )

    def _polled(self, answer):
        self._polling = False
        status = str(answer.get("status", "")).lower()
        try:
            progress = int(float(answer.get("progress", 0)))
        except (TypeError, ValueError, OverflowError):
            progress = 0
        self.progress.setValue(max(0, min(100, progress)))
        self.step.setText(str(answer.get("step") or status))
        if status == "done":
            result = answer.get("result") or {}
            gate = result.get("gate") or {}
            notes = gate.get("notes") or []
            if isinstance(notes, (list, tuple)):
                notes = "\n".join(str(note) for note in notes)
            self.gate.setText(
                ("PASS" if gate.get("pass") else "FAIL")
                + (f"\n{notes}" if notes else "")
            )
            self.preview.set_image(result.get("preview"))
            self.progress.setValue(100)
            self._finish_active()
            self.created.emit(result)
        elif status in ("failed", "error", "cancelled", "canceled"):
            self.step.setText(str(answer.get("error") or answer.get("step") or status))
            self._finish_active()
        elif self._cancel_requested:
            self._send_cancel()

    def _poll_failed(self, error):
        self._polling = False
        self.step.setText(f"Status unavailable; will retry: {error}")
        if self._cancel_requested:
            self._send_cancel()

    def cancel(self):
        if self.job_id is None or self._cancel_requested:
            return
        self._cancel_requested = True
        self.cancel_button.setEnabled(False)
        self.timer.stop()
        self.step.setText("Requesting cancellation...")
        if not self._polling:
            self._send_cancel()

    def _send_cancel(self):
        client, job_id = self.client, self.job_id
        self._calls.run(
            lambda: client.cancel(job_id=job_id), self._cancel_ack, self._cancel_failed
        )

    def _cancel_ack(self, answer):
        self._cancel_requested = False
        self.step.setText("Cancellation requested; waiting for the engine...")
        self.timer.start()

    def _cancel_failed(self, error):
        self._cancel_requested = False
        self.cancel_button.setEnabled(True)
        self.step.setText(f"Cancellation failed: {error}")
        self.timer.start()

    def _finish_active(self):
        self.timer.stop()
        self.job_id = None
        self._polling = False
        self._cancel_requested = False
        self.cancel_button.setEnabled(False)
        self._set_active(False)
