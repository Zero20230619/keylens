"""Windows UI Automation integration.

UIA is accessed directly through the UIAutomationCore COM type library using
comtypes.  This keeps the dependency surface small and gives us the native
``IUIAutomation::ElementFromPoint`` call (the same primitive behind
``AutomationElement.FromPoint``).  The module degrades gracefully: when UIA is
unavailable or the target is a custom/game surface, callers receive ``None``
and the click stays a plain coordinate click.

Threading: COM is initialised lazily for each thread.  Call from a worker
thread (recording enrichment / playback) rather than from a low-level hook
callback.
"""
from __future__ import annotations

import ctypes
import logging
import math
import threading
from dataclasses import dataclass
from typing import Any

from .models import Rect, UIElementInfo
from .win32 import get_window_title, virtual_screen_rect

log = logging.getLogger(__name__)

_ControlNames = {
    50000: "Button",
    50001: "Calendar",
    50002: "CheckBox",
    50003: "ComboBox",
    50004: "Edit",
    50005: "Hyperlink",
    50006: "Image",
    50007: "ListItem",
    50008: "List",
    50009: "Menu",
    50010: "MenuBar",
    50011: "MenuItem",
    50012: "ProgressBar",
    50013: "RadioButton",
    50014: "ScrollBar",
    50015: "Slider",
    50016: "Spinner",
    50017: "StatusBar",
    50018: "Tab",
    50019: "TabItem",
    50020: "Text",
    50021: "ToolBar",
    50022: "ToolTip",
    50023: "Tree",
    50024: "TreeItem",
    50025: "Custom",
    50026: "Group",
    50027: "Thumb",
    50028: "DataGrid",
    50029: "DataItem",
    50030: "Document",
    50031: "SplitButton",
    50032: "Window",
    50033: "Pane",
    50034: "Header",
    50035: "HeaderItem",
    50036: "Table",
    50037: "TitleBar",
    50038: "Separator",
    50039: "SemanticZoom",
    50040: "AppBar",
    50041: "Unknown",
}

_ACTIONABLE_TYPES = {
    50000,  # Button
    50002,  # CheckBox
    50003,  # ComboBox
    50004,  # Edit
    50005,  # Hyperlink
    50007,  # ListItem
    50011,  # MenuItem
    50013,  # RadioButton
    50015,  # Slider
    50019,  # TabItem
    50024,  # TreeItem
    50029,  # DataItem
    50031,  # SplitButton
    50035,  # HeaderItem
}

# Containers are legal UIA matches but clicking their centre is usually not
# what the user meant.  They are still shown in the UI, but default to a
# coordinate click.
_CONTAINER_TYPES = {50006, 50008, 50009, 50010, 50016, 50018, 50020, 50023, 50025, 50026, 50028, 50030, 50032, 50033, 50036}

_TREE_SCOPE_DESCENDANTS = 0x4
_TREE_SCOPE_CHILDREN = 0x2


class UIAError(RuntimeError):
    pass


class _ThreadCom:
    def __init__(self) -> None:
        self.initialized = False

    def __enter__(self):
        if not self.initialized:
            import comtypes

            try:
                comtypes.CoInitialize()
            except (OSError, ctypes.COMError):
                pass
            self.initialized = True
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        # Deliberately do not uninitialise on every call: comtypes may hold
        # module-level state, and worker threads are reused.  The OS cleans up
        # COM at thread exit.
        return None


_thread_state = threading.local()


def _ensure_com() -> None:
    state = getattr(_thread_state, "com", None)
    if state is None:
        state = _ThreadCom()
        _thread_state.com = state
    state.__enter__()


def _load_uia():
    _ensure_com()
    import comtypes.client

    comtypes.client.GetModule("UIAutomationCore.dll")
    import comtypes.gen.UIAutomationClient as UIA

    return UIA


