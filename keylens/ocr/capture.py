"""Screen and clipboard image acquisition for OCR."""
from __future__ import annotations

import logging
from pathlib import Path

from PIL import Image, ImageGrab, ImageOps

from ..models import Rect
from ..win32 import MonitorInfo, enumerate_monitors, virtual_screen_rect

log = logging.getLogger(__name__)


class CaptureError(RuntimeError):
    pass


def _normalise(image: Image.Image | None) -> Image.Image:
    if image is None:
        raise CaptureError("没有获取到图像")
    if image.mode not in ("RGB", "L"):
        image = image.convert("RGB")
    return image


def capture_fullscreen(all_screens: bool = True) -> Image.Image:
    """Capture the physical virtual desktop."""
    try:
        image = ImageGrab.grab(all_screens=all_screens)
    except Exception as exc:  # noqa: BLE001 - Pillow raises platform errors
        raise CaptureError(f"屏幕截图失败：{exc}") from exc
    return _normalise(image)


def capture_monitor(index: int = 0) -> Image.Image:
    monitors = enumerate_monitors()
    if not monitors:
        return capture_fullscreen()
    index = max(0, min(index, len(monitors) - 1))
    monitor = monitors[index]
    left, top, right, bottom = monitor.rect
    try:
        image = ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True)
    except Exception as exc:  # noqa: BLE001
        raise CaptureError(f"截图失败：{exc}") from exc
    return _normalise(image)


def clamp_rect(rect: Rect) -> Rect:
    left, top, width, height = virtual_screen_rect()
    x1 = max(left, int(rect.x))
    y1 = max(top, int(rect.y))
    x2 = min(left + width, int(rect.x) + int(rect.width))
    y2 = min(top + height, int(rect.y) + int(rect.height))
    return Rect(x1, y1, max(0, x2 - x1), max(0, y2 - y1))


def capture_region(rect: Rect) -> Image.Image:
    safe = clamp_rect(rect)
    if safe.is_empty:
        raise CaptureError("截图区域为空或不在屏幕范围内")
    try:
        image = ImageGrab.grab(
            bbox=(safe.x, safe.y, safe.x + safe.width, safe.y + safe.height),
            all_screens=True,
        )
    except Exception as exc:  # noqa: BLE001
        raise CaptureError(f"区域截图失败：{exc}") from exc
    return _normalise(image)


def grab_clipboard_image() -> Image.Image:
    """Read a bitmap (or image file path) from the Windows clipboard."""
    try:
        value = ImageGrab.grabclipboard()
    except Exception as exc:  # noqa: BLE001
        raise CaptureError(f"读取剪贴板图片失败：{exc}") from exc
    if value is None:
        raise CaptureError("剪贴板中没有图片（请先复制图片或截图）")
    if isinstance(value, Image.Image):
        return _normalise(value)
    if isinstance(value, list) and value:
        path = Path(value[0])
        try:
            with Image.open(path) as image:
                return _normalise(image.copy())
        except Exception as exc:  # noqa: BLE001
            raise CaptureError(f"剪贴板中的图片文件无法打开：{exc}") from exc
    raise CaptureError("剪贴板内容不是可识别的图片")


def preprocess_for_ocr(image: Image.Image) -> Image.Image:
    """Improve contrast without changing pixel geometry."""
    if image.mode == "L":
        base = image
    else:
        base = image.convert("L")
    return ImageOps.autocontrast(base, cutoff=1)


def monitor_for_point(x: int, y: int) -> MonitorInfo:
    from ..win32 import monitor_from_point

    return monitor_from_point(x, y)
