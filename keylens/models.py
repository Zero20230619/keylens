"""KeyLens domain model.

The model layer is deliberately GUI-free: it is shared by the recorder, the
player, the OCR module and the Qt editors.  Every persisted object serialises
to plain JSON so a macro can be inspected without KeyLens.
"""
from __future__ import annotations

import copy
import time
import uuid
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class StepType(StrEnum):
    KEY_DOWN = "key_down"
    KEY_UP = "key_up"
    CLICK = "click"
    WHEEL = "wheel"
    MOVE = "move"
    OCR = "ocr"

    @property
    def label(self) -> str:
        return {
            StepType.KEY_DOWN: "键盘按下",
            StepType.KEY_UP: "键盘抬起",
            StepType.CLICK: "鼠标点击",
            StepType.WHEEL: "鼠标滚轮",
            StepType.MOVE: "鼠标移动",
            StepType.OCR: "截图识字",
        }[self]


class LoopMode(StrEnum):
    COUNT = "count"
    INFINITE = "infinite"
    DURATION = "duration"

    @property
    def label(self) -> str:
        return {
            LoopMode.COUNT: "指定次数",
            LoopMode.INFINITE: "无限循环",
            LoopMode.DURATION: "持续时长",
        }[self]


class TargetMode(StrEnum):
    COORDINATE = "coordinate"
    ELEMENT = "element"
    IMAGE = "image"

    @property
    def label(self) -> str:
        return {
            TargetMode.COORDINATE: "坐标点击",
            TargetMode.ELEMENT: "UI 元素",
            TargetMode.IMAGE: "截图目标",
        }[self]


class ElementMissPolicy(StrEnum):
    FALLBACK = "fallback"
    SKIP = "skip"
    ABORT = "abort"

    @property
    def label(self) -> str:
        return {
            ElementMissPolicy.FALLBACK: "回退原始坐标",
            ElementMissPolicy.SKIP: "跳过该步骤",
            ElementMissPolicy.ABORT: "中止回放",
        }[self]


class OCRRegionKind(StrEnum):
    FULL = "full"
    SCREEN = "screen"
    RECT = "rect"

    @property
    def label(self) -> str:
        return {
            OCRRegionKind.FULL: "全部屏幕",
            OCRRegionKind.SCREEN: "当前屏幕",
            OCRRegionKind.RECT: "固定矩形",
        }[self]


class OCREngineKind(StrEnum):
    AUTO = "auto"
    WINDOWS = "windows"
    RAPIDOCR = "rapidocr"

    @property
    def label(self) -> str:
        return {
            OCREngineKind.AUTO: "自动（优先 RapidOCR）",
            OCREngineKind.WINDOWS: "Windows 离线 OCR",
            OCREngineKind.RAPIDOCR: "RapidOCR（可选）",
        }[self]


def new_id() -> str:
    return uuid.uuid4().hex


@dataclass
class Rect:
    x: int = 0
    y: int = 0
    width: int = 0
    height: int = 0

    @property
    def center(self) -> tuple[int, int]:
        return self.x + self.width // 2, self.y + self.height // 2

    @property
    def is_empty(self) -> bool:
        return self.width <= 0 or self.height <= 0

    def to_dict(self) -> dict[str, int]:
        return {"x": self.x, "y": self.y, "width": self.width, "height": self.height}

    @classmethod
    def from_dict(cls, value: Any) -> "Rect | None":
        if not isinstance(value, dict):
            return None
        try:
            return cls(
                int(value.get("x", 0)),
                int(value.get("y", 0)),
                int(value.get("width", 0)),
                int(value.get("height", 0)),
            )
        except (TypeError, ValueError):
            return None


