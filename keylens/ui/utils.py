"""Small Qt helpers shared by the windows."""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from PIL import Image
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import QApplication, QWidget


def asset_path(name: str) -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        root = Path(sys._MEIPASS)  # type: ignore[attr-defined]
    else:
        root = Path(__file__).resolve().parents[2]
    return root / "assets" / name


def app_icon() -> QIcon:
    path = asset_path("keylens.svg")
    if path.exists():
        return QIcon(str(path))
    return QIcon()


def pil_to_qimage(image: Image.Image) -> QImage:
    rgba = image.convert("RGBA")
    data = rgba.tobytes("raw", "RGBA")
    qimage = QImage(data, rgba.width, rgba.height, rgba.width * 4, QImage.Format.Format_RGBA8888)
    # QImage does not own the Python bytes; copy before the buffer dies.
    return qimage.copy()


def pil_to_pixmap(image: Image.Image) -> QPixmap:
    return QPixmap.fromImage(pil_to_qimage(image))


def center_on_screen(widget: QWidget, parent: QWidget | None = None) -> None:
    if parent is not None and parent.isVisible():
        geometry = parent.frameGeometry()
        widget.move(geometry.center() - widget.rect().center())
        return
    screen = QApplication.primaryScreen()
    if screen is None:
        return
    available = screen.availableGeometry()
    widget.move(
        available.x() + (available.width() - widget.width()) // 2,
        available.y() + (available.height() - widget.height()) // 2,
    )


def format_time(timestamp: float) -> str:
    try:
        return time.strftime("%m-%d %H:%M:%S", time.localtime(timestamp))
    except (OSError, ValueError):
        return ""


def open_in_explorer(path: str | Path) -> None:
    import subprocess

    target = Path(path)
    if target.is_file():
        subprocess.Popen(["explorer", "/select,", os.fspath(target)])
    elif target.exists():
        os.startfile(os.fspath(target))  # type: ignore[attr-defined]
