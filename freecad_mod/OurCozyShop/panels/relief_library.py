"""(Drafted by GPT/Codex 10-17-2026 from Rowan's brief; reviewed + tested by Rowan.) Relief library and shared asynchronous Qt helpers."""

try:
    from PySide import QtCore, QtGui, QtWidgets
except ImportError:
    from PySide6 import QtCore, QtGui, QtWidgets


class _Reply(QtCore.QObject):
    done = QtCore.Signal(int, object, object)


class _Task(QtCore.QRunnable):
    def __init__(self, token, function):
        super().__init__()
        self.token = token
        self.function = function
        self.reply = _Reply()

    def run(self):
        try:
            result, error = self.function(), None
        except Exception as exc:
            result, error = None, str(exc) or type(exc).__name__
        self.reply.done.emit(self.token, result, error)


class _Calls(QtCore.QObject):
    """Keep callbacks on the GUI thread and client calls on worker threads."""

    def __init__(self, parent):
        super().__init__(parent)
        self.pending = {}
        self.next_token = 0

    def run(self, function, success, failure):
        self.next_token += 1
        task = _Task(self.next_token, function)
        self.pending[self.next_token] = (task, success, failure)
        task.reply.done.connect(self._finish, QtCore.Qt.QueuedConnection)
        QtCore.QThreadPool.globalInstance().start(task)

    @QtCore.Slot(int, object, object)
    def _finish(self, token, result, error):
        entry = self.pending.pop(token, None)
        if entry is None:
            return
        task, success, failure = entry
        if error is None:
            success(result)
        else:
            failure(error)


class _Preview(QtWidgets.QLabel):
    """Rescale from the original pixmap whenever the available space changes."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.original = QtGui.QPixmap()
        self.setAlignment(QtCore.Qt.AlignCenter)
        self.setMinimumSize(180, 140)
        self.setSizePolicy(
            QtWidgets.QSizePolicy.Expanding,
            QtWidgets.QSizePolicy.Expanding,
        )
        self.setText("No preview")

    def set_image(self, path):
        self.original = QtGui.QPixmap(str(path)) if path else QtGui.QPixmap()
        self._fit()

    def _fit(self):
        if self.original.isNull():
            self.clear()
            self.setText("No preview")
        else:
            self.setPixmap(self.original.scaled(
                self.contentsRect().size(),
                QtCore.Qt.KeepAspectRatio,
                QtCore.Qt.SmoothTransformation,
            ))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()


class ReliefLibrary(QtWidgets.QWidget):
    placed = QtCore.Signal(dict)

    def __init__(self, client, doc=None, slot=None, parent=None):
        super().__init__(parent)
        self.client = client
        self.doc = doc
        self.slot = slot
        self._calls = _Calls(self)
        self._busy = False

        layout = QtWidgets.QVBoxLayout(self)
        search_row = QtWidgets.QHBoxLayout()
        self.search_box = QtWidgets.QLineEdit()
        self.search_box.setPlaceholderText(
            "Search reliefs (acanthus, horse, rose...)"
        )
        self.search_button = QtWidgets.QPushButton("Search")
        search_row.addWidget(self.search_box)
        search_row.addWidget(self.search_button)
        layout.addLayout(search_row)

        self.items = QtWidgets.QListWidget()
        self.items.setViewMode(QtWidgets.QListView.IconMode)
        self.items.setIconSize(QtCore.QSize(128, 128))
        self.items.setWordWrap(True)
        self.items.setResizeMode(QtWidgets.QListView.Adjust)
        self.items.setMovement(QtWidgets.QListView.Static)
        self.items.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        layout.addWidget(self.items)

        self.place_button = QtWidgets.QPushButton("Place in design")
        layout.addWidget(self.place_button)
        self.message = QtWidgets.QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)

        self.search_button.clicked.connect(self.search)
        self.search_box.returnPressed.connect(self.search)
        self.items.itemSelectionChanged.connect(self._update_place)
        self.items.itemDoubleClicked.connect(self._double_clicked)
        self.place_button.clicked.connect(self.place)
        self.search()

    def _set_busy(self, busy):
        self._busy = busy
        self.search_box.setEnabled(not busy)
        self.search_button.setEnabled(not busy)
        self.items.setEnabled(not busy)
        self._update_place()

    def _update_place(self):
        self.place_button.setEnabled(
            not self._busy
            and bool(self.doc)
            and bool(self.slot)
            and self.items.currentItem() is not None
        )

    def search(self):
        if self._busy:
            return
        client = self.client
        query = self.search_box.text()
        self._set_busy(True)
        self.message.setText("Loading reliefs...")

        def fetch():
            entries = []
            for asset in client.relief_library(query=query):
                asset = dict(asset)
                if asset.get("thumb") is None:
                    try:
                        asset["thumb"] = client.relief_thumb(id=asset["id"])
                    except Exception:
                        asset["thumb"] = None
                entries.append(asset)
            return entries

        self._calls.run(fetch, self._loaded, self._failed)

    def _loaded(self, entries):
        self.items.clear()
        placeholder = QtGui.QPixmap(128, 128)
        placeholder.fill(QtGui.QColor(160, 160, 160))
        for asset in entries:
            path = asset.get("thumb")
            pixmap = QtGui.QPixmap(str(path)) if path else QtGui.QPixmap()
            if pixmap.isNull():
                pixmap = placeholder
            label = (
                f"{asset['name']}\n"
                f"{asset['w_in']:g} x {asset['h_in']:g} in"
            )
            item = QtWidgets.QListWidgetItem(QtGui.QIcon(pixmap), label)
            item.setData(QtCore.Qt.UserRole, asset)
            item.setToolTip(
                f"Source: {asset.get('source', '')}\n"
                f"Engine: {asset.get('engine', '')}\n"
                f"Depth: {asset.get('depth_in', 0):g} in\n"
                f"Tags: {', '.join(asset.get('tags', []))}"
            )
            self.items.addItem(item)
        self.message.setText(f"{len(entries)} reliefs")
        self._set_busy(False)

    def _double_clicked(self, item):
        self.items.setCurrentItem(item)
        self.place()

    def place(self):
        item = self.items.currentItem()
        if self._busy or not self.doc or not self.slot or item is None:
            return
        asset = item.data(QtCore.Qt.UserRole)
        client, doc, slot = self.client, self.doc, self.slot
        asset_id = asset["id"]
        self._set_busy(True)
        self.message.setText("Placing relief...")
        self._calls.run(
            lambda: client.relief_place(doc=doc, id=asset_id, slot=slot),
            self._placed,
            self._failed,
        )

    def _placed(self, result):
        self.message.setText("Relief placed in design.")
        self._set_busy(False)
        self.placed.emit(result)

    def _failed(self, error):
        self.message.setText(error)
        self._set_busy(False)
