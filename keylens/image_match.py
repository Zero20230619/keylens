"""Screen template matching for manually captured click targets."""
from __future__ import annotations

import io
import logging
from dataclasses import dataclass

from PIL import Image

from .ocr.capture import capture_fullscreen
from .win32 import virtual_screen_rect

log = logging.getLogger(__name__)


class ImageMatchUnavailable(RuntimeError):
    pass


@dataclass
class TemplateMatch:
    x: int
    y: int
    width: int
    height: int
    score: float
    scale: float

    @property
    def center(self) -> tuple[int, int]:
        return self.x + self.width // 2, self.y + self.height // 2


def _cv2():
    try:
        import cv2  # type: ignore
        import numpy as np  # type: ignore
    except Exception as exc:  # noqa: BLE001
        raise ImageMatchUnavailable(
            "截图目标定位需要 OpenCV。请重新运行 run.bat，或执行 "
            "`.venv\\Scripts\\python.exe -m pip install opencv-python-headless`。"
        ) from exc
    return cv2, np


def _decode_template(template_png: bytes) -> Image.Image:
    with Image.open(io.BytesIO(template_png)) as image:
        return image.convert("RGB").copy()


def find_template(
    screen: Image.Image,
    template_png: bytes,
    *,
    threshold: float = 0.82,
    scales: tuple[float, ...] = (1.0, 0.9, 1.1),
    origin: tuple[int, int] | None = None,
) -> TemplateMatch | None:
    """Find a PNG template in a screenshot.

    Returns global physical-screen coordinates.  The best normalized
    correlation across the supplied scales is used; 0.82 works well for
    anti-aliased UI icons, at the cost of accepting slightly shifted matches.
    """
    if not template_png:
        return None
    if origin is None:
        left, top, _, _ = virtual_screen_rect()
    else:
        left, top = origin
    cv2, np = _cv2()
    template_image = _decode_template(template_png)
    if template_image.width < 4 or template_image.height < 4:
        return None
    screen_rgb = screen.convert("RGB")
    if template_image.width > screen_rgb.width or template_image.height > screen_rgb.height:
        return None
    screen_np = np.array(screen_rgb)
    screen_gray = cv2.cvtColor(screen_np, cv2.COLOR_RGB2GRAY)
    best: TemplateMatch | None = None
    for scale in scales:
        if abs(scale - 1.0) < 1e-6:
            templ = template_image
        else:
            width = max(4, int(round(template_image.width * scale)))
            height = max(4, int(round(template_image.height * scale)))
            templ = template_image.resize((width, height), Image.Resampling.LANCZOS)
        if templ.width > screen_rgb.width or templ.height > screen_rgb.height:
            continue
        templ_np = cv2.cvtColor(np.array(templ), cv2.COLOR_RGB2GRAY)
        if float(templ_np.std()) < 1.5:
            # NCC is unstable on a flat template; exact/near-exact SSD is more
            # appropriate for solid-color icons.
            result = cv2.matchTemplate(screen_gray, templ_np, cv2.TM_SQDIFF_NORMED)
            min_val, _, min_loc, _ = cv2.minMaxLoc(result)
            score = 1.0 - float(min_val)
            location = min_loc
        else:
            result = cv2.matchTemplate(screen_gray, templ_np, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(result)
            score = float(max_val)
            location = max_loc
        if score >= threshold and (best is None or score > best.score):
            best = TemplateMatch(
                x=int(left + location[0]),
                y=int(top + location[1]),
                width=templ.width,
                height=templ.height,
                score=score,
                scale=scale,
            )
    return best


def locate_on_screen(
    template_png: bytes,
    *,
    threshold: float = 0.82,
    scales: tuple[float, ...] = (1.0, 0.9, 1.1),
) -> TemplateMatch | None:
    screen = capture_fullscreen()
    left, top, _, _ = virtual_screen_rect()
    return find_template(screen, template_png, threshold=threshold, scales=scales, origin=(left, top))
