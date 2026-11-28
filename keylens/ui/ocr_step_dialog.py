"""Editor for an OCR step embedded in a macro."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..models import OCRRegionKind, OCRStepConfig, Rect
from ..win32 import enumerate_monitors
from .region_selector import RegionSelector


class OcrStepDialog(QDialog):
    def __init__(self, config: OCRStepConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._config = OCRStepConfig.from_dict(config.to_dict())
        self._rect = Rect.from_dict(config.rect.to_dict()) or Rect()
        self.setWindowTitle("配置截图识字步骤")
        self.setMinimumWidth(560)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self._build_ui()
        self._load()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        title = QLabel("截图识字步骤")
        title.setObjectName("SectionTitle")
        desc = QLabel("回放到此步骤时截图、离线识别，并可按设置写入剪贴板。")
        desc.setObjectName("Muted")
        root.addWidget(title)
        root.addWidget(desc)

        box = QGroupBox("截图区域")
        form = QFormLayout(box)
        self.region_kind = QComboBox()
        for kind in (OCRRegionKind.FULL, OCRRegionKind.SCREEN, OCRRegionKind.RECT):
            self.region_kind.addItem(kind.label, kind)
        form.addRow("取图范围", self.region_kind)

        self.monitor = QComboBox()
        for monitor in enumerate_monitors():
            self.monitor.addItem(
                f"屏幕 {monitor.index + 1} · {monitor.width}×{monitor.height}"
                + ("（主屏）" if monitor.primary else ""),
                monitor.index,
            )
        self.monitor_row_widget = QWidget()
        monitor_row = QHBoxLayout(self.monitor_row_widget)
        monitor_row.setContentsMargins(0, 0, 0, 0)
        monitor_row.addWidget(self.monitor)
        form.addRow("显示器", self.monitor_row_widget)

        self.rect_label = QLabel("尚未选择")
        self.rect_label.setObjectName("Muted")
        self.pick_rect = QPushButton("框选固定区域…")
        self.rect_row_widget = QWidget()
        rect_row = QHBoxLayout(self.rect_row_widget)
        rect_row.setContentsMargins(0, 0, 0, 0)
        rect_row.addWidget(self.rect_label, 1)
        rect_row.addWidget(self.pick_rect)
        form.addRow("固定矩形", self.rect_row_widget)
        root.addWidget(box)

        ocr_box = QGroupBox("识别与输出")
        ocr_form = QFormLayout(ocr_box)
        self.language = QComboBox()
        self.language.addItem("中英混合（推荐）", "zh-Hans")
        self.language.addItem("中文", "zh-Hans")
        self.language.addItem("英文", "en-US")
        ocr_form.addRow("OCR 语言", self.language)
        self.copy = QCheckBox("识别结果自动写入系统剪贴板")
        self.copy.setChecked(True)
        self.log = QCheckBox("将识别结果写入运行日志")
        self.log.setChecked(True)
        self.normalize = QCheckBox("整理中文空格与标点")
        self.normalize.setChecked(True)
        self.preprocess = QCheckBox("识别前增强文字对比度")
        self.preprocess.setChecked(True)
        ocr_form.addRow("", self.copy)
        ocr_form.addRow("", self.log)
        ocr_form.addRow("", self.normalize)
        ocr_form.addRow("", self.preprocess)
        root.addWidget(ocr_box)

        tip = QLabel(
            "说明：本步骤是回放序列中的固定动作；独立“截图识字”窗口的使用不会被自动录制，"
            "需要时请通过本对话框显式插入。"
        )
        tip.setWordWrap(True)
        tip.setObjectName("Muted")
        root.addWidget(tip)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("保存步骤")
        buttons.button(QDialogButtonBox.StandardButton.Ok).setObjectName("Primary")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self.region_kind.currentIndexChanged.connect(self._sync_region_controls)
        self.pick_rect.clicked.connect(self._pick_rect)

    def _load(self) -> None:
        index = self.region_kind.findData(self._config.region_kind)
        if index < 0:
            index = 0
        self.region_kind.setCurrentIndex(index)
        monitor_index = self.monitor.findData(self._config.monitor_index)
        if monitor_index >= 0:
            self.monitor.setCurrentIndex(monitor_index)
        language_index = self.language.findData(self._config.language)
        if language_index >= 0:
            self.language.setCurrentIndex(language_index)
        self.copy.setChecked(self._config.copy_to_clipboard)
        self.log.setChecked(self._config.log_result)
        self.normalize.setChecked(self._config.normalize_text)
        self.preprocess.setChecked(self._config.preprocess)
        self._update_rect_label()
        self._sync_region_controls()

    def _sync_region_controls(self) -> None:
        kind = self.region_kind.currentData()
        self.monitor_row_widget.setVisible(kind == OCRRegionKind.SCREEN)
        self.rect_row_widget.setVisible(kind == OCRRegionKind.RECT)
        self.adjustSize()

    def _pick_rect(self) -> None:
        self.hide()
        QApplication.processEvents()
        selector = RegionSelector()
        try:
            rect = selector.select()
        finally:
            self.show()
            self.raise_()
            self.activateWindow()
        if rect is not None:
            self._rect = rect
            self.region_kind.setCurrentIndex(self.region_kind.findData(OCRRegionKind.RECT))
            self._update_rect_label()

    def _update_rect_label(self) -> None:
        rect = self._rect
        if rect.is_empty:
            self.rect_label.setText("尚未选择")
        else:
            self.rect_label.setText(f"({rect.x}, {rect.y})  {rect.width}×{rect.height}  px")

    def _accept(self) -> None:
        kind = self.region_kind.currentData()
        try:
            kind = OCRRegionKind(str(kind))
        except ValueError:
            kind = OCRRegionKind.FULL
        if kind == OCRRegionKind.RECT and self._rect.is_empty:
            QMessageBox.warning(self, "缺少区域", "请先框选一个固定截图区域。")
            return
        self._config.region_kind = kind
        self._config.rect = Rect.from_dict(self._rect.to_dict()) or Rect()
        self._config.monitor_index = int(self.monitor.currentData() or 0)
        self._config.language = self.language.currentData() or "zh-Hans"
        self._config.copy_to_clipboard = self.copy.isChecked()
        self._config.log_result = self.log.isChecked()
        self._config.normalize_text = self.normalize.isChecked()
        self._config.preprocess = self.preprocess.isChecked()
        self.accept()

    def result_config(self) -> OCRStepConfig:
        return self._config
