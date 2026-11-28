"""Full-screen translucent region selector.

One overlay per QScreen avoids mixed-DPI coordinate math.  Selection coordinates
are converted to physical virtual-screen pixels using that screen's device pixel
ratio, so the result can be fed directly to Pillow/Win32 without scaling bugs.
"""
from __future__ import annotations

import time
from typing import Callable

from PySide6.QtCore import QEventLoop, QPoint, QRect, Qt, Signal, QObject
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

from ..models import Rect
from ..win32 import MonitorInfo, enumerate_monitors


class _Overlay(QWidget):
    def __init__(self, controller: "RegionSelector", screen, pixmap: QPixmap, monitor: MonitorInfo) -> None:
        super().__init__(None)
        self._controller = controller
        self._screen = screen
        self._pixmap = pixmap
        self._monitor = monitor
        self._dpr = float(screen.devicePixelRatio())
        self._start: QPoint | None = None
        self._current: QPoint | None = None
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setGeometry(screen.geometry())
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def showEvent(self, event) -> None:  # noqa: ANN001
        super().showEvent(event)
        self.raise_()
        self.activateWindow()
        self.setFocus(Qt.FocusReason.ActiveWindowFocusReason)

    def paintEvent(self, event) -> None:  # noqa: ANN001
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.drawPixmap(0, 0, self._pixmap)
        selection = self._selection_rect()
        if selection is None or selection.width() < 2 or selection.height() < 2:
            painter.fillRect(self.rect(), QColor(4, 10, 14, 118))
            self._draw_hint(painter)
            return
        path = QPainterPath()
        path.addRect(self.rect().toRectF())
        cut = QPainterPath()
        cut.addRect(selection.toRectF())
        painter.fillPath(path.subtracted(cut), QColor(4, 10, 14, 135))
        painter.setPen(QPen(QColor("#4de3c1"), 2))
        painter.drawRect(selection.adjusted(0, 0, -1, -1))
        # Corner accents.
        painter.setPen(QPen(QColor("#c8fff2"), 3))
        length = min(26, max(8, selection.width() // 10), max(8, selection.height() // 10))
        for corner in (
            selection.topLeft(),
            selection.topRight(),
            selection.bottomLeft(),
            selection.bottomRight(),
        ):
            x, y = corner.x(), corner.y()
            sx = 1 if x == selection.left() else -1
            sy = 1 if y == selection.top() else -1
            painter.drawLine(x, y, x + sx * length, y)
            painter.drawLine(x, y, x, y + sy * length)
        width = int(round(selection.width() * self._dpr))
        height = int(round(selection.height() * self._dpr))
        label = f"{width} × {height}"
        painter.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        metrics = painter.fontMetrics()
        text_rect = metrics.boundingRect(label).adjusted(-8, -4, 8, 4)
        anchor = selection.bottomRight() + QPoint(8, 8)
        if anchor.x() + text_rect.width() > self.width():
            anchor.setX(selection.right() - text_rect.width() - 8)
        if anchor.y() + text_rect.height() > self.height():
            anchor.setY(selection.top() - text_rect.height() - 8)
        painter.fillRect(QRect(anchor, text_rect.size()), QColor(8, 27, 31, 225))
        painter.setPen(QColor("#c8fff2"))
        painter.drawText(QRect(anchor, text_rect.size()), Qt.AlignmentFlag.AlignCenter, label)
        self._draw_hint(painter)

    def _draw_hint(self, painter: QPainter) -> None:
        text = "拖拽框选 OCR 区域    ·    Esc / 右键取消"
        painter.setFont(QFont("Microsoft YaHei UI", 11, QFont.Weight.DemiBold))
        metrics = painter.fontMetrics()
        box = metrics.boundingRect(text).adjusted(-20, -10, 20, 10)
        x = (self.width() - box.width()) // 2
        y = 28
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(6, 20, 25, 225))
        painter.drawRoundedRect(QRect(x, y, box.width(), box.height()), 9, 9)
        painter.setPen(QColor("#dffcf6"))
        painter.drawText(QRect(x, y, box.width(), box.height()), Qt.AlignmentFlag.AlignCenter, text)

    def _selection_rect(self) -> QRect | None:
        if self._start is None or self._current is None:
            return None
        return QRect(self._start, self._current).normalized()

    def mousePressEvent(self, event) -> None:  # noqa: ANN001
        if event.button() == Qt.MouseButton.RightButton:
            self._controller.finish(None)
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self.activateWindow()
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self._start = event.position().toPoint()
            self._current = self._start
            self.grabMouse()
            self.update()

    def mouseMoveEvent(self, event) -> None:  # noqa: ANN001
        if self._start is not None:
            self._current = event.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: ANN001
        if event.button() != Qt.MouseButton.LeftButton or self._start is None:
            return
        self._current = event.position().toPoint()
        selection = self._selection_rect()
        self.releaseMouse()
        if selection is None or selection.width() < 4 or selection.height() < 4:
            self._controller.finish(None)
            return
        physical = Rect(
            self._monitor.x + int(round(selection.x() * self._dpr)),
            self._monitor.y + int(round(selection.y() * self._dpr)),
            int(round(selection.width() * self._dpr)),
            int(round(selection.height() * self._dpr)),
        )
        self._controller.finish(physical)

    def keyPressEvent(self, event) -> None:  # noqa: ANN001
        if event.key() == Qt.Key.Key_Escape:
            self._controller.finish(None)
            return
        super().keyPressEvent(event)


class RegionSelector(QObject):
    """Modal-ish region selector usable from event handlers.

    Usage:
        selector = RegionSelector(hide_windows=lambda: dlg.hide())
        rect = selector.select()   # physical Rect or None
    """

    finished = Signal(object)

    def __init__(self, hide_windows: Callable[[], None] | None = None) -> None:
        super().__init__()
        self._hide_windows = hide_windows
        self._overlays: list[_Overlay] = []
        self._result: Rect | None = None
        self._loop: QEventLoop | None = None
        self._closed = False

    def select(self) -> Rect | None:
        self._result = None
        self._closed = False
        if self._hide_windows:
            self._hide_windows()
        QApplication.processEvents()
        # Let DWM hide the dialog before grabbing the desktop.
        time.sleep(0.14)
        QApplication.processEvents()
        QGuiApplication.setOverrideCursor(Qt.CursorShape.CrossCursor)
        try:
            monitors = enumerate_monitors()
            by_device = {monitor.device: monitor for monitor in monitors}
            for screen in QGuiApplication.screens():
                monitor = by_device.get(screen.name())
                if monitor is None:
                    geom = screen.geometry()
                    monitor = MonitorInfo(
                        index=len(monitors),
                        device=screen.name(),
                        x=geom.x(),
                        y=geom.y(),
                        width=geom.width(),
                        height=geom.height(),
                        work_x=geom.x(),
                        work_y=geom.y(),
                        work_width=geom.width(),
                        work_height=geom.height(),
                    )
                pixmap = screen.grabWindow(0)
                overlay = _Overlay(self, screen, pixmap, monitor)
                self._overlays.append(overlay)
            for overlay in self._overlays:
                overlay.show()
            self._loop = QEventLoop()
            self.finished.connect(self._loop.quit)
            self._loop.exec()
            self._loop = None
            return self._result
        finally:
            QGuiApplication.restoreOverrideCursor()
            self._close_overlays()

    def finish(self, rect: Rect | None) -> None:
        if self._closed:
            return
        self._closed = True
        self._result = rect
        self.finished.emit(rect)
        if self._loop is not None:
            self._loop.quit()

    def _close_overlays(self) -> None:
        for overlay in self._overlays:
            try:
                overlay.releaseMouse()
                overlay.close()
                overlay.deleteLater()
            except RuntimeError:
                pass
        self._overlays.clear()
