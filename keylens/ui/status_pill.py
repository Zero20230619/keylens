"""Small click-through status pill shown while recording or playing."""
from __future__ import annotations

import ctypes
import time

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

user32 = ctypes.windll.user32
WDA_EXCLUDEFROMCAPTURE = 0x00000011


class StatusPill(QWidget):
    def __init__(self) -> None:
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._mode = ""
        self._detail = ""
        self._started = 0.0
        self._finished_text = ""
        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._tick)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)
        self.resize(300, 48)

    def start_recording(self) -> None:
        self._start("REC", "准备捕获…")

    def start_playing(self) -> None:
        self._start("PLAY", "回放中…")

    def set_detail(self, text: str) -> None:
        self._detail = text
        self.update()

    def finish(self, text: str = "完成") -> None:
        self._mode = "DONE"
        self._detail = text
        self._finished_text = text
        self._timer.stop()
        self.update()
        self._hide_timer.start(2200)

    def stop_now(self) -> None:
        self._timer.stop()
        self._hide_timer.stop()
        self.hide()

    def _start(self, mode: str, detail: str) -> None:
        self._mode = mode
        self._detail = detail
        self._started = time.perf_counter()
        self._hide_timer.stop()
        self._reposition()
        self.show()
        self._timer.start()
        self._apply_capture_exclusion()

    def _apply_capture_exclusion(self) -> None:
        try:
            user32.SetWindowDisplayAffinity(int(self.winId()), WDA_EXCLUDEFROMCAPTURE)
        except Exception:  # noqa: BLE001
            pass

    def _reposition(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        self.move(area.right() - self.width() - 24, area.top() + 20)

    def _tick(self) -> None:
        self.update()

    def paintEvent(self, event) -> None:  # noqa: ANN001
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(1, 1, self.width() - 2, self.height() - 2)
        background = QColor(8, 20, 26, 235)
        border = QColor("#34505f")
        accent = QColor("#ffb84d")
        if self._mode == "PLAY":
            accent = QColor("#4de3c1")
        elif self._mode == "DONE":
            accent = QColor("#58a6ff")
        painter.setBrush(background)
        painter.setPen(QPen(border, 1))
        painter.drawRoundedRect(rect, 14, 14)
        # Pulsing dot.
        pulse = 0.55 + 0.45 * abs((time.perf_counter() * 1.6) % 2.0 - 1.0)
        dot_color = QColor(accent)
        dot_color.setAlphaF(pulse)
        painter.setBrush(dot_color)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QRectF(16, 17, 12, 12))
        painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        painter.setPen(accent)
        label = {"REC": "录制中", "PLAY": "回放中", "DONE": "已完成"}.get(self._mode, self._mode)
        painter.drawText(QRectF(38, 6, 80, 18), Qt.AlignmentFlag.AlignVCenter, label)
        painter.setFont(QFont("Microsoft YaHei UI", 9))
        painter.setPen(QColor("#d7e8ef"))
        elapsed = ""
        if self._mode in ("REC", "PLAY"):
            seconds = int(time.perf_counter() - self._started)
            elapsed = f"{seconds // 60:02d}:{seconds % 60:02d}  "
        text = f"{elapsed}{self._detail}"
        painter.drawText(
            QRectF(38, 24, self.width() - 52, 18),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            text,
        )
