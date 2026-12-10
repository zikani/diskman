import os
import math
import time
from datetime import datetime
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
    QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox, QCheckBox, QFrame,
    QTableWidget, QTableWidgetItem, QHeaderView, QStackedWidget,
    QWidget, QGridLayout, QSizePolicy, QProgressBar,
)
from PyQt5.QtCore import Qt, QRect, QRectF, QPointF, QTimer, QThread, pyqtSignal, QSize
from PyQt5.QtGui import (
    QPainter, QPen, QBrush, QColor, QFont, QFontMetrics,
    QLinearGradient, QPainterPath,
)

from core.disk_store import DiskStateStore
from core.disk_engine import DiskEngine
from core.operations.disk_ops.surface_test import SurfaceTestOperation
from core.settings_service import SettingsService
from core.toolkit import ToolkitService
from core.utils import run_as_admin
from ui.theme import get_theme_tokens
from .diskman_pages import load_svg_icon, format_capacity, hex_to_rgba


def _dialog_tokens():
    return get_theme_tokens(SettingsService().get("theme", "Light (Default)"))


# ---------------------------------------------------------------------------
# Reusable Frameless DiskMan Helper Widgets
# ---------------------------------------------------------------------------

class DonutUsageWidget(QWidget):
    """Smooth DiskMan ring chart for the Details -> Usage tab."""

    def __init__(self, used_bytes: float, total_bytes: float, parent=None):
        super().__init__(parent)
        self.used_bytes = max(0.0, float(used_bytes or 0.0))
        self.raw_total_bytes = float(total_bytes or 0.0)
        self.total_bytes = max(1.0, self.raw_total_bytes)
        self.setFixedSize(138, 138)

    def paintEvent(self, event):
        t = _dialog_tokens()
        is_dark = t["mode"] == "dark"
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        rect = QRectF(14, 14, self.width() - 28, self.height() - 28)
        thickness = 15

        # Unused / track ring
        track_color = QColor("#334155") if is_dark else QColor("#e8eef7")
        pen_bg = QPen(track_color, thickness, Qt.SolidLine, Qt.FlatCap)
        painter.setPen(pen_bg)
        painter.drawEllipse(rect)

        # Used arc (starts at 12 o'clock, clockwise)
        ratio = min(1.0, max(0.0, self.used_bytes / self.total_bytes)) if self.raw_total_bytes > 0 else 0.0
        span = -int(round(ratio * 360 * 16))
        if span != 0:
            pen_fg = QPen(QColor("#5d93f5"), thickness, Qt.SolidLine, Qt.FlatCap)
            painter.setPen(pen_fg)
            painter.drawArc(rect, 90 * 16, span)

        # Center text: "Total" / capacity
        painter.setPen(QColor(t["text_primary"]))
        painter.setFont(QFont("Arial", 9, QFont.Bold))
        painter.drawText(
            QRect(16, self.height() // 2 - 20, self.width() - 32, 18),
            Qt.AlignCenter,
            "Total",
        )
        painter.setFont(QFont("Arial", 10, QFont.Bold))
        cap_label = format_capacity(self.raw_total_bytes) if self.raw_total_bytes > 0 else "Unavailable"
        painter.drawText(
            QRect(12, self.height() // 2 - 2, self.width() - 24, 22),
            Qt.AlignCenter,
            cap_label,
        )


class RadialGaugeWidget(QWidget):
    """Speedometer / temperature gauge used inside DiskMan DiskHealth cards."""

    def __init__(self, mode: str = "status", percent: float = 0.65,
                 accent: str = "#ea580c", parent=None):
        super().__init__(parent)
        self.mode = mode  # "status" or "temp"
        self.percent = max(0.05, min(0.95, float(percent)))
        self.accent = accent
        self.setFixedSize(54, 72)

    def paintEvent(self, event):
        t = _dialog_tokens()
        inner_fill = QColor(t["card_bg"])
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()

        if self.mode == "status":
            cx, cy = w - 4, h // 2
            radius = 30
            arc_rect = QRectF(cx - radius, cy - radius, radius * 2, radius * 2)

            grad = QLinearGradient(0, 0, 0, h)
            if self.accent == "#ea580c":
                grad.setColorAt(0.0, QColor("#fb923c"))
                grad.setColorAt(1.0, QColor("#ea580c"))
            elif self.accent == "#64748b":
                grad.setColorAt(0.0, QColor("#94a3b8"))
                grad.setColorAt(1.0, QColor("#64748b"))
            else:
                grad.setColorAt(0.0, QColor("#4ade80"))
                grad.setColorAt(1.0, QColor("#16a34a"))

            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(grad))
            painter.drawPie(arc_rect, 90 * 16, 180 * 16)

            inner_r = 12
            painter.setBrush(QBrush(inner_fill))
            painter.drawEllipse(QPointF(cx, cy), inner_r, inner_r)

            angle_deg = 125 + self.percent * 110
            rad = math.radians(angle_deg)
            nx = cx + math.cos(rad) * (radius - 2)
            ny = cy - math.sin(rad) * (radius - 2)
            painter.setPen(QPen(QColor("#ffffff"), 2.2, Qt.SolidLine, Qt.RoundCap))
            painter.drawLine(QPointF(cx, cy), QPointF(nx, ny))
        else:
            cx, cy = w - 4, h // 2
            radius = 30
            arc_rect = QRectF(cx - radius, cy - radius, radius * 2, radius * 2)

            grad = QLinearGradient(0, 0, 0, h)
            if self.accent == "#64748b":
                grad.setColorAt(0.0, QColor("#94a3b8"))
                grad.setColorAt(1.0, QColor("#64748b"))
            else:
                grad.setColorAt(0.0, QColor("#38bdf8"))
                grad.setColorAt(1.0, QColor("#1d74f5"))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(grad))
            painter.drawPie(arc_rect, 90 * 16, 180 * 16)

            painter.setPen(QPen(QColor(255, 255, 255, 190), 1.1))
            for deg in range(100, 265, 10):
                rad = math.radians(deg)
                x1 = cx + math.cos(rad) * (radius - 6)
                y1 = cy - math.sin(rad) * (radius - 6)
                x2 = cx + math.cos(rad) * (radius - 1)
                y2 = cy - math.sin(rad) * (radius - 1)
                painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))

            inner_r = 14
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(QColor(t["accent_soft"]) if self.accent != "#64748b" else inner_fill))
            painter.drawEllipse(QPointF(cx, cy), inner_r, inner_r)

            angle_deg = 135 + self.percent * 90
            rad = math.radians(angle_deg)
            kx = cx + math.cos(rad) * radius
            ky = cy - math.sin(rad) * radius
            painter.setPen(QPen(QColor("#ffffff"), 2))
            painter.drawLine(QPointF(cx, cy), QPointF(kx, ky))
            painter.setBrush(QBrush(QColor("#ffffff")))
            painter.setPen(QPen(QColor(self.accent), 1.5))
            painter.drawEllipse(QPointF(kx, ky), 4, 4)


class SectorGridWidget(QWidget):
    """Dense DiskMan Surface Test block grid (scanned blue, bad red, pending gray)."""

    def __init__(self, cols: int = 58, rows: int = 16, parent=None):
        super().__init__(parent)
        self.cols = cols
        self.rows = rows
        self.total_blocks = cols * rows
        self.scanned_blocks = 3
        self.bad_indices = set()
        self.setMinimumHeight(rows * 9 + 8)

    def set_progress(self, ratio: float, bad_indices=None):
        self.scanned_blocks = max(0, min(self.total_blocks, int(round(ratio * self.total_blocks))))
        if bad_indices is not None:
            self.bad_indices = set(bad_indices)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        cell_w = max(5, (self.width() - 8) // self.cols)
        cell_h = max(5, (self.height() - 6) // self.rows)
        box = max(4, min(cell_w, cell_h) - 2)
        step_x = (self.width() - 4) / max(1, self.cols)
        step_y = (self.height() - 4) / max(1, self.rows)

        t = _dialog_tokens()
        idx = 0
        for r in range(self.rows):
            y = int(2 + r * step_y)
            for c in range(self.cols):
                x = int(2 + c * step_x)
                if idx in self.bad_indices:
                    color = QColor("#ef4444")
                elif idx < self.scanned_blocks:
                    color = QColor(t["accent"])
                else:
                    color = QColor(t["progress_track"])
                painter.fillRect(x, y, box, box, color)
                idx += 1


class InteractivePartitionHandleBar(QWidget):
    """Draggable left/right handle bar matching Resize/Move Step 2 (resize_88003123.JPG)."""
    sizeChanged = pyqtSignal(float)

    def __init__(self, total_envelope_gb: float, min_gb: float, current_gb: float,
                 is_low_space: bool = False, parent=None):
        super().__init__(parent)
        self.total_gb = max(1.0, float(total_envelope_gb))
        self.min_gb = max(0.5, min(float(min_gb), self.total_gb * 0.9))
        self.is_low_space = is_low_space

        cur = max(self.min_gb, min(float(current_gb), self.total_gb))
        self.start_ratio = 0.0
        self.end_ratio = max(0.08, min(1.0, cur / self.total_gb))
        self._dragging = None  # "left" or "right"
        self.setFixedHeight(58)
        self.setMouseTracking(True)

    def current_gb(self) -> float:
        return max(self.min_gb, (self.end_ratio - self.start_ratio) * self.total_gb)

    def unallocated_before_gb(self) -> float:
        return max(0.0, self.start_ratio * self.total_gb)

    def unallocated_after_gb(self) -> float:
        return max(0.0, (1.0 - self.end_ratio) * self.total_gb)

    def set_target_gb(self, new_gb: float):
        clamped = max(self.min_gb, min(self.total_gb, float(new_gb)))
        span = clamped / self.total_gb
        if self.start_ratio + span > 1.0:
            self.start_ratio = max(0.0, 1.0 - span)
        self.end_ratio = min(1.0, self.start_ratio + span)
        self.update()

    def _track_rect(self) -> QRectF:
        return QRectF(14, 14, max(40, self.width() - 28), 30)

    def paintEvent(self, event):
        t = _dialog_tokens()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        outer = QRectF(1, 2, self.width() - 2, self.height() - 4)
        painter.setPen(QPen(QColor(t["border"]), 1))
        painter.setBrush(QBrush(QColor(t["card_bg"])))
        painter.drawRoundedRect(outer, 5, 5)

        tr = self._track_rect()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(t["progress_track"])))
        painter.drawRoundedRect(tr, 4, 4)

        x1 = tr.left() + self.start_ratio * tr.width()
        x2 = tr.left() + self.end_ratio * tr.width()
        if x2 - x1 < 22:
            x2 = min(tr.right(), x1 + 22)
        bar = QRectF(x1, tr.top(), x2 - x1, tr.height())

        fill = QColor("#f47a7a") if self.is_low_space else QColor("#679ef6")
        painter.setBrush(QBrush(fill))
        painter.setPen(QPen(QColor(t["accent"]), 1.6))
        painter.drawRoundedRect(bar, 4, 4)

        # Left & Right circular drag dot handles
        for hx in (bar.left(), bar.right()):
            cy = bar.center().y()
            painter.setPen(QPen(QColor(t["text_primary"]), 1.5))
            painter.setBrush(QBrush(QColor(t["card_bg"])))
            painter.drawEllipse(QPointF(hx, cy), 5.5, 5.5)
            painter.setPen(QPen(QColor(t["text_primary"]), 1.3))
            painter.drawLine(QPointF(hx - 1.5, cy - 2.5), QPointF(hx - 1.5, cy + 2.5))
            painter.drawLine(QPointF(hx + 1.5, cy - 2.5), QPointF(hx + 1.5, cy + 2.5))

    def mousePressEvent(self, event):
        tr = self._track_rect()
        x1 = tr.left() + self.start_ratio * tr.width()
        x2 = tr.left() + self.end_ratio * tr.width()
        px = event.pos().x()
        if abs(px - x1) <= 12:
            self._dragging = "left"
        elif abs(px - x2) <= 12:
            self._dragging = "right"
        else:
            self._dragging = None

    def mouseMoveEvent(self, event):
        tr = self._track_rect()
        x1 = tr.left() + self.start_ratio * tr.width()
        x2 = tr.left() + self.end_ratio * tr.width()
        px = event.pos().x()
        if self._dragging is None:
            if abs(px - x1) <= 12 or abs(px - x2) <= 12:
                self.setCursor(Qt.SizeHorCursor)
            else:
                self.setCursor(Qt.ArrowCursor)
            return

        ratio = max(0.0, min(1.0, (px - tr.left()) / max(1.0, tr.width())))
        min_span = max(0.06, self.min_gb / self.total_gb)
        if self._dragging == "left":
            self.start_ratio = min(ratio, self.end_ratio - min_span)
        elif self._dragging == "right":
            self.end_ratio = max(ratio, self.start_ratio + min_span)
        self.update()
        self.sizeChanged.emit(self.current_gb())

    def mouseReleaseEvent(self, event):
        self._dragging = None


