"""KeyLens main window: recording, fine-tuning, playback and OCR entry points."""
from __future__ import annotations

import copy
import logging
import time
from pathlib import Path

from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QStatusBar,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, APP_NAME_CN, __version__
from ..candidates import (
    capture_click_snapshot,
    candidate_from_info,
    manual_candidate,
)
from ..config import AppConfig
from ..hotkeys import GlobalHotkeys, parse_hotkey
from ..models import (
    Macro,
    MacroStep,
    OCRRegionKind,
    OCRStepConfig,
    Rect,
    StepType,
    TargetMode,
    UICandidate,
    new_id,
)
from ..ocr import OCRResult, OcrService
from ..ocr.capture import capture_region
from ..player import PlaybackOptions, PlaybackReport, Player, PlayerCallbacks, PlayerState
from ..recorder import Recorder, RecorderCallbacks
from ..storage import FILE_FILTER, MACRO_EXTENSION, load_macro, save_macro
from ..uia import UIAAutomation, is_reliable_element_target
from ..win32 import get_foreground_hwnd, set_foreground_window
from .candidate_strip import CandidateStrip
from .detail_panel import StepDetailPanel
from .macro_table import (
    COL_DELAY,
    COL_TARGET,
    COL_TYPE,
    COL_UI,
    COL_X,
    COL_Y,
    MacroTableModel,
    SpinDelegate,
    TargetDelegate,
    TypeDelegate,
)
from .ocr_dialog import OcrDialog
from .ocr_step_dialog import OcrStepDialog
from .ocr_task import OcrTask
from .region_selector import RegionSelector
from .settings_dialog import SettingsDialog
from .status_pill import StatusPill
from .theme import ACCENT, AMBER
from .utils import app_icon

log = logging.getLogger(__name__)


