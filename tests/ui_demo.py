import sys
import os
from PyQt5.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, 
                            QHBoxLayout, QPushButton, QLabel, QFrame, 
                            QScrollArea, QStackedWidget, QProgressBar, QStatusBar,
                            QTabWidget, QGroupBox)
from PyQt5.QtCore import Qt, QSize, pyqtSignal
from PyQt5.QtGui import QIcon, QFont, QColor, QPainter, QBrush

# Reuse components from the existing main_window to ensure the demo is realistic
from ui.main_window import SidebarButton, OperationButton, DiskInfoWidget, DiskPartition
from ui.disk_utils import DiskInfo

class DiskManagerDemo(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("DiskMan - UI Frontend Demo")
        self.setMinimumSize(1100, 750)
        
        # Initialize mock data for demonstration
        self.mock_disks = self._create_mock_disks()
        
        self.setup_ui()
        
    def _create_mock_disks(self):
        """Create mock disk data for the demo."""
        disk0 = DiskInfo(
            device="Disk 0",
            name="Samsung SSD 980 PRO 1TB",
            size_bytes=1000204886016,
            disk_type="SSD",
            status="Healthy",
            partitions=[
                {
                    'device': 'C:',
                    'label': 'Windows',
                    'file_system': 'NTFS',
                    'total': 450 * 1024**3,
                    'used': 120 * 1024**3,
                    'free': 330 * 1024**3,
                    'type': 'Primary',
                    'system': True
                },
                {
                    'device': 'D:',
                    'label': 'Projects',
                    'file_system': 'NTFS',
                    'total': 481 * 1024**3,
                    'used': 200 * 1024**3,
                    'free': 281 * 1024**3,
                    'type': 'Primary',
                    'system': False
                }
            ]
        )
        
        disk1 = DiskInfo(
            device="Disk 1",
            name="Seagate BarraCuda 2TB",
            size_bytes=2000398934016,
            disk_type="HDD",
            status="Healthy",
            partitions=[
                {
                    'device': 'E:',
                    'label': 'Games',
                    'file_system': 'NTFS',
                    'total': 1200 * 1024**3,
                    'used': 800 * 1024**3,
                    'free': 400 * 1024**3,
                    'type': 'Primary',
                    'system': False
                },
                {
                    'device': 'Unallocated',
                    'label': 'Unallocated',
                    'file_system': 'N/A',
                    'total': 663 * 1024**3,
                    'used': 0,
                    'free': 663 * 1024**3,
                    'type': 'Unallocated',
                    'system': False
                }
            ]
        )
        
        return [disk0, disk1]

    def setup_ui(self):
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        
        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)
        
        # Create tab widget for different demo sections
        self.tab_widget = QTabWidget()
        self.tab_widget.setTabPosition(QTabWidget.North)
        
        # Tab 1: Main UI Demo (existing functionality)
        main_ui_widget = self._create_main_ui_demo()
        self.tab_widget.addTab(main_ui_widget, "Main UI Demo")
        
        # Tab 2: Widget Testing
        widget_test_widget = self._create_widget_test_page()
        self.tab_widget.addTab(widget_test_widget, "Widget Testing")
        
        main_layout.addWidget(self.tab_widget)
    
    def _create_main_ui_demo(self):
        """Create the original main UI demo."""
        widget = QWidget()
        main_layout = QHBoxLayout(widget)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)
        
        # 1. Sidebar
        sidebar = self._create_sidebar()
        main_layout.addWidget(sidebar)
        
        # 2. Main Content Area
        content_area = QWidget()
        content_layout = QVBoxLayout(content_area)
        content_layout.setContentsMargins(20, 20, 20, 20)
        content_layout.setSpacing(20)
        
        # Header
        header_layout = QHBoxLayout()
        title_label = QLabel("Disk Management")
        title_label.setFont(QFont("Arial", 20, QFont.Bold))
        header_layout.addWidget(title_label)
        header_layout.addStretch()
        
        refresh_btn = QPushButton("Refresh")
        refresh_btn.setFixedSize(100, 35)
        refresh_btn.setStyleSheet("""
            QPushButton {
                background-color: #ffffff;
                border: 1px solid #d0d0d0;
                border-radius: 6px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #f8f8f8; }
        """)
        header_layout.addWidget(refresh_btn)
        
        apply_btn = QPushButton("Apply (0) Operations")
        apply_btn.setFixedSize(160, 35)
        apply_btn.setStyleSheet("""
            QPushButton {
                background-color: #2d7fea;
                color: white;
                border-radius: 6px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #1a6fd9; }
        """)
        header_layout.addWidget(apply_btn)
        
        content_layout.addLayout(header_layout)
        
        # Disk List Section
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QFrame.NoFrame)
        
        scroll_content = QWidget()
        scroll_layout = QVBoxLayout(scroll_content)
        scroll_layout.setSpacing(20)
        
        for disk_info in self.mock_disks:
            disk_widget = DiskInfoWidget(disk_info)
            scroll_layout.addWidget(disk_widget)
            
        scroll_layout.addStretch()
        scroll_area.setWidget(scroll_content)
        
        # Layout with Sidebar Operations
        middle_layout = QHBoxLayout()
        middle_layout.addWidget(scroll_area, 3)
        
        # Operations Sidebar (Right)
        ops_sidebar = self._create_ops_sidebar()
        middle_layout.addWidget(ops_sidebar, 1)
        
        content_layout.addLayout(middle_layout)
        
        # Status Bar
        self.status_bar = QStatusBar()
        self.status_bar.showMessage("Ready")
        content_layout.addWidget(self.status_bar)
        
        main_layout.addWidget(content_area)
        
        return widget

    def _create_sidebar(self):
        sidebar = QFrame()
        sidebar.setFixedWidth(220)
        sidebar.setStyleSheet("background-color: #f6f7f9; border-right: 1px solid #e0e0e0;")
        
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(15, 20, 15, 20)
        layout.setSpacing(10)
        
        # Logo
        logo_layout = QHBoxLayout()
        logo_icon = QLabel("DM")
        logo_icon.setFixedSize(36, 36)
        logo_icon.setAlignment(Qt.AlignCenter)
        logo_icon.setStyleSheet("""
            background-color: #2d7fea;
            color: white;
            border-radius: 18px;
            font-weight: bold;
            font-size: 16px;
        """)
        logo_text = QLabel("DiskMan")
        logo_text.setFont(QFont("Arial", 16, QFont.Bold))
        logo_layout.addWidget(logo_icon)
        logo_layout.addWidget(logo_text)
        layout.addLayout(logo_layout)
        layout.addSpacing(30)
        
        # Navigation
        nav_buttons = [
            ("Disk Management", "disk_management", True),
            ("Performance", "performance", False),
            ("Active Tasks", "tasks", False),
            ("Disk Converter", "disk_converter", False),
            ("Toolkit", "toolkit", False),
            ("Settings", "settings", False)
        ]
        
        for text, icon, selected in nav_buttons:
            btn = SidebarButton(text, icon_name=icon, selected=selected)
            btn.clicked.connect(lambda checked, nav_name=text: self._show_operation_feedback(f"Navigate to {nav_name}"))
            layout.addWidget(btn)
            
        layout.addStretch()
        
        # User info
        user_info = QFrame()
        user_info.setFixedHeight(60)
        user_info.setStyleSheet("background-color: white; border-radius: 10px; border: 1px solid #e0e0e0;")
        user_layout = QHBoxLayout(user_info)
        user_avatar = QLabel("A")
        user_avatar.setFixedSize(36, 36)
        user_avatar.setAlignment(Qt.AlignCenter)
        user_avatar.setStyleSheet("background-color: #e7f1fd; color: #2d7fea; border-radius: 18px; font-weight: bold;")
        user_name = QLabel("Administrator")
        user_name.setFont(QFont("Arial", 10, QFont.Bold))
        user_layout.addWidget(user_avatar)
        user_layout.addWidget(user_name)
        layout.addWidget(user_info)
        
        return sidebar

    def _create_widget_test_page(self):
        """Create a comprehensive widget testing page."""
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QFrame.NoFrame)
        
        scroll_content = QWidget()
        main_layout = QVBoxLayout(scroll_content)
        main_layout.setContentsMargins(30, 30, 30, 30)
        main_layout.setSpacing(30)
        
        # Title
        title = QLabel("Widget Testing")
        title.setFont(QFont("Arial", 24, QFont.Bold))
        main_layout.addWidget(title)
        
        # SidebarButton Testing Section
        sidebar_group = QGroupBox("SidebarButton Tests")
        sidebar_group.setStyleSheet("QGroupBox { font-weight: bold; font-size: 14px; margin-top: 10px; }")
        sidebar_layout = QVBoxLayout(sidebar_group)
        
        # Test 1: Selected vs Unselected
        test1_layout = QHBoxLayout()
        test1_label = QLabel("Selected/Unselected:")
        test1_label.setFont(QFont("Arial", 12, QFont.Bold))
        test1_layout.addWidget(test1_label)
        
        btn_selected = SidebarButton("Disk Management", icon_name="disk_management", selected=True)
        btn_selected.clicked.connect(lambda: self._show_operation_feedback("Disk Management (Selected)"))
        btn_unselected = SidebarButton("Performance", icon_name="performance", selected=False)
        btn_unselected.clicked.connect(lambda: self._show_operation_feedback("Performance (Unselected)"))
        test1_layout.addWidget(btn_selected)
        test1_layout.addWidget(btn_unselected)
        test1_layout.addStretch()
        sidebar_layout.addLayout(test1_layout)
        
        # Test 2: Different Colors
        test2_layout = QHBoxLayout()
        test2_label = QLabel("Different Colors:")
        test2_label.setFont(QFont("Arial", 12, QFont.Bold))
        test2_layout.addWidget(test2_label)
        
        btn_blue = SidebarButton("Blue", icon_name="settings", icon_color="#2d7fea", selected=False)
        btn_blue.clicked.connect(lambda: self._show_operation_feedback("Blue Button"))
        btn_green = SidebarButton("Green", icon_name="settings", icon_color="#4caf50", selected=False)
        btn_green.clicked.connect(lambda: self._show_operation_feedback("Green Button"))
        btn_orange = SidebarButton("Orange", icon_name="settings", icon_color="#ff9800", selected=False)
        btn_orange.clicked.connect(lambda: self._show_operation_feedback("Orange Button"))
        test2_layout.addWidget(btn_blue)
        test2_layout.addWidget(btn_green)
        test2_layout.addWidget(btn_orange)
        test2_layout.addStretch()
        sidebar_layout.addLayout(test2_layout)
        
        # Test 3: All Icons
        test3_label = QLabel("All Sidebar Icons:")
        test3_label.setFont(QFont("Arial", 12, QFont.Bold))
        sidebar_layout.addWidget(test3_label)
        
        test3_layout = QHBoxLayout()
        for icon in ["disk_management", "performance", "tasks", "disk_converter", "toolkit", "settings"]:
            btn = SidebarButton(icon.replace("_", " ").title(), icon_name=icon, selected=False)
            btn.clicked.connect(lambda checked, icon_name=icon.replace("_", " ").title(): self._show_operation_feedback(icon_name))
            test3_layout.addWidget(btn)
        sidebar_layout.addLayout(test3_layout)
        
        main_layout.addWidget(sidebar_group)
        
        # OperationButton Testing Section
        op_group = QGroupBox("OperationButton Tests")
        op_group.setStyleSheet("QGroupBox { font-weight: bold; font-size: 14px; margin-top: 10px; }")
        op_layout = QVBoxLayout(op_group)
        
        # Test 1: Enabled vs Disabled
        op_test1_layout = QHBoxLayout()
        op_test1_label = QLabel("Enabled/Disabled:")
        op_test1_label.setFont(QFont("Arial", 12, QFont.Bold))
        op_test1_layout.addWidget(op_test1_label)
        
        btn_enabled = OperationButton("Clone", icon_name="clone_disk")
        btn_enabled.setEnabled(True)
        btn_enabled.clicked.connect(lambda: self._show_operation_feedback("Clone"))
        btn_disabled = OperationButton("Delete", icon_name="delete_partition")
        btn_disabled.setEnabled(False)
        btn_disabled.clicked.connect(lambda: self._show_operation_feedback("Delete"))
        op_test1_layout.addWidget(btn_enabled)
        op_test1_layout.addWidget(btn_disabled)
        op_test1_layout.addStretch()
        op_layout.addLayout(op_test1_layout)
        
        # Test 2: All Operation Icons
        op_test2_label = QLabel("All Operation Icons:")
        op_test2_label.setFont(QFont("Arial", 12, QFont.Bold))
        op_layout.addWidget(op_test2_label)
        
        op_test2_layout = QHBoxLayout()
        op_icons = ["clone_disk", "resize_partition", "delete_partition", "format_partition", 
                    "drive_letter", "check_fs", "defragment", "backup", "restore", "wipe_disk"]
        for icon in op_icons:
            btn = OperationButton(icon.replace("_", " ").title(), icon_name=icon)
            btn.setEnabled(True)
            btn.clicked.connect(lambda checked, op_name=icon.replace("_", " ").title(): self._show_operation_feedback(op_name))
            op_test2_layout.addWidget(btn)
        op_layout.addLayout(op_test2_layout)
        
        main_layout.addWidget(op_group)
        
        # DiskPartition Testing Section
        partition_group = QGroupBox("DiskPartition Tests")
        partition_group.setStyleSheet("QGroupBox { font-weight: bold; font-size: 14px; margin-top: 10px; }")
        partition_layout = QVBoxLayout(partition_group)
        
        # Test 1: Different Partition Types
        part_test1_label = QLabel("Different Partition Types:")
        part_test1_label.setFont(QFont("Arial", 12, QFont.Bold))
        partition_layout.addWidget(part_test1_label)
        
        part_test1_layout = QHBoxLayout()
        
        # System partition
        part_system = DiskPartition(
            label="Windows", 
            part_type="Primary", 
            total_size_gb=100, 
            used_size_gb=50, 
            system=True,
            color="#5a9bd5"
        )
        part_system.setFixedHeight(60)
        part_system.clicked.connect(lambda label, ptype: self._show_operation_feedback(f"System Partition: {label}"))
        part_test1_layout.addWidget(part_system)
        
        # Normal partition
        part_normal = DiskPartition(
            label="Data", 
            part_type="Primary", 
            total_size_gb=200, 
            used_size_gb=100, 
            system=False,
            color="#6292ea"
        )
        part_normal.setFixedHeight(60)
        part_normal.clicked.connect(lambda label, ptype: self._show_operation_feedback(f"Normal Partition: {label}"))
        part_test1_layout.addWidget(part_normal)
        
        # Unallocated space
        part_unallocated = DiskPartition(
            label="Unallocated", 
            part_type="Unallocated", 
            total_size_gb=50, 
            used_size_gb=0, 
            system=False,
            color="#e0e0e0"
        )
        part_unallocated.setFixedHeight(60)
        part_unallocated.clicked.connect(lambda label, ptype: self._show_operation_feedback(f"Unallocated Space"))
        part_test1_layout.addWidget(part_unallocated)
        
        partition_layout.addLayout(part_test1_layout)
        
        # Test 2: Selected State
        part_test2_label = QLabel("Selected State:")
        part_test2_label.setFont(QFont("Arial", 12, QFont.Bold))
        partition_layout.addWidget(part_test2_label)
        
        part_test2_layout = QHBoxLayout()
        
        part_selected = DiskPartition(
            label="Games", 
            part_type="Primary", 
            total_size_gb=300, 
            used_size_gb=200, 
            system=False,
            color="#fb5656"
        )
        part_selected.setFixedHeight(60)
        part_selected.set_selected(True)
        part_selected.clicked.connect(lambda label, ptype: self._show_operation_feedback(f"Selected Partition: {label}"))
        part_test2_layout.addWidget(part_selected)
        
        partition_layout.addLayout(part_test2_layout)
        
        main_layout.addWidget(partition_group)
        
        # DiskInfoWidget Testing Section
        disk_group = QGroupBox("DiskInfoWidget Tests")
        disk_group.setStyleSheet("QGroupBox { font-weight: bold; font-size: 14px; margin-top: 10px; }")
        disk_layout = QVBoxLayout(disk_group)
        
        # Test different disk configurations
        disk_test_label = QLabel("Different Disk Configurations:")
        disk_test_label.setFont(QFont("Arial", 12, QFont.Bold))
        disk_layout.addWidget(disk_test_label)
        
        for disk_info in self.mock_disks:
            disk_widget = DiskInfoWidget(disk_info)
            disk_layout.addWidget(disk_widget)
        
        main_layout.addWidget(disk_group)
        
        main_layout.addStretch()
        scroll_area.setWidget(scroll_content)
        
        return scroll_area

    def _show_operation_feedback(self, operation_name):
        """Show feedback when an operation button is clicked."""
        from PyQt5.QtWidgets import QMessageBox
        
        # Show a message box with operation feedback
        msg = QMessageBox(self)
        msg.setWindowTitle(f"{operation_name} Operation")
        msg.setText(f"{operation_name} operation triggered!")
        msg.setInformativeText(f"This is a demo - the {operation_name} operation would be executed in the real application.")
        msg.setIcon(QMessageBox.Information)
        msg.exec_()

    def _create_ops_sidebar(self):
        sidebar = QFrame()
        sidebar.setStyleSheet("background-color: #ffffff; border: 1px solid #e0e0e0; border-radius: 10px;")
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(15, 20, 15, 20)
        layout.setSpacing(12)
        
        title = QLabel("Operations")
        title.setFont(QFont("Arial", 14, QFont.Bold))
        layout.addWidget(title)
        
        divider = QFrame()
        divider.setFrameShape(QFrame.HLine)
        divider.setStyleSheet("background-color: #e0e0e0;")
        layout.addWidget(divider)
        
        # Operations
        ops = [
            ("Clone/Migrate", "clone_disk"),
            ("Resize/Move", "resize_partition"),
            ("Delete", "delete_partition"),
            ("Format", "format_partition"),
            ("Change Label", "drive_letter"),
            ("Check FS", "check_fs"),
            ("Defragment", "defragment")
        ]
        
        for text, icon in ops:
            btn = OperationButton(text, icon_name=icon)
            btn.setEnabled(True) # Enabled for demo
            btn.clicked.connect(lambda checked, op_name=text: self._show_operation_feedback(op_name))
            layout.addWidget(btn)
            
        layout.addStretch()
        
        more_btn = QPushButton("More Tools...")
        more_btn.setStyleSheet("color: #2d7fea; border: none; font-weight: bold; text-align: left;")
        layout.addWidget(more_btn)
        
        return sidebar

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    demo = DiskManagerDemo()
    demo.show()
    sys.exit(app.exec_())