class Automation:
    """Thin wrapper around a per-thread IUIAutomation instance."""

    def __init__(self) -> None:
        self._uia = _load_uia()
        import comtypes.client

        self._auto = comtypes.client.CreateObject(self._uia.CUIAutomation, interface=self._uia.IUIAutomation)
        self._root = self._auto.GetRootElement()
        self._walker = self._auto.ControlViewWalker

    @property
    def raw(self):
        return self._auto

    @staticmethod
    def control_type_name(control_type: int) -> str:
        return _ControlNames.get(int(control_type), f"ControlType_{control_type}")

    def element_from_point(self, x: int, y: int):
        point = self._uia.tagPOINT(int(x), int(y))
        return self._auto.ElementFromPoint(point)

    @staticmethod
    def _get(element, attribute: str, default: Any = None) -> Any:
        try:
            value = getattr(element, attribute)
        except (ValueError, AttributeError, OSError, ctypes.COMError):
            return default
        return default if value is None else value

    def describe(self, element) -> UIElementInfo:
        control_type = int(self._get(element, "CurrentControlType", 50041))
        rect = self._get(element, "CurrentBoundingRectangle")
        width = height = 0
        rx = ry = 0
        if rect is not None:
            try:
                rx, ry = int(rect.left), int(rect.top)
                width, height = int(rect.right - rect.left), int(rect.bottom - rect.top)
            except (AttributeError, TypeError, ValueError):
                pass
        return UIElementInfo(
            name=str(self._get(element, "CurrentName", "") or ""),
            control_type=self.control_type_name(control_type),
            control_type_id=control_type,
            automation_id=str(self._get(element, "CurrentAutomationId", "") or ""),
            class_name=str(self._get(element, "CurrentClassName", "") or ""),
            rect=Rect(rx, ry, max(0, width), max(0, height)),
            framework_id=str(self._get(element, "CurrentFrameworkId", "") or ""),
            help_text=str(self._get(element, "CurrentHelpText", "") or ""),
            is_enabled=bool(self._get(element, "CurrentIsEnabled", True)),
            is_offscreen=bool(self._get(element, "CurrentIsOffscreen", False)),
        )

    def ancestry(self, element, limit: int = 10) -> list[Any]:
        chain: list[Any] = []
        current = element
        for _ in range(limit):
            if current is None:
                break
            chain.append(current)
            parent = None
            try:
                parent = self._walker.GetParentElement(current)
            except (ValueError, OSError, AttributeError, ctypes.COMError):
                parent = None
            if parent is None:
                break
            current = parent
        return chain

    def window_title_for(self, chain: list[Any], fallback_hwnd: int = 0) -> str:
        for element in chain:
            control_type = int(self._get(element, "CurrentControlType", 0))
            name = str(self._get(element, "CurrentName", "") or "").strip()
            if control_type == 50032:
                if name:
                    return name
                try:
                    hwnd = int(self._get(element, "CurrentNativeWindowHandle", 0) or 0)
                except (TypeError, ValueError):
                    hwnd = 0
                if hwnd:
                    title = get_window_title(hwnd)
                    if title:
                        return title
        if fallback_hwnd:
            title = get_window_title(fallback_hwnd)
            if title:
                return title
        for element in chain:
            name = str(self._get(element, "CurrentName", "") or "").strip()
            if name:
                return name
        return ""


@dataclass
class ElementMatch:
    element: Any
    info: UIElementInfo
    score: float = 0.0


