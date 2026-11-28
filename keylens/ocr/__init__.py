"""Reusable, GUI-independent screenshot OCR core.

Public entry points:
    OcrService(...).recognize_image(...)
    OcrService(...).capture_and_recognize(...)
    capture_fullscreen(), capture_region(), grab_clipboard_image()
"""
from .capture import capture_fullscreen, capture_monitor, capture_region, grab_clipboard_image
from .engine import OCREngine, RapidOCREngine, WindowsOCREngine, available_engines
from .service import OcrService, normalize_ocr_text
from .types import OCRLine, OCRResult

__all__ = [
    "OCREngine",
    "OCRLine",
    "OCRResult",
    "OcrService",
    "RapidOCREngine",
    "WindowsOCREngine",
    "available_engines",
    "capture_fullscreen",
    "capture_monitor",
    "capture_region",
    "grab_clipboard_image",
    "normalize_ocr_text",
]
