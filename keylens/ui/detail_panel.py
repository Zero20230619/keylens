"""Right-hand inspector/editor for the selected step."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..models import MacroStep, StepType, TargetMode


def _label(text: str = "", *, selectable: bool = False, wrap: bool = True) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(wrap)
    if selectable:
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


class StepDetailPanel(QWidget):
    changed = Signal()
    reidentifyRequested = Signal(object)
    editOcrRequested = Signal(object)
    keyCaptureRequested = Signal(object)
    addOcrRequested = Signal()
    deleteRequested = Signal()
    duplicateRequested = Signal()
    moveUpRequested = Signal()
    moveDownRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._step: MacroStep | None = None
        self._loading = False
        self.setMinimumWidth(420)
        self._build_ui()
        self.clear()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)
        header = QHBoxLayout()
        title = QLabel("步骤详情")
        title.setObjectName("SectionTitle")
        self.index_label = QLabel("未选择")
        self.index_label.setObjectName("Badge")
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self.index_label)
        outer.addLayout(header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        body.setMinimumWidth(0)
        self.body_layout = QVBoxLayout(body)
        self.body_layout.setContentsMargins(0, 0, 6, 0)
        self.body_layout.setSpacing(10)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        common = QGroupBox("通用")
        self.common_group = common
        form = QFormLayout(common)
        self.enabled = QCheckBox("启用此步骤")
        self.delay = QSpinBox()
        self.delay.setRange(0, 86_400_000)
        self.delay.setSuffix(" ms")
        self.delay.setSingleStep(10)
        self.delay.setMaximumWidth(260)
        self.note = QLineEdit()
        self.note.setPlaceholderText("备注（可选）")
        self.note.setMaximumWidth(300)
        form.addRow("", self.enabled)
        form.addRow("与上一步间隔", self.delay)
        form.addRow("备注", self.note)
        self.body_layout.addWidget(common)

        self.mouse_group = QGroupBox("鼠标")
        mouse_form = QFormLayout(self.mouse_group)
        point_row = QHBoxLayout()
        self.x_spin = QSpinBox()
        self.y_spin = QSpinBox()
        for spin in (self.x_spin, self.y_spin):
            spin.setRange(-100_000, 100_000)
            spin.setMinimumWidth(90)
        point_row.addWidget(QLabel("X"))
        point_row.addWidget(self.x_spin)
        point_row.addSpacing(8)
        point_row.addWidget(QLabel("Y"))
        point_row.addWidget(self.y_spin)
        point_row.addStretch(1)
        point_widget = QWidget()
        point_widget.setLayout(point_row)
        mouse_form.addRow("屏幕坐标", point_widget)
        self.button_combo = QComboBox()
        self.button_combo.addItem("左键", "left")
        self.button_combo.addItem("右键", "right")
        self.button_combo.addItem("中键", "middle")
        self.button_combo.setMaximumWidth(300)
        mouse_form.addRow("鼠标按键", self.button_combo)
        self.wheel_spin = QSpinBox()
        self.wheel_spin.setRange(-1200, 1200)
        self.wheel_spin.setSingleStep(120)
        self.wheel_spin.setSuffix(" Δ")
        self.wheel_spin.setMaximumWidth(260)
        mouse_form.addRow("滚轮增量", self.wheel_spin)
        self.target_combo = QComboBox()
        self.target_combo.addItem(TargetMode.COORDINATE.label, TargetMode.COORDINATE)
        self.target_combo.addItem(TargetMode.ELEMENT.label, TargetMode.ELEMENT)
        self.target_combo.addItem(TargetMode.IMAGE.label, TargetMode.IMAGE)
        self.target_combo.setMaximumWidth(300)
        self.target_combo.setToolTip("坐标点击使用录制坐标；UI 元素/截图目标需先在候选栏选择")
        mouse_form.addRow("目标定位", self.target_combo)
        offset_row = QHBoxLayout()
        self.offset_x = QSpinBox()
        self.offset_y = QSpinBox()
        for spin in (self.offset_x, self.offset_y):
            spin.setRange(-10_000, 10_000)
        offset_row.addWidget(QLabel("X"))
        offset_row.addWidget(self.offset_x)
        offset_row.addSpacing(8)
        offset_row.addWidget(QLabel("Y"))
        offset_row.addWidget(self.offset_y)
        offset_row.addStretch(1)
        offset_widget = QWidget()
        offset_widget.setLayout(offset_row)
        mouse_form.addRow("元素中心偏移", offset_widget)
        self.target_hint = _label("", wrap=True)
        self.target_hint.setObjectName("Muted")
        self.target_hint.hide()
        self.body_layout.addWidget(self.mouse_group)

        self.key_group = QGroupBox("键盘")
        key_form = QFormLayout(self.key_group)
        self.key_value = _label("—", selectable=True)
        self.key_value.setStyleSheet("font-size:15px;font-weight:600;color:#9ecbff;")
        key_form.addRow("按键", self.key_value)
        self.capture_key_btn = QPushButton("捕获新的按键…")
        key_form.addRow("", self.capture_key_btn)
        self.key_note = _label("键盘步骤保留按下/抬起状态；修改类型不会自动补齐组合键。")
        self.key_note.setObjectName("Muted")
        key_form.addRow("", self.key_note)
        self.body_layout.addWidget(self.key_group)

        self.ocr_group = QGroupBox("截图识字")
        ocr_form = QFormLayout(self.ocr_group)
        self.ocr_region = _label("—")
        self.ocr_language = _label("—")
        self.ocr_output = _label("—")
        ocr_form.addRow("区域", self.ocr_region)
        ocr_form.addRow("语言", self.ocr_language)
        ocr_form.addRow("输出", self.ocr_output)
        self.edit_ocr_btn = QPushButton("编辑 OCR 参数…")
        ocr_form.addRow("", self.edit_ocr_btn)
        self.body_layout.addWidget(self.ocr_group)

        self.uia_group = QGroupBox("UI Automation 元素")
        uia_layout = QVBoxLayout(self.uia_group)
        self.ui_status = _label("未选择步骤")
        self.ui_status.setObjectName("Muted")
        uia_layout.addWidget(self.ui_status)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)
        self.ui_name = _label("—", selectable=True)
        self.ui_type = _label("—", selectable=True)
        self.ui_auto_id = _label("—", selectable=True)
        self.ui_class = _label("—", selectable=True)
        self.ui_window = _label("—", selectable=True)
        self.ui_rect = _label("—", selectable=True)
        self.ui_framework = _label("—")
        fields = [
            ("名称", self.ui_name),
            ("类型", self.ui_type),
            ("AutomationId", self.ui_auto_id),
            ("类名", self.ui_class),
            ("窗口", self.ui_window),
            ("矩形", self.ui_rect),
            ("框架", self.ui_framework),
        ]
        for row, (caption, value) in enumerate(fields):
            cap = QLabel(caption)
            cap.setObjectName("Muted")
            cap.setAlignment(Qt.AlignmentFlag.AlignTop)
            grid.addWidget(cap, row, 0)
            grid.addWidget(value, row, 1)
        grid.setColumnStretch(1, 1)
        uia_layout.addLayout(grid)
        self.reidentify_btn = QPushButton("按当前坐标重新识别 UI 元素")
        uia_layout.addWidget(self.reidentify_btn)
        self.body_layout.addWidget(self.uia_group)

        self.add_ocr_btn = QPushButton("＋ 插入截图 OCR 步骤")
        self.add_ocr_btn.setObjectName("Ocr")
        self.body_layout.addWidget(self.add_ocr_btn)
        self.body_layout.addStretch(1)

        actions = QHBoxLayout()
        self.delete_btn = QPushButton("删除")
        self.delete_btn.setObjectName("Danger")
        self.duplicate_btn = QPushButton("复制")
        self.up_btn = QPushButton("↑")
        self.down_btn = QPushButton("↓")
        for button in (self.up_btn, self.down_btn):
            button.setFixedWidth(36)
        actions.addWidget(self.delete_btn)
        actions.addWidget(self.duplicate_btn)
        actions.addStretch(1)
        actions.addWidget(self.up_btn)
        actions.addWidget(self.down_btn)
        outer.addLayout(actions)

        self.enabled.toggled.connect(self._commit_common)
        self.delay.valueChanged.connect(self._commit_common)
        self.note.editingFinished.connect(self._commit_common)
        self.x_spin.valueChanged.connect(self._commit_mouse)
        self.y_spin.valueChanged.connect(self._commit_mouse)
        self.button_combo.currentIndexChanged.connect(self._commit_mouse)
        self.wheel_spin.valueChanged.connect(self._commit_mouse)
        self.target_combo.currentIndexChanged.connect(self._commit_target)
        self.offset_x.valueChanged.connect(self._commit_mouse)
        self.offset_y.valueChanged.connect(self._commit_mouse)
        self.capture_key_btn.clicked.connect(self._capture_key)
        self.reidentify_btn.clicked.connect(lambda: self._step and self.reidentifyRequested.emit(self._step))
        self.edit_ocr_btn.clicked.connect(lambda: self._step and self.editOcrRequested.emit(self._step))
        self.add_ocr_btn.clicked.connect(self.addOcrRequested)
        self.delete_btn.clicked.connect(self.deleteRequested)
        self.duplicate_btn.clicked.connect(self.duplicateRequested)
        self.up_btn.clicked.connect(self.moveUpRequested)
        self.down_btn.clicked.connect(self.moveDownRequested)

    def clear(self) -> None:
        self._step = None
        self.index_label.setText("未选择")
        self.ui_status.setText("在左侧列表选择一个步骤以查看和编辑。")
        for group in (self.common_group, self.mouse_group, self.key_group, self.ocr_group, self.uia_group):
            group.setVisible(False)
        for button in (self.delete_btn, self.duplicate_btn, self.up_btn, self.down_btn):
            button.setEnabled(False)
        self.add_ocr_btn.setEnabled(True)

    def set_step(self, step: MacroStep | None, row: int = -1) -> None:
        self._step = step
        if step is None:
            self.clear()
            return
        self._loading = True
        try:
            self.index_label.setText(f"第 {row + 1} 步" if row >= 0 else "步骤")
            self.common_group.setVisible(True)
            self.enabled.setChecked(step.enabled)
            self.delay.setValue(step.delay_ms)
            self.note.setText(step.note)
            is_mouse = step.type in (StepType.CLICK, StepType.WHEEL, StepType.MOVE)
            self.mouse_group.setVisible(is_mouse)
            self.key_group.setVisible(step.type in (StepType.KEY_DOWN, StepType.KEY_UP))
            self.ocr_group.setVisible(step.type == StepType.OCR)
            self.uia_group.setVisible(step.type == StepType.CLICK)

            self.x_spin.setValue(step.x if step.x is not None else 0)
            self.y_spin.setValue(step.y if step.y is not None else 0)
            self.wheel_spin.setValue(step.wheel_delta if step.wheel_delta is not None else 0)
            button_index = self.button_combo.findData(step.button or "left")
            self.button_combo.setCurrentIndex(max(0, button_index))
            self.offset_x.setValue(step.offset_x)
            self.offset_y.setValue(step.offset_y)
            self.button_combo.setEnabled(step.type == StepType.CLICK)
            self.wheel_spin.setEnabled(step.type == StepType.WHEEL)
            self.x_spin.setEnabled(step.type in (StepType.CLICK, StepType.WHEEL, StepType.MOVE))
            self.y_spin.setEnabled(step.type in (StepType.CLICK, StepType.WHEEL, StepType.MOVE))
            self.target_combo.setEnabled(step.can_use_element or step.can_use_image)
            target_index = self.target_combo.findData(step.effective_target_mode)
            self.target_combo.setCurrentIndex(max(0, target_index))
            if step.is_click:
                if step.selected_candidate is not None:
                    candidate = step.selected_candidate
                    mode = "截图匹配" if step.effective_target_mode == TargetMode.IMAGE else "UI 元素重查找"
                    self.target_hint.setText(f"已选择：{candidate.display_label} · {mode}")
                elif step.candidates:
                    self.target_hint.setText(f"有 {len(step.candidates)} 个候选，未选择则按坐标点击")
                else:
                    self.target_hint.setText("未识别到候选，可在步骤下方截图添加")
            self.key_value.setText(step.key_name or (f"VK 0x{step.vk:02X}" if step.vk is not None else "—"))
            if step.ocr:
                self.ocr_region.setText(step.ocr.region_summary())
                self.ocr_language.setText(step.ocr.language)
                outputs = []
                if step.ocr.copy_to_clipboard:
                    outputs.append("写入剪贴板")
                if step.ocr.log_result:
                    outputs.append("写入日志")
                self.ocr_output.setText("、".join(outputs) or "仅识别")
            self._load_ui(step)
            for button in (self.delete_btn, self.duplicate_btn, self.up_btn, self.down_btn):
                button.setEnabled(True)
        finally:
            self._loading = False

    def _load_ui(self, step: MacroStep) -> None:
        ui = step.ui
        if not ui:
            self.ui_status.setText("未识别到 UI 元素（将按坐标点击）")
            self.ui_status.setStyleSheet("color:#ffb84d;")
            for label in (
                self.ui_name,
                self.ui_type,
                self.ui_auto_id,
                self.ui_class,
                self.ui_window,
                self.ui_rect,
                self.ui_framework,
            ):
                label.setText("—")
            return
        if step.selected_candidate is not None:
            self.ui_status.setText(f"已选择目标：{step.selected_candidate.display_label}")
            self.ui_status.setStyleSheet("color:#4de3c1;")
        elif step.candidates:
            self.ui_status.setText("已生成候选图标，未选择时按原始坐标执行")
            self.ui_status.setStyleSheet("color:#ffb84d;")
        elif not ui.identified:
            self.ui_status.setText("未识别到 UI 元素（自绘/游戏画面通常无法被 UIA 识别）")
            self.ui_status.setStyleSheet("color:#ffb84d;")
        else:
            self.ui_status.setText("已识别为候选；请在步骤下方选择目标")
            self.ui_status.setStyleSheet("color:#4de3c1;")
        self.ui_name.setText(ui.name or "（无名称）")
        self.ui_type.setText(f"{ui.control_type}  ({ui.control_type_id})")
        self.ui_auto_id.setText(ui.automation_id or "（无）")
        self.ui_class.setText(ui.class_name or "（无）")
        self.ui_window.setText(ui.window_title or "（无）")
        self.ui_rect.setText(f"({ui.rect.x}, {ui.rect.y})  {ui.rect.width}×{ui.rect.height}")
        self.ui_framework.setText(ui.framework_id or "（无）")
        if ui.ancestry:
            self.ui_status.setToolTip("元素树：\n" + "\n".join(ui.ancestry))

    def _commit_common(self) -> None:
        if self._loading or self._step is None:
            return
        step = self._step
        step.enabled = self.enabled.isChecked()
        step.delay_ms = self.delay.value()
        step.note = self.note.text()
        self.changed.emit()

    def _commit_mouse(self) -> None:
        if self._loading or self._step is None:
            return
        step = self._step
        if step.type in (StepType.CLICK, StepType.WHEEL, StepType.MOVE):
            step.x = self.x_spin.value()
            step.y = self.y_spin.value()
        step.button = self.button_combo.currentData()
        step.wheel_delta = self.wheel_spin.value()
        step.offset_x = self.offset_x.value()
        step.offset_y = self.offset_y.value()
        self.changed.emit()

    def _commit_target(self) -> None:
        if self._loading or self._step is None:
            return
        step = self._step
        if not (step.can_use_element or step.can_use_image):
            step.target_mode = TargetMode.COORDINATE
            return
        try:
            requested = TargetMode(str(self.target_combo.currentData()))
        except ValueError:
            requested = TargetMode.COORDINATE
        if requested == TargetMode.ELEMENT and not step.can_use_element:
            requested = TargetMode.COORDINATE
        if requested == TargetMode.IMAGE and not step.can_use_image:
            requested = TargetMode.COORDINATE
        step.target_mode = requested
        if requested != TargetMode(str(self.target_combo.currentData())):
            self._loading = True
            try:
                self.target_combo.setCurrentIndex(self.target_combo.findData(requested))
            finally:
                self._loading = False
        self.changed.emit()

    def _capture_key(self) -> None:
        if self._step is None:
            return
        self.keyCaptureRequested.emit(self._step)
