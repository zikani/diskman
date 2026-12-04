"""DiskMan Partition Manager style shared widgets and dedicated pages."""
import os
import subprocess
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel, QFrame,
    QComboBox, QScrollArea, QTableWidget, QTableWidgetItem, QHeaderView,
    QProgressBar, QCheckBox, QRadioButton, QButtonGroup, QLineEdit, QSizePolicy
)
from PyQt5.QtCore import Qt, QSize, QRect, QRectF, QPointF, QTimer, QThread, pyqtSignal
from PyQt5.QtGui import (
    QPainter, QBrush, QColor, QPen, QFont, QIcon, QPixmap, QPainterPath, QPolygonF
)

from core.disk_store import DiskStateStore
from core.operations.partition_ops.recover_partition import RecoverPartitionOperation
from core.settings_service import SettingsService
from core.toolkit import ToolkitService
from ui.theme import get_theme_tokens

ICONS_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "icons", "generated")


def hex_to_rgba(hex_color: str, alpha: float) -> str:
    """Convert #RRGGBB into Qt QSS rgba(r, g, b, a) string (since Qt #XXXXXXXX is AARRGGBB)."""
    c = QColor(hex_color)
    a = max(0, min(255, int(round(alpha * 255))))
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {a})"


def _draw_vector_glyph(p: QPainter, name: str, s: float, fg: QColor):
    """Draw crisp 2x-supersampled DiskMan outline glyph inside [0..s, 0..s]."""
    pen = QPen(fg, max(1.4, s * 0.085), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)

    def r(x, y, w, h):
        return QRectF(x * s, y * s, w * s, h * s)

    if name in ("search", "discovery"):
        # Compass / discovery circle + pointer
        p.drawEllipse(r(0.14, 0.14, 0.72, 0.72))
        poly = QPolygonF([QPointF(0.66 * s, 0.34 * s), QPointF(0.55 * s, 0.55 * s), QPointF(0.34 * s, 0.66 * s), QPointF(0.45 * s, 0.45 * s)])
        p.setBrush(QBrush(fg))
        p.drawPolygon(poly)
        p.setBrush(Qt.NoBrush)
    elif name in ("disk_management", "partition_manager"):
        # Segmented pie / drive management icon
        p.drawEllipse(r(0.14, 0.14, 0.72, 0.72))
        p.drawLine(QPointF(0.50 * s, 0.50 * s), QPointF(0.50 * s, 0.14 * s))
        p.drawLine(QPointF(0.50 * s, 0.50 * s), QPointF(0.82 * s, 0.66 * s))
    elif name in ("clone_disk", "copy_partition", "os_migration"):
        # Two stacked drive frames
        p.drawRoundedRect(r(0.14, 0.18, 0.52, 0.48), s * 0.06, s * 0.06)
        p.drawRoundedRect(r(0.34, 0.34, 0.52, 0.48), s * 0.06, s * 0.06)
        p.drawLine(QPointF(0.50 * s, 0.58 * s), QPointF(0.72 * s, 0.58 * s))
        p.drawLine(QPointF(0.61 * s, 0.48 * s), QPointF(0.61 * s, 0.68 * s))
    elif name in ("disk_converter", "convert_gpt↔mbr"):
        p.drawRoundedRect(r(0.16, 0.18, 0.68, 0.64), s * 0.08, s * 0.08)
        p.drawLine(QPointF(0.30 * s, 0.42 * s), QPointF(0.70 * s, 0.42 * s))
        p.drawLine(QPointF(0.60 * s, 0.32 * s), QPointF(0.70 * s, 0.42 * s))
        p.drawLine(QPointF(0.30 * s, 0.60 * s), QPointF(0.70 * s, 0.60 * s))
        p.drawLine(QPointF(0.30 * s, 0.60 * s), QPointF(0.40 * s, 0.70 * s))
    elif name in ("recovery", "restore"):
        # Circular reverse arrow around pie slice
        p.drawArc(r(0.16, 0.16, 0.68, 0.68), 35 * 16, 290 * 16)
        p.drawLine(QPointF(0.74 * s, 0.22 * s), QPointF(0.84 * s, 0.34 * s))
        p.drawLine(QPointF(0.74 * s, 0.22 * s), QPointF(0.64 * s, 0.32 * s))
        p.drawEllipse(r(0.38, 0.38, 0.24, 0.24))
    elif name in ("boot_manager", "backup"):
        p.drawRoundedRect(r(0.16, 0.22, 0.68, 0.56), s * 0.08, s * 0.08)
        p.drawPolygon(QPolygonF([QPointF(0.42 * s, 0.38 * s), QPointF(0.42 * s, 0.62 * s), QPointF(0.64 * s, 0.50 * s)]))
    elif name == "toolkit":
        p.drawRoundedRect(r(0.16, 0.30, 0.68, 0.52), s * 0.08, s * 0.08)
        p.drawRoundedRect(r(0.36, 0.18, 0.28, 0.12), s * 0.04, s * 0.04)
        p.drawLine(QPointF(0.16 * s, 0.52 * s), QPointF(0.84 * s, 0.52 * s))
    elif name in ("performance", "benchmark"):
        p.drawArc(r(0.14, 0.22, 0.72, 0.72), 15 * 16, 150 * 16)
        p.drawLine(QPointF(0.50 * s, 0.62 * s), QPointF(0.70 * s, 0.38 * s))
        p.drawEllipse(r(0.45, 0.57, 0.10, 0.10))
    elif name in ("tasks", "list_view"):
        for y in (0.28, 0.50, 0.72):
            p.drawLine(QPointF(0.18 * s, y * s), QPointF(0.24 * s, y * s))
            p.drawLine(QPointF(0.34 * s, y * s), QPointF(0.82 * s, y * s))
    elif name == "disk_map":
        p.drawRoundedRect(r(0.16, 0.22, 0.28, 0.56), s * 0.04, s * 0.04)
        p.drawRoundedRect(r(0.54, 0.22, 0.30, 0.56), s * 0.04, s * 0.04)
    elif name == "refresh":
        p.drawArc(r(0.18, 0.18, 0.64, 0.64), 30 * 16, 285 * 16)
        p.drawLine(QPointF(0.78 * s, 0.20 * s), QPointF(0.78 * s, 0.38 * s))
        p.drawLine(QPointF(0.78 * s, 0.38 * s), QPointF(0.62 * s, 0.38 * s))
    elif name == "settings":
        p.drawEllipse(r(0.35, 0.35, 0.30, 0.30))
        p.drawEllipse(r(0.18, 0.18, 0.64, 0.64))
    elif name == "info":
        # Notification / bell / info circle
        p.drawEllipse(r(0.16, 0.16, 0.68, 0.68))
        p.drawLine(QPointF(0.50 * s, 0.44 * s), QPointF(0.50 * s, 0.68 * s))
        p.drawPoint(QPointF(0.50 * s, 0.31 * s))
    elif name == "warning":
        poly = QPolygonF([QPointF(0.50 * s, 0.16 * s), QPointF(0.86 * s, 0.80 * s), QPointF(0.14 * s, 0.80 * s)])
        p.drawPolygon(poly)
        p.drawLine(QPointF(0.50 * s, 0.40 * s), QPointF(0.50 * s, 0.58 * s))
        p.drawPoint(QPointF(0.50 * s, 0.70 * s))
    elif name == "delete_partition":
        p.drawLine(QPointF(0.22 * s, 0.26 * s), QPointF(0.78 * s, 0.26 * s))
        p.drawLine(QPointF(0.38 * s, 0.16 * s), QPointF(0.62 * s, 0.16 * s))
        p.drawRoundedRect(r(0.26, 0.26, 0.48, 0.58), s * 0.05, s * 0.05)
        p.drawLine(QPointF(0.42 * s, 0.40 * s), QPointF(0.42 * s, 0.72 * s))
        p.drawLine(QPointF(0.58 * s, 0.40 * s), QPointF(0.58 * s, 0.72 * s))
    elif name == "wipe_disk":
        p.drawRoundedRect(r(0.20, 0.28, 0.60, 0.46), s * 0.08, s * 0.08)
        p.drawLine(QPointF(0.44 * s, 0.28 * s), QPointF(0.56 * s, 0.74 * s))
    elif name == "bad_sectors":
        p.drawRect(r(0.18, 0.20, 0.64, 0.60))
        for gx in (0.39, 0.60):
            p.drawLine(QPointF(gx * s, 0.20 * s), QPointF(gx * s, 0.80 * s))
        for gy in (0.40, 0.60):
            p.drawLine(QPointF(0.18 * s, gy * s), QPointF(0.82 * s, gy * s))
    elif name == "resize_partition":
        p.drawRoundedRect(r(0.16, 0.28, 0.68, 0.44), s * 0.06, s * 0.06)
        p.drawLine(QPointF(0.30 * s, 0.50 * s), QPointF(0.70 * s, 0.50 * s))
        p.drawLine(QPointF(0.60 * s, 0.40 * s), QPointF(0.70 * s, 0.50 * s))
        p.drawLine(QPointF(0.60 * s, 0.60 * s), QPointF(0.70 * s, 0.50 * s))
    elif name == "create_partition":
        p.drawRoundedRect(r(0.16, 0.24, 0.68, 0.52), s * 0.06, s * 0.06)
        p.drawLine(QPointF(0.50 * s, 0.36 * s), QPointF(0.50 * s, 0.64 * s))
        p.drawLine(QPointF(0.36 * s, 0.50 * s), QPointF(0.64 * s, 0.50 * s))
    elif name == "format_partition":
        p.drawRoundedRect(r(0.18, 0.22, 0.64, 0.56), s * 0.06, s * 0.06)
        p.drawLine(QPointF(0.28 * s, 0.42 * s), QPointF(0.72 * s, 0.42 * s))
    elif name == "drive_letter":
        p.drawRoundedRect(r(0.16, 0.24, 0.68, 0.52), s * 0.06, s * 0.06)
        p.drawLine(QPointF(0.30 * s, 0.56 * s), QPointF(0.54 * s, 0.56 * s))
    elif name == "check_fs":
        p.drawEllipse(r(0.16, 0.16, 0.68, 0.68))
        p.drawLine(QPointF(0.34 * s, 0.50 * s), QPointF(0.46 * s, 0.62 * s))
        p.drawLine(QPointF(0.46 * s, 0.62 * s), QPointF(0.68 * s, 0.38 * s))
    elif name == "defragment":
        for i, y in enumerate((0.26, 0.48, 0.70)):
            p.drawRoundedRect(r(0.18, y - 0.06, 0.64 - i * 0.12, 0.12), s * 0.03, s * 0.03)
    elif name == "set_active":
        p.drawEllipse(r(0.18, 0.18, 0.64, 0.64))
        p.drawLine(QPointF(0.50 * s, 0.30 * s), QPointF(0.50 * s, 0.52 * s))
    elif name == "hide_partition":
        p.drawArc(r(0.16, 0.28, 0.68, 0.44), 0, 180 * 16)
        p.drawArc(r(0.16, 0.28, 0.68, 0.44), 180 * 16, 180 * 16)
        p.drawLine(QPointF(0.20 * s, 0.76 * s), QPointF(0.80 * s, 0.24 * s))
    elif name == "merge_partitions":
        p.drawRoundedRect(r(0.14, 0.24, 0.30, 0.52), s * 0.04, s * 0.04)
        p.drawRoundedRect(r(0.56, 0.24, 0.30, 0.52), s * 0.04, s * 0.04)
        p.drawLine(QPointF(0.36 * s, 0.50 * s), QPointF(0.64 * s, 0.50 * s))
    elif name == "cluster_size":
        p.drawRoundedRect(r(0.16, 0.16, 0.28, 0.28), s * 0.04, s * 0.04)
        p.drawRoundedRect(r(0.56, 0.16, 0.28, 0.28), s * 0.04, s * 0.04)
        p.drawRoundedRect(r(0.16, 0.56, 0.28, 0.28), s * 0.04, s * 0.04)
        p.drawRoundedRect(r(0.56, 0.56, 0.28, 0.28), s * 0.04, s * 0.04)
    elif name == "primary_logical":
        p.drawLine(QPointF(0.22 * s, 0.22 * s), QPointF(0.22 * s, 0.64 * s))
        p.drawLine(QPointF(0.22 * s, 0.64 * s), QPointF(0.46 * s, 0.64 * s))
        p.drawRoundedRect(r(0.50, 0.36, 0.34, 0.44), s * 0.04, s * 0.04)
    elif name == "explore":
        p.drawRoundedRect(r(0.14, 0.22, 0.72, 0.52), s * 0.06, s * 0.06)
        p.drawEllipse(r(0.44, 0.38, 0.26, 0.26))
        p.drawLine(QPointF(0.66 * s, 0.60 * s), QPointF(0.82 * s, 0.76 * s))
    elif name == "bell":
        p.drawArc(r(0.26, 0.18, 0.48, 0.52), 0, 180 * 16)
        p.drawLine(QPointF(0.26 * s, 0.44 * s), QPointF(0.20 * s, 0.68 * s))
        p.drawLine(QPointF(0.74 * s, 0.44 * s), QPointF(0.80 * s, 0.68 * s))
        p.drawLine(QPointF(0.18 * s, 0.68 * s), QPointF(0.82 * s, 0.68 * s))
        p.drawArc(r(0.42, 0.68, 0.16, 0.14), 180 * 16, 180 * 16)
    elif name == "menu_box":
        p.drawRoundedRect(r(0.18, 0.18, 0.64, 0.64), s * 0.08, s * 0.08)
        poly = QPolygonF([QPointF(0.36 * s, 0.44 * s), QPointF(0.64 * s, 0.44 * s), QPointF(0.50 * s, 0.60 * s)])
        p.setBrush(QBrush(fg))
        p.drawPolygon(poly)
        p.setBrush(Qt.NoBrush)
    elif name == "thermometer":
        p.drawRoundedRect(r(0.42, 0.16, 0.16, 0.48), s * 0.08, s * 0.08)
        p.drawEllipse(r(0.35, 0.58, 0.30, 0.28))
        p.drawLine(QPointF(0.50 * s, 0.34 * s), QPointF(0.50 * s, 0.68 * s))
    elif name == "disk_drive":
        # DiskMan realistic horizontal disk tray glyph
        p.drawRoundedRect(r(0.12, 0.52, 0.76, 0.32), s * 0.06, s * 0.06)
        p.drawLine(QPointF(0.14 * s, 0.52 * s), QPointF(0.26 * s, 0.24 * s))
        p.drawLine(QPointF(0.86 * s, 0.52 * s), QPointF(0.74 * s, 0.24 * s))
        p.drawLine(QPointF(0.26 * s, 0.24 * s), QPointF(0.74 * s, 0.24 * s))
        p.drawEllipse(r(0.68, 0.63, 0.10, 0.10))
    else:
        # properties / document card
        p.drawRoundedRect(r(0.20, 0.16, 0.60, 0.68), s * 0.06, s * 0.06)
        p.drawLine(QPointF(0.34 * s, 0.36 * s), QPointF(0.66 * s, 0.36 * s))
        p.drawLine(QPointF(0.34 * s, 0.52 * s), QPointF(0.66 * s, 0.52 * s))
        p.drawLine(QPointF(0.34 * s, 0.68 * s), QPointF(0.54 * s, 0.68 * s))


