"""(Drafted by GPT/Codex 10-17-2026 from Rowan's brief; reviewed + tested by Rowan.) Painted marking menu and a right-button hold/drag event filter."""

import math

try:
    from PySide import QtCore, QtGui, QtWidgets
except ImportError:
    from PySide6 import QtCore, QtGui, QtWidgets


def _local_position(event):
    if hasattr(event, "position"):
        return event.position()
    return QtCore.QPointF(event.pos())


def _global_position(event):
    if hasattr(event, "globalPosition"):
        return event.globalPosition().toPoint()
    return event.globalPos()


class PieMenu(QtWidgets.QWidget):
    DEAD_RADIUS = 30.0

    def __init__(self, items: list, parent=None):
        super().__init__(
            parent,
            QtCore.Qt.WindowType.Popup
            | QtCore.Qt.WindowType.FramelessWindowHint,
        )
        self.items = list(items)
        if len(self.items) > 8:
            raise ValueError("PieMenu supports at most eight items.")

        self.setAttribute(
            QtCore.Qt.WidgetAttribute.WA_TranslucentBackground, True
        )
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setFixedSize(260, 260)
        self._hover = None
        self._finished = False

    def sizeHint(self):
        return QtCore.QSize(260, 260)

    def popup(self, global_pos):
        self._finished = False
        self._hover = None
        self.move(
            global_pos.x() - self.width() // 2,
            global_pos.y() - self.height() // 2,
        )
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus(QtCore.Qt.FocusReason.PopupFocusReason)
        self.update()

    def _center(self):
        return QtCore.QPointF(self.width() / 2, self.height() / 2)

    def _radius(self):
        return min(self.width(), self.height()) / 2 - 5

    def _index_at(self, position):
        if not self.items:
            return None
        center = self._center()
        dx = position.x() - center.x()
        dy = position.y() - center.y()
        radius = math.hypot(dx, dy)
        if radius <= self.DEAD_RADIUS or radius > self._radius():
            return None

        # Zero degrees points upward; angles increase clockwise.
        angle = math.degrees(math.atan2(dx, -dy)) % 360
        step = 360.0 / len(self.items)
        return int(((angle + step / 2) % 360) / step)

    def _set_hover(self, position):
        index = self._index_at(position)
        if index != self._hover:
            self._hover = index
            self.update()

    def _activate(self, index):
        if self._finished:
            return
        self._finished = True
        callback = None if index is None else self.items[index][1]
        self.close()
        if callback is not None:
            callback()

    def _activate_at_global(self, position):
        local = QtCore.QPointF(self.mapFromGlobal(position))
        self._activate(self._index_at(local))

    def paintEvent(self, event):
        if not self.items:
            return

        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        center = self._center()
        radius = self._radius()
        outer = QtCore.QRectF(
            center.x() - radius, center.y() - radius,
            radius * 2, radius * 2,
        )

        hole = QtGui.QPainterPath()
        hole.addEllipse(center, self.DEAD_RADIUS, self.DEAD_RADIUS)
        step = 360.0 / len(self.items)
        label_radius = (self.DEAD_RADIUS + radius) / 2 + 5

        for index, (label, callback) in enumerate(self.items):
            path = QtGui.QPainterPath()
            path.moveTo(center)
            path.arcTo(outer, 90 + step / 2 - index * step, -step)
            path.closeSubpath()
            path = path.subtracted(hole)

            color = "#e8833a" if index == self._hover else "#2b2d31"
            painter.setBrush(QtGui.QColor(color))
            painter.setPen(QtGui.QPen(QtGui.QColor("#202125"), 1))
            painter.drawPath(path)

            angle = math.radians(index * step)
            x = center.x() + math.sin(angle) * label_radius
            y = center.y() - math.cos(angle) * label_radius
            text_rect = QtCore.QRectF(x - 40, y - 15, 80, 30)
            text = painter.fontMetrics().elidedText(
                str(label), QtCore.Qt.TextElideMode.ElideRight, 78
            )
            painter.save()
            painter.setClipPath(path)
            painter.setPen(QtGui.QColor("#e6e6e6"))
            painter.drawText(
                text_rect, QtCore.Qt.AlignmentFlag.AlignCenter, text
            )
            painter.restore()

    def mouseMoveEvent(self, event):
        self._set_hover(_local_position(event))
        event.accept()

    def leaveEvent(self, event):
        self._hover = None
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        self._activate(self._index_at(_local_position(event)))
        event.accept()

    def mouseReleaseEvent(self, event):
        self._activate(self._index_at(_local_position(event)))
        event.accept()

    def keyPressEvent(self, event):
        if event.key() == QtCore.Qt.Key.Key_Escape:
            self._activate(None)
            event.accept()
            return

        index = int(event.key()) - int(QtCore.Qt.Key.Key_1)
        if 0 <= index < len(self.items):
            self._activate(index)
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        self._finished = True
        super().closeEvent(event)


