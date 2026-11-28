"""High-level OCR service: engine selection, capture, clipboard and history."""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image

from ..config import history_path as default_history_path
from ..models import OCRRegionKind, OCRStepConfig, OCREngineKind, Rect
from ..win32 import set_clipboard_text
from .capture import (
    capture_fullscreen,
    capture_monitor,
    capture_region,
    grab_clipboard_image,
)
from .engine import (
    OCREngine,
    OCREngineError,
    RapidOCREngine,
    WindowsOCREngine,
    available_engines,
)
from .types import OCRLine, OCRResult

log = logging.getLogger(__name__)


def normalize_ocr_text(text: str) -> str:
    """Tidy Windows OCR's CJK spacing without destroying English word breaks.

    Windows OCR frequently returns ``你 好 ， 世 界``.  The result should read
    ``你好，世界`` while ``UI Automation`` keeps its internal space.
    """
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines: list[str] = []
    for raw_line in text.split("\n"):
        line = raw_line.strip()
        if not line:
            lines.append("")
            continue
        # CJK ideograph <-> CJK ideograph
        line = re.sub(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])", "", line)
        # Spaces around CJK punctuation.
        line = re.sub(r"\s*([，。！？；：、（）《》【】“”‘’])\s*", r"\1", line)
        # Keep a single space at CJK/Latin boundaries and collapse runs.
        line = re.sub(r"[ \t]+", " ", line).strip()
        lines.append(line)
    # Collapse blank runs while preserving paragraph breaks.
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


@dataclass
class OCRHistoryEntry:
    text: str
    language: str
    engine: str
    created_at: float = field(default_factory=time.time)
    source: str = "截图识字"
    elapsed_ms: float = 0.0
    region: str = ""
    line_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "language": self.language,
            "engine": self.engine,
            "created_at": self.created_at,
            "source": self.source,
            "elapsed_ms": self.elapsed_ms,
            "region": self.region,
            "line_count": self.line_count,
        }

    @classmethod
    def from_dict(cls, value: Any) -> "OCRHistoryEntry | None":
        if not isinstance(value, dict):
            return None
        text = str(value.get("text") or "")
        if not text:
            return None
        return cls(
            text=text,
            language=str(value.get("language") or ""),
            engine=str(value.get("engine") or ""),
            created_at=float(value.get("created_at") or time.time()),
            source=str(value.get("source") or "截图识字"),
            elapsed_ms=float(value.get("elapsed_ms") or 0.0),
            region=str(value.get("region") or ""),
            line_count=int(value.get("line_count") or 0),
        )