def load_svg_icon(icon_name: str, color: str = None, size: int = 18) -> QIcon:
    """Render crisp supersampled vector icon in requested color, falling back to generated SVG if untinted."""
    if color:
        scale = 2
        px = QPixmap(size * scale, size * scale)
        px.fill(Qt.transparent)
        painter = QPainter(px)
        painter.setRenderHint(QPainter.Antialiasing)
        _draw_vector_glyph(painter, icon_name, float(size * scale), QColor(color))
        painter.end()
        px.setDevicePixelRatio(scale)
        return QIcon(px)

    path = os.path.join(ICONS_DIR, f"{icon_name}.svg")
    if not os.path.exists(path):
        return load_svg_icon(icon_name, "#2d7fea", size)
    pixmap = QPixmap(path)
    if pixmap.isNull():
        return load_svg_icon(icon_name, "#2d7fea", size)
    return QIcon(pixmap.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation))


class _ModeCard(QFrame):
    """Clickable DiskMan mode selection card with crisp icon, bold title, and wrapped description."""

    clicked = pyqtSignal()

    def __init__(self, title: str, desc: str, icon_name: str, selected: bool = False, parent=None):
        super().__init__(parent)
        self.setObjectName("modeCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(74)

        hl = QHBoxLayout(self)
        hl.setContentsMargins(14, 12, 14, 12)
        hl.setSpacing(12)

        self._icon_name = icon_name
        self._icon_lbl = QLabel()
        self._icon_lbl.setFixedSize(36, 36)
        self._icon_lbl.setAlignment(Qt.AlignCenter)
        hl.addWidget(self._icon_lbl, 0, Qt.AlignTop)

        txt = QVBoxLayout()
        txt.setSpacing(3)
        self._title_lbl = QLabel(title)
        self._desc_lbl = QLabel(desc)
        self._desc_lbl.setWordWrap(True)
        txt.addWidget(self._title_lbl)
        txt.addWidget(self._desc_lbl)
        txt.addStretch()
        hl.addLayout(txt, 1)

        self._active = selected
        self.set_selected(selected)

    def set_selected(self, active: bool):
        self._active = active
        t = get_theme_tokens(SettingsService().get("theme", "Light (Default)"))
        color = t["accent"] if active else t["text_secondary"]
        self._icon_lbl.setPixmap(load_svg_icon(self._icon_name, color, 20).pixmap(20, 20))
        self._icon_lbl.setStyleSheet(
            f"background: {hex_to_rgba(color, 0.14)}; border-radius: 7px; border: none;"
        )
        title_col = (t["accent"] if t["mode"] == "dark" else "#1d4ed8") if active else t["text_primary"]
        self._title_lbl.setStyleSheet(
            f"font-size: 13px; font-weight: bold; color: {title_col}; border: none; background: transparent;"
        )
        self._desc_lbl.setStyleSheet(
            f"font-size: 11px; color: {t['text_secondary']}; border: none; background: transparent;"
        )
        bg = t["accent_soft"] if active else t["subtle_bg"]
        border = f"2px solid {t['accent']}" if active else f"1px solid {t['border']}"
        hover_border = f"2px solid {t['accent']}" if active else f"1px solid {t['accent_border']}"
        self.setStyleSheet(f"""
            QFrame#modeCard {{
                border-radius: 6px;
                background: {bg};
                border: {border};
            }}
            QFrame#modeCard:hover {{
                border: {hover_border};
            }}
        """)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
            event.accept()
        else:
            super().mousePressEvent(event)


def format_capacity(size_bytes: float) -> str:
    """Format byte count nicely cleanly (MB for <1GB, GB otherwise)."""
    if size_bytes <= 0:
        return "0 MB"
    gb = size_bytes / (1024 ** 3)
    if gb < 1.0:
        mb = size_bytes / (1024 ** 2)
        return f"{mb:.0f} MB"
    return f"{gb:.2f} GB"


class DiskManTelemetryChip(QFrame):
    """Compact DiskMan health/temperature chip with subtle bottom indicator bar."""

    clicked = pyqtSignal()

    def __init__(self, icon_type: str, label_text: str, accent: str, fill_ratio: float = 0.55, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(32)
        vl = QVBoxLayout(self)
        vl.setContentsMargins(6, 4, 6, 3)
        vl.setSpacing(3)

        top = QHBoxLayout()
        top.setSpacing(5)
        self._icon = QLabel()
        self._icon.setFixedSize(14, 14)
        self._icon.setAlignment(Qt.AlignCenter)
        self._text = QLabel(label_text)
        top.addWidget(self._icon)
        top.addWidget(self._text, 1)
        vl.addLayout(top)

        self._track = QFrame()
        self._track.setFixedHeight(3)
        tl = QHBoxLayout(self._track)
        tl.setContentsMargins(0, 0, 0, 0)
        self._bar = QFrame()
        self._bar.setFixedHeight(3)
        tl.addWidget(self._bar, max(1, int(fill_ratio * 100)))
        tl.addStretch(max(0, 100 - max(1, int(fill_ratio * 100))))
        vl.addWidget(self._track)

        self._last_icon_type = icon_type
        self._last_accent = accent
        self.apply_theme()
        self.set_state(icon_type, label_text, accent)

    def apply_theme(self, theme_setting: str = None):
        if theme_setting is None:
            theme_setting = SettingsService().get("theme", "Light (Default)")
        t = get_theme_tokens(theme_setting)
        self.setStyleSheet(f"""
            DiskManTelemetryChip {{
                background: {t['subtle_bg']}; border: 1px solid {t['border']}; border-radius: 4px;
            }}
            DiskManTelemetryChip:hover {{
                background: {t['hover_bg']}; border-color: {t['border_strong']};
            }}
        """)
        self._text.setStyleSheet(
            f"font-size: 11px; font-weight: 600; color: {t['text_primary']}; border: none; background: transparent;"
        )
        self._track.setStyleSheet(f"background: {t['progress_track']}; border-radius: 1px; border: none;")

    def set_state(self, icon_type: str, label_text: str, accent: str):
        self._last_icon_type = icon_type
        self._last_accent = accent
        self._text.setText(label_text)
        self._icon.setPixmap(load_svg_icon(icon_type, accent, 13).pixmap(13, 13))
        self._icon.setStyleSheet("border: none; background: transparent;")
        self._bar.setStyleSheet(f"background: {accent}; border-radius: 1px; border: none;")

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
            event.accept()
        else:
            super().mousePressEvent(event)


class DiskManPartitionBlock(QWidget):
    """Single DiskMan partition tile: progress bar above + 2-line caption below."""

    clicked = pyqtSignal(str, str, dict)

    def __init__(self, part: dict, low_space_warning_enabled: bool = True, dark_mode: bool = False, parent=None):
        super().__init__(parent)
        self.part = part
        self.label = part.get("device") or part.get("label") or "Partition"
        self.part_type = part.get("type", "Primary")
        self.total_bytes = float(part.get("total", 0) or 0)
        self.used_bytes = float(part.get("used", 0) or 0)
        self.pct = (self.used_bytes / self.total_bytes * 100.0) if self.total_bytes > 0 else 0.0
        self.is_unallocated = self.part_type == "Unallocated"
        has_volume = bool(part.get("mount_point")) or (":" in self.label and not self.label.startswith("*:"))
        self.is_critical = (
            bool(low_space_warning_enabled)
            and (not self.is_unallocated)
            and has_volume
            and self.pct >= 85.0
            and self.total_bytes >= 2 * (1024 ** 3)
        )
        self.dark_mode = bool(dark_mode)
        self.selected = False
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumWidth(64)
        self.setFixedHeight(84)

    def set_dark_mode(self, dark_mode: bool):
        self.dark_mode = bool(dark_mode)
        self.update()

    def set_selected(self, selected: bool):
        self.selected = selected
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.label, self.part_type, self.part)
            event.accept()
        else:
            super().mousePressEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        w = self.width()
        h = self.height()

        if self.selected:
            painter.setPen(QPen(QColor("#3b82f6" if self.dark_mode else "#2d7fea"), 1.5))
            painter.setBrush(QBrush(QColor("#172554" if self.dark_mode else "#f9fbff")))
            painter.drawRoundedRect(QRectF(1.0, 1.0, max(8.0, w - 2.0), h - 2.0), 5.0, 5.0)

        pad = 6
        bar_rect = QRect(pad, pad, max(12, w - 2 * pad), 26)

        if self.is_unallocated:
            track_color = QColor("#263346" if self.dark_mode else "#f1f5f9")
            fill_color = QColor("#475569" if self.dark_mode else "#cbd5e1")
        elif self.is_critical:
            track_color = QColor("#4c1d1d" if self.dark_mode else "#f7d8d8")
            fill_color = QColor("#e06c6c")
        elif self.part_type == "Logical":
            track_color = QColor("#163d35" if self.dark_mode else "#e2f3ef")
            fill_color = QColor("#45b39d")
        else:
            track_color = QColor("#1e3454" if self.dark_mode else "#e8edf5")
            fill_color = QColor("#6ba2f7")

        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(track_color))
        painter.drawRoundedRect(bar_rect, 3, 3)

        if not self.is_unallocated and self.total_bytes > 0:
            ratio = max(0.06, min(1.0, self.used_bytes / self.total_bytes)) if self.used_bytes > 0 else 0.0
            fill_w = int(bar_rect.width() * ratio)
            if fill_w > 0:
                painter.setBrush(QBrush(fill_color))
                painter.drawRoundedRect(
                    QRect(bar_rect.x(), bar_rect.y(), fill_w, bar_rect.height()), 3, 3
                )
        elif self.is_unallocated:
            pen = QPen(QColor("#475569" if self.dark_mode else "#cbd5e1"), 1, Qt.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(bar_rect, 3, 3)

        fs = self.part.get("file_system", "")
        if self.is_unallocated:
            line1 = "Unallocated"
        elif fs and fs != "N/A":
            line1 = f"{self.label} ({fs})"
        else:
            line1 = self.label

        font1 = QFont("Arial", 9, QFont.Bold)
        painter.setFont(font1)
        if self.selected and not self.is_unallocated:
            line1_color = QColor("#60a5fa" if self.dark_mode else "#2563eb")
        elif self.is_unallocated:
            line1_color = QColor("#94a3b8" if self.dark_mode else "#64748b")
        else:
            line1_color = QColor("#f1f5f9" if self.dark_mode else "#1e293b")
        painter.setPen(QPen(line1_color))
        fm1 = painter.fontMetrics()
        elided1 = fm1.elidedText(line1, Qt.ElideRight, w - 2 * pad)
        painter.drawText(QRect(pad, 36, w - 2 * pad, 18), Qt.AlignLeft | Qt.AlignVCenter, elided1)

        cap_text = format_capacity(self.total_bytes)
        font2 = QFont("Arial", 8)
        painter.setFont(font2)
        secondary = "#94a3b8" if self.dark_mode else "#64748b"
        painter.setPen(QPen(QColor("#f87171" if (self.is_critical and self.dark_mode) else ("#dc2626" if self.is_critical else secondary))))
        fm2 = painter.fontMetrics()
        max_cap_w = w - 2 * pad - (18 if self.is_critical else 0)
        elided2 = fm2.elidedText(cap_text, Qt.ElideRight, max(20, max_cap_w))
        painter.drawText(QRect(pad, 54, max_cap_w, 16), Qt.AlignLeft | Qt.AlignVCenter, elided2)

        if self.is_critical:
            cap_w = min(max_cap_w, fm2.horizontalAdvance(elided2))
            badge_x = pad + 4 + cap_w
            if badge_x + 13 <= w - 2:
                painter.setPen(Qt.NoPen)
                painter.setBrush(QBrush(QColor("#dc2626")))
                painter.drawEllipse(badge_x, 56, 12, 12)
                painter.setPen(QPen(QColor("#ffffff")))
                b_font = QFont("Arial", 8, QFont.Bold)
                painter.setFont(b_font)
                painter.drawText(QRect(badge_x, 56, 12, 12), Qt.AlignCenter, "!")


class DiskManDiskCard(QFrame):
    """DiskMan physical/virtual disk card with proportional partition bar, Detach action, and click selection."""

    diskSelected = pyqtSignal(str)
    partitionSelected = pyqtSignal(str, str, str, dict)
    detachRequested = pyqtSignal(str)

    def __init__(self, disk_info, disk_index: int = 0, partitions=None, parent=None):
        super().__init__(parent)
        self.disk_info = disk_info
        self.disk_index = disk_index
        self._display_partitions = list(partitions) if partitions is not None else list(disk_info.partitions or [])
        self.is_disk_selected = False
        self.selected_part_label = None
        self.part_blocks = {}
        self._theme_tokens = get_theme_tokens(SettingsService().get("theme", "Light (Default)"))
        self.setCursor(Qt.PointingHandCursor)
        self._setup_ui()
        self._update_card_style()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 10)
        layout.setSpacing(6)

        t = self._theme_tokens
        hdr = QHBoxLayout()
        hdr.setSpacing(7)

        self._icon_lbl = QLabel()
        self._icon_lbl.setFixedSize(22, 22)
        icon = load_svg_icon("disk_drive", t["text_secondary"], 19)
        if not icon.isNull():
            self._icon_lbl.setPixmap(icon.pixmap(19, 19))
        hdr.addWidget(self._icon_lbl)

        has_system = any(p.get("system") for p in self.disk_info.partitions)
        if has_system:
            sys_lbl = QLabel("OS")
            sys_lbl.setFixedSize(22, 16)
            sys_lbl.setAlignment(Qt.AlignCenter)
            sys_lbl.setStyleSheet(
                f"background: {t['accent_soft']}; color: {t['accent']}; border-radius: 3px; "
                "font-size: 9px; font-weight: bold;"
            )
            hdr.addWidget(sys_lbl)

        self.title_lbl = QLabel(f"Disk {self.disk_index}")
        hdr.addWidget(self.title_lbl)

        model_txt = self.disk_info.model or self.disk_info.name
        self.model_lbl = QLabel(f"({model_txt})")
        hdr.addWidget(self.model_lbl)

        settings = SettingsService()
        low_space_enabled = bool(settings.get("low_space_warning", True))
        health_status = getattr(self.disk_info, "health_status", "Unavailable")
        temp = getattr(self.disk_info, "temperature_c", None)
        has_low_space = low_space_enabled and any(
            (p.get("percent", 0) >= 85 and p.get("total", 0) >= 2 * 1024 ** 3 and not p.get("device", "").startswith("*:"))
            for p in self.disk_info.partitions
        )
        has_caution = health_status in ("Caution", "Warning", "Bad", "Critical") or has_low_space
        if has_caution:
            warn_lbl = QLabel("!")
            warn_lbl.setFixedSize(16, 15)
            warn_lbl.setAlignment(Qt.AlignCenter)
            temp_txt = f"{temp}°C" if temp is not None else "Temperature Unavailable"
            warn_lbl.setToolTip(f"Disk Health: {health_status} ({temp_txt})")
            warn_lbl.setStyleSheet(
                "background: #f59e0b; color: #ffffff; border-radius: 3px; font-size: 10px; font-weight: bold;"
            )
            hdr.addWidget(warn_lbl)

        is_virtual = bool(getattr(self.disk_info, "is_virtual", False)) or getattr(self.disk_info, "disk_type", "") == "Virtual VHDX"
        if is_virtual:
            self.detach_btn = QPushButton("Detach")
            self.detach_btn.setFixedHeight(20)
            self.detach_btn.setCursor(Qt.PointingHandCursor)
            self.detach_btn.setToolTip("Detach this virtual disk image")
            self.detach_btn.setStyleSheet(f"""
                QPushButton {{
                    background: transparent; color: #dc2626; border: 1px solid #fca5a5;
                    border-radius: 4px; font-size: 10px; font-weight: 600; padding: 0 8px;
                }}
                QPushButton:hover {{ background: #fef2f2; }}
            """)
            self.detach_btn.clicked.connect(lambda _=False: self.detachRequested.emit(self.disk_info.device))
            hdr.addWidget(self.detach_btn)

        hdr.addStretch()

        layout_type = getattr(self.disk_info, "layout_type", "Basic")
        pt_table = getattr(self.disk_info, "partition_table", "GPT")
        self.meta_lbl = QLabel(f"{self.disk_info.size_gb:.2f} GB  {layout_type}, {pt_table}")
        hdr.addWidget(self.meta_lbl)

        layout.addLayout(hdr)

        bar_row = QHBoxLayout()
        bar_row.setContentsMargins(18, 0, 0, 0)
        bar_row.setSpacing(6)

        total_bytes = sum(max(1, int(p.get("total", 0) or 0)) for p in self._display_partitions)
        is_dark = t["mode"] == "dark"
        for part in self._display_partitions:
            block = DiskManPartitionBlock(part, low_space_warning_enabled=low_space_enabled, dark_mode=is_dark)
            block.clicked.connect(self._on_block_clicked)
            part_bytes = max(1, int(part.get("total", 0) or 0))
            raw_pct = (part_bytes / total_bytes) * 100.0 if total_bytes > 0 else 10.0
            stretch = max(9, int(round(raw_pct)))
            bar_row.addWidget(block, stretch)
            self.part_blocks[block.label] = block

        layout.addLayout(bar_row)

        self.op_progress_frame = QFrame()
        self.op_progress_frame.setStyleSheet(f"""
            QFrame {{
                background: {t['accent_soft']}; border: 1px solid {t['accent_border']}; border-radius: 5px;
            }}
        """)
        opf_l = QVBoxLayout(self.op_progress_frame)
        opf_l.setContentsMargins(10, 6, 10, 6)
        opf_l.setSpacing(4)

        opf_hdr = QHBoxLayout()
        opf_hdr.setSpacing(8)
        self.op_progress_label = QLabel("Executing operation...")
        self.op_progress_label.setStyleSheet(f"font-size: 11px; font-weight: 600; color: {t['accent']}; border: none; background: transparent;")
        self.op_pct_label = QLabel("0%")
        self.op_pct_label.setMinimumWidth(42)
        self.op_pct_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.op_pct_label.setStyleSheet(f"font-size: 11px; font-weight: bold; color: {t['accent']}; border: none; background: transparent;")
        opf_hdr.addWidget(self.op_progress_label, 1)
        opf_hdr.addWidget(self.op_pct_label)
        opf_l.addLayout(opf_hdr)

        self.op_progress_bar = QProgressBar()
        self.op_progress_bar.setRange(0, 100)
        self.op_progress_bar.setValue(0)
        self.op_progress_bar.setFixedHeight(7)
        self.op_progress_bar.setTextVisible(False)
        self.op_progress_bar.setStyleSheet(f"""
            QProgressBar {{ background: {t['progress_track']}; border-radius: 3px; border: none; }}
            QProgressBar::chunk {{ background: {t['accent']}; border-radius: 3px; }}
        """)
        opf_l.addWidget(self.op_progress_bar)
        self.op_progress_frame.setVisible(False)
        layout.addWidget(self.op_progress_frame)

    def apply_theme(self, theme_setting: str):
        self._theme_tokens = get_theme_tokens(theme_setting)
        is_dark = self._theme_tokens["mode"] == "dark"
        for block in self.part_blocks.values():
            block.set_dark_mode(is_dark)
        self._update_card_style()

    def set_active_progress(self, text: str, pct: int, active: bool):
        self.op_progress_frame.setVisible(bool(active))
        if active:
            clamped = max(0, min(100, int(pct)))
            self.op_progress_label.setText(text or "Executing...")
            self.op_pct_label.setText(f"{clamped}%")
            self.op_progress_bar.setValue(clamped)

    def _on_block_clicked(self, label: str, part_type: str, part_dict: dict):
        self.partitionSelected.emit(self.disk_info.device, label, part_type, part_dict)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.diskSelected.emit(self.disk_info.device)
            event.accept()
        else:
            super().mousePressEvent(event)

    def set_selection(self, disk_selected: bool, selected_part_label: str = None):
        self.is_disk_selected = disk_selected
        self.selected_part_label = selected_part_label
        for lbl, block in self.part_blocks.items():
            block.set_selected(disk_selected and selected_part_label == lbl)
        self._update_card_style()

    def _update_card_style(self):
        t = self._theme_tokens
        if self.is_disk_selected:
            self.setStyleSheet(f"""
                DiskManDiskCard {{
                    background-color: {t['card_bg']};
                    border: 2px solid {t['accent']};
                    border-radius: 6px;
                }}
            """)
            self.title_lbl.setStyleSheet(f"font-size: 13px; font-weight: bold; color: {t['accent']};")
            self.model_lbl.setStyleSheet(f"font-size: 12px; color: {t['text_secondary']};")
        else:
            self.setStyleSheet(f"""
                DiskManDiskCard {{
                    background-color: {t['card_bg']};
                    border: 1px solid {t['border']};
                    border-radius: 6px;
                }}
                DiskManDiskCard:hover {{
                    border: 1px solid {t['accent_border']};
                }}
            """)
            self.title_lbl.setStyleSheet(f"font-size: 13px; font-weight: bold; color: {t['text_primary']};")
            self.model_lbl.setStyleSheet(f"font-size: 12px; color: {t['text_secondary']};")
        if hasattr(self, "meta_lbl"):
            self.meta_lbl.setStyleSheet(f"font-size: 12px; color: {t['text_secondary']};")


