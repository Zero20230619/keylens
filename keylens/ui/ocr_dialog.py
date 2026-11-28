"""Standalone screenshot-to-text tool.

The dialog is only a shell: capture, recognition, normalisation, clipboard and
history all live in ``keylens.ocr`` and are reused verbatim by macro playback.
"""
from __future__ import annotations

import time
from typing import Callable

from PIL import Image
from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..config import AppConfig
from ..models import Rect
from ..ocr import OcrService, OCRResult
from ..ocr.capture import (
    CaptureError,
    capture_fullscreen,
    capture_monitor,
    capture_region,
    grab_clipboard_image,
)
from ..win32 import get_cursor_pos, monitor_from_point
from .region_selector import RegionSelector
from .utils import format_time, pil_to_pixmap


class _OCRWorker(QThread):
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, task: Callable[[], OCRResult], parent=None) -> None:
        super().__init__(parent)
        self._task = task

    def run(self) -> None:
        try:
            result = self._task()
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))
            return
        self.succeeded.emit(result)


class OcrDialog(QDialog):
    def __init__(
        self,
        service: OcrService,
        config: AppConfig,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.config = config
        self._worker: _OCRWorker | None = None
        self._last_image: Image.Image | None = None
        self._last_source = ""
        self._last_result: OCRResult | None = None
        self.setWindowTitle("截图识字 · KeyLens")
        self.setMinimumSize(980, 660)
        self.resize(1060, 720)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self._build_ui()
        self._load_config()
        self._refresh_history()

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        header = QHBoxLayout()
        titles = QVBoxLayout()
        title = QLabel("截图识字")
        title.setObjectName("Brand")
        title.setStyleSheet("font-size:22px;font-weight:700;")
        subtitle = QLabel("框选屏幕或读取剪贴板，使用本地离线引擎识别，结果自动写入剪贴板")
        subtitle.setObjectName("Muted")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        header.addLayout(titles)
        header.addStretch(1)
        self.engine_badge = QLabel("本地离线")
        self.engine_badge.setObjectName("Badge")
        header.addWidget(self.engine_badge)
        root.addLayout(header)

        toolbar = QFrame()
        toolbar.setObjectName("Toolbar")
        tool_layout = QHBoxLayout(toolbar)
        tool_layout.setContentsMargins(12, 10, 12, 10)
        tool_layout.setSpacing(8)
        self.btn_region = QPushButton("框选屏幕")
        self.btn_region.setObjectName("Primary")
        self.btn_region.setToolTip("隐藏窗口后拖拽选择区域")
        self.btn_screen = QPushButton("当前屏幕")
        self.btn_full = QPushButton("全部屏幕")
        self.btn_clipboard = QPushButton("读取剪贴板")
        for button in (self.btn_region, self.btn_screen, self.btn_full, self.btn_clipboard):
            tool_layout.addWidget(button)
        tool_layout.addSpacing(12)
        tool_layout.addWidget(QLabel("语言"))
        self.language = QComboBox()
        self.language.addItem("中英混合（推荐）", "zh-Hans")
        self.language.addItem("中文", "zh-Hans")
        self.language.addItem("英文", "en-US")
        self.language.setMinimumWidth(150)
        tool_layout.addWidget(self.language)
        self.keep_history = QCheckBox("保留历史")
        self.auto_copy = QCheckBox("识别后自动复制")
        self.auto_copy.setChecked(True)
        tool_layout.addWidget(self.keep_history)
        tool_layout.addWidget(self.auto_copy)
        tool_layout.addStretch(1)
        root.addWidget(toolbar)

        status_row = QHBoxLayout()
        self.status = QLabel("就绪 · 请选择取图方式")
        self.status.setObjectName("Muted")
        self.status.setMinimumWidth(480)
        self.source_label = QLabel("")
        self.source_label.setObjectName("Muted")
        status_row.addWidget(self.status)
        status_row.addStretch(1)
        status_row.addWidget(self.source_label)
        root.addLayout(status_row)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(10)

        self.preview = QLabel("截取的图像会显示在这里")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumHeight(210)
        self.preview.setMaximumHeight(270)
        self.preview.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.preview.setStyleSheet(
            "background:#091218;border:1px dashed #2a414f;border-radius:8px;color:#637b89;"
        )
        left_layout.addWidget(self.preview)

        result_header = QHBoxLayout()
        label = QLabel("识别结果（可直接编辑）")
        label.setObjectName("SectionTitle")
        result_header.addWidget(label)
        result_header.addStretch(1)
        self.copy_btn = QPushButton("复制全部")
        self.copy_btn.setEnabled(False)
        self.retry_btn = QPushButton("重新识别")
        self.retry_btn.setEnabled(False)
        result_header.addWidget(self.retry_btn)
        result_header.addWidget(self.copy_btn)
        left_layout.addLayout(result_header)

        self.result_text = QTextEdit()
        self.result_text.setPlaceholderText("识别出的文字将出现在这里…")
        self.result_text.setAcceptRichText(False)
        left_layout.addWidget(self.result_text, 1)

        footer = QHBoxLayout()
        self.meta = QLabel("")
        self.meta.setObjectName("Muted")
        self.meta.setMinimumWidth(300)
        footer.addWidget(self.meta)
        footer.addStretch(1)
        self.close_btn = QPushButton("关闭")
        footer.addWidget(self.close_btn)
        left_layout.addLayout(footer)
        splitter.addWidget(left)

        right = QFrame()
        right.setObjectName("Panel")
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(12, 12, 12, 12)
        history_header = QHBoxLayout()
        history_title = QLabel("识别历史")
        history_title.setObjectName("SectionTitle")
        self.clear_history_btn = QPushButton("清空")
        self.clear_history_btn.setObjectName("Ghost")
        history_header.addWidget(history_title)
        history_header.addStretch(1)
        history_header.addWidget(self.clear_history_btn)
        right_layout.addLayout(history_header)
        self.history = QListWidget()
        self.history.setWordWrap(True)
        right_layout.addWidget(self.history, 1)
        splitter.addWidget(right)
        splitter.setSizes([720, 300])
        root.addWidget(splitter, 1)

        self.btn_region.clicked.connect(self._capture_region)
        self.btn_screen.clicked.connect(self._capture_screen)
        self.btn_full.clicked.connect(self._capture_full)
        self.btn_clipboard.clicked.connect(self._capture_clipboard)
        self.copy_btn.clicked.connect(self._copy_result)
        self.retry_btn.clicked.connect(self._retry)
        self.close_btn.clicked.connect(self.close)
        self.keep_history.toggled.connect(self._on_history_toggled)
        self.language.currentIndexChanged.connect(self._on_language_changed)
        self.clear_history_btn.clicked.connect(self._clear_history)
        self.history.currentRowChanged.connect(self._show_history_item)
        self.result_text.textChanged.connect(self._update_copy_state)

    def _load_config(self) -> None:
        index = self.language.findData(self.config.ocr_language)
        if index >= 0:
            self.language.setCurrentIndex(index)
        self.keep_history.setChecked(self.config.ocr_keep_history)
        self.service.keep_history = self.config.ocr_keep_history
        self.service.engine_preference = self.config.ocr_engine
        self.service.normalize = self.config.ocr_normalize
        self.service.preprocess = self.config.ocr_preprocess

    # ------------------------------------------------------------------
    # Capture
    # ------------------------------------------------------------------

    def _capture_region(self) -> None:
        if not self._ensure_ready():
            return

        def hide() -> None:
            self.hide()

        selector = RegionSelector(hide_windows=hide)
        self.hide()
        QApplication.processEvents()
        rect: Rect | None = None
        image: Image.Image | None = None
        try:
            rect = selector.select()
            if rect is not None:
                # Capture while the OCR dialog is still hidden; otherwise a
                # selection overlapping the dialog would include its own UI.
                image = capture_region(rect)
        except CaptureError as exc:
            QMessageBox.warning(self, "无法取图", str(exc))
        finally:
            self.show()
            self.raise_()
            self.activateWindow()
        if rect is None:
            self.status.setText("已取消框选")
            return
        if image is None:
            return
        self._accept_image(image, f"框选区域 {rect.width}×{rect.height}")

    def _capture_screen(self) -> None:
        if not self._ensure_ready():
            return
        x, y = get_cursor_pos()
        monitor = monitor_from_point(x, y)
        self._capture_and_run(
            lambda: capture_monitor(monitor.index),
            f"屏幕 #{monitor.index + 1}",
            hide=True,
        )

    def _capture_full(self) -> None:
        if not self._ensure_ready():
            return
        self._capture_and_run(capture_fullscreen, "全部屏幕", hide=True)

    def _capture_clipboard(self) -> None:
        if not self._ensure_ready():
            return
        self._capture_and_run(grab_clipboard_image, "剪贴板图片", hide=False)

    def _capture_and_run(
        self,
        capture: Callable[[], Image.Image],
        source: str,
        *,
        hide: bool = False,
    ) -> None:
        if hide:
            self.hide()
            QApplication.processEvents()
            time.sleep(0.16)
        try:
            image = capture()
        except CaptureError as exc:
            QMessageBox.warning(self, "无法取图", str(exc))
            self.status.setText(str(exc))
            if hide:
                self.show()
            return
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "无法取图", str(exc))
            if hide:
                self.show()
            return
        if hide:
            self.show()
            self.raise_()
            self.activateWindow()
        self._accept_image(image, source)

    def _accept_image(self, image: Image.Image, source: str) -> None:
        self._last_image = image
        self._last_source = source
        self._show_preview(image)
        self.source_label.setText(source)
        self._start_recognition(image, source)

    # ------------------------------------------------------------------
    # Recognition
    # ------------------------------------------------------------------

    def _start_recognition(self, image: Image.Image, source: str) -> None:
        self._set_busy(True)
        language = self.language.currentData() or "zh-Hans"
        self.status.setText("识别中…  首次调用 Windows OCR 可能需要一两秒")
        self.meta.setText("")
        region = ""
        if source.startswith("框选区域"):
            region = source
        service = self.service

        def task() -> OCRResult:
            return service.recognize_image(
                image,
                language=language,
                save_history=True,
                source=source,
                region=region,
            )

        worker = _OCRWorker(task, self)
        self._worker = worker
        worker.succeeded.connect(self._on_success)
        worker.failed.connect(self._on_failure)
        worker.finished.connect(self._on_worker_finished)
        worker.start()

    def _on_success(self, result: OCRResult) -> None:
        self._last_result = result
        self.result_text.setPlainText(result.text)
        self.copy_btn.setEnabled(bool(result.text.strip()))
        self.retry_btn.setEnabled(self._last_image is not None)
        summary = f"完成 · {result.elapsed_ms:.0f} ms · {result.line_count} 行"
        self.status.setText(summary)
        meta = f"{result.engine} · {result.language} · {result.image_width}×{result.image_height} px"
        self.meta.setText(meta)
        warnings = "；".join(result.warnings)
        if warnings:
            self.meta.setText(self.meta.text() + " · " + warnings)
        if result.text.strip() and self.auto_copy.isChecked():
            try:
                self.service.copy_to_clipboard(result.text)
                self.status.setText(summary + " · 已复制到剪贴板")
            except OSError as exc:
                self.status.setText(summary + f" · 复制失败：{exc}")
        self._refresh_history()

    def _on_failure(self, message: str) -> None:
        self.status.setText("识别失败")
        self.meta.setText(message)
        QMessageBox.critical(self, "OCR 失败", message)

    def _on_worker_finished(self) -> None:
        worker = self._worker
        self._worker = None
        if worker is not None:
            worker.deleteLater()
        self._set_busy(False)

    def _retry(self) -> None:
        if self._last_image is not None:
            self._start_recognition(self._last_image, self._last_source or "重新识别")

    def _set_busy(self, busy: bool) -> None:
        for button in (self.btn_region, self.btn_screen, self.btn_full, self.btn_clipboard, self.retry_btn):
            button.setEnabled(not busy)
        self.engine_badge.setText("识别中…" if busy else "本地离线")
        if busy:
            self.copy_btn.setEnabled(False)

    def _show_preview(self, image: Image.Image) -> None:
        pixmap = pil_to_pixmap(image)
        if pixmap.isNull():
            return
        max_w = max(320, self.preview.width() - 12)
        max_h = max(160, self.preview.height() - 12)
        scaled = pixmap.scaled(
            max_w,
            max_h,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.preview.setPixmap(scaled)

    # ------------------------------------------------------------------
    # Clipboard / history / config
    # ------------------------------------------------------------------

    def _copy_result(self) -> None:
        text = self.result_text.toPlainText()
        if not text:
            return
        try:
            self.service.copy_to_clipboard(text)
        except OSError as exc:
            QMessageBox.warning(self, "复制失败", str(exc))
            return
        self.status.setText("已复制到剪贴板")
        self.copy_btn.setText("已复制")
        QApplication.processEvents()

    def _update_copy_state(self) -> None:
        if self._worker is None:
            self.copy_btn.setEnabled(bool(self.result_text.toPlainText().strip()))
        if self.copy_btn.text() == "已复制":
            self.copy_btn.setText("复制全部")

    def _refresh_history(self) -> None:
        self.history.blockSignals(True)
        self.history.clear()
        for entry in self.service.history():
            preview = " ".join(entry.text.split())
            if len(preview) > 58:
                preview = preview[:58] + "…"
            item = QListWidgetItem(f"{format_time(entry.created_at)}  ·  {entry.source}\n{preview}")
            item.setData(Qt.ItemDataRole.UserRole, entry.text)
            item.setToolTip(entry.text)
            self.history.addItem(item)
        self.history.blockSignals(False)

    def _show_history_item(self, row: int) -> None:
        if row < 0:
            return
        item = self.history.item(row)
        if item is None:
            return
        text = item.data(Qt.ItemDataRole.UserRole) or ""
        self.result_text.setPlainText(str(text))
        self.status.setText("已载入历史结果")
        self.copy_btn.setEnabled(bool(text))

    def _clear_history(self) -> None:
        if not self.service.history():
            return
        answer = QMessageBox.question(
            self,
            "清空历史",
            "确定删除全部 OCR 历史记录？此操作不可撤销。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.service.clear_history()
            self._refresh_history()

    def _on_history_toggled(self, checked: bool) -> None:
        self.config.ocr_keep_history = checked
        self.service.keep_history = checked
        try:
            self.config.save()
        except OSError:
            pass

    def _on_language_changed(self) -> None:
        self.config.ocr_language = self.language.currentData() or "zh-Hans"
        try:
            self.config.save()
        except OSError:
            pass
        self._last_image = None
        self.retry_btn.setEnabled(False)

    def _ensure_ready(self) -> bool:
        if self._worker is not None:
            QMessageBox.information(self, "请稍候", "当前识别尚未完成。")
            return False
        return True

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: ANN001
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait(8000)
        event.accept()
