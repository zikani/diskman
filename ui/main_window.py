import sys
import os
import json
import logging
import platform
import tempfile
from datetime import datetime

logger = logging.getLogger(__name__)

from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QFrame, QComboBox, QSizePolicy, QScrollArea,
    QStackedWidget, QTableWidget, QTableWidgetItem, QHeaderView,
    QStatusBar, QProgressBar, QDialog, QRadioButton,
    QButtonGroup, QGridLayout
)
from PyQt5.QtCore import Qt, QSize, QRect, QTimer, QThread, pyqtSignal, QT_VERSION_STR, PYQT_VERSION_STR
from PyQt5.QtGui import QPainter, QPen, QBrush, QColor, QFont, QFontMetrics

from core.toolkit import ToolkitService
from core.disk_engine import DiskEngine
from core.models import FileSystem
from core.operation_service import OperationService
from core.partition_manager_service import PartitionManagerService
from core.performance_service import PerformanceService
from core.settings_service import SettingsService
from core.disk_store import DiskStateStore
from core.utils import run_as_admin
from core.operations.disk_ops import ConvertDiskOperation, RebuildMBROperation
from core.operations.disk_ops.convert import PartitionTableType
from core.operations.partition_ops import FormatPartitionOperation
from .disk_utils import DiskManager, DiskInfo
from .theme import apply_theme, get_theme_tokens
from .widgets import (
    CustomMessageBox,
    ConfirmOperationDialog,
    ResizeDialog,
    AdjustLayoutDialog,
    FormatDialog,
    CloneDialog,
    LabelDialog,
    CheckFileSystemDialog,
    DefragmentDialog,
    SetActiveDialog,
    HidePartitionDialog,
    SetReadOnlyDialog,
    WipePartitionDialog,
    RecoverPartitionDialog,
    CloneDiskDialog,
    InitializeDiskDialog,
    RebuildMBRDialog,
    SurfaceTestDialog,
    WipeDiskDialog,
    ChangeDriveLetterDialog,
    DeletePartitionDialog,
    CreatePartitionDialog,
    PropertiesDialog,
    MergeDialog,
    ChangeClusterSizeDialog,
    ExplorePartitionDialog,
    VirtualDiskDialog,
    DiskHealthDialog,
    ToolkitExecutionDialog,
)
from .widgets.diskman_pages import (
    load_svg_icon,
    format_capacity,
    hex_to_rgba,
    DiskManTelemetryChip,
    DiskManDiskCard,
    DiscoveryPage,
    DiskClonePage,
    PartitionRecoveryPage,
    BootableMediaPage,
)


class _OperationWorker(QThread):
    """Runs queued disk & partition operations off the GUI thread with live progress callbacks."""

    statusUpdated = pyqtSignal(str, bool)
    progressUpdated = pyqtSignal(str, float)
    finished = pyqtSignal(list, list)

    def __init__(self, partition_service: PartitionManagerService):
        super().__init__()
        self.partition_service = partition_service

    def run(self):
        queued_snapshot = list(self.partition_service.get_pending_operations())
        results = self.partition_service.apply_operations(
            status_callback=lambda msg, err: self.statusUpdated.emit(str(msg), bool(err)),
            progress_callback=lambda summary, prog: self.progressUpdated.emit(str(summary), float(prog)),
        )
        self.finished.emit(queued_snapshot, results)


