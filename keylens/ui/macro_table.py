"""Table model and delegates for the step fine-tuning grid."""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPixmap
from PySide6.QtWidgets import QComboBox, QSpinBox, QStyledItemDelegate, QWidget

from ..candidates import candidate_icon_bytes

from ..models import (
    OCRStepConfig,
    StepType,
    TargetMode,
    MacroStep,
)

COL_INDEX = 0
COL_ENABLED = 1
COL_TYPE = 2
COL_DELAY = 3
COL_X = 4
COL_Y = 5
COL_TARGET = 6
COL_DETAIL = 7
COL_UI = 8


class MacroTableModel(QAbstractTableModel):
    stepEdited = Signal(int)
    stepTypeChanged = Signal(int)
    structureChanged = Signal()

    HEADERS = ["#", "启用", "操作", "间隔 ms", "X", "Y", "定位", "详情", "UI 元素"]
    MOUSE_TYPES = {StepType.CLICK, StepType.WHEEL, StepType.MOVE}

    def __init__(self, steps: list[MacroStep] | None = None) -> None:
        super().__init__()
        self._steps = steps if steps is not None else []
        self._editable = True

    def set_steps(self, steps: list[MacroStep]) -> None:
        self.beginResetModel()
        self._steps = steps
        self.endResetModel()

    def set_editable(self, editable: bool) -> None:
        self._editable = editable

    @property
    def steps(self) -> list[MacroStep]:
        return self._steps

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._steps)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return len(self.HEADERS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return self.HEADERS[section]
        if role == Qt.ItemDataRole.TextAlignmentRole and orientation == Qt.Orientation.Horizontal:
            return int(Qt.AlignmentFlag.AlignCenter)
        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        base = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled
        if not self._editable:
            return base
        if index.column() == COL_ENABLED:
            return base | Qt.ItemFlag.ItemIsUserCheckable
        step = self._steps[index.row()]
        if index.column() in (COL_TYPE, COL_DELAY):
            return base | Qt.ItemFlag.ItemIsEditable
        if index.column() in (COL_X, COL_Y) and step.type in self.MOUSE_TYPES:
            return base | Qt.ItemFlag.ItemIsEditable
        if index.column() == COL_TARGET and (step.can_use_element or step.can_use_image):
            return base | Qt.ItemFlag.ItemIsEditable
        return base

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._steps)):
            return None
        step = self._steps[index.row()]
        column = index.column()

        if role == Qt.ItemDataRole.DisplayRole:
            if column == COL_INDEX:
                return str(index.row() + 1)
            if column == COL_ENABLED:
                return ""
            if column == COL_TYPE:
                return step.type.label
            if column == COL_DELAY:
                return str(step.delay_ms)
            if column == COL_X:
                return str(step.x) if step.x is not None else "—"
            if column == COL_Y:
                return str(step.y) if step.y is not None else "—"
            if column == COL_TARGET:
                if step.is_click:
                    if not step.can_use_element and not step.can_use_image:
                        return "坐标"
                    return step.effective_target_mode.label
                if step.type == StepType.OCR:
                    return "OCR"
                return "—"
            if column == COL_DETAIL:
                return step.detail_text
            if column == COL_UI:
                if step.type == StepType.OCR:
                    return "截图识别文字"
                if step.is_click:
                    candidate = step.selected_candidate
                    if candidate is not None:
                        return candidate.display_label
                    if step.candidates:
                        return f"可选 {len(step.candidates)} 个候选 · 未选择"
                    if step.ui:
                        return step.ui.display_name
                    return "未识别到 UI 元素"
                return "—"

        if role == Qt.ItemDataRole.CheckStateRole and column == COL_ENABLED:
            return Qt.CheckState.Checked if step.enabled else Qt.CheckState.Unchecked

        if role == Qt.ItemDataRole.TextAlignmentRole:
            if column in (COL_INDEX, COL_ENABLED, COL_DELAY, COL_X, COL_Y):
                return int(Qt.AlignmentFlag.AlignCenter)
            return int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)

        if role == Qt.ItemDataRole.ForegroundRole:
            if not step.enabled:
                return QColor("#5d7483")
            if column == COL_UI and step.is_click and not step.has_ui_target and not step.candidates:
                return QColor("#ffb84d")
            if column == COL_UI and step.has_ui_target:
                return QColor("#7fe3cc")
            if step.type == StepType.OCR:
                return QColor("#8fe8d2")
            if column == COL_TYPE and step.type in (StepType.KEY_DOWN, StepType.KEY_UP):
                return QColor("#9ecbff")
            if column == COL_DELAY:
                return QColor("#b9d6e3")
            if column == COL_TARGET and step.effective_target_mode == TargetMode.ELEMENT:
                return QColor("#4de3c1")

        if role == Qt.ItemDataRole.FontRole:
            if step.type == StepType.OCR:
                font = QFont()
                font.setBold(True)
                return font
            if column == COL_INDEX:
                font = QFont()
                font.setBold(True)
                return font

        if role == Qt.ItemDataRole.BackgroundRole:
            if step.type == StepType.OCR:
                return QColor("#0f2529")
            if not step.enabled:
                return QColor("#0d171d")

        if role == Qt.ItemDataRole.ToolTipRole:
            return self._tooltip(step, column)

        if role == Qt.ItemDataRole.DecorationRole and column == COL_UI and step.is_click:
            candidate = step.selected_candidate
            if candidate is not None:
                data = candidate_icon_bytes(candidate)
                if data:
                    pixmap = QPixmap()
                    if pixmap.loadFromData(data):
                        return QIcon(
                            pixmap.scaled(
                                58,
                                34,
                                Qt.AspectRatioMode.KeepAspectRatio,
                                Qt.TransformationMode.SmoothTransformation,
                            )
                        )

        return None

    def _tooltip(self, step: MacroStep, column: int) -> str:
        if column == COL_UI and step.ui:
            ui = step.ui
            return (
                f"名称：{ui.name or '（无）'}\n"
                f"类型：{ui.control_type} ({ui.control_type_id})\n"
                f"AutomationId：{ui.automation_id or '（无）'}\n"
                f"类名：{ui.class_name or '（无）'}\n"
                f"窗口：{ui.window_title or '（无）'}\n"
                f"矩形：({ui.rect.x}, {ui.rect.y}) {ui.rect.width}×{ui.rect.height}\n"
                f"框架：{ui.framework_id or '（无）'}"
            )
        if column == COL_TARGET and step.is_click:
            if not step.can_use_element and not step.can_use_image:
                return "尚未选择候选目标，只能按坐标点击。请在步骤下方选择候选图标或截图添加。"
            return (
                "坐标点击：使用录制/编辑的屏幕坐标。\n"
                "UI 元素：回放时重新查找元素，点击其矩形中心 + 偏移。\n"
                "截图目标：回放时用 OpenCV 在当前屏幕匹配截图。"
            )
        if column == COL_DELAY:
            return "与上一步之间的等待时间（毫秒）。首步也生效。"
        if column == COL_DETAIL:
            return step.note or step.detail_text
        return step.note or None

    def setData(self, index: QModelIndex, value: Any, role: int = Qt.ItemDataRole.EditRole) -> bool:  # noqa: N802
        if not index.isValid() or not (0 <= index.row() < len(self._steps)):
            return False
        if not self._editable:
            return False
        step = self._steps[index.row()]
        column = index.column()
        changed = False
        if role == Qt.ItemDataRole.CheckStateRole and column == COL_ENABLED:
            step.enabled = Qt.CheckState(value) == Qt.CheckState.Checked
            changed = True
        elif role == Qt.ItemDataRole.EditRole:
            if column == COL_DELAY:
                try:
                    step.delay_ms = max(0, int(value))
                    changed = True
                except (TypeError, ValueError):
                    return False
            elif column in (COL_X, COL_Y):
                try:
                    if column == COL_X:
                        step.x = int(value)
                    else:
                        step.y = int(value)
                    changed = True
                except (TypeError, ValueError):
                    return False
            elif column == COL_TYPE:
                changed = self._change_type(step, value)
            elif column == COL_TARGET:
                try:
                    step.target_mode = TargetMode(str(value))
                    changed = True
                except ValueError:
                    return False
        if changed:
            self.dataChanged.emit(
                self.index(index.row(), 0),
                self.index(index.row(), self.columnCount() - 1),
            )
            self.stepEdited.emit(index.row())
            if column == COL_TYPE:
                self.stepTypeChanged.emit(index.row())
        return changed

    def _change_type(self, step: MacroStep, value: Any) -> bool:
        try:
            step_type = value if isinstance(value, StepType) else StepType(str(value))
        except ValueError:
            return False
        if step_type == step.type:
            return False
        step.type = step_type
        if step_type in self.MOUSE_TYPES:
            if step.x is None:
                step.x = 0
            if step.y is None:
                step.y = 0
        if step_type == StepType.CLICK:
            step.button = step.button or "left"
            step.target_mode = TargetMode.ELEMENT if step.has_ui_target else TargetMode.COORDINATE
        if step_type == StepType.WHEEL:
            step.wheel_delta = step.wheel_delta or 120
        if step_type in (StepType.KEY_DOWN, StepType.KEY_UP):
            if step.vk is None:
                step.vk = 0x41
                step.scan = 30
                step.key_name = "A"
            step.target_mode = TargetMode.COORDINATE
        if step_type == StepType.OCR:
            step.ocr = step.ocr or OCRStepConfig()
            step.target_mode = TargetMode.COORDINATE
        return True

    # ------------------------------------------------------------------
    # Structural operations
    # ------------------------------------------------------------------

    def insert_step(self, row: int, step: MacroStep) -> None:
        row = max(0, min(row, len(self._steps)))
        self.beginInsertRows(QModelIndex(), row, row)
        self._steps.insert(row, step)
        self.endInsertRows()
        self.structureChanged.emit()

    def append_step(self, step: MacroStep) -> None:
        self.insert_step(len(self._steps), step)

    def remove_rows(self, rows: list[int]) -> None:
        for row in sorted(set(rows), reverse=True):
            if 0 <= row < len(self._steps):
                self.beginRemoveRows(QModelIndex(), row, row)
                self._steps.pop(row)
                self.endRemoveRows()
        self.structureChanged.emit()

    def move_row(self, row: int, delta: int) -> int:
        target = row + delta
        if not (0 <= row < len(self._steps) and 0 <= target < len(self._steps)):
            return row
        self.beginResetModel()
        self._steps[row], self._steps[target] = self._steps[target], self._steps[row]
        self.endResetModel()
        self.structureChanged.emit()
        return target

    def row_of(self, step: MacroStep) -> int:
        for index, item in enumerate(self._steps):
            if item is step or item.id == step.id:
                return index
        return -1

    def refresh_step(self, step: MacroStep) -> None:
        row = self.row_of(step)
        if row >= 0:
            self.dataChanged.emit(
                self.index(row, 0),
                self.index(row, self.columnCount() - 1),
            )