class _RightDragFilter(QtCore.QObject):
    def __init__(self, widget, make_items, hold_ms):
        super().__init__(widget)
        if hold_ms < 0:
            raise ValueError("hold_ms must be nonnegative.")

        self._widget = widget
        self._make_items = make_items
        self._pie = None
        self._pressed = False
        self._consume_release = False
        self._suppress_context = False
        self._press_global = QtCore.QPoint()
        self._last_global = QtCore.QPoint()

        self._timer = QtCore.QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(int(hold_ms))
        self._timer.timeout.connect(self._open)
        widget.installEventFilter(self)

    def _open(self):
        if not self._pressed:
            return
        self._timer.stop()
        if self._pie is not None:
            self._pie.removeEventFilter(self)
            self._pie.close()
            self._pie.deleteLater()

        self._pie = PieMenu(self._make_items(), self._widget)
        self._pie.installEventFilter(self)
        self._consume_release = True
        self._suppress_context = True
        self._pie.popup(self._last_global)

    def eventFilter(self, watched, event):
        event_type = event.type()
        right = QtCore.Qt.MouseButton.RightButton

        if watched is self._pie:
            if event_type == QtCore.QEvent.Type.MouseButtonRelease:
                if event.button() == right:
                    self._pressed = False
                    self._consume_release = False
                    self._timer.stop()
            elif event_type == QtCore.QEvent.Type.Hide:
                self._pressed = False
                self._timer.stop()
            elif event_type == QtCore.QEvent.Type.ContextMenu:
                return True
            return False

        if watched is not self._widget:
            return False

        if event_type == QtCore.QEvent.Type.MouseButtonPress:
            if event.button() == right:
                self._pressed = True
                self._consume_release = False
                self._suppress_context = False
                self._press_global = _global_position(event)
                self._last_global = QtCore.QPoint(self._press_global)
                self._timer.start()
                # A normal quick right click retains its original events.
                return False

        elif event_type == QtCore.QEvent.Type.MouseMove:
            if self._pressed and event.buttons() & right:
                self._last_global = _global_position(event)
                if self._pie is not None and self._pie.isVisible():
                    local = self._pie.mapFromGlobal(self._last_global)
                    self._pie._set_hover(QtCore.QPointF(local))
                    return True

                distance = QtCore.QLineF(
                    QtCore.QPointF(self._press_global),
                    QtCore.QPointF(self._last_global),
                ).length()
                if distance > 12:
                    self._open()
                    return True

        elif event_type == QtCore.QEvent.Type.MouseButtonRelease:
            if event.button() == right:
                self._timer.stop()
                self._pressed = False
                if self._consume_release:
                    self._consume_release = False
                    if self._pie is not None and self._pie.isVisible():
                        self._pie._activate_at_global(
                            _global_position(event)
                        )
                    return True
                return False

        elif event_type == QtCore.QEvent.Type.ContextMenu:
            if (
                self._suppress_context
                and event.reason()
                == QtGui.QContextMenuEvent.Reason.Mouse
            ):
                return True

        elif event_type in (
            QtCore.QEvent.Type.Hide,
            QtCore.QEvent.Type.WindowDeactivate,
        ):
            self._timer.stop()
            self._pressed = False

        return False


def install_right_drag(widget, make_items, hold_ms=250):
    """Install on the widget receiving mouse events and return the filter.

    For scroll views, install on their viewport. The filter is parented to
    widget; callers may also retain the return value for inspection.
    """
    return _RightDragFilter(widget, make_items, hold_ms)
