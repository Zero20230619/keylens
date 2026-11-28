"""Standalone target window used by manual UIA/candidate smoke tests."""
from __future__ import annotations

import sys
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QPushButton, QHBoxLayout, QLabel, QVBoxLayout, QWidget


def main() -> None:
    app = QApplication(sys.argv)
    window = QWidget()
    window.setWindowTitle("KeyLens External Target")
    window.setWindowFlags(window.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)
    window.setGeometry(350, 250, 820, 260)
    layout = QVBoxLayout(window)
    label = QLabel("clicks: 0")
    label.setStyleSheet("font-size:24px;")
    row = QHBoxLayout()
    buttons = []
    for text in ("保存", "打开", "设置", "截图"):
        button = QPushButton(text)
        button.setObjectName("btn_" + text)
        button.setStyleSheet("font-size:22px;padding:20px;")
        row.addWidget(button)
        buttons.append(button)
    layout.addWidget(label)
    layout.addLayout(row)
    window.show()
    window.raise_()
    window.activateWindow()
    for _ in range(12):
        app.processEvents()
        time.sleep(0.03)
    dpr = window.screen().devicePixelRatio()
    point = buttons[0].mapToGlobal(buttons[0].rect().center())
    print(f"POINT={int(point.x() * dpr)},{int(point.y() * dpr)}", flush=True)
    print(f"HWND={int(window.winId())}", flush=True)
    app.exec()


if __name__ == "__main__":
    main()