class OcrService:
    """Reusable OCR facade.  No Qt imports, so it is safe in player threads."""

    def __init__(
        self,
        engine_preference: OCREngineKind | str = OCREngineKind.AUTO,
        *,
        history_file: Path | None = None,
        keep_history: bool = True,
        normalize: bool = True,
        preprocess: bool = True,
    ) -> None:
        if isinstance(engine_preference, str):
            try:
                engine_preference = OCREngineKind(engine_preference)
            except ValueError:
                engine_preference = OCREngineKind.AUTO
        self.engine_preference = engine_preference
        self.keep_history = keep_history
        self.normalize = normalize
        self.preprocess = preprocess
        self.history_file = history_file or default_history_path()
        self._windows = WindowsOCREngine()
        self._rapid = RapidOCREngine()
        self._lock = threading.RLock()
        self._history_cache: list[OCRHistoryEntry] | None = None

    # ------------------------------------------------------------------
    # Engine management
    # ------------------------------------------------------------------

    def engine_status(self) -> dict[str, dict[str, Any]]:
        return available_engines()

    def resolve_engine(self) -> OCREngine:
        preference = self.engine_preference
        if preference == OCREngineKind.WINDOWS:
            if not self._windows.available:
                raise OCREngineError(self._windows.unavailable_reason or "Windows OCR 不可用")
            return self._windows
        if preference == OCREngineKind.RAPIDOCR:
            if not self._rapid.available:
                raise OCREngineError(self._rapid.unavailable_reason or "RapidOCR 不可用")
            return self._rapid
        # Auto: RapidOCR only when it is actually installed and loadable.
        if self._rapid.available:
            return self._rapid
        if self._windows.available:
            return self._windows
        raise OCREngineError(
            "没有可用的离线 OCR 引擎。Windows OCR 需要系统语言包；"
            "也可安装 rapidocr_onnxruntime。"
        )

    def available_languages(self) -> list[str]:
        languages: list[str] = []
        for engine in (self._rapid, self._windows):
            try:
                if engine.available:
                    languages.extend(engine.available_languages())
            except Exception:  # noqa: BLE001
                continue
        return sorted(set(languages)) or ["zh-Hans"]

    # ------------------------------------------------------------------
    # Recognition
    # ------------------------------------------------------------------

    def recognize_image(
        self,
        image: Image.Image,
        *,
        language: str = "zh-Hans",
        preprocess: bool | None = None,
        normalize: bool | None = None,
        save_history: bool = False,
        source: str = "截图识字",
        region: str = "",
    ) -> OCRResult:
        engine = self.resolve_engine()
        started = time.perf_counter()
        result = engine.recognize(
            image,
            language,
            preprocess=self.preprocess if preprocess is None else preprocess,
        )
        if normalize is None:
            normalize = self.normalize
        if normalize:
            raw = result.raw_text
            result.text = normalize_ocr_text(raw)
        else:
            result.text = result.raw_text
        result.elapsed_ms = max(result.elapsed_ms, (time.perf_counter() - started) * 1000.0)
        if save_history and self.keep_history and result.text.strip():
            self.add_history(result, source=source, region=region)
        log.info(
            "OCR %s lines in %.0f ms via %s", result.line_count, result.elapsed_ms, result.engine
        )
        return result

    def recognize_clipboard(
        self,
        *,
        language: str = "zh-Hans",
        save_history: bool = False,
    ) -> OCRResult:
        image = grab_clipboard_image()
        return self.recognize_image(image, language=language, save_history=save_history, source="剪贴板图片")

    def recognize_region(
        self,
        rect: Rect,
        *,
        language: str = "zh-Hans",
        save_history: bool = False,
    ) -> OCRResult:
        image = capture_region(rect)
        return self.recognize_image(
            image,
            language=language,
            save_history=save_history,
            source="框选截图",
            region=f"{rect.x},{rect.y},{rect.width},{rect.height}",
        )

    def recognize_step(self, config: OCRStepConfig) -> OCRResult:
        """Execute the OCR half of a recorded OCR step (without clipboard)."""
        image = self.capture_for_config(config)
        result = self.recognize_image(
            image,
            language=config.language,
            preprocess=config.preprocess,
            normalize=config.normalize_text,
            save_history=False,
            source="宏步骤",
            region=config.region_summary(),
        )
        return result

    def capture_for_config(self, config: OCRStepConfig) -> Image.Image:
        if config.region_kind == OCRRegionKind.FULL:
            return capture_fullscreen()
        if config.region_kind == OCRRegionKind.SCREEN:
            return capture_monitor(config.monitor_index)
        return capture_region(config.rect)

    def copy_to_clipboard(self, text: str) -> None:
        set_clipboard_text(text)

    # ------------------------------------------------------------------
    # History
    # ------------------------------------------------------------------

    def history(self) -> list[OCRHistoryEntry]:
        with self._lock:
            if self._history_cache is None:
                self._history_cache = self._load_history()
            return list(self._history_cache)

    def _load_history(self) -> list[OCRHistoryEntry]:
        if not self.history_file.exists():
            return []
        try:
            data = json.loads(self.history_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        entries = []
        for item in data if isinstance(data, list) else []:
            entry = OCRHistoryEntry.from_dict(item)
            if entry:
                entries.append(entry)
        return entries[:100]

    def add_history(self, result: OCRResult, *, source: str, region: str = "") -> None:
        if not result.text.strip():
            return
        entry = OCRHistoryEntry(
            text=result.text,
            language=result.language,
            engine=result.engine,
            source=source,
            elapsed_ms=result.elapsed_ms,
            region=region,
            line_count=result.line_count,
        )
        with self._lock:
            current = self.history()
            current.insert(0, entry)
            self._history_cache = current[:100]
            self._save_history()

    def _save_history(self) -> None:
        if self._history_cache is None:
            return
        try:
            self.history_file.parent.mkdir(parents=True, exist_ok=True)
            temp = self.history_file.with_suffix(".json.tmp")
            temp.write_text(
                json.dumps([item.to_dict() for item in self._history_cache], ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            temp.replace(self.history_file)
        except OSError as exc:
            log.warning("Could not save OCR history: %s", exc)

    def clear_history(self) -> None:
        with self._lock:
            self._history_cache = []
            try:
                if self.history_file.exists():
                    self.history_file.unlink()
            except OSError as exc:
                log.warning("Could not delete OCR history: %s", exc)


def result_preview(result: OCRResult, limit: int = 2000) -> str:
    text = result.text or "(未识别到文字)"
    if len(text) > limit:
        text = text[:limit] + "…"
    return text


def lines_to_plain_text(lines: list[OCRLine]) -> str:
    return "\n".join(line.text for line in lines)