class SidebarButton(QPushButton):
    """DiskMan left navigation button with cornflower-blue active pill and optional badge/dot."""

    def __init__(self, text, icon_name="default", icon_color="#55657a", selected=False,
                 show_dot=False, parent=None):
        super().__init__(text, parent)
        self.setCheckable(True)
        self.setChecked(selected)
        self.icon_color = icon_color
        self.icon_name = icon_name
        self.show_dot = show_dot
        self.badge_count = 0
        self.setFixedHeight(36)
        self.setCursor(Qt.PointingHandCursor)
        self.update_style()

    def set_badge_count(self, count: int):
        self.badge_count = max(0, int(count))
        self.update()

    def set_dot(self, visible: bool):
        self.show_dot = visible
        self.update()

    def update_style(self, theme_setting: str = None):
        if theme_setting is None:
            theme_setting = SettingsService().get("theme", "Light (Default)")
        t = get_theme_tokens(theme_setting)
        color = "#ffffff" if self.isChecked() else t["text_secondary"]
        icon = load_svg_icon(self.icon_name, color, 17)
        if not icon.isNull():
            self.setIcon(icon)
            self.setIconSize(QSize(17, 17))

        if self.isChecked():
            self.setStyleSheet(f"""
                QPushButton {{
                    border-radius: 5px;
                    text-align: left;
                    padding: 0 12px;
                    font-size: 13px;
                    background-color: {t['active_nav']};
                    color: #ffffff;
                    font-weight: 600;
                    border: none;
                }}
            """)
        else:
            self.setStyleSheet(f"""
                QPushButton {{
                    border-radius: 5px;
                    text-align: left;
                    padding: 0 12px;
                    font-size: 13px;
                    background-color: transparent;
                    color: {t['text_primary']};
                    border: none;
                }}
                QPushButton:hover {{
                    background-color: {t['nav_hover_bg']};
                }}
            """)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if self.show_dot and not self.isChecked():
            painter.setBrush(QBrush(QColor("#e53e3e")))
            painter.setPen(Qt.NoPen)
            painter.drawEllipse(self.width() - 16, (self.height() - 6) // 2, 6, 6)
        elif self.badge_count > 0:
            badge_w = 20 if self.badge_count < 10 else 24
            rect = QRect(self.width() - badge_w - 8, (self.height() - 18) // 2, badge_w, 18)
            painter.setBrush(QBrush(QColor("#ffffff" if self.isChecked() else "#2d7fea")))
            painter.setPen(Qt.NoPen)
            painter.drawRoundedRect(rect, 9, 9)
            painter.setPen(QPen(QColor("#2d7fea" if self.isChecked() else "#ffffff")))
            f = QFont("Arial", 8, QFont.Bold)
            painter.setFont(f)
            painter.drawText(rect, Qt.AlignCenter, str(self.badge_count))


class OperationButton(QPushButton):
    """DiskMan flat action item for the right contextual sidebar."""

    def __init__(self, text, icon_name="default_op", color="#2d7fea", parent=None):
        super().__init__(f"  {text}", parent)
        self.color = color
        self.icon_name = icon_name
        self.setFixedHeight(29)
        self.setCursor(Qt.PointingHandCursor)

        icon = load_svg_icon(self.icon_name, color, 16)
        if not icon.isNull():
            self.setIcon(icon)
            self.setIconSize(QSize(16, 16))

        self.apply_theme()

    def apply_theme(self, theme_setting: str = None):
        if theme_setting is None:
            theme_setting = SettingsService().get("theme", "Light (Default)")
        t = get_theme_tokens(theme_setting)
        self.setStyleSheet(f"""
            QPushButton {{
                border-radius: 5px;
                text-align: left;
                padding: 0 10px;
                font-size: 13px;
                background-color: transparent;
                color: {t['text_primary']};
                border: none;
            }}
            QPushButton:hover {{
                background-color: {t['hover_bg']};
            }}
            QPushButton:disabled {{
                color: {t['text_muted']};
            }}
        """)


class DiskPartition(QFrame):
    """Legacy-compatible partition widget (kept for tests/ui_demo.py)."""
    clicked = pyqtSignal(str, str)

    def __init__(self, label, total_size_gb, used_size_gb, color, part_type="Primary", system=False, parent=None):
        super().__init__(parent)
        self.label = label
        self.total_size_gb = total_size_gb
        self.used_size_gb = used_size_gb
        self.free_size_gb = total_size_gb - used_size_gb
        self.color = color
        self.part_type = part_type
        self.system = system
        self.selected = False
        self.setMinimumHeight(60)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)
        self.update_style()

    def update_style(self):
        border_style = f"2px solid {'#2d7fea' if self.selected else 'transparent'}"
        self.setStyleSheet(f"QFrame {{ background-color: {self.color}; border-radius: 4px; border: {border_style}; }}")

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = self.rect()
        used_width = int(rect.width() * (self.used_size_gb / self.total_size_gb)) if self.total_size_gb > 0 else 0
        painter.setBrush(QBrush(QColor(self.color).darker(120)))
        painter.setPen(Qt.NoPen)
        painter.drawRect(rect.x(), rect.y(), used_width, rect.height())
        font = QFont("Arial", 9)
        painter.setFont(font)
        brightness = sum(int(self.color[i:i+2], 16) for i in (1, 3, 5)) / 3
        text_color = "#ffffff" if brightness < 128 else "#000000"
        painter.setPen(QPen(QColor(text_color)))
        label_text = f"{self.label} ({self.part_type})" + (" (System)" if self.system else "")
        painter.drawText(QRect(rect.x() + 5, rect.y() + 5, rect.width() - 10, 20), Qt.AlignLeft | Qt.AlignTop, label_text)
        painter.drawText(QRect(rect.x() + 5, rect.y() + 25, rect.width() - 10, 20), Qt.AlignLeft | Qt.AlignTop, f"{self.total_size_gb:.2f} GB Total")

    def set_selected(self, selected: bool):
        self.selected = selected
        self.update_style()
        self.update()

    def mousePressEvent(self, event):
        self.clicked.emit(self.label, self.part_type)
        super().mousePressEvent(event)


class DiskInfoWidget(QWidget):
    """Legacy-compatible disk widget (kept for tests/ui_demo.py)."""
    partitionSelected = pyqtSignal(str, str, str)

    def __init__(self, disk_info: DiskInfo, parent=None):
        super().__init__(parent)
        self.disk_info = disk_info
        self.card = DiskManDiskCard(disk_info, 0)
        self.card.partitionSelected.connect(
            lambda dev, lbl, pt, _d: self.partitionSelected.emit(dev, lbl, pt)
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.card)


class PartitionManagerPage(QWidget):
    """DiskMan Partition Manager 3-pane workspace: My Disks + Properties + Right Contextual Sidebar."""

    diskSelected = pyqtSignal(str)
    partitionSelected = pyqtSignal(str, str, str)
    queueChanged = pyqtSignal(int)
    telemetryClicked = pyqtSignal()
    operationsCompleted = pyqtSignal()

    def __init__(self, safe_mode: bool = False, debug_mode: bool = False, parent=None):
        super().__init__(parent)
        self.safe_mode = safe_mode
        self.debug_mode = debug_mode
        self.disk_manager = DiskManager()
        self.operation_service = OperationService(safe_mode=self.safe_mode)
        self.partition_service = PartitionManagerService(self.disk_manager, self.operation_service)

        self.settings_service = SettingsService()
        self._disks = []
        self._disk_cards = {}
        self.selected_disk_device = None
        self.selected_partition_label = None
        self.selected_partition_type = None
        self.selected_partition_dict = None
        self._selection_mode = "disk"  # "disk" or "partition"
        self._view_mode = "card"       # "card" or "list"
        self._props_collapsed = False
        self.redo_operations = []
        self._tasks_listener = None
        self._op_worker = None
        self._active_target_disks = set()

        self._auto_refresh_timer = QTimer(self)
        self._auto_refresh_timer.timeout.connect(self._on_auto_refresh_tick)

        self.setup_ui()
        self._sync_settings(self.settings_service.all())
        QTimer.singleShot(60, self.load_disks)

    def setup_ui(self):
        self.setObjectName("pageSurface")
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        center = QWidget()
        center.setObjectName("pageSurface")
        center_layout = QVBoxLayout(center)
        center_layout.setContentsMargins(24, 16, 20, 12)
        center_layout.setSpacing(12)

        top_bar = QHBoxLayout()
        top_bar.setSpacing(6)
        title_lbl = QLabel("My Disks")
        title_lbl.setStyleSheet("font-size: 16px; font-weight: bold;")
        top_bar.addWidget(title_lbl)
        top_bar.addStretch()

        self.virtual_disk_btn = QPushButton("Virtual Disk  ▾")
        self.virtual_disk_btn.setFixedHeight(28)
        self.virtual_disk_btn.setCursor(Qt.PointingHandCursor)
        self.virtual_disk_btn.setToolTip("Create or attach a virtual disk image")
        self.virtual_disk_btn.setStyleSheet("""
            QPushButton {
                background: #eef4fc; color: #1d4ed8; border: 1px solid #bfdbfe;
                border-radius: 5px; font-size: 12px; font-weight: 600; padding: 0 11px;
            }
            QPushButton:hover { background: #dbeafe; }
        """)
        self.virtual_disk_btn.clicked.connect(self._open_virtual_disk_dialog)

        self.card_view_btn = self._icon_tool_btn("disk_map", "Graphical Card View", checkable=True, checked=True)
        self.list_view_btn = self._icon_tool_btn("tasks", "List / Table View", checkable=True, checked=False)
        self.refresh_btn = self._icon_tool_btn("refresh", "Refresh Disks")

        self.card_view_btn.clicked.connect(lambda: self._set_view_mode("card"))
        self.list_view_btn.clicked.connect(lambda: self._set_view_mode("list"))
        self.refresh_btn.clicked.connect(self.load_disks)

        top_bar.addWidget(self.virtual_disk_btn)
        top_bar.addSpacing(4)
        top_bar.addWidget(self.card_view_btn)
        top_bar.addWidget(self.list_view_btn)
        top_bar.addWidget(self.refresh_btn)
        center_layout.addLayout(top_bar)

        self.view_stack = QStackedWidget()

        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.NoFrame)
        self.scroll_area.setStyleSheet("background: transparent;")

        self.scroll_content = QWidget()
        self.scroll_content.setStyleSheet("background: transparent;")
        self.scroll_layout = QVBoxLayout(self.scroll_content)
        self.scroll_layout.setContentsMargins(0, 2, 4, 4)
        self.scroll_layout.setSpacing(12)
        self.scroll_layout.addStretch()
        self.scroll_area.setWidget(self.scroll_content)
        self.view_stack.addWidget(self.scroll_area)

        self.list_table = QTableWidget(0, 7)
        self.list_table.setHorizontalHeaderLabels(
            ["Disk", "Partition", "Label", "File System", "Capacity", "Used", "Type"]
        )
        self.list_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.list_table.verticalHeader().setVisible(False)
        self.list_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.list_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.list_table.itemSelectionChanged.connect(self._on_list_row_selected)
        self.view_stack.addWidget(self.list_table)

        center_layout.addWidget(self.view_stack, 1)

        legend_wrap = QHBoxLayout()
        legend_wrap.addStretch()
        legend_pill = QFrame()
        legend_pill.setObjectName("dialogCard")
        lp = QHBoxLayout(legend_pill)
        lp.setContentsMargins(12, 4, 12, 4)
        lp.setSpacing(14)
        for name, color in [
            ("Primary", "#6ba2f7"),
            ("Logical", "#45b39d"),
            ("Unallocated", "#cbd5e1"),
            ("Low Space", "#e06c6c"),
        ]:
            dot = QLabel()
            dot.setFixedSize(10, 10)
            dot.setStyleSheet(f"background: {color}; border-radius: 2px; border: none;")
            lbl = QLabel(name)
            lbl.setStyleSheet("font-size: 11px; color: #64748b; border: none;")
            lp.addWidget(dot)
            lp.addWidget(lbl)
        legend_wrap.addWidget(legend_pill)
        legend_wrap.addStretch()
        center_layout.addLayout(legend_wrap)

        # Collapsible DiskMan Properties Section
        props_divider = QFrame()
        props_divider.setFixedHeight(1)
        props_divider.setStyleSheet("background-color: #edf0f5;")
        center_layout.addWidget(props_divider)

        self.props_container = QWidget()
        props_v = QVBoxLayout(self.props_container)
        props_v.setContentsMargins(0, 6, 0, 4)
        props_v.setSpacing(8)

        props_hdr = QHBoxLayout()
        props_title = QLabel("Properties")
        props_title.setStyleSheet("font-size: 14px; font-weight: bold; color: #1e293b;")
        props_hdr.addWidget(props_title)
        props_hdr.addStretch()
        self.props_toggle_btn = QPushButton("▾")
        self.props_toggle_btn.setFixedSize(24, 24)
        self.props_toggle_btn.setCursor(Qt.PointingHandCursor)
        self.props_toggle_btn.setStyleSheet("QPushButton { border: none; background: transparent; color: #334155; font-size: 13px; }")
        self.props_toggle_btn.clicked.connect(self._toggle_properties)
        props_hdr.addWidget(self.props_toggle_btn)
        props_v.addLayout(props_hdr)

        self.props_body = QWidget()
        self.props_grid = QGridLayout(self.props_body)
        self.props_grid.setContentsMargins(0, 2, 0, 6)
        self.props_grid.setHorizontalSpacing(24)
        self.props_grid.setVerticalSpacing(6)
        props_v.addWidget(self.props_body)
        center_layout.addWidget(self.props_container)

        # Pending Execution Strip with live progress bar (appears when queued or executing)
        self.pending_bar = QFrame()
        self.pending_bar.setStyleSheet("""
            QFrame {
                background: #f0f7ff; border: 1px solid #bfdbfe; border-radius: 6px;
            }
        """)
        pb_outer = QVBoxLayout(self.pending_bar)
        pb_outer.setContentsMargins(12, 7, 12, 7)
        pb_outer.setSpacing(5)

        pb = QHBoxLayout()
        pb.setSpacing(8)
        self.pending_label = QLabel("0 pending operation(s)")
        self.pending_label.setStyleSheet("font-size: 12px; font-weight: 600; color: #1e40af; border: none;")
        pb.addWidget(self.pending_label, 1)

        self.pending_pct_label = QLabel("")
        self.pending_pct_label.setMinimumWidth(42)
        self.pending_pct_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.pending_pct_label.setStyleSheet("font-size: 12px; font-weight: bold; color: #2d7fea; border: none;")
        self.pending_pct_label.setVisible(False)
        pb.addWidget(self.pending_pct_label)

        self.quick_undo_btn = QPushButton("Undo")
        self.quick_redo_btn = QPushButton("Redo")
        self.cancel_exec_btn = QPushButton("Cancel")
        self.apply_btn = QPushButton("Execute Task")
        for b in (self.quick_undo_btn, self.quick_redo_btn, self.cancel_exec_btn):
            b.setFixedHeight(28)
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet("""
                QPushButton {
                    background: white; color: #475569; border: 1px solid #cbd5e1;
                    border-radius: 4px; font-size: 11px; font-weight: 600; padding: 0 10px;
                }
                QPushButton:hover { background: #f8fafc; }
                QPushButton:disabled { color: #cbd5e1; }
            """)
        self.cancel_exec_btn.setStyleSheet("""
            QPushButton {
                background: #fff1f2; color: #dc2626; border: 1px solid #fecdd3;
                border-radius: 4px; font-size: 11px; font-weight: 600; padding: 0 10px;
            }
            QPushButton:hover { background: #ffe4e6; }
        """)
        self.cancel_exec_btn.setVisible(False)
        self.apply_btn.setFixedHeight(28)
        self.apply_btn.setCursor(Qt.PointingHandCursor)
        self.apply_btn.setStyleSheet("""
            QPushButton {
                background: #2d7fea; color: white; border: none;
                border-radius: 4px; font-size: 12px; font-weight: bold; padding: 0 14px;
            }
            QPushButton:hover { background: #1d6fd8; }
            QPushButton:disabled { background: #93c5fd; }
        """)
        self.quick_undo_btn.clicked.connect(self.undo_last_operation)
        self.quick_redo_btn.clicked.connect(self.redo_last_operation)
        self.cancel_exec_btn.clicked.connect(self._cancel_running_operations)
        self.apply_btn.clicked.connect(self.confirm_and_apply_operations)
        pb.addWidget(self.quick_undo_btn)
        pb.addWidget(self.quick_redo_btn)
        pb.addWidget(self.cancel_exec_btn)
        pb.addWidget(self.apply_btn)
        pb_outer.addLayout(pb)

        self.pending_progress_bar = QProgressBar()
        self.pending_progress_bar.setRange(0, 100)
        self.pending_progress_bar.setValue(0)
        self.pending_progress_bar.setFixedHeight(7)
        self.pending_progress_bar.setTextVisible(False)
        self.pending_progress_bar.setVisible(False)
        self.pending_progress_bar.setStyleSheet("""
            QProgressBar { background: #dbeafe; border-radius: 3px; border: none; }
            QProgressBar::chunk { background: #2d7fea; border-radius: 3px; }
        """)
        pb_outer.addWidget(self.pending_progress_bar)

        self.pending_bar.setVisible(False)
        center_layout.addWidget(self.pending_bar)

        # Compact status bar
        self.status_bar = QStatusBar()
        self.status_bar.setSizeGripEnabled(False)
        self.status_bar.setStyleSheet("""
            QStatusBar {
                background-color: #ffffff;
                color: #64748b;
                border-top: 1px solid #f1f5f9;
                font-size: 11px;
                padding: 2px 4px;
            }
        """)
        center_layout.addWidget(self.status_bar)

        root.addWidget(center, 1)

        # ── Right Contextual Action Sidebar (Contextual Actions) ───────────
        self.operations_sidebar = self.create_operations_sidebar()
        root.addWidget(self.operations_sidebar)

        mode_suffix = " (SAFE MODE)" if self.safe_mode else ""
        self.update_status(f"Ready{mode_suffix}")

    def _icon_tool_btn(self, icon_name: str, tooltip: str, checkable: bool = False, checked: bool = False):
        btn = QPushButton()
        btn.setFixedSize(28, 28)
        btn.setToolTip(tooltip)
        btn.setCheckable(checkable)
        btn.setChecked(checked)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setIcon(load_svg_icon(icon_name, "#2d7fea" if checked else "#64748b", 15))
        btn.setIconSize(QSize(15, 15))
        btn.setStyleSheet("""
            QPushButton {
                background: transparent; border: 1px solid transparent; border-radius: 4px;
            }
            QPushButton:checked {
                background: #eff6ff; border: 1px solid #bfdbfe;
            }
            QPushButton:hover:!checked {
                background: #f1f5f9;
            }
        """)
        return btn

    def _set_view_mode(self, mode: str):
        self._view_mode = mode
        self.card_view_btn.setChecked(mode == "card")
        self.list_view_btn.setChecked(mode == "list")
        self.card_view_btn.setIcon(load_svg_icon("disk_map", "#2d7fea" if mode == "card" else "#64748b", 15))
        self.list_view_btn.setIcon(load_svg_icon("tasks", "#2d7fea" if mode == "list" else "#64748b", 15))
        self.view_stack.setCurrentIndex(0 if mode == "card" else 1)

    def _toggle_properties(self):
        self._props_collapsed = not self._props_collapsed
        self.props_body.setVisible(not self._props_collapsed)
        self.props_toggle_btn.setText("▸" if self._props_collapsed else "▾")

    def create_operations_sidebar(self):
        """Create DiskMan right contextual actions panel."""
        sidebar = QFrame()
        sidebar.setObjectName("rightOpsSidebar")
        sidebar.setFixedWidth(225)

        sl = QVBoxLayout(sidebar)
        sl.setContentsMargins(14, 16, 14, 14)
        sl.setSpacing(6)

        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        self.sidebar_target_icon = QLabel()
        self.sidebar_target_icon.setFixedSize(22, 22)
        self.sidebar_target_icon.setPixmap(load_svg_icon("disk_drive", "#334155", 18).pixmap(18, 18))
        hdr.addWidget(self.sidebar_target_icon)

        self.partition_label_sidebar = QLabel("Disk 0")
        self.partition_label_sidebar.setStyleSheet("font-size: 13px; font-weight: bold; border: none;")
        hdr.addWidget(self.partition_label_sidebar, 1)
        sl.addLayout(hdr)

        chips_row = QHBoxLayout()
        chips_row.setSpacing(8)
        self.health_chip = DiskManTelemetryChip("info", "Health: N/A", "#64748b", 0.0)
        self.temp_chip = DiskManTelemetryChip("thermometer", "Temp: N/A", "#64748b", 0.0)
        self.health_chip.clicked.connect(self.telemetryClicked.emit)
        self.temp_chip.clicked.connect(self.telemetryClicked.emit)
        chips_row.addWidget(self.health_chip, 1)
        chips_row.addWidget(self.temp_chip, 1)
        sl.addLayout(chips_row)

        self.back_to_disk_btn = QPushButton("← Back to Disk Actions")
        self.back_to_disk_btn.setCursor(Qt.PointingHandCursor)
        self.back_to_disk_btn.setVisible(False)
        self.back_to_disk_btn.setStyleSheet("""
            QPushButton {
                text-align: left; border: none; background: transparent;
                color: #2d7fea; font-size: 11px; font-weight: 600; padding: 2px 0;
            }
            QPushButton:hover { text-decoration: underline; }
        """)
        self.back_to_disk_btn.clicked.connect(self._switch_to_disk_selection)
        sl.addWidget(self.back_to_disk_btn)

        # Scrollable flat list of actions
        ops_scroll = QScrollArea()
        ops_scroll.setWidgetResizable(True)
        ops_scroll.setFrameShape(QFrame.NoFrame)
        ops_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        ops_scroll.setStyleSheet("""
            QScrollArea { background: transparent; border: none; }
            QScrollBar:vertical {
                width: 5px; background: transparent; border: none; margin: 2px 0;
            }
            QScrollBar::handle:vertical {
                background: #dbe2eb; border-radius: 2px; min-height: 24px;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
        """)

        ops_container = QWidget()
        ops_container.setStyleSheet("background: transparent; border: none;")
        ops_vbox = QVBoxLayout(ops_container)
        ops_vbox.setContentsMargins(0, 2, 0, 0)
        ops_vbox.setSpacing(1)

        self.op_buttons = {}
        self._disk_op_names = [
            ("Clone Disk", "clone_disk", "#2d7fea", "Clone"),
            ("Delete All", "delete_partition", "#3b82f6", "Delete All"),
            ("Wipe Disk", "wipe_disk", "#3b82f6", "Wipe Disk"),
            ("Surface Test", "bad_sectors", "#3b82f6", "Surface Test"),
            ("Initialize Disk", "convert_gpt↔mbr", "#3b82f6", "Convert / Initialize"),
            ("Rebuild MBR", "boot_manager", "#3b82f6", "Rebuild MBR"),
            ("Recover Partition", "recovery", "#3b82f6", "Partition Recovery"),
            ("Properties", "properties", "#3b82f6", "Details"),
        ]
        self._part_op_names = [
            ("Create Partition", "create_partition", "#2d7fea", "Create"),
            ("Clone/Migrate OS", "os_migration", "#2d7fea", "Clone/Migrate OS"),
            ("Resize / Move", "resize_partition", "#2d7fea", "Resize/Move"),
            ("Clone Partition", "copy_partition", "#2d7fea", "Clone"),
            ("Delete Partition", "delete_partition", "#2d7fea", "Delete"),
            ("Merge", "merge_partitions", "#2d7fea", "Merge"),
            ("Extend/Shrink", "resize_partition", "#2d7fea", "Extend/Shrink"),
            ("Format Partition", "format_partition", "#2d7fea", "Format"),
            ("Change Label", "drive_letter", "#2d7fea", "Change Label"),
            ("Change Drive Letter", "drive_letter", "#2d7fea", "Change Drive Letter"),
            ("Surface Test", "bad_sectors", "#2d7fea", "Surface Test"),
            ("Primary to Logical", "primary_logical", "#2d7fea", "Primary to Logical"),
            ("Change Cluster Size", "cluster_size", "#2d7fea", "Change Cluster Size"),
            ("Check File System", "check_fs", "#2d7fea", "Check File System"),
            ("Defragment", "defragment", "#2d7fea", "Defragment"),
            ("Set Active", "set_active", "#2d7fea", "Set Active"),
            ("Hide Partition", "hide_partition", "#2d7fea", "Hide Partition"),
            ("Set Read-Only", "info", "#2d7fea", "Set Read-Only"),
            ("Explore", "explore", "#2d7fea", "Explore"),
            ("Wipe Partition", "wipe_disk", "#2d7fea", "Wipe Partition"),
            ("Properties", "properties", "#2d7fea", "Details"),
        ]

        seen = set()
        for op_key, icon_name, color, display_text in self._disk_op_names + self._part_op_names:
            if op_key in seen:
                continue
            seen.add(op_key)
            btn = OperationButton(display_text, icon_name=icon_name, color=color)
            if op_key == "Properties":
                btn.clicked.connect(self.show_selected_properties_dialog)
            elif op_key == "Explore":
                btn.clicked.connect(self._explore_selected_partition)
            else:
                btn.clicked.connect(lambda _, op=op_key: self.add_pending_operation(op))
            ops_vbox.addWidget(btn)
            self.op_buttons[op_key] = btn

        ops_vbox.addStretch()
        ops_scroll.setWidget(ops_container)
        sl.addWidget(ops_scroll, 1)

        # Real-time operation progress panel inside right contextual sidebar
        self.sidebar_progress_card = QFrame()
        self.sidebar_progress_card.setStyleSheet("""
            QFrame {
                background: #eff6ff; border: 1px solid #bfdbfe; border-radius: 6px;
            }
        """)
        sp_l = QVBoxLayout(self.sidebar_progress_card)
        sp_l.setContentsMargins(10, 8, 10, 8)
        sp_l.setSpacing(5)

        sp_hdr = QHBoxLayout()
        self.sidebar_prog_title = QLabel("Executing...")
        self.sidebar_prog_title.setStyleSheet("font-size: 11px; font-weight: bold; color: #1e40af; border: none; background: transparent;")
        self.sidebar_prog_pct = QLabel("0%")
        self.sidebar_prog_pct.setMinimumWidth(42)
        self.sidebar_prog_pct.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.sidebar_prog_pct.setStyleSheet("font-size: 11px; font-weight: bold; color: #2d7fea; border: none; background: transparent;")
        sp_hdr.addWidget(self.sidebar_prog_title, 1)
        sp_hdr.addWidget(self.sidebar_prog_pct)
        sp_l.addLayout(sp_hdr)

        self.sidebar_prog_bar = QProgressBar()
        self.sidebar_prog_bar.setRange(0, 100)
        self.sidebar_prog_bar.setValue(0)
        self.sidebar_prog_bar.setFixedHeight(8)
        self.sidebar_prog_bar.setTextVisible(False)
        self.sidebar_prog_bar.setStyleSheet("""
            QProgressBar { background: #dbeafe; border-radius: 4px; border: none; }
            QProgressBar::chunk { background: #2d7fea; border-radius: 4px; }
        """)
        sp_l.addWidget(self.sidebar_prog_bar)

        self.sidebar_prog_step = QLabel("Preparing...")
        self.sidebar_prog_step.setWordWrap(True)
        self.sidebar_prog_step.setStyleSheet("font-size: 10px; color: #475569; border: none; background: transparent;")
        sp_l.addWidget(self.sidebar_prog_step)

        self.sidebar_progress_card.setVisible(False)
        sl.addWidget(self.sidebar_progress_card)

        # Quick Execute button at bottom of right panel
        self.quick_apply_btn = QPushButton("Execute 0 Task(s)")
        self.quick_apply_btn.setFixedHeight(34)
        self.quick_apply_btn.setCursor(Qt.PointingHandCursor)
        self.quick_apply_btn.setVisible(False)
        self.quick_apply_btn.setStyleSheet("""
            QPushButton {
                background: #2d7fea; color: white; border: none;
                border-radius: 5px; font-size: 12px; font-weight: bold;
            }
            QPushButton:hover { background: #1d6fd8; }
        """)
        self.quick_apply_btn.clicked.connect(self.confirm_and_apply_operations)
        sl.addWidget(self.quick_apply_btn)

        return sidebar

    def _filtered_partitions(self, disk) -> list:
        show_sys = bool(self.settings_service.get("show_system_partitions", True))
        show_unalloc = bool(self.settings_service.get("show_unallocated_space", True))
        result = []
        for p in (disk.partitions or []):
            ptype = p.get("type", "")
            if not show_unalloc and ptype == "Unallocated":
                continue
            if not show_sys and bool(p.get("system")):
                continue
            result.append(p)
        return result

    def _sync_settings(self, settings: dict):
        self.settings_service._settings = dict(settings)
        interval_ms = max(1000, int(settings.get("performance_poll_interval_ms", 2000) or 2000))
        auto_refresh = bool(settings.get("auto_refresh_disk_info", True))
        if auto_refresh:
            self._auto_refresh_timer.start(max(4000, interval_ms * 3))
        else:
            self._auto_refresh_timer.stop()

    def _on_auto_refresh_tick(self):
        if self._op_worker is not None and self._op_worker.isRunning():
            return
        if self.partition_service.get_pending_operations_count() > 0:
            return
        if self.isVisible():
            self.load_disks()

    def apply_theme(self, theme_setting: str):
        self.health_chip.apply_theme(theme_setting)
        self.temp_chip.apply_theme(theme_setting)
        for btn in self.op_buttons.values():
            btn.apply_theme(theme_setting)
        for card in self._disk_cards.values():
            card.apply_theme(theme_setting)
        if self.selected_disk_device:
            _, d = self._find_disk(self.selected_disk_device)
            if d:
                self._update_telemetry_chips(d)

    def load_disks(self):
        """Load and display all physical & virtual disks in DiskMan card & table views."""
        self.update_status("Loading disk information...")
        self.refresh_btn.setEnabled(False)

        while self.scroll_layout.count() > 0:
            item = self.scroll_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.scroll_layout.addStretch()
        self._disk_cards.clear()

        try:
            prev_disk = self.selected_disk_device
            disks = self.partition_service.load_disks()
            self._disks = disks
            if not disks:
                self.update_status("No disks found.")
                return

            for idx, disk in enumerate(disks):
                vis_parts = self._filtered_partitions(disk)
                card = DiskManDiskCard(disk, idx, partitions=vis_parts)
                card.diskSelected.connect(self.on_disk_selected)
                card.partitionSelected.connect(self.on_partition_selected_with_meta)
                card.detachRequested.connect(self._detach_virtual_disk)
                self.scroll_layout.insertWidget(self.scroll_layout.count() - 1, card)
                self._disk_cards[disk.device] = card

            self._populate_list_table(disks)

            target_dev = prev_disk if any(d.device == prev_disk for d in disks) else disks[0].device
            self.on_disk_selected(target_dev)
            self.update_status(f"Loaded {len(disks)} disk(s).")
        except Exception as e:
            logger.exception("Error loading disks")
            self.update_status(f"Error loading disks: {str(e)}", error=True)
        finally:
            self.refresh_btn.setEnabled(True)
            self.update_apply_button_state()

    def _populate_list_table(self, disks):
        rows = []
        for idx, d in enumerate(disks):
            for p in self._filtered_partitions(d):
                rows.append((idx, d, p))
        self.list_table.setRowCount(len(rows))
        for r, (idx, d, p) in enumerate(rows):
            vals = [
                f"Disk {idx}",
                p.get("device", ""),
                p.get("label", ""),
                p.get("file_system", "N/A"),
                format_capacity(p.get("total", 0)),
                format_capacity(p.get("used", 0)),
                p.get("type", "Primary"),
            ]
            for c, val in enumerate(vals):
                item = QTableWidgetItem(str(val))
                item.setData(Qt.UserRole, (d.device, p.get("device", ""), p.get("type", "Primary"), p))
                self.list_table.setItem(r, c, item)

    def _on_list_row_selected(self):
        row = self.list_table.currentRow()
        if row < 0:
            return
        item = self.list_table.item(row, 0)
        if not item:
            return
        dev, part_lbl, part_type, part_dict = item.data(Qt.UserRole)
        self.on_partition_selected_with_meta(dev, part_lbl, part_type, part_dict)

    def _find_disk(self, disk_device: str):
        for idx, d in enumerate(self._disks):
            if d.device == disk_device:
                return idx, d
        return 0, None

    def _switch_to_disk_selection(self):
        if self.selected_disk_device:
            self.on_disk_selected(self.selected_disk_device)

    def _update_telemetry_chips(self, disk):
        if not disk:
            return
        health = getattr(disk, "health_status", "Unavailable")
        temp = getattr(disk, "temperature_c", None)
        temp_warnings = bool(self.settings_service.get("temp_warnings", True))
        temp_thresh = int(self.settings_service.get("temp_threshold_c", 55) or 55)

        if health == "Good":
            self.health_chip.set_state("check_fs", "Good", "#16a34a")
        elif health == "Unavailable":
            self.health_chip.set_state("info", "Health: N/A", "#64748b")
        else:
            self.health_chip.set_state("warning", health, "#f59e0b")

        if temp is None:
            self.temp_chip.set_state("thermometer", "Temp: N/A", "#64748b")
        elif temp_warnings and temp >= temp_thresh:
            self.temp_chip.set_state("warning", f"{temp}°C (High)", "#dc2626")
        else:
            self.temp_chip.set_state("thermometer", f"{temp}°C", "#2d7fea")

    def _open_virtual_disk_dialog(self):
        vals = VirtualDiskDialog(self).get_values()
        if vals:
            self.disk_manager.attach_virtual_disk(vals["name"], vals["size_gb"], vals["pt_table"])
            self.load_disks()
            self.operationsCompleted.emit()
            self.update_status(f"Attached virtual disk '{vals['name']}' ({vals['size_gb']:.0f} GB, {vals['pt_table']}).")

    def _detach_virtual_disk(self, disk_device: str):
        confirm = ConfirmOperationDialog(
            "Detach Virtual Disk",
            f"Detach virtual disk {disk_device}?",
            "This removes the virtual disk from DiskMan and cleans up its workspace image file.",
            warning=True,
            parent=self,
        )
        if confirm.exec_() != QDialog.Accepted:
            return
        ok, msg = self.disk_manager.detach_virtual_disk(disk_device, delete_image=True)
        if ok:
            self.load_disks()
            self.operationsCompleted.emit()
            self.update_status(msg or f"Detached virtual disk {disk_device}.")
        else:
            self.update_status(msg or f"Failed to detach {disk_device}.", error=True)

    def _explore_selected_partition(self):
        if self.selected_partition_dict:
            ExplorePartitionDialog(self.selected_partition_dict, self).exec_()

    def on_disk_selected(self, disk_device: str):
        """Select a physical disk and show disk-level actions & properties."""
        idx, disk = self._find_disk(disk_device)
        if not disk:
            return
        self._selection_mode = "disk"
        self.selected_disk_device = disk_device
        self.selected_partition_label = disk_device
        self.selected_partition_type = "Disk"
        self.selected_partition_dict = None

        for dev, card in self._disk_cards.items():
            card.set_selection(dev == disk_device, None)

        self.partition_label_sidebar.setText(f"Disk {idx}")
        self.sidebar_target_icon.setPixmap(load_svg_icon("disk_drive", "#334155", 18).pixmap(18, 18))
        self._update_telemetry_chips(disk)
        self.back_to_disk_btn.setVisible(False)

        disk_ops = {op for op, _, _, _ in self._disk_op_names}
        for op_name, btn in self.op_buttons.items():
            btn.setVisible(op_name in disk_ops)
            btn.setEnabled(True)

        self._render_properties([
            ("Disk", f"Disk {idx}", "Disk Type", getattr(disk, "layout_type", "Basic")),
            ("Size", f"{disk.size_gb:.2f} GB", "Disk Table", getattr(disk, "partition_table", "GPT")),
            ("Model", disk.model or disk.name, "Serial Number", disk.serial_number),
        ])
        self.diskSelected.emit(disk_device)
        self.update_status(f"Selected Disk {idx} ({disk.model})")

    def on_partition_selected(self, disk_device: str, partition_label: str, partition_type: str):
        part_dict = self.partition_service.get_partition_by_label(disk_device, partition_label) or {}
        self.on_partition_selected_with_meta(disk_device, partition_label, partition_type, part_dict)

    def on_partition_selected_with_meta(self, disk_device: str, partition_label: str,
                                        partition_type: str, part_dict: dict):
        """Select a partition (or unallocated block) and update actions & properties."""
        self._selection_mode = "partition"
        self.selected_disk_device = disk_device
        self.selected_partition_label = partition_label
        self.selected_partition_type = partition_type
        self.selected_partition_dict = part_dict

        for dev, card in self._disk_cards.items():
            card.set_selection(dev == disk_device, partition_label if dev == disk_device else None)

        _, disk = self._find_disk(disk_device)
        self._update_telemetry_chips(disk)

        fs = part_dict.get("file_system", "")
        if partition_type == "Unallocated":
            sidebar_title = "Unallocated"
        elif ":" in partition_label and not partition_label.startswith("*:"):
            sidebar_title = f"Drive ({partition_label})"
        else:
            sidebar_title = f"{partition_label} ({fs})" if fs and fs != "N/A" else partition_label
        self.partition_label_sidebar.setText(sidebar_title)
        self.sidebar_target_icon.setPixmap(load_svg_icon("disk_drive", "#334155", 18).pixmap(18, 18))
        self.back_to_disk_btn.setVisible(True)

        self.update_operation_buttons_state()

        total_b = float(part_dict.get("total", 0) or 0)
        used_b = float(part_dict.get("used", 0) or 0)
        free_b = float(part_dict.get("free", total_b - used_b) or 0)
        pct = (used_b / total_b * 100.0) if total_b > 0 else 0.0
        status = "Low Free Space" if (partition_type != "Unallocated" and pct >= 85 and total_b >= 2 * 1024**3 and not partition_label.startswith("*:")) else "Healthy"
        self._render_properties([
            ("Partition", partition_label, "File System", fs or "N/A"),
            ("Label", part_dict.get("label", "N/A"), "Type", f"{partition_type}" + (" (System)" if part_dict.get("system") else "")),
            ("Capacity", format_capacity(total_b), "Used / Free", f"{format_capacity(used_b)} / {format_capacity(free_b)} ({status})"),
        ])

        self.partitionSelected.emit(disk_device, partition_label, partition_type)
        self.update_status(f"Selected {sidebar_title} on {disk_device}")

    def _render_properties(self, rows):
        while self.props_grid.count():
            item = self.props_grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        for r_idx, (k1, v1, k2, v2) in enumerate(rows):
            for col_offset, (k, v) in enumerate([(k1, v1), (k2, v2)]):
                kl = QLabel(k)
                kl.setStyleSheet("font-size: 12px; color: #64748b;")
                kl.setFixedWidth(96)
                vl = QLabel(str(v))
                vl.setStyleSheet("font-size: 12px; font-weight: 500;")
                self.props_grid.addWidget(kl, r_idx, col_offset * 2)
                self.props_grid.addWidget(vl, r_idx, col_offset * 2 + 1)
        self.props_grid.setColumnStretch(1, 1)
        self.props_grid.setColumnStretch(3, 1)

    def show_selected_properties_dialog(self):
        store = DiskStateStore.get_instance()
        if self._selection_mode == "partition" and self.selected_partition_dict is not None:
            _, disk = self._find_disk(self.selected_disk_device or "")
            p = self.selected_partition_dict
            total_b = float(p.get("total", 0) or 0)
            used_b = float(p.get("used", 0) or 0)
            free_b = float(p.get("free", total_b - used_b) or 0)
            fs = p.get("file_system", "Unformatted") or "Unformatted"
            offset_b = store.get_partition_offset_bytes(self.selected_disk_device, self.selected_partition_label)
            props = [
                ("Disk Device", self.selected_disk_device),
                ("Partition", self.selected_partition_label),
                ("Label", p.get("label", "N/A")),
                ("File System", fs),
                ("Type", p.get("type", "Primary")),
                ("Mount Point", p.get("mount_point", "Unmounted") or "Unmounted"),
                ("Total Capacity", format_capacity(total_b)),
                ("Used Space", format_capacity(used_b)),
                ("Free Space", format_capacity(free_b)),
            ]
            PropertiesDialog(
                f"Details - {self.selected_partition_label} ({fs})",
                props,
                self,
                target_info=p,
                disk_info=disk,
                offset_bytes=offset_b,
            ).exec_()
        else:
            idx, disk = self._find_disk(self.selected_disk_device or "")
            if disk:
                used_b = sum(float(p.get("used", 0) or 0) for p in (disk.partitions or []))
                total_b = float(disk.size_bytes or 0)
                props = [
                    ("Disk", f"Disk {idx}"),
                    ("Device ID", disk.device),
                    ("Model", disk.model or disk.name),
                    ("Capacity", f"{disk.size_gb:.2f} GB"),
                    ("Disk Type", getattr(disk, "layout_type", "Basic")),
                    ("Partition Table", getattr(disk, "partition_table", "GPT")),
                    ("Interface", disk.interface_type),
                    ("Serial Number", disk.serial_number),
                    ("Status", disk.status),
                ]
                PropertiesDialog(
                    f"Details - Disk {idx} ({disk.size_gb:.2f} GB)",
                    props,
                    self,
                    target_info={
                        "device": f"Disk {idx}",
                        "file_system": getattr(disk, "partition_table", "GPT"),
                        "total": total_b,
                        "used": used_b,
                        "free": max(0.0, total_b - used_b),
                    },
                    disk_info=disk,
                    offset_bytes=0,
                ).exec_()

    def update_operation_buttons_state(self):
        """Show and enable/disable partition actions based on selection."""
        is_unalloc = self.selected_partition_type == "Unallocated"
        is_sys = bool((self.selected_partition_dict or {}).get("system"))
        part_ops = {op for op, _, _, _ in self._part_op_names}
        availability = self.partition_service.determine_operation_availability(
            self.selected_disk_device,
            self.selected_partition_label,
            self.selected_partition_type
        )
        availability["Properties"] = True

        for op_name, btn in self.op_buttons.items():
            if is_unalloc:
                btn.setVisible(op_name in {"Create Partition", "Resize / Move", "Recover Partition", "Properties"})
            elif op_name == "Clone/Migrate OS":
                btn.setVisible(is_sys)
            elif op_name == "Clone Partition":
                btn.setVisible(not is_sys)
            else:
                btn.setVisible(op_name in part_ops and op_name != "Create Partition")
            if op_name in availability:
                btn.setEnabled(availability[op_name])
            elif op_name == "Properties":
                btn.setEnabled(True)

    def add_pending_operation(self, operation_name: str):
        if self.selected_disk_device and self.selected_partition_label:
            params = self._collect_operation_params(operation_name)
            if params is None:
                self.update_status(f"Operation '{operation_name}' cancelled by user.")
                return
            target_disk = str(params.get("source_disk_id") or self.selected_disk_device)
            target_part = target_disk if operation_name in {"Clone Disk", "Clone/Migrate OS"} else self.selected_partition_label
            target_type = "Disk" if operation_name in {"Clone Disk", "Clone/Migrate OS"} else (self.selected_partition_type or "Unknown")
            self.partition_service.add_pending_operation(
                operation_name,
                target_disk,
                target_part,
                target_type,
                params
            )
            self.redo_operations.clear()
            self.update_status(f"Operation '{operation_name}' queued.")
            self.update_apply_button_state()
            self._notify_tasks_queue_changed()
        else:
            CustomMessageBox("No Selection", "Please select a disk or partition first.", self).exec_()

    def _collect_operation_params(self, operation_name: str):
        idx, disk = self._find_disk(self.selected_disk_device or "")
        if operation_name == "Create Partition":
            total_b = (self.selected_partition_dict or {}).get("total", 20 * 1024 ** 3)
            max_gb = max(1, int(total_b / (1024 ** 3)))
            return CreatePartitionDialog(max_gb=max_gb, parent=self).get_values()
        if operation_name == "Resize / Move":
            return ResizeDialog(
                self,
                disk_info=disk,
                disk_index=idx,
                partition_dict=self.selected_partition_dict,
            ).get_values()
        if operation_name == "Extend/Shrink":
            return AdjustLayoutDialog(
                disk_info=disk,
                disk_index=idx,
                partition_dict=self.selected_partition_dict,
                parent=self,
            ).get_values()
        if operation_name == "Merge":
            candidates = [p.get("device") for p in (disk.partitions if disk else []) if p.get("device")]
            return MergeDialog(
                self.selected_partition_label,
                candidates,
                self,
                disk_info=disk,
                disk_index=idx,
            ).get_values()
        if operation_name == "Change Cluster Size":
            fs = (self.selected_partition_dict or {}).get("file_system", "NTFS")
            return ChangeClusterSizeDialog(self.selected_partition_label, fs, self).get_values()
        if operation_name == "Format Partition":
            return FormatDialog(self, target_label=self.selected_partition_label).get_values()
        if operation_name == "Clone Partition":
            devices = [d.device for d in self._disks or self.disk_manager.get_physical_disks()]
            targets = [dev for dev in devices if dev != self.selected_disk_device]
            if not targets:
                CustomMessageBox("No Target Disk", "No alternate target disk available for cloning.", self).exec_()
                return None
            return CloneDialog(targets, self, source_disk_info=disk).get_values()
        if operation_name == "Change Label":
            return LabelDialog(self).get_values()
        if operation_name == "Check File System":
            return CheckFileSystemDialog(self).get_values()
        if operation_name == "Defragment":
            return DefragmentDialog(self).get_values()
        if operation_name == "Set Active":
            return SetActiveDialog(self).get_values()
        if operation_name == "Hide Partition":
            return HidePartitionDialog(self).get_values()
        if operation_name == "Set Read-Only":
            return SetReadOnlyDialog(self).get_values()
        if operation_name == "Wipe Partition":
            return WipePartitionDialog(self).get_values()
        if operation_name == "Recover Partition":
            return RecoverPartitionDialog(self).get_values()
        if operation_name in {"Clone Disk", "Clone/Migrate OS"}:
            devices = [d.device for d in self._disks or self.disk_manager.get_physical_disks()]
            return CloneDiskDialog(devices, self).get_values()
        if operation_name == "Initialize Disk":
            return InitializeDiskDialog(self).get_values()
        if operation_name == "Rebuild MBR":
            return RebuildMBRDialog(self).get_values()
        if operation_name == "Surface Test":
            part_bytes = float((self.selected_partition_dict or {}).get("total", 0) or 0)
            target_bytes = part_bytes or (float(disk.size_bytes) if disk else 0)
            return SurfaceTestDialog(
                self,
                target_name=self.selected_partition_label,
                total_bytes=target_bytes,
                disk_id=self.selected_disk_device,
            ).get_values()
        if operation_name in {"Wipe Disk", "Delete All"}:
            return WipeDiskDialog(self).get_values()
        if operation_name == "Change Drive Letter":
            return ChangeDriveLetterDialog(self).get_values()
        if operation_name == "Delete Partition":
            return DeletePartitionDialog(self.selected_partition_label, self).get_values()
        return {}

    def update_apply_button_state(self):
        running = bool(self._op_worker is not None and self._op_worker.isRunning())
        count = self.partition_service.get_pending_operations_count()
        self.pending_bar.setVisible(count > 0 or running)
        if not running:
            self.pending_label.setText(f"{count} pending operation(s) ready to execute")
            self.pending_pct_label.setVisible(False)
            self.pending_progress_bar.setVisible(False)
            self.cancel_exec_btn.setVisible(False)
            self.sidebar_progress_card.setVisible(False)
        self.apply_btn.setEnabled(count > 0 and not running)
        self.apply_btn.setText(f"Execute {count} Task(s)" if count > 0 else "Execute Task")
        self.quick_apply_btn.setVisible(count > 0 and not running)
        self.quick_apply_btn.setText(f"Execute {count} Task(s)")
        self.quick_undo_btn.setEnabled(count > 0 and not running)
        self.quick_redo_btn.setEnabled(bool(self.redo_operations) and not running)
        self.queueChanged.emit(count)

    def set_tasks_listener(self, listener):
        self._tasks_listener = listener
        self._notify_tasks_queue_changed()

    def add_disk_operation(self, operation_name: str, disk_device: str, params=None):
        self.partition_service.add_pending_operation(
            operation_name,
            disk_device,
            disk_device,
            "Disk",
            params or {},
        )
        self.redo_operations.clear()
        self.update_status(f"Operation '{operation_name}' added to queue.")
        self.update_apply_button_state()
        self._notify_tasks_queue_changed()

    def undo_last_operation(self):
        pending = self.partition_service.get_pending_operations()
        if not pending:
            self.update_status("No queued operation to undo.", error=True)
            return
        op = pending[-1]
        self.partition_service.remove_pending_operation(op)
        self.redo_operations.append(op)
        self.update_status(f"Removed queued operation: {op.action}.")
        self.update_apply_button_state()
        self._notify_tasks_queue_changed()

    def redo_last_operation(self):
        if not self.redo_operations:
            self.update_status("No operation to redo.", error=True)
            return
        op = self.redo_operations.pop()
        self.partition_service.pending_operations.append(op)
        self.update_status(f"Restored queued operation: {op.action}.")
        self.update_apply_button_state()
        self._notify_tasks_queue_changed()

    def remove_queued_operation(self, op):
        self.partition_service.remove_pending_operation(op)
        self.update_apply_button_state()
        self._notify_tasks_queue_changed()

    def clear_queued_operations(self):
        self.partition_service.clear_pending_operations()
        self.redo_operations.clear()
        self.update_apply_button_state()
        self._notify_tasks_queue_changed()

    def confirm_and_apply_operations(self):
        queued = self.partition_service.get_pending_operations()
        if not queued:
            CustomMessageBox("No Operations", "There are no pending operations to apply.", self).exec_()
            return
        store = DiskStateStore.get_instance()
        def _op_touches_protected_or_physical(op) -> bool:
            p = op.params or {}
            clone_actions = {"Clone Disk", "Clone/Migrate", "Clone/Migrate OS", "Clone Partition"}
            checks = []
            if op.action not in clone_actions:
                checks.append((op.disk_id, op.partition_id))
            dst_disk = str(p.get("target_disk_id") or "")
            dst_part = str(p.get("target_partition_id") or "")
            if dst_disk or dst_part:
                checks.append((dst_disk, dst_part))
            for d_id, p_id in checks:
                if not d_id and not p_id:
                    continue
                if store.is_protected_target(d_id, p_id)[0]:
                    return True
                d_meta = store.get_disk(d_id)
                if d_meta and d_meta.get("is_physical"):
                    return True
            return False

        has_protected_or_physical = any(_op_touches_protected_or_physical(op) for op in queued)
        require_confirm = bool(self.settings_service.get("require_destructive_confirmation", True))
        if not require_confirm and not has_protected_or_physical:
            self.apply_operations()
            return

        summary = "The following operations will be executed:\n\n" + self.partition_service.get_operation_summary()
        if has_protected_or_physical:
            summary += "\n\n⚠ Warning: One or more operations target a physical or host disk."
        summary += "\n\nDo you want to continue?"
        confirm_dialog = ConfirmOperationDialog(
            "Execute Pending Operations",
            "Do you want to apply the queued operations?",
            summary,
            warning=True,
            parent=self,
        )
        if confirm_dialog.exec_() == QDialog.Accepted:
            if has_protected_or_physical:
                for op in queued:
                    op.params = dict(op.params or {})
                    op.params["confirm_physical"] = True
            self.apply_operations()
        else:
            self.update_status("Operations cancelled by user.")

    def apply_operations(self):
        if self._op_worker is not None and self._op_worker.isRunning():
            return
        queued_operations = list(self.partition_service.get_pending_operations())
        if not queued_operations:
            return

        self._active_target_disks = {op.disk_id for op in queued_operations if op.disk_id}
        first_action = queued_operations[0].action

        # Reveal live progress bars in bottom pending bar, right sidebar, and target disk card(s)
        self.pending_bar.setVisible(True)
        self.pending_progress_bar.setVisible(True)
        self.pending_progress_bar.setValue(0)
        self.pending_pct_label.setVisible(True)
        self.pending_pct_label.setText("0%")
        self.cancel_exec_btn.setVisible(True)
        self.apply_btn.setEnabled(False)
        self.quick_apply_btn.setVisible(False)
        self.quick_undo_btn.setEnabled(False)
        self.quick_redo_btn.setEnabled(False)

        self.sidebar_progress_card.setVisible(True)
        self.sidebar_prog_title.setText(f"Executing: {first_action}")
        self.sidebar_prog_pct.setText("0%")
        self.sidebar_prog_bar.setValue(0)
        self.sidebar_prog_step.setText("Initializing disk operation...")

        for dev in self._active_target_disks:
            card = self._disk_cards.get(dev)
            if card:
                card.set_active_progress(f"{first_action}...", 0, True)

        self.update_status("Executing disk operations...")

        self._op_worker = _OperationWorker(self.partition_service)
        self._op_worker.statusUpdated.connect(self.update_status)
        self._op_worker.progressUpdated.connect(self._on_operation_progress)
        self._op_worker.finished.connect(self._on_operations_finished)
        self._op_worker.start()

    def _cancel_running_operations(self):
        if self.operation_service.cancel_active_operation():
            self.sidebar_prog_step.setText("Cancelling active operation...")
            self.pending_label.setText("Cancelling active operation...")

    def _on_operation_progress(self, operation_summary: str, progress: float):
        pct = max(0, min(100, int(round(progress * 100))))
        self.pending_progress_bar.setValue(pct)
        self.pending_pct_label.setText(f"{pct}%")
        self.pending_label.setText(operation_summary)

        self.sidebar_prog_bar.setValue(pct)
        self.sidebar_prog_pct.setText(f"{pct}%")
        self.sidebar_prog_step.setText(operation_summary)

        for dev in self._active_target_disks:
            card = self._disk_cards.get(dev)
            if card:
                card.set_active_progress(operation_summary, pct, True)

        self.update_status(f"{operation_summary}: {pct}%")
        if self._tasks_listener:
            self._tasks_listener.set_running_state(operation_summary, pct, True)

    def _on_operations_finished(self, queued_operations: list, results: list):
        queued_count = len(queued_operations)
        failures = [result for result in results if not result["success"]]
        reconcil_needed = [result for result in results if result.get("reconciliation_required")]
        if failures:
            self.update_status(
                f"Applied {queued_count - len(failures)}/{queued_count} operations. {len(failures)} failed.",
                error=True
            )
        elif reconcil_needed:
            self.update_status(
                f"Completed {queued_count} operation(s); device reconciliation required ({len(reconcil_needed)}) — view refreshed.",
                error=True,
            )
        else:
            self.update_status(f"Successfully applied {queued_count} operation(s)!")

        started_at = datetime.now().strftime("%Y-%m-%d %H:%M")
        for queued, result in zip(queued_operations, results):
            dur_ms = result.get("duration_ms", 0)
            dur_str = f"{dur_ms} ms"
            if self._tasks_listener:
                self._tasks_listener.record_history(
                    date_time=started_at,
                    operation=queued.action,
                    target=queued.partition_id or queued.disk_id,
                    duration=dur_str,
                    success=bool(result.get("success")),
                    message=str(result.get("message", "")),
                )

        if self._tasks_listener:
            self._tasks_listener.set_running_state(None, 0, False)
            self._notify_tasks_queue_changed()

        for dev in self._active_target_disks:
            card = self._disk_cards.get(dev)
            if card:
                card.set_active_progress("", 0, False)
        self._active_target_disks.clear()
        self.sidebar_progress_card.setVisible(False)
        self.pending_progress_bar.setVisible(False)
        self.pending_pct_label.setVisible(False)
        self.cancel_exec_btn.setVisible(False)

        self.update_apply_button_state()
        self.load_disks()
        self.operationsCompleted.emit()

    def _notify_tasks_queue_changed(self):
        if self._tasks_listener:
            self._tasks_listener.set_pending_operations(self.partition_service.get_pending_operations())

    def cleanup(self):
        if self._auto_refresh_timer.isActive():
            self._auto_refresh_timer.stop()
        if self._op_worker is not None and self._op_worker.isRunning():
            self.operation_service.cancel_active_operation()
            self._op_worker.wait(800)

    def update_status(self, message: str, error: bool = False):
        t = get_theme_tokens(self.settings_service.get("theme", "Light (Default)"))
        if error:
            bg = "#450a0a" if t["mode"] == "dark" else "#fef2f2"
            fg = "#fca5a5" if t["mode"] == "dark" else "#dc2626"
            bd = "#7f1d1d" if t["mode"] == "dark" else "#fecaca"
            self.status_bar.setStyleSheet(
                f"QStatusBar {{ background: {bg}; color: {fg}; border-top: 1px solid {bd}; font-size: 11px; padding: 2px 6px; }}"
            )
        else:
            self.status_bar.setStyleSheet(
                f"QStatusBar {{ background: {t['surface_bg']}; color: {t['text_secondary']}; border-top: 1px solid {t['divider']}; font-size: 11px; padding: 2px 6px; }}"
            )
        self.status_bar.showMessage(message)


