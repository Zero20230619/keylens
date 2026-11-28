"""Application settings dialog."""
from __future__ import annotations

import copy

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QKeySequenceEdit,
    QMessageBox,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..config import AppConfig
from ..hotkeys import parse_hotkey
from ..models import ElementMissPolicy, OCREngineKind


class SettingsDialog(QDialog):
    def __init__(self, config: AppConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.config = copy.deepcopy(config)
        self.setWindowTitle("设置 · KeyLens")
        self.setMinimumWidth(620)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self._build_ui()
        self._load()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        tabs = QTabWidget()
        tabs.addTab(self._hotkey_tab(), "热键")
        tabs.addTab(self._record_tab(), "录制与回放")
        tabs.addTab(self._ocr_tab(), "OCR")
        root.addWidget(tabs, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("保存设置")
        buttons.button(QDialogButtonBox.StandardButton.Ok).setObjectName("Primary")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _hotkey_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        note = QLabel(
            "热键在任意程序中生效。F9 开始/继续，F10 暂停/继续，F12 立即中止，F8 开始/停止录制；"
            "F7 打开截图识字，录制中按 F7 会自动插入 OCR 步骤。若注册失败，通常是组合键被其他程序占用。"
        )
        note.setWordWrap(True)
        note.setObjectName("Muted")
        layout.addWidget(note)
        box = QGroupBox("全局热键")
        form = QFormLayout(box)
        self.record_key = QKeySequenceEdit()
        self.play_key = QKeySequenceEdit()
        self.pause_key = QKeySequenceEdit()
        self.stop_key = QKeySequenceEdit()
        self.ocr_key = QKeySequenceEdit()
        for edit in (self.record_key, self.play_key, self.pause_key, self.stop_key, self.ocr_key):
            edit.setMaximumSequenceLength(1)
        form.addRow("开始/停止录制", self.record_key)
        form.addRow("开始/继续回放", self.play_key)
        form.addRow("暂停/继续", self.pause_key)
        form.addRow("紧急中止", self.stop_key)
        form.addRow("截图识字", self.ocr_key)
        layout.addWidget(box)
        layout.addStretch(1)
        return widget

    def _record_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        record_box = QGroupBox("录制")
        form = QFormLayout(record_box)
        self.record_move = QCheckBox("记录鼠标移动（默认关闭，避免产生大量步骤）")
        self.move_interval = QSpinBox()
        self.move_interval.setRange(5, 500)
        self.move_interval.setSuffix(" ms")
        self.move_interval.setToolTip("同一时间窗口内的移动只保留一个点，且移动距离需超过 3px")
        form.addRow("", self.record_move)
        form.addRow("移动采样间隔", self.move_interval)
        layout.addWidget(record_box)

        playback_box = QGroupBox("回放")
        play_form = QFormLayout(playback_box)
        self.minimize_on_play = QCheckBox("回放时最小化主窗口")
        self.miss_policy = QComboBox()
        for policy in (
            ElementMissPolicy.FALLBACK,
            ElementMissPolicy.SKIP,
            ElementMissPolicy.ABORT,
        ):
            self.miss_policy.addItem(policy.label, policy)
        play_form.addRow("", self.minimize_on_play)
        play_form.addRow("UI 元素找不到时", self.miss_policy)
        self.image_threshold = QDoubleSpinBox()
        self.image_threshold.setRange(0.50, 0.99)
        self.image_threshold.setSingleStep(0.01)
        self.image_threshold.setDecimals(2)
        self.image_threshold.setToolTip("截图目标匹配阈值；越高越严格，误点越少但更容易找不到")
        play_form.addRow("截图匹配阈值", self.image_threshold)
        hint = QLabel("坐标不可用时，即使选择“回退原始坐标”也会跳过该步骤。")
        hint.setObjectName("Muted")
        play_form.addRow("", hint)
        layout.addWidget(playback_box)
        layout.addStretch(1)
        return widget

    def _ocr_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        box = QGroupBox("本地 OCR")
        form = QFormLayout(box)
        self.ocr_engine = QComboBox()
        for engine in (OCREngineKind.AUTO, OCREngineKind.WINDOWS, OCREngineKind.RAPIDOCR):
            self.ocr_engine.addItem(engine.label, engine)
        self.ocr_language = QComboBox()
        self.ocr_language.addItem("中英混合（推荐）", "zh-Hans")
        self.ocr_language.addItem("中文", "zh-Hans")
        self.ocr_language.addItem("英文", "en-US")
        self.ocr_normalize = QCheckBox("整理中文空格与标点")
        self.ocr_preprocess = QCheckBox("识别前增强文字对比度")
        self.ocr_history = QCheckBox("保留独立 OCR 工具的历史（最多 100 条）")
        form.addRow("引擎", self.ocr_engine)
        form.addRow("默认语言", self.ocr_language)
        form.addRow("", self.ocr_normalize)
        form.addRow("", self.ocr_preprocess)
        form.addRow("", self.ocr_history)
        layout.addWidget(box)
        note = QLabel(
            "Windows OCR 随系统语言包提供，完全离线；RapidOCR 需要在当前 Python 环境安装 "
            "rapidocr_onnxruntime，安装后自动模式会优先使用。"
        )
        note.setWordWrap(True)
        note.setObjectName("Muted")
        layout.addWidget(note)
        layout.addStretch(1)
        return widget

    def _load(self) -> None:
        cfg = self.config
        for edit, value in (
            (self.record_key, cfg.hotkeys.record),
            (self.play_key, cfg.hotkeys.play),
            (self.pause_key, cfg.hotkeys.pause),
            (self.stop_key, cfg.hotkeys.stop),
            (self.ocr_key, cfg.hotkeys.ocr),
        ):
            edit.setKeySequence(QKeySequence(value))
        self.record_move.setChecked(cfg.record_mouse_move)
        self.move_interval.setValue(cfg.mouse_move_interval_ms)
        self.minimize_on_play.setChecked(cfg.minimize_on_play)
        self.image_threshold.setValue(cfg.image_match_threshold)
        index = self.miss_policy.findData(cfg.element_miss_policy)
        if index >= 0:
            self.miss_policy.setCurrentIndex(index)
        index = self.ocr_engine.findData(cfg.ocr_engine)
        if index >= 0:
            self.ocr_engine.setCurrentIndex(index)
        index = self.ocr_language.findData(cfg.ocr_language)
        if index >= 0:
            self.ocr_language.setCurrentIndex(index)
        self.ocr_normalize.setChecked(cfg.ocr_normalize)
        self.ocr_preprocess.setChecked(cfg.ocr_preprocess)
        self.ocr_history.setChecked(cfg.ocr_keep_history)

    def _sequence_text(self, edit: QKeySequenceEdit) -> str:
        text = edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
        return text.replace("Meta", "Win")

    def _accept(self) -> None:
        combos = {
            "record": self._sequence_text(self.record_key),
            "play": self._sequence_text(self.play_key),
            "pause": self._sequence_text(self.pause_key),
            "stop": self._sequence_text(self.stop_key),
            "ocr": self._sequence_text(self.ocr_key),
        }
        seen: dict[str, str] = {}
        for action, combo in combos.items():
            if not combo:
                QMessageBox.warning(self, "热键无效", f"{action} 热键不能为空。")
                return
            try:
                spec = parse_hotkey(combo)
            except ValueError as exc:
                QMessageBox.warning(self, "热键无效", str(exc))
                return
            key = f"{spec.modifiers & ~0x4000}:{spec.vk}"
            if key in seen:
                QMessageBox.warning(self, "热键冲突", f"{combo} 同时用于两个动作。")
                return
            seen[key] = action
        cfg = self.config
        cfg.hotkeys.record = combos["record"]
        cfg.hotkeys.play = combos["play"]
        cfg.hotkeys.pause = combos["pause"]
        cfg.hotkeys.stop = combos["stop"]
        cfg.hotkeys.ocr = combos["ocr"]
        cfg.record_mouse_move = self.record_move.isChecked()
        cfg.mouse_move_interval_ms = self.move_interval.value()
        cfg.minimize_on_play = self.minimize_on_play.isChecked()
        cfg.image_match_threshold = self.image_threshold.value()
        cfg.element_miss_policy = ElementMissPolicy(str(self.miss_policy.currentData()))
        cfg.ocr_engine = OCREngineKind(str(self.ocr_engine.currentData()))
        cfg.ocr_language = self.ocr_language.currentData() or "zh-Hans"
        cfg.ocr_normalize = self.ocr_normalize.isChecked()
        cfg.ocr_preprocess = self.ocr_preprocess.isChecked()
        cfg.ocr_keep_history = self.ocr_history.isChecked()
        self.accept()

    def result_config(self) -> AppConfig:
        return self.config
