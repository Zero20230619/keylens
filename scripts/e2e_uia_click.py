"""Manual/CI desktop smoke test: record a UIA button click, then replay it.

This test moves the real mouse and injects input.  It opens its own topmost
window and clicks only that button, but run it on an interactive desktop, not
on a locked/RDP-disconnected session.

    python scripts/e2e_uia_click.py
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from keylens.win32 import click_at, enable_dpi_awareness  # noqa: E402

enable_dpi_awareness()

from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QVBoxLayout, QWidget  # noqa: E402

from keylens.models import LoopMode, Macro, TargetMode  # noqa: E402
from keylens.ocr import OcrService  # noqa: E402
from keylens.player import PlaybackOptions, Player, PlayerCallbacks  # noqa: E402
from keylens.recorder import Recorder, RecorderCallbacks  # noqa: E402


def main() -> int:
    app = QApplication([])
    window = QWidget()
    window.setWindowTitle("KeyLens E2E target")
    window.setWindowFlags(window.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)
    window.setGeometry(360, 260, 520, 300)
    layout = QVBoxLayout(window)
    label = QLabel("clicks: 0")
    label.setStyleSheet("font-size:24px;")
    button = QPushButton("E2E Target")
    button.setObjectName("e2eTarget")
    button.setStyleSheet("font-size:24px;padding:28px;")
    layout.addWidget(label)
    layout.addWidget(button)
    state = {"clicks": 0}

    def clicked() -> None:
        state["clicks"] += 1
        label.setText(f"clicks: {state['clicks']}")

    button.clicked.connect(clicked)
    window.show()
    window.raise_()
    window.activateWindow()
    for _ in range(12):
        app.processEvents()
        time.sleep(0.03)

    dpr = window.screen().devicePixelRatio()
    point = button.mapToGlobal(button.rect().center())
    px, py = int(point.x() * dpr), int(point.y() * dpr)
    recorded = []
    recorder = Recorder(RecorderCallbacks(on_step=recorded.append))
    recorder.configure(
        ignore_injected=False,  # synthetic input is the test input
        ignore_own_window=False,
        exclude_vks=set(),
    )
    reports = []

    def finish_player(report) -> None:  # noqa: ANN001
        reports.append(report)
        QTimer.singleShot(200, app.quit)

    def after_click() -> None:
        steps = recorder.stop()
        print(f"recorded {len(steps)} step(s)")
        for step in steps:
            print(
                " ",
                step.type,
                f"delay={step.delay_ms}ms",
                f"point=({step.x},{step.y})",
                step.ui.display_name if step.ui else "no UIA",
                step.target_mode,
                f"candidates={len(step.candidates)}",
            )
        assert steps, "nothing was recorded"
        # The interactive desktop may also receive unrelated wheel/mouse input
        # during this smoke run; isolate the click this script injected.
        click_steps = [item for item in steps if item.type.value == "click"]
        assert click_steps, "no click was recorded"
        step = click_steps[0]
        # UIA cannot always inspect a control in the *same* process from the
        # background enrichment thread.  Use a candidate when present; otherwise
        # this smoke test still validates the coordinate record/replay path.
        if step.candidates:
            step.selected_candidate_id = step.candidates[0].id
            step.target_mode = (
                TargetMode.ELEMENT if step.can_use_element else TargetMode.IMAGE
            )
        state["clicks"] = 0
        label.setText("clicks: 0")
        player = Player(
            OcrService(keep_history=False),
            PlayerCallbacks(on_finished=finish_player),
        )
        player.start(Macro(steps=[step], loop_mode=LoopMode.COUNT), PlaybackOptions())

    def start() -> None:
        assert recorder.start(), "could not install global hooks"
        QTimer.singleShot(350, click_target)

    def click_target() -> None:
        click_at(px, py, "left")
        QTimer.singleShot(350, after_click)

    QTimer.singleShot(100, start)
    QTimer.singleShot(8000, app.quit)
    app.exec()
    assert state["clicks"] == 1, state
    assert reports and not reports[0].errors, reports
    print("E2E PASS:", reports[0].summary())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