@dataclass
class UIElementInfo:
    """A snapshot of the UIA element under a recorded click."""

    name: str = ""
    control_type: str = "Unknown"
    control_type_id: int = 0
    automation_id: str = ""
    class_name: str = ""
    window_title: str = ""
    rect: Rect = field(default_factory=Rect)
    framework_id: str = ""
    help_text: str = ""
    is_enabled: bool = True
    is_offscreen: bool = False
    # Debug breadcrumb: root -> ... -> target.
    ancestry: list[str] = field(default_factory=list)

    @property
    def identified(self) -> bool:
        """True when the element is useful for a name/id based locator."""
        return bool(self.name or self.automation_id) and self.control_type_id != 0

    @property
    def display_name(self) -> str:
        if not self.identified:
            return "未识别到 UI 元素"
        name = self.name or self.automation_id or "(无名称)"
        return f"{self.control_type}「{_ellipsis(name, 28)}」"

    def locator_summary(self) -> str:
        bits = [self.control_type]
        if self.name:
            bits.append(f"Name={_ellipsis(self.name, 24)}")
        if self.automation_id:
            bits.append(f"AutomationId={_ellipsis(self.automation_id, 24)}")
        return " · ".join(bits)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "control_type": self.control_type,
            "control_type_id": self.control_type_id,
            "automation_id": self.automation_id,
            "class_name": self.class_name,
            "window_title": self.window_title,
            "rect": self.rect.to_dict(),
            "framework_id": self.framework_id,
            "help_text": self.help_text,
            "is_enabled": self.is_enabled,
            "is_offscreen": self.is_offscreen,
            "ancestry": list(self.ancestry),
        }

    @classmethod
    def from_dict(cls, value: Any) -> "UIElementInfo | None":
        if not isinstance(value, dict):
            return None
        info = cls()
        info.name = str(value.get("name") or "")
        info.control_type = str(value.get("control_type") or "Unknown")
        info.control_type_id = _int(value.get("control_type_id"), 0)
        info.automation_id = str(value.get("automation_id") or "")
        info.class_name = str(value.get("class_name") or "")
        info.window_title = str(value.get("window_title") or "")
        info.rect = Rect.from_dict(value.get("rect")) or Rect()
        info.framework_id = str(value.get("framework_id") or "")
        info.help_text = str(value.get("help_text") or "")
        info.is_enabled = bool(value.get("is_enabled", True))
        info.is_offscreen = bool(value.get("is_offscreen", False))
        info.ancestry = [str(item) for item in value.get("ancestry", []) if item]
        return info


@dataclass
class OCRStepConfig:
    region_kind: OCRRegionKind = OCRRegionKind.FULL
    rect: Rect = field(default_factory=Rect)
    monitor_index: int = 0
    language: str = "zh-Hans"
    copy_to_clipboard: bool = True
    log_result: bool = True
    normalize_text: bool = True
    preprocess: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "region_kind": self.region_kind.value,
            "rect": self.rect.to_dict(),
            "monitor_index": self.monitor_index,
            "language": self.language,
            "copy_to_clipboard": self.copy_to_clipboard,
            "log_result": self.log_result,
            "normalize_text": self.normalize_text,
            "preprocess": self.preprocess,
        }

    @classmethod
    def from_dict(cls, value: Any) -> "OCRStepConfig":
        cfg = cls()
        if not isinstance(value, dict):
            return cfg
        try:
            cfg.region_kind = OCRRegionKind(str(value.get("region_kind", "full")))
        except ValueError:
            cfg.region_kind = OCRRegionKind.FULL
        cfg.rect = Rect.from_dict(value.get("rect")) or Rect()
        cfg.monitor_index = _int(value.get("monitor_index"), 0)
        cfg.language = str(value.get("language") or "zh-Hans")
        cfg.copy_to_clipboard = bool(value.get("copy_to_clipboard", True))
        cfg.log_result = bool(value.get("log_result", True))
        cfg.normalize_text = bool(value.get("normalize_text", True))
        cfg.preprocess = bool(value.get("preprocess", True))
        return cfg

    def region_summary(self) -> str:
        if self.region_kind == OCRRegionKind.FULL:
            return "全部屏幕"
        if self.region_kind == OCRRegionKind.SCREEN:
            return f"屏幕 #{self.monitor_index + 1}"
        r = self.rect
        return f"固定 ({r.x},{r.y}) {r.width}×{r.height}"


@dataclass
class UICandidate:
    """A clickable target candidate captured around a recorded click.

    ``image_png`` is a base64 PNG crop.  For UIA candidates the image is a
    thumbnail/template aid and ``info`` carries the element identity.  Manual
    candidates have no UIA info and are located by image matching at playback.
    """

    rect: Rect = field(default_factory=Rect)
    image_png: str = ""
    label: str = ""
    source: str = "uia"  # "uia" | "manual"
    info: UIElementInfo | None = None
    id: str = field(default_factory=new_id)

    @property
    def has_image(self) -> bool:
        return bool(self.image_png)

    @property
    def display_label(self) -> str:
        if self.label:
            return self.label
        if self.info:
            return self.info.display_name
        return f"手动截图 {self.rect.width}×{self.rect.height}"

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": self.id,
            "rect": self.rect.to_dict(),
            "image_png": self.image_png,
            "label": self.label,
            "source": self.source,
        }
        if self.info is not None:
            data["info"] = self.info.to_dict()
        return data

    @classmethod
    def from_dict(cls, value: Any) -> "UICandidate | None":
        if not isinstance(value, dict):
            return None
        rect = Rect.from_dict(value.get("rect")) or Rect()
        image_png = str(value.get("image_png") or "")
        if rect.is_empty and not image_png:
            return None
        return cls(
            rect=rect,
            image_png=image_png,
            label=str(value.get("label") or ""),
            source=str(value.get("source") or "uia"),
            info=UIElementInfo.from_dict(value.get("info")),
            id=str(value.get("id") or new_id()),
        )


