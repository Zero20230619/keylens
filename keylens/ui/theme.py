"""Qt styling for KeyLens.

A dark, low-glare control-room palette; accent teal is reserved for primary
actions and OCR, amber for recording, red for stop.
"""
from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

ACCENT = "#4de3c1"
ACCENT_DIM = "#2aa88d"
BLUE = "#58a6ff"
AMBER = "#ffb84d"
RED = "#ff6b6b"
BG = "#0c141b"
PANEL = "#111d26"
PANEL2 = "#162530"
BORDER = "#263b49"
TEXT = "#dcebf2"
MUTED = "#8aa2b2"

QSS = f"""
* {{
    font-family: "Microsoft YaHei UI", "Segoe UI", "Segoe UI Variable";
    font-size: 13px;
    color: {TEXT};
}}
QMainWindow, QDialog {{
    background: {BG};
}}
QWidget#Header {{
    background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #0f2029, stop:1 #0d1820);
    border-bottom: 1px solid {BORDER};
}}
QWidget#Header QLabel#Brand {{
    font-family: "Segoe UI Variable Display", "Microsoft YaHei UI";
    font-size: 24px;
    font-weight: 700;
    color: #f4fbff;
}}
QWidget#Header QLabel#Tagline {{
    color: {MUTED};
    font-size: 12px;
}}
QLabel#SectionTitle {{
    font-size: 14px;
    font-weight: 700;
    color: #f0f8fc;
}}
QLabel#Muted, QLabel[muted="true"] {{
    color: {MUTED};
}}
QLabel#Badge {{
    background: #173441;
    color: {ACCENT};
    border: 1px solid #255364;
    border-radius: 9px;
    padding: 2px 9px;
    font-size: 11px;
}}
QFrame#Toolbar, QFrame#Panel, QFrame#Card {{
    background: {PANEL};
    border: 1px solid {BORDER};
    border-radius: 10px;
}}
QFrame#SubCard {{
    background: {PANEL2};
    border: 1px solid #223744;
    border-radius: 8px;
}}
QPushButton {{
    background: #1a2c38;
    border: 1px solid #2c4250;
    border-radius: 7px;
    padding: 6px 13px;
    min-height: 20px;
}}
QPushButton:hover {{
    background: #223946;
    border-color: #3c6073;
}}
QPushButton:pressed {{
    background: #14232c;
}}
QPushButton:disabled {{
    color: #566b77;
    background: #132029;
    border-color: #1d2c35;
}}
QPushButton#Primary {{
    background: {ACCENT};
    color: #06211b;
    border: 1px solid {ACCENT};
    font-weight: 700;
}}
QPushButton#Primary:hover {{
    background: #6bf0d2;
}}
QPushButton#Primary:disabled {{
    background: #23423c;
    color: #6d8c85;
    border-color: #23423c;
}}
QPushButton#Danger {{
    background: #3a1d22;
    color: #ffb4b4;
    border: 1px solid #6d3038;
}}
QPushButton#Danger:hover {{
    background: #54262d;
}}
QPushButton#Record {{
    background: #35231a;
    color: {AMBER};
    border: 1px solid #6b4a29;
    font-weight: 700;
}}
QPushButton#Record:hover {{
    background: #46301f;
}}
QPushButton#Record[recording="true"] {{
    background: #5a2026;
    color: #ffd8d8;
    border-color: #a63f49;
}}
QPushButton#Ghost {{
    background: transparent;
    border: 1px solid transparent;
    color: {MUTED};
}}
QPushButton#Ghost:hover {{
    color: {TEXT};
    background: #1b2b35;
}}
QPushButton#Ocr {{
    background: #102c34;
    color: {ACCENT};
    border: 1px solid #245b5a;
    font-weight: 700;
}}
QPushButton#Ocr:hover {{
    background: #163b44;
}}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit, QKeySequenceEdit {{
    background: #0c171e;
    border: 1px solid #2a3f4d;
    border-radius: 6px;
    padding: 5px 7px;
    selection-background-color: #266b60;
}}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus,
QPlainTextEdit:focus, QTextEdit:focus, QKeySequenceEdit:focus {{
    border-color: {ACCENT_DIM};
}}
QComboBox::drop-down {{
    border: none;
    width: 22px;
}}
QComboBox QAbstractItemView {{
    background: #101d25;
    border: 1px solid {BORDER};
    selection-background-color: #1d4c48;
    outline: none;
}}
QCheckBox {{
    spacing: 7px;
}}
QCheckBox::indicator {{
    width: 15px;
    height: 15px;
    border-radius: 4px;
    border: 1px solid #3c5666;
    background: #0b151b;
}}
QCheckBox::indicator:checked {{
    background: {ACCENT};
    border-color: {ACCENT};
    image: none;
}}
QRadioButton {{
    spacing: 7px;
}}
QTableWidget, QTableView {{
    background: #0e1921;
    alternate-background-color: #111f28;
    border: 1px solid {BORDER};
    border-radius: 8px;
    gridline-color: #1c2c37;
    selection-background-color: #17443f;
    selection-color: #f4fffd;
    outline: none;
}}
QTableWidget::item, QTableView::item {{
    padding: 4px 6px;
    border: none;
}}
QHeaderView::section {{
    background: #13232d;
    color: #9fb6c4;
    border: none;
    border-right: 1px solid #1e303b;
    border-bottom: 1px solid {BORDER};
    padding: 7px 6px;
    font-weight: 600;
    font-size: 12px;
}}
QTableCornerButton::section {{
    background: #13232d;
    border: none;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: #2c4654;
    border-radius: 4px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{
    background: #3b6072;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: #2c4654;
    border-radius: 4px;
    min-width: 28px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0;
}}
QSplitter::handle {{
    background: transparent;
    width: 8px;
}}
QGroupBox {{
    border: 1px solid {BORDER};
    border-radius: 8px;
    margin-top: 14px;
    padding-top: 12px;
    font-weight: 700;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 5px;
    color: {MUTED};
}}
QProgressBar {{
    background: #0b151b;
    border: 1px solid #263c49;
    border-radius: 5px;
    text-align: center;
    color: {TEXT};
}}
QProgressBar::chunk {{
    background: {ACCENT_DIM};
    border-radius: 4px;
}}
QToolTip {{
    background: #172833;
    color: {TEXT};
    border: 1px solid #35566a;
    padding: 4px 7px;
}}
QMenu {{
    background: #12212a;
    border: 1px solid {BORDER};
    padding: 5px;
}}
QMenu::item {{
    padding: 6px 22px 6px 12px;
    border-radius: 5px;
}}
QMenu::item:selected {{
    background: #1b4b46;
}}
QStatusBar {{
    background: #0a1218;
    border-top: 1px solid #1b2c36;
    color: {MUTED};
}}
QToolButton {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 5px;
    padding: 4px 7px;
}}
QToolButton:hover {{
    background: #1b2b35;
}}
QListWidget {{
    background: #0c171e;
    border: 1px solid #2a3f4d;
    border-radius: 7px;
    outline: none;
}}
QListWidget::item {{
    padding: 7px;
    border-bottom: 1px solid #1b2b35;
}}
QListWidget::item:selected {{
    background: #17443f;
}}
QTabWidget::pane {{
    border: 1px solid {BORDER};
    border-radius: 8px;
    background: {PANEL};
    top: -1px;
}}
QTabBar::tab {{
    background: transparent;
    color: {MUTED};
    padding: 8px 16px;
    border-bottom: 2px solid transparent;
}}
QTabBar::tab:selected {{
    color: {ACCENT};
    border-bottom: 2px solid {ACCENT};
}}
QMessageBox {{
    background: {PANEL};
}}
"""


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(BG))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.Base, QColor("#0c171e"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#111f28"))
    palette.setColor(QPalette.ColorRole.Text, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.Button, QColor("#1a2c38"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#1d5c54"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor("#172833"))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(TEXT))
    app.setPalette(palette)
    font = QFont("Microsoft YaHei UI", 10)
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    app.setFont(font)
    app.setStyleSheet(QSS)
