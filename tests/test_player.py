from __future__ import annotations

import threading
import time

from keylens.image_match import TemplateMatch
from keylens.models import (
    ElementMissPolicy,
    LoopMode,
    Macro,
    MacroStep,
    Rect,
    StepType,
    TargetMode,
    UICandidate,
    UIElementInfo,
)
from keylens.player import InputBackend, PlaybackOptions, Player, PlayerCallbacks


class FakeBackend(InputBackend):
    def __init__(self) -> None:
        self.events: list[tuple[int, str, object]] = []

    def _add(self, name: str, value: object) -> None:
        self.events.append((time.perf_counter_ns(), name, value))

    def click(self, x: int, y: int, button: str = "left") -> None:
        self._add("click", (x, y, button))

    def key_down(self, vk: int, scan: int = 0, extended: bool = False) -> None:
        self._add("down", vk)

    def key_up(self, vk: int, scan: int = 0, extended: bool = False) -> None:
        self._add("up", vk)

    def wheel(self, x: int, y: int, delta: int) -> None:
        self._add("wheel", (x, y, delta))

    def move(self, x: int, y: int) -> None:
        self._add("move", (x, y))


class FakeOcr:
    keep_history = False

    def __init__(self) -> None:
        self.copied: list[str] = []
        self.calls = 0

    def resolve_engine(self) -> None:
        return None

    def recognize_step(self, config):  # noqa: ANN001
        self.calls += 1
        from keylens.ocr import OCRLine, OCRResult

        return OCRResult(
            text="识别文本",
            raw_text="识别文本",
            lines=[OCRLine("识别文本", Rect(0, 0, 10, 10))],
            language="zh-Hans",
            engine="fake",
            elapsed_ms=1.0,
            image_width=10,
            image_height=10,
        )

    def copy_to_clipboard(self, text: str) -> None:
        self.copied.append(text)


def make_player(backend: FakeBackend, done: threading.Event, results: list, **kwargs) -> Player:
    def finished(report) -> None:
        results.append(report)
        done.set()

    return Player(
        FakeOcr(),
        PlayerCallbacks(on_finished=finished),
        input_backend=backend,
        **kwargs,
    )


def test_intervals_and_loop_count() -> None:
    backend = FakeBackend()
    done = threading.Event()
    results: list = []
    player = make_player(backend, done, results)
    macro = Macro(
        steps=[
            MacroStep(type=StepType.CLICK, delay_ms=80, x=10, y=20),
            MacroStep(type=StepType.KEY_DOWN, delay_ms=140, vk=0x41, scan=30, key_name="A"),
            MacroStep(type=StepType.KEY_UP, delay_ms=50, vk=0x41, scan=30, key_name="A"),
        ]
    )
    assert player.start(macro, PlaybackOptions(loop_mode=LoopMode.COUNT, loop_count=2))
    assert done.wait(5.0)
    report = results[0]
    assert report.errors == []
    assert report.passes_completed == 2
    assert report.steps_executed == 6
    times = [event[0] for event in backend.events]
    assert len(times) == 6  # first event happens after the first delay
    expected = [140, 50, 80, 140, 50]
    for index, expected_ms in enumerate(expected, start=1):
        actual_ms = (times[index] - times[index - 1]) / 1_000_000
        assert abs(actual_ms - expected_ms) <= 20, (index, actual_ms)


def test_infinite_loop_stops_quickly() -> None:
    backend = FakeBackend()
    done = threading.Event()
    results: list = []
    player = make_player(backend, done, results)
    macro = Macro(steps=[MacroStep(type=StepType.CLICK, delay_ms=30, x=1, y=1)])
    assert player.start(macro, PlaybackOptions(loop_mode=LoopMode.INFINITE))
    time.sleep(0.18)
    started_stop = time.perf_counter()
    player.stop("手动中止")
    assert done.wait(2.0)
    elapsed_stop = (time.perf_counter() - started_stop) * 1000
    assert elapsed_stop <= 100
    report = results[0]
    assert report.stopped_reason == "手动中止"
    assert report.passes_completed >= 1


def test_pause_resume_shifts_deadline() -> None:
    backend = FakeBackend()
    done = threading.Event()
    results: list = []
    player = make_player(backend, done, results)
    macro = Macro(
        steps=[
            MacroStep(type=StepType.CLICK, delay_ms=0, x=1, y=1),
            MacroStep(type=StepType.CLICK, delay_ms=300, x=2, y=2),
        ]
    )
    assert player.start(macro, PlaybackOptions(loop_mode=LoopMode.COUNT, loop_count=1))
    while len(backend.events) < 1:
        time.sleep(0.002)
    time.sleep(0.06)
    assert player.pause()
    time.sleep(0.18)
    assert player.resume()
    assert done.wait(3.0)
    times = [event[0] for event in backend.events]
    assert len(times) == 2
    interval = (times[1] - times[0]) / 1_000_000
    assert 450 <= interval <= 620, interval
    report = results[0]
    assert report.errors == []


def test_duration_loop_stops() -> None:
    backend = FakeBackend()
    done = threading.Event()
    results: list = []
    player = make_player(backend, done, results)
    macro = Macro(steps=[MacroStep(type=StepType.CLICK, delay_ms=10, x=1, y=1)])
    assert player.start(
        macro,
        PlaybackOptions(loop_mode=LoopMode.DURATION, duration_seconds=0.15),
    )
    assert done.wait(3.0)
    report = results[0]
    assert report.stopped_reason == "达到设定时长"
    assert report.steps_executed >= 2
    assert report.active_elapsed_ms >= 120