@dataclass
class MacroStep:
    type: StepType
    delay_ms: int = 0
    timestamp_ms: int = 0
    enabled: bool = True
    id: str = field(default_factory=new_id)
    note: str = ""

    # Mouse
    x: int | None = None
    y: int | None = None
    button: str | None = None
    wheel_delta: int | None = None

    # Keyboard
    vk: int | None = None
    scan: int | None = None
    extended: bool = False
    key_name: str = ""

    # UIA and target selection (only meaningful for clicks)
    ui: UIElementInfo | None = None
    target_mode: TargetMode = TargetMode.COORDINATE
    offset_x: int = 0
    offset_y: int = 0

    # Visual click-target candidates captured around the click point.
    candidates: list[UICandidate] = field(default_factory=list)
    selected_candidate_id: str = ""

    # OCR
    ocr: OCRStepConfig | None = None

    @property
    def is_click(self) -> bool:
        return self.type == StepType.CLICK

    @property
    def has_ui_target(self) -> bool:
        return bool(self.ui and self.ui.identified)

    @property
    def selected_candidate(self) -> UICandidate | None:
        if not self.selected_candidate_id:
            return None
        for candidate in self.candidates:
            if candidate.id == self.selected_candidate_id:
                return candidate
        return None

    @property
    def can_use_image(self) -> bool:
        candidate = self.selected_candidate
        return bool(self.is_click and candidate and candidate.has_image)

    @property
    def can_use_element(self) -> bool:
        selected = self.selected_candidate
        if selected is not None:
            return bool(self.is_click and selected.info and selected.info.identified)
        return self.is_click and self.has_ui_target

    @property
    def effective_target_mode(self) -> TargetMode:
        if self.target_mode == TargetMode.ELEMENT and self.can_use_element:
            return TargetMode.ELEMENT
        if self.target_mode == TargetMode.IMAGE and self.can_use_image:
            return TargetMode.IMAGE
        return TargetMode.COORDINATE

    @property
    def detail_text(self) -> str:
        if self.type in (StepType.KEY_DOWN, StepType.KEY_UP):
            return self.key_name or (f"VK 0x{self.vk:02X}" if self.vk is not None else "")
        if self.type == StepType.CLICK:
            return f"{_button_label(self.button)} ({self.x},{self.y})"
        if self.type == StepType.WHEEL:
            delta = self.wheel_delta or 0
            direction = "上" if delta > 0 else "下" if delta < 0 else "?"
            return f"{direction}滚 {abs(delta)} ({self.x},{self.y})"
        if self.type == StepType.MOVE:
            return f"移动到 ({self.x},{self.y})"
        if self.type == StepType.OCR:
            if self.ocr:
                target = "剪贴板" if self.ocr.copy_to_clipboard else "仅预览"
                return f"{self.ocr.region_summary()} · {self.ocr.language} · {target}"
            return "截图识字"
        return ""

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": self.id,
            "type": self.type.value,
            "delay_ms": int(self.delay_ms),
            "timestamp_ms": int(self.timestamp_ms),
            "enabled": bool(self.enabled),
            "note": self.note,
            "target_mode": self.target_mode.value,
            "offset_x": int(self.offset_x),
            "offset_y": int(self.offset_y),
        }
        for key in ("x", "y", "wheel_delta", "vk", "scan"):
            value = getattr(self, key)
            if value is not None:
                data[key] = int(value)
        if self.button is not None:
            data["button"] = self.button
        if self.extended:
            data["extended"] = True
        if self.key_name:
            data["key_name"] = self.key_name
        if self.ui is not None:
            data["ui"] = self.ui.to_dict()
        if self.candidates:
            data["candidates"] = [candidate.to_dict() for candidate in self.candidates]
        if self.selected_candidate_id:
            data["selected_candidate_id"] = self.selected_candidate_id
        if self.ocr is not None:
            data["ocr"] = self.ocr.to_dict()
        return data

    @classmethod
    def from_dict(cls, value: Any) -> "MacroStep | None":
        if not isinstance(value, dict):
            return None
        try:
            step_type = StepType(str(value.get("type")))
        except ValueError:
            return None
        step = cls(
            type=step_type,
            delay_ms=max(0, _int(value.get("delay_ms"), 0)),
            timestamp_ms=max(0, _int(value.get("timestamp_ms"), 0)),
            enabled=bool(value.get("enabled", True)),
            id=str(value.get("id") or new_id()),
            note=str(value.get("note") or ""),
        )
        step.x = _optional_int(value.get("x"))
        step.y = _optional_int(value.get("y"))
        step.wheel_delta = _optional_int(value.get("wheel_delta"))
        step.vk = _optional_int(value.get("vk"))
        step.scan = _optional_int(value.get("scan"))
        step.extended = bool(value.get("extended", False))
        step.key_name = str(value.get("key_name") or "")
        step.button = str(value["button"]) if value.get("button") is not None else None
        try:
            step.target_mode = TargetMode(str(value.get("target_mode", "coordinate")))
        except ValueError:
            step.target_mode = TargetMode.COORDINATE
        step.offset_x = _int(value.get("offset_x"), 0)
        step.offset_y = _int(value.get("offset_y"), 0)
        step.ui = UIElementInfo.from_dict(value.get("ui"))
        step.selected_candidate_id = str(value.get("selected_candidate_id") or "")
        raw_candidates = value.get("candidates")
        if isinstance(raw_candidates, list):
            step.candidates = [
                candidate for item in raw_candidates if (candidate := UICandidate.from_dict(item)) is not None
            ]
        if value.get("ocr") is not None:
            step.ocr = OCRStepConfig.from_dict(value.get("ocr"))
        return step

    def clone(self) -> "MacroStep":
        step = MacroStep.from_dict(copy.deepcopy(self.to_dict()))
        assert step is not None
        step.id = new_id()
        return step


