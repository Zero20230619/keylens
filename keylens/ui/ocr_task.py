"""Background OCR task used by the main window for hotkey-recorded OCR steps."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QThread, Signal

from ..ocr import OCRResult


class OcrTask(QThread):
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, task: Callable[[], OCRResult], parent=None) -> None:  # noqa: ANN001
        super().__init__(parent)
        self._task = task

    def run(self) -> None:
        try:
            result = self._task()
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))
            return
        self.succeeded.emit(result)
