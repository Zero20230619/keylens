"""Horizontal thumbnail strip for click-target candidates below the step table."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..candidates import candidate_icon_bytes
from ..models import MacroStep, UICandidate


class CandidateStrip(QWidget):
    candidateSelected = Signal(object)  # UICandidate | None
    addScreenshotRequested = Signal()
    refreshRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._step: MacroStep | None = None
        self._loading = False
        self._build_ui()
        self.setVisible(False)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(4)
        header = QHBoxLayout()
        title = QLabel("点击目标候选")
        title.setObjectName("SectionTitle")
        self.hint = QLabel("未选择时按原始坐标执行")
        self.hint.setObjectName("Muted")
        header.addWidget(title)
        header.addWidget(self.hint)
        header.addStretch(1)
        self.coord_btn = QPushButton("使用坐标")
        self.coord_btn.setObjectName("Ghost")
        self.refresh_btn = QPushButton("重新识别")
        self.refresh_btn.setObjectName("Ghost")
        self.add_btn = QPushButton("＋ 截图添加目标")
        self.add_btn.setObjectName("Ocr")
        for button in (self.coord_btn, self.refresh_btn, self.add_btn):
            button.setMinimumHeight(27)
            header.addWidget(button)
        layout.addLayout(header)

        self.list = QListWidget()
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setFlow(QListWidget.Flow.LeftToRight)
        self.list.setWrapping(False)
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setIconSize(QSize(78, 48))
        self.list.setGridSize(QSize(118, 82))
        self.list.setFixedHeight(92)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setToolTip("选择点击目标截图；不选择则按坐标点击")
        layout.addWidget(self.list)
        self.list.currentItemChanged.connect(self._on_current_changed)
        self.coord_btn.clicked.connect(self._use_coordinates)
        self.refresh_btn.clicked.connect(self.refreshRequested)
        self.add_btn.clicked.connect(self.addScreenshotRequested)

    def set_step(self, step: MacroStep | None, editable: bool = True) -> None:
        self._step = step
        if step is None or not step.is_click:
            self.setVisible(False)
            return
        self.setVisible(True)
        self._loading = True
        try:
            self.list.clear()
            for candidate in step.candidates:
                self._add_candidate_item(candidate)
            if not step.candidates:
                placeholder = QListWidgetItem("未识别到候选图标，可点击右侧“截图添加目标”")
                placeholder.setFlags(Qt.ItemFlag.NoItemFlags)
                self.list.addItem(placeholder)
            selected = step.selected_candidate
            if selected is not None:
                for index in range(self.list.count()):
                    item = self.list.item(index)
                    if item.data(Qt.ItemDataRole.UserRole) == selected.id:
                        self.list.setCurrentItem(item)
                        break
            else:
                self.list.clearSelection()
            self.hint.setText(
                "已选择目标；回放时重新定位"
                if selected is not None
                else "未选择时按原始坐标执行"
            )
            self.coord_btn.setEnabled(editable and selected is not None)
            self.refresh_btn.setEnabled(editable)
            self.add_btn.setEnabled(editable)
        finally:
            self._loading = False

    def _add_candidate_item(self, candidate: UICandidate) -> None:
        item = QListWidgetItem()
        image_bytes = candidate_icon_bytes(candidate)
        if image_bytes:
            pixmap = QPixmap()
            if pixmap.loadFromData(image_bytes):
                item.setIcon(QIcon(pixmap))
        label = candidate.label or candidate.display_label
        if len(label) > 22:
            label = label[:21] + "…"
        item.setText(label)
        item.setData(Qt.ItemDataRole.UserRole, candidate.id)
        tooltip = [
            candidate.label or candidate.display_label,
            f"来源：{'UIA 控件' if candidate.source == 'uia' else '手动截图'}",
            f"矩形：({candidate.rect.x},{candidate.rect.y}) {candidate.rect.width}×{candidate.rect.height}",
        ]
        if candidate.info:
            tooltip.append(f"AutomationId：{candidate.info.automation_id or '（无）'}")
            tooltip.append(f"窗口：{candidate.info.window_title or '（无）'}")
        item.setToolTip("\n".join(tooltip))
        item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.list.addItem(item)

    def _on_current_changed(self, current: QListWidgetItem | None, previous) -> None:  # noqa: ANN001
        if self._loading or self._step is None:
            return
        if current is None:
            return
        candidate_id = current.data(Qt.ItemDataRole.UserRole)
        if not candidate_id:
            return
        for candidate in self._step.candidates:
            if candidate.id == candidate_id:
                self.candidateSelected.emit(candidate)
                return

    def _use_coordinates(self) -> None:
        if self._step is None:
            return
        self._loading = True
        try:
            self.list.clearSelection()
            self.list.setCurrentItem(None)
        finally:
            self._loading = False
        self.candidateSelected.emit(None)