class UIAAutomation:
    """High-level UI element identification and re-finding."""

    def __init__(self, automation: Automation | None = None) -> None:
        self._automation = automation
        self._failure_reason = ""
        self._lock = threading.RLock()

    @property
    def automation(self) -> Automation | None:
        if self._automation is None:
            try:
                self._automation = Automation()
            except Exception as exc:  # noqa: BLE001 - COM setup is environment dependent
                self._failure_reason = f"UI Automation 初始化失败：{exc}"
                log.warning(self._failure_reason)
                return None
        return self._automation

    @property
    def failure_reason(self) -> str:
        return self._failure_reason

    def identify_at_point(self, x: int, y: int, *, _retry: bool = True) -> UIElementInfo | None:
        """Snapshot the most meaningful actionable UIA element at a point.

        FromPoint returns the deepest element.  For a label inside a button the
        deepest element is a Text node; walking up gives the button the user
        actually clicked.  We prefer the nearest actionable ancestor, while
        keeping a Text/Image node if no ancestor identifies itself.
        """
        with self._lock:
            automation = self.automation
            if automation is None:
                return None
            try:
                element = automation.element_from_point(x, y)
                if element is None:
                    return None
                chain = automation.ancestry(element, limit=10)
                chosen = self._choose_element(automation, chain)
                info = automation.describe(chosen)
                info.window_title = automation.window_title_for(chain)
                info.ancestry = [
                    f"{automation.control_type_name(int(automation._get(item, 'CurrentControlType', 0)))}"
                    f"[{str(automation._get(item, 'CurrentName', '') or '')[:40]}]"
                    for item in chain[:8]
                ]
                if not info.identified:
                    # Still useful for the UI (shows what was found), but the
                    # caller must keep coordinate mode.
                    log.info("UIA point (%s,%s) has no name/id: %s", x, y, info.ancestry)
                return info
            except Exception as exc:  # noqa: BLE001
                self._failure_reason = f"UI Automation 识别失败：{exc}"
                log.warning(self._failure_reason)
                if _retry:
                    self._automation = None
                    return self.identify_at_point(x, y, _retry=False)
                return None

    def _choose_element(self, automation: Automation, chain: list[Any]):
        if not chain:
            return None
        initial = chain[0]
        initial_info = automation.describe(initial)
        if initial_info.control_type_id in _ACTIONABLE_TYPES and initial_info.identified:
            return initial
        # Text inside a button/list item/menu item: climb to the actionable
        # ancestor.  Prefer the closest one with a name or AutomationId.
        for candidate in chain[1:]:
            info = automation.describe(candidate)
            if info.control_type_id in _ACTIONABLE_TYPES and info.identified:
                return candidate
        # A pane/window with a name is still a valid (if coarse) target, but
        # only if the initial element is not itself informative.
        if initial_info.identified:
            return initial
        for candidate in chain[1:]:
            info = automation.describe(candidate)
            if info.control_type_id in (50025, 50026, 50032, 50033) and info.identified:
                return candidate
        return initial

    def candidates_at_point(self, x: int, y: int, limit: int = 8, *, _retry: bool = True) -> list[UIElementInfo]:
        """Return the clicked element plus nearby actionable controls.

        UIA is a tree, not a spatial index: the most useful "surrounding icons"
        are usually siblings under the same toolbar/pane.  We inspect a few
        ancestor levels and keep small, on-screen actionable elements within
        roughly 400 px of the click.
        """
        with self._lock:
            automation = self.automation
            if automation is None:
                return []
            try:
                element = automation.element_from_point(x, y)
                if element is None:
                    return []
                chain = automation.ancestry(element, limit=10)
                primary = self._choose_element(automation, chain)
                primary_info = automation.describe(primary)
                primary_info.window_title = automation.window_title_for(chain)
                candidates: list[UIElementInfo] = []
                seen: set[tuple] = set()

                def add(info: UIElementInfo, primary_flag: bool = False) -> None:
                    if not _candidate_worth_showing(info, x, y, primary_flag):
                        return
                    key = (
                        info.control_type_id,
                        info.automation_id or info.name,
                        round(info.rect.x / 4),
                        round(info.rect.y / 4),
                        round(info.rect.width / 4),
                        round(info.rect.height / 4),
                    )
                    if key in seen:
                        return
                    seen.add(key)
                    candidates.append(info)

                add(primary_info, primary_flag=True)
                # Siblings under toolbar / pane / list / window ancestors.
                for parent in chain[1:5]:
                    try:
                        children = parent.FindAll(_TREE_SCOPE_CHILDREN, automation.raw.CreateTrueCondition())
                    except Exception:  # noqa: BLE001
                        continue
                    count = int(children.Length)
                    for index in range(min(count, 40)):
                        try:
                            child = children.GetElement(index)
                            info = automation.describe(child)
                        except Exception:  # noqa: BLE001
                            continue
                        add(info)
                    if len(candidates) >= limit + 2:
                        break
                candidates.sort(
                    key=lambda info: (
                        0 if info is primary_info else 1,
                        _distance_to_rect(x, y, info.rect),
                        -_actionable_score(info),
                    )
                )
                return candidates[:limit]
            except Exception as exc:  # noqa: BLE001
                self._failure_reason = f"UI Automation 候选识别失败：{exc}"
                log.warning(self._failure_reason)
                if _retry:
                    self._automation = None
                    return self.candidates_at_point(x, y, limit, _retry=False)
                return []

    def find_element(
        self,
        info: UIElementInfo,
        *,
        saved_rect: Rect | None = None,
        window_title: str | None = None,
    ) -> ElementMatch | None:
        """Find a live element matching a saved UIA snapshot.

        Uses AutomationId first (most stable), then Name, always constrained by
        ControlType.  When several matches exist, the one closest to the saved
        bounding rectangle wins.
        """
        if not info.identified:
            return None
        with self._lock:
            automation = self.automation
            if automation is None:
                return None
            try:
                uia = automation._uia
                raw = automation.raw
                conditions = []
                if info.automation_id:
                    conditions.append(
                        raw.CreatePropertyCondition(uia.UIA_AutomationIdPropertyId, info.automation_id)
                    )
                elif info.name:
                    conditions.append(raw.CreatePropertyCondition(uia.UIA_NamePropertyId, info.name))
                if info.control_type_id:
                    conditions.append(
                        raw.CreatePropertyCondition(uia.UIA_ControlTypePropertyId, int(info.control_type_id))
                    )
                condition = _combine_conditions(raw, conditions)
                if condition is None:
                    return None

                candidates = []
                for scope in (self._window_scope(automation, window_title), None):
                    if scope is None:
                        root = automation._root
                    else:
                        root = scope
                    try:
                        found = root.FindAll(_TREE_SCOPE_DESCENDANTS, condition)
                    except Exception:  # noqa: BLE001
                        continue
                    count = int(found.Length)
                    for index in range(min(count, 200)):
                        candidates.append(found.GetElement(index))
                    if candidates:
                        break

                scored: list[ElementMatch] = []
                target_rect = saved_rect or info.rect
                screen_x, screen_y, screen_w, screen_h = virtual_screen_rect()
                for element in candidates:
                    candidate = automation.describe(element)
                    if candidate.is_offscreen:
                        # An off-screen element cannot be clicked.  Keeping it
                        # would make SendInput/SetCursorPos fail with a cryptic
                        # WinError 0, so treat it as a miss instead.
                        continue
                    cx, cy = candidate.rect.center
                    if not (screen_x <= cx < screen_x + screen_w and screen_y <= cy < screen_y + screen_h):
                        continue
                    if candidate.rect.is_empty:
                        distance_penalty = 500.0
                    else:
                        distance_penalty = 0.0
                    tx, ty = target_rect.center
                    score = distance_penalty + math.hypot(cx - tx, cy - ty) / 100.0
                    if info.automation_id and candidate.automation_id == info.automation_id:
                        score -= 5.0
                    scored.append(ElementMatch(element=element, info=candidate, score=score))
                if not scored:
                    # AutomationId may be regenerated; retry by name.
                    if info.automation_id and info.name:
                        fallback = UIElementInfo(
                            name=info.name,
                            control_type=info.control_type,
                            control_type_id=info.control_type_id,
                            class_name=info.class_name,
                            rect=info.rect,
                        )
                        return self.find_element(fallback, saved_rect=saved_rect, window_title=window_title)
                    return None
                scored.sort(key=lambda match: match.score)
                return scored[0]
            except Exception as exc:  # noqa: BLE001
                self._failure_reason = f"UI Automation 查找失败：{exc}"
                log.warning(self._failure_reason)
                return None

    def _window_scope(self, automation: Automation, window_title: str | None):
        if not window_title:
            return None
        try:
            raw = automation.raw
            uia = automation._uia
            conditions = [
                raw.CreatePropertyCondition(uia.UIA_NamePropertyId, window_title),
                raw.CreatePropertyCondition(uia.UIA_ControlTypePropertyId, 50032),
            ]
            condition = _combine_conditions(raw, conditions)
            if condition is None:
                return None
            return automation._root.FindFirst(_TREE_SCOPE_CHILDREN, condition)
        except Exception:  # noqa: BLE001
            return None

    def identify_at_point_or_error(self, x: int, y: int) -> tuple[UIElementInfo | None, str]:
        info = self.identify_at_point(x, y)
        return info, self._failure_reason


