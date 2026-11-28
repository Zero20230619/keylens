from __future__ import annotations

import json
from pathlib import Path

from keylens.models import (
    ElementMissPolicy,
    LoopMode,
    Macro,
    MacroStep,
    OCRRegionKind,
    OCRStepConfig,
    Rect,
    StepType,
    TargetMode,
    UICandidate,
    UIElementInfo,
)
from keylens.storage import load_macro, save_macro


def test_step_roundtrip_preserves_uia_and_ocr() -> None:
    step = MacroStep(
        type=StepType.CLICK,
        delay_ms=123,
        timestamp_ms=456,
        x=640,
        y=400,
        button="left",
        ui=UIElementInfo(
            name="保存",
            control_type="Button",
            control_type_id=50000,
            automation_id="btnSave",
            class_name="Button",
            window_title="示例窗口",
            rect=Rect(600, 380, 80, 30),
        ),
        target_mode=TargetMode.ELEMENT,
        offset_x=3,
        offset_y=-4,
    )
    clone = MacroStep.from_dict(step.to_dict())
    assert clone is not None
    assert clone.delay_ms == 123
    assert clone.ui is not None and clone.ui.name == "保存"
    assert clone.target_mode == TargetMode.ELEMENT
    assert clone.offset_x == 3

    ocr = MacroStep(
        type=StepType.OCR,
        delay_ms=300,
        ocr=OCRStepConfig(
            region_kind=OCRRegionKind.RECT,
            rect=Rect(10, 20, 300, 100),
            language="zh-Hans",
            copy_to_clipboard=False,
        ),
    )
    loaded = MacroStep.from_dict(ocr.to_dict())
    assert loaded is not None and loaded.ocr is not None
    assert loaded.ocr.region_kind == OCRRegionKind.RECT
    assert loaded.ocr.rect.width == 300
    assert loaded.ocr.copy_to_clipboard is False


def test_macro_roundtrip(tmp_path: Path) -> None:
    macro = Macro(name="测试宏", loop_mode=LoopMode.DURATION, duration_seconds=12.5)
    macro.steps = [
        MacroStep(type=StepType.KEY_DOWN, delay_ms=0, vk=0x41, scan=30, key_name="A"),
        MacroStep(type=StepType.KEY_UP, delay_ms=25, vk=0x41, scan=30, key_name="A"),
    ]
    path = save_macro(macro, tmp_path / "test.klmacro")
    assert path.exists()
    loaded = load_macro(path)
    assert loaded.name == "测试宏"
    assert loaded.loop_mode == LoopMode.DURATION
    assert loaded.duration_seconds == 12.5
    assert len(loaded.steps) == 2
    assert loaded.steps[0].key_name == "A"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["format"] == "keylens-macro"


def test_clone_gets_new_id() -> None:
    step = MacroStep(type=StepType.CLICK, x=1, y=2)
    clone = step.clone()
    assert clone.id != step.id
    assert clone.x == 1


def test_invalid_step_type_is_skipped() -> None:
    macro = Macro.from_dict({"steps": [{"type": "nope"}, {"type": "click", "x": 1, "y": 2}]})
    assert len(macro.steps) == 1


def test_miss_policy_labels() -> None:
    assert ElementMissPolicy.FALLBACK.label == "回退原始坐标"
    assert TargetMode.ELEMENT.label == "UI 元素"
    assert OCRRegionKind.FULL.label == "全部屏幕"


def test_total_delay_ignores_disabled() -> None:
    macro = Macro(
        steps=[
            MacroStep(type=StepType.CLICK, delay_ms=100, x=1, y=2),
            MacroStep(type=StepType.CLICK, delay_ms=200, x=2, y=3, enabled=False),
            MacroStep(type=StepType.CLICK, delay_ms=50, x=3, y=4),
        ]
    )
    assert macro.total_delay_ms == 150


def test_candidate_roundtrip_and_target_modes() -> None:
    info = UIElementInfo(
        name="图标",
        control_type="Button",
        control_type_id=50000,
        automation_id="icon",
        rect=Rect(10, 10, 40, 30),
    )
    candidate = UICandidate(
        rect=Rect(10, 10, 40, 30),
        image_png="aGVsbG8=",
        label="Button「图标」",
        source="uia",
        info=info,
    )
    step = MacroStep(
        type=StepType.CLICK,
        x=20,
        y=20,
        candidates=[candidate],
        selected_candidate_id=candidate.id,
        target_mode=TargetMode.IMAGE,
    )
    loaded = MacroStep.from_dict(step.to_dict())
    assert loaded is not None
    assert len(loaded.candidates) == 1
    assert loaded.selected_candidate is not None
    assert loaded.selected_candidate.label == "Button「图标」"
    assert loaded.can_use_image
    assert loaded.can_use_element
    assert loaded.effective_target_mode == TargetMode.IMAGE

    loaded.target_mode = TargetMode.COORDINATE
    assert loaded.effective_target_mode == TargetMode.COORDINATE


def test_candidate_without_uia_can_use_image_only() -> None:
    candidate = UICandidate(rect=Rect(1, 2, 30, 20), image_png="aGVsbG8=", source="manual")
    step = MacroStep(
        type=StepType.CLICK,
        candidates=[candidate],
        selected_candidate_id=candidate.id,
        target_mode=TargetMode.IMAGE,
    )
    assert step.can_use_image
    assert not step.can_use_element
    assert step.effective_target_mode == TargetMode.IMAGE


def test_config_ocr_hotkey_and_threshold() -> None:
    from keylens.config import AppConfig

    cfg = AppConfig()
    cfg.hotkeys.ocr = "Ctrl+Alt+O"
    cfg.image_match_threshold = 0.9
    loaded = AppConfig.from_dict(cfg.to_dict())
    assert loaded.hotkeys.ocr == "Ctrl+Alt+O"
    assert loaded.image_match_threshold == 0.9


