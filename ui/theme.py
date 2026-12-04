"""Application Light & Dark theme tokens and comprehensive Qt QSS builder for DiskMan."""

from __future__ import annotations

import os
from typing import Dict
from PyQt5.QtWidgets import QApplication, QWidget
from PyQt5.QtGui import QPalette, QColor


LIGHT_TOKENS: Dict[str, str] = {
    "mode": "light",
    "window_bg": "#ffffff",
    "surface_bg": "#ffffff",
    "sidebar_bg": "#f7f9fc",
    "card_bg": "#ffffff",
    "subtle_bg": "#f8fafc",
    "hover_bg": "#f1f5f9",
    "nav_hover_bg": "#eaeff5",
    "border": "#e2e8f0",
    "border_strong": "#cbd5e1",
    "divider": "#edf0f5",
    "text_primary": "#1e293b",
    "text_secondary": "#64748b",
    "text_muted": "#94a3b8",
    "accent": "#2d7fea",
    "accent_hover": "#1d6fd8",
    "accent_soft": "#eff6ff",
    "accent_border": "#bfdbfe",
    "active_nav": "#6ba2f7",
    "progress_track": "#e2e8f0",
    "input_bg": "#ffffff",
    "header_bg": "#f8fafc",
}

DARK_TOKENS: Dict[str, str] = {
    "mode": "dark",
    "window_bg": "#0f172a",
    "surface_bg": "#111827",
    "sidebar_bg": "#1e293b",
    "card_bg": "#1e293b",
    "subtle_bg": "#162032",
    "hover_bg": "#273549",
    "nav_hover_bg": "#273549",
    "border": "#334155",
    "border_strong": "#475569",
    "divider": "#263346",
    "text_primary": "#f1f5f9",
    "text_secondary": "#94a3b8",
    "text_muted": "#64748b",
    "accent": "#3b82f6",
    "accent_hover": "#2563eb",
    "accent_soft": "#172554",
    "accent_border": "#1d4ed8",
    "active_nav": "#2563eb",
    "progress_track": "#334155",
    "input_bg": "#0f172a",
    "header_bg": "#162032",
}


def resolve_theme_mode(theme_setting: str = "Light (Default)") -> str:
    """Resolve UI theme setting ('Light (Default)', 'Dark', 'System Default') to 'light' or 'dark'."""
    txt = str(theme_setting or "").strip().lower()
    if "dark" in txt:
        return "dark"
    if "system" in txt:
        gtk_theme = os.environ.get("GTK_THEME", "").lower()
        qt_style = os.environ.get("QT_STYLE_OVERRIDE", "").lower()
        if "dark" in gtk_theme or "dark" in qt_style:
            return "dark"
        return "light"
    return "light"


def get_theme_tokens(theme_setting: str = "Light (Default)") -> Dict[str, str]:
    mode = resolve_theme_mode(theme_setting)
    return dict(DARK_TOKENS if mode == "dark" else LIGHT_TOKENS)


def build_app_qss(theme_setting: str = "Light (Default)") -> str:
    """Build cohesive light/dark application stylesheet honoring DiskMan surface roles."""
    t = get_theme_tokens(theme_setting)
    return f"""
        QMainWindow, QDialog {{
            background-color: {t['window_bg']};
            color: {t['text_primary']};
        }}
        QWidget#framelessRoot {{
            background-color: {t['window_bg']};
            border: 1px solid {t['border_strong']};
        }}
        QFrame#topTitleBar {{
            background-color: {t['surface_bg']};
            border-bottom: 1px solid {t['divider']};
        }}
        QWidget#leftSidebar {{
            background-color: {t['sidebar_bg']};
            border-right: 1px solid {t['divider']};
        }}
        QFrame#rightOpsSidebar {{
            background-color: {t['surface_bg']};
            border-left: 1px solid {t['divider']};
        }}
        QWidget#pageSurface, QWidget#scrollContentSurface {{
            background-color: {t['surface_bg']};
            color: {t['text_primary']};
        }}
        QFrame#dialogCard {{
            background-color: {t['surface_bg']};
            border: 1px solid {t['border_strong']};
            border-radius: 8px;
        }}
        QLabel {{
            color: {t['text_primary']};
        }}
        QCheckBox, QRadioButton {{
            color: {t['text_primary']};
        }}
        QComboBox {{
            background-color: {t['input_bg']};
            color: {t['text_primary']};
            border: 1px solid {t['border_strong']};
            border-radius: 5px;
            padding: 0 10px;
        }}
        QComboBox QAbstractItemView {{
            background-color: {t['card_bg']};
            color: {t['text_primary']};
            border: 1px solid {t['border_strong']};
            selection-background-color: {t['accent']};
            selection-color: #ffffff;
        }}
        QLineEdit, QSpinBox, QDoubleSpinBox {{
            background-color: {t['input_bg']};
            color: {t['text_primary']};
            border: 1px solid {t['border_strong']};
            border-radius: 5px;
            padding: 4px 8px;
        }}
        QTableWidget {{
            background-color: {t['card_bg']};
            color: {t['text_primary']};
            border: 1px solid {t['border']};
            gridline-color: {t['border']};
        }}
        QHeaderView::section {{
            background-color: {t['header_bg']};
            color: {t['text_secondary']};
            border: none;
            border-bottom: 1px solid {t['border']};
            padding: 6px;
            font-weight: bold;
        }}
        QProgressBar {{
            background-color: {t['progress_track']};
            border-radius: 4px;
            border: none;
        }}
        QProgressBar::chunk {{
            background-color: {t['accent']};
            border-radius: 4px;
        }}
        QScrollArea {{
            background: transparent;
        }}
        QToolTip {{
            background-color: {t['card_bg']};
            color: {t['text_primary']};
            border: 1px solid {t['border_strong']};
            padding: 4px 8px;
        }}
    """


def apply_theme(target_widget: QWidget = None, theme_setting: str = "Light (Default)") -> str:
    """Apply resolved Light or Dark theme tokens to QApplication / QPalette and widget tree."""
    t = get_theme_tokens(theme_setting)
    mode = t["mode"]
    app = QApplication.instance()
    qss = build_app_qss(theme_setting)
    if app is not None:
        pal = QPalette()
        pal.setColor(QPalette.Window, QColor(t["window_bg"]))
        pal.setColor(QPalette.WindowText, QColor(t["text_primary"]))
        pal.setColor(QPalette.Base, QColor(t["input_bg"]))
        pal.setColor(QPalette.AlternateBase, QColor(t["subtle_bg"]))
        pal.setColor(QPalette.Text, QColor(t["text_primary"]))
        pal.setColor(QPalette.Button, QColor(t["card_bg"]))
        pal.setColor(QPalette.ButtonText, QColor(t["text_primary"]))
        pal.setColor(QPalette.Highlight, QColor(t["accent"]))
        pal.setColor(QPalette.HighlightedText, QColor("#ffffff"))
        app.setPalette(pal)
        app.setStyleSheet(qss)
    elif target_widget is not None:
        target_widget.setStyleSheet(qss)
    return mode
