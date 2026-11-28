"""Application settings and per-user data paths."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import APP_NAME
from .models import ElementMissPolicy, LoopMode, OCREngineKind


def app_data_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    path = Path(base) / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def config_path() -> Path:
    return app_data_dir() / "config.json"


def history_path() -> Path:
    return app_data_dir() / "ocr_history.json"


def logs_dir() -> Path:
    path = app_data_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


@dataclass
class HotkeyConfig:
    record: str = "F8"
    play: str = "F9"
    pause: str = "F10"
    stop: str = "F12"
    ocr: str = "F7"

    def to_dict(self) -> dict[str, str]:
        return {
            "record": self.record,
            "play": self.play,
            "pause": self.pause,
            "stop": self.stop,
            "ocr": self.ocr,
        }

    @classmethod
    def from_dict(cls, value: Any) -> "HotkeyConfig":
        cfg = cls()
        if isinstance(value, dict):
            for key in ("record", "play", "pause", "stop", "ocr"):
                raw = value.get(key)
                if isinstance(raw, str) and raw.strip():
                    setattr(cfg, key, raw.strip())
        return cfg


@dataclass
class AppConfig:
    hotkeys: HotkeyConfig = field(default_factory=HotkeyConfig)
    record_mouse_move: bool = False
    mouse_move_interval_ms: int = 25
    minimize_on_play: bool = True
    target_fallback_to_coordinate: bool = True
    element_miss_policy: ElementMissPolicy = ElementMissPolicy.FALLBACK
    image_match_threshold: float = 0.82
    ocr_language: str = "zh-Hans"
    ocr_engine: OCREngineKind = OCREngineKind.AUTO
    ocr_keep_history: bool = True
    ocr_normalize: bool = True
    ocr_preprocess: bool = True
    last_macro_path: str = ""
    last_export_dir: str = ""
    default_loop_mode: LoopMode = LoopMode.COUNT
    default_loop_count: int = 1
    default_duration_seconds: float = 30.0
    show_log_panel: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": 1,
            "hotkeys": self.hotkeys.to_dict(),
            "record_mouse_move": self.record_mouse_move,
            "mouse_move_interval_ms": self.mouse_move_interval_ms,
            "minimize_on_play": self.minimize_on_play,
            "target_fallback_to_coordinate": self.target_fallback_to_coordinate,
            "element_miss_policy": self.element_miss_policy.value,
            "image_match_threshold": self.image_match_threshold,
            "ocr_language": self.ocr_language,
            "ocr_engine": self.ocr_engine.value,
            "ocr_keep_history": self.ocr_keep_history,
            "ocr_normalize": self.ocr_normalize,
            "ocr_preprocess": self.ocr_preprocess,
            "last_macro_path": self.last_macro_path,
            "last_export_dir": self.last_export_dir,
            "default_loop_mode": self.default_loop_mode.value,
            "default_loop_count": self.default_loop_count,
            "default_duration_seconds": self.default_duration_seconds,
            "show_log_panel": self.show_log_panel,
        }

    @classmethod
    def from_dict(cls, value: Any) -> "AppConfig":
        cfg = cls()
        if not isinstance(value, dict):
            return cfg
        cfg.hotkeys = HotkeyConfig.from_dict(value.get("hotkeys"))
        cfg.record_mouse_move = bool(value.get("record_mouse_move", False))
        cfg.mouse_move_interval_ms = max(5, min(500, _int(value.get("mouse_move_interval_ms"), 25)))
        cfg.minimize_on_play = bool(value.get("minimize_on_play", True))
        cfg.target_fallback_to_coordinate = bool(value.get("target_fallback_to_coordinate", True))
        try:
            cfg.element_miss_policy = ElementMissPolicy(str(value.get("element_miss_policy", "fallback")))
        except ValueError:
            cfg.element_miss_policy = ElementMissPolicy.FALLBACK
        cfg.image_match_threshold = max(
            0.5, min(0.99, _float(value.get("image_match_threshold"), 0.82))
        )
        cfg.ocr_language = str(value.get("ocr_language") or "zh-Hans")
        try:
            cfg.ocr_engine = OCREngineKind(str(value.get("ocr_engine", "auto")))
        except ValueError:
            cfg.ocr_engine = OCREngineKind.AUTO
        cfg.ocr_keep_history = bool(value.get("ocr_keep_history", True))
        cfg.ocr_normalize = bool(value.get("ocr_normalize", True))
        cfg.ocr_preprocess = bool(value.get("ocr_preprocess", True))
        cfg.last_macro_path = str(value.get("last_macro_path") or "")
        cfg.last_export_dir = str(value.get("last_export_dir") or "")
        try:
            cfg.default_loop_mode = LoopMode(str(value.get("default_loop_mode", "count")))
        except ValueError:
            cfg.default_loop_mode = LoopMode.COUNT
        cfg.default_loop_count = max(1, _int(value.get("default_loop_count"), 1))
        cfg.default_duration_seconds = max(0.1, _float(value.get("default_duration_seconds"), 30.0))
        cfg.show_log_panel = bool(value.get("show_log_panel", True))
        return cfg

    def save(self) -> None:
        path = config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    @classmethod
    def load(cls) -> "AppConfig":
        path = config_path()
        if not path.exists():
            return cls()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return cls.from_dict(data)
        except (OSError, ValueError, TypeError):
            return cls()


def _int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default
