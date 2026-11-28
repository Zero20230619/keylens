from __future__ import annotations

import base64

from PIL import Image, ImageDraw

from keylens.candidates import encode_image_png
from keylens.image_match import find_template


def test_find_template_exact() -> None:
    image = Image.new("RGB", (640, 480), (245, 245, 245))
    draw = ImageDraw.Draw(image)
    draw.rectangle((210, 160, 270, 210), fill=(20, 120, 220))
    draw.ellipse((230, 175, 250, 195), fill=(255, 220, 30))
    template = image.crop((204, 154, 276, 216))
    png = base64.b64decode(encode_image_png(template))
    match = find_template(image, png, threshold=0.8, origin=(0, 0))
    assert match is not None
    assert match.center == (240, 185)
    assert match.score > 0.95


def test_find_template_not_present() -> None:
    image = Image.new("RGB", (320, 240), (245, 245, 245))
    template = Image.new("RGB", (20, 20), (10, 10, 10))
    png = base64.b64decode(encode_image_png(template))
    assert find_template(image, png, threshold=0.9, origin=(0, 0)) is None
