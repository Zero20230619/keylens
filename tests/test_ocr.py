from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from keylens.models import Rect
from keylens.ocr import OcrService, WindowsOCREngine, normalize_ocr_text
from keylens.ocr.capture import capture_region
from keylens.win32 import get_clipboard_text, set_clipboard_text

FIXTURE = Path(__file__).parent / "fixtures" / "sample_ocr.png"


def test_normalize_cjk_spacing() -> None:
    raw = "你 好 ， KeyLens 键 鼠 工 作 室 2026\nU I 自 动 化"
    assert normalize_ocr_text(raw) == "你好，KeyLens 键鼠工作室 2026\nU I 自动化"


def test_clipboard_text_roundtrip() -> None:
    text = "KeyLens 剪贴板测试 123"
    set_clipboard_text(text)
    assert get_clipboard_text() == text


def test_capture_region_returns_image() -> None:
    image = capture_region(Rect(0, 0, 160, 80))
    assert image.width == 160
    assert image.height == 80


@pytest.mark.skipif(not WindowsOCREngine().available, reason="Windows OCR unavailable")
def test_windows_ocr_engine(tmp_path: Path) -> None:
    engine = WindowsOCREngine()
    if not engine.available_languages():
        pytest.skip("No Windows OCR language pack installed")
    image = Image.open(FIXTURE)
    result = engine.recognize(image, "zh-Hans")
    assert result.line_count >= 1
    assert "KeyLens" in result.text
    assert result.image_width == image.width


@pytest.mark.skipif(not WindowsOCREngine().available, reason="Windows OCR unavailable")
def test_service_normalizes_and_history(tmp_path: Path) -> None:
    history = tmp_path / "history.json"
    service = OcrService(history_file=history, keep_history=True, normalize=True)
    if not service.available_languages():
        pytest.skip("No Windows OCR language pack installed")
    image = Image.open(FIXTURE)
    result = service.recognize_image(image, language="zh-Hans", save_history=True)
    assert "KeyLens" in result.text
    assert "你 好" not in result.text
    assert len(service.history()) == 1
    service.copy_to_clipboard(result.text)
    assert get_clipboard_text() == result.text
    service2 = OcrService(history_file=history, keep_history=True)
    assert len(service2.history()) == 1
    service.clear_history()
    assert service.history() == []
