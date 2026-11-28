from __future__ import annotations

import time

from keylens.models import OCRStepConfig
from keylens.recorder import Recorder


def test_ocr_step_delay_uses_trigger_and_clock_suspension() -> None:
    recorded = []
    recorder = Recorder()
    recorder.callbacks.on_step = recorded.append
    now = time.perf_counter_ns()
    recorder._recording = True
    recorder._start_ns = now - 1_000_000_000
    recorder._last_event_ns = now - 700_000_000
    trigger = now - 500_000_000
    recorder.suspend_clock()
    # Simulate time spent dragging a selection, then insert the step.
    time.sleep(0.05)
    step = recorder.add_ocr_step(OCRStepConfig(), trigger)
    assert step is not None
    assert step.delay_ms == 200
    assert recorded and recorded[0] is step
    old_last = recorder._last_event_ns
    recorder.resume_clock()
    assert recorder._last_event_ns > old_last
    recorder._recording = False


def test_add_ocr_step_requires_recording() -> None:
    recorder = Recorder()
    assert recorder.add_ocr_step(OCRStepConfig()) is None
