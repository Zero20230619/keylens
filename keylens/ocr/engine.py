"""Offline OCR engine adapters.

Two engines are supported:

* Windows.Media.Ocr via a small PowerShell 5.1 bridge.  It ships with Windows
  and needs no download, so it is the zero-install default.
* RapidOCR (optional).  If the user installs ``rapidocr_onnxruntime`` or
  ``rapidocr`` with a supported ONNX Runtime, it is preferred in AUTO mode.

Both return the same :class:`OCRResult`, keeping the rest of the application
engine-agnostic.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from PIL import Image

from ..models import Rect
from .types import OCRLine, OCRResult, OCRWord

log = logging.getLogger(__name__)


class OCREngineError(RuntimeError):
    pass


def _project_root() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parents[2]


def _powershell_path() -> Path:
    root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    candidate = root / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    return candidate if candidate.exists() else Path("powershell.exe")


def _creation_flags() -> int:
    return int(getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _rect_from_json(value: Any) -> Rect:
    if not isinstance(value, dict):
        return Rect()
    try:
        return Rect(
            int(round(float(value.get("x", 0)))),
            int(round(float(value.get("y", 0)))),
            int(round(float(value.get("width", 0)))),
            int(round(float(value.get("height", 0)))),
        )
    except (TypeError, ValueError):
        return Rect()


class OCREngine:
    name = "base"
    display_name = "OCR"

    @property
    def available(self) -> bool:
        return False

    @property
    def unavailable_reason(self) -> str:
        return ""

    def available_languages(self) -> list[str]:
        return []

    def recognize(
        self,
        image: Image.Image,
        language: str = "zh-Hans",
        *,
        preprocess: bool = True,
    ) -> OCRResult:
        raise NotImplementedError


class WindowsOCREngine(OCREngine):
    name = "windows"
    display_name = "Windows 离线 OCR"

    def __init__(self, bridge_path: Path | None = None, powershell: Path | None = None) -> None:
        self.bridge_path = bridge_path or (_project_root() / "tools" / "windows_ocr.ps1")
        self.powershell = powershell or _powershell_path()
        self._reason = ""
        self._languages: list[str] | None = None

    @property
    def available(self) -> bool:
        if not self.powershell.exists() and self.powershell.name.lower() == "powershell.exe":
            # PATH lookup may still work.
            pass
        if not self.bridge_path.exists():
            self._reason = f"缺少 Windows OCR 桥接脚本：{self.bridge_path}"
            return False
        return True

    @property
    def unavailable_reason(self) -> str:
        return self._reason

    def _run(self, args: list[str], timeout: float = 40.0) -> dict[str, Any]:
        command = [
            str(self.powershell),
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(self.bridge_path),
            *args,
        ]
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=_creation_flags(),
            )
        except subprocess.TimeoutExpired as exc:
            raise OCREngineError(f"Windows OCR 超时（>{timeout:.0f} 秒）") from exc
        except OSError as exc:
            raise OCREngineError(f"无法启动 Windows OCR：{exc}") from exc
        if completed.returncode not in (0,):
            detail = (completed.stderr or completed.stdout or "").strip()
            raise OCREngineError(f"Windows OCR 执行失败：{detail[-500:]}")
        return {"stdout": completed.stdout, "stderr": completed.stderr}

    def available_languages(self) -> list[str]:
        if self._languages is not None:
            return list(self._languages)
        if not self.available:
            return []
        try:
            with tempfile.TemporaryDirectory(prefix="keylens-ocr-") as temp_dir:
                output = Path(temp_dir) / "languages.json"
                self._run(["-ListLanguages", "-OutputPath", str(output)], timeout=15.0)
                data = json.loads(output.read_text(encoding="utf-8-sig"))
            languages = [str(item) for item in data.get("languages", []) if item]
            self._languages = languages
            return list(languages)
        except (OCREngineError, OSError, ValueError) as exc:
            self._reason = str(exc)
            log.warning("Windows OCR language probe failed: %s", exc)
            return []

    def recognize(
        self,
        image: Image.Image,
        language: str = "zh-Hans",
        *,
        preprocess: bool = True,
    ) -> OCRResult:
        if not self.available:
            raise OCREngineError(self._reason or "Windows OCR 不可用")
        started = time.perf_counter()
        with tempfile.TemporaryDirectory(prefix="keylens-ocr-") as temp_dir:
            image_path = Path(temp_dir) / "input.png"
            output_path = Path(temp_dir) / "result.json"
            if preprocess:
                from .capture import preprocess_for_ocr

                image = preprocess_for_ocr(image)
            image.save(image_path, format="PNG")
            # The output path is more reliable than stdout for Chinese text,
            # because the inherited console code page may be GBK.
            self._run(
                [
                    "-ImagePath",
                    str(image_path),
                    "-Language",
                    language or "zh-Hans",
                    "-OutputPath",
                    str(output_path),
                ]
            )
            try:
                data = json.loads(output_path.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError) as exc:
                raise OCREngineError(f"Windows OCR 返回了无法解析的结果：{exc}") from exc
        if not data.get("ok"):
            raise OCREngineError(str(data.get("error") or "Windows OCR 未知错误"))
        lines: list[OCRLine] = []
        for raw_line in data.get("lines", []) or []:
            words = []
            for raw_word in raw_line.get("words", []) or []:
                words.append(
                    OCRWord(
                        text=str(raw_word.get("text") or ""),
                        rect=_rect_from_json(raw_word),
                    )
                )
            line_text = str(raw_line.get("text") or "")
            if not line_text and not words:
                continue
            lines.append(OCRLine(text=line_text, rect=_rect_from_json(raw_line), words=words))
        raw_text = str(data.get("text") or "")
        elapsed = (time.perf_counter() - started) * 1000.0
        warnings: list[str] = []
        used_language = str(data.get("language") or language)
        if language and used_language and not used_language.lower().startswith(language.lower()):
            warnings.append(f"系统未安装 {language} 识别器，已使用 {used_language}")
        if not raw_text.strip():
            warnings.append("未识别到文字")
        return OCRResult(
            text=raw_text,
            raw_text=raw_text,
            lines=lines,
            language=used_language,
            engine=self.display_name,
            elapsed_ms=elapsed,
            image_width=image.width,
            image_height=image.height,
            warnings=warnings,
        )


class RapidOCREngine(OCREngine):
    name = "rapidocr"
    display_name = "RapidOCR"

    def __init__(self) -> None:
        self._engine = None
        self._backend = ""
        self._reason = ""

    @property
    def available(self) -> bool:
        if self._engine is not None:
            return True
        try:
            import numpy as np

            _ = np.__version__
        except Exception as exc:  # noqa: BLE001
            self._reason = f"未安装 numpy：{exc}"
            return False
        try:
            from rapidocr_onnxruntime import RapidOCR  # type: ignore

            self._engine = RapidOCR()
            self._backend = "rapidocr_onnxruntime"
            return True
        except Exception as first_error:  # noqa: BLE001
            try:
                from rapidocr import RapidOCR  # type: ignore

                self._engine = RapidOCR()
                self._backend = "rapidocr"
                return True
            except Exception as second_error:  # noqa: BLE001
                self._reason = (
                    "未安装 RapidOCR/ONNX Runtime（可运行 "
                    "pip install rapidocr_onnxruntime）。"
                    f" 详情：{first_error}; {second_error}"
                )
                return False

    @property
    def unavailable_reason(self) -> str:
        if self._engine is None:
            self.available  # trigger probe
        return self._reason

    def available_languages(self) -> list[str]:
        return ["zh-Hans", "en-US"] if self.available else []

    def recognize(
        self,
        image: Image.Image,
        language: str = "zh-Hans",
        *,
        preprocess: bool = True,
    ) -> OCRResult:
        if not self.available:
            raise OCREngineError(self._reason or "RapidOCR 不可用")
        import numpy as np

        started = time.perf_counter()
        if preprocess:
            from .capture import preprocess_for_ocr

            image = preprocess_for_ocr(image)
        array = np.array(image.convert("RGB"))
        try:
            output = self._engine(array)  # type: ignore[misc]
        except Exception as exc:  # noqa: BLE001
            raise OCREngineError(f"RapidOCR 识别失败：{exc}") from exc
        lines: list[OCRLine] = []
        raw_text = ""
        # Legacy API: (result, elapse) where result is [[box, text, score], ...]
        if isinstance(output, tuple) and len(output) >= 1:
            result = output[0]
            if isinstance(result, list):
                for item in result:
                    if not isinstance(item, (list, tuple)) or len(item) < 3:
                        continue
                    box, text, score = item[0], str(item[1]), item[2]
                    line = _line_from_box(box, text, float(score))
                    if line:
                        lines.append(line)
                        raw_text += line.text + "\n"
        elif hasattr(output, "txts"):
            texts = list(getattr(output, "txts", []) or [])
            boxes = list(getattr(output, "boxes", []) or [])
            scores = list(getattr(output, "scores", []) or [])
            for index, text in enumerate(texts):
                box = boxes[index] if index < len(boxes) else None
                score = float(scores[index]) if index < len(scores) else 0.0
                line = _line_from_box(box, str(text), score)
                if line:
                    lines.append(line)
                    raw_text += line.text + "\n"
        else:
            raise OCREngineError("RapidOCR 返回格式无法识别")
        raw_text = raw_text.rstrip("\n")
        return OCRResult(
            text=raw_text,
            raw_text=raw_text,
            lines=lines,
            language=language,
            engine=f"RapidOCR ({self._backend})",
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
            image_width=image.width,
            image_height=image.height,
            warnings=[] if language in ("zh-Hans", "en-US", "") else [f"RapidOCR 不支持语言 {language}，按中英混合识别"],
        )


def _line_from_box(box: Any, text: str, score: float) -> OCRLine | None:
    if not text:
        return None
    rect = Rect()
    try:
        points = list(box or [])
        xs = [float(point[0]) for point in points]
        ys = [float(point[1]) for point in points]
        rect = Rect(
            int(min(xs)),
            int(min(ys)),
            int(max(xs) - min(xs)),
            int(max(ys) - min(ys)),
        )
    except (TypeError, ValueError, IndexError):
        pass
    return OCRLine(text=text, rect=rect, confidence=score)


def available_engines() -> dict[str, dict[str, Any]]:
    windows = WindowsOCREngine()
    rapid = RapidOCREngine()
    return {
        "windows": {
            "available": windows.available,
            "reason": windows.unavailable_reason,
            "languages": windows.available_languages() if windows.available else [],
            "display": windows.display_name,
        },
        "rapidocr": {
            "available": rapid.available,
            "reason": rapid.unavailable_reason,
            "languages": rapid.available_languages(),
            "display": rapid.display_name,
        },
    }