def _combine_conditions(raw, conditions: list[Any]):
    if not conditions:
        return None
    if len(conditions) == 1:
        return conditions[0]
    if len(conditions) == 2:
        try:
            return raw.CreateAndCondition(conditions[0], conditions[1])
        except Exception:  # noqa: BLE001
            return conditions[0]
    current = conditions[0]
    for condition in conditions[1:]:
        current = raw.CreateAndCondition(current, condition)
    return current


def click_rect_center(rect: Rect, offset_x: int = 0, offset_y: int = 0) -> tuple[int, int]:
    cx, cy = rect.center
    return int(cx + offset_x), int(cy + offset_y)


def _distance_to_rect(x: int, y: int, rect: Rect) -> float:
    if rect.is_empty:
        return 99999.0
    cx, cy = rect.center
    return math.hypot(cx - x, cy - y)


def _actionable_score(info: UIElementInfo) -> int:
    if info.control_type_id in _ACTIONABLE_TYPES:
        return 3
    if info.control_type_id == 50006:  # Image
        return 2
    if info.identified:
        return 1
    return 0


def _candidate_worth_showing(info: UIElementInfo, x: int, y: int, primary: bool) -> bool:
    rect = info.rect
    if rect.width < 4 or rect.height < 4:
        return False
    if rect.width > 900 or rect.height > 700:
        return False
    if rect.width * rect.height > 500_000:
        return False
    if info.is_offscreen:
        return False
    if _distance_to_rect(x, y, rect) > 950:
        return False
    if not primary and info.control_type_id not in _ACTIONABLE_TYPES and info.control_type_id != 50006:
        return False
    if info.control_type_id in _CONTAINER_TYPES:
        return False
    return True


def is_reliable_element_target(info: UIElementInfo | None) -> bool:
    """Whether a snapshot is safe to default to element-centre clicking.

    A browser page, document or full-window Pane can match UIA but has a centre
    far from the user's click.  For those we keep the original coordinate while
    still displaying the UIA information and allowing a manual override.
    """
    if info is None or not info.identified:
        return False
    if info.control_type_id in _CONTAINER_TYPES:
        return False
    if info.control_type_id not in _ACTIONABLE_TYPES:
        return False
    rect = info.rect
    if rect.width <= 0 or rect.height <= 0:
        return False
    if rect.width > 2400 or rect.height > 1600:
        return False
    return True
