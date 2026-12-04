import sys
from PyQt5.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QLabel,
    QFrame,
    QScrollArea,
    QStatusBar,
    QTabWidget,
    QGroupBox,
)
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont

from core.settings_service import SettingsService
from ui.disk_utils import DiskManager
from ui.main_window import SidebarButton, OperationButton
from ui.theme import apply_theme
from ui.widgets.dialogs import CustomMessageBox
from ui.widgets.diskman_pages import DiskManDiskCard, DiskManPartitionBlock


class DiskManagerDemo(QMainWindow):
    """Interactive widget showcase backed by live DiskManager discovery (zero hardcoded mocks)."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("DiskMan - UI Component Showcase")
        self.setMinimumSize(1100, 750)
        self.disk_manager = DiskManager()
        self.disks = self.disk_manager.get_physical_disks()
        apply_theme(self, SettingsService().get("theme", "Light (Default)"))
        self.setup_ui()

    def setup_ui(self):
        central_widget = QWidget()
        self.setCentralWidget(central_widget)

        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        self.tab_widget = QTabWidget()
        self.tab_widget.setTabPosition(QTabWidget.North)
        self.tab_widget.addTab(self._create_main_ui_demo(), "Live Disk Layout")
        self.tab_widget.addTab(self._create_widget_test_page(), "Component Gallery")
        main_layout.addWidget(self.tab_widget)

    def _create_main_ui_demo(self):
        widget = QWidget()
        main_layout = QHBoxLayout(widget)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        sidebar = self._create_sidebar()
        main_layout.addWidget(sidebar)

        content_area = QWidget()
        content_layout = QVBoxLayout(content_area)
        content_layout.setContentsMargins(20, 20, 20, 20)
        content_layout.setSpacing(20)

        header_layout = QHBoxLayout()
        title_label = QLabel("Disk Management")
        title_label.setFont(QFont("Arial", 20, QFont.Bold))
        header_layout.addWidget(title_label)
        header_layout.addStretch()

        refresh_btn = QPushButton("Refresh")
        refresh_btn.setFixedSize(100, 35)
        refresh_btn.clicked.connect(self._reload_disks)
        header_layout.addWidget(refresh_btn)

        apply_btn = QPushButton("Apply (0) Operations")
        apply_btn.setFixedSize(160, 35)
        apply_btn.setStyleSheet(
            "QPushButton { background-color: #2d7fea; color: white; border-radius: 6px; font-weight: bold; }"
        )
        header_layout.addWidget(apply_btn)
        content_layout.addLayout(header_layout)

        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QFrame.NoFrame)

        scroll_content = QWidget()
        self.disk_list_layout = QVBoxLayout(scroll_content)
        self.disk_list_layout.setSpacing(16)
        self._populate_cards()
        scroll_area.setWidget(scroll_content)

        middle_layout = QHBoxLayout()
        middle_layout.addWidget(scroll_area, 3)
        middle_layout.addWidget(self._create_ops_sidebar(), 1)
        content_layout.addLayout(middle_layout)

        self.status_bar = QStatusBar()
        self.status_bar.showMessage(f"Discovered {len(self.disks)} disk(s)")
        content_layout.addWidget(self.status_bar)

        main_layout.addWidget(content_area)
        return widget

    def _populate_cards(self):
        while self.disk_list_layout.count():
            item = self.disk_list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for idx, disk_info in enumerate(self.disks):
            card = DiskManDiskCard(disk_info, disk_index=idx)
            self.disk_list_layout.addWidget(card)
        self.disk_list_layout.addStretch()

    def _reload_disks(self):
        self.disks = self.disk_manager.refresh_disk_list()
        self._populate_cards()
        self.status_bar.showMessage(f"Refreshed {len(self.disks)} disk(s)")

    def _create_sidebar(self):
        sidebar = QFrame()
        sidebar.setFixedWidth(220)
        sidebar.setObjectName("leftSidebar")
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(15, 20, 15, 20)
        layout.setSpacing(10)

        logo_layout = QHBoxLayout()
        logo_icon = QLabel("DM")
        logo_icon.setFixedSize(36, 36)
        logo_icon.setAlignment(Qt.AlignCenter)
        logo_icon.setStyleSheet(
            "background-color: #2d7fea; color: white; border-radius: 18px; font-weight: bold; font-size: 16px;"
        )
        logo_text = QLabel("DiskMan")
        logo_text.setFont(QFont("Arial", 16, QFont.Bold))
        logo_layout.addWidget(logo_icon)
        logo_layout.addWidget(logo_text)
        layout.addLayout(logo_layout)
        layout.addSpacing(24)

        nav_buttons = [
            ("Disk Management", "disk_management", True),
            ("Performance", "performance", False),
            ("Active Tasks", "tasks", False),
            ("Disk Converter", "disk_converter", False),
            ("Toolkit", "toolkit", False),
            ("Settings", "settings", False),
        ]
        for text, icon, selected in nav_buttons:
            btn = SidebarButton(text, icon_name=icon, selected=selected)
            btn.clicked.connect(lambda checked, nav_name=text: self._show_operation_feedback(f"Navigate to {nav_name}"))
            layout.addWidget(btn)

        layout.addStretch()
        return sidebar

    def _create_widget_test_page(self):
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QFrame.NoFrame)

        scroll_content = QWidget()
        main_layout = QVBoxLayout(scroll_content)
        main_layout.setContentsMargins(30, 30, 30, 30)
        main_layout.setSpacing(24)

        title = QLabel("Component Gallery")
        title.setFont(QFont("Arial", 22, QFont.Bold))
        main_layout.addWidget(title)

        op_group = QGroupBox("OperationButton Showcase")
        op_layout = QHBoxLayout(op_group)
        for icon in ["clone_disk", "resize_partition", "delete_partition", "format_partition", "check_fs"]:
            btn = OperationButton(icon.replace("_", " ").title(), icon_name=icon)
            btn.setEnabled(True)
            btn.clicked.connect(lambda checked, op_name=icon.replace("_", " ").title(): self._show_operation_feedback(op_name))
            op_layout.addWidget(btn)
        main_layout.addWidget(op_group)

        part_group = QGroupBox("DiskManPartitionBlock Showcase (from Live Partitions)")
        part_layout = QHBoxLayout(part_group)
        sample_parts = self.disks[0].partitions[:3] if self.disks and self.disks[0].partitions else [
            {"device": "Unallocated", "label": "Unallocated", "file_system": "N/A", "total": 10 * 1024**3, "used": 0, "type": "Unallocated"}
        ]
        for p in sample_parts:
            blk = DiskManPartitionBlock(p)
            blk.setFixedHeight(74)
            part_layout.addWidget(blk)
        main_layout.addWidget(part_group)
        main_layout.addStretch()
        scroll_area.setWidget(scroll_content)
        return scroll_area

    def _show_operation_feedback(self, operation_name):
        CustomMessageBox(
            f"{operation_name} Action",
            f"{operation_name} was triggered cleanly in DiskMan UI Showcase.",
            self,
        ).exec_()

    def _create_ops_sidebar(self):
        sidebar = QFrame()
        sidebar.setObjectName("rightOpsSidebar")
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(15, 20, 15, 20)
        layout.setSpacing(12)

        title = QLabel("Operations")
        title.setFont(QFont("Arial", 14, QFont.Bold))
        layout.addWidget(title)

        ops = [
            ("Clone/Migrate", "clone_disk"),
            ("Resize/Move", "resize_partition"),
            ("Delete", "delete_partition"),
            ("Format", "format_partition"),
            ("Change Label", "drive_letter"),
            ("Check FS", "check_fs"),
        ]
        for text, icon in ops:
            btn = OperationButton(text, icon_name=icon)
            btn.setEnabled(True)
            btn.clicked.connect(lambda checked, op_name=text: self._show_operation_feedback(op_name))
            layout.addWidget(btn)

        layout.addStretch()
        return sidebar


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    demo = DiskManagerDemo()
    demo.show()
    sys.exit(app.exec_())
