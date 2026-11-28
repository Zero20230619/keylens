"""Small, dependency-free Win32 helpers used by recording, playback and OCR.

All coordinates in the engine are *physical* virtual-screen pixels.  The Qt UI
is allowed to use logical coordinates; conversion happens at the UI boundary.
The process must be per-monitor DPI aware before QApplication is created, which
is why ``enable_dpi_awareness`` is called from ``main.py``.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import time
from dataclasses import dataclass
from typing import Iterable

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

ULONG_PTR = ctypes.c_size_t

# ---------------------------------------------------------------------------
# DPI
# ---------------------------------------------------------------------------


def enable_dpi_awareness() -> None:
    """Enable per-monitor v2 DPI awareness (best effort, before Qt starts)."""
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 == -4
        fn = user32.SetProcessDpiAwarenessContext
        fn.argtypes = [ctypes.c_void_p]
        fn.restype = wt.BOOL
        if fn(ctypes.c_void_p(-4)):
            return
    except (AttributeError, OSError):
        pass
    try:
        shcore = ctypes.WinDLL("shcore")
        shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
    except (AttributeError, OSError):
        try:
            user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass


# ---------------------------------------------------------------------------
# Basic windows / cursor
# ---------------------------------------------------------------------------

user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
user32.GetCursorPos.restype = wt.BOOL
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.SetCursorPos.restype = wt.BOOL
user32.GetForegroundWindow.restype = wt.HWND
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.SetForegroundWindow.restype = wt.BOOL
user32.GetWindowTextLengthW.argtypes = [wt.HWND]
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.WindowFromPoint.argtypes = [wt.POINT]
user32.WindowFromPoint.restype = wt.HWND
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.IsWindowVisible.restype = wt.BOOL
user32.GetAncestor.argtypes = [wt.HWND, ctypes.c_uint]
user32.GetAncestor.restype = wt.HWND
user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
user32.GetWindowRect.restype = wt.BOOL
user32.MonitorFromPoint.argtypes = [wt.POINT, wt.DWORD]
user32.MonitorFromPoint.restype = wt.HMONITOR
GA_ROOT = 2


def window_at_point(x: int, y: int) -> int:
    point = wt.POINT(int(x), int(y))
    hwnd = int(user32.WindowFromPoint(point) or 0)
    if not hwnd:
        return 0
    root = int(user32.GetAncestor(hwnd, GA_ROOT) or hwnd)
    return root


def is_own_window_at_point(x: int, y: int) -> bool:
    hwnd = window_at_point(x, y)
    return bool(hwnd) and get_window_pid(hwnd) == os.getpid()



def get_cursor_pos() -> tuple[int, int]:
    point = wt.POINT()
    if not user32.GetCursorPos(ctypes.byref(point)):
        raise ctypes.WinError(ctypes.get_last_error())
    return int(point.x), int(point.y)


def set_cursor_pos(x: int, y: int) -> None:
    left, top, width, height = virtual_screen_rect()
    if not (left <= int(x) < left + width and top <= int(y) < top + height):
        raise ValueError(
            f"坐标 ({x},{y}) 不在虚拟屏幕范围内 "
            f"({left},{top}) {width}×{height}；请重新框选/录制目标"
        )
    if not user32.SetCursorPos(int(x), int(y)):
        error = ctypes.get_last_error()
        raise OSError(f"SetCursorPos({x},{y}) 失败（WinError {error}）")


def get_foreground_hwnd() -> int:
    return int(user32.GetForegroundWindow() or 0)


def set_foreground_window(hwnd: int) -> None:
    if hwnd:
        try:
            user32.SetForegroundWindow(hwnd)
        except Exception:  # noqa: BLE001
            pass


def get_window_title(hwnd: int) -> str:
    if not hwnd:
        return ""
    length = int(user32.GetWindowTextLengthW(hwnd))
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value


def get_window_pid(hwnd: int) -> int:
    if not hwnd:
        return 0
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def get_foreground_process_id() -> int:
    return get_window_pid(get_foreground_hwnd())


def get_window_rect(hwnd: int) -> tuple[int, int, int, int]:
    rect = wt.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        raise ctypes.WinError(ctypes.get_last_error())
    return int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)


def current_process_id() -> int:
    return os.getpid()


# ---------------------------------------------------------------------------
# Monitors
# ---------------------------------------------------------------------------

MONITORINFOF_PRIMARY = 0x00000001
MONITOR_DEFAULTTONEAREST = 2


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("rcMonitor", wt.RECT),
        ("rcWork", wt.RECT),
        ("dwFlags", wt.DWORD),
        ("szDevice", ctypes.c_wchar * 32),
    ]


MONITORENUMPROC = ctypes.WINFUNCTYPE(
    wt.BOOL, wt.HMONITOR, wt.HDC, ctypes.POINTER(wt.RECT), wt.LPARAM
)


@dataclass(frozen=True)
class MonitorInfo:
    index: int
    device: str
    x: int
    y: int
    width: int
    height: int
    work_x: int
    work_y: int
    work_width: int
    work_height: int
    primary: bool = False

    @property
    def rect(self) -> tuple[int, int, int, int]:
        return self.x, self.y, self.x + self.width, self.y + self.height


def enumerate_monitors() -> list[MonitorInfo]:
    monitors: list[MonitorInfo] = []

    @MONITORENUMPROC
    def callback(hmonitor, _hdc, _rect, _data):  # noqa: ANN001
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if user32.GetMonitorInfoW(hmonitor, ctypes.byref(info)):
            monitors.append(
                MonitorInfo(
                    index=len(monitors),
                    device=info.szDevice,
                    x=int(info.rcMonitor.left),
                    y=int(info.rcMonitor.top),
                    width=int(info.rcMonitor.right - info.rcMonitor.left),
                    height=int(info.rcMonitor.bottom - info.rcMonitor.top),
                    work_x=int(info.rcWork.left),
                    work_y=int(info.rcWork.top),
                    work_width=int(info.rcWork.right - info.rcWork.left),
                    work_height=int(info.rcWork.bottom - info.rcWork.top),
                    primary=bool(info.dwFlags & MONITORINFOF_PRIMARY),
                )
            )
        return True

    user32.EnumDisplayMonitors(None, None, callback, 0)
    return monitors


def virtual_screen_rect() -> tuple[int, int, int, int]:
    """Return (left, top, width, height) of the physical virtual desktop."""
    left = int(user32.GetSystemMetrics(76))  # SM_XVIRTUALSCREEN
    top = int(user32.GetSystemMetrics(77))  # SM_YVIRTUALSCREEN
    width = int(user32.GetSystemMetrics(78))  # SM_CXVIRTUALSCREEN
    height = int(user32.GetSystemMetrics(79))  # SM_CYVIRTUALSCREEN
    if width <= 0 or height <= 0:
        width = int(user32.GetSystemMetrics(0))
        height = int(user32.GetSystemMetrics(1))
        left = top = 0
    return left, top, width, height


def monitor_from_point(x: int, y: int) -> MonitorInfo:
    point = wt.POINT(int(x), int(y))
    handle = user32.MonitorFromPoint(point, MONITOR_DEFAULTTONEAREST)
    info = MONITORINFOEXW()
    info.cbSize = ctypes.sizeof(MONITORINFOEXW)
    user32.GetMonitorInfoW(handle, ctypes.byref(info))
    for monitor in enumerate_monitors():
        if monitor.device == info.szDevice:
            return monitor
    return MonitorInfo(
        index=0,
        device=info.szDevice,
        x=int(info.rcMonitor.left),
        y=int(info.rcMonitor.top),
        width=int(info.rcMonitor.right - info.rcMonitor.left),
        height=int(info.rcMonitor.bottom - info.rcMonitor.top),
        work_x=int(info.rcWork.left),
        work_y=int(info.rcWork.top),
        work_width=int(info.rcWork.right - info.rcWork.left),
        work_height=int(info.rcWork.bottom - info.rcWork.top),
    )


# ---------------------------------------------------------------------------
# SendInput
# ---------------------------------------------------------------------------

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008
KEYEVENTF_UNICODE = 0x0004

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000

MOUSEEVENTF_MAP = {
    "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
    "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
    "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
}


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wt.LONG),
        ("dy", wt.LONG),
        ("mouseData", wt.DWORD),
        ("dwFlags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wt.WORD),
        ("wScan", wt.WORD),
        ("dwFlags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wt.UINT
user32.mouse_event.argtypes = [wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD, ULONG_PTR]
user32.mouse_event.restype = None
user32.keybd_event.argtypes = [wt.BYTE, wt.BYTE, wt.DWORD, ULONG_PTR]
user32.keybd_event.restype = None


def _send_inputs(inputs: Iterable[INPUT]) -> None:
    items = list(inputs)
    if not items:
        return
    offset = 0
    last_error = 0
    for _attempt in range(3):
        while offset < len(items):
            remaining = items[offset:]
            array = (INPUT * len(remaining))(*remaining)
            ctypes.set_last_error(0)
            sent = int(user32.SendInput(len(remaining), array, ctypes.sizeof(INPUT)))
            if sent <= 0:
                last_error = ctypes.get_last_error()
                break
            offset += sent
        if offset >= len(items):
            return
        time.sleep(0.008)
    # Some hook-heavy applications make SendInput return 0 while legacy input
    # still works.  Never turn that into a cryptic "WinError 0" step failure.
    for item in items[offset:]:
        if item.type == INPUT_MOUSE:
            user32.mouse_event(
                item.mi.dwFlags,
                item.mi.dx,
                item.mi.dy,
                item.mi.mouseData,
                item.mi.dwExtraInfo,
            )
        else:
            user32.keybd_event(
                item.ki.wVk,
                item.ki.wScan,
                item.ki.dwFlags,
                item.ki.dwExtraInfo,
            )
    if offset == 0 and last_error not in (0, 5):
        raise OSError(f"SendInput/备用输入均失败（WinError {last_error}）")


def _mouse_input(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> INPUT:
    item = INPUT()
    item.type = INPUT_MOUSE
    item.mi = MOUSEINPUT(
        dx,
        dy,
        ctypes.c_uint32(data).value,
        flags,
        0,
        0,
    )
    return item


def _key_input(vk: int, scan: int, flags: int = 0) -> INPUT:
    item = INPUT()
    item.type = INPUT_KEYBOARD
    item.ki = KEYBDINPUT(vk & 0xFFFF, scan & 0xFFFF, flags, 0, 0)
    return item


def key_down(vk: int, scan: int = 0, extended: bool = False) -> None:
    flags = KEYEVENTF_EXTENDEDKEY if extended else 0
    _send_inputs([_key_input(vk, scan, flags)])


def key_up(vk: int, scan: int = 0, extended: bool = False) -> None:
    flags = KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if extended else 0)
    _send_inputs([_key_input(vk, scan, flags)])


def mouse_button_down(button: str = "left") -> None:
    down, _ = MOUSEEVENTF_MAP.get(button, MOUSEEVENTF_MAP["left"])
    _send_inputs([_mouse_input(down)])


def mouse_button_up(button: str = "left") -> None:
    _, up = MOUSEEVENTF_MAP.get(button, MOUSEEVENTF_MAP["left"])
    _send_inputs([_mouse_input(up)])


def click_at(x: int, y: int, button: str = "left") -> None:
    set_cursor_pos(x, y)
    down, up = MOUSEEVENTF_MAP.get(button, MOUSEEVENTF_MAP["left"])
    _send_inputs([_mouse_input(down), _mouse_input(up)])


def wheel_at(x: int, y: int, delta: int) -> None:
    set_cursor_pos(x, y)
    _send_inputs([_mouse_input(MOUSEEVENTF_WHEEL, data=int(delta))])


def move_to(x: int, y: int) -> None:
    set_cursor_pos(x, y)


def send_unicode_text(text: str) -> None:
    """Type literal Unicode text. Useful for testing and future text steps."""
    for char in text:
        code = ord(char)
        if code > 0xFFFF:
            # Surrogate pair.
            code -= 0x10000
            high = 0xD800 + (code >> 10)
            low = 0xDC00 + (code & 0x3FF)
            _send_inputs(
                [
                    _key_input(0, high, KEYEVENTF_UNICODE),
                    _key_input(0, high, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP),
                    _key_input(0, low, KEYEVENTF_UNICODE),
                    _key_input(0, low, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP),
                ]
            )
        else:
            _send_inputs(
                [
                    _key_input(0, code, KEYEVENTF_UNICODE),
                    _key_input(0, code, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP),
                ]
            )


# ---------------------------------------------------------------------------
# Key names
# ---------------------------------------------------------------------------

user32.MapVirtualKeyW.argtypes = [ctypes.c_uint, ctypes.c_uint]
user32.MapVirtualKeyW.restype = ctypes.c_uint
user32.GetKeyNameTextW.argtypes = [ctypes.c_long, wt.LPWSTR, ctypes.c_int]
user32.GetKeyNameTextW.restype = ctypes.c_int

_FALLBACK_VK_NAMES = {
    0x08: "Backspace",
    0x09: "Tab",
    0x0D: "Enter",
    0x10: "Shift",
    0x11: "Ctrl",
    0x12: "Alt",
    0x13: "Pause",
    0x14: "CapsLock",
    0x1B: "Esc",
    0x20: "Space",
    0x21: "PageUp",
    0x22: "PageDown",
    0x23: "End",
    0x24: "Home",
    0x25: "Left",
    0x26: "Up",
    0x27: "Right",
    0x28: "Down",
    0x2D: "Insert",
    0x2E: "Delete",
    0x5B: "Win",
    0x5C: "Win",
    0x5D: "Menu",
    0x90: "NumLock",
    0x91: "ScrollLock",
    0xA0: "Shift",
    0xA1: "Shift",
    0xA2: "Ctrl",
    0xA3: "Ctrl",
    0xA4: "Alt",
    0xA5: "Alt",
    0xBA: ";",
    0xBB: "=",
    0xBC: ",",
    0xBD: "-",
    0xBE: ".",
    0xBF: "/",
    0xC0: "`",
    0xDB: "[",
    0xDC: "\\",
    0xDD: "]",
    0xDE: "'",
}


def vk_name(vk: int, scan: int = 0, extended: bool = False) -> str:
    if 0x70 <= vk <= 0x87:  # F1..F24
        return f"F{vk - 0x6F}"
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
        return chr(vk)
    if 0x60 <= vk <= 0x69:
        return f"Num{vk - 0x60}"
    if scan:
        buffer = ctypes.create_unicode_buffer(64)
        lparam = (scan << 16) | (0x01000000 if extended else 0)
        if user32.GetKeyNameTextW(lparam, buffer, 64):
            name = buffer.value.strip()
            if name:
                return name
    return _FALLBACK_VK_NAMES.get(vk, f"VK_{vk:02X}")


# ---------------------------------------------------------------------------
# Clipboard text (CF_UNICODETEXT)
# ---------------------------------------------------------------------------

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

user32.OpenClipboard.argtypes = [wt.HWND]
user32.OpenClipboard.restype = wt.BOOL
user32.EmptyClipboard.restype = wt.BOOL
user32.CloseClipboard.restype = wt.BOOL
user32.SetClipboardData.argtypes = [wt.UINT, wt.HANDLE]
user32.SetClipboardData.restype = wt.HANDLE
user32.GetClipboardData.argtypes = [wt.UINT]
user32.GetClipboardData.restype = wt.HANDLE
user32.IsClipboardFormatAvailable.argtypes = [wt.UINT]
user32.IsClipboardFormatAvailable.restype = wt.BOOL
kernel32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wt.HGLOBAL
kernel32.GlobalLock.argtypes = [wt.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wt.HGLOBAL]
kernel32.GlobalUnlock.restype = wt.BOOL
kernel32.GlobalFree.argtypes = [wt.HGLOBAL]
kernel32.GlobalFree.restype = wt.HGLOBAL


def set_clipboard_text(text: str) -> None:
    data = ctypes.create_unicode_buffer(text)
    size = ctypes.sizeof(data)
    opened = False
    for _ in range(8):
        if user32.OpenClipboard(None):
            opened = True
            break
        time.sleep(0.02)
    if not opened:
        raise OSError("剪贴板被其他程序占用，无法写入")
    try:
        if not user32.EmptyClipboard():
            raise ctypes.WinError(ctypes.get_last_error())
        handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
        if not handle:
            raise MemoryError("无法为剪贴板分配内存")
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            kernel32.GlobalFree(handle)
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            ctypes.memmove(pointer, ctypes.addressof(data), size)
        finally:
            kernel32.GlobalUnlock(handle)
        if not user32.SetClipboardData(CF_UNICODETEXT, handle):
            kernel32.GlobalFree(handle)
            raise ctypes.WinError(ctypes.get_last_error())
        # Ownership transferred; do not free.
    finally:
        user32.CloseClipboard()


def get_clipboard_text() -> str:
    opened = False
    for _ in range(8):
        if user32.OpenClipboard(None):
            opened = True
            break
        time.sleep(0.02)
    if not opened:
        raise OSError("剪贴板被其他程序占用，无法读取")
    try:
        if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
            return ""
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return ""
        try:
            return ctypes.wstring_at(pointer)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()