def test_element_miss_fallback_to_coordinate() -> None:
    backend = FakeBackend()
    done = threading.Event()
    results: list = []

    class FakeUIA:
        automation = object()

        def find_element(self, *args, **kwargs):  # noqa: ANN002, ANN003
            return None

    info = UIElementInfo(name="缺失按钮", control_type="Button", control_type_id=50000, automation_id="gone")
    macro = Macro(
        steps=[
            MacroStep(
                type=StepType.CLICK,
                delay_ms=0,
                x=321,
                y=123,
                ui=info,
                target_mode=TargetMode.ELEMENT,
            )
        ]
    )
    player = make_player(backend, done, results, uia=FakeUIA())
    assert player.start(
        macro,
        PlaybackOptions(
            loop_mode=LoopMode.COUNT,
            loop_count=1,
            element_miss_policy=ElementMissPolicy.FALLBACK,
        ),
    )
    assert done.wait(2.0)
    assert backend.events[0][1] == "click"
    assert backend.events[0][2][:2] == (321, 123)
    assert any("回退" in warning for warning in results[0].warnings)


def test_element_miss_abort() -> None:
    backend = FakeBackend()
    done = threading.Event()
    results: list = []

    class FakeUIA:
        automation = object()

        def find_element(self, *args, **kwargs):  # noqa: ANN002, ANN003
            return None

    info = UIElementInfo(name="缺失", control_type="Button", control_type_id=50000, automation_id="gone")
    macro = Macro(
        steps=[
            MacroStep(
                type=StepType.CLICK,
                delay_ms=0,
                x=1,
                y=1,
                ui=info,
                target_mode=TargetMode.ELEMENT,
            )
        ]
    )
    player = make_player(backend, done, results, uia=FakeUIA())
    assert player.start(
        macro,
        PlaybackOptions(element_miss_policy=ElementMissPolicy.ABORT),
    )
    assert done.wait(2.0)
    assert results[0].errors
    assert backend.events == []


def test_ocr_step_copies_clipboard() -> None:
    backend = FakeBackend()
    done = threading.Event()
    results: list = []
    fake_ocr = FakeOcr()

    def finished(report) -> None:
        results.append(report)
        done.set()

    player = Player(
        fake_ocr,
        PlayerCallbacks(on_finished=finished),
        input_backend=backend,
    )
    macro = Macro(steps=[MacroStep(type=StepType.OCR, delay_ms=0)])
    assert player.start(macro, PlaybackOptions())
    assert done.wait(2.0)
    assert fake_ocr.calls == 1
    assert fake_ocr.copied == ["识别文本"]
    assert results[0].ocr_results == [(macro.steps[0].id, "识别文本")]


def test_disabled_steps_are_skipped() -> None:
    backend = FakeBackend()
    done = threading.Event()
    results: list = []
    player = make_player(backend, done, results)
    macro = Macro(
        steps=[
            MacroStep(type=StepType.CLICK, delay_ms=0, x=1, y=1, enabled=False),
            MacroStep(type=StepType.CLICK, delay_ms=0, x=2, y=2),
        ]
    )
    assert player.start(macro, PlaybackOptions())
    assert done.wait(2.0)
    assert len(backend.events) == 1
    assert results[0].steps_executed == 1


def image_step() -> MacroStep:
    candidate = UICandidate(
        rect=Rect(0, 0, 20, 10),
        image_png="aGVsbG8=",
        label="手动目标",
        source="manual",
    )
    return MacroStep(
        type=StepType.CLICK,
        delay_ms=0,
        x=1,
        y=1,
        candidates=[candidate],
        selected_candidate_id=candidate.id,
        target_mode=TargetMode.IMAGE,
    )


def test_image_target_click(monkeypatch) -> None:  # noqa: ANN001
    backend = FakeBackend()
    done = threading.Event()
    results: list = []
    player = make_player(backend, done, results)
    monkeypatch.setattr(
        "keylens.player.locate_on_screen",
        lambda *args, **kwargs: TemplateMatch(100, 100, 20, 10, 0.95, 1.0),
    )
    step = image_step()
    step.offset_x = 3
    step.offset_y = -2
    assert player.start(Macro(steps=[step]), PlaybackOptions())
    assert done.wait(2.0)
    assert backend.events
    assert backend.events[0][1] == "click"
    assert backend.events[0][2][:2] == (113, 103)
    assert results[0].errors == []


def test_image_target_miss_falls_back(monkeypatch) -> None:  # noqa: ANN001
    backend = FakeBackend()
    done = threading.Event()
    results: list = []
    player = make_player(backend, done, results)
    monkeypatch.setattr("keylens.player.locate_on_screen", lambda *args, **kwargs: None)
    step = image_step()
    step.x, step.y = 44, 55
    assert player.start(
        Macro(steps=[step]),
        PlaybackOptions(element_miss_policy=ElementMissPolicy.FALLBACK),
    )
    assert done.wait(2.0)
    assert backend.events[0][2][:2] == (44, 55)
    assert any("截图目标" in warning for warning in results[0].warnings)

