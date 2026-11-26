"""(Drafted by GPT/Codex 10-17-2026 from Rowan's brief; reviewed + tested by Rowan.) Nonblocking CAM workspace panel for FreeCAD's Qt environment."""
import html
import os

try:
    from PySide import QtCore, QtGui, QtWidgets
except ImportError:
    from PySide6 import QtCore, QtGui, QtWidgets


class _Signals(QtCore.QObject):
    finished = QtCore.Signal(object, object)


class _Call(QtCore.QRunnable):
    def __init__(self, function):
        super().__init__()
        self.function = function
        self.signals = _Signals()

    def run(self):
        try:
            result, error = self.function(), None
        except Exception as exc:
            result, error = None, exc
        self.signals.finished.emit(result, error)


class CamPanel(QtWidgets.QWidget):
    COLORS = {"green": "#4cc36b", "yellow": "#e0b84a", "red": "#e05252"}
    TERMINAL = {"done", "failed", "cancelled", "timeout"}
    FEEDS = {
        "feed": "Feed", "plunge": "Plunge",
        "depth_per_pass": "Depth/pass", "finish_feed": "Finish feed",
    }

    def __init__(self, client, doc, parent=None):
        super().__init__(parent)
        self.client, self.doc = client, doc
        self._task = self._callback = None
        self._pending_refresh = self._all_green = False
        self.job_id = self.setup = self.op = None
        self.items, self._rows = {}, {}
        self.editors, self._original, self.read_only = {}, {}, {}
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._poll)

        layout = QtWidgets.QVBoxLayout(self)
        splitter = QtWidgets.QSplitter()
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderLabel("Setups")
        self.tree.currentItemChanged.connect(self._selection)
        splitter.addWidget(self.tree)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        details = QtWidgets.QWidget()
        self.form = QtWidgets.QFormLayout(details)
        self.form.setFieldGrowthPolicy(
            QtWidgets.QFormLayout.AllNonFixedFieldsGrow)
        scroll.setWidget(details)
        splitter.addWidget(scroll)
        splitter.setStretchFactor(1, 1)
        layout.addWidget(splitter)

        self.apply_button = QtWidgets.QPushButton("Apply my change")
        self.apply_button.clicked.connect(self._apply)
        layout.addWidget(self.apply_button)
        bar = QtWidgets.QHBoxLayout()
        self.generate_setup = QtWidgets.QPushButton("Generate this setup")
        self.generate_all = QtWidgets.QPushButton("Generate all")
        self.cancel_button = QtWidgets.QPushButton("Cancel")
        self.publish_button = QtWidgets.QPushButton("Publish to River...")
        self.generate_setup.clicked.connect(lambda: self._generate(False))
        self.generate_all.clicked.connect(lambda: self._generate(True))
        self.cancel_button.clicked.connect(self._cancel)
        self.publish_button.clicked.connect(self._publish)
        self.progress = QtWidgets.QProgressBar()
        self.progress.setRange(0, 100)
        self.status = QtWidgets.QLabel("Ready")
        for widget in (self.generate_setup, self.generate_all,
                       self.cancel_button, self.progress, self.status,
                       self.publish_button):
            bar.addWidget(widget)
        layout.addLayout(bar)
        self.refresh()

    @classmethod
    def _icon(cls, light):
        pixmap = QtGui.QPixmap(16, 16)
        pixmap.fill(QtCore.Qt.transparent)
        painter = QtGui.QPainter(pixmap)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(QtGui.QColor(cls.COLORS.get(light, "#e0b84a")))
        painter.drawEllipse(2, 2, 12, 12)
        painter.end()
        return QtGui.QIcon(pixmap)

    def _label(self, title, value):
        label = QtWidgets.QLabel("—" if value is None else str(value))
        label.setTextFormat(QtCore.Qt.PlainText)
        label.setWordWrap(True)
        self.form.addRow(title, label)
        self.read_only[title] = label
        return label

    def _warning(self, error):
        QtWidgets.QMessageBox.warning(self, "Bois D'Arc Design", str(error))

    def _sync(self):
        busy = self._task is not None
        idle = not busy and self.job_id is None
        self.generate_setup.setEnabled(idle and self.setup is not None)
        self.generate_all.setEnabled(idle)
        self.cancel_button.setEnabled(not busy and self.job_id is not None)
        self.publish_button.setEnabled(idle and self._all_green is True)
        self.apply_button.setEnabled(idle and self.op is not None)
        for editor in self.editors.values():
            editor.setEnabled(idle)

    def _submit(self, function, callback):
        if self._task is not None:
            return
        self._callback = callback
        self._task = _Call(function)
        self._task.signals.finished.connect(
            self._finished, QtCore.Qt.QueuedConnection)
        self._sync()
        QtCore.QThreadPool.globalInstance().start(self._task)

    @QtCore.Slot(object, object)
    def _finished(self, result, error):
        callback = self._callback
        if error is not None:
            self._warning(error)
        self._task = self._callback = None
        callback(result, error)
        self._sync()
        if self._pending_refresh and self._task is None:
            self.refresh()

    def refresh(self):
        if self._task is not None:
            self._pending_refresh = True
            return
        self._pending_refresh = False
        self._all_green = False
        self._submit(lambda: self.client.cam_tree(doc=self.doc), self._loaded)

    def _loaded(self, data, error):
        if error is not None:
            return
        current = self.tree.currentItem()
        selected = current.data(0, QtCore.Qt.UserRole) if current else None
        self.tree.blockSignals(True)
        self.tree.clear()
        self.items, self._rows = {}, {}
        for setup in data.get("setups", []):
            top = QtWidgets.QTreeWidgetItem(
                [f'{setup["label"]}  [{setup["type"]}]'])
            top.setIcon(0, self._icon(setup.get("light")))
            top.setData(0, QtCore.Qt.UserRole, setup["id"])
            self.tree.addTopLevelItem(top)
            self.items[setup["id"]] = top
            self._rows[setup["id"]] = (setup, None)
            for op in setup.get("ops", []):
                child = QtWidgets.QTreeWidgetItem(
                    [f'{op["label"]} - T{op["tool"]}'])
                child.setIcon(0, self._icon(op.get("light")))
                child.setData(0, QtCore.Qt.UserRole, op["id"])
                top.addChild(child)
                self.items[op["id"]] = child
                self._rows[op["id"]] = (setup, op)
            top.setExpanded(True)
        target = self.items.get(selected) or self.tree.topLevelItem(0)
        self.tree.setCurrentItem(target)
        self.tree.blockSignals(False)
        self._all_green = data.get("all_green") is True
        self._selection(target)

    def _selection(self, current=None, previous=None):
        self.editors, self._original, self.read_only = {}, {}, {}
        while self.form.rowCount():
            self.form.removeRow(0)
        key = current.data(0, QtCore.Qt.UserRole) if current else None
        self.setup, self.op = self._rows.get(key, (None, None))
        if self.op is not None:
            op = self.op
            self._label("File", op.get("file"))
            self._label("Light", f'{op.get("light", "")} — {op.get("status", "")}')
            self._label("Masso minutes", op.get("masso_min"))
            self._label("Generated time", op.get("generated"))
            bit = QtWidgets.QSpinBox()
            bit.setRange(1, 99999)
            bit.setPrefix("T")
            bit.setValue(op["tool"])
            self.editors["tool"] = bit
            self.form.addRow("Bit", bit)
            for field, title in self.FEEDS.items():
                if field not in op.get("feeds", {}):
                    continue
                editor = QtWidgets.QDoubleSpinBox()
                editor.setDecimals(6)
                editor.setRange(0, 1_000_000_000)
                editor.setValue(op["feeds"][field])
                self.editors[field] = editor
                self.form.addRow(title, editor)
            self._original = {
                field: editor.value() for field, editor in self.editors.items()}
            self.why = QtWidgets.QTextBrowser()
            self.why.setReadOnly(True)
            self.why.setOpenLinks(False)
            self.why.setHtml("<br>".join(
                f"<b>{html.escape(str(choice))}</b>: {html.escape(str(reason))}"
                for choice, reason in op.get("why", {}).items()))
            self.form.addRow("Why", self.why)
        elif self.setup is not None:
            self._label("Zero", self.setup.get("zero", ""))
            self._label("Setup", self.setup.get("setup", ""))
            if self.setup.get("picture"):
                self.picture = QtWidgets.QLabel()
                pixmap = QtGui.QPixmap(self.setup["picture"])
                if pixmap.isNull():
                    self.picture.setText("Picture unavailable")
                else:
                    self.picture.setPixmap(pixmap.scaled(
                        560, 320, QtCore.Qt.KeepAspectRatio,
                        QtCore.Qt.SmoothTransformation))
                self.form.addRow("Picture", self.picture)
        self._sync()

    def _apply(self):
        if self.op is None or self.job_id is not None:
            return
        changes = [(field, editor.value())
                   for field, editor in self.editors.items()
                   if editor.value() != self._original[field]]
        if not changes:
            return
        client, doc, op_id = self.client, self.doc, self.op["id"]

        def save():
            for field, value in changes:
                client.cam_set(doc=doc, op_id=op_id, field=field, value=value)

        self._submit(save, lambda result, error: self.refresh())

    def _generate(self, all_setups):
        if self.job_id is not None or (not all_setups and self.setup is None):
            return
        args = {"doc": self.doc}
        if not all_setups:
            args["setup_id"] = self.setup["id"]
        self._submit(lambda: self.client.cam_generate(**args), self._started)

    def _started(self, result, error):
        if error is not None:
            self.status.setText(str(error))
            return
        self.job_id = result["job_id"] if isinstance(result, dict) else result
        self.progress.setValue(0)
        self.status.setText("Queued")
        self.timer.start()

    def _poll(self):
        if self.job_id is None or self._task is not None:
            return
        job_id = self.job_id
        self._submit(
            lambda: self.client.job_status(job_id=job_id), self._polled)

    def _polled(self, result, error):
        if error is not None:
            self.status.setText("Status unavailable; retrying")
            return
        state = result.get("status", "running")
        progress = result.get("progress")
        if isinstance(progress, (int, float)):
            self.progress.setValue(max(0, min(100, int(progress))))
        self.status.setText(f'{state}: {result.get("step") or ""}'.rstrip(": "))
        if state in self.TERMINAL:
            self.timer.stop()
            self.job_id = None
            if state == "done":
                self.progress.setValue(100)
            if result.get("error"):
                self.status.setText(f'{state}: {result["error"]}')
                self._warning(result["error"])
            self.refresh()

    def _cancel(self):
        if self.job_id is not None:
            job_id = self.job_id
            self._submit(
                lambda: self.client.cancel(job_id=job_id), self._cancelled)

    def _cancelled(self, result, error):
        if error is None:
            self.status.setText("Cancellation requested")
            self.timer.start()

    def _publish(self):
        if self._all_green is not True or self.job_id is not None:
            return
        folder = QtWidgets.QFileDialog.getExistingDirectory(
            self, "Publish to River", r"/path/to/shop-drive\River\Fusion 360 Post")
        if folder:
            self._submit(
                lambda: self.client.cam_publish(
                    doc=self.doc, dest_nc=os.path.join(folder, "NC")),
                self._published)

    def _published(self, result, error):
        if error is not None:
            return
        count = result
        if isinstance(result, dict):
            count = result.get("count", result.get("programs"))
        if isinstance(count, (list, tuple)):
            count = len(count)
        message = (f"Published {count} programs."
                   if isinstance(count, int) and not isinstance(count, bool)
                   else "Published; the engine returned no program count.")
        self.status.setText(message)
        QtWidgets.QMessageBox.information(self, "Bois D'Arc Design", message)
