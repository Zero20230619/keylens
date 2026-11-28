"""System-wide hotkeys built on RegisterHotKey + a dedicated message loop."""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import logging
import threading
import time
from dataclasses import dataclass
from typing import Callable

log = logging.getLogger(__name__)

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012

user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
user32.RegisterHotKey.restype = wt.BOOL
user32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
user32.UnregisterHotKey.restype = wt.BOOL
user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
user32.GetMessageW.restype = wt.BOOL
user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short

VK_CONTROL = 0x11
VK_SHIFT = 0x10
VK_MENU = 0x12
VK_LWIN = 0x5B
VK_RWIN = 0x5C


def _is_down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def _modifiers_down() -> int:
    modifiers = 0
    if _is_down(VK_CONTROL):
        modifiers |= MOD_CONTROL
    if _is_down(VK_MENU):
        modifiers |= MOD_ALT
    if _is_down(VK_SHIFT):
        modifiers |= MOD_SHIFT
    if _is_down(VK_LWIN) or _is_down(VK_RWIN):
        modifiers |= MOD_WIN
    return modifiers


@dataclass(frozen=True)
class HotkeySpec:
    action: str
    combo: str
    modifiers: int
    vk: int

    @property
    def display(self) -> str:
        return self.combo


_MODIFIERS = {
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "alt": MOD_ALT,
    "shift": MOD_SHIFT,
    "win": MOD_WIN,
    "meta": MOD_WIN,
    "super": MOD_WIN,
}

_KEYS = {
    "backspace": 0x08,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "pause": 0x13,
    "capslock": 0x14,
    "esc": 0x1B,
    "escape": 0x1B,
    "space": 0x20,
    "pageup": 0x21,
    "pagedown": 0x22,
    "end": 0x23,
    "home": 0x24,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "insert": 0x2D,
    "delete": 0x2E,
    "del": 0x2E,
    "num0": 0x60,
    "num1": 0x61,
    "num2": 0x62,
    "num3": 0x63,
    "num4": 0x64,
    "num5": 0x65,
    "num6": 0x66,
    "num7": 0x67,
    "num8": 0x68,
    "num9": 0x69,
    "multiply": 0x6A,
    "add": 0x6B,
    "subtract": 0x6D,
    "decimal": 0x6E,
    "divide": 0x6F,
    ";": 0xBA,
    "=": 0xBB,
    ",": 0xBC,
    "-": 0xBD,
    ".": 0xBE,
    "/": 0xBF,
    "`": 0xC0,
    "[": 0xDB,
    "\\": 0xDC,
    "]": 0xDD,
    "'": 0xDE,
}


def parse_hotkey(combo: str) -> HotkeySpec:
    raw = "".join((combo or "").split())
    if not raw:
        raise ValueError("热键不能为空")
    parts = raw.split("+")
    if any(not part for part in parts):
        raise ValueError(f"热键格式无效：{combo}")
    modifiers = 0
    key_part: str | None = None
    for part in parts:
        lowered = part.lower()
        if lowered in _MODIFIERS:
            modifiers |= _MODIFIERS[lowered]
            continue
        if key_part is not None:
            raise ValueError(f"热键包含多个主键：{combo}")
        key_part = part
    if key_part is None:
        raise ValueError(f"热键缺少主键：{combo}")
    key = key_part.lower()
    if len(key) == 1 and key.isalnum():
        vk = ord(key.upper())
    elif key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        vk = 0x6F + int(key[1:])
    elif key in _KEYS:
        vk = _KEYS[key]
    else:
        raise ValueError(f"暂不支持该热键主键：{key_part}")
    # Human-friendly canonical display.
    names = []
    if modifiers & MOD_CONTROL:
        names.append("Ctrl")
    if modifiers & MOD_ALT:
        names.append("Alt")
    if modifiers & MOD_SHIFT:
        names.append("Shift")
    if modifiers & MOD_WIN:
        names.append("Win")
    display_key = key_part.upper() if len(key_part) == 1 and key_part.isalpha() else key_part
    names.append(display_key)
    return HotkeySpec(action="", combo="+".join(names), modifiers=modifiers | MOD_NOREPEAT, vk=vk)


