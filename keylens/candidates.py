"""Helpers for visual click-target candidates (crop -> base64 PNG)."""
from __future__ import annotations

import base64
import io
import logging
from dataclasses import dataclass

from PIL import Image, ImageGrab

from .models import Rect, UICandidate, UIElementInfo
from .win32 import virtual_screen_rect

log = logging.getLogger(__name__)


@dataclass
class ClickSnapshot:
    image: Image.Image
    left: int
    top: int

    def contains(self, rect: Rect) -> bool:
        return (
            rect.x >= self.left
            and rect.y >= self.top
            and rect.x + rect.width <= self.left + self.image.width
            and rect.y + rect.height <= self.top + self.image.height
        )


def capture_click_snapshot(x: int, y: int, radius_x: int = 520, radius_y: int = 380) -> ClickSnapshot | None:
    """Capture a modest area around a click from the low-level hook thread."""
    left, top, width, height = virtual_screen_rect()
    x1 = max(left, int(x) - radius_x)
    y1 = max(top, int(y) - radius_y)
    x2 = min(left + width, int(x) + radius_x)
    y2 = min(top + height, int(y) + radius_y)
    if x2 - x1 < 8 or y2 - y1 < 8:
        return None
    try:
        image = ImageGrab.grab(bbox=(x1, y1, x2, y2), all_screens=True)
    except Exception as exc:  # noqa: BLE001
        log.warning("Could not capture click snapshot: %s", exc)
        return None
    return ClickSnapshot(image=image.convert("RGB"), left=x1, top=y1)


def encode_image_png(image: Image.Image, max_size: tuple[int, int] | None = None) -> str:
    image = image.convert("RGB")
    if max_size:
        max_w, max_h = max_size
        if image.width > max_w or image.height > max_h:
            image = image.copy()
            image.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def decode_image_png(data: str) -> Image.Image | None:
    if not data:
        return None
    try:
        raw = base64.b64decode(data)
        with Image.open(io.BytesIO(raw)) as image:
            return image.convert("RGB").copy()
    except (ValueError, OSError):
        return None


def crop_candidate(
    snapshot: ClickSnapshot,
    info: UIElementInfo,
    *,
    padding: int = 3,
) -> str:
    rect = info.rect
    x1 = max(snapshot.left, rect.x - padding)
    y1 = max(snapshot.top, rect.y - padding)
    x2 = min(snapshot.left + snapshot.image.width, rect.x + rect.width + padding)
    y2 = min(snapshot.top + snapshot.image.height, rect.y + rect.height + padding)
    if x2 <= x1 or y2 <= y1:
        return ""
    crop = snapshot.image.crop((x1 - snapshot.left, y1 - snapshot.top, x2 - snapshot.left, y2 - snapshot.top))
    return encode_image_png(crop)


def candidate_from_info(
    snapshot: ClickSnapshot,
    info: UIElementInfo,
    *,
    limit: int = 8,
) -> UICandidate | None:
    if not snapshot.contains(info.rect):
        return None
    png = crop_candidate(snapshot, info)
    if not png:
        return None
    label = info.display_name if info.identified else f"{info.control_type} 图标"
    return UICandidate(
        rect=Rect(info.rect.x, info.rect.y, info.rect.width, info.rect.height),
        image_png=png,
        label=label,
        source="uia",
        info=info,
    )


def manual_candidate(image: Image.Image, rect: Rect) -> UICandidate:
    # Keep the native crop for template matching; the UI scales only the icon.
    png = encode_image_png(image)
    return UICandidate(
        rect=Rect(rect.x, rect.y, image.width, image.height),
        image_png=png,
        label=f"手动截图 {image.width}×{image.height}",
        source="manual",
        info=None,
    )


def candidate_icon_bytes(candidate: UICandidate) -> bytes | None:
    if not candidate.image_png:
        return None
    try:
        return base64.b64decode(candidate.image_png)
    except ValueError:
        return None
