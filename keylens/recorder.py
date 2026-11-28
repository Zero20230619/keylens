"""Global keyboard/mouse recorder with asynchronous UIA enrichment."""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import logging
import os
import queue
import threading
import time
from dataclasses import dataclass
from typing import Callable

from .candidates import capture_click_snapshot, candidate_from_info, ClickSnapshot
from .models import MacroStep, OCRStepConfig, Rect, StepType, TargetMode, UIElementInfo
from .uia import UIAAutomation
from .win32 import (
    get_foreground_process_id,
    is_own_window_at_point,
    vk_name,
)

log = logging.getLogger(__name__)

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14

WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_MOUSEWHEEL = 0x020A
WM_XBUTTONDOWN = 0x020B
WM_XBUTTONUP = 0x020C
WM_MOUSEHWHEEL = 0x020E

LLKHF_EXTENDED = 0x01
LLKHF_INJECTED = 0x10
LLMHF_INJECTED = 0x01

ULONG_PTR = ctypes.c_size_t
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wt.WPARAM, wt.LPARAM)


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wt.DWORD),
        ("scanCode", wt.DWORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", wt.POINT),
        ("mouseData", wt.DWORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD]
user32.SetWindowsHookExW.restype = wt.HHOOK
user32.UnhookWindowsHookEx.argtypes = [wt.HHOOK]
user32.UnhookWindowsHookEx.restype = wt.BOOL
user32.CallNextHookEx.argtypes = [wt.HHOOK, ctypes.c_int, wt.WPARAM, wt.LPARAM]
user32.CallNextHookEx.restype = ctypes.c_ssize_t
user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
user32.GetMessageW.restype = wt.BOOL
user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
kernel32.GetModuleHandleW.restype = wt.HMODULE

WM_QUIT = 0x0012


@dataclass
class RecorderCallbacks:
    on_step: Callable[[MacroStep], None] | None = None
    on_step_updated: Callable[[MacroStep], None] | None = None
    on_status: Callable[[str], None] | None = None
    on_error: Callable[[str], None] | None = None


class Recorder:
    """Capture global input on a dedicated message-loop thread.

    Mouse buttons are captured once per press (the matching release is not a
    separate step; playback synthesises the full click).  Keyboard events keep
    both down and up so modifier chords (Ctrl+C) replay correctly.

    UIA lookup runs on a second thread.  A low-level hook must return within the
    system timeout, so doing COM calls inside the hook would be unsafe and could
    get the hook silently removed.
    """

    def __init__(self, callbacks: RecorderCallbacks | None = None) -> None:
        self.callbacks = callbacks or RecorderCallbacks()
        self._lock = threading.RLock()
        self._recording = False
        self._start_ns = 0
        self._last_event_ns = 0
        self._last_move_ns = 0
        self._last_move_pos: tuple[int, int] | None = None
        self._pressed_keys: set[int] = set()
        self._exclude_vks: set[int] = set()
        self._ignore_own_window = True
        self._ignore_injected = True
        self._capture_candidates = True
        self._record_mouse_move = False
        self._mouse_move_interval_ms = 25

        self._hook_thread: threading.Thread | None = None
        self._hook_thread_id = 0
        self._hook_ready = threading.Event()
        self._hook_ok = False
        self._stop_requested = threading.Event()
        self._kb_hook = None
        self._mouse_hook = None

        self._enrich_queue: queue.Queue[tuple[MacroStep, int, int, ClickSnapshot | None] | None] = queue.Queue()
        self._enrich_thread: threading.Thread | None = None
        self._enrich_ready = threading.Event()

        self._steps: list[MacroStep] = []
        self._started_at = 0.0
        self._suspended_at_ns = 0

    @property
    def recording(self) -> bool:
        return self._recording

    @property
    def steps(self) -> list[MacroStep]:
        with self._lock:
            return list(self._steps)

    def configure(
        self,
        *,
        record_mouse_move: bool = False,
        mouse_move_interval_ms: int = 25,
        exclude_vks: set[int] | None = None,
        ignore_own_window: bool = True,
        ignore_injected: bool = True,
        capture_candidates: bool = True,
    ) -> None:
        self._record_mouse_move = bool(record_mouse_move)
        self._mouse_move_interval_ms = max(5, int(mouse_move_interval_ms))
        self._exclude_vks = set(exclude_vks or set())
        self._ignore_own_window = bool(ignore_own_window)
        self._ignore_injected = bool(ignore_injected)
        self._capture_candidates = bool(capture_candidates)

    def start(self) -> bool:
        with self._lock:
            if self._recording:
                return False
            self._steps = []
            self._pressed_keys.clear()
            self._last_move_pos = None
            self._last_move_ns = 0
            self._stop_requested.clear()
            self._start_ns = time.perf_counter_ns()
            self._last_event_ns = self._start_ns
            self._started_at = time.time()
            self._recording = True

        self._hook_ready.clear()
        self._enrich_ready.clear()
        self._hook_ok = False
        self._enrich_thread = threading.Thread(target=self._enrich_loop, name="KeyLens-UIA", daemon=True)
        self._enrich_thread.start()
        self._enrich_thread_ready_wait()
        self._hook_thread = threading.Thread(target=self._hook_loop, name="KeyLens-Hooks", daemon=True)
        self._hook_thread.start()
        if not self._hook_ready.wait(2.0) or not self._hook_ok:
            self._recording = False
            self._stop_requested.set()
            self._enrich_queue.put(None)
            if self._enrich_thread and self._enrich_thread.is_alive():
                self._enrich_thread.join(timeout=1.0)
            self._emit_error("全局键鼠钩子安装失败或超时。请尝试以管理员身份运行。")
            return False
        self._emit_status("录音中")
        log.info("Recording started")
        return True

    def stop(self) -> list[MacroStep]:
        with self._lock:
            if not self._recording:
                return self.steps
            self._recording = False
            self._stop_requested.set()
        hook_thread = self._hook_thread
        if hook_thread and hook_thread.is_alive():
            if self._hook_thread_id:
                user32.PostThreadMessageW(self._hook_thread_id, WM_QUIT, 0, 0)
            hook_thread.join(timeout=1.5)
        self._enrich_queue.put(None)
        enrich_thread = self._enrich_thread
        if enrich_thread and enrich_thread.is_alive():
            enrich_thread.join(timeout=4.0)
        # Drain pending UIA results that were produced just before stop.
        self._hook_thread = None
        self._enrich_thread = None
        self._emit_status("录制结束")
        log.info("Recording stopped: %s steps", len(self._steps))
        return self.steps

    def _enrich_thread_ready_wait(self) -> None:
        # UIAAutomation COM setup is lazy; nothing to wait for, but keep the
        # event for future synchronous initialisation.
        self._enrich_ready.set()

    # ------------------------------------------------------------------
    # Hooks
    # ------------------------------------------------------------------

    def _hook_loop(self) -> None:
        self._hook_thread_id = int(kernel32.GetCurrentThreadId())
        module = kernel32.GetModuleHandleW(None)
        kb_proc = HOOKPROC(self._keyboard_proc)
        mouse_proc = HOOKPROC(self._mouse_proc)
        self._kb_proc_ref = kb_proc
        self._mouse_proc_ref = mouse_proc
        self._kb_hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, kb_proc, module, 0)
        self._mouse_hook = user32.SetWindowsHookExW(WH_MOUSE_LL, mouse_proc, module, 0)
        if not self._kb_hook or not self._mouse_hook:
            error = ctypes.get_last_error()
            if self._kb_hook:
                user32.UnhookWindowsHookEx(self._kb_hook)
            if self._mouse_hook:
                user32.UnhookWindowsHookEx(self._mouse_hook)
            self._hook_ok = False
            self._hook_ready.set()
            log.error("SetWindowsHookEx failed: WinError %s", error)
            return
        self._hook_ok = True
        self._hook_ready.set()
        msg = wt.MSG()
        while not self._stop_requested.is_set():
            result = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if result <= 0:
                break
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        user32.UnhookWindowsHookEx(self._kb_hook)
        user32.UnhookWindowsHookEx(self._mouse_hook)
        self._kb_hook = None
        self._mouse_hook = None

    def _keyboard_proc(self, n_code: int, w_param: int, l_param: int) -> int:
        if n_code >= 0 and self._recording:
            try:
                data = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                self._handle_key(int(data.vkCode), int(data.scanCode), int(data.flags), int(w_param))
            except Exception:  # noqa: BLE001 - never break the hook chain
                log.exception("keyboard hook error")
        return int(user32.CallNextHookEx(self._kb_hook, n_code, w_param, l_param))

    def _mouse_proc(self, n_code: int, w_param: int, l_param: int) -> int:
        if n_code >= 0 and self._recording:
            try:
                data = ctypes.cast(l_param, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                self._handle_mouse(int(w_param), data)
            except Exception:  # noqa: BLE001
                log.exception("mouse hook error")
        return int(user32.CallNextHookEx(self._mouse_hook, n_code, w_param, l_param))

    # ------------------------------------------------------------------
    # Event conversion
    # ------------------------------------------------------------------

    def _should_ignore(self, injected: bool, point: tuple[int, int] | None = None) -> bool:
        if injected and self._ignore_injected:
            return True
        if self._ignore_own_window:
            try:
                if point is not None:
                    # At WM_LBUTTONDOWN the target window has not necessarily
                    # become foreground yet, so test the window under the
                    # cursor rather than GetForegroundWindow().
                    return is_own_window_at_point(*point)
                return get_foreground_process_id() == os.getpid()
            except Exception:  # noqa: BLE001
                return False
        return False

    def _handle_key(self, vk: int, scan: int, flags: int, message: int) -> None:
        injected = bool(flags & LLKHF_INJECTED)
        if self._should_ignore(injected):
            return
        # Hotkeys are handled by RegisterHotKey; never record them as actions.
        if vk in self._exclude_vks:
            return
        is_down = message in (WM_KEYDOWN, WM_SYSKEYDOWN)
        is_up = message in (WM_KEYUP, WM_SYSKEYUP)
        if not (is_down or is_up):
            return
        if is_down:
            if vk in self._pressed_keys:
                return  # key auto-repeat
            self._pressed_keys.add(vk)
            step_type = StepType.KEY_DOWN
        else:
            if vk not in self._pressed_keys:
                # We may have begun recording while the key was held.
                return
            self._pressed_keys.discard(vk)
            step_type = StepType.KEY_UP
        extended = bool(flags & LLKHF_EXTENDED)
        step = self._make_step(step_type)
        step.vk = int(vk)
        step.scan = int(scan)
        step.extended = extended
        step.key_name = vk_name(vk, scan, extended)
        self._append(step)

    def _handle_mouse(self, message: int, data: MSLLHOOKSTRUCT) -> None:
        x, y = int(data.pt.x), int(data.pt.y)
        if self._should_ignore(bool(data.flags & LLMHF_INJECTED), point=(x, y)):
            return
        if message == WM_MOUSEMOVE:
            if not self._record_mouse_move:
                return
            now = time.perf_counter_ns()
            if now - self._last_move_ns < self._mouse_move_interval_ms * 1_000_000:
                return
            if self._last_move_pos is not None:
                dx, dy = x - self._last_move_pos[0], y - self._last_move_pos[1]
                if dx * dx + dy * dy < 9:
                    return
            self._last_move_ns = now
            self._last_move_pos = (x, y)
            step = self._make_step(StepType.MOVE)
            step.x, step.y = x, y
            self._append(step)
            return

        button = {
            WM_LBUTTONDOWN: "left",
            WM_RBUTTONDOWN: "right",
            WM_MBUTTONDOWN: "middle",
        }.get(message)
        if button:
            step = self._make_step(StepType.CLICK)
            step.x, step.y = x, y
            step.button = button
            step.target_mode = TargetMode.COORDINATE
            self._append(step)
            # Capture the pre-action neighborhood in the hook thread so menus
            # and transient popups are preserved; UIA and crops run later.
            snapshot = capture_click_snapshot(x, y) if self._capture_candidates else None
            self._enrich_queue.put((step, x, y, snapshot))
            return

        if message in (WM_MOUSEWHEEL, WM_MOUSEHWHEEL):
            delta = ctypes.c_short((int(data.mouseData) >> 16) & 0xFFFF).value
            step = self._make_step(StepType.WHEEL)
            step.x, step.y = x, y
            step.wheel_delta = int(delta)
            self._append(step)

    def _make_step(self, step_type: StepType) -> MacroStep:
        now = time.perf_counter_ns()
        elapsed = int((now - self._start_ns) / 1_000_000)
        with self._lock:
            if self._steps:
                delay = max(0, int((now - self._last_event_ns) / 1_000_000))
            else:
                # The gap between pressing F8 and the first action (switching
                # windows) should not become an accidental pause on playback.
                delay = 0
            self._last_event_ns = now
        return MacroStep(type=step_type, delay_ms=delay, timestamp_ms=elapsed)

    def _append(self, step: MacroStep) -> None:
        with self._lock:
            self._steps.append(step)
        callback = self.callbacks.on_step
        if callback:
            try:
                callback(step)
            except Exception:  # noqa: BLE001
                log.exception("on_step callback failed")

    # ------------------------------------------------------------------
    # UIA enrichment
    # ------------------------------------------------------------------

    def _enrich_loop(self) -> None:
        automation: UIAAutomation | None = None
        while True:
            item = self._enrich_queue.get()
            if item is None:
                break
            step, x, y, snapshot = item
            if automation is None:
                automation = UIAAutomation()
            infos = automation.candidates_at_point(x, y)
            primary = infos[0] if infos else automation.identify_at_point(x, y)
            if snapshot is None and primary is not None:
                snapshot = capture_click_snapshot(x, y)
            candidates = []
            if snapshot is not None:
                for info in infos:
                    candidate = candidate_from_info(snapshot, info)
                    if candidate is not None:
                        candidates.append(candidate)
            if primary is None:
                primary = UIElementInfo(rect=Rect(x, y, 1, 1))
            step.ui = primary
            step.candidates = candidates
            # No candidate is selected automatically: if the user does not
            # choose one, playback follows the original coordinates.
            step.selected_candidate_id = ""
            step.target_mode = TargetMode.COORDINATE
            callback = self.callbacks.on_step_updated
            if callback:
                try:
                    callback(step)
                except Exception:  # noqa: BLE001
                    log.exception("on_step_updated callback failed")

    def add_ocr_step(self, config: OCRStepConfig, trigger_ns: int | None = None) -> MacroStep | None:
        """Insert an OCR step at the time the OCR hotkey was pressed.

        Called from the GUI thread while recording.  The trigger timestamp
        (rather than completion time) keeps the step in the right order and
        gives playback a realistic delay.
        """
        with self._lock:
            if not self._recording:
                return None
            now = time.perf_counter_ns()
            trigger = trigger_ns if trigger_ns and trigger_ns >= self._last_event_ns else now
            delay = max(0, int((trigger - self._last_event_ns) / 1_000_000))
            step = MacroStep(
                type=StepType.OCR,
                delay_ms=delay,
                timestamp_ms=int((trigger - self._start_ns) / 1_000_000),
                ocr=config,
            )
            self._last_event_ns = trigger
            self._steps.append(step)
        callback = self.callbacks.on_step
        if callback:
            try:
                callback(step)
            except Exception:  # noqa: BLE001
                log.exception("on_step callback failed")
        return step

    def suspend_clock(self) -> None:
        """Pause timestamp accumulation for a KeyLens-owned interaction.

        Used while the user drags the OCR region selector: those seconds are
        tool UI time, not macro time.  Input events still being captured are
        ignored by the own-window filter.
        """
        with self._lock:
            if self._recording and self._suspended_at_ns == 0:
                self._suspended_at_ns = time.perf_counter_ns()

    def resume_clock(self) -> None:
        with self._lock:
            if self._suspended_at_ns == 0:
                return
            now = time.perf_counter_ns()
            delta = now - self._suspended_at_ns
            self._suspended_at_ns = 0
            if delta > 0:
                self._start_ns += delta
                self._last_event_ns += delta

    # ------------------------------------------------------------------
    # Callbacks
    # ------------------------------------------------------------------

    def _emit_status(self, text: str) -> None:
        callback = self.callbacks.on_status
        if callback:
            try:
                callback(text)
            except Exception:  # noqa: BLE001
                log.exception("on_status callback failed")

    def _emit_error(self, text: str) -> None:
        log.error(text)
        callback = self.callbacks.on_error
        if callback:
            try:
                callback(text)
            except Exception:  # noqa: BLE001
                log.exception("on_error callback failed")
