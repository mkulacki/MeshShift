"""Application look: dark palette, stylesheet and icons."""

from __future__ import annotations

import qtawesome as qta
from PySide6.QtGui import QColor, QFont, QIcon, QPalette
from PySide6.QtWidgets import QApplication, QWidget

BG = "#121418"
SURFACE = "#1a1d23"
SURFACE_2 = "#22262e"
SURFACE_3 = "#2b3039"
BORDER = "#2c313b"
TEXT = "#e7e9ee"
TEXT_MUTED = "#8a92a3"
ACCENT = "#5b8cff"
ACCENT_HOVER = "#7aa2ff"
SUCCESS = "#3ecf8e"
WARNING = "#f5a524"
AXIS_COLORS = {"X": "#ff5f6d", "Y": "#3ecf8e", "Z": "#5b8cff"}

VIEWPORT_TOP = "#2a2f39"
VIEWPORT_BOTTOM = "#14161b"

STYLESHEET = f"""
* {{
    color: {TEXT};
    font-size: 10pt;
}}
QMainWindow, QWidget#central {{ background: {BG}; }}
QToolTip {{
    background: {SURFACE_3}; color: {TEXT};
    border: 1px solid {BORDER}; border-radius: 6px; padding: 5px 8px;
}}

/* ---- top bar ---- */
QToolBar {{
    background: {SURFACE};
    border: none; border-bottom: 1px solid {BORDER};
    padding: 6px 10px; spacing: 4px;
}}
QToolBar::separator {{ background: {BORDER}; width: 1px; margin: 6px 8px; }}
QToolBar QToolButton {{
    background: transparent; border: 1px solid transparent;
    border-radius: 8px; padding: 6px;
}}
QToolBar QToolButton:hover {{ background: {SURFACE_3}; }}
QToolBar QToolButton:pressed {{ background: {BORDER}; }}
QToolBar QToolButton:checked {{
    background: rgba(91, 140, 255, 0.16);
    border: 1px solid rgba(91, 140, 255, 0.45);
}}
QToolBar QToolButton:disabled {{ color: {TEXT_MUTED}; }}
QToolBar QToolButton[popupMode="2"] {{ padding-right: 10px; }}
QToolBar QToolButton::menu-indicator {{ image: none; width: 0; }}
QLabel#brand {{ font-size: 12pt; font-weight: 600; padding: 0 8px 0 2px; }}
QLabel#brandAccent {{ font-size: 12pt; font-weight: 600; color: {ACCENT}; }}

/* ---- menus ---- */
QMenu {{
    background: {SURFACE_2}; border: 1px solid {BORDER};
    border-radius: 10px; padding: 6px;
}}
QMenu::item {{ padding: 7px 28px 7px 12px; border-radius: 6px; }}
QMenu::item:selected {{ background: {SURFACE_3}; }}
QMenu::item:disabled {{ color: {TEXT_MUTED}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 5px 6px; }}
QMenu::icon {{ padding-left: 10px; }}

/* ---- side panel ---- */
QScrollArea#sidePanel {{
    background: {SURFACE}; border: none; border-left: 1px solid {BORDER};
}}
QWidget#sidePanelContent {{ background: {SURFACE}; }}
QFrame#card {{
    background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 12px;
}}
QLabel#cardTitle {{
    color: {TEXT_MUTED}; font-size: 8pt; font-weight: 600; letter-spacing: 1px;
}}
QLabel#fileName {{ font-size: 13pt; font-weight: 600; }}
QLabel.muted, QLabel#muted {{ color: {TEXT_MUTED}; }}
QLabel#key {{ color: {TEXT_MUTED}; }}
QLabel#value {{ font-weight: 500; }}
QFrame#axisTile {{ background: {SURFACE_3}; border-radius: 8px; }}
QLabel#axisValue {{ font-size: 11pt; font-weight: 600; }}
QLabel#badge {{ border-radius: 9px; padding: 3px 10px; font-size: 9pt; font-weight: 600; }}
QLabel#badge[state="ok"] {{ background: rgba(62, 207, 142, 0.15); color: {SUCCESS}; }}
QLabel#badge[state="warn"] {{ background: rgba(245, 165, 36, 0.15); color: {WARNING}; }}
QLabel#badge[state="none"] {{ background: {SURFACE_3}; color: {TEXT_MUTED}; }}

/* ---- inputs ---- */
QComboBox {{
    background: {SURFACE_3}; border: 1px solid {BORDER}; border-radius: 8px;
    padding: 5px 10px; min-width: 70px;
}}
QComboBox:hover {{ border-color: {ACCENT}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{
    background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 8px;
    padding: 4px; outline: none; selection-background-color: {SURFACE_3};
}}
QPushButton {{
    background: {SURFACE_3}; border: 1px solid {BORDER}; border-radius: 8px;
    padding: 8px 16px;
}}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton#primary {{ background: {ACCENT}; border: none; color: white; font-weight: 600; }}
QPushButton#primary:hover {{ background: {ACCENT_HOVER}; }}
QPushButton#link {{
    background: transparent; border: none; color: {TEXT}; text-align: left;
    padding: 6px 10px; border-radius: 6px;
}}
QPushButton#link:hover {{ background: {SURFACE_3}; }}

/* ---- empty state ---- */
QFrame#dropZone {{
    background: {SURFACE}; border: 2px dashed {BORDER}; border-radius: 18px;
}}
QFrame#dropZone[dragActive="true"] {{
    border-color: {ACCENT}; background: rgba(91, 140, 255, 0.06);
}}
QLabel#emptyTitle {{ font-size: 16pt; font-weight: 600; }}

/* ---- status bar & scrollbars ---- */
QStatusBar {{
    background: {SURFACE}; border-top: 1px solid {BORDER}; color: {TEXT_MUTED};
}}
QStatusBar::item {{ border: none; }}
QStatusBar QLabel {{ color: {TEXT_MUTED}; padding: 0 8px; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {SURFACE_3}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {TEXT_MUTED}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{
    background: none; height: 0;
}}
/* ---- side tabs ---- */
QTabWidget#sideTabs {{ background: {SURFACE}; border-left: 1px solid {BORDER}; }}
QTabWidget#sideTabs::pane {{ border: none; background: {SURFACE}; }}
QTabWidget#sideTabs QTabBar {{ background: {SURFACE}; }}
QTabBar::tab {{
    background: transparent; color: {TEXT_MUTED};
    padding: 10px 18px; margin: 8px 2px 0 2px; border: none;
    border-bottom: 2px solid transparent; font-weight: 600;
}}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {ACCENT}; }}
QTabBar::tab:hover:!selected {{ color: {TEXT}; }}

/* ---- align panel ---- */
QWidget#sidePanelContent QPushButton {{ padding: 6px 8px; }}
QWidget#sidePanelContent QComboBox {{ min-width: 0; padding: 5px 8px; }}
QPushButton#segment {{ padding: 5px 0; min-width: 30px; font-weight: 700; }}
QPushButton#segment:checked {{ background: rgba(91, 140, 255, 0.16); border-color: {ACCENT}; }}
QPushButton:disabled {{ color: #4a505c; border-color: {BORDER}; }}
QPushButton#primary:disabled {{ background: {SURFACE_3}; color: #4a505c; }}
QFrame#pickBox {{
    background: rgba(255, 209, 102, 0.07);
    border: 1px solid rgba(255, 209, 102, 0.45); border-radius: 10px;
}}
QLabel#stepBadge {{
    background: {SURFACE_3}; border-radius: 10px; min-width: 20px; max-width: 20px;
    min-height: 20px; max-height: 20px; font-size: 8.5pt; font-weight: 700;
}}
QLabel#errorText {{
    color: {WARNING}; background: rgba(245, 165, 36, 0.1);
    border-radius: 8px; padding: 6px 10px;
}}
QListWidget#featureList {{
    background: {SURFACE_3}; border: 1px solid {BORDER}; border-radius: 8px;
    padding: 4px; outline: none;
}}
QListWidget#featureList::item {{ padding: 0; border-radius: 6px; margin: 1px 0; }}
QLabel#featureName {{ font-weight: 600; }}
QLabel#featureName[hiddenFeature="true"] {{ color: {TEXT_MUTED}; font-weight: 400; }}
QLabel#featureDetail {{ color: {TEXT_MUTED}; font-size: 8.5pt; }}
QLineEdit#featureNameEdit {{ padding: 2px 6px; border-radius: 6px; }}
QToolButton#rowButton {{
    background: transparent; border: none; border-radius: 6px; padding: 4px;
}}
QToolButton#rowButton:hover {{ background: {SURFACE_2}; }}
QListWidget#featureList::item:selected {{ background: rgba(91, 140, 255, 0.22); color: {TEXT}; }}
QListWidget#featureList::item:hover:!selected {{ background: {BORDER}; }}
QTableView#regionTable {{
    background: {SURFACE_3}; border: 1px solid {BORDER}; border-radius: 8px;
    outline: none; selection-background-color: rgba(91, 140, 255, 0.22);
    selection-color: {TEXT};
}}
QTableView#regionTable QHeaderView::section {{
    background: {SURFACE_2}; color: {TEXT_MUTED}; border: none;
    border-bottom: 1px solid {BORDER}; padding: 4px 6px; font-size: 8.5pt;
}}
QTableView#regionTable::item {{ padding: 0 4px; }}
QDoubleSpinBox, QLineEdit {{
    background: {SURFACE_3}; border: 1px solid {BORDER}; border-radius: 8px;
    padding: 5px 8px;
}}
QDoubleSpinBox:focus, QLineEdit:focus {{ border-color: {ACCENT}; }}
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width: 0; border: none; }}
QCheckBox::indicator {{
    width: 16px; height: 16px; border-radius: 5px;
    border: 1px solid {TEXT_MUTED}; background: {SURFACE_3};
}}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QComboBox:disabled, QDoubleSpinBox:disabled {{ color: #4a505c; }}

QFrame#jobBox {{
    background: rgba(91, 140, 255, 0.07);
    border: 1px solid rgba(91, 140, 255, 0.45); border-radius: 10px;
}}
QProgressBar {{
    background: {SURFACE_3}; border: none; border-radius: 4px;
    min-height: 8px; max-height: 8px;
}}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 4px; }}
QSlider::groove:horizontal {{ background: {SURFACE_3}; height: 4px; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    background: {TEXT}; width: 14px; margin: -5px 0; border-radius: 7px;
}}
QSlider::handle:horizontal:hover {{ background: {ACCENT_HOVER}; }}

QMessageBox {{ background: {SURFACE}; }}
QSplitter::handle {{ background: {BORDER}; }}
"""


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    font = QFont("Segoe UI Variable Text")
    font.setPointSizeF(10)
    app.setFont(font)

    pal = QPalette()
    for role, color in {
        QPalette.Window: BG,
        QPalette.WindowText: TEXT,
        QPalette.Base: SURFACE_2,
        QPalette.AlternateBase: SURFACE_3,
        QPalette.Text: TEXT,
        QPalette.Button: SURFACE_3,
        QPalette.ButtonText: TEXT,
        QPalette.Highlight: ACCENT,
        QPalette.HighlightedText: "#ffffff",
        QPalette.ToolTipBase: SURFACE_3,
        QPalette.ToolTipText: TEXT,
        QPalette.PlaceholderText: TEXT_MUTED,
    }.items():
        pal.setColor(role, QColor(color))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor(TEXT_MUTED))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(TEXT_MUTED))
    app.setPalette(pal)
    app.setStyleSheet(STYLESHEET)


def icon(name: str, color: str = TEXT) -> QIcon:
    return qta.icon(
        name,
        color=color,
        color_active=color,
        color_disabled="#4a505c",
        color_on=ACCENT,
        color_on_active=ACCENT,
    )


def repolish(widget: QWidget) -> None:
    """Re-apply the stylesheet after a dynamic property change."""
    widget.style().unpolish(widget)
    widget.style().polish(widget)