class SpinDelegate(QStyledItemDelegate):
    def __init__(self, minimum: int, maximum: int, suffix: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.minimum = minimum
        self.maximum = maximum
        self.suffix = suffix

    def createEditor(self, parent, option, index):  # noqa: ANN001
        editor = QSpinBox(parent)
        editor.setRange(self.minimum, self.maximum)
        if self.suffix:
            editor.setSuffix(self.suffix)
        editor.setFrame(False)
        editor.setAlignment(Qt.AlignmentFlag.AlignCenter)
        return editor

    def setEditorData(self, editor, index):  # noqa: ANN001
        try:
            value = int(index.data(Qt.ItemDataRole.DisplayRole))
        except (TypeError, ValueError):
            value = 0
        editor.setValue(max(self.minimum, min(self.maximum, value)))

    def setModelData(self, editor, model, index):  # noqa: ANN001
        editor.interpretText()
        model.setData(index, editor.value(), Qt.ItemDataRole.EditRole)


class TypeDelegate(QStyledItemDelegate):
    def createEditor(self, parent, option, index):  # noqa: ANN001
        editor = QComboBox(parent)
        for step_type in StepType:
            editor.addItem(step_type.label, step_type)
        return editor

    def setEditorData(self, editor, index):  # noqa: ANN001
        current = index.data(Qt.ItemDataRole.DisplayRole)
        for i in range(editor.count()):
            if editor.itemText(i) == current:
                editor.setCurrentIndex(i)
                return

    def setModelData(self, editor, model, index):  # noqa: ANN001
        model.setData(index, editor.currentData(), Qt.ItemDataRole.EditRole)


class TargetDelegate(QStyledItemDelegate):
    def createEditor(self, parent, option, index):  # noqa: ANN001
        editor = QComboBox(parent)
        step = index.model().steps[index.row()]
        editor.addItem(TargetMode.COORDINATE.label, TargetMode.COORDINATE.value)
        if step.can_use_element:
            editor.addItem(TargetMode.ELEMENT.label, TargetMode.ELEMENT.value)
        if step.can_use_image:
            editor.addItem(TargetMode.IMAGE.label, TargetMode.IMAGE.value)
        return editor

    def setEditorData(self, editor, index):  # noqa: ANN001
        step = index.model().steps[index.row()]
        value = step.effective_target_mode.value
        position = editor.findData(value)
        editor.setCurrentIndex(max(0, position))

    def setModelData(self, editor, model, index):  # noqa: ANN001
        model.setData(index, editor.currentData(), Qt.ItemDataRole.EditRole)
