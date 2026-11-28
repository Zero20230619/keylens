from __future__ import annotations

from keylens.models import Rect, UIElementInfo
from keylens.uia import is_reliable_element_target


def test_reliable_button() -> None:
    info = UIElementInfo(
        name="确定",
        control_type="Button",
        control_type_id=50000,
        automation_id="ok",
        rect=Rect(100, 100, 80, 30),
    )
    assert is_reliable_element_target(info)


def test_container_not_reliable() -> None:
    info = UIElementInfo(name="页面", control_type="Pane", control_type_id=50033, automation_id="pane")
    assert not is_reliable_element_target(info)


def test_text_not_reliable() -> None:
    info = UIElementInfo(name="标签", control_type="Text", control_type_id=50020, automation_id="")
    assert not is_reliable_element_target(info)


def test_huge_button_not_reliable() -> None:
    info = UIElementInfo(
        name="巨按钮",
        control_type="Button",
        control_type_id=50000,
        automation_id="big",
        rect=Rect(0, 0, 4000, 3000),
    )
    assert not is_reliable_element_target(info)
