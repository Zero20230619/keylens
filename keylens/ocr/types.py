"""OCR result data types shared by every engine."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..models import Rect


@dataclass
class OCRWord:
    text: str
    rect: Rect
    confidence: float | None = None


@dataclass
class OCRLine:
    text: str
    rect: Rect
    words: list[OCRWord] = field(default_factory=list)
    confidence: float | None = None


@dataclass
class OCRResult:
    text: str
    raw_text: str
    lines: list[OCRLine]
    language: str
    engine: str
    elapsed_ms: float
    image_width: int
    image_height: int
    warnings: list[str] = field(default_factory=list)

    @property
    def line_count(self) -> int:
        return len(self.lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "raw_text": self.raw_text,
            "language": self.language,
            "engine": self.engine,
            "elapsed_ms": self.elapsed_ms,
            "image_width": self.image_width,
            "image_height": self.image_height,
            "line_count": self.line_count,
            "warnings": list(self.warnings),
        }