class DialogPartitionTile(QFrame):
    """Single partition tile for DialogDiskStrip (selectable, checkable, or handle-resizable)."""
    clicked = pyqtSignal(dict)
    toggled = pyqtSignal(dict, bool)
    sizeAdjusted = pyqtSignal(float)

    def __init__(self, part: dict, checkable: bool = False, checked: bool = False,
                 disabled_check: bool = False, show_handles: bool = False, parent=None):
        super().__init__(parent)
        self.part = part
        self.checkable = checkable
        self.checked = checked
        self.disabled_check = disabled_check
        self.selected = False
        self.show_handles = show_handles
        self._dragging = False
        self.setMinimumWidth(66)
        self.setFixedHeight(64)
        self.setCursor(Qt.PointingHandCursor)

    def set_selected(self, selected: bool, show_handles: bool = False):
        self.selected = selected
        self.show_handles = show_handles
        self.update()

    def set_checked(self, checked: bool):
        self.checked = checked
        self.update()

    def paintEvent(self, event):
        t = _dialog_tokens()
        is_dark = t["mode"] == "dark"
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()

        if self.selected or self.checked:
            painter.setPen(QPen(QColor(t["accent"]), 1.6))
            painter.setBrush(QBrush(QColor(t["accent_soft"])))
            painter.drawRoundedRect(QRectF(1, 1, w - 2, h - 2), 4, 4)

        ptype = self.part.get("type", "Primary")
        dev = self.part.get("device", "")
        fs = self.part.get("file_system", "")
        total_b = float(self.part.get("total", 0) or 0)
        used_b = float(self.part.get("used", 0) or 0)
        pct = (used_b / total_b) if total_b > 0 else 0.0
        is_low = (
            ptype != "Unallocated"
            and pct >= 0.85
            and total_b >= 2 * 1024 ** 3
            and not dev.startswith("*:")
        )

        # Title line
        if ptype == "Unallocated":
            title_txt = "Unallocated"
        elif dev.startswith("*:"):
            title_txt = f"*: ({fs})" if fs and fs != "N/A" else "*:"
        else:
            title_txt = f"{dev} ({fs})" if fs and fs != "N/A" else dev

        right_pad = 22 if self.checkable else 6
        painter.setFont(QFont("Arial", 9, QFont.Bold if (self.selected or self.checked) else QFont.Medium))
        painter.setPen(QColor(t["accent"] if (self.selected or self.checked) else t["text_primary"]))
        fm = QFontMetrics(painter.font())
        elided_title = fm.elidedText(title_txt, Qt.ElideRight, max(20, w - 12 - right_pad))
        painter.drawText(QRect(7, 4, max(20, w - 12 - right_pad), 16), Qt.AlignLeft | Qt.AlignVCenter, elided_title)

        # Optional Merge checkbox
        if self.checkable and ptype != "Unallocated":
            cb_rect = QRectF(w - 19, 5, 13, 13)
            if self.checked:
                bg = QColor("#94a3b8") if self.disabled_check else QColor(t["accent"])
                painter.setPen(Qt.NoPen)
                painter.setBrush(QBrush(bg))
                painter.drawRoundedRect(cb_rect, 2.5, 2.5)
                painter.setPen(QPen(QColor("#ffffff"), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                painter.drawLine(QPointF(w - 16, 11.5), QPointF(w - 13.5, 14))
                painter.drawLine(QPointF(w - 13.5, 14), QPointF(w - 9, 8.5))
            else:
                painter.setPen(QPen(QColor(t["border_strong"]), 1.2))
                painter.setBrush(QBrush(QColor(t["input_bg"])))
                painter.drawRoundedRect(cb_rect, 2.5, 2.5)

        # Usage bar (middle)
        bar_rect = QRectF(7, 25, max(16, w - 14), 13)
        if ptype == "Unallocated":
            painter.setPen(QPen(QColor(t["border_strong"]), 1, Qt.DashLine))
            painter.setBrush(QBrush(QColor(t["subtle_bg"])))
            painter.drawRoundedRect(bar_rect, 3, 3)
        else:
            bg_c = QColor("#7f1d1d" if is_dark else "#fbe0e0") if is_low else QColor("#1e3a5f" if is_dark else "#e5eefc")
            fg_c = QColor("#f27979") if is_low else QColor("#679ef6")
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(bg_c))
            painter.drawRoundedRect(bar_rect, 3, 3)
            fill_w = max(8.0, min(bar_rect.width(), bar_rect.width() * pct))
            painter.setBrush(QBrush(fg_c))
            painter.drawRoundedRect(QRectF(bar_rect.left(), bar_rect.top(), fill_w, bar_rect.height()), 3, 3)

            if self.show_handles:
                for hx in (bar_rect.left(), bar_rect.right()):
                    cy = bar_rect.center().y()
                    painter.setPen(QPen(QColor(t["text_primary"]), 1.4))
                    painter.setBrush(QBrush(QColor(t["card_bg"])))
                    painter.drawEllipse(QPointF(hx, cy), 4.5, 4.5)

        # Size line (bottom)
        painter.setFont(QFont("Arial", 8))
        painter.setPen(QColor("#dc2626") if is_low else QColor(t["text_secondary"]))
        painter.drawText(QRect(7, 43, max(20, w - 14), 16), Qt.AlignLeft | Qt.AlignVCenter, format_capacity(total_b))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            if self.show_handles and (event.pos().x() <= 14 or event.pos().x() >= self.width() - 14):
                self._dragging = True
                return
            if self.checkable and not self.disabled_check and self.part.get("type") != "Unallocated":
                self.checked = not self.checked
                self.update()
                self.toggled.emit(self.part, self.checked)
            self.clicked.emit(self.part)

    def mouseMoveEvent(self, event):
        if self._dragging and self.show_handles:
            total_gb = max(1.0, float(self.part.get("total", 0)) / (1024 ** 3))
            ratio = max(0.3, min(1.3, event.pos().x() / max(1.0, float(self.width()))))
            self.sizeAdjusted.emit(round(total_gb * ratio, 2))

    def mouseReleaseEvent(self, event):
        self._dragging = False


class DialogDiskStrip(QFrame):
    """Compact horizontal DiskMan disk layout strip used inside dialogs."""
    partitionSelected = pyqtSignal(dict)
    selectionCheckedChanged = pyqtSignal(list)
    partitionResized = pyqtSignal(float)

    def __init__(self, disk_info, disk_index: int = 0, checkable_parts: bool = False,
                 locked_source_label: str = "", resizable_handles: bool = False,
                 compact_header: bool = True, parent=None):
        super().__init__(parent)
        self.disk_info = disk_info
        self.disk_index = disk_index
        self.checkable_parts = checkable_parts
        self.locked_source_label = locked_source_label
        self.resizable_handles = resizable_handles
        self.tiles = []

        t = _dialog_tokens()
        self.setObjectName("dialogDiskStrip")
        self.setStyleSheet(f"""
            QFrame#dialogDiskStrip {{
                background: {t['card_bg']};
                border: 1px solid {t['border']};
                border-radius: 6px;
            }}
        """)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        if disk_info is not None:
            left = QFrame()
            left.setFixedWidth(96)
            left.setStyleSheet("border: none; background: transparent;")
            ll = QVBoxLayout(left)
            ll.setContentsMargins(0, 2, 4, 2)
            ll.setSpacing(2)
            d_lbl = QLabel(f"Disk {disk_index}")
            d_lbl.setStyleSheet(f"font-size: 12px; font-weight: bold; color: {t['text_primary']}; border: none;")
            sz_lbl = QLabel(f"{disk_info.size_gb:.2f} GB")
            sz_lbl.setStyleSheet(f"font-size: 10px; color: {t['text_secondary']}; border: none;")
            tb_lbl = QLabel(f"{getattr(disk_info, 'layout_type', 'Basic')}, {getattr(disk_info, 'partition_table', 'GPT')}")
            tb_lbl.setStyleSheet(f"font-size: 10px; color: {t['text_secondary']}; border: none;")
            ll.addWidget(d_lbl)
            ll.addWidget(sz_lbl)
            ll.addWidget(tb_lbl)
            ll.addStretch()
            layout.addWidget(left)

            parts = disk_info.partitions or []
            total_bytes = sum(max(1, p.get("total", 1)) for p in parts) or 1
            for p in parts:
                dev = p.get("device", "")
                is_locked = bool(locked_source_label and dev == locked_source_label)
                tile = DialogPartitionTile(
                    p,
                    checkable=checkable_parts,
                    checked=is_locked,
                    disabled_check=is_locked,
                    show_handles=False,
                )
                tile.clicked.connect(self._on_tile_clicked)
                tile.toggled.connect(self._on_tile_toggled)
                tile.sizeAdjusted.connect(self.partitionResized.emit)
                weight = max(12, min(65, int(round((p.get("total", 0) / total_bytes) * 100))))
                layout.addWidget(tile, weight)
                self.tiles.append(tile)
        else:
            empty = QLabel("No physical disk preview available.")
            empty.setStyleSheet("font-size: 12px; color: #64748b; border: none;")
            layout.addWidget(empty)

    def select_partition_by_label(self, label: str):
        for tile in self.tiles:
            match = (tile.part.get("device") == label)
            tile.set_selected(match, show_handles=(match and self.resizable_handles))

    def _on_tile_clicked(self, part: dict):
        dev = part.get("device", "")
        if not self.checkable_parts:
            for tile in self.tiles:
                is_me = (tile.part is part or (dev and tile.part.get("device") == dev))
                tile.set_selected(is_me, show_handles=(is_me and self.resizable_handles))
        self.partitionSelected.emit(part)

    def _on_tile_toggled(self, part: dict, state: bool):
        checked = [t.part for t in self.tiles if t.checked]
        self.selectionCheckedChanged.emit(checked)


# ---------------------------------------------------------------------------
# Frameless Base Dialog
# ---------------------------------------------------------------------------

class DiskManStyledDialog(QDialog):
    """Shared DiskMan FRAMELESS dialog base across every action & tool."""

    def __init__(self, title, subtitle="", parent=None, show_help: bool = True,
                 menu_button: bool = False, width: int = 580):
        super().__init__(parent)
        self._drag_pos = None
        t = _dialog_tokens()
        self._tokens = t
        self.setWindowTitle(title)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setModal(True)
        self.setMinimumWidth(width)
        self.setObjectName("framelessDialog")
        self.setStyleSheet(f"""
            QDialog#framelessDialog {{
                background-color: {t['surface_bg']};
                border: 1px solid {t['border_strong']};
            }}
            QLabel {{
                color: {t['text_primary']};
            }}
            QLabel#dialogSubtitle {{
                font-size: 12px;
                color: {t['text_secondary']};
                border: none;
            }}
            QLabel#fieldLabel {{
                font-size: 12px;
                font-weight: 600;
                color: {t['text_primary']};
                border: none;
            }}
            QLabel#hintLabel {{
                font-size: 12px;
                color: {t['text_secondary']};
                border: none;
            }}
            QLabel#warningLabel {{
                font-size: 12px;
                color: #d97706;
                font-weight: 600;
                border: none;
            }}
            QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {{
                min-height: 32px;
                border: 1px solid {t['border_strong']};
                border-radius: 4px;
                padding: 0 10px;
                background: {t['input_bg']};
                color: {t['text_primary']};
                font-size: 12px;
            }}
            QComboBox:hover, QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover {{
                border: 1px solid {t['accent']};
            }}
            QComboBox:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
                border: 1px solid {t['accent']};
            }}
            QComboBox::drop-down {{
                border: none;
                width: 24px;
                background: transparent;
            }}
            QSpinBox::up-button, QDoubleSpinBox::up-button {{
                subcontrol-origin: border;
                subcontrol-position: top right;
                width: 22px;
                border: none;
                background: transparent;
                border-top-right-radius: 4px;
            }}
            QSpinBox::down-button, QDoubleSpinBox::down-button {{
                subcontrol-origin: border;
                subcontrol-position: bottom right;
                width: 22px;
                border: none;
                background: transparent;
                border-bottom-right-radius: 4px;
            }}
            QSpinBox::up-button:hover, QSpinBox::down-button:hover,
            QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {{
                background: {t['hover_bg']};
            }}
            QCheckBox {{
                font-size: 12px;
                color: {t['text_primary']};
                spacing: 8px;
            }}
        """)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(1, 1, 1, 1)
        outer.setSpacing(0)

        # Custom Frameless Title Bar
        self.title_bar = self._build_title_bar(title, show_help, menu_button)
        outer.addWidget(self.title_bar)

        # Content Container
        content = QWidget()
        content.setObjectName("dialogContent")
        content.setStyleSheet(f"QWidget#dialogContent {{ background: {t['surface_bg']}; }}")
        cl = QVBoxLayout(content)
        cl.setContentsMargins(22, 12, 22, 18)
        cl.setSpacing(12)

        if subtitle:
            sub = QLabel(subtitle)
            sub.setObjectName("dialogSubtitle")
            sub.setWordWrap(True)
            cl.addWidget(sub)

        self.body = QVBoxLayout()
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(10)
        cl.addLayout(self.body, 1)

        # Footer Action Row
        self.footer_layout = QHBoxLayout()
        self.footer_layout.setContentsMargins(0, 6, 0, 0)
        self.footer_layout.setSpacing(10)
        self.footer_left_slot = QHBoxLayout()
        self.footer_left_slot.setSpacing(8)
        self.footer_layout.addLayout(self.footer_left_slot)
        self.footer_layout.addStretch()

        self.primary_btn = QPushButton("OK")
        self.primary_btn.setFixedHeight(32)
        self.primary_btn.setMinimumWidth(96)
        self.primary_btn.setCursor(Qt.PointingHandCursor)
        self.primary_btn.setStyleSheet(f"""
            QPushButton {{
                background: {t['accent']}; color: #ffffff; border: none;
                border-radius: 4px; font-size: 12px; font-weight: 600; padding: 0 18px;
            }}
            QPushButton:hover {{ background: {t['accent_hover']}; }}
            QPushButton:disabled {{ background: {t['border']}; color: {t['text_muted']}; }}
        """)
        self.primary_btn.clicked.connect(self.accept)

        self.secondary_btn = QPushButton("Cancel")
        self.secondary_btn.setFixedHeight(32)
        self.secondary_btn.setMinimumWidth(96)
        self.secondary_btn.setCursor(Qt.PointingHandCursor)
        self.secondary_btn.setStyleSheet(f"""
            QPushButton {{
                background: {t['accent_soft']}; color: {t['accent']}; border: none;
                border-radius: 4px; font-size: 12px; font-weight: 600; padding: 0 18px;
            }}
            QPushButton:hover {{ background: {t['hover_bg']}; }}
        """)
        self.secondary_btn.clicked.connect(self.reject)

        self.footer_layout.addWidget(self.primary_btn)
        self.footer_layout.addWidget(self.secondary_btn)
        cl.addLayout(self.footer_layout)

        outer.addWidget(content, 1)

    def _build_title_bar(self, title: str, show_help: bool, menu_button: bool) -> QFrame:
        t = self._tokens
        bar = QFrame()
        bar.setObjectName("dialogTitleBar")
        bar.setFixedHeight(38)
        bar.setStyleSheet(f"QFrame#dialogTitleBar {{ background: {t['surface_bg']}; border: none; }}")
        hl = QHBoxLayout(bar)
        hl.setContentsMargins(16, 4, 8, 0)
        hl.setSpacing(4)

        self.title_label = QLabel(title)
        self.title_label.setStyleSheet(f"font-size: 13px; font-weight: 500; color: {t['text_primary']}; border: none;")
        hl.addWidget(self.title_label)
        hl.addStretch()

        if menu_button:
            mbtn = QPushButton("≡")
            mbtn.setFixedSize(28, 26)
            mbtn.setToolTip("Options")
            mbtn.setStyleSheet(f"""
                QPushButton {{ background: transparent; border: none; color: {t['text_secondary']}; font-size: 15px; border-radius: 4px; }}
                QPushButton:hover {{ background: {t['hover_bg']}; color: {t['text_primary']}; }}
            """)
            hl.addWidget(mbtn)
        elif show_help:
            hbtn = QPushButton("?")
            hbtn.setFixedSize(28, 26)
            hbtn.setToolTip("Help")
            hbtn.setCursor(Qt.PointingHandCursor)
            hbtn.setStyleSheet(f"""
                QPushButton {{ background: transparent; border: none; color: {t['text_secondary']}; font-size: 13px; border-radius: 4px; }}
                QPushButton:hover {{ background: {t['hover_bg']}; color: {t['text_primary']}; }}
            """)
            hbtn.clicked.connect(self._on_help_clicked)
            hl.addWidget(hbtn)

        cbtn = QPushButton("✕")
        cbtn.setFixedSize(28, 26)
        cbtn.setCursor(Qt.PointingHandCursor)
        cbtn.setStyleSheet(f"""
            QPushButton {{ background: transparent; border: none; color: {t['text_secondary']}; font-size: 12px; font-weight: bold; border-radius: 4px; }}
            QPushButton:hover {{ background: #e81123; color: #ffffff; }}
        """)
        cbtn.clicked.connect(self.reject)
        hl.addWidget(cbtn)

        bar.mousePressEvent = self._title_mouse_press
        bar.mouseMoveEvent = self._title_mouse_move
        bar.mouseReleaseEvent = self._title_mouse_release
        return bar

    def _on_help_clicked(self):
        CustomMessageBox(
            "Operation Guide",
            f"{self.title_label.text()} queues changes safely so you can review and execute tasks with live progress.",
            self,
        ).exec_()

    def _title_mouse_press(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_pos = event.globalPos() - self.frameGeometry().topLeft()

    def _title_mouse_move(self, event):
        if self._drag_pos is not None and event.buttons() == Qt.LeftButton:
            self.move(event.globalPos() - self._drag_pos)

    def _title_mouse_release(self, event):
        self._drag_pos = None

    def set_button_labels(self, primary_text: str, secondary_text: str = "Cancel"):
        self.primary_btn.setText(primary_text)
        if secondary_text:
            self.secondary_btn.setText(secondary_text)
            self.secondary_btn.setVisible(True)
        else:
            self.secondary_btn.setVisible(False)

    def hide_secondary_button(self):
        self.secondary_btn.setVisible(False)

    def _add_label(self, text: str):
        lbl = QLabel(text)
        lbl.setObjectName("fieldLabel")
        self.body.addWidget(lbl)
        return lbl

    def _add_hint(self, text: str, warning: bool = False):
        lbl = QLabel(text)
        lbl.setObjectName("warningLabel" if warning else "hintLabel")
        lbl.setWordWrap(True)
        self.body.addWidget(lbl)
        return lbl

    def _add_alert_row(self, text: str, warning: bool = True, subtext: str = ""):
        """DiskMan Delete/Confirm style alert row with large circular icon on left."""
        t = self._tokens
        row = QHBoxLayout()
        row.setContentsMargins(6, 10, 6, 10)
        row.setSpacing(16)

        badge = QLabel("!" if warning else "i")
        badge.setFixedSize(38, 38)
        badge.setAlignment(Qt.AlignCenter)
        if warning:
            badge.setStyleSheet("""
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ffb020, stop:1 #f5820d);
                color: #ffffff; border-radius: 19px; font-size: 20px; font-weight: bold; border: none;
            """)
        else:
            badge.setStyleSheet(f"""
                background: {t['accent']}; color: #ffffff; border-radius: 19px;
                font-size: 18px; font-weight: bold; border: none;
            """)
        row.addWidget(badge, 0, Qt.AlignTop)

        col = QVBoxLayout()
        col.setSpacing(4)
        main_lbl = QLabel(text)
        main_lbl.setWordWrap(True)
        main_lbl.setStyleSheet(f"font-size: 15px; font-weight: 500; color: {t['text_primary']}; border: none;")
        col.addWidget(main_lbl)
        if subtext:
            sub_lbl = QLabel(subtext)
            sub_lbl.setWordWrap(True)
            sub_lbl.setStyleSheet(f"font-size: 12px; color: {t['text_secondary']}; border: none;")
            col.addWidget(sub_lbl)
        row.addLayout(col, 1)
        self.body.addLayout(row)


# ---------------------------------------------------------------------------
# Confirmation & Message Dialogs (Zero Native OS QMessageBox Frames!)
# ---------------------------------------------------------------------------

class CustomMessageBox(DiskManStyledDialog):
    """Frameless DiskMan message box."""

    def __init__(self, title, message, parent=None, warning: bool = False):
        super().__init__(title, "", parent, show_help=False, width=480)
        self._add_alert_row(message, warning=warning)
        self.set_button_labels("Done", None)


class ConfirmOperationDialog(DiskManStyledDialog):
    """Frameless DiskMan confirmation dialog for partition operations."""

    def __init__(self, title: str, message: str, subtext: str = "",
                 warning: bool = True, parent=None):
        super().__init__(title, "", parent, show_help=False, width=500)
        self._add_alert_row(message, warning=warning, subtext=subtext)
        self.set_button_labels("Yes", "No")


class DeletePartitionDialog(DiskManStyledDialog):
    """Frameless Delete Partition confirmation for partition operations."""

    def __init__(self, partition_label: str = "", parent=None):
        super().__init__("Delete Partition", "", parent, show_help=False, width=520)
        target = f" ({partition_label})" if partition_label else ""
        self._add_alert_row(
            f"Do you want to delete the selected partition{target}?",
            warning=True,
        )
        self.wipe = QCheckBox("Wipe partition data permanently (secure erase)")
        self.wipe.setStyleSheet(f"margin-left: 60px; color: {self._tokens['text_secondary']}; font-size: 12px;")
        self.body.addWidget(self.wipe)
        self.set_button_labels("Yes", "No")

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            return {"wipe_data": self.wipe.isChecked()}
        return None


# ---------------------------------------------------------------------------
# Partition & Disk Details Dialog (matching driveman_details_64ff1bdc.JPG)
# ---------------------------------------------------------------------------

class PropertiesDialog(DiskManStyledDialog):
    """Frameless 3-tab DiskMan Details dialog backed by real block/superblock probing."""

    def __init__(self, title, properties_list, parent=None, target_info=None,
                 disk_info=None, offset_bytes: int = 0):
        super().__init__(title, "", parent, show_help=True, width=590)
        self.setMinimumHeight(370)
        t = self._tokens
        self._target = target_info or {}
        self._disk_info = disk_info
        self._offset_bytes = int(offset_bytes or 0)

        total_b = float(self._target.get("total", 0) or 0)
        used_b = float(self._target.get("used", 0) or 0)
        free_b = float(self._target.get("free", max(0.0, total_b - used_b)) or 0)
        used_pct = (used_b / total_b * 100.0) if total_b > 0 else 0.0
        free_pct = max(0.0, 100.0 - used_pct) if total_b > 0 else 0.0

        dev_name = self._target.get("device") or title.replace("Properties — ", "").replace("Details - ", "")
        fs_name = self._target.get("file_system") or "Unavailable"

        # Resolve backing path for real superblock/block geometry inspection
        store = DiskStateStore.get_instance()
        target_path = ""
        if disk_info is not None:
            target_path = getattr(disk_info, "image_path", "") or store.get_image_path_for_disk(disk_info.device) or ""
        mp = self._target.get("mount_point", "")
        if not target_path and mp and os.path.exists(mp):
            target_path = mp
        elif not target_path and disk_info is not None:
            target_path = getattr(disk_info, "device", "")
        elif not target_path and os.path.exists(str(dev_name)):
            target_path = str(dev_name)

        fs_meta = DiskEngine.inspect_filesystem_metadata(
            target_path,
            offset_bytes=self._offset_bytes,
            reported_fs=fs_name,
            reported_cluster=self._target.get("cluster_size"),
        )
        geom = DiskEngine.query_block_geometry(target_path)

        # Top centered underline tab bar
        tab_bar = QFrame()
        tab_bar.setStyleSheet(f"border: none; border-bottom: 1px solid {t['divider']};")
        tbl = QHBoxLayout(tab_bar)
        tbl.setContentsMargins(0, 0, 0, 0)
        tbl.setSpacing(22)
        tbl.addStretch()

        self._tab_btns = []
        tab_fs_label = fs_meta.get("fs_type") or fs_name
        tab_titles = [
            "Usage",
            "Partition info",
            f"{tab_fs_label} info" if tab_fs_label not in ("N/A", "Unavailable", "") else "Filesystem info",
        ]
        for i, tab_lbl in enumerate(tab_titles):
            btn = QPushButton(tab_lbl)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setCheckable(True)
            btn.setChecked(i == 0)
            btn.setFixedHeight(32)
            btn.clicked.connect(lambda _, idx=i: self._switch_tab(idx))
            self._tab_btns.append(btn)
            tbl.addWidget(btn)
        tbl.addStretch()
        self.body.addWidget(tab_bar)

        self._stack = QStackedWidget()

        # Tab 1: Usage Donut Ring + Legend
        t1 = QWidget()
        t1_l = QHBoxLayout(t1)
        t1_l.setContentsMargins(28, 12, 24, 12)
        t1_l.setSpacing(34)

        donut = DonutUsageWidget(used_b, total_b)
        t1_l.addWidget(donut, 0, Qt.AlignVCenter)

        info_col = QVBoxLayout()
        info_col.setSpacing(12)
        info_col.addStretch()
        drive_hdr = QLabel(f"Drive: {dev_name}")
        drive_hdr.setStyleSheet(f"font-size: 18px; font-weight: 700; color: {t['text_primary']}; border: none;")
        info_col.addWidget(drive_hdr)

        used_str = format_capacity(used_b) if total_b > 0 else "Unavailable"
        free_str = format_capacity(free_b) if total_b > 0 else "Unavailable"
        for swatch_color, label, cap_str, pct_str in [
            ("#5d93f5", "Used:", used_str, f"{used_pct:.2f}%" if total_b > 0 else "Unavailable"),
            (t["progress_track"], "Unused:", free_str, f"{free_pct:.2f}%" if total_b > 0 else "Unavailable"),
        ]:
            r = QHBoxLayout()
            r.setSpacing(10)
            sw = QFrame()
            sw.setFixedSize(11, 11)
            sw.setStyleSheet(f"background: {swatch_color}; border-radius: 2px; border: none;")
            r.addWidget(sw)
            kl = QLabel(label)
            kl.setFixedWidth(68)
            kl.setStyleSheet(f"font-size: 13px; color: {t['text_secondary']}; border: none;")
            cl = QLabel(cap_str)
            cl.setFixedWidth(90)
            cl.setStyleSheet(f"font-size: 13px; color: {t['text_primary']}; font-weight: 500; border: none;")
            pl = QLabel(pct_str)
            pl.setStyleSheet(f"font-size: 13px; color: {t['text_secondary']}; border: none;")
            r.addWidget(kl)
            r.addWidget(cl)
            r.addWidget(pl)
            r.addStretch()
            info_col.addLayout(r)
        info_col.addStretch()
        t1_l.addLayout(info_col, 1)
        self._stack.addWidget(t1)

        # Tab 2: Partition info
        t2 = QWidget()
        t2_g = QGridLayout(t2)
        t2_g.setContentsMargins(18, 12, 18, 8)
        t2_g.setHorizontalSpacing(22)
        t2_g.setVerticalSpacing(7)
        for row_idx, (k, v) in enumerate(properties_list[:10]):
            kl = QLabel(f"{k}:")
            kl.setStyleSheet(f"font-size: 12px; color: {t['text_secondary']}; border: none;")
            vl = QLabel(str(v))
            vl.setStyleSheet(f"font-size: 12px; color: {t['text_primary']}; font-weight: 500; border: none;")
            t2_g.addWidget(kl, row_idx, 0)
            t2_g.addWidget(vl, row_idx, 1)
        t2_g.setColumnStretch(1, 1)
        t2_g.setRowStretch(len(properties_list) + 1, 1)
        self._stack.addWidget(t2)

        # Tab 3: Probed Filesystem & Block Geometry (zero fabricated defaults)
        t3 = QWidget()
        t3_v = QVBoxLayout(t3)
        t3_v.setContentsMargins(18, 12, 18, 8)
        t3_v.setSpacing(8)
        t3_g = QGridLayout()
        t3_g.setHorizontalSpacing(22)
        t3_g.setVerticalSpacing(7)

        bps = fs_meta.get("bytes_per_sector") or geom.get("bytes_per_sector")
        spc = fs_meta.get("sectors_per_cluster")
        csb = fs_meta.get("cluster_size_bytes")
        tot_geom = fs_meta.get("total_bytes") or geom.get("total_bytes") or (int(total_b) if total_b > 0 else None)

        bps_txt = f"{int(bps):,} bytes" if bps else "Unavailable"
        if spc and csb:
            spc_txt = f"{int(spc)} ({int(csb):,} bytes / {max(1, int(csb) // 1024)} KB)"
        elif csb:
            spc_txt = f"Unavailable ({int(csb):,} bytes/block)"
        else:
            spc_txt = "Unavailable"
        sectors_txt = f"{int(tot_geom // bps):,}" if (bps and tot_geom) else "Unavailable"

        fs_rows = [
            ("File System Signature", fs_meta.get("fs_type") or fs_name or "Unavailable"),
            ("Bytes per Sector", bps_txt),
            ("Sectors per Cluster", spc_txt),
            ("Total Logical Sectors", sectors_txt),
            ("Volume Integrity", fs_meta.get("filesystem_status") or "Unavailable"),
            ("4K Partition Alignment", fs_meta.get("alignment_status") or "Unavailable"),
        ]
        for row_idx, (k, v) in enumerate(fs_rows):
            kl = QLabel(f"{k}:")
            kl.setStyleSheet(f"font-size: 12px; color: {t['text_secondary']}; border: none;")
            vl = QLabel(str(v))
            vl.setStyleSheet(f"font-size: 12px; color: {t['text_primary']}; font-weight: 500; border: none;")
            t3_g.addWidget(kl, row_idx, 0)
            t3_g.addWidget(vl, row_idx, 1)
        t3_g.setColumnStretch(1, 1)
        t3_v.addLayout(t3_g)

        needs_elev = bool(fs_meta.get("elevation_required") or geom.get("elevation_required"))
        if needs_elev or (not fs_meta.get("available") and not geom.get("available")):
            reason = fs_meta.get("reason") or geom.get("reason") or "Kernel/raw superblock metadata unavailable."
            elev_bar = QFrame()
            elev_bar.setStyleSheet(
                f"QFrame {{ background: {t['subtle_bg']}; border: 1px solid {t['border']}; border-radius: 5px; }}"
            )
            ebl = QHBoxLayout(elev_bar)
            ebl.setContentsMargins(10, 6, 10, 6)
            ebl.setSpacing(10)
            rlbl = QLabel(reason)
            rlbl.setWordWrap(True)
            rlbl.setStyleSheet(f"font-size: 11px; color: {t['text_secondary']}; border: none;")
            ebl.addWidget(rlbl, 1)
            if not DiskEngine.is_admin():
                self.retry_elev_btn = QPushButton("Retry with Elevated Access")
                self.retry_elev_btn.setCursor(Qt.PointingHandCursor)
                self.retry_elev_btn.setStyleSheet(
                    f"QPushButton {{ background: {t['accent']}; color: #ffffff; border: none; "
                    f"border-radius: 4px; font-size: 11px; font-weight: 600; padding: 5px 10px; }}"
                )
                self.retry_elev_btn.clicked.connect(self._retry_elevated)
                ebl.addWidget(self.retry_elev_btn)
            t3_v.addWidget(elev_bar)

        t3_v.addStretch()
        self._stack.addWidget(t3)

        self.body.addWidget(self._stack, 1)
        self._refresh_tab_styles(0)
        self.set_button_labels("OK", None)

    def _retry_elevated(self):
        if not run_as_admin():
            hint = (
                "Right-click DiskMan and choose 'Run as administrator' via UAC."
                if DiskEngine.is_windows()
                else "Please start DiskMan with sudo or root access."
            )
            CustomMessageBox(
                "Elevation Required",
                f"Could not relaunch automatically with elevated privileges. {hint}",
                self,
                warning=True,
            ).exec_()

    def _switch_tab(self, idx: int):
        self._stack.setCurrentIndex(idx)
        self._refresh_tab_styles(idx)

    def _refresh_tab_styles(self, active: int):
        t = self._tokens
        for i, btn in enumerate(self._tab_btns):
            btn.setChecked(i == active)
            if i == active:
                btn.setStyleSheet(
                    f"QPushButton {{ background: transparent; border: none; border-bottom: 2px solid {t['accent']}; "
                    f"color: {t['accent']}; font-size: 13px; font-weight: 600; padding: 0 4px; }}"
                )
            else:
                btn.setStyleSheet(
                    f"QPushButton {{ background: transparent; border: none; border-bottom: 2px solid transparent; "
                    f"color: {t['text_primary']}; font-size: 13px; font-weight: 500; padding: 0 4px; }}"
                    f"QPushButton:hover {{ color: {t['accent']}; }}"
                )


# ---------------------------------------------------------------------------
# DiskMan DiskHealth Dialog (with live S.M.A.R.T. metrics)
# ---------------------------------------------------------------------------

class DiskHealthDialog(DiskManStyledDialog):
    """Frameless DiskMan DiskHealth S.M.A.R.T. & Temperature inspection modal."""

    def __init__(self, disks=None, initial_disk_device=None,
                 performance_service=None, parent=None):
        super().__init__("DiskMan DiskHealth", "", parent, show_help=False,
                         menu_button=True, width=790)
        self.setMinimumHeight(590)
        t = self._tokens
        self._disks = disks or []
        self._perf_service = performance_service

        q_lbl = QLabel("Which disk do you care about?")
        q_lbl.setStyleSheet(f"font-size: 12px; font-weight: 700; color: {t['text_primary']}; border: none;")
        self.body.addWidget(q_lbl)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        self.disk_combo = QComboBox()
        for idx, d in enumerate(self._disks):
            self.disk_combo.addItem(f"Disk {idx} ({d.model} {d.size_gb:.1f} GB)", d.device)
        if not self._disks:
            self.disk_combo.addItem("No disks detected", "")
        self.disk_combo.currentIndexChanged.connect(self._refresh_disk_health)
        top_row.addWidget(self.disk_combo, 1)

        refresh_btn = QPushButton()
        refresh_btn.setFixedSize(34, 32)
        refresh_btn.setCursor(Qt.PointingHandCursor)
        refresh_btn.setIcon(load_svg_icon("refresh", t["accent"], 16))
        refresh_btn.setStyleSheet(
            f"QPushButton {{ background: {t['accent_soft']}; border: none; border-radius: 4px; }} "
            f"QPushButton:hover {{ background: {t['hover_bg']}; }}"
        )
        refresh_btn.clicked.connect(self._refresh_disk_health)
        top_row.addWidget(refresh_btn)
        self.body.addLayout(top_row)

        # Elevation / Unavailable notice banner (hidden when SMART hardware data is available)
        self.telemetry_notice = QFrame()
        self.telemetry_notice.setVisible(False)
        self.telemetry_notice.setStyleSheet(
            f"QFrame {{ background: {t['subtle_bg']}; border: 1px solid {t['border']}; border-radius: 5px; }}"
        )
        tnl = QHBoxLayout(self.telemetry_notice)
        tnl.setContentsMargins(10, 6, 10, 6)
        tnl.setSpacing(10)
        self.notice_lbl = QLabel("")
        self.notice_lbl.setWordWrap(True)
        self.notice_lbl.setStyleSheet(f"font-size: 11px; color: {t['text_secondary']}; border: none; background: transparent;")
        tnl.addWidget(self.notice_lbl, 1)
        self.retry_elev_btn = QPushButton("Retry with Elevated Access")
        self.retry_elev_btn.setCursor(Qt.PointingHandCursor)
        self.retry_elev_btn.setStyleSheet(
            f"QPushButton {{ background: {t['accent']}; color: #ffffff; border: none; "
            f"border-radius: 4px; font-size: 11px; font-weight: 600; padding: 5px 12px; }}"
        )
        self.retry_elev_btn.clicked.connect(self._retry_elevated)
        tnl.addWidget(self.retry_elev_btn)
        self.body.addWidget(self.telemetry_notice)

        # Main 2-column grid
        cols = QHBoxLayout()
        cols.setSpacing(14)

        left_col = QVBoxLayout()
        left_col.setSpacing(10)

        gauges_row = QHBoxLayout()
        gauges_row.setSpacing(10)

        self.status_card = QFrame()
        self.status_card.setFixedHeight(86)
        self.status_card.setFixedWidth(142)
        scl = QHBoxLayout(self.status_card)
        scl.setContentsMargins(12, 8, 4, 8)
        st_txt = QVBoxLayout()
        st_txt.setSpacing(4)
        st_title = QLabel("Status")
        st_title.setStyleSheet(f"font-size: 11px; color: {t['text_secondary']}; border: none; background: transparent;")
        self.status_val_lbl = QLabel("Unavailable")
        self.status_val_lbl.setStyleSheet(f"font-size: 14px; font-weight: 700; color: {t['text_secondary']}; border: none; background: transparent;")
        st_txt.addWidget(st_title)
        st_txt.addWidget(self.status_val_lbl)
        st_txt.addStretch()
        self.status_gauge = RadialGaugeWidget("status", 0.50, "#64748b")
        scl.addLayout(st_txt, 1)
        scl.addWidget(self.status_gauge)
        gauges_row.addWidget(self.status_card)

        self.temp_card = QFrame()
        self.temp_card.setFixedHeight(86)
        self.temp_card.setFixedWidth(142)
        tcl = QHBoxLayout(self.temp_card)
        tcl.setContentsMargins(12, 8, 4, 8)
        tt_txt = QVBoxLayout()
        tt_txt.setSpacing(2)
        tt_title = QLabel("Temperature")
        tt_title.setStyleSheet(f"font-size: 11px; color: {t['text_secondary']}; border: none; background: transparent;")
        self.temp_val_lbl = QLabel("Unavailable")
        self.temp_val_lbl.setStyleSheet(f"font-size: 13px; font-weight: 700; color: {t['text_secondary']}; border: none; background: transparent;")
        self.temp_sub_lbl = QLabel("Sensor unavailable")
        self.temp_sub_lbl.setStyleSheet(f"font-size: 10px; color: {t['text_secondary']}; border: none; background: transparent;")
        tt_txt.addWidget(tt_title)
        tt_txt.addWidget(self.temp_val_lbl)
        tt_txt.addWidget(self.temp_sub_lbl)
        self.temp_gauge = RadialGaugeWidget("temp", 0.30, "#64748b")
        tcl.addLayout(tt_txt, 1)
        tcl.addWidget(self.temp_gauge)
        gauges_row.addWidget(self.temp_card)
        left_col.addLayout(gauges_row)

        self.meta_box = QFrame()
        self.meta_box.setFixedWidth(294)
        self.meta_box.setStyleSheet(f"QFrame {{ background: {t['subtle_bg']}; border-radius: 5px; border: 1px solid {t['border']}; }}")
        self.meta_layout = QVBoxLayout(self.meta_box)
        self.meta_layout.setContentsMargins(12, 10, 12, 10)
        self.meta_layout.setSpacing(2)
        left_col.addWidget(self.meta_box, 1)

        cols.addLayout(left_col)

        # Right column: S.M.A.R.T. table
        self.smart_table = QTableWidget(0, 5)
        self.smart_table.setHorizontalHeaderLabels(["", "ID", "Attribute", "Current", "Threshold"])
        self.smart_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        self.smart_table.setColumnWidth(0, 26)
        self.smart_table.setColumnWidth(1, 38)
        self.smart_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.smart_table.setColumnWidth(3, 64)
        self.smart_table.setColumnWidth(4, 72)
        self.smart_table.verticalHeader().setVisible(False)
        self.smart_table.setAlternatingRowColors(True)
        self.smart_table.setShowGrid(False)
        self.smart_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.smart_table.setStyleSheet(f"""
            QTableWidget {{
                background: {t['card_bg']};
                alternate-background-color: {t['subtle_bg']};
                border: 1px solid {t['border']};
                font-size: 12px;
                color: {t['text_primary']};
            }}
            QHeaderView::section {{
                background: {t['header_bg']};
                color: {t['text_secondary']};
                font-size: 11px;
                font-weight: 600;
                border: none;
                padding: 7px 6px;
            }}
        """)
        cols.addWidget(self.smart_table, 1)
        self.body.addLayout(cols, 1)

        alert_chk = QCheckBox("Display alert when disk problems are found.")
        alert_chk.setChecked(bool(SettingsService().get("temp_warnings", True)))
        self.footer_left_slot.addWidget(alert_chk)

        self.set_button_labels("Done", None)

        if initial_disk_device and self._disks:
            for i in range(self.disk_combo.count()):
                if self.disk_combo.itemData(i) == initial_disk_device:
                    self.disk_combo.setCurrentIndex(i)
                    break
        self._refresh_disk_health()

    def _retry_elevated(self):
        if not run_as_admin():
            hint = (
                "Run DiskMan as Administrator (UAC)"
                if DiskEngine.is_windows()
                else "Run DiskMan with sudo or root access"
            )
            CustomMessageBox(
                "Elevation Required",
                f"Could not restart with administrator/root privileges automatically. {hint} to unlock hardware S.M.A.R.T. sensors.",
                self,
                warning=True,
            ).exec_()

    def _refresh_disk_health(self):
        t = self._tokens
        is_dark = t["mode"] == "dark"
        idx = max(0, self.disk_combo.currentIndex())
        disk = self._disks[idx] if idx < len(self._disks) else None

        report = {}
        if disk is not None:
            if self._perf_service is not None:
                try:
                    report = self._perf_service.get_smart_report(disk.device) or {}
                except Exception:
                    report = {}
            else:
                probe_target = getattr(disk, "image_path", "") or getattr(disk, "device", "")
                report = DiskEngine.probe_smart_and_temp(disk.device, image_path=probe_target).to_dict()

        health = report.get("health_status") or (getattr(disk, "health_status", None) if disk else None) or "Unavailable"
        temp = report.get("temperature_c")
        if temp is None and disk is not None:
            temp = getattr(disk, "temperature_c", None)

        serial = (getattr(disk, "serial_number", None) if disk else None) or report.get("serial") or "Unavailable"
        iface = (getattr(disk, "interface_type", None) if disk else None) or report.get("interface") or "Unavailable"
        is_ssd = "SSD" in ((getattr(disk, "disk_type", "") or "") + (getattr(disk, "model", "") or "")) if disk else False
        smart_attrs = report.get("attributes") or []

        if health == "Good":
            bg = "#14532d" if is_dark else "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #f0fdf4, stop:1 #dcfce7)"
            self.status_card.setStyleSheet(f"QFrame {{ background: {bg}; border-radius: 5px; border: none; }}")
            self.status_val_lbl.setText("Good")
            self.status_val_lbl.setStyleSheet("font-size: 15px; font-weight: 700; color: #16a34a; border: none; background: transparent;")
            self.status_gauge.accent = "#16a34a"
            self.status_gauge.percent = 0.85
        elif health in ("Caution", "Warning", "Critical"):
            bg = "#7c2d12" if is_dark else "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #fff6f1, stop:1 #ffebe0)"
            self.status_card.setStyleSheet(f"QFrame {{ background: {bg}; border-radius: 5px; border: none; }}")
            self.status_val_lbl.setText(health)
            self.status_val_lbl.setStyleSheet("font-size: 15px; font-weight: 700; color: #ea580c; border: none; background: transparent;")
            self.status_gauge.accent = "#ea580c"
            self.status_gauge.percent = 0.45
        else:
            self.status_card.setStyleSheet(f"QFrame {{ background: {t['subtle_bg']}; border-radius: 5px; border: 1px solid {t['border']}; }}")
            self.status_val_lbl.setText("Unavailable")
            self.status_val_lbl.setStyleSheet(f"font-size: 13px; font-weight: 700; color: {t['text_secondary']}; border: none; background: transparent;")
            self.status_gauge.accent = "#64748b"
            self.status_gauge.percent = 0.15
        self.status_gauge.update()

        if temp is not None:
            temp_bg = "#172554" if is_dark else "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #f2f8ff, stop:1 #e4efff)"
            self.temp_card.setStyleSheet(f"QFrame {{ background: {temp_bg}; border-radius: 5px; border: none; }}")
            self.temp_val_lbl.setText(f"{temp}°C")
            self.temp_val_lbl.setStyleSheet(f"font-size: 15px; font-weight: 700; color: {t['accent']}; border: none; background: transparent;")
            thresh = int(SettingsService().get("temp_threshold_c", 55) or 55)
            self.temp_sub_lbl.setText("High" if temp >= thresh else ("Warm" if temp >= 45 else "Normal"))
            self.temp_gauge.accent = t["accent"]
            self.temp_gauge.percent = min(0.9, max(0.15, float(temp) / 70.0))
        else:
            self.temp_card.setStyleSheet(f"QFrame {{ background: {t['subtle_bg']}; border-radius: 5px; border: 1px solid {t['border']}; }}")
            self.temp_val_lbl.setText("Unavailable")
            self.temp_val_lbl.setStyleSheet(f"font-size: 13px; font-weight: 700; color: {t['text_secondary']}; border: none; background: transparent;")
            self.temp_sub_lbl.setText("Requires elevation" if report.get("elevation_required") else "Sensor unavailable")
            self.temp_gauge.accent = "#64748b"
            self.temp_gauge.percent = 0.15
        self.temp_gauge.update()

        elev_req = bool(report.get("elevation_required"))
        if not report.get("available") or temp is None or elev_req:
            reason = report.get("reason") or "Hardware S.M.A.R.T. attributes or thermal sensors are unavailable in this environment."
            self.notice_lbl.setText(reason)
            self.retry_elev_btn.setVisible(not DiskEngine.is_admin())
            self.telemetry_notice.setVisible(True)
        else:
            self.telemetry_notice.setVisible(False)

        while self.meta_layout.count():
            it = self.meta_layout.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

        smart_by_id = {str(a.get("id", "")).upper(): a for a in smart_attrs if isinstance(a, dict)}
        poh_entry = smart_by_id.get("9") or smart_by_id.get("09") or {}
        power_hrs = str(poh_entry.get("raw")) if poh_entry.get("raw") is not None else "Unavailable"
        used_bytes = sum(int(p.get("used", 0) or 0) for p in (disk.partitions if disk else []))
        used_str = format_capacity(used_bytes) if disk else "Unavailable"

        meta_items = [
            ("Power On Hours", power_hrs),
            ("Disk Capacity", f"{disk.size_gb:.2f} GB" if disk else "Unavailable"),
            ("Storage Media", "NVMe / Flash SSD" if is_ssd else ("Disk Image / Loopback" if getattr(disk, "is_virtual", False) else "Block Storage")),
            ("Allocated Data", used_str),
            ("Serial Number", serial or "Unavailable"),
            ("Transfer Mode", iface or "Unavailable"),
        ]
        for k, v in meta_items:
            kl = QLabel(k)
            kl.setMinimumHeight(14)
            kl.setStyleSheet(f"font-size: 10px; color: {t['text_secondary']}; border: none; background: transparent;")
            vl = QLabel(str(v))
            vl.setMinimumHeight(18)
            vl.setStyleSheet(f"font-size: 11px; font-weight: 600; color: {t['text_primary']}; border: none; background: transparent; margin-bottom: 3px;")
            self.meta_layout.addWidget(kl)
            self.meta_layout.addWidget(vl)
        self.meta_layout.addStretch()

        rows = []
        for a in smart_attrs:
            aid_raw = a.get("id", 0)
            aid = f"{int(aid_raw):02X}" if str(aid_raw).isdigit() else str(aid_raw)
            name = str(a.get("name", "Attribute"))
            cur = str(a.get("value", "Unavailable"))
            raw = str(a.get("raw", ""))
            thr = str(a.get("threshold", "0"))
            warn = str(a.get("status", "OK")).lower() != "ok"
            label_txt = f"{name} (raw: {raw})" if raw else name
            rows.append((aid, label_txt, cur, thr, warn))

        if not rows:
            self.smart_table.setRowCount(1)
            dot_lbl = QLabel("!")
            dot_lbl.setAlignment(Qt.AlignCenter)
            dot_lbl.setStyleSheet("color: #f59e0b; font-size: 11px; font-weight: bold; border: none; background: transparent;")
            self.smart_table.setCellWidget(0, 0, dot_lbl)
            msg = "Elevated privileges required for S.M.A.R.T." if elev_req else "No hardware S.M.A.R.T. attributes reported"
            for c, val in enumerate(("--", msg, "Unavailable", "Unavailable"), start=1):
                item = QTableWidgetItem(val)
                item.setForeground(QColor(t["text_secondary"]))
                self.smart_table.setItem(0, c, item)
            return

        self.smart_table.setRowCount(len(rows))
        for r, (attr_id, name, cur, thr, warn) in enumerate(rows):
            dot_lbl = QLabel("●")
            dot_lbl.setAlignment(Qt.AlignCenter)
            dot_lbl.setStyleSheet(f"color: {'#f59e0b' if warn else '#16a34a'}; font-size: 11px; border: none; background: transparent;")
            self.smart_table.setCellWidget(r, 0, dot_lbl)

            text_color = QColor("#d97706") if warn else QColor(t["text_primary"])
            for c, val in enumerate((attr_id, name, cur, thr), start=1):
                item = QTableWidgetItem(val)
                item.setForeground(text_color)
                self.smart_table.setItem(r, c, item)


# ---------------------------------------------------------------------------
# Resize/Move & Adjust Disk Layout Dialogs (resize_88003123.JPG & shrink_73332e99.JPG)
# ---------------------------------------------------------------------------

class ResizeDialog(DiskManStyledDialog):
    """Frameless DiskMan Resize/Move Partition dialog with interactive drag handles."""

    def __init__(self, parent=None, disk_info=None, disk_index: int = 0, partition_dict=None):
        super().__init__("Resize/Move", "", parent, show_help=True, width=640)
        self._part = partition_dict or {}
        total_b = float(self._part.get("total", 120 * 1024 ** 3) or (120 * 1024 ** 3))
        used_b = float(self._part.get("used", 12 * 1024 ** 3) or 0)
        cur_gb = max(1.0, total_b / (1024 ** 3))
        min_gb = max(0.5, used_b / (1024 ** 3) + 0.5)
        env_gb = max(cur_gb * 1.25, cur_gb + 20.0)
        is_low = bool(total_b > 0 and (used_b / total_b) >= 0.85 and total_b >= 2 * 1024 ** 3)

        # Step 1 header
        self.body.addLayout(self._step_header(1, "Step 1: select a partition you want to resize"))
        self.disk_strip = DialogDiskStrip(disk_info, disk_index=disk_index, parent=self)
        if self._part.get("device"):
            self.disk_strip.select_partition_by_label(self._part["device"])
        self.disk_strip.partitionSelected.connect(self._on_strip_part_selected)
        self.body.addWidget(self.disk_strip)

        # Step 2 header
        self.body.addLayout(self._step_header(2, "Step 2: drag dots from the head or tail to adjust"))
        self.handle_bar = InteractivePartitionHandleBar(env_gb, min_gb, cur_gb, is_low_space=is_low)
        self.body.addWidget(self.handle_bar)

        # Partition size spinbox
        t = self._tokens
        sz_row = QHBoxLayout()
        sz_row.setSpacing(14)
        sz_lbl = QLabel("Partition size:")
        sz_lbl.setStyleSheet(f"font-size: 12px; color: {t['text_secondary']}; border: none;")
        sz_row.addWidget(sz_lbl)

        self.size_input = QDoubleSpinBox()
        self.size_input.setDecimals(2)
        self.size_input.setSuffix(" GB")
        self.size_input.setRange(0.5, max(10240.0, env_gb))
        self.size_input.setValue(round(cur_gb, 2))
        self.size_input.setFixedWidth(138)
        sz_row.addWidget(self.size_input)
        sz_row.addStretch()
        self.body.addLayout(sz_row)

        # Sync slider <-> spinbox
        self.handle_bar.sizeChanged.connect(self._on_bar_resized)
        self.size_input.valueChanged.connect(self._on_spin_changed)

        # Collapsible Advanced Settings toggle
        self._adv_btn = QPushButton("Advanced Settings  ▾")
        self._adv_btn.setCursor(Qt.PointingHandCursor)
        self._adv_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; color: {t['accent']}; "
            "font-size: 12px; font-weight: 500; text-align: left; padding: 2px 0; }"
        )
        self._adv_btn.clicked.connect(self._toggle_advanced)
        self.body.addWidget(self._adv_btn, 0, Qt.AlignLeft)

        self._adv_box = QFrame()
        self._adv_box.setVisible(False)
        self._adv_box.setStyleSheet(f"QFrame {{ background: {t['surface_bg']}; border: 1px solid {t['border']}; border-radius: 5px; }}")
        al = QHBoxLayout(self._adv_box)
        al.setContentsMargins(12, 8, 12, 8)
        al.setSpacing(16)
        self._before_lbl = QLabel("Unallocated space before: 0.00 GB")
        self._before_lbl.setStyleSheet(f"font-size: 11px; color: {t['text_secondary']}; border: none;")
        self._after_lbl = QLabel(f"Unallocated space after: {self.handle_bar.unallocated_after_gb():.2f} GB")
        self._after_lbl.setStyleSheet(f"font-size: 11px; color: {t['text_secondary']}; border: none;")
        al.addWidget(self._before_lbl)
        al.addWidget(self._after_lbl)
        al.addStretch()
        self.body.addWidget(self._adv_box)

    def _step_header(self, num: int, text: str) -> QHBoxLayout:
        t = self._tokens
        hl = QHBoxLayout()
        hl.setSpacing(8)
        badge = QLabel(str(num))
        badge.setFixedSize(18, 18)
        badge.setAlignment(Qt.AlignCenter)
        badge.setStyleSheet(f"background: {t['accent']}; color: #ffffff; border-radius: 9px; font-size: 11px; font-weight: bold; border: none;")
        lbl = QLabel(text)
        lbl.setStyleSheet(f"font-size: 13px; font-weight: 500; color: {t['text_primary']}; border: none;")
        hl.addWidget(badge)
        hl.addWidget(lbl)
        hl.addStretch()
        return hl

    def _on_strip_part_selected(self, part: dict):
        total_b = float(part.get("total", 0) or (20 * 1024 ** 3))
        used_b = float(part.get("used", 0) or 0)
        cur_gb = max(0.5, total_b / (1024 ** 3))
        self.handle_bar.total_gb = max(cur_gb * 1.25, cur_gb + 20.0)
        self.handle_bar.min_gb = max(0.5, used_b / (1024 ** 3) + 0.5)
        self.handle_bar.is_low_space = bool(total_b > 0 and (used_b / total_b) >= 0.85 and total_b >= 2 * 1024 ** 3)
        self.size_input.blockSignals(True)
        self.size_input.setValue(round(cur_gb, 2))
        self.size_input.blockSignals(False)
        self.handle_bar.set_target_gb(cur_gb)

    def _on_bar_resized(self, new_gb: float):
        self.size_input.blockSignals(True)
        self.size_input.setValue(round(new_gb, 2))
        self.size_input.blockSignals(False)
        self._before_lbl.setText(f"Unallocated space before: {self.handle_bar.unallocated_before_gb():.2f} GB")
        self._after_lbl.setText(f"Unallocated space after: {self.handle_bar.unallocated_after_gb():.2f} GB")

    def _on_spin_changed(self, new_gb: float):
        self.handle_bar.set_target_gb(new_gb)
        self._before_lbl.setText(f"Unallocated space before: {self.handle_bar.unallocated_before_gb():.2f} GB")
        self._after_lbl.setText(f"Unallocated space after: {self.handle_bar.unallocated_after_gb():.2f} GB")

    def _toggle_advanced(self):
        vis = not self._adv_box.isVisible()
        self._adv_box.setVisible(vis)
        self._adv_btn.setText("Advanced Settings  ▴" if vis else "Advanced Settings  ▾")

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            return {"new_size": int(self.size_input.value() * (1024 ** 3))}
        return None


class AdjustLayoutDialog(DiskManStyledDialog):
    """Frameless Adjust Disk Layout dialog (Extend/Shrink) matching shrink_73332e99.JPG."""

    def __init__(self, disk_info=None, disk_index: int = 0, partition_dict=None, parent=None):
        super().__init__("Adjust Disk Layout", "", parent, show_help=True, width=650)
        self._part = partition_dict or {}
        total_b = float(self._part.get("total", 100 * 1024 ** 3) or (100 * 1024 ** 3))
        cur_gb = max(0.5, total_b / (1024 ** 3))

        # Top disk header
        top = QHBoxLayout()
        top.setSpacing(12)
        icon_lbl = QLabel()
        icon_lbl.setFixedSize(38, 38)
        icon_lbl.setAlignment(Qt.AlignCenter)
        icon_lbl.setPixmap(load_svg_icon("disk_management", "#ffffff", 22).pixmap(22, 22))
        icon_lbl.setStyleSheet("background: #3b82f6; border-radius: 6px; border: none;")
        top.addWidget(icon_lbl)

        txt = QVBoxLayout()
        txt.setSpacing(2)
        tk = self._tokens
        cap_str = f"{disk_info.size_gb:.2f} GB" if disk_info else "500.00 GB"
        model_str = (disk_info.model or disk_info.name) if disk_info else "Storage Drive"
        t = QLabel(f"Disk {disk_index} ({cap_str})")
        t.setStyleSheet(f"font-size: 14px; font-weight: 700; color: {tk['text_primary']}; border: none;")
        m = QLabel(model_str)
        m.setStyleSheet(f"font-size: 12px; color: {tk['text_secondary']}; border: none;")
        txt.addWidget(t)
        txt.addWidget(m)
        top.addLayout(txt, 1)
        self.body.addLayout(top)

        hint = QLabel("You can choose a partition and drag dots from the head or tail to change the whole disk layout.")
        hint.setStyleSheet(f"font-size: 12px; color: {tk['accent']}; border: none;")
        self.body.addWidget(hint)

        self.disk_strip = DialogDiskStrip(
            disk_info, disk_index=disk_index, resizable_handles=True, parent=self
        )
        if self._part.get("device"):
            self.disk_strip.select_partition_by_label(self._part["device"])
        self.disk_strip.partitionSelected.connect(self._on_part_clicked)
        self.disk_strip.partitionResized.connect(self._on_handle_dragged)
        self.body.addWidget(self.disk_strip)

        sz_row = QHBoxLayout()
        sz_row.setSpacing(14)
        sz_lbl = QLabel("Partition size:")
        sz_lbl.setStyleSheet(f"font-size: 12px; color: {tk['text_secondary']}; border: none;")
        sz_row.addWidget(sz_lbl)

        self.size_input = QDoubleSpinBox()
        self.size_input.setDecimals(2)
        self.size_input.setSuffix(" GB")
        self.size_input.setRange(0.5, max(10240.0, disk_info.size_gb if disk_info else 2048.0))
        self.size_input.setValue(round(cur_gb, 2))
        self.size_input.setFixedWidth(138)
        sz_row.addWidget(self.size_input)
        sz_row.addStretch()
        self.body.addLayout(sz_row)
        self.body.addSpacing(24)

    def _on_part_clicked(self, part: dict):
        cur_gb = max(0.5, float(part.get("total", 0) or (20 * 1024 ** 3)) / (1024 ** 3))
        self.size_input.setValue(round(cur_gb, 2))

    def _on_handle_dragged(self, new_gb: float):
        self.size_input.setValue(round(new_gb, 2))

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            return {"new_size": int(self.size_input.value() * (1024 ** 3))}
        return None


# ---------------------------------------------------------------------------
# Merge Partitions Dialog (matching merge_8dd8a5e8.JPG)
# ---------------------------------------------------------------------------

class MergeDialog(DiskManStyledDialog):
    """Frameless DiskMan Merge dialog with interactive checkable strip & live preview."""

    def __init__(self, source_label: str, candidates: list, parent=None,
                 disk_info=None, disk_index: int = 0):
        super().__init__("Merge", "", parent, show_help=True, width=650)
        self._source_label = source_label
        self._candidates = [c for c in (candidates or []) if c != source_label]
        self._disk_info = disk_info
        self._disk_index = disk_index
        self._selected_partner = ""

        self._add_label("Select a partition to merge")
        self.source_strip = DialogDiskStrip(
            disk_info, disk_index=disk_index, checkable_parts=True,
            locked_source_label=source_label, parent=self,
        )
        self.source_strip.selectionCheckedChanged.connect(self._on_checked_changed)
        self.body.addWidget(self.source_strip)

        # Fallback quick target selector when running without DiskInfo or unallocated
        t = self._tokens
        self.info_banner = QFrame()
        self.info_banner.setStyleSheet(f"QFrame {{ background: {t['accent_soft']}; border-radius: 4px; border: 1px solid {t['accent_border']}; }}")
        ibl = QHBoxLayout(self.info_banner)
        ibl.setContentsMargins(10, 6, 10, 6)
        ibl.setSpacing(8)
        ibadge = QLabel("i")
        ibadge.setFixedSize(16, 16)
        ibadge.setAlignment(Qt.AlignCenter)
        ibadge.setStyleSheet(f"background: {t['accent']}; color: white; border-radius: 8px; font-size: 10px; font-weight: bold; border: none;")
        self.banner_lbl = QLabel("Please select a partition to merge")
        self.banner_lbl.setStyleSheet(f"font-size: 12px; color: {t['accent']}; border: none;")
        ibl.addWidget(ibadge)
        ibl.addWidget(self.banner_lbl, 1)
        self.body.addWidget(self.info_banner)

        prev_hdr = QLabel("Disk layout after merge")
        prev_hdr.setStyleSheet(f"font-size: 12px; color: {t['text_secondary']}; border: none;")
        self.body.addWidget(prev_hdr)

        self.preview_container = QVBoxLayout()
        self.preview_strip = DialogDiskStrip(disk_info, disk_index=disk_index, parent=self)
        self.preview_container.addWidget(self.preview_strip)
        self.body.addLayout(self.preview_container)

        # Initially OK disabled until partner checked (matching merge_8dd8a5e8.JPG!)
        self.primary_btn.setEnabled(False)

    def _on_checked_changed(self, checked_parts: list):
        others = [p.get("device", "") for p in checked_parts if p.get("device") != self._source_label]
        if not others:
            self._selected_partner = ""
            self.banner_lbl.setText("Please select a partition to merge")
            self.primary_btn.setEnabled(False)
            self._rebuild_preview(None)
        else:
            partner = others[0]
            self._selected_partner = partner
            self.banner_lbl.setText(f"Partition '{partner}' will be merged into '{self._source_label}'")
            self.primary_btn.setEnabled(True)
            self._rebuild_preview(partner)

    def _rebuild_preview(self, partner_dev):
        while self.preview_container.count():
            it = self.preview_container.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

        if self._disk_info is None or not partner_dev:
            self.preview_strip = DialogDiskStrip(self._disk_info, disk_index=self._disk_index, parent=self)
            self.preview_container.addWidget(self.preview_strip)
            return

        # Synthesize shallow preview disk copy combining source + partner
        class _PreviewDisk:
            pass

        pd = _PreviewDisk()
        pd.size_gb = self._disk_info.size_gb
        pd.layout_type = getattr(self._disk_info, "layout_type", "Basic")
        pd.partition_table = getattr(self._disk_info, "partition_table", "GPT")
        new_parts = []
        partner_p = next((p for p in self._disk_info.partitions if p.get("device") == partner_dev), None)
        for p in self._disk_info.partitions:
            if p.get("device") == partner_dev:
                continue
            cp = dict(p)
            if p.get("device") == self._source_label and partner_p:
                cp["total"] = float(cp.get("total", 0)) + float(partner_p.get("total", 0))
                cp["used"] = float(cp.get("used", 0)) + float(partner_p.get("used", 0))
            new_parts.append(cp)
        pd.partitions = new_parts
        self.preview_strip = DialogDiskStrip(pd, disk_index=self._disk_index, parent=self)
        self.preview_strip.select_partition_by_label(self._source_label)
        self.preview_container.addWidget(self.preview_strip)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            target = self._selected_partner or (self._candidates[0] if self._candidates else "Adjacent")
            return {
                "source_partition_id": self._source_label,
                "target_partition_id": target,
            }
        return None


# ---------------------------------------------------------------------------
# Surface Test Dialog (matching surface_dialog_aff1abc8.JPG)
# ---------------------------------------------------------------------------

class _SurfaceScanWorker(QThread):
    progressUpdated = pyqtSignal(float, str)
    finished = pyqtSignal(object)

    def __init__(self, disk_id: str, scan_type: str = "quick"):
        super().__init__()
        self.disk_id = disk_id
        self.scan_type = scan_type
        self.op = None

    def run(self):
        self.op = SurfaceTestOperation(self.disk_id, scan_type=self.scan_type)
        self.op.on_progress(
            lambda p: self.progressUpdated.emit(float(p), getattr(self.op, "current_step", "Scanning sectors..."))
        )
        res = self.op.execute()
        self.finished.emit(res)

    def cancel(self):
        if self.op is not None:
            self.op.cancel()


class SurfaceTestDialog(DiskManStyledDialog):
    """Frameless live sector-map Surface Test modal backed by real sector counts & I/O."""

    def __init__(self, parent=None, target_name: str = "", total_bytes: float = 0, disk_id: str = None):
        title = f"Surface Test — {target_name}" if target_name else "Surface Test"
        super().__init__(title, "", parent, show_help=True, width=600)
        t = self._tokens

        self._disk_id = disk_id or target_name or ""
        resolved_bytes = float(total_bytes or 0.0)
        if resolved_bytes <= 0 and self._disk_id:
            store = DiskStateStore.get_instance()
            disk_obj = store.get_disk(self._disk_id)
            if disk_obj is not None:
                raw_sz = disk_obj.get("size_bytes", 0) if isinstance(disk_obj, dict) else getattr(disk_obj, "size_bytes", 0)
                resolved_bytes = float(raw_sz or 0)
            if resolved_bytes <= 0:
                img_path = store.get_image_path_for_disk(self._disk_id) or ""
                geom = DiskEngine.query_block_geometry(img_path or self._disk_id)
                if geom.get("total_bytes"):
                    resolved_bytes = float(geom["total_bytes"])

        self._total_sectors = int(resolved_bytes // 512) if resolved_bytes > 0 else 0
        self._scan_mode = "quick" if SettingsService().get("fast_scan", True) else "full"
        self._progress = 0.0
        self._start_ts = time.perf_counter()
        self._scan_worker = None

        self.grid = SectorGridWidget(cols=58, rows=16)
        self.grid.set_progress(0.0)
        self.body.addWidget(self.grid)

        prog_row = QHBoxLayout()
        prog_row.setSpacing(10)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedHeight(9)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setStyleSheet(f"""
            QProgressBar {{ background: {t['progress_track']}; border-radius: 4px; border: none; }}
            QProgressBar::chunk {{ background: {t['accent']}; border-radius: 4px; }}
        """)
        prog_row.addWidget(self.progress_bar, 1)
        self.step_lbl = QLabel("Scanning surface sectors...")
        self.step_lbl.setStyleSheet(f"font-size: 11px; color: {t['accent']}; font-weight: 600; border: none;")
        prog_row.addWidget(self.step_lbl)
        self.body.addLayout(prog_row)

        stats_grid = QGridLayout()
        stats_grid.setHorizontalSpacing(22)
        stats_grid.setVerticalSpacing(5)
        self._stat_vals = {}
        total_sec_txt = f"{self._total_sectors:,}" if self._total_sectors > 0 else "Unavailable"
        rows = [
            ("Progress:", "0.00 %"),
            ("Current sectors:", "0" if self._total_sectors > 0 else "Unavailable"),
            ("Total sectors:", total_sec_txt),
            ("Bad sectors:", "0"),
            ("Elapsed time:", "00:00:00"),
            ("Remaining time:", "Calculating..."),
            ("Speed:", "Measuring..."),
        ]
        for idx, (k, v) in enumerate(rows):
            kl = QLabel(k)
            kl.setStyleSheet(f"font-size: 12px; color: {t['text_primary']}; border: none;")
            vl = QLabel(v)
            vl.setStyleSheet(f"font-size: 12px; color: {t['text_secondary']}; border: none;")
            stats_grid.addWidget(kl, idx, 0)
            stats_grid.addWidget(vl, idx, 1)
            self._stat_vals[k] = vl
        stats_grid.setColumnStretch(1, 1)
        self.body.addLayout(stats_grid)

        self.set_button_labels("Queue Full Scan", "Cancel")
        self._start_live_scan()

    def _start_live_scan(self):
        self._start_ts = time.perf_counter()
        self._scan_worker = _SurfaceScanWorker(self._disk_id, scan_type=self._scan_mode)
        self._scan_worker.progressUpdated.connect(self._on_scan_progress)
        self._scan_worker.finished.connect(self._on_scan_finished)
        self._scan_worker.start()

    def _on_scan_progress(self, ratio: float, step: str):
        self._progress = max(0.0, min(1.0, float(ratio)))
        pct = int(round(self._progress * 100))
        self.grid.set_progress(self._progress)
        self.progress_bar.setValue(pct)
        if step:
            self.step_lbl.setText(step)

        elapsed = max(0.05, time.perf_counter() - self._start_ts)
        eh, er = divmod(int(elapsed), 3600)
        em, es = divmod(er, 60)
        rem_sec = int(elapsed * (1.0 - self._progress) / max(0.01, self._progress)) if self._progress > 0.02 else 0
        rh, rr = divmod(rem_sec, 3600)
        rm, rs = divmod(rr, 60)

        self._stat_vals["Progress:"].setText(f"{self._progress * 100:.2f} %")
        if self._total_sectors > 0:
            cur_sec = int(self._total_sectors * self._progress)
            self._stat_vals["Current sectors:"].setText(f"{cur_sec:,}")
        else:
            self._stat_vals["Current sectors:"].setText("Unavailable")
        self._stat_vals["Elapsed time:"].setText(f"{eh:02d}:{em:02d}:{es:02d}")
        self._stat_vals["Remaining time:"].setText(f"{rh:02d}:{rm:02d}:{rs:02d}")

    def _on_scan_finished(self, result):
        data = (result.data or {}) if result else {}
        if result and not result.success:
            err_msg = result.message or "Surface scan failed."
            self.step_lbl.setStyleSheet("font-size: 11px; color: #dc2626; font-weight: 600; border: none;")
            self.step_lbl.setText(err_msg[:72])
            self._stat_vals["Remaining time:"].setText("Stopped")
            self._stat_vals["Speed:"].setText("Unavailable")
            return
        bad = int(data.get("bad_sectors", 0))
        verified_b = int(data.get("bytes_verified", 0))
        elapsed = max(0.05, float(data.get("elapsed_sec", time.perf_counter() - self._start_ts)))
        speed_txt = (
            f"{((verified_b / (1024 * 1024)) / elapsed) * 60.0:.2f} (MB/Min)"
            if verified_b > 0
            else "Unavailable"
        )
        self.grid.set_progress(1.0)
        self.progress_bar.setValue(100)
        self.step_lbl.setText(f"Completed — {bad} bad sector(s) found")
        self._stat_vals["Progress:"].setText("100.00 %")
        self._stat_vals["Current sectors:"].setText(f"{self._total_sectors:,}" if self._total_sectors > 0 else "Unavailable")
        self._stat_vals["Bad sectors:"].setText(str(bad))
        self._stat_vals["Remaining time:"].setText("00:00:00")
        self._stat_vals["Speed:"].setText(speed_txt)

    def _stop_worker(self):
        if self._scan_worker is not None and self._scan_worker.isRunning():
            self._scan_worker.cancel()
            self._scan_worker.wait(500)

    def closeEvent(self, event):
        self._stop_worker()
        super().closeEvent(event)

    def done(self, r):
        self._stop_worker()
        super().done(r)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            return {"test_type": "Full test", "scan_type": "full"}
        return None


# ---------------------------------------------------------------------------
# All Other Disk & Partition Dialogs (Frameless + Unified DiskMan Polish)
# ---------------------------------------------------------------------------

class FormatDialog(DiskManStyledDialog):
    def __init__(self, parent=None, target_label: str = ""):
        super().__init__(f"Format Partition {target_label}".strip(),
                         "Choose volume filesystem, cluster allocation, and volume label.", parent)
        self._add_label("Partition label")
        self.label_input = QLineEdit()
        self.label_input.setPlaceholderText("New Volume")
        self.body.addWidget(self.label_input)

        self._add_label("File system")
        self.fs_combo = QComboBox()
        self.fs_combo.addItems(["NTFS", "FAT32", "EXFAT", "EXT4"])
        default_fs = str(SettingsService().get("filesystem_default", "EXT4")).upper()
        idx = self.fs_combo.findText(default_fs, Qt.MatchFixedString)
        if idx >= 0:
            self.fs_combo.setCurrentIndex(idx)
        self.body.addWidget(self.fs_combo)

        self.quick_checkbox = QCheckBox("Perform a quick format")
        self.quick_checkbox.setChecked(True)
        self.body.addWidget(self.quick_checkbox)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            return {
                "fs_type": self.fs_combo.currentText(),
                "label": self.label_input.text().strip(),
                "quick_format": self.quick_checkbox.isChecked(),
            }
        return None


class CloneDialog(DiskManStyledDialog):
    def __init__(self, target_disks, parent=None, source_disk_info=None):
        super().__init__("Clone Partition", "Select destination drive to clone partition data.", parent)
        if source_disk_info is not None:
            self.body.addWidget(DialogDiskStrip(source_disk_info, disk_index=0, parent=self))
        self._add_label("Target disk")
        self.target_combo = QComboBox()
        self.target_combo.addItems(target_disks)
        self.body.addWidget(self.target_combo)
        self.verify_checkbox = QCheckBox("Optimize for SSD (4K sector alignment)")
        self.verify_checkbox.setChecked(True)
        self.body.addWidget(self.verify_checkbox)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            return {
                "target_disk_id": self.target_combo.currentText(),
                "verify": self.verify_checkbox.isChecked(),
            }
        return None


class LabelDialog(DiskManStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Change Label", "Set a new display label for this volume.", parent)
        self._add_label("New volume label")
        self.label_input = QLineEdit()
        self.label_input.setPlaceholderText("Enter partition label")
        self.label_input.textChanged.connect(self._validate_label)
        self.body.addWidget(self.label_input)
        self.primary_btn.setEnabled(False)

    def _validate_label(self, text: str):
        self.primary_btn.setEnabled(bool(text.strip()))

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            label = self.label_input.text().strip()
            if not label:
                return None
            return {"label": label}
        return None


class CheckFileSystemDialog(DiskManStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Check File System", "Inspect filesystem metadata and fix volume errors.", parent)
        self.auto_fix = QCheckBox("Try to fix errors if found")
        self.auto_fix.setChecked(True)
        self.body.addWidget(self.auto_fix)
        self.recover_bad = QCheckBox("Surface scan for readable bad sectors")
        self.body.addWidget(self.recover_bad)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            return {
                "fix_errors": self.auto_fix.isChecked(),
                "force_dismount": self.recover_bad.isChecked(),
                "auto_fix": self.auto_fix.isChecked(),
                "recover_bad_sectors": self.recover_bad.isChecked(),
            }
        return None


class DefragmentDialog(DiskManStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Defragment", "Optimize contiguous file placement for faster reads.", parent)
        self._add_label("Optimization method")
        self.method_combo = QComboBox()
        self.method_combo.addItems(["Quick", "Full", "Consolidate free space"])
        self.body.addWidget(self.method_combo)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            method = self.method_combo.currentText().strip().lower()
            return {
                "method": self.method_combo.currentText(),
                "optimize": method in {"full", "consolidate free space"},
                "force_defrag": method == "full",
            }
        return None


class SetActiveDialog(DiskManStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Set Active Partition", "", parent, show_help=False, width=500)
        self._add_alert_row(
            "Do you want to set this partition as the active boot partition?",
            warning=True,
            subtext="Only one primary partition per MBR disk can be marked active.",
        )
        self.set_button_labels("Yes", "No")

    def get_values(self):
        return {} if self.exec_() == QDialog.Accepted else None


class HidePartitionDialog(DiskManStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Hide Partition", "", parent, show_help=False, width=500)
        self._add_alert_row(
            "Hide the selected partition from the operating system?",
            warning=False,
            subtext="The volume drive letter will be removed to prevent accidental edits.",
        )
        self.set_button_labels("Yes", "No")

    def get_values(self):
        return {} if self.exec_() == QDialog.Accepted else None


class SetReadOnlyDialog(DiskManStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Set Read-Only", "", parent, show_help=False, width=500)
        self._add_alert_row(
            "Enable write protection on the selected partition?",
            warning=False,
            subtext="Applications will be prevented from modifying or deleting files on this volume.",
        )
        self.set_button_labels("Yes", "No")

    def get_values(self):
        return {} if self.exec_() == QDialog.Accepted else None


class WipePartitionDialog(DiskManStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Wipe Partition", "", parent, width=540)
        self._add_alert_row(
            "All sectors in this partition will be permanently erased.",
            warning=True,
        )
        self._add_label("Wipe method")
        self.method_combo = QComboBox()
        self.method_combo.addItems(["Zero fill (1 pass)", "DoD 5220.22-M (3 pass)", "Gutmann (35 pass)", "Random data"])
        svc = SettingsService()
        default_wipe = str(svc.get("default_wipe_method", "Zero fill (1 pass)"))
        idx = self.method_combo.findText(default_wipe, Qt.MatchFixedString)
        if idx >= 0:
            self.method_combo.setCurrentIndex(idx)
        self.body.addWidget(self.method_combo)
        self.verify = QCheckBox("Verify zeroed sectors after wipe")
        self.verify.setChecked(bool(svc.get("verify_after_wipe", True)))
        self.body.addWidget(self.verify)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            m = self.method_combo.currentText().lower()
            if "gutmann" in m:
                method, passes = "random", 7
            elif "dod" in m:
                method, passes = "zeros", 3
            elif "random" in m:
                method, passes = "random", 1
            else:
                method, passes = "zeros", 1
            return {"method": method, "passes": passes, "verify": self.verify.isChecked()}
        return None


class RecoverPartitionDialog(DiskManStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Partition Recovery", "Scan unallocated space to restore lost partitions.", parent)
        self._add_label("Scan mode")
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["Quick scan", "Full scan", "Deep scan"])
        self.body.addWidget(self.mode_combo)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            m = self.mode_combo.currentText().lower()
            return {"mode": self.mode_combo.currentText(), "scan_type": "full" if ("full" in m or "deep" in m) else "quick"}
        return None


class CloneDiskDialog(DiskManStyledDialog):
    def __init__(self, disks, parent=None):
        super().__init__("Clone Disk / Migrate OS", "Copy all partitions and boot records to another drive.", parent)
        self._add_label("Source disk")
        self.source_combo = QComboBox()
        self.source_combo.addItems(disks)
        self.body.addWidget(self.source_combo)
        self._add_label("Target disk")
        self.target_combo = QComboBox()
        self.target_combo.addItems(disks)
        if len(disks) > 1:
            self.target_combo.setCurrentIndex(1)
        self.body.addWidget(self.target_combo)
        self.verify = QCheckBox("Optimize target layout for SSD 4K alignment")
        self.verify.setChecked(True)
        self.body.addWidget(self.verify)
        self._same_hint = QLabel("Source and target disks must be different.")
        self._same_hint.setStyleSheet("color: #dc2626; font-size: 11px; border: none;")
        self.body.addWidget(self._same_hint)
        self.source_combo.currentIndexChanged.connect(self._validate_pair)
        self.target_combo.currentIndexChanged.connect(self._validate_pair)
        self._validate_pair()

    def _validate_pair(self):
        s = self.source_combo.currentText()
        t = self.target_combo.currentText()
        valid = bool(s and t and s != t)
        self._same_hint.setVisible(not valid)
        self.primary_btn.setEnabled(valid)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            s = self.source_combo.currentText()
            t = self.target_combo.currentText()
            if not s or not t or s == t:
                return None
            return {"source_disk_id": s, "target_disk_id": t, "source_disk": s, "target_disk": t, "verify": self.verify.isChecked()}
        return None


class InitializeDiskDialog(DiskManStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Convert / Initialize Disk", "Choose target partition table style (MBR or GPT).", parent)
        self._add_label("Partition style")
        self.style_combo = QComboBox()
        self.style_combo.addItems(["GPT (GUID Partition Table)", "MBR (Master Boot Record)"])
        self.body.addWidget(self.style_combo)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            target = "mbr" if "mbr" in self.style_combo.currentText().lower() else "gpt"
            return {"partition_style": self.style_combo.currentText(), "target_partition_type": target}
        return None


class RebuildMBRDialog(DiskManStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Rebuild MBR", "", parent, show_help=False, width=500)
        self._add_alert_row(
            "Rebuild the Master Boot Record on this disk?",
            warning=True,
            subtext="Fixes damaged boot code without altering existing partitions or files.",
        )
        self.set_button_labels("Yes", "No")

    def get_values(self):
        return {} if self.exec_() == QDialog.Accepted else None


class WipeDiskDialog(DiskManStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Wipe Disk", "", parent, width=540)
        self._add_alert_row("All partitions and data on this disk will be erased!", warning=True)
        self._add_label("Wipe method")
        self.method_combo = QComboBox()
        self.method_combo.addItems(["Zero fill (1 pass)", "DoD 5220.22-M (3 pass)", "Gutmann (35 pass)", "Random data"])
        svc = SettingsService()
        default_wipe = str(svc.get("default_wipe_method", "Zero fill (1 pass)"))
        idx = self.method_combo.findText(default_wipe, Qt.MatchFixedString)
        if idx >= 0:
            self.method_combo.setCurrentIndex(idx)
        self.body.addWidget(self.method_combo)
        self.verify = QCheckBox("Verify after wipe")
        self.verify.setChecked(bool(svc.get("verify_after_wipe", True)))
        self.body.addWidget(self.verify)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            m = self.method_combo.currentText().lower()
            if "gutmann" in m:
                method, passes = "random", 7
            elif "dod" in m:
                method, passes = "zeros", 3
            elif "random" in m:
                method, passes = "random", 1
            else:
                method, passes = "zero", 1
            return {"method": method, "passes": passes, "verify": self.verify.isChecked()}
        return None


class ChangeDriveLetterDialog(DiskManStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Change Drive Letter", "Assign an available drive letter to this partition.", parent)
        self._add_label("New drive letter")
        self.letter_combo = QComboBox()
        self.letter_combo.addItems([f"{chr(c)}:" for c in range(ord("C"), ord("Z") + 1)])
        self.body.addWidget(self.letter_combo)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            return {"drive_letter": self.letter_combo.currentText().replace(":", "").upper()}
        return None


class CreatePartitionDialog(DiskManStyledDialog):
    """Frameless Create Partition dialog with live interactive handle bar."""

    def __init__(self, max_gb=50, parent=None):
        super().__init__("Create Partition", "Configure partition size, filesystem, and drive letter.", parent, width=610)
        max_gb = max(1, int(max_gb))
        init_gb = max(1, min(max_gb, 20))

        self.handle_bar = InteractivePartitionHandleBar(float(max_gb), 1.0, float(init_gb), False)
        self.body.addWidget(self.handle_bar)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(8)

        grid.addWidget(QLabel("Partition label:"), 0, 0)
        self.label_input = QLineEdit("New Volume")
        grid.addWidget(self.label_input, 0, 1)

        grid.addWidget(QLabel("Partition size:"), 0, 2)
        self.size_input = QSpinBox()
        self.size_input.setSuffix(" GB")
        self.size_input.setRange(1, max_gb)
        self.size_input.setValue(init_gb)
        grid.addWidget(self.size_input, 0, 3)

        grid.addWidget(QLabel("File system:"), 1, 0)
        self.fs_combo = QComboBox()
        self.fs_combo.addItems(["NTFS", "EXT4", "FAT32", "EXFAT"])
        default_fs = str(SettingsService().get("filesystem_default", "EXT4")).upper()
        idx = self.fs_combo.findText(default_fs, Qt.MatchFixedString)
        if idx >= 0:
            self.fs_combo.setCurrentIndex(idx)
        grid.addWidget(self.fs_combo, 1, 1)

        grid.addWidget(QLabel("Drive letter:"), 1, 2)
        self.letter_combo = QComboBox()
        self.letter_combo.addItems([chr(c) for c in range(ord("E"), ord("Z") + 1)])
        grid.addWidget(self.letter_combo, 1, 3)

        grid.addWidget(QLabel("Create as:"), 2, 0)
        self.type_combo = QComboBox()
        self.type_combo.addItems(["Primary", "Logical"])
        grid.addWidget(self.type_combo, 2, 1)

        self.body.addLayout(grid)
        self.handle_bar.sizeChanged.connect(lambda v: self.size_input.setValue(max(1, int(round(v)))))
        self.size_input.valueChanged.connect(lambda v: self.handle_bar.set_target_gb(float(v)))

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            return {
                "label": self.label_input.text().strip() or "New Volume",
                "size": self.size_input.value() * (1024 ** 3),
                "fs_type": self.fs_combo.currentText(),
                "drive_letter": self.letter_combo.currentText(),
                "primary": self.type_combo.currentText() == "Primary",
                "quick_format": True,
            }
        return None


class ChangeClusterSizeDialog(DiskManStyledDialog):
    def __init__(self, partition_label: str, fs_type: str = "NTFS", parent=None):
        super().__init__("Change Cluster Size", f"Adjust allocation unit size on {partition_label} ({fs_type}).", parent)
        self._fs_type = fs_type or "NTFS"
        self._add_label("New cluster size")
        self.cluster_combo = QComboBox()
        self.cluster_combo.addItems(["4 KB (Recommended)", "8 KB", "16 KB", "32 KB", "64 KB"])
        default_cs = str(SettingsService().get("cluster_size", "4 KB (Recommended)"))
        idx = self.cluster_combo.findText(default_cs, Qt.MatchFixedString)
        if idx >= 0:
            self.cluster_combo.setCurrentIndex(idx)
        self.body.addWidget(self.cluster_combo)
        self._add_hint("Larger clusters boost large-file sequential speed; 4 KB maximizes space efficiency.")

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            return {
                "fs_type": self._fs_type,
                "cluster_size": self.cluster_combo.currentText(),
                "quick_format": True,
            }
        return None


class ExplorePartitionDialog(DiskManStyledDialog):
    def __init__(self, partition_info: dict, parent=None):
        dev = partition_info.get("device", "Partition")
        fs = partition_info.get("file_system", "NTFS")
        super().__init__(f"Explore {dev}", f"Browse top-level folders and system files ({fs}).", parent, width=600)

        table = QTableWidget(0, 4)
        table.setHorizontalHeaderLabels(["Name", "Type", "Size", "Modified"])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setMinimumHeight(230)
        t = self._tokens
        table.setStyleSheet(f"""
            QTableWidget {{ border: 1px solid {t['border']}; border-radius: 5px; font-size: 12px; background: {t['card_bg']}; color: {t['text_primary']}; }}
            QHeaderView::section {{ background: {t['header_bg']}; border: none; padding: 7px; font-weight: bold; color: {t['text_secondary']}; font-size: 11px; }}
        """)

        entries = []
        mp = partition_info.get("mount_point", "")
        if mp and os.path.isdir(mp):
            try:
                for entry in sorted(os.scandir(mp), key=lambda e: (not e.is_dir(), e.name))[:50]:
                    typ = "Folder" if entry.is_dir() else "File"
                    try:
                        st = entry.stat()
                        sz = "-" if entry.is_dir() else (
                            f"{st.st_size} B" if st.st_size < 1024 else f"{st.st_size / 1024:.1f} KB"
                        )
                        mtime = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
                    except Exception:
                        sz = "-"
                        mtime = "-"
                    entries.append((entry.name, typ, sz, mtime))
            except Exception:
                entries = []

        if not entries:
            entries = [
                ("Volume is empty — 0 files", "-", "0 KB", "-"),
            ]

        table.setRowCount(len(entries))
        for r, row_vals in enumerate(entries):
            for c, val in enumerate(row_vals):
                table.setItem(r, c, QTableWidgetItem(val))

        self.body.addWidget(table)
        self.set_button_labels("Close", None)


class VirtualDiskDialog(DiskManStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Virtual Disk", "Create or attach a virtual VHD/VHDX drive to My Disks.", parent)
        self._add_label("Virtual disk label")
        self.name_input = QLineEdit("DiskMan Virtual VHDX")
        self.body.addWidget(self.name_input)

        self._add_label("Virtual disk size (GB)")
        self.size_spin = QSpinBox()
        self.size_spin.setRange(8, 2048)
        self.size_spin.setValue(64)
        self.body.addWidget(self.size_spin)

        self._add_label("Partition table")
        self.pt_combo = QComboBox()
        self.pt_combo.addItems(["GPT", "MBR"])
        self.body.addWidget(self.pt_combo)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            return {
                "name": self.name_input.text().strip() or "Virtual Disk",
                "size_gb": float(self.size_spin.value()),
                "pt_table": self.pt_combo.currentText(),
            }
        return None


class _ToolkitWorker(QThread):
    progressUpdated = pyqtSignal(int, str)
    finished = pyqtSignal(dict)

    def __init__(self, toolkit_service: ToolkitService, tool_name: str, target_id: str, extra_param: str = ""):
        super().__init__()
        self.svc = toolkit_service
        self.tool_name = tool_name
        self.target_id = target_id
        self.extra_param = extra_param

    def run(self):
        def _cb(p, step=""):
            self.progressUpdated.emit(int(round(max(0.0, min(1.0, float(p))) * 100)), step or "Executing tool...")

        t = self.tool_name
        if t == "4K Alignment Check":
            res = self.svc.check_4k_alignment(self.target_id, progress_callback=_cb)
        elif t == "Disk Cleanup":
            res = self.svc.disk_cleanup(self.target_id, progress_callback=_cb)
        elif t == "Fix Boot Errors":
            res = self.svc.fix_boot_errors(self.target_id, progress_callback=_cb)
        elif t == "Data Recovery Scan":
            res = self.svc.data_recovery_scan(self.target_id, progress_callback=_cb)
        elif t == "Partition Backup":
            res = self.svc.partition_backup(self.target_id, self.extra_param, progress_callback=_cb)
        elif t == "Rebuild MBR":
            res = self.svc.rebuild_mbr(self.target_id, progress_callback=_cb)
        elif t == "Filesystem Integrity Scan":
            res = self.svc.check_filesystem(self.target_id, progress_callback=_cb)
        elif t == "Defragment & Optimize":
            res = self.svc.defragment_partition(self.target_id, progress_callback=_cb)
        elif t == "Surface Test":
            res = self.svc.run_surface_test(self.target_id, scan_type="quick", progress_callback=_cb)
        elif t == "Secure Erase":
            res = self.svc.secure_erase(self.target_id, method=self.extra_param or "DoD 5220.22-M", progress_callback=_cb)
        else:
            res = {"success": False, "message": f"Unknown tool: {t}", "data": {}}
        self.finished.emit(res)


class ToolkitExecutionDialog(DiskManStyledDialog):
    """Frameless real-time progress execution dialog for Toolkit tools."""

    toolCompleted = pyqtSignal(str, str, dict)  # tool_name, target_id, result

    _PARTITION_TOOLS = {"Disk Cleanup", "Data Recovery Scan", "Partition Backup", "Filesystem Integrity Scan", "Defragment & Optimize"}

    def __init__(self, tool_name: str, toolkit_service: ToolkitService, disks: list, parent=None):
        super().__init__(tool_name, f"Select a target volume or drive and execute {tool_name}.", parent, width=610)
        self.tool_name = tool_name
        self.svc = toolkit_service
        self.disks = disks or []
        self._worker = None
        self.last_result = None

        self._is_part_tool = tool_name in self._PARTITION_TOOLS
        self._add_label("Target Partition" if self._is_part_tool else "Target Disk")

        self.target_combo = QComboBox()
        for idx, d in enumerate(self.disks):
            if self._is_part_tool:
                for p in d.partitions:
                    if p.get("type") != "Unallocated":
                        dev = p.get("device", "")
                        lbl = p.get("label", "")
                        fs = p.get("file_system", "")
                        self.target_combo.addItem(f"Disk {idx} — {dev} ({lbl}, {fs})", dev)
            else:
                self.target_combo.addItem(f"Disk {idx} — {d.model} ({d.size_gb:.2f} GB)", d.device)
        if self.target_combo.count() == 0:
            self.target_combo.addItem("No target volumes detected", "")
        self.body.addWidget(self.target_combo)

        self.extra_input = None
        if tool_name == "Partition Backup":
            self._add_label("Backup archive path (leave blank for automatic location)")
            self.extra_input = QLineEdit("")
            self.extra_input.setPlaceholderText("~/.DiskMan/backups/backup_<partition>.tar.gz")
            self.body.addWidget(self.extra_input)

        t = self._tokens
        # Real-time progress panel
        prog_card = QFrame()
        prog_card.setStyleSheet(f"QFrame {{ background: {t['subtle_bg']}; border: 1px solid {t['border']}; border-radius: 6px; }}")
        pl = QVBoxLayout(prog_card)
        pl.setContentsMargins(14, 12, 14, 12)
        pl.setSpacing(6)

        hdr = QHBoxLayout()
        self.step_lbl = QLabel("Ready to execute")
        self.step_lbl.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {t['text_primary']}; border: none; background: transparent;")
        self.pct_lbl = QLabel("0%")
        self.pct_lbl.setMinimumWidth(48)
        self.pct_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.pct_lbl.setStyleSheet(f"font-size: 12px; font-weight: bold; color: {t['accent']}; border: none; background: transparent;")
        hdr.addWidget(self.step_lbl, 1)
        hdr.addWidget(self.pct_lbl)
        pl.addLayout(hdr)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedHeight(10)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setStyleSheet(f"""
            QProgressBar {{ background: {t['progress_track']}; border-radius: 5px; border: none; }}
            QProgressBar::chunk {{ background: {t['accent']}; border-radius: 5px; }}
        """)
        pl.addWidget(self.progress_bar)
        self.body.addWidget(prog_card)

        # Structured results table (shown when data rows exist)
        self.result_table = QTableWidget(0, 4)
        self.result_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.result_table.verticalHeader().setVisible(False)
        self.result_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.result_table.setMinimumHeight(140)
        self.result_table.setStyleSheet(f"""
            QTableWidget {{ border: 1px solid {t['border']}; border-radius: 5px; font-size: 11px; background: {t['card_bg']}; color: {t['text_primary']}; }}
            QHeaderView::section {{ background: {t['header_bg']}; border: none; padding: 6px; font-weight: bold; color: {t['text_secondary']}; }}
        """)
        self.result_table.setVisible(False)
        self.body.addWidget(self.result_table)

        self.result_msg = QLabel("")
        self.result_msg.setWordWrap(True)
        self.result_msg.setStyleSheet(f"font-size: 12px; color: {t['text_primary']}; border: none;")
        self.body.addWidget(self.result_msg)

        # Replace default primary click so Run Tool doesn't immediately close dialog
        self.primary_btn.clicked.disconnect()
        self.primary_btn.clicked.connect(self._on_run_clicked)
        self.set_button_labels(f"Run {tool_name}", "Close")

    def _on_run_clicked(self):
        target_id = self.target_combo.currentData() or self.target_combo.currentText()
        if not target_id:
            return
        extra = self.extra_input.text().strip() if self.extra_input is not None else ""
        self.primary_btn.setEnabled(False)
        self.target_combo.setEnabled(False)
        self.progress_bar.setValue(0)
        self.pct_lbl.setText("0%")
        self.step_lbl.setText(f"Starting {self.tool_name}...")
        self.result_msg.setText("")
        self.result_table.setVisible(False)

        self._worker = _ToolkitWorker(self.svc, self.tool_name, target_id, extra)
        self._worker.progressUpdated.connect(self._on_progress)
        self._worker.finished.connect(lambda res, tid=target_id: self._on_finished(tid, res))
        self._worker.start()

    def _on_progress(self, pct: int, step: str):
        self.progress_bar.setValue(max(0, min(100, pct)))
        self.pct_lbl.setText(f"{pct}%")
        if step:
            self.step_lbl.setText(step)

    def _on_finished(self, target_id: str, result: dict):
        self.last_result = result
        self.primary_btn.setEnabled(True)
        self.target_combo.setEnabled(True)
        ok = bool(result.get("success"))
        self.progress_bar.setValue(100 if ok else 0)
        self.pct_lbl.setText("100%" if ok else "Failed")
        self.step_lbl.setText("Completed" if ok else "Execution failed")
        self.result_msg.setStyleSheet(
            f"font-size: 12px; font-weight: 600; color: {'#15803d' if ok else '#dc2626'}; border: none;"
        )
        self.result_msg.setText(result.get("message", ""))

        data = result.get("data", {})
        if "partitions" in data and isinstance(data["partitions"], list):
            parts = data["partitions"]
            self.result_table.setHorizontalHeaderLabels(["Partition", "Start LBA", "Cluster Size", "4K Aligned"])
            self.result_table.setRowCount(len(parts))
            for r, row in enumerate(parts):
                self.result_table.setItem(r, 0, QTableWidgetItem(str(row.get("partition", ""))))
                self.result_table.setItem(r, 1, QTableWidgetItem(str(row.get("offset_lba", ""))))
                self.result_table.setItem(r, 2, QTableWidgetItem(f"{row.get('cluster_bytes', 4096)} B"))
                st = QTableWidgetItem("Aligned ✓" if row.get("aligned_4k") else "Misaligned")
                st.setForeground(QColor("#16a34a" if row.get("aligned_4k") else "#dc2626"))
                self.result_table.setItem(r, 3, st)
            self.result_table.setVisible(True)
        elif "items" in data and isinstance(data["items"], list) and data["items"]:
            items = data["items"]
            self.result_table.setHorizontalHeaderLabels(["Item Name", "Category", "Size", "Status"])
            self.result_table.setRowCount(len(items))
            for r, it in enumerate(items):
                self.result_table.setItem(r, 0, QTableWidgetItem(str(it.get("name", ""))))
                self.result_table.setItem(r, 1, QTableWidgetItem(str(it.get("type", ""))))
                self.result_table.setItem(r, 2, QTableWidgetItem(format_capacity(it.get("size_bytes", 0))))
                st = QTableWidgetItem(str(it.get("status", "")))
                st.setForeground(QColor("#16a34a"))
                self.result_table.setItem(r, 3, st)
            self.result_table.setVisible(True)

        self.toolCompleted.emit(self.tool_name, target_id, result)

    def done(self, r):
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait(500)
        super().done(r)