class UiSignals(QObject):
    recorderStep = Signal(object)
    recorderUpdated = Signal(object)
    recorderStatus = Signal(str)
    recorderError = Signal(str)
    hotkey = Signal(str)
    playerStarted = Signal(object)
    playerState = Signal(object)
    playerStep = Signal(object, int, int)
    playerOcr = Signal(object, object)
    playerLog = Signal(str)
    playerFinished = Signal(object)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.config = AppConfig.load()
        self.ocr_service = OcrService(
            self.config.ocr_engine,
            keep_history=self.config.ocr_keep_history,
            normalize=self.config.ocr_normalize,
            preprocess=self.config.ocr_preprocess,
        )
        self.macro = Macro(
            loop_mode=self.config.default_loop_mode,
            loop_count=self.config.default_loop_count,
            duration_seconds=self.config.default_duration_seconds,
        )
        self._file_path: Path | None = None
        self._modified = False
        self._recording_append = False
        self._auto_minimized = False
        self._ocr_dialog: OcrDialog | None = None
        self._uia: UIAAutomation | None = None
        self._closing = False
        self._ocr_capture_active = False
        self._ocr_tasks: list[OcrTask] = []
        self._recording_main_hidden = False
        self._active_selector: RegionSelector | None = None

        self.signals = UiSignals(self)
        self._build_ui()
        self.status_pill = StatusPill()
        self._create_engine_objects()
        self._connect_signals()
        self._install_shortcuts()
        self._apply_config()
        self.model.set_steps(self.macro.steps)
        self._sync_macro_to_ui()
        self._update_actions()
        self._append_log(f"KeyLens {__version__} 已启动。F8 录制 · F9 开始/暂停 · F12 中止。")
        self._restore_last_macro_if_available()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        self.setWindowTitle(f"{APP_NAME} {APP_NAME_CN}")
        self.setWindowIcon(app_icon())
        self.resize(1380, 880)
        self.setMinimumSize(1120, 720)
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_header())
        root.addWidget(self._build_file_toolbar())
        root.addWidget(self._build_action_toolbar())

        main_splitter = QSplitter(Qt.Orientation.Vertical)
        main_splitter.setChildrenCollapsible(False)
        main_splitter.addWidget(self._build_workspace())
        main_splitter.addWidget(self._build_log_panel())
        main_splitter.setSizes([610, 150])
        self.main_splitter = main_splitter
        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(16, 12, 16, 10)
        body_layout.addWidget(main_splitter, 1)
        root.addWidget(body, 1)
        self._build_statusbar()

    def _build_header(self) -> QWidget:
        header = QWidget()
        header.setObjectName("Header")
        header.setFixedHeight(78)
        layout = QHBoxLayout(header)
        layout.setContentsMargins(22, 12, 20, 12)
        layout.setSpacing(13)
        logo = QLabel()
        logo.setPixmap(app_icon().pixmap(48, 48))
        logo.setFixedSize(50, 50)
        layout.addWidget(logo)
        titles = QVBoxLayout()
        titles.setSpacing(1)
        brand_row = QHBoxLayout()
        brand = QLabel("KeyLens 键镜")
        brand.setObjectName("Brand")
        brand_row.addWidget(brand)
        badge = QLabel("REC · UIA · OCR")
        badge.setObjectName("Badge")
        brand_row.addWidget(badge)
        brand_row.addStretch(1)
        titles.addLayout(brand_row)
        tagline = QLabel("键鼠录制回放 · UI 元素定位 · 本地截图识字")
        tagline.setObjectName("Tagline")
        titles.addWidget(tagline)
        layout.addLayout(titles)
        layout.addStretch(1)
        self.help_btn = QPushButton("使用说明")
        self.help_btn.setObjectName("Ghost")
        self.settings_btn = QPushButton("⚙  设置")
        self.ocr_btn = QPushButton("⌕  截图识字")
        self.ocr_btn.setObjectName("Ocr")
        self.ocr_btn.setMinimumHeight(36)
        self.ocr_btn.setToolTip("独立的截图 OCR 工具，可随时调用")
        layout.addWidget(self.help_btn)
        layout.addWidget(self.settings_btn)
        layout.addWidget(self.ocr_btn)
        return header

    def _build_file_toolbar(self) -> QWidget:
        frame = QFrame()
        frame.setObjectName("Toolbar")
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(18, 8, 18, 8)
        layout.setSpacing(8)
        self.new_btn = QPushButton("新建")
        self.open_btn = QPushButton("打开")
        self.save_btn = QPushButton("保存")
        self.save_as_btn = QPushButton("另存为")
        self.file_actions = [self.new_btn, self.open_btn, self.save_btn, self.save_as_btn]
        for button in self.file_actions:
            layout.addWidget(button)
        layout.addSpacing(6)
        self.macro_name = QLineEdit()
        self.macro_name.setPlaceholderText("宏名称")
        self.macro_name.setMinimumWidth(240)
        self.macro_name.setMaximumWidth(380)
        layout.addWidget(QLabel("宏"))
        layout.addWidget(self.macro_name)
        self.file_label = QLabel("未保存")
        self.file_label.setObjectName("Muted")
        layout.addWidget(self.file_label)
        layout.addStretch(1)
        self.hotkey_hint = QLabel("")
        self.hotkey_hint.setObjectName("Muted")
        layout.addWidget(self.hotkey_hint)
        self.new_btn.clicked.connect(self._new_macro)
        self.open_btn.clicked.connect(self._open_macro)
        self.save_btn.clicked.connect(self._save_macro)
        self.save_as_btn.clicked.connect(self._save_macro_as)
        self.macro_name.editingFinished.connect(self._on_name_edited)
        return frame

    def _build_action_toolbar(self) -> QWidget:
        frame = QFrame()
        frame.setObjectName("Toolbar")
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(18, 10, 18, 10)
        layout.setSpacing(8)
        self.record_btn = QPushButton("●  开始录制")
        self.record_btn.setObjectName("Record")
        self.record_btn.setMinimumWidth(120)
        self.play_btn = QPushButton("▶  开始回放")
        self.play_btn.setObjectName("Primary")
        self.play_btn.setMinimumWidth(112)
        self.pause_btn = QPushButton("⏸  暂停")
        self.stop_btn = QPushButton("■  中止")
        self.stop_btn.setObjectName("Danger")
        for button in (self.record_btn, self.play_btn, self.pause_btn, self.stop_btn):
            button.setMinimumHeight(34)
            layout.addWidget(button)
        line = QFrame()
        line.setFrameShape(QFrame.Shape.VLine)
        line.setStyleSheet("color:#263b49;")
        layout.addWidget(line)
        layout.addWidget(QLabel("循环"))
        self.loop_combo = QComboBox()
        from ..models import LoopMode

        for mode in (LoopMode.COUNT, LoopMode.INFINITE, LoopMode.DURATION):
            self.loop_combo.addItem(mode.label, mode)
        self.loop_combo.setFixedWidth(108)
        layout.addWidget(self.loop_combo)
        self.count_spin = QSpinBox()
        self.count_spin.setRange(1, 999_999)
        self.count_spin.setSuffix(" 次")
        self.count_spin.setFixedWidth(96)
        layout.addWidget(self.count_spin)
        self.duration_spin = QDoubleSpinBox()
        self.duration_spin.setRange(0.1, 86_400.0)
        self.duration_spin.setSuffix(" 秒")
        self.duration_spin.setDecimals(1)
        self.duration_spin.setFixedWidth(106)
        layout.addWidget(self.duration_spin)
        self.record_move = QCheckBox("记录鼠标移动")
        layout.addWidget(self.record_move)
        layout.addStretch(1)
        self.steps_chip = QLabel("0 步")
        self.steps_chip.setObjectName("Badge")
        self.state_chip = QLabel("空闲")
        self.state_chip.setObjectName("Badge")
        layout.addWidget(self.steps_chip)
        layout.addWidget(self.state_chip)
        self.record_btn.clicked.connect(self._toggle_recording_button)
        self.play_btn.clicked.connect(self._start_playback)
        self.pause_btn.clicked.connect(self._toggle_pause_button)
        self.stop_btn.clicked.connect(self._stop_everything)
        self.loop_combo.currentIndexChanged.connect(self._on_loop_changed)
        self.count_spin.valueChanged.connect(self._on_loop_changed)
        self.duration_spin.valueChanged.connect(self._on_loop_changed)
        self.record_move.toggled.connect(self._on_record_move_toggled)
        return frame

    def _build_workspace(self) -> QWidget:
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)

        table_panel = QFrame()
        table_panel.setObjectName("Panel")
        table_layout = QVBoxLayout(table_panel)
        table_layout.setContentsMargins(12, 12, 12, 10)
        table_layout.setSpacing(8)
        header = QHBoxLayout()
        title = QLabel("操作步骤")
        title.setObjectName("SectionTitle")
        header.addWidget(title)
        self.table_hint = QLabel("双击单元格编辑 · 延迟单位为毫秒")
        self.table_hint.setObjectName("Muted")
        header.addWidget(self.table_hint)
        header.addStretch(1)
        self.insert_ocr_btn = QPushButton("＋ 插入截图 OCR 步骤")
        self.insert_ocr_btn.setObjectName("Ocr")
        self.insert_ocr_btn.setToolTip("录制中按 OCR 热键（默认 F7）会自动插入；也可手动插入")
        header.addWidget(self.insert_ocr_btn)
        table_layout.addLayout(header)

        self.model = MacroTableModel(self.macro.steps)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.SelectedClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.horizontalHeader().setHighlightSections(False)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setIconSize(QSize(44, 26))
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.setItemDelegateForColumn(COL_TYPE, TypeDelegate(self.table))
        self.table.setItemDelegateForColumn(COL_DELAY, SpinDelegate(0, 86_400_000, parent=self.table))
        self.table.setItemDelegateForColumn(COL_X, SpinDelegate(-100_000, 100_000, parent=self.table))
        self.table.setItemDelegateForColumn(COL_Y, SpinDelegate(-100_000, 100_000, parent=self.table))
        self.table.setItemDelegateForColumn(COL_TARGET, TargetDelegate(self.table))
        header_view = self.table.horizontalHeader()
        for column, width in (
            (0, 44),
            (1, 48),
            (2, 92),
            (3, 86),
            (4, 64),
            (5, 64),
            (6, 82),
            (7, 210),
        ):
            header_view.resizeSection(column, width)
            header_view.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
        header_view.setSectionResizeMode(COL_UI, QHeaderView.ResizeMode.Stretch)
        table_layout.addWidget(self.table, 1)

        self.candidate_strip = CandidateStrip()
        table_layout.addWidget(self.candidate_strip)

        footer = QHBoxLayout()
        self.selection_hint = QLabel("未选择步骤")
        self.selection_hint.setObjectName("Muted")
        footer.addWidget(self.selection_hint)
        footer.addStretch(1)
        self.delete_btn = QPushButton("删除选中")
        self.duplicate_btn = QPushButton("复制步骤")
        self.up_btn = QPushButton("↑ 上移")
        self.down_btn = QPushButton("↓ 下移")
        for button in (self.delete_btn, self.duplicate_btn, self.up_btn, self.down_btn):
            footer.addWidget(button)
        table_layout.addLayout(footer)
        splitter.addWidget(table_panel)

        detail_panel = QFrame()
        detail_panel.setObjectName("Panel")
        detail_panel.setMinimumWidth(450)
        detail_layout = QVBoxLayout(detail_panel)
        detail_layout.setContentsMargins(14, 12, 12, 10)
        self.detail = StepDetailPanel()
        detail_layout.addWidget(self.detail)
        splitter.addWidget(detail_panel)
        splitter.setSizes([870, 460])
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)

        self.insert_ocr_btn.clicked.connect(self._insert_ocr_step)
        self.candidate_strip.candidateSelected.connect(self._on_candidate_selected)
        self.candidate_strip.addScreenshotRequested.connect(self._capture_manual_candidate)
        self.candidate_strip.refreshRequested.connect(self._refresh_candidates)
        self.delete_btn.clicked.connect(self._delete_selected)
        self.duplicate_btn.clicked.connect(self._duplicate_current)
        self.up_btn.clicked.connect(lambda: self._move_current(-1))
        self.down_btn.clicked.connect(lambda: self._move_current(1))
        self.table.customContextMenuRequested.connect(self._table_context_menu)
        return splitter

    def _build_log_panel(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("Panel")
        panel.setMinimumHeight(95)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(4)
        header = QHBoxLayout()
        title = QLabel("运行日志")
        title.setObjectName("SectionTitle")
        self.log_count = QLabel("")
        self.log_count.setObjectName("Muted")
        header.addWidget(title)
        header.addWidget(self.log_count)
        header.addStretch(1)
        self.log_clear = QPushButton("清空")
        self.log_clear.setObjectName("Ghost")
        self.log_toggle = QPushButton("收起")
        self.log_toggle.setObjectName("Ghost")
        header.addWidget(self.log_clear)
        header.addWidget(self.log_toggle)
        layout.addLayout(header)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(2000)
        self.log_view.setPlaceholderText("录制、回放、OCR 与 UI 元素识别事件会显示在这里…")
        self.log_view.setMinimumHeight(55)
        layout.addWidget(self.log_view, 1)
        self.log_clear.clicked.connect(self.log_view.clear)
        self.log_toggle.clicked.connect(self._toggle_log)
        return panel

    def _build_statusbar(self) -> None:
        bar = QStatusBar()
        self.setStatusBar(bar)
        self.status_label = QLabel("就绪")
        bar.addWidget(self.status_label, 1)
        self.timing_label = QLabel("")
        self.timing_label.setObjectName("Muted")
        bar.addPermanentWidget(self.timing_label)
        version = QLabel(f"v{__version__}  ·  Win32 / UIA / Windows OCR")
        version.setObjectName("Muted")
        bar.addPermanentWidget(version)

    # ------------------------------------------------------------------
    # Engines and signals
    # ------------------------------------------------------------------

    def _create_engine_objects(self) -> None:
        recorder_callbacks = RecorderCallbacks(
            on_step=self.signals.recorderStep.emit,
            on_step_updated=self.signals.recorderUpdated.emit,
            on_status=self.signals.recorderStatus.emit,
            on_error=self.signals.recorderError.emit,
        )
        self.recorder = Recorder(recorder_callbacks)
        player_callbacks = PlayerCallbacks(
            on_state=self.signals.playerState.emit,
            on_started=self.signals.playerStarted.emit,
            on_step=self.signals.playerStep.emit,
            on_ocr=self.signals.playerOcr.emit,
            on_log=self.signals.playerLog.emit,
            on_finished=self.signals.playerFinished.emit,
        )
        self.player = Player(self.ocr_service, player_callbacks)
        self.hotkeys = GlobalHotkeys(self.signals.hotkey.emit)

    def _connect_signals(self) -> None:
        self.signals.recorderStep.connect(self._on_recorder_step)
        self.signals.recorderUpdated.connect(self._on_recorder_updated)
        self.signals.recorderStatus.connect(self._on_recorder_status)
        self.signals.recorderError.connect(self._on_recorder_error)
        self.signals.hotkey.connect(self._on_hotkey)
        self.signals.playerState.connect(self._on_player_state)
        self.signals.playerStarted.connect(self._on_player_started)
        self.signals.playerStep.connect(self._on_player_step)
        self.signals.playerOcr.connect(self._on_player_ocr)
        self.signals.playerLog.connect(self._append_log)
        self.signals.playerFinished.connect(self._on_player_finished)

        self.model.stepEdited.connect(self._on_step_edited)
        self.model.stepTypeChanged.connect(self._on_step_type_changed)
        self.model.structureChanged.connect(self._on_structure_changed)
        self.table.selectionModel().currentRowChanged.connect(self._on_current_row_changed)
        self.detail.changed.connect(self._on_detail_changed)
        self.detail.reidentifyRequested.connect(self._reidentify_step)
        self.detail.editOcrRequested.connect(self._edit_ocr_step)
        self.detail.keyCaptureRequested.connect(self._capture_key_for_step)
        self.detail.addOcrRequested.connect(self._insert_ocr_step)
        self.detail.deleteRequested.connect(self._delete_selected)
        self.detail.duplicateRequested.connect(self._duplicate_current)
        self.detail.moveUpRequested.connect(lambda: self._move_current(-1))
        self.detail.moveDownRequested.connect(lambda: self._move_current(1))
        self.settings_btn.clicked.connect(self._open_settings)
        self.help_btn.clicked.connect(self._show_help)
        self.ocr_btn.clicked.connect(self._invoke_ocr_hotkey)

    def _install_shortcuts(self) -> None:
        for standard, handler in (
            (QKeySequence.StandardKey.Save, self._save_macro),
            (QKeySequence.StandardKey.Open, self._open_macro),
            (QKeySequence.StandardKey.New, self._new_macro),
        ):
            shortcut = QShortcut(QKeySequence(standard), self)
            shortcut.activated.connect(handler)
        duplicate = QShortcut(QKeySequence("Ctrl+D"), self)
        duplicate.activated.connect(self._duplicate_current)
        delete = QShortcut(QKeySequence(Qt.Key.Key_Delete), self.table)
        delete.activated.connect(self._delete_selected)

    def _apply_config(self) -> None:
        self.record_move.setChecked(self.config.record_mouse_move)
        self._update_hotkey_hint()
        self._register_hotkeys()
        self.ocr_service.engine_preference = self.config.ocr_engine
        self.ocr_service.keep_history = self.config.ocr_keep_history
        self.ocr_service.normalize = self.config.ocr_normalize
        self.ocr_service.preprocess = self.config.ocr_preprocess

    def _register_hotkeys(self) -> list[str]:
        errors = self.hotkeys.start(
            {
                "record": self.config.hotkeys.record,
                "play": self.config.hotkeys.play,
                "pause": self.config.hotkeys.pause,
                "stop": self.config.hotkeys.stop,
                "ocr": self.config.hotkeys.ocr,
            }
        )
        if self.hotkeys.warnings:
            self._append_log("热键提示：" + "；".join(self.hotkeys.warnings))
        if errors:
            self._append_log("热键注册警告：" + "；".join(errors))
            self.status_label.setText("部分热键不可用，可在设置中修改")
        elif self.hotkeys.warnings:
            self.status_label.setText("热键已加载（个别组合使用轮询兜底）")
        return errors

    def _update_hotkey_hint(self) -> None:
        hk = self.config.hotkeys
        text = (
            f"{hk.record} 录制 · {hk.play} 开始/暂停 · {hk.pause} 暂停 · "
            f"{hk.ocr} 识字 · {hk.stop} 中止"
        )
        self.hotkey_hint.setText(text)
        if hasattr(self, "status_label"):
            self.statusBar().setToolTip(text)

    def _hotkey_vks(self) -> set[int]:
        vks: set[int] = set()
        for combo in (
            self.config.hotkeys.record,
            self.config.hotkeys.play,
            self.config.hotkeys.pause,
            self.config.hotkeys.stop,
            self.config.hotkeys.ocr,
        ):
            try:
                vks.add(parse_hotkey(combo).vk)
            except ValueError:
                pass
        return vks

    def _restore_last_macro_if_available(self) -> None:
        path = Path(self.config.last_macro_path) if self.config.last_macro_path else None
        if path and path.exists():
            try:
                macro = load_macro(path)
            except (OSError, ValueError) as exc:
                self._append_log(f"无法恢复上次宏：{exc}")
                return
            self._load_into_ui(macro, path)
            self._append_log(f"已恢复上次使用的宏：{path}")
        self._update_title()

    # ------------------------------------------------------------------
    # Macro sync / files
    # ------------------------------------------------------------------

    def _sync_macro_to_ui(self) -> None:
        self.macro_name.setText(self.macro.name)
        self._set_loop_controls()
        self._update_counts()
        self._update_title()

    def _set_loop_controls(self) -> None:
        index = self.loop_combo.findData(self.macro.loop_mode)
        self.loop_combo.blockSignals(True)
        self.loop_combo.setCurrentIndex(max(0, index))
        self.loop_combo.blockSignals(False)
        self.count_spin.blockSignals(True)
        self.count_spin.setValue(self.macro.loop_count)
        self.count_spin.blockSignals(False)
        self.duration_spin.blockSignals(True)
        self.duration_spin.setValue(self.macro.duration_seconds)
        self.duration_spin.blockSignals(False)
        self._sync_loop_control_state()

    def _sync_loop_control_state(self) -> None:
        from ..models import LoopMode

        mode = self.loop_combo.currentData()
        self.count_spin.setEnabled(mode == LoopMode.COUNT)
        self.duration_spin.setEnabled(mode == LoopMode.DURATION)
        if mode == LoopMode.COUNT:
            self.count_spin.setVisible(True)
            self.duration_spin.setVisible(False)
        elif mode == LoopMode.DURATION:
            self.count_spin.setVisible(False)
            self.duration_spin.setVisible(True)
        else:
            self.count_spin.setVisible(False)
            self.duration_spin.setVisible(False)

    def _on_loop_changed(self) -> None:
        from ..models import LoopMode

        mode = self.loop_combo.currentData()
        if mode is None:
            return
        # PySide may hand back a plain str for a StrEnum stored in QVariant.
        self.macro.loop_mode = LoopMode(str(mode))
        self.macro.loop_count = self.count_spin.value()
        self.macro.duration_seconds = self.duration_spin.value()
        self._sync_loop_control_state()
        self._mark_modified()

    def _on_record_move_toggled(self, checked: bool) -> None:
        self.config.record_mouse_move = checked
        self._save_config_quietly()

    def _on_name_edited(self) -> None:
        name = self.macro_name.text().strip()
        if name and name != self.macro.name:
            self.macro.name = name
            self._mark_modified()

    def _load_into_ui(self, macro: Macro, path: Path | None) -> None:
        self.macro = macro
        self._file_path = path
        self.model.set_steps(self.macro.steps)
        self.table.clearSelection()
        self.detail.clear()
        self.candidate_strip.set_step(None)
        self._modified = False
        self._sync_macro_to_ui()
        self._update_actions()
        self._update_selection_hint()
        self.status_label.setText(f"已载入 {path.name if path else '新宏'}")
        self.file_label.setText(path.name if path else "未保存")
        self.file_label.setToolTip(str(path) if path else "")
        self._update_title()

    def _new_macro(self) -> None:
        if not self._confirm_discard():
            return
        self._load_into_ui(
            Macro(
                loop_mode=self.config.default_loop_mode,
                loop_count=self.config.default_loop_count,
                duration_seconds=self.config.default_duration_seconds,
            ),
            None,
        )
        self._append_log("已新建宏")

    def _open_macro(self) -> None:
        if not self._confirm_discard():
            return
        start_dir = str(self._file_path.parent) if self._file_path else self.config.last_export_dir
        path, _ = QFileDialog.getOpenFileName(self, "打开 KeyLens 宏", start_dir, FILE_FILTER)
        if not path:
            return
        try:
            macro = load_macro(path)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "打开失败", str(exc))
            return
        file_path = Path(path)
        self._load_into_ui(macro, file_path)
        self.config.last_macro_path = str(file_path)
        self.config.last_export_dir = str(file_path.parent)
        self._save_config_quietly()
        self._append_log(f"已打开 {file_path}")

    def _save_macro(self) -> bool:
        self._on_name_edited()
        if self._file_path is None:
            return self._save_macro_as()
        return self._write_macro(self._file_path)

    def _save_macro_as(self) -> bool:
        self._on_name_edited()
        start_dir = str(self._file_path.parent) if self._file_path else self.config.last_export_dir
        suggested = self._file_path.name if self._file_path else f"{self.macro.name}{MACRO_EXTENSION}"
        path, _ = QFileDialog.getSaveFileName(
            self,
            "保存 KeyLens 宏",
            str(Path(start_dir) / suggested) if start_dir else suggested,
            FILE_FILTER,
        )
        if not path:
            return False
        file_path = Path(path)
        if file_path.suffix.lower() not in (".klmacro", ".json"):
            file_path = file_path.with_suffix(MACRO_EXTENSION)
        return self._write_macro(file_path)

    def _write_macro(self, path: Path) -> bool:
        try:
            saved_path = save_macro(self.macro, path)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "保存失败", str(exc))
            return False
        self._file_path = saved_path
        self._modified = False
        self.file_label.setText(saved_path.name)
        self.file_label.setToolTip(str(saved_path))
        self.config.last_macro_path = str(saved_path)
        self.config.last_export_dir = str(saved_path.parent)
        self._save_config_quietly()
        self._update_title()
        self.status_label.setText(f"已保存 {saved_path.name}")
        self._append_log(f"已保存 {saved_path}")
        return True

    def _confirm_discard(self) -> bool:
        if not self._modified:
            return True
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("尚未保存")
        box.setText(f"“{self.macro.name}”有未保存的修改。")
        box.setInformativeText("是否先保存再继续？")
        save = box.addButton("保存", QMessageBox.ButtonRole.AcceptRole)
        discard = box.addButton("不保存", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(save)
        box.exec()
        clicked = box.clickedButton()
        if clicked is save:
            return self._save_macro()
        if clicked is discard:
            return True
        return False

    def _mark_modified(self) -> None:
        if not self._modified:
            self._modified = True
            self._update_title()

    def _update_title(self) -> None:
        star = " *" if self._modified else ""
        self.setWindowTitle(f"{self.macro.name}{star} · KeyLens 键镜")

    def _save_config_quietly(self) -> None:
        try:
            self.config.save()
        except OSError as exc:
            log.warning("Could not save config: %s", exc)

    # ------------------------------------------------------------------
    # Table interactions
    # ------------------------------------------------------------------

    def _current_row(self) -> int:
        index = self.table.currentIndex()
        return index.row() if index.isValid() else -1

    def _current_step(self) -> MacroStep | None:
        row = self._current_row()
        if 0 <= row < len(self.macro.steps):
            return self.macro.steps[row]
        return None

    def _on_current_row_changed(self, current, previous) -> None:  # noqa: ANN001
        row = current.row() if current.isValid() else -1
        step = self.macro.steps[row] if 0 <= row < len(self.macro.steps) else None
        self.detail.set_step(step, row)
        self.candidate_strip.set_step(step, self._can_edit())
        if step is not None:
            self.detail.up_btn.setEnabled(row > 0)
            self.detail.down_btn.setEnabled(row < len(self.macro.steps) - 1)
            self.selection_hint.setText(f"已选择第 {row + 1} 步 · {step.type.label}")
            self.up_btn.setEnabled(row > 0)
            self.down_btn.setEnabled(row < len(self.macro.steps) - 1)
        else:
            self._update_selection_hint()

    def _on_detail_changed(self) -> None:
        step = self.detail._step
        if step is None:
            return
        self.macro.renumber()
        self.model.refresh_step(step)
        self.candidate_strip.set_step(step, self._can_edit())
        self._mark_modified()
        self._update_counts()

    def _on_step_edited(self, row: int) -> None:
        self.macro.renumber()
        self._mark_modified()
        self._update_counts()
        if row == self._current_row() and 0 <= row < len(self.macro.steps):
            self._update_selection_hint()
            self.candidate_strip.set_step(self.macro.steps[row], self._can_edit())

    def _on_step_type_changed(self, row: int) -> None:
        if 0 <= row < len(self.macro.steps):
            step = self.macro.steps[row]
            self.detail.set_step(step, row)
            self.candidate_strip.set_step(step, self._can_edit())
            self.table.selectRow(row)

    def _on_structure_changed(self) -> None:
        self._mark_modified()
        self._update_counts()
        self._update_selection_hint()
        self.macro.renumber()

    def _update_counts(self) -> None:
        total = len(self.macro.steps)
        enabled = len(self.macro.enabled_steps)
        total_ms = self.macro.total_delay_ms
        self.steps_chip.setText(f"{enabled}/{total} 步" if enabled != total else f"{total} 步")
        self.timing_label.setText(f"单轮间隔合计 {total_ms:,} ms")
        self.log_count.setText(f"{total} 步")

    def _update_selection_hint(self) -> None:
        row = self._current_row()
        count = len(self.table.selectionModel().selectedRows()) if self.table.selectionModel() else 0
        if count > 1:
            self.selection_hint.setText(f"已选择 {count} 步")
        elif row >= 0:
            self.selection_hint.setText(f"已选择第 {row + 1} 步")
        else:
            self.selection_hint.setText("未选择步骤")
        has = row >= 0
        for button in (self.delete_btn, self.duplicate_btn, self.up_btn, self.down_btn):
            button.setEnabled(has and self._can_edit())

    def _delete_selected(self) -> None:
        if not self._can_edit():
            return
        rows = [index.row() for index in self.table.selectionModel().selectedRows()]
        if not rows:
            return
        if len(rows) > 1:
            answer = QMessageBox.question(
                self,
                "删除步骤",
                f"确定删除选中的 {len(rows)} 个步骤？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        next_row = min(rows)
        self.model.remove_rows(rows)
        if self.macro.steps:
            self.table.selectRow(min(next_row, len(self.macro.steps) - 1))
        else:
            self.detail.clear()
            self.candidate_strip.set_step(None)
        self._append_log(f"删除 {len(rows)} 个步骤")
        self._mark_modified()

    def _duplicate_current(self) -> None:
        if not self._can_edit():
            return
        row = self._current_row()
        if row < 0:
            return
        clone = self.macro.steps[row].clone()
        clone.id = new_id()
        self.model.insert_step(row + 1, clone)
        self.table.selectRow(row + 1)
        self._append_log("已复制步骤")

    def _move_current(self, delta: int) -> None:
        if not self._can_edit():
            return
        row = self._current_row()
        if row < 0:
            return
        new_row = self.model.move_row(row, delta)
        if new_row != row:
            self.table.selectRow(new_row)
            self._mark_modified()

    def _table_context_menu(self, pos) -> None:  # noqa: ANN001
        from PySide6.QtWidgets import QMenu

        index = self.table.indexAt(pos)
        if not index.isValid():
            return
        self.table.selectRow(index.row())
        menu = QMenu(self)
        menu.addAction("复制步骤", self._duplicate_current)
        menu.addAction("插入截图 OCR 步骤", self._insert_ocr_step)
        menu.addSeparator()
        menu.addAction("上移", lambda: self._move_current(-1))
        menu.addAction("下移", lambda: self._move_current(1))
        menu.addSeparator()
        menu.addAction("删除", self._delete_selected)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------------
    # OCR steps
    # ------------------------------------------------------------------

    def _default_ocr_config(self) -> OCRStepConfig:
        return OCRStepConfig(
            region_kind=OCRRegionKind.RECT if self._last_ocr_rect() else OCRRegionKind.FULL,
            rect=self._last_ocr_rect() or Rect(),
            language=self.config.ocr_language,
            copy_to_clipboard=True,
            log_result=True,
            normalize_text=self.config.ocr_normalize,
            preprocess=self.config.ocr_preprocess,
        )

    def _last_ocr_rect(self) -> Rect | None:
        return getattr(self, "_recent_ocr_rect", None)

    def _insert_ocr_step(self) -> None:
        if not self._can_edit():
            return
        dialog = OcrStepDialog(self._default_ocr_config(), self)
        if dialog.exec() != OcrStepDialog.DialogCode.Accepted:
            return
        config = dialog.result_config()
        if config.region_kind == OCRRegionKind.RECT and not config.rect.is_empty:
            self._recent_ocr_rect = config.rect
        row = self._current_row()
        insert_at = row + 1 if row >= 0 else len(self.macro.steps)
        step = MacroStep(type=StepType.OCR, delay_ms=300, ocr=copy.deepcopy(config))
        step.timestamp_ms = sum(s.delay_ms for s in self.macro.steps[:insert_at]) + step.delay_ms
        self.model.insert_step(insert_at, step)
        self.table.selectRow(insert_at)
        self.status_label.setText("已插入截图 OCR 步骤")
        self._append_log(f"插入 OCR 步骤：{config.region_summary()} · {config.language}")
        self._mark_modified()

    def _edit_ocr_step(self, step: MacroStep) -> None:
        if not self._can_edit() or step.type != StepType.OCR:
            return
        config = step.ocr or self._default_ocr_config()
        dialog = OcrStepDialog(config, self)
        if dialog.exec() != OcrStepDialog.DialogCode.Accepted:
            return
        step.ocr = dialog.result_config()
        if step.ocr.region_kind == OCRRegionKind.RECT and not step.ocr.rect.is_empty:
            self._recent_ocr_rect = step.ocr.rect
        self.model.refresh_step(step)
        self.detail.set_step(step, self.model.row_of(step))
        self._mark_modified()
        self._append_log("已更新 OCR 步骤参数")

    # ------------------------------------------------------------------
    # UI Automation
    # ------------------------------------------------------------------

    def _capture_key_for_step(self, step: MacroStep) -> None:
        if not self._can_edit() or step.type not in (StepType.KEY_DOWN, StepType.KEY_UP):
            return
        from .key_capture import KeyCaptureDialog

        self.hotkeys.stop()
        try:
            dialog = KeyCaptureDialog(self, initial=step.key_name or "")
            if dialog.exec() != KeyCaptureDialog.DialogCode.Accepted:
                return
            captured = dialog.result_key()
            if captured is None:
                return
            vk, scan, extended, name = captured
            step.vk = vk
            step.scan = scan
            step.extended = extended
            step.key_name = name
            self.model.refresh_step(step)
            self.detail.set_step(step, self.model.row_of(step))
            self._mark_modified()
            self._append_log(f"键盘步骤改为 {name} (VK 0x{vk:02X}, Scan 0x{scan:02X})")
        finally:
            self._register_hotkeys()

    def _get_uia(self) -> UIAAutomation:
        if self._uia is None:
            self._uia = UIAAutomation()
        return self._uia

    def _on_candidate_selected(self, candidate: UICandidate | None) -> None:
        step = self._current_step()
        if step is None or not step.is_click or not self._can_edit():
            return
        if candidate is None:
            step.selected_candidate_id = ""
            step.target_mode = TargetMode.COORDINATE
            self._append_log("点击目标改为原始坐标")
        else:
            step.selected_candidate_id = candidate.id
            if candidate.info is not None:
                step.ui = candidate.info
            if candidate.source == "uia" and is_reliable_element_target(candidate.info):
                step.target_mode = TargetMode.ELEMENT
                self._append_log(f"点击目标选择 UI 元素：{candidate.display_label}")
            else:
                step.target_mode = TargetMode.IMAGE
                self._append_log(f"点击目标选择截图匹配：{candidate.display_label}")
        self.model.refresh_step(step)
        row = self.model.row_of(step)
        self.detail.set_step(step, row)
        self.candidate_strip.set_step(step, self._can_edit())
        self._mark_modified()

    def _capture_manual_candidate(self) -> None:
        step = self._current_step()
        if step is None or not step.is_click or not self._can_edit():
            return
        self.hide()
        QApplication.processEvents()
        time.sleep(0.12)
        rect: Rect | None = None
        image = None
        try:
            rect = RegionSelector().select()
            if rect is not None:
                image = capture_region(rect)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "截图添加失败", str(exc))
        finally:
            self.show()
            self.raise_()
            self.activateWindow()
        if rect is None or image is None:
            return
        if rect.width > 800 or rect.height > 600:
            QMessageBox.information(
                self,
                "目标区域较大",
                "截图目标区域较大，回放匹配会变慢。建议只框选图标/按钮本身。",
            )
        candidate = manual_candidate(image, rect)
        step.candidates.append(candidate)
        step.selected_candidate_id = candidate.id
        step.target_mode = TargetMode.IMAGE
        self.model.refresh_step(step)
        self.detail.set_step(step, self.model.row_of(step))
        self.candidate_strip.set_step(step, True)
        self._mark_modified()
        self._append_log(f"已添加手动截图目标：({rect.x},{rect.y}) {rect.width}×{rect.height}")

    def _refresh_candidates(self) -> None:
        step = self._current_step()
        if step is None or not step.is_click or not self._can_edit():
            return
        if step.x is None or step.y is None:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            QApplication.processEvents()
            snapshot = capture_click_snapshot(step.x, step.y)
            infos = self._get_uia().candidates_at_point(step.x, step.y)
            manual = [candidate for candidate in step.candidates if candidate.source == "manual"]
            fresh = []
            if snapshot is not None:
                for info in infos:
                    candidate = candidate_from_info(snapshot, info)
                    if candidate is not None:
                        fresh.append(candidate)
            selected = step.selected_candidate_id
            step.candidates = fresh + manual
            if selected and not any(item.id == selected for item in step.candidates):
                step.selected_candidate_id = ""
                step.target_mode = TargetMode.COORDINATE
            if infos:
                step.ui = infos[0]
        finally:
            QApplication.restoreOverrideCursor()
        self.model.refresh_step(step)
        self.detail.set_step(step, self.model.row_of(step))
        self.candidate_strip.set_step(step, True)
        self._mark_modified()
        self._append_log(f"重新识别完成：{len(fresh)} 个 UIA 候选")

    def _reidentify_step(self, step: MacroStep) -> None:
        if not self._can_edit() or step.type != StepType.CLICK:
            return
        if step.x is None or step.y is None:
            QMessageBox.warning(self, "无法识别", "该步骤没有可用的屏幕坐标。")
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            QApplication.processEvents()
            info = self._get_uia().identify_at_point(step.x, step.y)
        finally:
            QApplication.restoreOverrideCursor()
        step.ui = info
        if info and is_reliable_element_target(info):
            step.target_mode = TargetMode.ELEMENT
            self.status_label.setText(f"已识别 {info.display_name}")
            self._append_log(
                f"UIA：{info.display_name} · {info.automation_id or '无 AutomationId'} · "
                f"窗口「{info.window_title}」"
            )
        else:
            step.target_mode = TargetMode.COORDINATE
            if info and info.identified:
                self.status_label.setText(f"识别到容器元素 {info.display_name}，已保持坐标点击")
                self._append_log(
                    f"UIA：识别到 {info.display_name}，但容器元素默认按坐标执行；可在右侧手动切换。"
                )
            else:
                self.status_label.setText("未识别到 UI 元素，已保持坐标点击")
                self._append_log("UIA：该坐标未识别到可用元素（可能是自绘控件/游戏画面）")
        self.model.refresh_step(step)
        self.detail.set_step(step, self.model.row_of(step))
        self._mark_modified()

    # ------------------------------------------------------------------
    # Recording
    # ------------------------------------------------------------------

    def _toggle_recording_button(self) -> None:
        if self.recorder.recording:
            self._stop_recording()
        else:
            self._start_recording(from_hotkey=False)

    def _start_recording(self, *, from_hotkey: bool) -> None:
        if self.player.running:
            self.status_label.setText("回放进行中，无法同时录制")
            return
        if self.recorder.recording:
            return
        replace = True
        if self.macro.steps and not from_hotkey:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Question)
            box.setWindowTitle("开始录制")
            box.setText(f"当前宏已有 {len(self.macro.steps)} 个步骤。")
            box.setInformativeText("新录制的操作要替换现有步骤，还是追加到末尾？")
            replace_button = box.addButton("替换并录制", QMessageBox.ButtonRole.AcceptRole)
            append_button = box.addButton("追加录制", QMessageBox.ButtonRole.ActionRole)
            box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(replace_button)
            box.exec()
            if box.clickedButton() is append_button:
                replace = False
            elif box.clickedButton() is not replace_button:
                return
        elif self.macro.steps and from_hotkey:
            # Never destroy data because a global key was pressed; append.
            replace = False

        if replace:
            self.macro.steps.clear()
            self.model.set_steps(self.macro.steps)
            self.detail.clear()
        if self._ocr_dialog is not None and self._ocr_dialog.isVisible():
            self._ocr_dialog.hide()
        self._recording_append = not replace
        self._recording_main_hidden = False
        self.recorder.configure(
            record_mouse_move=self.config.record_mouse_move,
            mouse_move_interval_ms=self.config.mouse_move_interval_ms,
            exclude_vks=self._hotkey_vks(),
        )
        if not self.recorder.start():
            QMessageBox.warning(self, "录制失败", "无法安装全局键鼠钩子。请尝试以管理员身份运行。")
            return
        self._set_recording_ui(True)
        self.status_pill.start_recording()
        self.status_pill.set_detail("切换到目标窗口操作 · F12 停止")
        self._append_log("开始录制（全局钩子已启用）")
        self.status_label.setText("录制中：操作目标程序，按 F12 或停止按钮结束")

    def _stop_recording(self) -> None:
        if not self.recorder.recording:
            return
        steps = self.recorder.stop()
        # Qt signals from the hook thread are queued.  Reconcile by id before
        # the user can close/save, so the last few events are never lost just
        # because the event loop has not delivered them yet.
        known = {step.id for step in self.macro.steps}
        for step in steps:
            if step.id not in known:
                self.model.insert_step(len(self.macro.steps), step)
                known.add(step.id)
        self._set_recording_ui(False)
        self.status_pill.finish("录制结束")
        if self._recording_main_hidden:
            self._recording_main_hidden = False
            self.showNormal()
            self.raise_()
        self._append_log(f"录制结束，共 {len(steps)} 步")
        self.status_label.setText(f"录制结束，新增 {len(steps)} 步")
        self._mark_modified()
        self._update_counts()
        if self.macro.steps:
            self.table.scrollToBottom()
            self.table.selectRow(len(self.macro.steps) - 1)

    def _set_recording_ui(self, recording: bool) -> None:
        self.record_btn.setProperty("recording", recording)
        self.record_btn.style().unpolish(self.record_btn)
        self.record_btn.style().polish(self.record_btn)
        self.record_btn.setText("■  停止录制 (F8)" if recording else "●  开始录制")
        self.model.set_editable(not recording and not self.player.running)
        if self._current_step() is not None:
            self.candidate_strip.set_step(self._current_step(), self._can_edit())
        for widget in (
            self.new_btn,
            self.open_btn,
            self.play_btn,
            self.insert_ocr_btn,
            self.delete_btn,
            self.duplicate_btn,
        ):
            widget.setEnabled(not recording)
        self.stop_btn.setEnabled(recording or self.player.running)
        self.pause_btn.setEnabled(self.player.running)
        self.loop_combo.setEnabled(not recording)
        self.count_spin.setEnabled(not recording and self._loop_mode_is_count())
        self.duration_spin.setEnabled(not recording and self._loop_mode_is_duration())
        self.record_move.setEnabled(not recording)
        self.state_chip.setText("录制中" if recording else "空闲")
        self.state_chip.setStyleSheet(
            f"background:#3a2a16;color:{AMBER};border:1px solid #6b4a29;border-radius:9px;padding:2px 9px;"
            if recording
            else ""
        )
        if not recording:
            self._update_actions()

    def _on_recorder_step(self, step: MacroStep) -> None:
        existing_row = self.model.row_of(step)
        if existing_row >= 0:
            self.model.refresh_step(step)
            return
        row = len(self.macro.steps)
        self.model.insert_step(row, step)
        self.table.scrollTo(self.model.index(row, 0))
        self._mark_modified()
        self._update_counts()
        text = step.type.label
        if step.is_click:
            text += f" ({step.x},{step.y})"
        elif step.type in (StepType.KEY_DOWN, StepType.KEY_UP):
            text += f" {step.key_name}"
        self.status_label.setText(f"录制中 · 已捕获 {row + 1} 步 · {text}")

    def _on_recorder_updated(self, step: MacroStep) -> None:
        self.model.refresh_step(step)
        row = self.model.row_of(step)
        if row == self._current_row():
            self.detail.set_step(step, row)
            self.candidate_strip.set_step(step, self._can_edit())
        if step.has_ui_target:
            self._append_log(
                f"UIA 点击 ({step.x},{step.y}) 主候选：{step.ui.display_name} · "
                f"{step.ui.automation_id or '无 AutomationId'}"
            )
        else:
            self._append_log(f"点击 ({step.x},{step.y}) 未识别到 UI 元素，保留坐标点击")
        if step.candidates:
            self._append_log(f"已生成 {len(step.candidates)} 个点击目标候选截图，等待用户选择")

    def _on_recorder_status(self, text: str) -> None:
        if text == "录音中":
            self.state_chip.setText("录制中")
        elif text == "录制结束":
            self.state_chip.setText("空闲")

    def _on_recorder_error(self, text: str) -> None:
        self._append_log("录制错误：" + text)
        QMessageBox.critical(self, "录制错误", text)
        self._set_recording_ui(False)

    # ------------------------------------------------------------------
    # Playback
    # ------------------------------------------------------------------

    def _validate_before_play(self) -> list[str]:
        problems = []
        if not self.macro.enabled_steps:
            problems.append("没有启用的步骤")
        for index, step in enumerate(self.macro.steps):
            if not step.enabled:
                continue
            number = index + 1
            if step.is_click:
                if step.effective_target_mode == TargetMode.ELEMENT and not step.can_use_element:
                    step.target_mode = TargetMode.COORDINATE
                if step.effective_target_mode == TargetMode.IMAGE and not step.can_use_image:
                    step.target_mode = TargetMode.COORDINATE
                if step.effective_target_mode == TargetMode.COORDINATE and (step.x is None or step.y is None):
                    problems.append(f"第 {number} 步点击缺少坐标")
            elif step.type in (StepType.KEY_DOWN, StepType.KEY_UP) and step.vk is None:
                problems.append(f"第 {number} 步键盘事件缺少键码")
            elif step.type in (StepType.WHEEL, StepType.MOVE) and (step.x is None or step.y is None):
                problems.append(f"第 {number} 步缺少坐标")
            elif step.type == StepType.OCR:
                if step.ocr and step.ocr.region_kind == OCRRegionKind.RECT and step.ocr.rect.is_empty:
                    problems.append(f"第 {number} 步 OCR 固定区域为空")
        return problems

    def _playback_options(self) -> PlaybackOptions:
        from ..models import LoopMode

        mode = self.loop_combo.currentData() or LoopMode.COUNT
        return PlaybackOptions(
            loop_mode=LoopMode(str(mode)),
            loop_count=self.count_spin.value(),
            duration_seconds=self.duration_spin.value(),
            element_miss_policy=self.config.element_miss_policy,
            image_match_threshold=self.config.image_match_threshold,
        )

    def _start_playback(self) -> None:
        from ..models import LoopMode

        if self.recorder.recording:
            self._stop_recording()
        if self.player.running:
            if self.player.state == PlayerState.PAUSED:
                self.player.resume()
            return
        problems = self._validate_before_play()
        if problems:
            QMessageBox.warning(self, "无法回放", "\n".join(problems[:8]))
            return
        if self._ocr_dialog is not None and self._ocr_dialog.isVisible():
            self._ocr_dialog.hide()
        self._on_name_edited()
        self.ocr_service.engine_preference = self.config.ocr_engine
        self.ocr_service.keep_history = self.config.ocr_keep_history
        self.ocr_service.normalize = self.config.ocr_normalize
        self.ocr_service.preprocess = self.config.ocr_preprocess
        mode = self.loop_combo.currentData() or LoopMode.COUNT
        try:
            mode = LoopMode(str(mode))
        except ValueError:
            mode = LoopMode.COUNT
        if mode == LoopMode.INFINITE:
            answer = QMessageBox.question(
                self,
                "无限循环",
                f"将以无限循环方式回放，直到按下 {self.config.hotkeys.stop} 或点击中止。\n是否开始？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        if not self.player.start(self.macro, self._playback_options()):
            return
        self._set_playback_ui(True)
        self.status_pill.start_playing()
        self.status_pill.set_detail(f"F12 中止 · {mode.label}")
        self._append_log(
            f"开始回放：{mode.label} · {len(self.macro.enabled_steps)} 步 · "
            f"最大延迟目标 ≤20ms"
        )
        self.status_label.setText("回放中…")
        self._auto_minimized = False
        if self.config.minimize_on_play:
            QTimer.singleShot(220, self._minimize_for_playback)

    def _minimize_for_playback(self) -> None:
        if self.player.running:
            self._auto_minimized = True
            self.showMinimized()

    def _toggle_pause_button(self) -> None:
        if not self.player.running:
            return
        self.player.toggle_pause()

    def _stop_everything(self) -> None:
        if self._active_selector is not None:
            self._active_selector.finish(None)
        was_active = self.recorder.recording or self.player.running
        if self.recorder.recording:
            self._stop_recording()
        if self.player.running:
            self.player.stop("手动中止")
            self._append_log("请求中止回放")
        if not was_active:
            self.status_label.setText("当前没有正在进行的录制或回放")

    def _set_playback_ui(self, playing: bool) -> None:
        self.play_btn.setEnabled(not playing)
        self.pause_btn.setEnabled(playing)
        self.stop_btn.setEnabled(playing)
        self.record_btn.setEnabled(not playing)
        for widget in (self.new_btn, self.open_btn, self.insert_ocr_btn, self.loop_combo):
            widget.setEnabled(not playing)
        self.count_spin.setEnabled(not playing and self._loop_mode_is_count())
        self.duration_spin.setEnabled(not playing and self._loop_mode_is_duration())
        self.model.set_editable(not playing)
        if self._current_step() is not None:
            self.candidate_strip.set_step(self._current_step(), not playing)
        if playing:
            self.state_chip.setText("回放中")
            self.state_chip.setStyleSheet(
                f"background:#10312c;color:{ACCENT};border:1px solid #245b54;border-radius:9px;padding:2px 9px;"
            )
        else:
            self.pause_btn.setText("⏸  暂停")
            self.state_chip.setText("空闲")
            self.state_chip.setStyleSheet("")
            self._update_actions()

    def _on_player_started(self, report: PlaybackReport) -> None:
        pass

    def _on_player_state(self, state: PlayerState) -> None:
        if state == PlayerState.PAUSED:
            self.pause_btn.setText("▶  继续")
            self.state_chip.setText("已暂停")
            self.status_label.setText("回放已暂停（F9/F10 继续）")
            self.status_pill.set_detail("已暂停 · F9 继续")
        elif state == PlayerState.STOPPING:
            self.stop_btn.setEnabled(False)
            self.status_label.setText("正在停止…")
        elif state == PlayerState.PLAYING:
            self.pause_btn.setText("⏸  暂停")
            self.state_chip.setText("回放中")
            self.status_label.setText("回放中…")
            self.status_pill.set_detail("F12 中止")
        elif state == PlayerState.IDLE:
            if not self._closing:
                self._set_playback_ui(False)

    def _on_player_step(self, step: MacroStep, index: int, total: int) -> None:
        label = step.type.label
        if step.is_click:
            label += f" ({step.x},{step.y})"
        elif step.type in (StepType.KEY_DOWN, StepType.KEY_UP):
            label += f" {step.key_name}"
        self.status_label.setText(f"回放中 · 第 {index}/{total} 步 · {label}")
        if self.player.state != PlayerState.PAUSED:
            self.status_pill.set_detail(f"第 {index}/{total} 步 · {label}")

    def _on_player_ocr(self, step: MacroStep, result) -> None:  # noqa: ANN001
        preview = " ".join(result.text.split())
        if len(preview) > 120:
            preview = preview[:120] + "…"
        self._append_log(f"回放 OCR：{preview or '(空)'}")

    def _on_player_finished(self, report: PlaybackReport) -> None:
        self._set_playback_ui(False)
        self.status_label.setText(report.summary())
        self.status_pill.finish(report.summary())
        self._append_log("回放结束：" + report.summary())
        for warning in report.warnings[:6]:
            self._append_log("提示：" + warning)
        for error in report.errors:
            self._append_log("错误：" + error)
        if self._auto_minimized:
            self._auto_minimized = False
            self.showNormal()
            self.raise_()
            self.activateWindow()
        if report.errors:
            QMessageBox.warning(self, "回放结束", "\n".join(report.errors[:8]))
        self._update_actions()

    # ------------------------------------------------------------------
    # Hotkeys / settings / OCR
    # ------------------------------------------------------------------

    def _on_hotkey(self, action: str) -> None:
        if self._closing:
            return
        if action == "stop":
            self._stop_everything()
        elif action == "record":
            if self.recorder.recording:
                self._stop_recording()
            else:
                self._start_recording(from_hotkey=True)
        elif action == "play":
            if self.player.running:
                self.player.toggle_pause()
            else:
                self._start_playback()
        elif action == "pause":
            if self.player.running:
                self.player.toggle_pause()
        elif action == "ocr":
            self._invoke_ocr_hotkey()

    def _invoke_ocr_hotkey(self) -> None:
        if self._ocr_capture_active:
            return
        if self.player.running:
            self.status_label.setText("回放中不支持截图识字；请先中止回放")
            return
        if self.recorder.recording:
            self._record_ocr_step_from_hotkey()
        else:
            self._open_ocr_dialog()

    def _record_ocr_step_from_hotkey(self) -> None:
        self._ocr_capture_active = True
        trigger_ns = time.perf_counter_ns()
        self.recorder.suspend_clock()
        previous_hwnd = get_foreground_hwnd()
        was_visible = self.isVisible() and not self.isMinimized()
        pill_was_visible = self.status_pill.isVisible()
        if was_visible:
            # Keep KeyLens out of the selected screenshot and out of the
            # foreground while the target application stays put.
            self.hide()
            self._recording_main_hidden = True
        if pill_was_visible:
            self.status_pill.hide()
        rect: Rect | None = None
        image = None
        selector = RegionSelector()
        self._active_selector = selector
        try:
            rect = selector.select()
            if rect is not None:
                image = capture_region(rect)
            if rect is not None and image is not None and self.recorder.recording:
                config = OCRStepConfig(
                    region_kind=OCRRegionKind.RECT,
                    rect=rect,
                    language=self.config.ocr_language,
                    copy_to_clipboard=True,
                    log_result=True,
                    normalize_text=self.config.ocr_normalize,
                    preprocess=self.config.ocr_preprocess,
                )
                step = self.recorder.add_ocr_step(config, trigger_ns)
                if step is not None:
                    self._start_recorded_ocr(step, image, config)
                    self.status_label.setText("已插入 OCR 步骤，正在识别并写入剪贴板…")
            elif rect is None:
                self.status_label.setText("已取消截图识字")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "截图识字失败", str(exc))
        finally:
            self._active_selector = None
            self.recorder.resume_clock()
            self._ocr_capture_active = False
            if self.recorder.recording and pill_was_visible:
                self.status_pill.show()
                self.status_pill.set_detail("切换到目标窗口操作 · F12 停止")
            if previous_hwnd:
                set_foreground_window(previous_hwnd)
            if not self.recorder.recording and self._recording_main_hidden:
                self._recording_main_hidden = False
                self.showNormal()
                self.raise_()

    def _start_recorded_ocr(self, step: MacroStep, image, config: OCRStepConfig) -> None:
        def task() -> OCRResult:
            return self.ocr_service.recognize_image(
                image,
                language=config.language,
                preprocess=config.preprocess,
                normalize=config.normalize_text,
                save_history=False,
                source="录制 OCR",
                region=config.region_summary(),
            )

        worker = OcrTask(task, self)
        worker.succeeded.connect(
            lambda result, target=step, cfg=config: self._on_recorded_ocr_success(target, result, cfg)
        )
        worker.failed.connect(
            lambda message, target=step: self._on_recorded_ocr_failure(target, message)
        )
        worker.finished.connect(lambda task_obj=worker: self._cleanup_ocr_task(task_obj))
        self._ocr_tasks.append(worker)
        worker.start()

    def _on_recorded_ocr_success(self, step: MacroStep, result: OCRResult, config: OCRStepConfig) -> None:
        if config.copy_to_clipboard and result.text:
            try:
                self.ocr_service.copy_to_clipboard(result.text)
            except OSError as exc:
                self._append_log(f"OCR 写剪贴板失败：{exc}")
        preview = " ".join(result.text.split())
        if len(preview) > 120:
            preview = preview[:120] + "…"
        if not step.note:
            step.note = f"OCR: {preview}" if preview else "OCR: (空)"
        row = self.model.row_of(step)
        if row >= 0:
            self.model.refresh_step(step)
            if row == self._current_row():
                self.detail.set_step(step, row)
        self._append_log(f"录制 OCR 完成：{preview or '(空)'}")
        self.status_label.setText(
            f"OCR 已识别 {result.line_count} 行"
            + ("，已写入剪贴板" if config.copy_to_clipboard else "")
        )
        if self.recorder.recording:
            self.status_pill.set_detail(f"OCR: {preview[:34]}")
            QTimer.singleShot(2600, lambda: self._restore_recording_pill())

    def _on_recorded_ocr_failure(self, step: MacroStep, message: str) -> None:
        if not step.note:
            step.note = "OCR 失败：" + message
        row = self.model.row_of(step)
        if row >= 0:
            self.model.refresh_step(step)
        self._append_log("录制 OCR 失败：" + message)
        self.status_label.setText("OCR 失败：" + message)

    def _restore_recording_pill(self) -> None:
        if self.recorder.recording:
            self.status_pill.set_detail("切换到目标窗口操作 · F12 停止")

    def _cleanup_ocr_task(self, task: OcrTask) -> None:
        if task in self._ocr_tasks:
            self._ocr_tasks.remove(task)
        task.deleteLater()


    def _open_settings(self) -> None:
        if self.recorder.recording or self.player.running:
            self.status_label.setText("请先停止录制/回放再修改设置")
            return
        # While editing a hotkey the capture field must not also trigger the
        # currently registered global action.
        self.hotkeys.stop()
        dialog = SettingsDialog(self.config, self)
        if dialog.exec() != SettingsDialog.DialogCode.Accepted:
            self._register_hotkeys()
            return
        self.config = dialog.result_config()
        self._save_config_quietly()
        self._update_hotkey_hint()
        self.record_move.setChecked(self.config.record_mouse_move)
        errors = self._register_hotkeys()
        self.ocr_service.engine_preference = self.config.ocr_engine
        self.ocr_service.keep_history = self.config.ocr_keep_history
        self.ocr_service.normalize = self.config.ocr_normalize
        self.ocr_service.preprocess = self.config.ocr_preprocess
        if self._ocr_dialog is not None:
            self._ocr_dialog.config = self.config
            self._ocr_dialog._load_config()
        if self.hotkeys.warnings:
            self._append_log("热键提示：" + "；".join(self.hotkeys.warnings))
        if errors:
            QMessageBox.warning(self, "热键未完全生效", "\n".join(errors))
        else:
            self.status_label.setText("设置已保存，全局热键已更新")
        self._append_log("设置已更新")

    def _open_ocr_dialog(self) -> None:
        if self._ocr_dialog is None:
            self._ocr_dialog = OcrDialog(self.ocr_service, self.config, self)
        else:
            self._ocr_dialog.config = self.config
        if self.isMinimized():
            self.showNormal()
        self._ocr_dialog.show()
        self._ocr_dialog.raise_()
        self._ocr_dialog.activateWindow()
        self._ocr_dialog._refresh_history()

    def _show_help(self) -> None:
        QMessageBox.information(
            self,
            "KeyLens 使用说明",
            "<b>典型流程</b><br>"
            "1. 按 F8 或“开始录制”，操作目标程序，F12 结束。<br>"
            "2. 在表格中微调间隔、坐标、启用状态；点击行后可在右侧切换“坐标 / UI 元素”。<br>"
            "3. 按 F9 开始回放，F10 暂停/继续，F12 立即中止。<br><br>"
            "<b>截图识字</b><br>"
            "平时按 F7 打开独立工具；录制中按 F7 会框选区域、自动插入 OCR 步骤，并把识别结果写入剪贴板。"
            "也可以点击“插入截图 OCR 步骤”手动补步骤。<br><br>"
            "<b>点击目标</b><br>"
            "录制点击后，步骤下方会出现周围控件截图。选择某个图标即按 UI 元素/截图目标执行；不选择则按原始坐标。"
            "识别不到时可点“截图添加目标”，自行框选目标图标。<br><br>"
            "<b>注意</b><br>"
            "全局热键/钩子可能需要与目标程序相同的权限级别；某些游戏和自绘控件无法被 UI Automation 识别。",
        )

    def _toggle_log(self) -> None:
        visible = self.log_view.isVisible()
        self.log_view.setVisible(not visible)
        self.log_toggle.setText("展开" if visible else "收起")
        if visible:
            self.main_splitter.setSizes([710, 55])
        else:
            self.main_splitter.setSizes([610, 150])

    def _append_log(self, text: str) -> None:
        if not hasattr(self, "log_view"):
            return
        stamp = time.strftime("%H:%M:%S")
        for line in str(text).splitlines() or [""]:
            self.log_view.appendPlainText(f"[{stamp}] {line}")
        scrollbar = self.log_view.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    # ------------------------------------------------------------------
    # State helpers
    # ------------------------------------------------------------------

    def _can_edit(self) -> bool:
        return not self.recorder.recording and not self.player.running

    def _loop_mode_is_count(self) -> bool:
        from ..models import LoopMode

        return self.loop_combo.currentData() == LoopMode.COUNT

    def _loop_mode_is_duration(self) -> bool:
        from ..models import LoopMode

        return self.loop_combo.currentData() == LoopMode.DURATION

    def _update_actions(self) -> None:
        if not hasattr(self, "record_btn"):
            return
        recording = self.recorder.recording if hasattr(self, "recorder") else False
        playing = self.player.running if hasattr(self, "player") else False
        self.new_btn.setEnabled(not playing and not recording)
        self.open_btn.setEnabled(not playing and not recording)
        self.record_btn.setEnabled(not playing)
        self.play_btn.setEnabled(not playing and not recording)
        self.stop_btn.setEnabled(playing or recording)
        self.pause_btn.setEnabled(playing)
        self.insert_ocr_btn.setEnabled(not playing and not recording)
        self.model.set_editable(not playing and not recording)
        if self._current_step() is not None:
            self.candidate_strip.set_step(self._current_step(), not playing and not recording)
        self._update_selection_hint()

    def _set_status(self, text: str) -> None:
        self.status_label.setText(text)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: ANN001
        if self.recorder.recording:
            self._stop_recording()
        if self.player.running:
            self.player.stop("程序退出")
            self.player.wait(3.0)
        if self._modified and not self._closing:
            if not self._confirm_discard():
                event.ignore()
                return
        self._closing = True
        self.hotkeys.stop()
        self.status_pill.stop_now()
        if self._ocr_dialog is not None:
            self._ocr_dialog.close()
        for task in list(self._ocr_tasks):
            task.wait(5000)
        self._save_config_quietly()
        event.accept()
