"""Macro playback engine with three loop modes and interruptible millisecond timing.

The execution backend is injectable (``InputBackend``) so timing and loop logic
can be tested without moving the real cursor.  Production uses Win32 SendInput.
"""
from __future__ import annotations

import copy
import logging
import threading
import time
from dataclasses import dataclass, field
from enum import StrEnum

from . import win32
from .image_match import ImageMatchUnavailable, locate_on_screen
from .models import (
    ElementMissPolicy,
    LoopMode,
    Macro,
    MacroStep,
    OCRStepConfig,
    StepType,
    TargetMode,
)
from .ocr import OCRResult, OcrService
from .timing import one_millisecond_timer
from .uia import UIAAutomation, click_rect_center

log = logging.getLogger(__name__)


class PlayerState(StrEnum):
    IDLE = "idle"
    PLAYING = "playing"
    PAUSED = "paused"
    STOPPING = "stopping"


class InputBackend:
    def key_down(self, vk: int, scan: int = 0, extended: bool = False) -> None:
        win32.key_down(vk, scan, extended)

    def key_up(self, vk: int, scan: int = 0, extended: bool = False) -> None:
        win32.key_up(vk, scan, extended)

    def click(self, x: int, y: int, button: str = "left") -> None:
        win32.click_at(x, y, button)

    def wheel(self, x: int, y: int, delta: int) -> None:
        win32.wheel_at(x, y, delta)

    def move(self, x: int, y: int) -> None:
        win32.move_to(x, y)


@dataclass
class PlaybackOptions:
    loop_mode: LoopMode = LoopMode.COUNT
    loop_count: int = 1
    duration_seconds: float = 30.0
    element_miss_policy: ElementMissPolicy = ElementMissPolicy.FALLBACK
    image_match_threshold: float = 0.82