class GlobalHotkeys:
    """Register all configured hotkeys and dispatch on a worker thread.

    RegisterHotKey does not require the application to be foreground and works
    across desktops of the same integrity level.  Callbacks are invoked from the
    hotkey thread; Qt callers must marshal them onto the GUI thread.
    """

    def __init__(self, callback: Callable[[str], None]) -> None:
        self._callback = callback
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._ready = threading.Event()
        self._specs: list[HotkeySpec] = []
        self._errors: list[str] = []
        self._warnings: list[str] = []
        self._fallback_specs: list[HotkeySpec] = []
        self._poll_stop = threading.Event()
        self._poll_thread: threading.Thread | None = None
        self._running = False
        self.vks: set[int] = set()

    def start(self, combos: dict[str, str]) -> list[str]:
        self.stop()
        specs: list[HotkeySpec] = []
        errors: list[str] = []
        seen: dict[tuple[int, int], str] = {}
        for action, combo in combos.items():
            try:
                spec = parse_hotkey(combo)
            except ValueError as exc:
                errors.append(str(exc))
                continue
            key = (spec.modifiers & ~MOD_NOREPEAT, spec.vk)
            if key in seen:
                errors.append(f"热键冲突：{combo} 同时用于 {seen[key]} 和 {action}")
                continue
            seen[key] = action
            specs.append(HotkeySpec(action=action, combo=spec.combo, modifiers=spec.modifiers, vk=spec.vk))
        self._specs = specs
        self._errors = errors
        self._warnings = []
        self._fallback_specs = []
        self.vks = {spec.vk for spec in specs}
        if not specs:
            return errors
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, name="KeyLens-Hotkeys", daemon=True)
        self._thread.start()
        if not self._ready.wait(2.0):
            errors.append("全局热键线程启动超时")
            return errors
        return self._errors

    def stop(self) -> None:
        self._poll_stop.set()
        poll_thread = self._poll_thread
        if poll_thread and poll_thread.is_alive():
            poll_thread.join(timeout=1.0)
        self._poll_thread = None
        thread = self._thread
        if thread and thread.is_alive():
            if self._thread_id:
                user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            thread.join(timeout=1.5)
        self._thread = None
        self._running = False

    @property
    def running(self) -> bool:
        return self._running

    @property
    def errors(self) -> list[str]:
        return list(self._errors)

    @property
    def warnings(self) -> list[str]:
        return list(self._warnings)

    def _run(self) -> None:
        self._thread_id = int(kernel32.GetCurrentThreadId())
        registered: list[int] = []
        try:
            for index, spec in enumerate(self._specs, start=1):
                if user32.RegisterHotKey(None, index, spec.modifiers, spec.vk):
                    registered.append(index)
                else:
                    code = ctypes.get_last_error()
                    self._fallback_specs.append(spec)
                    self._warnings.append(
                        f"{spec.combo} 被其他程序占用（WinError {code}），已启用轮询兜底"
                    )
            if self._fallback_specs:
                self._poll_stop.clear()
                self._poll_thread = threading.Thread(
                    target=self._poll_loop,
                    name="KeyLens-HotkeyFallback",
                    daemon=True,
                )
                self._poll_thread.start()
            self._running = bool(registered or self._fallback_specs)
            self._ready.set()
            msg = wt.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    index = int(msg.wParam)
                    if 1 <= index <= len(self._specs):
                        action = self._specs[index - 1].action
                        try:
                            self._callback(action)
                        except Exception:  # noqa: BLE001
                            log.exception("hotkey callback failed")
        finally:
            for index in registered:
                user32.UnregisterHotKey(None, index)
            self._running = False
            self._ready.set()

    def _poll_loop(self) -> None:
        """Fallback for combinations already owned by another application.

        GetAsyncKeyState still observes the physical key, so an emergency stop
        remains available even when Chromium or another app owns F12.  Polling
        only triggers on an up->down transition and never repeats while held.
        """
        specs = list(self._fallback_specs)
        was_down = {spec.combo: False for spec in specs}
        while not self._poll_stop.is_set():
            current_modifiers = _modifiers_down()
            for spec in specs:
                required = spec.modifiers & ~MOD_NOREPEAT
                key_down = _is_down(spec.vk)
                combo_down = key_down and current_modifiers == required
                if combo_down and not was_down[spec.combo]:
                    try:
                        self._callback(spec.action)
                    except Exception:  # noqa: BLE001
                        log.exception("fallback hotkey callback failed")
                was_down[spec.combo] = combo_down
            time.sleep(0.008)
