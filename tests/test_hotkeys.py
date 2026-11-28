from __future__ import annotations

import pytest

from keylens.hotkeys import MOD_CONTROL, MOD_NOREPEAT, MOD_SHIFT, parse_hotkey


def test_parse_defaults() -> None:
    spec = parse_hotkey("F12")
    assert spec.vk == 0x7B
    assert spec.modifiers & MOD_NOREPEAT
    assert spec.combo == "F12"


def test_parse_modifiers() -> None:
    spec = parse_hotkey("Ctrl+Shift+F9")
    assert spec.vk == 0x78
    assert spec.modifiers & MOD_CONTROL
    assert spec.modifiers & MOD_SHIFT
    assert spec.combo == "Ctrl+Shift+F9"


def test_parse_win_alias() -> None:
    spec = parse_hotkey("Meta+Q")
    assert spec.vk == ord("Q")
    assert spec.combo.startswith("Win+")


@pytest.mark.parametrize("bad", ["", "Ctrl", "FooBar", "Ctrl+A+B", "Ctrl+"])
def test_invalid(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_hotkey(bad)