@dataclass
class PlaybackReport:
    started_at: float = field(default_factory=time.time)
    ended_at: float = 0.0
    passes_completed: int = 0
    steps_executed: int = 0
    steps_skipped: int = 0
    elapsed_ms: float = 0.0
    active_elapsed_ms: float = 0.0
    paused_ms: float = 0.0
    lateness_samples_ms: list[float] = field(default_factory=list)
    max_lateness_ms: float = 0.0
    avg_lateness_ms: float = 0.0
    ocr_results: list[tuple[str, str]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    stopped_reason: str = "完成"

    def finalise(self) -> None:
        self.ended_at = self.ended_at or time.time()
        self.elapsed_ms = max(0.0, (self.ended_at - self.started_at) * 1000.0)
        if self.lateness_samples_ms:
            self.max_lateness_ms = max(self.lateness_samples_ms)
            self.avg_lateness_ms = sum(self.lateness_samples_ms) / len(self.lateness_samples_ms)

    def summary(self) -> str:
        return (
            f"{self.stopped_reason} · {self.passes_completed} 轮 · {self.steps_executed} 步 · "
            f"用时 {self.active_elapsed_ms/1000:.2f}s · 最大延迟 {self.max_lateness_ms:.1f}ms"
        )


@dataclass
class PlayerCallbacks:
    on_state: callable | None = None
    on_started: callable | None = None
    on_step: callable | None = None
    on_ocr: callable | None = None
    on_log: callable | None = None
    on_finished: callable | None = None


class Player:
    def __init__(
        self,
        ocr_service: OcrService,
        callbacks: PlayerCallbacks | None = None,
        *,
        input_backend: InputBackend | None = None,
        uia: UIAAutomation | None = None,
    ) -> None:
        self.ocr_service = ocr_service
        self.callbacks = callbacks or PlayerCallbacks()
        self.input = input_backend or InputBackend()
        self._uia = uia
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._pause_requested = threading.Event()
        self._pause_started_ns = 0
        self._paused_total_ns = 0
        self._state = PlayerState.IDLE
        self._lock = threading.RLock()
        self._report = PlaybackReport()
        self._macro: Macro | None = None
        self._options = PlaybackOptions()

    @property
    def state(self) -> PlayerState:
        return self._state

    @property
    def report(self) -> PlaybackReport:
        return self._report

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def uia(self) -> UIAAutomation:
        if self._uia is None:
            self._uia = UIAAutomation()
        return self._uia

    def start(self, macro: Macro, options: PlaybackOptions) -> bool:
        with self._lock:
            if self.running:
                return False
            enabled = [step for step in macro.steps if step.enabled]
            if not enabled:
                self._emit_error("没有可执行的步骤（全部被禁用或列表为空）")
                return False
            # Snapshot: the GUI may be edited while a loop is running.
            self._macro = Macro.from_dict(copy.deepcopy(macro.to_dict()))
            self._options = options
            self._stop.clear()
            self._pause_requested.clear()
            self._pause_started_ns = 0
            self._paused_total_ns = 0
            self._report = PlaybackReport(stopped_reason="运行中")
            self._set_state(PlayerState.PLAYING)
            self._thread = threading.Thread(target=self._run, name="KeyLens-Player", daemon=True)
            self._thread.start()
            return True

    def pause(self) -> bool:
        with self._lock:
            if self._state != PlayerState.PLAYING:
                return False
            self._pause_requested.set()
            self._set_state(PlayerState.PAUSED)
            return True

    def resume(self) -> bool:
        with self._lock:
            if self._state != PlayerState.PAUSED:
                return False
            self._pause_requested.clear()
            self._set_state(PlayerState.PLAYING)
            return True

    def toggle_pause(self) -> bool:
        if self._state == PlayerState.PLAYING:
            return self.pause()
        if self._state == PlayerState.PAUSED:
            return self.resume()
        return False

    def stop(self, reason: str = "手动中止") -> None:
        with self._lock:
            if not self.running and self._state == PlayerState.IDLE:
                return
            self._stop.set()
            self._pause_requested.clear()
            self._report.stopped_reason = reason
            if self._state != PlayerState.IDLE:
                self._set_state(PlayerState.STOPPING)

    def wait(self, timeout: float | None = None) -> bool:
        thread = self._thread
        if thread is None:
            return True
        thread.join(timeout)
        return not thread.is_alive()

    # ------------------------------------------------------------------
    # Worker
    # ------------------------------------------------------------------

    def _run(self) -> None:
        macro = self._macro
        options = self._options
        report = self._report
        assert macro is not None
        enabled = [step for step in macro.steps if step.enabled]
        total = len(enabled)
        run_perf_started_ns = 0
        try:
            self._emit_started(report)
            # Initialise expensive engines before the timing baseline so the
            # first step is not penalised by model/COM startup.
            if any(step.type == StepType.OCR for step in enabled):
                try:
                    self.ocr_service.resolve_engine()
                except Exception as exc:  # noqa: BLE001
                    report.warnings.append(f"OCR 引擎预热失败：{exc}")
            if any(step.effective_target_mode == TargetMode.ELEMENT for step in enabled):
                try:
                    _ = self.uia.automation
                except Exception as exc:  # noqa: BLE001
                    report.warnings.append(f"UI Automation 预热失败：{exc}")

            with one_millisecond_timer():
                run_perf_started_ns = time.perf_counter_ns()
                self._run_loops(enabled, total, options, report)
        except Exception as exc:  # noqa: BLE001
            log.exception("playback crashed")
            report.errors.append(f"回放异常：{exc}")
            report.stopped_reason = "异常中止"
        finally:
            if run_perf_started_ns == 0:
                run_perf_started_ns = time.perf_counter_ns()
            report.active_elapsed_ms = max(
                0.0,
                ((time.perf_counter_ns() - run_perf_started_ns) - self._paused_total_ns) / 1e6,
            )
            report.paused_ms = self._paused_total_ns / 1e6
            report.finalise()
            self._paused_total_ns = 0
            self._set_state(PlayerState.IDLE)
            self._emit_finished(report)
            log.info("Playback finished: %s", report.summary())

    def _run_loops(
        self,
        steps: list[MacroStep],
        total: int,
        options: PlaybackOptions,
        report: PlaybackReport,
    ) -> None:
        # Resolve the first UI-element target before the clock starts.  UIA
        # lookup can take >100 ms; without this the very first click would be
        # late (subsequent intervals are protected by per-step scheduling).
        first_prepared = self._prepare_step(steps[0], report) if steps else _SKIP
        if first_prepared is _ABORT:
            report.stopped_reason = "步骤执行失败"
            return
        base_ns = time.perf_counter_ns()
        previous_action_ns = base_ns
        mode = options.loop_mode
        duration_ns = max(1, int(options.duration_seconds * 1_000_000_000))
        pass_index = 0
        first_step_consumed = False
        max_passes = max(1, int(options.loop_count)) if mode == LoopMode.COUNT else 10_000_000
        while pass_index < max_passes:
            if self._stop.is_set():
                report.stopped_reason = "手动中止"
                return
            for index, step in enumerate(steps):
                if self._stop.is_set():
                    report.stopped_reason = "手动中止"
                    return
                if mode == LoopMode.DURATION and report.steps_executed > 0:
                    active = (time.perf_counter_ns() - base_ns - self._paused_total_ns) / 1_000_000_000
                    if active >= duration_ns / 1_000_000_000:
                        report.stopped_reason = "达到设定时长"
                        return
                # Schedule from the actual start of the previous action, not a
                # cumulative ideal timeline.  If one action is late, the next
                # interval still matches the recorded delay.
                target_ns = previous_action_ns + max(0, step.delay_ms) * 1_000_000

                if not first_step_consumed:
                    prepared = first_prepared
                    first_step_consumed = True
                else:
                    # Template matching needs the screen just before the click,
                    # not right after the previous action (a menu may still be
                    # animating).  Start matching ~100 ms before the deadline.
                    if step.effective_target_mode == TargetMode.IMAGE:
                        lead_target = target_ns - 100_000_000
                        if lead_target > time.perf_counter_ns():
                            if not self._wait_until(lead_target):
                                report.stopped_reason = "手动中止"
                                return
                    prepared = self._prepare_step(step, report)
                if prepared is _ABORT:
                    report.stopped_reason = "步骤执行失败"
                    return
                if prepared is _SKIP:
                    report.steps_skipped += 1
                    continue
                if not self._wait_until(target_ns):
                    report.stopped_reason = "手动中止"
                    return
                action_started = time.perf_counter_ns()
                lateness_ms = (
                    action_started - (target_ns + self._paused_total_ns)
                ) / 1_000_000
                report.lateness_samples_ms.append(max(0.0, lateness_ms))
                if lateness_ms > 20.0:
                    message = f"第 {index + 1} 步晚于计划 {lateness_ms:.1f}ms"
                    report.warnings.append(message)
                    self._emit_log(message)
                try:
                    self._execute_step(step, prepared, report)
                except Exception as exc:  # noqa: BLE001
                    message = f"第 {index + 1} 步“{step.type.label}”执行失败：{exc}"
                    report.errors.append(message)
                    self._emit_error(message)
                    report.stopped_reason = "步骤执行失败"
                    return
                previous_action_ns = action_started
                report.steps_executed += 1
                self._emit_step(step, index + 1, total)
            report.passes_completed += 1
            pass_index += 1
            if mode == LoopMode.COUNT and pass_index >= max_passes:
                report.stopped_reason = "完成"
                return
            if mode == LoopMode.DURATION:
                active = (time.perf_counter_ns() - base_ns - self._paused_total_ns) / 1_000_000_000
                if active >= duration_ns / 1_000_000_000:
                    report.stopped_reason = "达到设定时长"
                    return
        report.stopped_reason = "达到设定时长" if mode == LoopMode.DURATION else "完成"

    # Sentinel values returned by _prepare_step.
    # They are module-level objects so identity checks are unambiguous.

    def _prepare_step(self, step: MacroStep, report: PlaybackReport):
        if step.type in (StepType.KEY_DOWN, StepType.KEY_UP, StepType.OCR):
            return _OK
        if step.type != StepType.CLICK:
            return self._coordinates(step)
        mode = step.effective_target_mode
        if mode == TargetMode.IMAGE:
            matched = self._match_image(step, report)
            if matched is not None:
                return matched
            return self._apply_miss_policy(step, report, "未在屏幕上匹配到截图目标")
        if mode == TargetMode.ELEMENT:
            selected = step.selected_candidate
            target_info = (selected.info if selected and selected.info else None) or step.ui
            if target_info is None:
                return self._apply_miss_policy(step, report, "UI 元素信息为空")
            try:
                match = self.uia.find_element(
                    target_info,
                    saved_rect=target_info.rect,
                    window_title=target_info.window_title,
                )
            except Exception as exc:  # noqa: BLE001
                match = None
                report.warnings.append(f"UIA 查找异常：{exc}")
            if match is not None:
                x, y = click_rect_center(match.info.rect, step.offset_x, step.offset_y)
                return x, y
            # UIA identity can be stale; the captured thumbnail is a useful
            # second chance before giving up.
            if step.can_use_image:
                self._emit_log("UI 元素未找到，尝试截图匹配…")
                matched = self._match_image(step, report, warn=False)
                if matched is not None:
                    report.warnings.append("UI 元素失效，已改用截图匹配")
                    return matched
            return self._apply_miss_policy(step, report, "未找到 UI 元素")
        return self._coordinates(step)

    def _match_image(
        self,
        step: MacroStep,
        report: PlaybackReport,
        *,
        warn: bool = True,
    ) -> tuple[int, int] | None:
        candidate = step.selected_candidate
        if candidate is None or not candidate.image_png:
            return None
        try:
            import base64

            template = base64.b64decode(candidate.image_png)
            match = locate_on_screen(
                template,
                threshold=self._options.image_match_threshold,
            )
        except ImageMatchUnavailable as exc:
            report.warnings.append(str(exc))
            self._emit_log(str(exc))
            return None
        except Exception as exc:  # noqa: BLE001
            report.warnings.append(f"截图匹配失败：{exc}")
            return None
        if match is None:
            if warn:
                report.warnings.append("截图目标未在当前屏幕上找到")
                self._emit_log("截图目标未找到")
            return None
        self._emit_log(
            f"截图匹配成功：({match.center[0]},{match.center[1]}) 相似度 {match.score:.3f}"
        )
        return int(match.center[0] + step.offset_x), int(match.center[1] + step.offset_y)

    def _apply_miss_policy(
        self,
        step: MacroStep,
        report: PlaybackReport,
        reason: str,
    ):
        policy = self._options.element_miss_policy
        if policy == ElementMissPolicy.FALLBACK and step.x is not None and step.y is not None:
            report.warnings.append(f"{reason}，已回退原始坐标")
            self._emit_log(f"{reason}，回退坐标 ({step.x},{step.y})")
            return step.x, step.y
        if policy == ElementMissPolicy.SKIP:
            report.warnings.append(f"{reason}，跳过该步骤")
            self._emit_log(f"{reason}，跳过该步骤")
            return _SKIP
        report.errors.append(f"{reason}，回放中止")
        self._emit_error(f"{reason}，回放中止")
        return _ABORT

    def _coordinates(self, step: MacroStep):
        if step.x is None or step.y is None:
            return _SKIP
        return int(step.x), int(step.y)

    def _execute_step(self, step: MacroStep, prepared, report: PlaybackReport) -> None:
        if step.type == StepType.KEY_DOWN:
            if step.vk is None:
                raise ValueError("缺少键码")
            self.input.key_down(step.vk, step.scan or 0, step.extended)
        elif step.type == StepType.KEY_UP:
            if step.vk is None:
                raise ValueError("缺少键码")
            self.input.key_up(step.vk, step.scan or 0, step.extended)
        elif step.type == StepType.CLICK:
            if not isinstance(prepared, tuple):
                raise ValueError("缺少点击坐标")
            x, y = prepared
            self.input.click(x, y, step.button or "left")
        elif step.type == StepType.WHEEL:
            if not isinstance(prepared, tuple):
                raise ValueError("缺少滚轮坐标")
            x, y = prepared
            self.input.wheel(x, y, int(step.wheel_delta or 0))
        elif step.type == StepType.MOVE:
            if not isinstance(prepared, tuple):
                raise ValueError("缺少移动坐标")
            x, y = prepared
            self.input.move(x, y)
        elif step.type == StepType.OCR:
            self._execute_ocr(step, report)
        else:
            raise ValueError(f"未知步骤类型：{step.type}")

    def _execute_ocr(self, step: MacroStep, report: PlaybackReport) -> None:
        config = step.ocr or OCRStepConfig()
        result = self.ocr_service.recognize_step(config)
        if config.copy_to_clipboard:
            self.ocr_service.copy_to_clipboard(result.text)
        report.ocr_results.append((step.id, result.text))
        self._emit_ocr(step, result)
        if config.log_result:
            preview = result.text.replace("\n", " ⏎ ")
            if len(preview) > 200:
                preview = preview[:200] + "…"
            self._emit_log(f"OCR：{preview or '(空)'}")

    # ------------------------------------------------------------------
    # Waiting / pause
    # ------------------------------------------------------------------

    def _wait_until(self, target_ns: int) -> bool:
        while True:
            if self._stop.is_set():
                return False
            if self._pause_requested.is_set():
                pause_started = time.perf_counter_ns()
                if not self._pause_started_ns:
                    self._pause_started_ns = pause_started
                while self._pause_requested.is_set() and not self._stop.is_set():
                    time.sleep(0.005)
                if self._stop.is_set():
                    self._paused_total_ns += time.perf_counter_ns() - pause_started
                    self._pause_started_ns = 0
                    return False
                self._paused_total_ns += time.perf_counter_ns() - pause_started
                self._pause_started_ns = 0
                continue
            remaining = (target_ns + self._paused_total_ns) - time.perf_counter_ns()
            if remaining <= 0:
                return True
            if remaining > 2_000_000:
                # Wake at least every 10 ms so pause/stop stay responsive.
                time.sleep(min((remaining - 1_500_000) / 1_000_000_000, 0.01))
            else:
                time.sleep(0)

    # ------------------------------------------------------------------
    # Callbacks
    # ------------------------------------------------------------------

    def _set_state(self, state: PlayerState) -> None:
        self._state = state
        callback = self.callbacks.on_state
        if callback:
            try:
                callback(state)
            except Exception:  # noqa: BLE001
                log.exception("on_state callback failed")

    def _emit_started(self, report: PlaybackReport) -> None:
        callback = self.callbacks.on_started
        if callback:
            callback(report)

    def _emit_step(self, step: MacroStep, index: int, total: int) -> None:
        callback = self.callbacks.on_step
        if callback:
            callback(step, index, total)

    def _emit_ocr(self, step: MacroStep, result: OCRResult) -> None:
        callback = self.callbacks.on_ocr
        if callback:
            callback(step, result)

    def _emit_log(self, text: str) -> None:
        callback = self.callbacks.on_log
        if callback:
            callback(text)

    def _emit_error(self, text: str) -> None:
        callback = self.callbacks.on_log
        if callback:
            callback("错误：" + text)
        log.error(text)

    def _emit_finished(self, report: PlaybackReport) -> None:
        callback = self.callbacks.on_finished
        if callback:
            callback(report)


class _Sentinel:
    def __init__(self, name: str) -> None:
        self.name = name

    def __repr__(self) -> str:
        return self.name


_SKIP = _Sentinel("SKIP")
_ABORT = _Sentinel("ABORT")
_OK = _Sentinel("OK")