class PerformancePage(QWidget):
    """DiskMan Performance Monitoring & S.M.A.R.T. Health Page."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.disk_manager = DiskManager()
        self.performance_service = PerformanceService(self.disk_manager)
        self.settings_service = SettingsService()
        self._disks = []
        self._selected_disk_device = None
        self._last_bench = {}
        self._perf_data = {
            "read": 0.0, "write": 0.0, "rand_read": 0.0, "rand_write": 0.0,
            "iops": 0, "latency": 0.0, "queue": 0.0, "temp": None,
        }
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._update_data)
        poll_ms = max(1000, int(self.settings_service.get("performance_poll_interval_ms", 2000) or 2000))
        self._timer.start(poll_ms)
        self._setup_ui()
        self._load_disks()

    def _sync_settings(self, settings: dict):
        self.settings_service._settings = dict(settings)
        poll_ms = max(1000, int(settings.get("performance_poll_interval_ms", 2000) or 2000))
        self._timer.setInterval(poll_ms)
        self._update_data()

    def _load_disks(self):
        try:
            self._disks = self.disk_manager.get_physical_disks()
            self.disk_combo.blockSignals(True)
            self.disk_combo.clear()
            for idx, disk in enumerate(self._disks):
                self.disk_combo.addItem(f"Disk {idx} — {disk.model}", disk.device)
            self.disk_combo.blockSignals(False)
            if self._disks:
                self._selected_disk_device = self._disks[0].device
                self._update_data()
        except Exception as e:
            logger.error("Error loading disks in PerformancePage: %s", e)

    def _on_disk_changed(self, index):
        if index >= 0:
            self._selected_disk_device = self.disk_combo.itemData(index)
            self._update_data()

    def _on_retry_elevated_access(self):
        if run_as_admin():
            CustomMessageBox(
                "Elevated Access",
                "Relaunched DiskMan with elevated privileges to read hardware S.M.A.R.T. sensors.",
                self,
            ).exec_()
            self._update_data()
        else:
            hint = (
                "Launch DiskMan as Administrator (UAC)"
                if platform.system() == "Windows"
                else "Launch DiskMan with sudo or pkexec"
            )
            CustomMessageBox(
                "Elevated Access Required",
                f"Unable to elevate automatically in this session. {hint} to access raw drive S.M.A.R.T. telemetry.",
                self,
            ).exec_()

    def _update_data(self):
        if not self._selected_disk_device:
            return
        perf = self.performance_service.get_disk_performance(self._selected_disk_device)
        self._perf_data["read"] = perf["read_bytes_sec"] / (1024 * 1024)
        self._perf_data["write"] = perf["write_bytes_sec"] / (1024 * 1024)
        bench_cache = self._last_bench.get(self._selected_disk_device, {})
        self._perf_data["rand_read"] = float(
            bench_cache.get("random_4k_read_mb_s", perf.get("rand_4k_read_mb_s", 0.0)) or 0.0
        )
        self._perf_data["rand_write"] = float(
            bench_cache.get("random_4k_write_mb_s", perf.get("rand_4k_write_mb_s", 0.0)) or 0.0
        )
        self._perf_data["iops"] = perf["reads_sec"] + perf["writes_sec"]
        self._perf_data["latency"] = perf["avg_disk_sec_transfer"]
        self._perf_data["queue"] = perf["avg_disk_queue_length"]

        report = self.performance_service.get_smart_report(self._selected_disk_device)
        smart_attrs = report.get("attributes") or []
        temp = report.get("temperature_c")
        self._perf_data["temp"] = temp

        if not smart_attrs:
            self.smart_table.setRowCount(1)
            msg = report.get("reason") or "S.M.A.R.T. data unavailable without elevated access"
            self.smart_table.setItem(0, 0, QTableWidgetItem(msg))
            self.smart_table.setItem(0, 1, QTableWidgetItem("Unavailable"))
            st_item = QTableWidgetItem("Elevation Needed" if report.get("elevation_required") else "Unavailable")
            st_item.setForeground(QColor("#f59e0b" if report.get("elevation_required") else "#64748b"))
            self.smart_table.setItem(0, 2, st_item)
            self.health_bar.setValue(0)
            self.health_pct.setText("Unavailable")
            self.health_pct.setStyleSheet("color: #64748b; font-weight: bold; font-size: 12px; border: none;")
            self.retry_elev_btn.setVisible(not DiskEngine.is_admin() and bool(report.get("elevation_required") or not smart_attrs))
        else:
            self.smart_table.setRowCount(len(smart_attrs))
            warnings = 0
            for row, attr in enumerate(smart_attrs):
                self.smart_table.setItem(row, 0, QTableWidgetItem(str(attr.get("name", ""))))
                self.smart_table.setItem(row, 1, QTableWidgetItem(str(attr.get("raw", ""))))
                status_str = str(attr.get("status", "OK"))
                if status_str != "OK":
                    warnings += 1
                status_item = QTableWidgetItem(status_str)
                status_item.setForeground(QColor("#16a34a") if status_str == "OK" else QColor("#dc2626"))
                self.smart_table.setItem(row, 2, status_item)
            score = report.get("health_score")
            if score is None:
                score = max(20, 100 - warnings * 25)
            self.health_bar.setValue(int(score))
            self.health_pct.setText(f"{int(score)}%")
            col = "#16a34a" if score >= 80 else ("#f59e0b" if score >= 50 else "#dc2626")
            self.health_pct.setStyleSheet(f"color: {col}; font-weight: bold; font-size: 12px; border: none;")
            self.retry_elev_btn.setVisible(bool(report.get("elevation_required")))

        self._refresh_ui_elements(perf)

    def cleanup(self):
        if self._timer.isActive():
            self._timer.stop()

    def _refresh_ui_elements(self, perf):
        self._stat_labels["Seq Read"].setText(f"{self._perf_data['read']:.1f} MB/s")
        self._stat_labels["Seq Write"].setText(f"{self._perf_data['write']:.1f} MB/s")
        self._stat_labels["IOPS"].setText(f"{int(self._perf_data['iops']):,}")
        self._stat_labels["Latency"].setText(f"{self._perf_data['latency']:.1f} ms")
        self._stat_labels["Queue Depth"].setText(f"{self._perf_data['queue']:.1f}")

        temp = self._perf_data["temp"]
        temp_warnings = bool(self.settings_service.get("temp_warnings", True))
        temp_thresh = int(self.settings_service.get("temp_threshold_c", 55) or 55)
        if temp is None:
            self._stat_labels["Temperature"].setText("Unavailable")
            self._stat_labels["Temperature"].setStyleSheet("font-size: 14px; font-weight: bold; color: #64748b; border: none;")
        elif temp_warnings and temp >= temp_thresh:
            self._stat_labels["Temperature"].setText(f"{temp}°C (High)")
            self._stat_labels["Temperature"].setStyleSheet("font-size: 16px; font-weight: bold; color: #dc2626; border: none;")
        else:
            self._stat_labels["Temperature"].setText(f"{temp}°C")
            self._stat_labels["Temperature"].setStyleSheet("font-size: 16px; font-weight: bold; color: #16a34a; border: none;")

        bar_read, lbl_read = self._bars["Sequential Read"]
        bar_read.setValue(min(100, int(self._perf_data["read"] / 6)))
        lbl_read.setText(f"{self._perf_data['read']:.1f} MB/s")

        bar_write, lbl_write = self._bars["Sequential Write"]
        bar_write.setValue(min(100, int(self._perf_data["write"] / 6)))
        lbl_write.setText(f"{self._perf_data['write']:.1f} MB/s")

        bar_rand_r, lbl_rand_r = self._bars["Random Read 4K"]
        rand_r = self._perf_data["rand_read"]
        bar_rand_r.setValue(min(100, int(rand_r / 3)))
        lbl_rand_r.setText(f"{rand_r:.1f} MB/s")

        bar_rand_w, lbl_rand_w = self._bars["Random Write 4K"]
        rand_w = self._perf_data["rand_write"]
        bar_rand_w.setValue(min(100, int(rand_w / 3)))
        lbl_rand_w.setText(f"{rand_w:.1f} MB/s")

        bar_riops, lbl_riops = self._bars["Read IOPS"]
        bar_riops.setValue(min(100, int(perf["reads_sec"] / 60)))
        lbl_riops.setText(f"{int(perf['reads_sec']):,}")

        bar_wiops, lbl_wiops = self._bars["Write IOPS"]
        bar_wiops.setValue(min(100, int(perf["writes_sec"] / 60)))
        lbl_wiops.setText(f"{int(perf['writes_sec']):,}")

    def _setup_ui(self):
        self.setObjectName("pageSurface")
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(14)

        top = QHBoxLayout()
        title = QLabel("Disk Performance & S.M.A.R.T. Monitor")
        title.setStyleSheet("font-size: 17px; font-weight: bold;")
        top.addWidget(title)
        top.addStretch()

        self.disk_combo = QComboBox()
        self.disk_combo.setFixedWidth(300)
        self.disk_combo.setFixedHeight(32)
        self.disk_combo.currentIndexChanged.connect(self._on_disk_changed)
        top.addWidget(self.disk_combo)

        bench_btn = QPushButton("  Run Benchmark")
        bench_btn.setIcon(load_svg_icon("benchmark", "#ffffff", 15))
        bench_btn.setFixedHeight(32)
        bench_btn.setCursor(Qt.PointingHandCursor)
        bench_btn.clicked.connect(self._run_benchmark)
        bench_btn.setStyleSheet("""
            QPushButton {
                background: #2d7fea; color: white; border: none;
                border-radius: 5px; font-weight: bold; font-size: 12px; padding: 0 14px;
            }
            QPushButton:hover { background: #1d6fd8; }
        """)
        top.addWidget(bench_btn)
        root.addLayout(top)

        cards_row = QHBoxLayout()
        cards_row.setSpacing(10)
        self._stat_labels = {}
        for name, val, color in [
            ("Seq Read", "0.0 MB/s", "#2d7fea"),
            ("Seq Write", "0.0 MB/s", "#45b39d"),
            ("IOPS", "0", "#7c3aed"),
            ("Latency", "0.0 ms", "#ea580c"),
            ("Queue Depth", "0.0", "#0891b2"),
            ("Temperature", "Unavailable", "#64748b"),
        ]:
            card = self._make_stat_card(name, val, color)
            self._stat_labels[name] = card.findChild(QLabel, "val")
            cards_row.addWidget(card, 1)
        root.addLayout(cards_row)

        mid = QHBoxLayout()
        mid.setSpacing(14)

        bars_frame = QFrame()
        bars_frame.setObjectName("dialogCard")
        bars_layout = QVBoxLayout(bars_frame)
        bars_layout.setContentsMargins(16, 14, 16, 14)
        bars_layout.setSpacing(12)

        bars_hdr = QLabel("Live I/O Metrics")
        bars_hdr.setStyleSheet("font-size: 14px; font-weight: bold; border: none;")
        bars_layout.addWidget(bars_hdr)

        self._bars = {}
        for label, color, maxv in [
            ("Sequential Read", "#6ba2f7", 600),
            ("Sequential Write", "#45b39d", 600),
            ("Random Read 4K", "#7c3aed", 600),
            ("Random Write 4K", "#ea580c", 600),
            ("Read IOPS", "#0891b2", 100000),
            ("Write IOPS", "#e11d48", 100000),
        ]:
            row = QHBoxLayout()
            lbl = QLabel(label)
            lbl.setFixedWidth(135)
            lbl.setStyleSheet("font-size: 12px; color: #64748b; border: none;")
            row.addWidget(lbl)
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(0)
            bar.setTextVisible(False)
            bar.setFixedHeight(10)
            bar.setStyleSheet(f"QProgressBar {{ border-radius: 5px; border: none; }} QProgressBar::chunk {{ background: {color}; border-radius: 5px; }}")
            row.addWidget(bar, 1)
            val_lbl = QLabel("0.0 MB/s" if maxv == 600 else "0")
            val_lbl.setFixedWidth(85)
            val_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            val_lbl.setStyleSheet(f"color: {color}; font-weight: bold; font-size: 12px; border: none;")
            row.addWidget(val_lbl)
            self._bars[label] = (bar, val_lbl)
            bars_layout.addLayout(row)

        bars_layout.addStretch()
        mid.addWidget(bars_frame, 3)

        smart_frame = QFrame()
        smart_frame.setObjectName("dialogCard")
        smart_layout = QVBoxLayout(smart_frame)
        smart_layout.setContentsMargins(14, 14, 14, 14)
        smart_layout.setSpacing(8)

        smart_hdr_row = QHBoxLayout()
        smart_hdr = QLabel("S.M.A.R.T. Attributes")
        smart_hdr.setStyleSheet("font-size: 14px; font-weight: bold; border: none;")
        smart_hdr_row.addWidget(smart_hdr)
        smart_hdr_row.addStretch()

        self.retry_elev_btn = QPushButton("Retry with Elevated Access")
        self.retry_elev_btn.setFixedHeight(24)
        self.retry_elev_btn.setCursor(Qt.PointingHandCursor)
        self.retry_elev_btn.setStyleSheet("""
            QPushButton {
                background: #fff7ed; color: #c2410c; border: 1px solid #fdba74;
                border-radius: 4px; font-size: 10px; font-weight: bold; padding: 0 8px;
            }
            QPushButton:hover { background: #ffedd5; }
        """)
        self.retry_elev_btn.clicked.connect(self._on_retry_elevated_access)
        self.retry_elev_btn.setVisible(False)
        smart_hdr_row.addWidget(self.retry_elev_btn)
        smart_layout.addLayout(smart_hdr_row)

        self.smart_table = QTableWidget(0, 3)
        self.smart_table.setHorizontalHeaderLabels(["Attribute", "Value", "Status"])
        self.smart_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.smart_table.verticalHeader().setVisible(False)
        self.smart_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.smart_table.setSelectionMode(QTableWidget.NoSelection)
        smart_layout.addWidget(self.smart_table, 1)

        health_row = QHBoxLayout()
        health_lbl = QLabel("Overall Health:")
        health_lbl.setStyleSheet("font-weight: 600; font-size: 12px; border: none;")
        health_row.addWidget(health_lbl)
        self.health_bar = QProgressBar()
        self.health_bar.setRange(0, 100)
        self.health_bar.setValue(0)
        self.health_bar.setTextVisible(False)
        self.health_bar.setFixedHeight(10)
        self.health_bar.setStyleSheet("QProgressBar { border-radius: 5px; border: none; } QProgressBar::chunk { background: #16a34a; border-radius: 5px; }")
        health_row.addWidget(self.health_bar, 1)
        self.health_pct = QLabel("Unavailable")
        self.health_pct.setStyleSheet("color: #64748b; font-weight: bold; font-size: 12px; border: none;")
        health_row.addWidget(self.health_pct)
        smart_layout.addLayout(health_row)
        mid.addWidget(smart_frame, 2)
        root.addLayout(mid, 1)

        hist_frame = QFrame()
        hist_frame.setObjectName("dialogCard")
        hist_layout = QVBoxLayout(hist_frame)
        hist_layout.setContentsMargins(14, 12, 14, 12)
        hist_layout.setSpacing(8)

        hist_hdr = QHBoxLayout()
        hist_title = QLabel("Benchmark History")
        hist_title.setStyleSheet("font-size: 13px; font-weight: bold; border: none;")
        hist_hdr.addWidget(hist_title)
        hist_hdr.addStretch()
        clear_btn = QPushButton("Clear History")
        clear_btn.setFixedHeight(26)
        clear_btn.setCursor(Qt.PointingHandCursor)
        clear_btn.setStyleSheet("QPushButton { border: 1px solid #cbd5e1; border-radius: 4px; background: transparent; color: #64748b; font-size: 11px; padding: 0 10px; }")
        clear_btn.clicked.connect(self._clear_history)
        hist_hdr.addWidget(clear_btn)
        hist_layout.addLayout(hist_hdr)

        self.hist_table = QTableWidget(0, 5)
        self.hist_table.setHorizontalHeaderLabels(["Date / Time", "Disk", "Seq Read", "Seq Write", "Health"])
        self.hist_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.hist_table.verticalHeader().setVisible(False)
        self.hist_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.hist_table.setFixedHeight(125)
        hist_layout.addWidget(self.hist_table)
        root.addWidget(hist_frame)

    def _make_stat_card(self, name, val, color):
        card = QFrame()
        card.setObjectName("dialogCard")
        card.setStyleSheet(f"QFrame#dialogCard {{ border-top: 3px solid {color}; }}")
        card.setMinimumHeight(68)
        vb = QVBoxLayout(card)
        vb.setContentsMargins(12, 8, 12, 8)
        vb.setSpacing(2)
        n = QLabel(name)
        n.setStyleSheet("font-size: 11px; color: #64748b; font-weight: 600; border: none;")
        vb.addWidget(n)
        v = QLabel(val)
        v.setObjectName("val")
        v.setStyleSheet(f"font-size: 16px; font-weight: bold; color: {color}; border: none;")
        vb.addWidget(v)
        return card

    def _clear_history(self):
        self.performance_service.clear_history()
        self.hist_table.setRowCount(0)

    def _run_benchmark(self):
        if not self._selected_disk_device:
            return
        res = self.performance_service.run_benchmark(self._selected_disk_device)
        self._last_bench[self._selected_disk_device] = res
        self._perf_data["read"] = float(res.get("sequential_read_mb_s", 0.0) or 0.0)
        self._perf_data["write"] = float(res.get("sequential_write_mb_s", 0.0) or 0.0)
        self._perf_data["rand_read"] = float(res.get("random_4k_read_mb_s", 0.0) or 0.0)
        self._perf_data["rand_write"] = float(res.get("random_4k_write_mb_s", 0.0) or 0.0)

        report = self.performance_service.get_smart_report(self._selected_disk_device)
        score = report.get("health_score")
        health_txt = f"{int(score)}%" if score is not None else "Unavailable"

        row = self.hist_table.rowCount()
        self.hist_table.insertRow(row)
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        disk_name = self.disk_combo.currentText().split("—")[-1].strip()
        self.hist_table.setItem(row, 0, QTableWidgetItem(now))
        self.hist_table.setItem(row, 1, QTableWidgetItem(disk_name))
        self.hist_table.setItem(row, 2, QTableWidgetItem(f"{res['sequential_read_mb_s']:.1f} MB/s"))
        self.hist_table.setItem(row, 3, QTableWidgetItem(f"{res['sequential_write_mb_s']:.1f} MB/s"))
        hi = QTableWidgetItem(health_txt)
        hi.setForeground(QColor("#16a34a") if score is not None and score >= 80 else QColor("#64748b"))
        self.hist_table.setItem(row, 4, hi)
        self._refresh_ui_elements(self.performance_service.get_disk_performance(self._selected_disk_device))


class TasksPage(QWidget):
    """DiskMan Pending Tasks & Operation History Log Page."""

    executeRequested = pyqtSignal()
    removeRequested = pyqtSignal(object)
    clearQueueRequested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pending_operations = []
        self._history_rows = []
        self._running_summary = None
        self._running_progress = 0
        self._is_running = False
        self._setup_ui()

    def _setup_ui(self):
        self.setObjectName("pageSurface")
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(14)

        top = QHBoxLayout()
        title = QLabel("Pending Tasks & Activity Log")
        title.setStyleSheet("font-size: 17px; font-weight: bold;")
        top.addWidget(title)
        top.addStretch()

        self.execute_all_btn = QPushButton("  Execute All Tasks")
        self.execute_all_btn.setIcon(load_svg_icon("apply", "#ffffff", 15))
        self.execute_all_btn.setFixedHeight(32)
        self.execute_all_btn.setCursor(Qt.PointingHandCursor)
        self.execute_all_btn.setStyleSheet("""
            QPushButton { background: #2d7fea; color: white; border: none; border-radius: 5px; font-weight: bold; font-size: 12px; padding: 0 14px; }
            QPushButton:hover { background: #1d6fd8; }
            QPushButton:disabled { background: #cbd5e1; color: #94a3b8; }
        """)
        self.execute_all_btn.clicked.connect(self.executeRequested.emit)
        top.addWidget(self.execute_all_btn)

        self.clear_queue_btn = QPushButton("Clear Queue")
        self.clear_queue_btn.setFixedHeight(32)
        self.clear_queue_btn.setCursor(Qt.PointingHandCursor)
        self.clear_queue_btn.setStyleSheet("QPushButton { border: 1px solid #cbd5e1; border-radius: 5px; background: transparent; color: #64748b; font-weight: 600; font-size: 12px; padding: 0 12px; }")
        self.clear_queue_btn.clicked.connect(self.clearQueueRequested.emit)
        top.addWidget(self.clear_queue_btn)
        root.addLayout(top)

        summary = QHBoxLayout()
        summary.setSpacing(10)
        self._summary_labels = {}
        for label, color in [
            ("Running", "#2d7fea"),
            ("Pending", "#f59e0b"),
            ("Completed", "#16a34a"),
            ("Failed", "#dc2626"),
        ]:
            chip = QFrame()
            chip.setObjectName("dialogCard")
            chip.setFixedHeight(54)
            chip.setStyleSheet(f"QFrame#dialogCard {{ border-left: 4px solid {color}; }}")
            hb = QHBoxLayout(chip)
            hb.setContentsMargins(14, 6, 14, 6)
            cnt = QLabel("0")
            cnt.setStyleSheet(f"font-size: 20px; font-weight: bold; color: {color}; border: none;")
            lbl = QLabel(label)
            lbl.setStyleSheet("font-size: 12px; color: #64748b; font-weight: 600; border: none;")
            hb.addWidget(cnt)
            hb.addWidget(lbl)
            hb.addStretch()
            self._summary_labels[label] = cnt
            summary.addWidget(chip, 1)
        root.addLayout(summary)

        active_frame = QFrame()
        active_frame.setObjectName("dialogCard")
        af_layout = QVBoxLayout(active_frame)
        af_layout.setContentsMargins(14, 12, 14, 12)
        af_layout.setSpacing(8)
        af_title = QLabel("Task Queue")
        af_title.setStyleSheet("font-size: 13px; font-weight: bold; border: none;")
        af_layout.addWidget(af_title)

        self._active_tasks_layout = af_layout
        self._task_rows = []
        self._empty_tasks_label = QLabel("No pending or running tasks. Queue operations from Partition Manager, Disk Clone, or Disk Converter.")
        self._empty_tasks_label.setStyleSheet("font-size: 12px; color: #64748b; border: none;")
        af_layout.addWidget(self._empty_tasks_label)
        root.addWidget(active_frame)

        log_frame = QFrame()
        log_frame.setObjectName("dialogCard")
        log_layout = QVBoxLayout(log_frame)
        log_layout.setContentsMargins(14, 12, 14, 12)
        log_layout.setSpacing(8)

        log_hdr = QHBoxLayout()
        log_title = QLabel("Operation History")
        log_title.setStyleSheet("font-size: 13px; font-weight: bold; border: none;")
        log_hdr.addWidget(log_title)
        log_hdr.addStretch()
        export_btn = QPushButton("Export Log")
        export_btn.setFixedHeight(26)
        export_btn.setCursor(Qt.PointingHandCursor)
        export_btn.setStyleSheet("QPushButton { border: 1px solid #cbd5e1; border-radius: 4px; background: transparent; color: #64748b; font-size: 11px; padding: 0 10px; }")
        export_btn.clicked.connect(self._export_log)
        clear_log_btn = QPushButton("Clear Log")
        clear_log_btn.setFixedHeight(26)
        clear_log_btn.setCursor(Qt.PointingHandCursor)
        clear_log_btn.setStyleSheet("QPushButton { border: 1px solid #cbd5e1; border-radius: 4px; background: transparent; color: #64748b; font-size: 11px; padding: 0 10px; }")
        clear_log_btn.clicked.connect(self.clear_history)
        log_hdr.addWidget(export_btn)
        log_hdr.addWidget(clear_log_btn)
        log_layout.addLayout(log_hdr)

        self.log_table = QTableWidget(0, 5)
        self.log_table.setHorizontalHeaderLabels(["Date / Time", "Operation", "Disk / Partition", "Duration", "Result"])
        self.log_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.log_table.verticalHeader().setVisible(False)
        self.log_table.setEditTriggers(QTableWidget.NoEditTriggers)
        log_layout.addWidget(self.log_table, 1)
        root.addWidget(log_frame, 1)
        self.refresh_view()

    def _make_task_row(self, title_txt, disk, pct, status, color, queued_obj=None):
        row = QFrame()
        row.setObjectName("dialogCard")
        rl = QHBoxLayout(row)
        rl.setContentsMargins(12, 8, 12, 8)
        rl.setSpacing(10)

        op_lbl = QLabel(title_txt)
        op_lbl.setStyleSheet("font-size: 12px; font-weight: 600; border: none;")
        rl.addWidget(op_lbl, 2)

        prog = QProgressBar()
        prog.setRange(0, 100)
        prog.setValue(pct)
        prog.setTextVisible(False)
        prog.setFixedHeight(8)
        prog.setFixedWidth(130)
        prog.setStyleSheet(f"QProgressBar {{ border-radius: 4px; border: none; }} QProgressBar::chunk {{ background: {color}; border-radius: 4px; }}")
        rl.addWidget(prog)

        st_lbl = QLabel(status)
        st_lbl.setStyleSheet(f"font-size: 11px; font-weight: bold; color: {color}; border: none;")
        rl.addWidget(st_lbl)

        if queued_obj is not None:
            rm_btn = QPushButton("Remove")
            rm_btn.setFixedHeight(24)
            rm_btn.setCursor(Qt.PointingHandCursor)
            rm_btn.setStyleSheet("QPushButton { background: transparent; border: 1px solid #cbd5e1; border-radius: 4px; font-size: 11px; color: #dc2626; padding: 0 8px; }")
            rm_btn.clicked.connect(lambda _, q=queued_obj: self.removeRequested.emit(q))
            rl.addWidget(rm_btn)
        return row

    def set_pending_operations(self, queued_operations):
        self._pending_operations = list(queued_operations)
        self.refresh_view()

    def set_running_state(self, summary, progress, running):
        self._running_summary = summary
        self._running_progress = progress
        self._is_running = running and bool(summary)
        self.refresh_view()

    def record_history(self, date_time, operation, target, duration, success, message=""):
        result_text = "✓ Success" if success else f"✗ Failed ({message[:32]})"
        self._history_rows.insert(0, (date_time, operation, target, duration, result_text, message))
        self._history_rows = self._history_rows[:100]
        self.refresh_view()

    def clear_history(self):
        self._history_rows.clear()
        self.refresh_view()

    def _export_log(self):
        out_path = os.path.join(tempfile.gettempdir(), f"diskman-operations-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json")
        payload = [
            {"date_time": r[0], "operation": r[1], "target": r[2], "duration": r[3], "result": r[4], "message": r[5]}
            for r in self._history_rows
        ]
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
        CustomMessageBox("Log Exported", f"Operation history saved to {out_path}.", self).exec_()

    def refresh_view(self):
        for row in self._task_rows:
            row.deleteLater()
        self._task_rows = []
        self._empty_tasks_label.setVisible(not self._is_running and not self._pending_operations)
        self.execute_all_btn.setEnabled(bool(self._pending_operations) and not self._is_running)
        self.clear_queue_btn.setEnabled(bool(self._pending_operations) and not self._is_running)

        if self._is_running:
            r = self._make_task_row(self._running_summary, "Executing", self._running_progress, "Running", "#2d7fea")
            self._active_tasks_layout.addWidget(r)
            self._task_rows.append(r)

        for q in self._pending_operations:
            r = self._make_task_row(q.summary(), q.disk_id, 0, "Pending", "#f59e0b", queued_obj=q)
            self._active_tasks_layout.addWidget(r)
            self._task_rows.append(r)

        completed = sum(1 for row in self._history_rows if "Success" in row[4])
        failed = sum(1 for row in self._history_rows if "Failed" in row[4])
        self._summary_labels["Running"].setText("1" if self._is_running else "0")
        self._summary_labels["Pending"].setText(str(len(self._pending_operations)))
        self._summary_labels["Completed"].setText(str(completed))
        self._summary_labels["Failed"].setText(str(failed))

        self.log_table.setRowCount(len(self._history_rows))
        for r, row in enumerate(self._history_rows):
            for c, val in enumerate(row[:5]):
                item = QTableWidgetItem(val)
                if c == 4:
                    item.setForeground(QColor("#16a34a") if "Success" in val else QColor("#dc2626"))
                self.log_table.setItem(r, c, item)


class SettingsPage(QWidget):
    """DiskMan Settings page backed by SettingsService."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.settings_service = SettingsService()
        self._setting_widgets = {}
        self._setup_ui()
        self._load_into_widgets()

    def _setup_ui(self):
        self.setObjectName("pageSurface")
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(14)

        title = QLabel("Settings & Preferences")
        title.setStyleSheet("font-size: 17px; font-weight: bold;")
        root.addWidget(title)

        tab_row = QHBoxLayout()
        tab_row.setSpacing(6)
        self._tab_btns = []
        self._tab_stacked = QStackedWidget()

        for i, (tname, icon_name) in enumerate([
            ("General", "settings"),
            ("Performance", "performance"),
            ("Notifications", "info"),
            ("Backup && Recovery", "backup"),
            ("Security", "hide_partition"),
            ("About", "info"),
        ]):
            btn = QPushButton(f"  {tname}")
            btn.setCheckable(True)
            btn.setChecked(i == 0)
            btn.setFixedHeight(32)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setIcon(load_svg_icon(icon_name, "#ffffff" if i == 0 else "#64748b", 14))
            btn.clicked.connect(lambda _, idx=i: self._switch_tab(idx))
            btn.setStyleSheet("""
                QPushButton {
                    border: 1px solid #cbd5e1; border-radius: 5px;
                    background: transparent; color: #64748b; font-size: 12px; font-weight: 600; padding: 0 12px;
                }
                QPushButton:checked { background: #2d7fea; color: white; border-color: #2d7fea; }
                QPushButton:hover:!checked { background: rgba(148, 163, 184, 0.14); }
            """)
            tab_row.addWidget(btn)
            self._tab_btns.append(btn)
        tab_row.addStretch()
        root.addLayout(tab_row)

        self._tab_stacked.addWidget(self._build_general_tab())
        self._tab_stacked.addWidget(self._build_performance_tab())
        self._tab_stacked.addWidget(self._build_notifications_tab())
        self._tab_stacked.addWidget(self._build_backup_tab())
        self._tab_stacked.addWidget(self._build_security_tab())
        self._tab_stacked.addWidget(self._build_about_tab())
        root.addWidget(self._tab_stacked, 1)

        footer = QHBoxLayout()
        footer.addStretch()
        reset_btn = QPushButton("Reset to Defaults")
        reset_btn.setFixedHeight(34)
        reset_btn.setCursor(Qt.PointingHandCursor)
        reset_btn.setStyleSheet("QPushButton { border: 1px solid #cbd5e1; border-radius: 5px; background: transparent; color: #64748b; font-weight: 600; font-size: 12px; padding: 0 16px; }")
        save_btn = QPushButton("Save Settings")
        save_btn.setFixedHeight(34)
        save_btn.setCursor(Qt.PointingHandCursor)
        save_btn.setStyleSheet("QPushButton { background: #2d7fea; color: white; border: none; border-radius: 5px; font-weight: bold; font-size: 12px; padding: 0 18px; } QPushButton:hover { background: #1d6fd8; }")
        save_btn.clicked.connect(self._save_settings)
        reset_btn.clicked.connect(self._reset_settings)
        footer.addWidget(reset_btn)
        footer.addWidget(save_btn)
        root.addLayout(footer)

    def _switch_tab(self, idx):
        self._tab_stacked.setCurrentIndex(idx)
        icons = ["settings", "performance", "info", "backup", "hide_partition", "info"]
        for i, btn in enumerate(self._tab_btns):
            btn.setChecked(i == idx)
            btn.setIcon(load_svg_icon(icons[i], "#ffffff" if i == idx else "#64748b", 14))

    def _load_into_widgets(self):
        saved = self.settings_service.all()
        for key, info in self._setting_widgets.items():
            if key not in saved:
                continue
            val = saved[key]
            w = info["widget"]
            if info["type"] == "toggle":
                w.setChecked(bool(val))
                info["refresh"](bool(val))
            elif info["type"] == "combo":
                idx = w.findText(str(val))
                if idx >= 0:
                    w.setCurrentIndex(idx)
                elif key == "backup_destination" and str(val).strip():
                    w.insertItem(0, str(val))
                    w.setCurrentIndex(0)

    def _save_settings(self):
        payload = self.settings_service.all()
        for key, info in self._setting_widgets.items():
            w = info["widget"]
            payload[key] = w.isChecked() if info["type"] == "toggle" else w.currentText()
        self.settings_service.save(payload)
        CustomMessageBox("Settings Saved", "Preferences have been saved.", self).exec_()

    def _reset_settings(self):
        saved = self.settings_service.reset()
        for key, info in self._setting_widgets.items():
            w = info["widget"]
            if info["type"] == "toggle":
                val = bool(saved.get(key, info["default"]))
                w.setChecked(val)
                info["refresh"](val)
            elif info["type"] == "combo":
                target_val = str(saved.get(key, ""))
                idx = w.findText(target_val)
                w.setCurrentIndex(idx if idx >= 0 else info["default"])
        CustomMessageBox("Settings Reset", "All preferences reset to defaults.", self).exec_()

    def _card(self):
        f = QFrame()
        f.setObjectName("dialogCard")
        return f

    def _section(self, title):
        lbl = QLabel(title)
        lbl.setStyleSheet("font-size: 13px; font-weight: bold; border: none;")
        return lbl

    def _toggle_row(self, key, label, subtitle="", checked=False):
        row = QFrame()
        row.setObjectName("dialogCard")
        rl = QHBoxLayout(row)
        rl.setContentsMargins(14, 9, 14, 9)
        txt = QVBoxLayout()
        txt.setSpacing(1)
        l = QLabel(label)
        l.setStyleSheet("font-size: 12px; font-weight: 600; border: none;")
        txt.addWidget(l)
        if subtitle:
            s = QLabel(subtitle)
            s.setStyleSheet("font-size: 11px; color: #64748b; border: none;")
            txt.addWidget(s)
        rl.addLayout(txt, 1)

        tog = QPushButton()
        tog.setCheckable(True)
        tog.setChecked(checked)
        tog.setFixedSize(44, 24)
        tog.setCursor(Qt.PointingHandCursor)

        def _refresh(chk, b=tog):
            b.setStyleSheet(f"QPushButton {{ background: {'#2d7fea' if chk else '#64748b'}; border-radius: 12px; border: none; color: white; font-size: 10px; font-weight: bold; }}")
            b.setText("ON" if chk else "OFF")

        tog.clicked.connect(lambda: _refresh(tog.isChecked()))
        _refresh(checked)
        rl.addWidget(tog)
        self._setting_widgets[key] = {"widget": tog, "type": "toggle", "default": checked, "refresh": _refresh}
        return row

    def _combo_row(self, key, label, options, current=0, editable=False):
        row = QFrame()
        row.setObjectName("dialogCard")
        rl = QHBoxLayout(row)
        rl.setContentsMargins(14, 9, 14, 9)
        lbl = QLabel(label)
        lbl.setStyleSheet("font-size: 12px; font-weight: 600; border: none;")
        rl.addWidget(lbl, 1)
        cmb = QComboBox()
        cmb.setEditable(editable)
        cmb.addItems(options)
        cmb.setCurrentIndex(current)
        cmb.setFixedWidth(220)
        cmb.setFixedHeight(28)
        rl.addWidget(cmb)
        self._setting_widgets[key] = {"widget": cmb, "type": "combo", "default": current}
        return row

    def _build_general_tab(self):
        w = QScrollArea()
        w.setWidgetResizable(True)
        w.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        inner.setObjectName("scrollContentSurface")
        vb = QVBoxLayout(inner)
        vb.setSpacing(12)
        c1 = self._card()
        l1 = QVBoxLayout(c1)
        l1.setContentsMargins(14, 12, 14, 12)
        l1.setSpacing(8)
        l1.addWidget(self._section("Display & Interface"))
        l1.addWidget(self._toggle_row("auto_refresh_disk_info", "Auto-refresh disk information", "Reload disk telemetry automatically", True))
        l1.addWidget(self._toggle_row("show_system_partitions", "Show system partitions", "Display EFI, MSR, and Recovery volumes", True))
        l1.addWidget(self._toggle_row("show_unallocated_space", "Show unallocated space", "Show unallocated regions in disk bar", True))
        l1.addWidget(self._combo_row("theme", "Theme", ["Light (Default)", "Dark", "System Default"], 0))
        l1.addWidget(self._combo_row("language", "Language", ["English", "French", "German", "Spanish", "Chinese"], 0))
        vb.addWidget(c1)
        vb.addStretch()
        w.setWidget(inner)
        return w

    def _build_performance_tab(self):
        w = QScrollArea()
        w.setWidgetResizable(True)
        w.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        inner.setObjectName("scrollContentSurface")
        vb = QVBoxLayout(inner)
        vb.setSpacing(12)
        c1 = self._card()
        l1 = QVBoxLayout(c1)
        l1.setContentsMargins(14, 12, 14, 12)
        l1.setSpacing(8)
        l1.addWidget(self._section("Disk & File System Defaults"))
        l1.addWidget(self._combo_row("cluster_size", "Default cluster size", ["4 KB (Recommended)", "8 KB", "16 KB", "32 KB"], 0))
        l1.addWidget(self._combo_row("filesystem_default", "Default file system", ["EXT4", "NTFS", "FAT32", "exFAT"], 0))
        l1.addWidget(self._toggle_row("fast_scan", "Fast scan mode", "Use quick sector check during diagnostics", True))
        vb.addWidget(c1)
        vb.addStretch()
        w.setWidget(inner)
        return w

    def _build_notifications_tab(self):
        w = QScrollArea()
        w.setWidgetResizable(True)
        w.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        inner.setObjectName("scrollContentSurface")
        vb = QVBoxLayout(inner)
        vb.setSpacing(12)
        c1 = self._card()
        l1 = QVBoxLayout(c1)
        l1.setContentsMargins(14, 12, 14, 12)
        l1.setSpacing(8)
        l1.addWidget(self._section("Health & Space Alerts"))
        l1.addWidget(self._toggle_row("notifications_enabled", "Enable disk health notifications", "Alert when S.M.A.R.T. or free space triggers warning", True))
        l1.addWidget(self._toggle_row("low_space_warning", "Low disk space warning", "Highlight volumes above 85% usage with warning badge", True))
        l1.addWidget(self._toggle_row("temp_warnings", "Temperature warnings", "Alert when drive temperature exceeds safe limit", True))
        vb.addWidget(c1)
        vb.addStretch()
        w.setWidget(inner)
        return w

    def _build_backup_tab(self):
        w = QScrollArea()
        w.setWidgetResizable(True)
        w.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        inner.setObjectName("scrollContentSurface")
        vb = QVBoxLayout(inner)
        vb.setSpacing(12)
        c1 = self._card()
        l1 = QVBoxLayout(c1)
        l1.setContentsMargins(14, 12, 14, 12)
        l1.setSpacing(8)
        l1.addWidget(self._section("Operation-State Snapshots & Backup"))
        l1.addWidget(self._toggle_row(
            "pre_operation_snapshots",
            "Enable operation-state snapshots",
            "Save JSON metadata snapshot of DiskMan registry before destructive actions (metadata only; not sector/file backup)",
            True,
        ))
        l1.addWidget(self._toggle_row("compress_backups", "Compress partition images", "Reduce image footprint during backup", True))
        default_dir = self.settings_service.get("backup_destination", "")
        opts = [o for o in [default_dir, "Local Drive", "External USB", "Network Share"] if o]
        l1.addWidget(self._combo_row("backup_destination", "Default destination", opts, 0, editable=True))
        vb.addWidget(c1)
        vb.addStretch()
        w.setWidget(inner)
        return w

    def _build_security_tab(self):
        w = QScrollArea()
        w.setWidgetResizable(True)
        w.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        inner.setObjectName("scrollContentSurface")
        vb = QVBoxLayout(inner)
        vb.setSpacing(12)
        c1 = self._card()
        l1 = QVBoxLayout(c1)
        l1.setContentsMargins(14, 12, 14, 12)
        l1.setSpacing(8)
        l1.addWidget(self._section("Safety & Wipe Standards"))
        l1.addWidget(self._toggle_row("require_destructive_confirmation", "Require confirmation for destructive ops", "Always prompt before Delete, Format, or Wipe", True))
        l1.addWidget(self._combo_row("default_wipe_method", "Default wipe method", ["Zero fill (1 pass)", "DoD 5220.22-M (3 pass)", "Gutmann (35 pass)", "Random data"], 0))
        l1.addWidget(self._toggle_row("verify_after_wipe", "Verify after wipe", "Read back sectors after wipe completes", True))
        vb.addWidget(c1)
        vb.addStretch()
        w.setWidget(inner)
        return w

    def _build_about_tab(self):
        w = QWidget()
        w.setObjectName("scrollContentSurface")
        vb = QVBoxLayout(w)
        c1 = self._card()
        l1 = QVBoxLayout(c1)
        l1.setContentsMargins(20, 20, 20, 20)
        l1.setSpacing(10)
        logo = QLabel("DiskMan Partition Manager")
        logo.setStyleSheet("font-size: 20px; font-weight: bold; color: #2d7fea; border: none;")
        l1.addWidget(logo)
        for k, v in [
            ("Edition", "Professional Edition" if os.environ.get("DISKMAN_SAFE_MODE") != "1" else "Safe Preview Edition"),
            ("OS", f"{platform.system()} {platform.release()}"),
            ("Python / PyQt5", f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro} / {PYQT_VERSION_STR} (Qt {QT_VERSION_STR})"),
            ("License", "MIT License"),
        ]:
            row = QHBoxLayout()
            kl = QLabel(f"{k}:")
            kl.setFixedWidth(130)
            kl.setStyleSheet("color: #64748b; font-size: 12px; border: none;")
            vl = QLabel(v)
            vl.setStyleSheet("font-size: 12px; font-weight: 600; border: none;")
            row.addWidget(kl)
            row.addWidget(vl, 1)
            l1.addLayout(row)
        vb.addWidget(c1)
        vb.addStretch()
        return w


class _ConverterWorker(QThread):
    """Execute disk/filesystem conversions in a worker thread with progress callbacks."""

    progressUpdated = pyqtSignal(int, str)
    finished = pyqtSignal(dict)

    def __init__(self, disk_id: str, src: str, dst: str, disk_obj=None, confirm_physical: bool = False):
        super().__init__()
        self.disk_id = disk_id
        self.src = src
        self.dst = dst
        self.disk_obj = disk_obj
        self.confirm_physical = confirm_physical

    def run(self):
        store = DiskStateStore.get_instance()
        is_prot, prot_msg = store.is_protected_target(self.disk_id, "")
        if is_prot:
            self.finished.emit({"success": False, "message": prot_msg})
            return
        disk_resolved, _, _, ambiguous = store.resolve_target(self.disk_id, "")
        if ambiguous or disk_resolved is None:
            self.finished.emit({
                "success": False,
                "message": f"Target disk '{self.disk_id}' could not be resolved unambiguously.",
            })
            return
        if disk_resolved.get("is_physical") and not self.confirm_physical:
            self.finished.emit({
                "success": False,
                "message": f"Physical drive protection active for {self.disk_id}; explicit confirmation required.",
            })
            return

        if (self.src, self.dst) == ("MBR", "MBR✓"):
            op = RebuildMBROperation(self.disk_id)
        elif self.src in {"MBR", "GPT", "DYN", "BSC"} and self.dst in {"MBR", "GPT", "DYN", "BSC"}:
            target_pt = PartitionTableType.GPT if self.dst.upper() == "GPT" else PartitionTableType.MBR
            op = ConvertDiskOperation(self.disk_id, target_pt)
        else:
            part_label = None
            if self.disk_obj:
                for p in (self.disk_obj.partitions or []):
                    if p.get("type") != "Unallocated" and not p.get("system"):
                        part_label = p.get("device")
                        break
            if not part_label:
                self.finished.emit({
                    "success": False,
                    "message": f"No eligible partition found on {self.disk_id} to convert to {self.dst}.",
                })
                return
            fs_map = {
                "FAT32": FileSystem.FAT32,
                "NTFS": FileSystem.NTFS,
                "EXFAT": FileSystem.EXFAT,
                "EXT4": FileSystem.EXT4,
            }
            fs_enum = fs_map.get(self.dst.upper(), FileSystem.NTFS)
            op = FormatPartitionOperation(part_label, fs_enum, quick_format=True)

        op.on_progress(
            lambda p: self.progressUpdated.emit(
                int(round(max(0.0, min(1.0, p)) * 100)),
                getattr(op, "current_step", f"Converting {self.src} -> {self.dst}..."),
            )
        )
        res = op.execute()
        if res.success and getattr(op, "operation_name", "") != "Rebuild MBR":
            store.save_snapshot(f"conv-{self.src}-to-{self.dst}", disk_id=self.disk_id)
        self.finished.emit({
            "success": bool(res.success),
            "message": res.message,
            "data": res.data,
        })


class DiskConverterPage(QWidget):
    """DiskMan Disk Converter page with Queue and live Convert Now execution."""

    conversionCompleted = pyqtSignal(str, str, str, dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._queue_conversion_callback = None
        self._preview_conversion_callback = None
        self._disks = []
        self._conv_cards = []
        self._conv_worker = None
        self._setup_ui()

    def _setup_ui(self):
        self.setObjectName("pageSurface")
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(14)

        title = QLabel("Disk Converter")
        title.setStyleSheet("font-size: 17px; font-weight: bold;")
        root.addWidget(title)

        sub = QLabel("Convert partition tables (MBR ↔ GPT) or filesystems (FAT32 ↔ NTFS) without data loss.")
        sub.setStyleSheet("font-size: 12px; color: #64748b;")
        root.addWidget(sub)

        stats_row = QHBoxLayout()
        stats_row.setSpacing(10)
        self._converter_stats = {}
        for key, title_txt, value_txt, accent in [
            ("supported", "Supported Modes", "8 Types", "#2d7fea"),
            ("selected", "Selected Mode", "MBR to GPT", "#2d7fea"),
            ("pending", "Pending Tasks", "0 Queued", "#f59e0b"),
            ("safety", "Safety Level", "Backup Recommended", "#16a34a"),
        ]:
            card = QFrame()
            card.setObjectName("dialogCard")
            card.setStyleSheet(f"QFrame#dialogCard {{ border-top: 3px solid {accent}; }}")
            l = QVBoxLayout(card)
            l.setContentsMargins(12, 10, 12, 10)
            l.setSpacing(2)
            t = QLabel(title_txt)
            t.setStyleSheet("font-size: 11px; color: #64748b; font-weight: 600; border: none;")
            v = QLabel(value_txt)
            v.setStyleSheet("font-size: 14px; font-weight: bold; border: none;")
            l.addWidget(t)
            l.addWidget(v)
            self._converter_stats[key] = v
            stats_row.addWidget(card, 1)
        root.addLayout(stats_row)

        cols = QHBoxLayout()
        cols.setSpacing(12)
        left_col = QVBoxLayout()
        left_col.setSpacing(8)
        right_col = QVBoxLayout()
        right_col.setSpacing(8)
        self._conversion_group = QButtonGroup(self)

        conversion_options = [
            (0, "Convert MBR to GPT", "Supports drives > 2 TB and UEFI / Windows 11 boot.", "#2d7fea", "MBR", "GPT"),
            (1, "Convert GPT to MBR", "Legacy BIOS compatibility for older operating systems.", "#475569", "GPT", "MBR"),
            (2, "Convert Dynamic to Basic", "Standard partition table supported across all OS editions.", "#16a34a", "DYN", "BSC"),
            (3, "Convert Basic to Dynamic", "Enable spanned, striped, and mirrored volumes.", "#7c3aed", "BSC", "DYN"),
            (4, "Convert FAT32 to NTFS", "Support files > 4 GB, permissions, and journaling.", "#ea580c", "FAT32", "NTFS"),
            (5, "Convert NTFS to FAT32", "Maximum compatibility with consoles and external devices.", "#dc2626", "NTFS", "FAT32"),
            (6, "Convert exFAT to NTFS", "Add security permissions and compression over exFAT.", "#0891b2", "exFAT", "NTFS"),
            (7, "Rebuild MBR", "Repair damaged MBR boot sector without data loss.", "#64748b", "MBR", "MBR✓"),
        ]
        self._conversion_options = {btn_id: (src, dst) for btn_id, _, _, _, src, dst in conversion_options}

        for idx, (btn_id, title_txt, desc, color, src, dst) in enumerate(conversion_options):
            card = self._make_conversion_card(btn_id, title_txt, desc, color, src, dst)
            self._conv_cards.append(card)
            (left_col if idx % 2 == 0 else right_col).addWidget(card)
        left_col.addStretch()
        right_col.addStretch()
        cols.addLayout(left_col, 1)
        cols.addLayout(right_col, 1)
        root.addLayout(cols, 1)

        self._conversion_group.buttonClicked.connect(
            lambda btn: self._update_converter_stats(self._conversion_group.id(btn))
        )
        self._update_converter_stats(0)

        action_bar = QFrame()
        action_bar.setObjectName("dialogCard")
        ab_outer = QVBoxLayout(action_bar)
        ab_outer.setContentsMargins(14, 10, 14, 10)
        ab_outer.setSpacing(8)

        ab_layout = QHBoxLayout()
        ab_layout.setSpacing(10)
        ab_layout.addWidget(QLabel("Target disk:"))

        self.disk_combo = QComboBox()
        self.disk_combo.setFixedWidth(300)
        self.disk_combo.setFixedHeight(32)
        self.disk_combo.currentIndexChanged.connect(self._refresh_target_preview)
        ab_layout.addWidget(self.disk_combo)
        ab_layout.addStretch()

        self.preview_btn = QPushButton("Preview Changes")
        self.preview_btn.setFixedHeight(32)
        self.preview_btn.setCursor(Qt.PointingHandCursor)
        self.preview_btn.setStyleSheet("QPushButton { border: 1px solid #2d7fea; border-radius: 5px; background: transparent; color: #2d7fea; font-weight: bold; font-size: 12px; padding: 0 14px; }")
        self.preview_btn.clicked.connect(self._on_preview_clicked)
        ab_layout.addWidget(self.preview_btn)

        self.queue_btn = QPushButton("Queue Conversion")
        self.queue_btn.setFixedHeight(32)
        self.queue_btn.setCursor(Qt.PointingHandCursor)
        self.queue_btn.setStyleSheet("QPushButton { border: 1px solid #2d7fea; border-radius: 5px; background: rgba(45, 127, 234, 0.12); color: #2d7fea; font-weight: bold; font-size: 12px; padding: 0 14px; }")
        self.queue_btn.clicked.connect(self._on_queue_clicked)
        ab_layout.addWidget(self.queue_btn)

        self.convert_now_btn = QPushButton("Convert Now")
        self.convert_now_btn.setFixedHeight(32)
        self.convert_now_btn.setCursor(Qt.PointingHandCursor)
        self.convert_now_btn.setStyleSheet("QPushButton { background: #2d7fea; color: white; border: none; border-radius: 5px; font-weight: bold; font-size: 12px; padding: 0 16px; } QPushButton:hover { background: #1d6fd8; } QPushButton:disabled { background: #93c5fd; }")
        self.convert_now_btn.clicked.connect(self._on_convert_now_clicked)
        ab_layout.addWidget(self.convert_now_btn)
        ab_outer.addLayout(ab_layout)

        self.conv_prog_wrap = QFrame()
        self.conv_prog_wrap.setStyleSheet("border: none; background: transparent;")
        cpw = QHBoxLayout(self.conv_prog_wrap)
        cpw.setContentsMargins(0, 0, 0, 0)
        cpw.setSpacing(10)
        self.conv_status_lbl = QLabel("Ready")
        self.conv_status_lbl.setStyleSheet("font-size: 11px; color: #64748b; border: none;")
        self.conv_progress_bar = QProgressBar()
        self.conv_progress_bar.setRange(0, 100)
        self.conv_progress_bar.setValue(0)
        self.conv_progress_bar.setFixedHeight(8)
        self.conv_progress_bar.setFixedWidth(220)
        self.conv_progress_bar.setTextVisible(False)
        cpw.addWidget(self.conv_status_lbl, 1)
        cpw.addWidget(self.conv_progress_bar)
        self.conv_prog_wrap.setVisible(False)
        ab_outer.addWidget(self.conv_prog_wrap)

        self.target_preview_layout = QVBoxLayout()
        self.target_preview_layout.setContentsMargins(0, 0, 0, 0)
        root.addLayout(self.target_preview_layout)
        root.addWidget(action_bar)

    def apply_theme(self, theme_setting: str):
        t = get_theme_tokens(theme_setting)
        for card in self._conv_cards:
            card.setStyleSheet(f"""
                QFrame#converterCard {{ border: 1px solid {t['border']}; border-radius: 6px; background: {t['card_bg']}; }}
                QFrame#converterCard[selected="true"] {{ border: 2px solid {t['accent']}; background: {t['accent_soft']}; }}
                QFrame#converterCard:hover {{ border: 1px solid {t['accent_border']}; }}
            """)
        self._refresh_target_preview()

    def _refresh_target_preview(self):
        while self.target_preview_layout.count():
            item = self.target_preview_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        dev = self.disk_combo.currentData()
        for idx, disk in enumerate(self._disks):
            if disk.device == dev:
                card = DiskManDiskCard(disk, idx)
                card.set_selection(True)
                self.target_preview_layout.addWidget(card)
                break

    def _update_converter_stats(self, btn_id):
        src, dst = self._conversion_options.get(btn_id, ("-", "-"))
        self._converter_stats["selected"].setText(f"{src} to {dst}")
        is_destructive = (src, dst) in {("GPT", "MBR"), ("NTFS", "FAT32")}
        self._converter_stats["safety"].setText("Extra Caution Required" if is_destructive else "Backup Recommended")

    def _make_conversion_card(self, btn_id, title_txt, desc, color, src, dst):
        t = get_theme_tokens(SettingsService().get("theme", "Light (Default)"))
        card = QFrame()
        card.setObjectName("converterCard")
        card.setProperty("selected", btn_id == 0)
        card.setCursor(Qt.PointingHandCursor)
        card.setStyleSheet(f"""
            QFrame#converterCard {{ border: 1px solid {t['border']}; border-radius: 6px; background: {t['card_bg']}; }}
            QFrame#converterCard[selected="true"] {{ border: 2px solid {t['accent']}; background: {t['accent_soft']}; }}
            QFrame#converterCard:hover {{ border: 1px solid {t['accent_border']}; }}
        """)
        hl = QHBoxLayout(card)
        hl.setContentsMargins(12, 10, 12, 10)
        hl.setSpacing(10)

        radio = QRadioButton()
        radio.setChecked(btn_id == 0)
        radio.setStyleSheet("background: transparent;")
        self._conversion_group.addButton(radio, btn_id)
        radio.toggled.connect(lambda checked, target=card: self._set_card_selected_state(target, checked))
        hl.addWidget(radio, 0, Qt.AlignTop)

        badge = QFrame()
        badge.setFixedSize(56, 36)
        badge.setStyleSheet(
            f"QFrame {{ background: {hex_to_rgba(color, 0.12)}; border-radius: 5px; border: 1px solid {hex_to_rgba(color, 0.28)}; }}"
        )
        bl = QVBoxLayout(badge)
        bl.setContentsMargins(2, 2, 2, 2)
        bl.setSpacing(0)
        for text in (src, "↓", dst):
            l = QLabel(text)
            l.setAlignment(Qt.AlignCenter)
            l.setStyleSheet(f"font-size: 9px; font-weight: bold; color: {color}; border: none; background: transparent;")
            bl.addWidget(l)
        hl.addWidget(badge, 0, Qt.AlignTop)

        txt = QVBoxLayout()
        txt.setSpacing(2)
        t_lbl = QLabel(title_txt)
        t_lbl.setStyleSheet("font-size: 13px; font-weight: bold; border: none; background: transparent;")
        d = QLabel(desc)
        d.setWordWrap(True)
        d.setStyleSheet("font-size: 11px; color: #64748b; border: none; background: transparent;")
        txt.addWidget(t_lbl)
        txt.addWidget(d)
        hl.addLayout(txt, 1)
        card.mousePressEvent = lambda _e, r=radio: r.setChecked(True)
        return card

    def _set_card_selected_state(self, card, selected):
        card.setProperty("selected", selected)
        card.style().unpolish(card)
        card.style().polish(card)

    def set_disks(self, disks):
        self._disks = disks
        self.disk_combo.blockSignals(True)
        self.disk_combo.clear()
        for idx, disk in enumerate(disks):
            self.disk_combo.addItem(f"Disk {idx} — {disk.model} ({disk.size_gb:.2f} GB)", disk.device)
        if not disks:
            self.disk_combo.addItem("No disks detected", "")
        self.disk_combo.blockSignals(False)
        self._refresh_target_preview()

    def set_pending_count(self, count: int):
        if "pending" in self._converter_stats:
            self._converter_stats["pending"].setText(f"{max(0, int(count))} Queued")

    def cleanup(self):
        if self._conv_worker is not None and self._conv_worker.isRunning():
            self._conv_worker.wait(800)

    def set_callbacks(self, queue_callback, preview_callback):
        self._queue_conversion_callback = queue_callback
        self._preview_conversion_callback = preview_callback

    def _selected_conversion(self):
        selected_btn = self._conversion_group.checkedId()
        return self._conversion_options.get(selected_btn, ("MBR", "GPT"))

    def _on_preview_clicked(self):
        src, dst = self._selected_conversion()
        disk_id = self.disk_combo.currentData() or self.disk_combo.currentText()
        if callable(self._preview_conversion_callback):
            self._preview_conversion_callback(disk_id, src, dst)

    def _on_queue_clicked(self):
        src, dst = self._selected_conversion()
        disk_id = self.disk_combo.currentData() or self.disk_combo.currentText()
        if callable(self._queue_conversion_callback):
            queued_count = self._queue_conversion_callback(disk_id, src, dst)
            if isinstance(queued_count, int):
                self._converter_stats["pending"].setText(f"{queued_count} Queued")

    def _on_convert_now_clicked(self):
        src, dst = self._selected_conversion()
        disk_id = self.disk_combo.currentData()
        if not disk_id:
            CustomMessageBox("No Disk Selected", "Select a target disk before converting.", self).exec_()
            return
        disk_obj = next((d for d in self._disks if d.device == disk_id), None)
        is_prot, prot_reason = DiskStateStore.get_instance().is_protected_target(disk_id)
        if is_prot:
            CustomMessageBox(
                "Protected System Drive",
                prot_reason or f"{disk_id} contains protected OS or boot partitions and cannot be converted in-place.",
                self,
            ).exec_()
            return
        confirm = ConfirmOperationDialog(
            "Confirm Conversion",
            f"Convert {disk_id} ({src} -> {dst}) now?",
            "This operation modifies disk metadata or partition tables directly.\nEnsure backups exist before continuing.",
            warning=True,
            parent=self,
        )
        if confirm.exec_() != QDialog.Accepted:
            return
        self.convert_now_btn.setEnabled(False)
        self.queue_btn.setEnabled(False)
        self.conv_prog_wrap.setVisible(True)
        self.conv_progress_bar.setValue(0)
        self.conv_status_lbl.setText(f"Converting {disk_id}: {src} -> {dst}...")

        self._conv_worker = _ConverterWorker(disk_id, src, dst, disk_obj=disk_obj, confirm_physical=True)
        self._conv_worker.progressUpdated.connect(self._on_conv_progress)
        self._conv_worker.finished.connect(lambda res, d=disk_id, s=src, t_dst=dst: self._on_conv_finished(d, s, t_dst, res))
        self._conv_worker.start()

    def _on_conv_progress(self, pct: int, step: str):
        self.conv_progress_bar.setValue(max(0, min(100, pct)))
        if step:
            self.conv_status_lbl.setText(f"{step} ({pct}%)")

    def _on_conv_finished(self, disk_id: str, src: str, dst: str, res: dict):
        self.convert_now_btn.setEnabled(True)
        self.queue_btn.setEnabled(True)
        ok = bool(res.get("success"))
        self.conv_progress_bar.setValue(100 if ok else 0)
        self.conv_status_lbl.setText(res.get("message", "Conversion complete."))
        self.conversionCompleted.emit(disk_id, src, dst, res)
        CustomMessageBox(
            "Conversion Complete" if ok else "Conversion Failed",
            res.get("message", ""),
            self,
        ).exec_()


class ToolkitPage(QWidget):
    """DiskMan Toolkit page with categorized utility cards."""
    toolLaunched = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._setup_ui()

    def _setup_ui(self):
        self.setObjectName("pageSurface")
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(12)

        title = QLabel("Toolkit")
        title.setStyleSheet("font-size: 17px; font-weight: bold;")
        root.addWidget(title)
        sub = QLabel("All-in-one utilities for disk diagnostics, recovery, optimization, and backup.")
        sub.setStyleSheet("font-size: 12px; color: #64748b;")
        root.addWidget(sub)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet("background: transparent;")
        inner = QWidget()
        inner.setObjectName("scrollContentSurface")
        vb = QVBoxLayout(inner)
        vb.setContentsMargins(0, 0, 4, 0)
        vb.setSpacing(14)

        sections = [
            ("Diagnostics & Health", "#2d7fea", [
                ("Surface Test", "Scan disk sectors for bad blocks.", "#2d7fea", "bad_sectors"),
                ("S.M.A.R.T. Health Check", "Inspect drive health attributes and temperature.", "#16a34a", "properties"),
                ("Filesystem Integrity Scan", "Check and repair NTFS/EXT4/FAT32 metadata.", "#7c3aed", "check_fs"),
                ("Disk Speed Test", "Benchmark sequential and random read/write speeds.", "#0891b2", "benchmark"),
            ]),
            ("Recovery & Repair", "#ea580c", [
                ("Partition Recovery", "Scan and restore deleted or lost partitions.", "#ea580c", "recovery"),
                ("Rebuild MBR", "Repair damaged Master Boot Record.", "#dc2626", "boot_manager"),
                ("Fix Boot Errors", "Resolve missing bootloader or BCD issues.", "#e11d48", "boot_manager"),
                ("Data Recovery Scan", "Deep scan for deleted files on formatted volumes.", "#059669", "search"),
            ]),
            ("Maintenance & Optimization", "#4b5563", [
                ("Secure Erase", "Permanently wipe data using DoD or zero-fill.", "#4b5563", "wipe_disk"),
                ("Defragment & Optimize", "Optimize HDD fragmentation or SSD TRIM.", "#2563eb", "defragment"),
                ("4K Alignment Check", "Verify SSD 4K sector alignment for peak speed.", "#9333ea", "properties"),
                ("Disk Cleanup", "Clean temporary junk files to reclaim free space.", "#15803d", "delete_partition"),
            ]),
            ("Clone & Backup", "#2d7fea", [
                ("OS Migration to SSD", "Migrate your OS installation to a new SSD.", "#2d7fea", "os_migration"),
                ("Disk Clone", "Full disk or partition clone wizard.", "#16a34a", "clone_disk"),
                ("Partition Backup", "Create an image backup of a partition.", "#d97706", "backup"),
                ("Create Bootable Media", "Build a WinPE or Linux rescue USB / ISO.", "#be123c", "boot_manager"),
            ]),
        ]

        for sec_title, accent, tools in sections:
            lbl = QLabel(sec_title)
            lbl.setStyleSheet(f"font-size: 13px; font-weight: bold; padding-left: 8px; border-left: 3px solid {accent};")
            vb.addWidget(lbl)
            grid = QHBoxLayout()
            grid.setSpacing(10)
            for t, d, c, ic in tools:
                grid.addWidget(self._tool_card(t, d, c, ic), 1)
            vb.addLayout(grid)

        vb.addStretch()
        scroll.setWidget(inner)
        root.addWidget(scroll, 1)

    def _tool_card(self, title, desc, color, icon_name):
        card = QFrame()
        card.setObjectName("dialogCard")
        card.setMinimumHeight(138)
        vb = QVBoxLayout(card)
        vb.setContentsMargins(12, 12, 12, 12)
        vb.setSpacing(8)

        top = QHBoxLayout()
        ic = QLabel()
        ic.setFixedSize(34, 34)
        ic.setAlignment(Qt.AlignCenter)
        ic.setPixmap(load_svg_icon(icon_name, color, 20).pixmap(20, 20))
        ic.setStyleSheet(f"background: {hex_to_rgba(color, 0.12)}; border-radius: 6px; border: none;")
        top.addWidget(ic)
        tl = QLabel(title)
        tl.setWordWrap(True)
        tl.setStyleSheet("font-size: 12px; font-weight: bold; border: none; background: transparent;")
        top.addWidget(tl, 1)
        vb.addLayout(top)

        dl = QLabel(desc)
        dl.setWordWrap(True)
        dl.setStyleSheet("font-size: 11px; color: #64748b; border: none; background: transparent;")
        vb.addWidget(dl)
        vb.addStretch()

        run_btn = QPushButton("Launch")
        run_btn.setFixedHeight(26)
        run_btn.setCursor(Qt.PointingHandCursor)
        run_btn.setStyleSheet(f"""
            QPushButton {{ background: {hex_to_rgba(color, 0.10)}; color: {color}; border: 1px solid {hex_to_rgba(color, 0.30)}; border-radius: 4px; font-size: 11px; font-weight: 600; }}
            QPushButton:hover {{ background: {color}; color: white; border-color: {color}; }}
        """)
        run_btn.clicked.connect(lambda: self.toolLaunched.emit(title))
        vb.addWidget(run_btn)
        return card


class MainWindow(QMainWindow):
    """Frameless DiskMan Partition Manager style main application window."""

    def __init__(self, safe_mode: bool = False, debug_mode: bool = False):
        super().__init__()
        self.safe_mode = safe_mode
        self.debug_mode = debug_mode
        self._drag_pos = None
        self.disk_manager = DiskManager()
        self.toolkit_service = ToolkitService(self.disk_manager)
        self.setWindowTitle("DiskMan Partition Manager")
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
        self.setMinimumSize(1020, 680)
        self.resize(1220, 760)
        self.setup_ui()

    def setup_ui(self):
        central_widget = QWidget()
        central_widget.setObjectName("framelessRoot")
        self.setCentralWidget(central_widget)

        outer_layout = QVBoxLayout(central_widget)
        outer_layout.setContentsMargins(1, 1, 1, 1)
        outer_layout.setSpacing(0)

        outer_layout.addWidget(self._create_title_bar())

        main_layout = QHBoxLayout()
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        sidebar = self.create_sidebar()

        self.stacked_widget = QStackedWidget()
        self.discovery_page = DiscoveryPage(self.disk_manager)
        self.partition_page = PartitionManagerPage(safe_mode=self.safe_mode, debug_mode=self.debug_mode)
        self.disk_clone_page = DiskClonePage(self.disk_manager)
        self.disk_converter_page = DiskConverterPage()
        self.recovery_page = PartitionRecoveryPage(self.disk_manager)
        self.bootable_page = BootableMediaPage()
        self.toolkit_page = ToolkitPage()
        self.performance_page = PerformancePage()
        self.tasks_page = TasksPage()
        self.settings_page = SettingsPage()

        # Wire interactions across pages
        self.partition_page.set_tasks_listener(self.tasks_page)
        self.partition_page.queueChanged.connect(self._on_queue_count_changed)
        self.partition_page.telemetryClicked.connect(self._open_disk_health_dialog)
        self.partition_page.operationsCompleted.connect(self._refresh_all_disk_pages)
        self.discovery_page.navigateRequested.connect(self._navigate_by_name)
        self.disk_clone_page.cloneQueued.connect(self._on_clone_wizard_queued)
        self.disk_clone_page.cloneCompleted.connect(self._on_direct_clone_completed)
        self.disk_converter_page.set_callbacks(self.queue_conversion, self.preview_conversion)
        self.disk_converter_page.set_disks(self.partition_page.disk_manager.get_physical_disks())
        self.disk_converter_page.conversionCompleted.connect(self._on_direct_conversion_completed)
        self.recovery_page.recoverQueued.connect(self._on_recovery_wizard_queued)
        self.bootable_page.mediaAction.connect(self._on_bootable_created)
        self.toolkit_page.toolLaunched.connect(self.on_toolkit_tool_launched)
        self.tasks_page.executeRequested.connect(self.partition_page.confirm_and_apply_operations)
        self.tasks_page.removeRequested.connect(self.partition_page.remove_queued_operation)
        self.tasks_page.clearQueueRequested.connect(self.partition_page.clear_queued_operations)

        self._pages = [
            ("Discovery", self.discovery_page),
            ("Partition Manager", self.partition_page),
            ("Disk Clone", self.disk_clone_page),
            ("Disk Converter", self.disk_converter_page),
            ("Partition Recovery", self.recovery_page),
            ("Bootable Media", self.bootable_page),
            ("Toolkit", self.toolkit_page),
            ("Performance", self.performance_page),
            ("Active Tasks", self.tasks_page),
            ("Settings", self.settings_page),
        ]
        for _, page in self._pages:
            self.stacked_widget.addWidget(page)

        main_layout.addWidget(sidebar)
        main_layout.addWidget(self.stacked_widget, 1)
        outer_layout.addLayout(main_layout, 1)

        self._settings_cb = self._on_settings_changed
        SettingsService.subscribe(self._settings_cb)
        self.apply_theme(SettingsService().get("theme", "Light (Default)"))

        # Default active page: Partition Manager (DiskMan Partition Manager view)
        self.change_page(1, self.partition_btn)

    def _on_settings_changed(self, settings: dict):
        theme_setting = settings.get("theme", "Light (Default)")
        self.apply_theme(theme_setting)
        self.partition_page._sync_settings(settings)
        self.performance_page._sync_settings(settings)
        self.partition_page.load_disks()
        self._refresh_all_disk_pages()

    def apply_theme(self, theme_setting: str = "Light (Default)"):
        apply_theme(self, theme_setting)
        for _, _, btn in getattr(self, "_nav_buttons", []):
            btn.update_style(theme_setting)
        self.partition_page.apply_theme(theme_setting)
        self.disk_clone_page.apply_theme(theme_setting)
        self.disk_converter_page.apply_theme(theme_setting)
        self.bootable_page.apply_theme(theme_setting)

    def closeEvent(self, event):
        if getattr(self, "_settings_cb", None):
            SettingsService.unsubscribe(self._settings_cb)
        for page in (
            getattr(self, "partition_page", None),
            getattr(self, "performance_page", None),
            getattr(self, "disk_clone_page", None),
            getattr(self, "disk_converter_page", None),
            getattr(self, "recovery_page", None),
            getattr(self, "bootable_page", None),
        ):
            if page is not None and hasattr(page, "cleanup"):
                page.cleanup()
        super().closeEvent(event)

    def _create_title_bar(self):
        """DiskMan frameless header bar."""
        bar = QFrame()
        bar.setObjectName("topTitleBar")
        bar.setFixedHeight(44)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(14, 0, 8, 0)
        layout.setSpacing(8)

        app_badge = QLabel()
        app_badge.setFixedSize(24, 24)
        app_badge.setAlignment(Qt.AlignCenter)
        app_badge.setPixmap(load_svg_icon("disk_management", "#ffffff", 15).pixmap(15, 15))
        app_badge.setStyleSheet("background: #2d7fea; border-radius: 5px; border: none;")
        layout.addWidget(app_badge)

        title_lbl = QLabel("DiskMan Partition Manager")
        title_lbl.setStyleSheet("font-size: 13px; font-weight: 600; border: none;")
        layout.addWidget(title_lbl)

        edition_badge = QLabel("Tech" if self.safe_mode else "Pro")
        edition_badge.setFixedHeight(19)
        edition_badge.setAlignment(Qt.AlignCenter)
        edition_badge.setStyleSheet("""
            background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6366f1, stop:1 #8b5cf6);
            color: #ffffff; border: none; border-radius: 4px;
            font-size: 10px; font-weight: bold; padding: 0 7px;
        """)
        layout.addWidget(edition_badge)
        layout.addStretch()

        self.header_pill_btn = QPushButton("Safe Mode" if self.safe_mode else "Ready")
        self.header_pill_btn.setFixedHeight(24)
        self.header_pill_btn.setCursor(Qt.PointingHandCursor)
        self.header_pill_btn.setIcon(load_svg_icon("info", "#ffffff", 12))
        self.header_pill_btn.setStyleSheet("""
            QPushButton {
                background: #f59e0b; color: white; border: none;
                border-radius: 12px; font-size: 11px; font-weight: bold; padding: 0 10px;
            }
            QPushButton:hover { background: #d97706; }
        """)
        self.header_pill_btn.clicked.connect(self._on_header_pill_clicked)
        layout.addWidget(self.header_pill_btn)

        for icon_name, tip, target_name in [
            ("tasks", "Active Tasks Queue", "Active Tasks"),
            ("bell", "System Discovery & Alerts", "Discovery"),
            ("menu_box", "Settings & Preferences", "Settings"),
        ]:
            ub = QPushButton()
            ub.setFixedSize(28, 28)
            ub.setToolTip(tip)
            ub.setCursor(Qt.PointingHandCursor)
            ub.setIcon(load_svg_icon(icon_name, "#64748b", 15))
            ub.setStyleSheet("QPushButton { background: transparent; border: none; border-radius: 4px; } QPushButton:hover { background: rgba(148, 163, 184, 0.16); }")
            ub.clicked.connect(lambda _, n=target_name: self._navigate_by_name(n))
            layout.addWidget(ub)

        vdiv = QFrame()
        vdiv.setFixedSize(1, 18)
        vdiv.setStyleSheet("background: #94a3b8; border: none;")
        layout.addWidget(vdiv)

        win_btn_style = """
            QPushButton {
                background: transparent; border: none; border-radius: 4px;
                color: #64748b; font-size: 13px; font-weight: bold;
            }
            QPushButton:hover { background: rgba(148, 163, 184, 0.18); }
        """
        min_btn = QPushButton("—")
        min_btn.setFixedSize(32, 28)
        min_btn.setStyleSheet(win_btn_style)
        min_btn.clicked.connect(self.showMinimized)

        self._max_btn = QPushButton("□")
        self._max_btn.setFixedSize(32, 28)
        self._max_btn.setStyleSheet(win_btn_style)
        self._max_btn.clicked.connect(self._toggle_maximize)

        close_btn = QPushButton("✕")
        close_btn.setFixedSize(32, 28)
        close_btn.setStyleSheet("""
            QPushButton {
                background: transparent; border: none; border-radius: 4px;
                color: #64748b; font-size: 13px; font-weight: bold;
            }
            QPushButton:hover { background: #e81123; color: white; }
        """)
        close_btn.clicked.connect(self.close)

        layout.addWidget(min_btn)
        layout.addWidget(self._max_btn)
        layout.addWidget(close_btn)

        bar.mousePressEvent = self._title_mouse_press
        bar.mouseMoveEvent = self._title_mouse_move
        bar.mouseReleaseEvent = self._title_mouse_release
        bar.mouseDoubleClickEvent = self._title_double_click
        return bar

    def create_sidebar(self):
        """DiskMan left navigation sidebar."""
        sidebar = QWidget()
        sidebar.setObjectName("leftSidebar")
        sidebar.setFixedWidth(190)

        sl = QVBoxLayout(sidebar)
        sl.setContentsMargins(10, 12, 10, 12)
        sl.setSpacing(4)

        self.discovery_btn = SidebarButton("Discovery", icon_name="search", show_dot=True)
        self.partition_btn = SidebarButton("Partition Manager", icon_name="disk_management", selected=True)
        self.clone_btn = SidebarButton("Disk Clone", icon_name="clone_disk")
        self.converter_btn = SidebarButton("Disk Converter", icon_name="disk_converter")
        self.recovery_btn = SidebarButton("Partition Recovery", icon_name="recovery")
        self.bootable_btn = SidebarButton("Bootable Media", icon_name="boot_manager")
        self.toolkit_btn = SidebarButton("Toolkit", icon_name="toolkit")

        self.performance_btn = SidebarButton("Performance", icon_name="performance")
        self.tasks_btn = SidebarButton("Active Tasks", icon_name="tasks")
        self.settings_btn = SidebarButton("Settings", icon_name="settings")

        self._nav_buttons = [
            ("Discovery", 0, self.discovery_btn),
            ("Partition Manager", 1, self.partition_btn),
            ("Disk Clone", 2, self.clone_btn),
            ("Disk Converter", 3, self.converter_btn),
            ("Partition Recovery", 4, self.recovery_btn),
            ("Bootable Media", 5, self.bootable_btn),
            ("Toolkit", 6, self.toolkit_btn),
            ("Performance", 7, self.performance_btn),
            ("Active Tasks", 8, self.tasks_btn),
            ("Settings", 9, self.settings_btn),
        ]

        for idx, (_, page_idx, btn) in enumerate(self._nav_buttons):
            if idx == 7:
                sl.addStretch()
                sep = QFrame()
                sep.setFixedHeight(1)
                sep.setStyleSheet("background: #e5e9f0; border: none;")
                sl.addWidget(sep)
                sl.addSpacing(4)
            btn.clicked.connect(lambda _, pi=page_idx, b=btn: self.change_page(pi, b))
            sl.addWidget(btn)

        return sidebar

    def change_page(self, index, button):
        self.stacked_widget.setCurrentIndex(index)
        for _, _, btn in self._nav_buttons:
            btn.setChecked(btn == button)
            btn.update_style()
        if index == 0:
            self.discovery_page.reload_summary()
        elif index == 2:
            self.disk_clone_page.refresh_disks()
        elif index == 3:
            self.disk_converter_page.set_disks(self.partition_page.disk_manager.get_physical_disks())
        elif index == 4:
            self.recovery_page.refresh_disks()

    def _refresh_all_disk_pages(self):
        self.discovery_page.reload_summary()
        self.disk_clone_page.refresh_disks()
        self.disk_converter_page.set_disks(self.partition_page.disk_manager.get_physical_disks())
        self.recovery_page.refresh_disks()

    def _navigate_by_name(self, name: str):
        for nav_name, page_idx, btn in self._nav_buttons:
            if nav_name == name:
                self.change_page(page_idx, btn)
                return

    def _on_queue_count_changed(self, count: int):
        self.tasks_btn.set_badge_count(count)
        if hasattr(self, "disk_converter_page"):
            self.disk_converter_page.set_pending_count(count)
        if count > 0:
            self.header_pill_btn.setText(f"Execute {count} Task(s)")
            self.header_pill_btn.setStyleSheet("""
                QPushButton {
                    background: #2d7fea; color: white; border: none;
                    border-radius: 13px; font-size: 11px; font-weight: bold; padding: 0 12px;
                }
                QPushButton:hover { background: #1d6fd8; }
            """)
        else:
            self.header_pill_btn.setText("Safe Mode" if self.safe_mode else "Pro Tools")
            self.header_pill_btn.setStyleSheet("""
                QPushButton {
                    background: #f59e0b; color: white; border: none;
                    border-radius: 13px; font-size: 11px; font-weight: bold; padding: 0 12px;
                }
                QPushButton:hover { background: #d97706; }
            """)

    def _on_header_pill_clicked(self):
        if self.partition_page.partition_service.get_pending_operations_count() > 0:
            self.partition_page.confirm_and_apply_operations()
        else:
            self._navigate_by_name("Discovery")

    def _on_clone_wizard_queued(self, mode: str, src_disk: str, dst_disk: str, params: dict):
        if src_disk == dst_disk:
            CustomMessageBox("Invalid Target", "Source and target disks must be different.", self).exec_()
            return
        op_name = "Clone Disk" if mode != "Clone Partition" else "Clone Partition"
        self.partition_page.add_disk_operation(op_name, src_disk, params)
        self._navigate_by_name("Active Tasks")

    def _on_direct_clone_completed(self, src_dev: str, dst_dev: str, result: dict):
        self.tasks_page.record_history(
            datetime.now().strftime("%Y-%m-%d %H:%M"),
            "Disk Clone",
            f"{src_dev} -> {dst_dev}",
            "Completed",
            bool(result.get("success")),
            str(result.get("message", "")),
        )
        self.partition_page.load_disks()
        self._refresh_all_disk_pages()

    def _on_direct_conversion_completed(self, disk_id: str, src: str, dst: str, result: dict):
        self.tasks_page.record_history(
            datetime.now().strftime("%Y-%m-%d %H:%M"),
            f"Convert {src} -> {dst}",
            disk_id,
            "Completed",
            bool(result.get("success")),
            str(result.get("message", "")),
        )
        self.partition_page.load_disks()
        self._refresh_all_disk_pages()

    def _on_recovery_wizard_queued(self, disk_dev: str, scan_type: str):
        self.partition_page.add_disk_operation("Recover Partition", disk_dev, {"scan_type": scan_type})
        self._navigate_by_name("Active Tasks")

    def _on_bootable_created(self, media_type: str, target: str):
        self.tasks_page.record_history(
            datetime.now().strftime("%Y-%m-%d %H:%M"),
            f"Bootable Media ({media_type})",
            target,
            "Completed",
            True,
            f"Created rescue image at {target}",
        )

    def _open_disk_health_dialog(self):
        disks = self.partition_page._disks or self.disk_manager.get_physical_disks()
        DiskHealthDialog(
            disks=disks,
            initial_disk_device=self.partition_page.selected_disk_device,
            performance_service=self.performance_page.performance_service,
            parent=self,
        ).exec_()

    def on_toolkit_tool_launched(self, tool_name):
        if tool_name == "Disk Speed Test":
            self._navigate_by_name("Performance")
            return
        if tool_name == "S.M.A.R.T. Health Check":
            self._open_disk_health_dialog()
            return
        if tool_name == "Partition Recovery":
            self._navigate_by_name("Partition Recovery")
            return
        if tool_name in {"Disk Clone", "OS Migration to SSD"}:
            self._navigate_by_name("Disk Clone")
            return
        if tool_name == "Create Bootable Media":
            self._navigate_by_name("Bootable Media")
            return

        # Execute interactive Toolkit tools directly via frameless progress modal
        disks = self.partition_page._disks or self.disk_manager.get_physical_disks()
        dlg = ToolkitExecutionDialog(tool_name, self.toolkit_service, disks, parent=self)
        dlg.toolCompleted.connect(
            lambda t, tid, res: self.tasks_page.record_history(
                datetime.now().strftime("%Y-%m-%d %H:%M"),
                t,
                tid,
                "Completed",
                bool(res.get("success")),
                str(res.get("message", "")),
            )
        )
        dlg.exec_()
        self.partition_page.load_disks()
        self._refresh_all_disk_pages()

    def preview_conversion(self, disk_id: str, source_type: str, target_type: str):
        if not disk_id:
            CustomMessageBox("No Disk Selected", "Select a disk before previewing conversion.", self).exec_()
            return
        CustomMessageBox(
            "Conversion Preview",
            f"Planned conversion for {disk_id}:\n{source_type} -> {target_type}\n\n"
            "This change will be queued and executed only after confirmation.",
            self,
        ).exec_()

    def queue_conversion(self, disk_id: str, source_type: str, target_type: str) -> int:
        if not disk_id:
            CustomMessageBox("No Disk Selected", "Select a disk before queuing conversion.", self).exec_()
            return self.partition_page.partition_service.get_pending_operations_count()
        self.partition_page.add_disk_operation(
            "Convert Disk",
            disk_id,
            {
                "source_partition_type": source_type.lower(),
                "target_partition_type": target_type.lower(),
            }
        )
        return self.partition_page.partition_service.get_pending_operations_count()

    def _toggle_maximize(self):
        if self.isMaximized():
            self.showNormal()
            self._max_btn.setText("□")
        else:
            self.showMaximized()
            self._max_btn.setText("❐")

    def _title_mouse_press(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_pos = event.globalPos() - self.frameGeometry().topLeft()
            event.accept()

    def _title_mouse_move(self, event):
        if self._drag_pos is not None and event.buttons() == Qt.LeftButton and not self.isMaximized():
            self.move(event.globalPos() - self._drag_pos)
            event.accept()

    def _title_mouse_release(self, event):
        self._drag_pos = None
        event.accept()

    def _title_double_click(self, event):
        if event.button() == Qt.LeftButton:
            self._toggle_maximize()
            event.accept()


def main():
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()