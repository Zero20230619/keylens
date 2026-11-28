"""High-resolution, interruptible waiting for macro playback."""
from __future__ import annotations

import ctypes
import time
from contextlib import contextmanager

winmm = ctypes.WinDLL("winmm")


@contextmanager
def one_millisecond_timer():
    """Ask Windows for a 1 ms scheduler resolution during playback.

    Sleep() is still allowed to overshoot; the player adds a short spin phase
    for the final few milliseconds.  The resolution is restored on exit.
    """
    winmm.timeBeginPeriod(1)
    try:
        yield
    finally:
        winmm.timeEndPeriod(1)


def precise_sleep(seconds: float) -> None:
    """Sleep for a short interval, spinning for the final 1.5 ms."""
    if seconds <= 0:
        return
    deadline = time.perf_counter_ns() + int(seconds * 1_000_000_000)
    _spin_until(deadline, spin_ns=1_500_000)


def _spin_until(deadline_ns: int, spin_ns: int = 1_500_000) -> None:
    while True:
        now = time.perf_counter_ns()
        remaining = deadline_ns - now
        if remaining <= 0:
            return
        if remaining > spin_ns:
            time.sleep(min(remaining / 1_000_000_000 - 0.001, 0.02))
        else:
            # Yield the CPU but return as soon as possible.  This is only used
            # for the last ~1.5 ms of a step, so the busy cost is negligible.
            time.sleep(0)