class DiscoveryPage(QWidget):
    """DiskMan Discovery page: storage overview, health alerts, and quick actions."""

    navigateRequested = pyqtSignal(str)

    def __init__(self, disk_manager, parent=None):
        super().__init__(parent)
        self.disk_manager = disk_manager
        self._setup_ui()

    def _setup_ui(self):
        self.setObjectName("pageSurface")
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(16)

        hdr = QHBoxLayout()
        title = QLabel("Discovery")
        title.setStyleSheet("font-size: 17px; font-weight: bold;")
        hdr.addWidget(title)
        hdr.addStretch()
        refresh_btn = QPushButton("  Refresh Scan")
        refresh_btn.setIcon(load_svg_icon("refresh", "#475569", 15))
        refresh_btn.setFixedHeight(32)
        refresh_btn.setCursor(Qt.PointingHandCursor)
        refresh_btn.setStyleSheet("""
            QPushButton {
                background: #f8fafc; color: #334155; border: 1px solid #e2e8f0;
                border-radius: 5px; font-size: 12px; font-weight: 600; padding: 0 12px;
            }
            QPushButton:hover { background: #f1f5f9; }
        """)
        refresh_btn.clicked.connect(self.reload_summary)
        hdr.addWidget(refresh_btn)
        root.addLayout(hdr)

        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(12)
        self._kpi_labels = {}
        for key, label, val, accent in [
            ("disks", "Detected Disks", "0 Drives", "#2d7fea"),
            ("capacity", "Total Capacity", "0 GB", "#3b82f6"),
            ("unallocated", "Unallocated Space", "0 GB", "#64748b"),
            ("alerts", "Storage Alerts", "All Healthy", "#16a34a"),
        ]:
            card = QFrame()
            card.setObjectName("dialogCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(14, 12, 14, 12)
            cl.setSpacing(4)
            k = QLabel(label)
            k.setStyleSheet("font-size: 11px; color: #64748b; font-weight: 600; border: none;")
            v = QLabel(val)
            v.setStyleSheet(f"font-size: 18px; font-weight: bold; color: {accent}; border: none;")
            cl.addWidget(k)
            cl.addWidget(v)
            self._kpi_labels[key] = v
            kpi_row.addWidget(card, 1)
        root.addLayout(kpi_row)

        rec_hdr = QLabel("System Health & Optimization Recommendations")
        rec_hdr.setStyleSheet("font-size: 14px; font-weight: bold; margin-top: 4px;")
        root.addWidget(rec_hdr)

        self.rec_container = QVBoxLayout()
        self.rec_container.setSpacing(8)
        root.addLayout(self.rec_container)

        quick_hdr = QLabel("Quick Launch Wizards")
        quick_hdr.setStyleSheet("font-size: 14px; font-weight: bold; margin-top: 6px;")
        root.addWidget(quick_hdr)

        grid = QHBoxLayout()
        grid.setSpacing(12)
        for page_name, desc, icon_name, color in [
            ("Partition Manager", "Resize, move, format, create, and inspect all disk partitions.", "disk_management", "#2d7fea"),
            ("Disk Clone", "Clone an entire disk or migrate your OS to a faster SSD.", "clone_disk", "#16a34a"),
            ("Disk Converter", "Convert seamlessly between MBR and GPT or FAT32 and NTFS.", "disk_converter", "#7c3aed"),
            ("Partition Recovery", "Scan for deleted or lost partitions and restore data safely.", "recovery", "#ea580c"),
        ]:
            card = QFrame()
            card.setObjectName("dialogCard")
            vl = QVBoxLayout(card)
            vl.setContentsMargins(14, 14, 14, 14)
            vl.setSpacing(8)
            top = QHBoxLayout()
            ic = QLabel()
            ic.setFixedSize(32, 32)
            ic.setAlignment(Qt.AlignCenter)
            ic.setPixmap(load_svg_icon(icon_name, color, 20).pixmap(20, 20))
            ic.setStyleSheet(f"background: {hex_to_rgba(color, 0.12)}; border-radius: 6px; border: none;")
            top.addWidget(ic)
            tl = QLabel(page_name)
            tl.setStyleSheet("font-size: 13px; font-weight: bold; border: none;")
            top.addWidget(tl, 1)
            vl.addLayout(top)
            dl = QLabel(desc)
            dl.setWordWrap(True)
            dl.setStyleSheet("font-size: 11px; color: #64748b; border: none;")
            vl.addWidget(dl)
            vl.addStretch()
            btn = QPushButton("Open")
            btn.setFixedHeight(28)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setStyleSheet("""
                QPushButton {
                    background: #eff6ff; color: #2563eb; border: 1px solid #bfdbfe;
                    border-radius: 4px; font-size: 12px; font-weight: 600;
                }
                QPushButton:hover { background: #2d7fea; color: white; border-color: #2d7fea; }
            """)
            btn.clicked.connect(lambda _, p=page_name: self.navigateRequested.emit(p))
            vl.addWidget(btn)
            grid.addWidget(card, 1)

        root.addLayout(grid)
        root.addStretch()
        self.reload_summary()

    def reload_summary(self):
        disks = self.disk_manager.get_physical_disks()
        total_bytes = sum(d.size_bytes for d in disks)
        unalloc_bytes = sum(
            p.get("total", 0) for d in disks for p in d.partitions if p.get("type") == "Unallocated"
        )
        low_space_enabled = bool(SettingsService().get("low_space_warning", True))
        critical_parts = [
            (d, p) for d in disks for p in d.partitions
            if low_space_enabled
            and p.get("type") != "Unallocated"
            and (bool(p.get("mount_point")) or (":" in p.get("device", "") and not p.get("device", "").startswith("*:")))
            and p.get("total", 0) >= 2 * (1024 ** 3)
            and (p.get("used", 0) / max(1, p.get("total", 1))) >= 0.85
        ]

        self._kpi_labels["disks"].setText(f"{len(disks)} Drives")
        self._kpi_labels["capacity"].setText(format_capacity(total_bytes))
        self._kpi_labels["unallocated"].setText(format_capacity(unalloc_bytes))
        self._kpi_labels["alerts"].setText(
            f"{len(critical_parts)} Warning(s)" if critical_parts else "All Healthy"
        )
        self._kpi_labels["alerts"].setStyleSheet(
            f"font-size: 18px; font-weight: bold; color: {'#dc2626' if critical_parts else '#16a34a'}; border: none;"
        )

        while self.rec_container.count():
            item = self.rec_container.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        recommendations = []
        for d, p in critical_parts:
            pct = p.get("used", 0) / max(1, p.get("total", 1)) * 100
            recommendations.append((
                f"Low Free Space on {p.get('device')} ({pct:.0f}% used)",
                f"Partition {p.get('device')} on {d.model} is nearly full. Extend it using adjacent unallocated space or clean temporary files.",
                "Resize / Extend",
                "Partition Manager",
                "#dc2626",
                "warning",
            ))
        if unalloc_bytes > 0:
            recommendations.append((
                f"{format_capacity(unalloc_bytes)} Unallocated Space Available",
                "You can create a new partition or merge unallocated space into an existing volume.",
                "Manage Space",
                "Partition Manager",
                "#2d7fea",
                "create_partition",
            ))
        recommendations.append((
            "Check Disk S.M.A.R.T. Health & I/O Throughput",
            "Monitor live sequential read/write speeds, IOPS, latency, and drive temperature.",
            "Open Performance",
            "Performance",
            "#16a34a",
            "performance",
        ))

        for title_txt, sub_txt, btn_txt, target_page, color, icon_name in recommendations:
            row = QFrame()
            row.setObjectName("dialogCard")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(14, 10, 14, 10)
            rl.setSpacing(12)
            ic = QLabel()
            ic.setFixedSize(28, 28)
            ic.setAlignment(Qt.AlignCenter)
            ic.setPixmap(load_svg_icon(icon_name, color, 18).pixmap(18, 18))
            ic.setStyleSheet(f"background: {hex_to_rgba(color, 0.12)}; border-radius: 14px; border: none;")
            rl.addWidget(ic)
            txt = QVBoxLayout()
            txt.setSpacing(2)
            t = QLabel(title_txt)
            t.setStyleSheet("font-size: 13px; font-weight: bold; border: none;")
            s = QLabel(sub_txt)
            s.setStyleSheet("font-size: 11px; color: #64748b; border: none;")
            txt.addWidget(t)
            txt.addWidget(s)
            rl.addLayout(txt, 1)
            action_btn = QPushButton(btn_txt)
            action_btn.setFixedHeight(30)
            action_btn.setCursor(Qt.PointingHandCursor)
            action_btn.setStyleSheet(f"""
                QPushButton {{
                    background: {color}; color: white; border: none;
                    border-radius: 4px; font-size: 12px; font-weight: 600; padding: 0 14px;
                }}
                QPushButton:hover {{ opacity: 0.9; }}
            """)
            action_btn.clicked.connect(lambda _, p=target_page: self.navigateRequested.emit(p))
            rl.addWidget(action_btn)
            self.rec_container.addWidget(row)


class _CloneWorker(QThread):
    progressUpdated = pyqtSignal(int, str)
    finished = pyqtSignal(dict)

    def __init__(self, disk_manager, mode: str, src_dev: str, dst_dev: str, sector_by_sector: bool):
        super().__init__()
        self.disk_manager = disk_manager
        self.mode = mode
        self.src_dev = src_dev
        self.dst_dev = dst_dev
        self.sector_by_sector = sector_by_sector

    def run(self):
        svc = ToolkitService(self.disk_manager)
        def _cb(p, step=""):
            self.progressUpdated.emit(int(round(max(0.0, min(1.0, p)) * 100)), step or "Cloning sectors...")
        if self.mode == "Clone OS Disk":
            res = svc.migrate_os_to_ssd(self.src_dev, self.dst_dev, progress_callback=_cb)
        else:
            mode_arg = "sector-by-sector" if self.sector_by_sector else "intelligent"
            res = svc.clone_disk(self.src_dev, self.dst_dev, mode=mode_arg, progress_callback=_cb)
        self.finished.emit(res)


class DiskClonePage(QWidget):
    """DiskMan Disk Clone & OS Migration page."""

    cloneQueued = pyqtSignal(str, str, str, dict)  # mode, source_disk, target_disk, params
    cloneCompleted = pyqtSignal(str, str, dict)     # src_dev, dst_dev, result

    def __init__(self, disk_manager, parent=None):
        super().__init__(parent)
        self.disk_manager = disk_manager
        self._disks = []
        self._mode = "Clone Data Disk"
        self._clone_worker = None
        self._setup_ui()
        self.refresh_disks()

    def _setup_ui(self):
        self.setObjectName("pageSurface")
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(14)

        title = QLabel("Disk Clone")
        title.setStyleSheet("font-size: 17px; font-weight: bold;")
        root.addWidget(title)

        sub = QLabel("Clone an entire physical disk, migrate OS to SSD, or duplicate a partition safely.")
        sub.setStyleSheet("font-size: 12px; color: #64748b;")
        root.addWidget(sub)

        # Mode selector cards
        modes_row = QHBoxLayout()
        modes_row.setSpacing(10)
        self._mode_btns = {}
        for mode_name, desc, icon_name in [
            ("Clone OS Disk", "Migrate system and boot partitions to a new SSD.", "os_migration"),
            ("Clone Data Disk", "Copy all partitions and data to another drive.", "clone_disk"),
            ("Clone Partition", "Duplicate a single partition to target space.", "copy_partition"),
        ]:
            card = _ModeCard(mode_name, desc, icon_name, selected=(mode_name == self._mode))
            card.clicked.connect(lambda m=mode_name: self._select_mode(m))
            self._mode_btns[mode_name] = card
            modes_row.addWidget(card, 1)
        root.addLayout(modes_row)

        # Side-by-side Source -> Target visual cards
        cols = QHBoxLayout()
        cols.setSpacing(14)

        self.src_frame, self.src_combo, self.src_preview = self._build_disk_selector_panel("Source Disk")
        self.dst_frame, self.dst_combo, self.dst_preview = self._build_disk_selector_panel("Target Disk")
        self.src_combo.currentIndexChanged.connect(self._refresh_previews)
        self.dst_combo.currentIndexChanged.connect(self._refresh_previews)

        arrow_lbl = QLabel("→")
        arrow_lbl.setAlignment(Qt.AlignCenter)
        arrow_lbl.setStyleSheet("font-size: 24px; font-weight: bold; color: #2d7fea;")
        arrow_lbl.setFixedWidth(30)

        cols.addWidget(self.src_frame, 1)
        cols.addWidget(arrow_lbl)
        cols.addWidget(self.dst_frame, 1)
        root.addLayout(cols, 1)

        # Options card + inline real-time progress bar
        opts = QFrame()
        opts.setObjectName("dialogCard")
        opts_outer = QVBoxLayout(opts)
        opts_outer.setContentsMargins(16, 12, 16, 12)
        opts_outer.setSpacing(10)

        ol = QHBoxLayout()
        ol.setSpacing(16)
        self.chk_ssd = QCheckBox("Optimize for SSD (4K Alignment)")
        self.chk_ssd.setChecked(True)
        self.chk_verify = QCheckBox("Verify cloned sectors")
        self.chk_verify.setChecked(True)
        self.chk_sector = QCheckBox("Sector-by-sector clone")
        for chk in (self.chk_ssd, self.chk_verify, self.chk_sector):
            chk.setStyleSheet("font-size: 12px;")
            ol.addWidget(chk)
        ol.addStretch()

        self.queue_btn = QPushButton("  Queue Clone Task")
        self.queue_btn.setIcon(load_svg_icon("tasks", "#2d7fea", 15))
        self.queue_btn.setFixedHeight(34)
        self.queue_btn.setCursor(Qt.PointingHandCursor)
        self.queue_btn.setStyleSheet("""
            QPushButton {
                background: transparent; color: #2d7fea; border: 1px solid #2d7fea;
                border-radius: 5px; font-size: 12px; font-weight: bold; padding: 0 14px;
            }
            QPushButton:hover { background: rgba(45, 127, 234, 0.12); }
        """)
        self.queue_btn.clicked.connect(self._on_queue_clone)
        ol.addWidget(self.queue_btn)

        self.clone_now_btn = QPushButton("  Clone Now")
        self.clone_now_btn.setIcon(load_svg_icon("clone_disk", "#ffffff", 16))
        self.clone_now_btn.setFixedHeight(34)
        self.clone_now_btn.setCursor(Qt.PointingHandCursor)
        self.clone_now_btn.setStyleSheet("""
            QPushButton {
                background: #2d7fea; color: white; border: none;
                border-radius: 5px; font-size: 12px; font-weight: bold; padding: 0 16px;
            }
            QPushButton:hover { background: #1d6fd8; }
            QPushButton:disabled { background: #93c5fd; }
        """)
        self.clone_now_btn.clicked.connect(self._on_execute_clone_now)
        ol.addWidget(self.clone_now_btn)
        opts_outer.addLayout(ol)

        self.clone_prog_row = QFrame()
        self.clone_prog_row.setStyleSheet("border: none; background: transparent;")
        cpl = QVBoxLayout(self.clone_prog_row)
        cpl.setContentsMargins(0, 2, 0, 0)
        cpl.setSpacing(4)
        cp_top = QHBoxLayout()
        self.clone_progress_label = QLabel("Ready to clone")
        self.clone_progress_label.setStyleSheet("font-size: 11px; font-weight: 600; border: none;")
        self.clone_pct_label = QLabel("0%")
        self.clone_pct_label.setMinimumWidth(48)
        self.clone_pct_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.clone_pct_label.setStyleSheet("font-size: 11px; color: #2d7fea; font-weight: bold; border: none;")
        cp_top.addWidget(self.clone_progress_label, 1)
        cp_top.addWidget(self.clone_pct_label)
        cpl.addLayout(cp_top)
        self.clone_progress_bar = QProgressBar()
        self.clone_progress_bar.setRange(0, 100)
        self.clone_progress_bar.setValue(0)
        self.clone_progress_bar.setFixedHeight(8)
        self.clone_progress_bar.setTextVisible(False)
        cpl.addWidget(self.clone_progress_bar)
        self.clone_prog_row.setVisible(False)
        opts_outer.addWidget(self.clone_prog_row)

        root.addWidget(opts)

    def _build_disk_selector_panel(self, heading: str):
        frame = QFrame()
        frame.setObjectName("dialogCard")
        vl = QVBoxLayout(frame)
        vl.setContentsMargins(14, 14, 14, 14)
        vl.setSpacing(10)

        lbl = QLabel(heading)
        lbl.setStyleSheet("font-size: 13px; font-weight: bold; border: none;")
        vl.addWidget(lbl)

        combo = QComboBox()
        combo.setFixedHeight(34)
        vl.addWidget(combo)

        preview_container = QVBoxLayout()
        preview_container.setContentsMargins(0, 4, 0, 0)
        vl.addLayout(preview_container)
        vl.addStretch()
        return frame, combo, preview_container

    def apply_theme(self, theme_setting: str):
        self._update_mode_styles()
        self._refresh_previews()

    def _select_mode(self, mode_name: str):
        self._mode = mode_name
        self._update_mode_styles()

    def _update_mode_styles(self):
        for name, card in self._mode_btns.items():
            card.set_selected(name == self._mode)

    def refresh_disks(self):
        self._disks = self.disk_manager.get_physical_disks()
        self.src_combo.blockSignals(True)
        self.dst_combo.blockSignals(True)
        self.src_combo.clear()
        self.dst_combo.clear()
        for idx, d in enumerate(self._disks):
            text = f"Disk {idx} — {d.model} ({d.size_gb:.2f} GB)"
            self.src_combo.addItem(text, d.device)
            self.dst_combo.addItem(text, d.device)
        if len(self._disks) > 1:
            self.dst_combo.setCurrentIndex(1)
        self.src_combo.blockSignals(False)
        self.dst_combo.blockSignals(False)
        self._refresh_previews()

    def _refresh_previews(self):
        for container, combo in ((self.src_preview, self.src_combo), (self.dst_preview, self.dst_combo)):
            while container.count():
                item = container.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
            dev = combo.currentData()
            for idx, d in enumerate(self._disks):
                if d.device == dev:
                    card = DiskManDiskCard(d, idx)
                    card.set_selection(combo is self.src_combo)
                    container.addWidget(card)
                    break

    def _on_queue_clone(self):
        src_dev = self.src_combo.currentData()
        dst_dev = self.dst_combo.currentData()
        if not src_dev or not dst_dev:
            return
        self.cloneQueued.emit(
            self._mode,
            src_dev,
            dst_dev,
            {
                "source_disk_id": src_dev,
                "target_disk_id": dst_dev,
                "verify": self.chk_verify.isChecked(),
                "sector_by_sector": self.chk_sector.isChecked(),
                "ssd_align": self.chk_ssd.isChecked(),
            },
        )

    def _on_execute_clone_now(self):
        src_dev = self.src_combo.currentData()
        dst_dev = self.dst_combo.currentData()
        if not src_dev or not dst_dev or src_dev == dst_dev:
            self.clone_prog_row.setVisible(True)
            self.clone_progress_label.setText("Select different Source and Target disks before cloning.")
            self.clone_pct_label.setText("")
            return
        self.clone_now_btn.setEnabled(False)
        self.queue_btn.setEnabled(False)
        self.clone_prog_row.setVisible(True)
        self.clone_progress_bar.setValue(0)
        self.clone_pct_label.setText("0%")
        self.clone_progress_label.setText(f"Starting {self._mode} ({src_dev} -> {dst_dev})...")

        self._clone_worker = _CloneWorker(
            self.disk_manager, self._mode, src_dev, dst_dev, self.chk_sector.isChecked()
        )
        self._clone_worker.progressUpdated.connect(self._on_clone_progress)
        self._clone_worker.finished.connect(lambda res, s=src_dev, d=dst_dev: self._on_clone_finished(s, d, res))
        self._clone_worker.start()

    def _on_clone_progress(self, pct: int, step: str):
        self.clone_progress_bar.setValue(pct)
        self.clone_pct_label.setText(f"{pct}%")
        if step:
            self.clone_progress_label.setText(step)

    def _on_clone_finished(self, src_dev: str, dst_dev: str, result: dict):
        self.clone_now_btn.setEnabled(True)
        self.queue_btn.setEnabled(True)
        self.clone_progress_bar.setValue(100 if result.get("success") else 0)
        self.clone_pct_label.setText("100%" if result.get("success") else "Failed")
        self.clone_progress_label.setText(result.get("message", "Clone completed."))
        self.refresh_disks()
        self.cloneCompleted.emit(src_dev, dst_dev, result)


class _RecoveryScanWorker(QThread):
    progressUpdated = pyqtSignal(int, str)
    finished = pyqtSignal(str, list, str)

    def __init__(self, disk_dev: str, scan_type: str):
        super().__init__()
        self.disk_dev = disk_dev
        self.scan_type = scan_type

    def run(self):
        op = RecoverPartitionOperation(self.disk_dev, scan_type=self.scan_type)
        op.on_progress(
            lambda p: self.progressUpdated.emit(
                int(round(max(0.0, min(1.0, p)) * 100)),
                getattr(op, "current_step", "Scanning sectors..."),
            )
        )
        res = op.execute()
        entries = DiskStateStore.get_instance().get_deleted_partitions(self.disk_dev)
        self.finished.emit(self.disk_dev, entries, res.message)


class PartitionRecoveryPage(QWidget):
    """DiskMan Partition Recovery wizard page."""

    recoverQueued = pyqtSignal(str, str)  # disk_device, scan_type

    def __init__(self, disk_manager, parent=None):
        super().__init__(parent)
        self.disk_manager = disk_manager
        self._disks = []
        self._scan_worker = None
        self._setup_ui()
        self.refresh_disks()

    def _setup_ui(self):
        self.setObjectName("pageSurface")
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(14)

        title = QLabel("Partition Recovery")
        title.setStyleSheet("font-size: 17px; font-weight: bold;")
        root.addWidget(title)

        sub = QLabel("Scan a disk for deleted, formatted, or lost partitions and restore them.")
        sub.setStyleSheet("font-size: 12px; color: #64748b;")
        root.addWidget(sub)

        ctrl = QFrame()
        ctrl.setObjectName("dialogCard")
        cl = QHBoxLayout(ctrl)
        cl.setContentsMargins(14, 10, 14, 10)
        cl.setSpacing(12)

        cl.addWidget(QLabel("Target Disk:"))
        self.disk_combo = QComboBox()
        self.disk_combo.setFixedWidth(280)
        self.disk_combo.setFixedHeight(32)
        cl.addWidget(self.disk_combo)

        cl.addWidget(QLabel("Scan Mode:"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["Quick Scan", "Deep Scan"])
        self.mode_combo.setFixedHeight(32)
        cl.addWidget(self.mode_combo)

        cl.addStretch()

        self.scan_btn = QPushButton("  Start Scan")
        self.scan_btn.setIcon(load_svg_icon("search", "#ffffff", 15))
        self.scan_btn.setFixedHeight(34)
        self.scan_btn.setCursor(Qt.PointingHandCursor)
        self.scan_btn.setStyleSheet("""
            QPushButton {
                background: #2d7fea; color: white; border: none;
                border-radius: 5px; font-size: 12px; font-weight: bold; padding: 0 16px;
            }
            QPushButton:hover { background: #1d6fd8; }
        """)
        self.scan_btn.clicked.connect(self._start_scan)
        cl.addWidget(self.scan_btn)
        root.addWidget(ctrl)

        self.disk_preview_box = QVBoxLayout()
        self.disk_preview_box.setContentsMargins(0, 0, 0, 0)
        root.addLayout(self.disk_preview_box)
        self.disk_combo.currentIndexChanged.connect(self._refresh_disk_preview)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setFixedHeight(10)
        self.progress.setTextVisible(False)
        root.addWidget(self.progress)

        self.status_lbl = QLabel("Select a disk and click Start Scan to search for lost partitions.")
        self.status_lbl.setStyleSheet("font-size: 12px; color: #64748b;")
        root.addWidget(self.status_lbl)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Select", "Partition Label", "File System", "Size", "Recoverability"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        root.addWidget(self.table, 1)

        footer = QHBoxLayout()
        footer.addStretch()
        self.recover_btn = QPushButton("  Queue Partition Recovery")
        self.recover_btn.setIcon(load_svg_icon("recovery", "#ffffff", 15))
        self.recover_btn.setFixedHeight(36)
        self.recover_btn.setEnabled(False)
        self.recover_btn.setCursor(Qt.PointingHandCursor)
        self.recover_btn.setStyleSheet("""
            QPushButton {
                background: #16a34a; color: white; border: none;
                border-radius: 5px; font-size: 13px; font-weight: bold; padding: 0 18px;
            }
            QPushButton:hover { background: #15803d; }
            QPushButton:disabled { background: #cbd5e1; color: #94a3b8; }
        """)
        self.recover_btn.clicked.connect(self._on_recover)
        footer.addWidget(self.recover_btn)
        root.addLayout(footer)

    def refresh_disks(self):
        self._disks = self.disk_manager.get_physical_disks()
        self.disk_combo.blockSignals(True)
        self.disk_combo.clear()
        for idx, d in enumerate(self._disks):
            self.disk_combo.addItem(f"Disk {idx} — {d.model} ({d.size_gb:.2f} GB)", d.device)
        self.disk_combo.blockSignals(False)
        self._refresh_disk_preview()

    def _refresh_disk_preview(self):
        while self.disk_preview_box.count():
            item = self.disk_preview_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        dev = self.disk_combo.currentData()
        for idx, d in enumerate(self._disks):
            if d.device == dev:
                card = DiskManDiskCard(d, idx)
                card.set_selection(True)
                self.disk_preview_box.addWidget(card)
                break

    def _start_scan(self):
        disk_dev = self.disk_combo.currentData()
        if not disk_dev:
            return
        self.progress.setValue(0)
        self.table.setRowCount(0)
        self.recover_btn.setEnabled(False)
        self.scan_btn.setEnabled(False)
        scan_type = "full" if "Deep" in self.mode_combo.currentText() else "quick"
        self.status_lbl.setText(f"Scanning {self.disk_combo.currentText()} ({self.mode_combo.currentText()})...")

        self._scan_worker = _RecoveryScanWorker(disk_dev, scan_type)
        self._scan_worker.progressUpdated.connect(self._on_scan_progress)
        self._scan_worker.finished.connect(self._on_scan_finished)
        self._scan_worker.start()

    def _on_scan_progress(self, pct: int, step: str):
        self.progress.setValue(max(0, min(100, pct)))
        if step:
            self.status_lbl.setText(f"{step} ({pct}%)")

    def _on_scan_finished(self, disk_dev: str, deleted_entries: list, msg: str):
        self.progress.setValue(100)
        self.scan_btn.setEnabled(True)
        self.table.setRowCount(len(deleted_entries))
        for r, entry in enumerate(deleted_entries):
            p = entry.get("partition", {})
            lbl = f"{p.get('device', 'Part')} — {p.get('label', 'Volume')}"
            fs = p.get("file_system", "NTFS")
            sz = format_capacity(p.get("total", 0))
            rec = "Wiped (Low)" if entry.get("wiped") else "Excellent (100%)"

            chk = QTableWidgetItem("✓ Recover")
            chk.setCheckState(Qt.Checked)
            self.table.setItem(r, 0, chk)
            self.table.setItem(r, 1, QTableWidgetItem(lbl))
            self.table.setItem(r, 2, QTableWidgetItem(fs))
            self.table.setItem(r, 3, QTableWidgetItem(sz))
            st = QTableWidgetItem(rec)
            st.setForeground(QColor("#d97706" if entry.get("wiped") else "#16a34a"))
            self.table.setItem(r, 4, st)

        if deleted_entries:
            self.recover_btn.setEnabled(True)
            self.status_lbl.setText(
                f"Scan complete: {len(deleted_entries)} recoverable partition signature(s) found on {disk_dev}."
            )
        else:
            self.recover_btn.setEnabled(False)
            self.status_lbl.setText(
                f"Scan complete: 0 deleted or lost partition signatures found on {disk_dev}."
            )

    def _on_recover(self):
        disk_dev = self.disk_combo.currentData()
        if disk_dev:
            scan_type = "full" if "Deep" in self.mode_combo.currentText() else "quick"
            self.recoverQueued.emit(disk_dev, scan_type)


class _BootableBuildWorker(QThread):
    progressUpdated = pyqtSignal(int, str)
    finished = pyqtSignal(dict)

    def __init__(self, target: str, env_name: str):
        super().__init__()
        self.target = target
        self.env_name = env_name

    def run(self):
        svc = ToolkitService(None)
        res = svc.create_bootable_media(
            self.target,
            os_type=self.env_name,
            progress_callback=lambda p, step="": self.progressUpdated.emit(
                int(round(max(0.0, min(1.0, p)) * 100)),
                step or "Building bootable image...",
            ),
        )
        self.finished.emit(res)


class BootableMediaPage(QWidget):
    """DiskMan Bootable Media Creator page."""

    mediaAction = pyqtSignal(str, str)  # media_type, target

    def __init__(self, parent=None):
        super().__init__(parent)
        self._media_type = "Export ISO"
        self._worker = None
        self._setup_ui()

    def _setup_ui(self):
        self.setObjectName("pageSurface")
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(14)

        title = QLabel("Bootable Media")
        title.setStyleSheet("font-size: 17px; font-weight: bold;")
        root.addWidget(title)

        sub = QLabel("Create a WinPE or Linux rescue USB drive or ISO image to manage disks offline.")
        sub.setStyleSheet("font-size: 12px; color: #64748b;")
        root.addWidget(sub)

        cards = QHBoxLayout()
        cards.setSpacing(12)
        self._cards = {}
        for mtype, desc, icon_name in [
            ("USB Boot Drive", "Write rescue environment directly to a removable USB flash drive.", "boot_manager"),
            ("Export ISO", "Generate a bootable diskman-rescue.iso image for VMs or burning.", "backup"),
            ("Burn CD/DVD", "Write rescue media directly to an optical disc drive.", "disk_converter"),
        ]:
            card = _ModeCard(mtype, desc, icon_name, selected=(mtype == self._media_type))
            card.clicked.connect(lambda m=mtype: self._select_type(m))
            self._cards[mtype] = card
            cards.addWidget(card, 1)
        root.addLayout(cards)

        cfg = QFrame()
        cfg.setObjectName("dialogCard")
        vl = QVBoxLayout(cfg)
        vl.setContentsMargins(16, 14, 16, 14)
        vl.setSpacing(10)

        row1 = QHBoxLayout()
        row1.addWidget(QLabel("Rescue Environment:"))
        self.env_combo = QComboBox()
        self.env_combo.addItems(["Linux Rescue (x64)", "WinPE x64 (UEFI + Legacy BIOS)"])
        self.env_combo.setFixedHeight(32)
        row1.addWidget(self.env_combo, 1)
        vl.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Destination Target:"))
        self.target_input = QLineEdit("/tmp/diskman-rescue.iso")
        self.target_input.setFixedHeight(32)
        row2.addWidget(self.target_input, 1)
        vl.addLayout(row2)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setFixedHeight(10)
        self.progress.setTextVisible(False)
        vl.addWidget(self.progress)

        bottom = QHBoxLayout()
        self.status_lbl = QLabel("Ready to build bootable rescue image.")
        self.status_lbl.setStyleSheet("font-size: 12px; color: #64748b; border: none;")
        bottom.addWidget(self.status_lbl, 1)

        self.create_btn = QPushButton("  Create Bootable Media")
        self.create_btn.setIcon(load_svg_icon("boot_manager", "#ffffff", 16))
        self.create_btn.setFixedHeight(36)
        self.create_btn.setCursor(Qt.PointingHandCursor)
        self.create_btn.setStyleSheet("""
            QPushButton {
                background: #2d7fea; color: white; border: none;
                border-radius: 5px; font-size: 13px; font-weight: bold; padding: 0 18px;
            }
            QPushButton:hover { background: #1d6fd8; }
        """)
        self.create_btn.clicked.connect(self._start_build)
        bottom.addWidget(self.create_btn)
        vl.addLayout(bottom)

        root.addWidget(cfg)
        root.addStretch()

    def _detect_removable_target(self, kind: str) -> str:
        """Detect real removable USB or optical block device on Linux, falling back cleanly."""
        try:
            proc = subprocess.run(
                ["lsblk", "-J", "-d", "-o", "NAME,RM,TYPE,MODEL"],
                capture_output=True, text=True, timeout=3,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                import json as _json
                data = _json.loads(proc.stdout)
                for dev in data.get("blockdevices", []):
                    dtype = str(dev.get("type", "")).lower()
                    rm = bool(dev.get("rm"))
                    name = dev.get("name", "")
                    if kind == "optical" and dtype == "rom" and name:
                        return f"/dev/{name}"
                    if kind == "usb" and rm and dtype == "disk" and name:
                        return f"/dev/{name}"
        except Exception:
            pass
        return "/tmp/diskman-usb.img" if kind == "usb" else "/tmp/diskman-rescue.iso"

    def _select_type(self, mtype: str):
        self._media_type = mtype
        if mtype == "USB Boot Drive":
            self.target_input.setText(self._detect_removable_target("usb"))
        elif mtype == "Export ISO":
            self.target_input.setText("/tmp/diskman-rescue.iso")
        else:
            self.target_input.setText(self._detect_removable_target("optical"))
        self._update_styles()

    def _update_styles(self):
        for mtype, card in self._cards.items():
            card.set_selected(mtype == self._media_type)

    def apply_theme(self, theme_setting: str):
        self._update_styles()

    def _start_build(self):
        self.progress.setValue(0)
        self.create_btn.setEnabled(False)
        target = self.target_input.text().strip() or "/tmp/diskman-rescue.iso"
        env_name = self.env_combo.currentText()
        self.status_lbl.setText(f"Building {env_name} image...")

        self._worker = _BootableBuildWorker(target, env_name)
        self._worker.progressUpdated.connect(self._on_build_progress)
        self._worker.finished.connect(self._on_build_finished)
        self._worker.start()

    def _on_build_progress(self, pct: int, step: str):
        self.progress.setValue(max(0, min(100, pct)))
        if step:
            self.status_lbl.setText(f"{step} ({pct}%)")

    def _on_build_finished(self, result: dict):
        self.create_btn.setEnabled(True)
        self.progress.setValue(100 if result.get("success") else 0)
        out_path = result.get("data", {}).get("output_path") or self.target_input.text().strip()
        self.status_lbl.setText(result.get("message", f"Bootable media created at {out_path}."))
        self.mediaAction.emit(self._media_type, out_path)
