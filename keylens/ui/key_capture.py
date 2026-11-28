"""Dialog for capturing a single keyboard key to edit a keyboard step."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from ..win32 import user32, vk_name

_EXTENDED_VKS = {
    0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28,
    0x2D, 0x2E, 0x90, 0xA3, 0xA5, 0x5B, 0x5C, 0x5D, 0x6F,
}

_QT_SPECIAL_VKS = {
    int(Qt.Key.Key_Escape): 0x1B,
    int(Qt.Key.Key_Tab): 0x09,
    int(Qt.Key.Key_Backspace): 0x08,
    int(Qt.Key.Key_Return): 0x0D,
    int(Qt.Key.Key_Enter): 0x0D,
    int(Qt.Key.Key_Space): 0x20,
    int(Qt.Key.Key_Left): 0x25,
    int(Qt.Key.Key_Up): 0x26,
    int(Qt.Key.Key_Right): 0x27,
    int(Qt.Key.Key_Down): 0x28,
    int(Qt.Key.Key_Home): 0x24,
    int(Qt.Key.Key_End): 0x23,
    int(Qt.Key.Key_PageUp): 0x21,
    int(Qt.Key.Key_PageDown): 0x22,
    int(Qt.Key.Key_Insert): 0x2D,
    int(Qt.Key.Key_Delete): 0x2E,
    int(Qt.Key.Key_Shift): 0x10,
    int(Qt.Key.Key_Control): 0x11,
    int(Qt.Key.Key_Alt): 0x12,
    int(Qt.Key.Key_Meta): 0x5B,
    int(Qt.Key.Key_CapsLock): 0x14,
    int(Qt.Key.Key_NumLock): 0x90,
    int(Qt.Key.Key_ScrollLock): 0x91,
    int(Qt.Key.Key_Pause): 0x13,
    int(Qt.Key.Key_Menu): 0x5D,
}


def _qt_key_to_vk(key: int) -> int:
    if 0x41 <= key <= 0x5A or 0x30 <= key <= 0x39:
        return key
    if int(Qt.Key.Key_F1) <= key <= int(Qt.Key.Key_F24):
        return 0x6F + (key - int(Qt.Key.Key_F1) + 1)
    return _QT_SPECIAL_VKS.get(key, 0)


class _KeyCaptureEdit(QLineEdit):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setReadOnly(True)
        self.setPlaceholderText("在此按下按键…")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumHeight(56)
        self.setStyleSheet("font-size:18px;font-weight:600;")
        self.captured: tuple[int, int, bool, str] | None = None
        self.captured_signal = None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        vk = int(event.nativeVirtualKey() or 0)
        if vk == 0:
            # QTest / remote-injection fallback: Qt still knows the logical key.
            vk = _qt_key_to_vk(int(event.key()))
        if vk == 0:
            super().keyPressEvent(event)
            return
        scan = int(event.nativeScanCode() or 0)
        if scan == 0:
            scan = int(user32.MapVirtualKeyW(vk, 0))
        extended = vk in _EXTENDED_VKS
        name = vk_name(vk, scan, extended)
        self.captured = (vk, scan, extended, name)
        self.setText(f"{name}   (VK 0x{vk:02X} / Scan 0x{scan:02X})")
        if self.captured_signal:
            self.captured_signal()
        event.accept()

    def focusInEvent(self, event) -> None:  # noqa: ANN001
        super().focusInEvent(event)
        if self.captured is None:
            self.setText("请按下要模拟的键…")


class KeyCaptureDialog(QDialog):
    def __init__(self, parent: QWidget | None = None, initial: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle("捕获按键")
        self.setMinimumWidth(420)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        layout = QVBoxLayout(self)
        tip = QLabel("按下目标键。Shift、Ctrl、Alt 等修饰键也可以单独指定。")
        tip.setWordWrap(True)
        tip.setObjectName("Muted")
        layout.addWidget(tip)
        self.edit = _KeyCaptureEdit(self)
        self.edit.setText(initial)
        layout.addWidget(self.edit)
        self.hint = QLabel("可捕获 Esc；使用下方取消按钮放弃。")
        self.hint.setObjectName("Muted")
        layout.addWidget(self.hint)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_button.setText("使用此键")
        self.ok_button.setObjectName("Primary")
        self.ok_button.setEnabled(bool(initial))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.edit.captured_signal = lambda: self.ok_button.setEnabled(True)
        self.edit.setFocus(Qt.FocusReason.ActiveWindowFocusReason)

    def result_key(self) -> tuple[int, int, bool, str] | None:
        return self.edit.captured