@dataclass
class Macro:
    name: str = "未命名宏"
    steps: list[MacroStep] = field(default_factory=list)
    loop_mode: LoopMode = LoopMode.COUNT
    loop_count: int = 1
    duration_seconds: float = 30.0
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    notes: str = ""

    @property
    def enabled_steps(self) -> list[MacroStep]:
        return [step for step in self.steps if step.enabled]

    @property
    def total_delay_ms(self) -> int:
        return sum(max(0, step.delay_ms) for step in self.enabled_steps)

    def renumber(self) -> None:
        """Recompute absolute timestamps from the editable millisecond delays."""
        total = 0
        for step in self.steps:
            total += max(0, step.delay_ms)
            step.timestamp_ms = total

    def to_dict(self) -> dict[str, Any]:
        return {
            "format": "keylens-macro",
            "version": 1,
            "name": self.name,
            "steps": [step.to_dict() for step in self.steps],
            "loop_mode": self.loop_mode.value,
            "loop_count": int(self.loop_count),
            "duration_seconds": float(self.duration_seconds),
            "created_at": float(self.created_at),
            "updated_at": float(self.updated_at),
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, value: Any) -> "Macro":
        if not isinstance(value, dict):
            raise ValueError("宏文件根节点必须是 JSON 对象")
        macro = cls(name=str(value.get("name") or "未命名宏"))
        steps = value.get("steps", [])
        if not isinstance(steps, list):
            raise ValueError("steps 必须是数组")
        macro.steps = [step for item in steps if (step := MacroStep.from_dict(item)) is not None]
        try:
            macro.loop_mode = LoopMode(str(value.get("loop_mode", "count")))
        except ValueError:
            macro.loop_mode = LoopMode.COUNT
        macro.loop_count = max(1, _int(value.get("loop_count"), 1))
        macro.duration_seconds = max(0.1, _float(value.get("duration_seconds"), 30.0))
        macro.created_at = _float(value.get("created_at"), time.time())
        macro.updated_at = _float(value.get("updated_at"), time.time())
        macro.notes = str(value.get("notes") or "")
        return macro


def _ellipsis(text: str, limit: int) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _button_label(button: str | None) -> str:
    return {"left": "左键", "right": "右键", "middle": "中键"}.get(button or "", button or "?")


def _int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _optional_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default
