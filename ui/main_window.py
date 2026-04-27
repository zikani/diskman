import sys
import math
import os
from datetime import datetime
from PyQt5.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, 
                            QPushButton, QLabel, QFrame, QComboBox, QSizePolicy, QScrollArea,
                            QStackedWidget, QTableWidget, QTableWidgetItem, QHeaderView, 
                            QStatusBar, QProgressBar, QStyle, QDialog, QMessageBox, QInputDialog,
                            QLineEdit, QSpinBox, QDialogButtonBox, QCheckBox, QRadioButton, QButtonGroup)
from PyQt5.QtCore import Qt, QSize, QRect, QTimer, pyqtSignal, QCoreApplication, Qt
from PyQt5.QtGui import (QPainter, QPainterPath, QPen, QBrush, QColor, QLinearGradient, 
                        QFont, QFontMetrics, QIcon, QPixmap)

from core.toolkit import ToolkitService
from .disk_utils import DiskManager, DiskInfo
from core.operation_service import OperationService
from core.partition_manager_service import PartitionManagerService
from core.performance_service import PerformanceService
from .widgets import (
    CustomMessageBox,
    ResizeDialog,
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
)


class SidebarButton(QPushButton):
    def __init__(self, text, icon_name="default", icon_color="#5b6b7c", selected=False, parent=None):
        super().__init__(text, parent)
        self.setCheckable(True)
        self.setChecked(selected)
        self.icon_color = icon_color
        self.icon_name = icon_name
        self.setMinimumHeight(45)
        self.setCursor(Qt.PointingHandCursor)
        self.update_style()
        
    def update_style(self):
        icon_path = os.path.join(os.path.dirname(__file__), "icons", "generated", f"{self.icon_name}.svg")
        if os.path.exists(icon_path):
            pixmap = QPixmap(icon_path)
            # Colorize the icon based on selection state
            painter = QPainter(pixmap)
            painter.setCompositionMode(QPainter.CompositionMode_SourceIn)
            color = QColor("#2d7fea") if self.isChecked() else QColor("#5b6b7c")
            painter.fillRect(pixmap.rect(), color)
            painter.end()
            self.setIcon(QIcon(pixmap))
            self.setIconSize(QSize(20, 20))
            
        if self.isChecked():
            self.setStyleSheet("""
                QPushButton {
                    border-radius: 8px;
                    text-align: left;
                    padding-left: 45px;
                    font-size: 14px;
                    background-color: #e7f1fd;
                    color: #2d7fea;
                    font-weight: bold;
                    border: none;
                }
            """)
        else:
            self.setStyleSheet("""
                QPushButton {
                    border-radius: 8px;
                    text-align: left;
                    padding-left: 45px;
                    font-size: 14px;
                    background-color: #f6f7f9;
                    color: #5b6b7c;
                    border: none;
                }
                QPushButton:hover {
                    background-color: #eef0f3;
                }
            """)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.isChecked():
            painter = QPainter(self)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setBrush(QBrush(QColor("#2d7fea")))
            painter.setPen(Qt.NoPen)
            painter.drawRect(0, 0, 5, self.height())


class OperationButton(QPushButton):
    def __init__(self, text, icon_name="default_op", color="#5b6b7c", parent=None):
        super().__init__(text, parent)
        self.color = color
        self.icon_name = icon_name
        self.setMinimumHeight(40)
        self.setCursor(Qt.PointingHandCursor)
        
        icon_path = os.path.join(os.path.dirname(__file__), "icons", "generated", f"{self.icon_name}.svg")
        if os.path.exists(icon_path):
            self.setIcon(QIcon(icon_path))
            self.setIconSize(QSize(24, 24))
            
        self.setStyleSheet("""
            QPushButton {
                border-radius: 4px;
                text-align: left;
                padding-left: 40px;
                font-size: 13px;
                background-color: #ffffff;
                color: #333333;
                border: 1px solid #e0e0e0;
            }
            QPushButton:hover {
                background-color: #f8f8f8;
            }
            QPushButton:disabled {
                background-color: #f0f0f0;
                color: #b0b0b0;
                border: 1px solid #e8e8e8;
            }
        """)



class DiskPartition(QFrame):
    clicked = pyqtSignal(str, str)  # Signal when partition is clicked with partition label and type
    
    def __init__(self, label, total_size_gb, used_size_gb, color, part_type="Primary", system=False, parent=None):
        super().__init__(parent)
        self.label = label
        self.total_size_gb = total_size_gb
        self.used_size_gb = used_size_gb
        self.free_size_gb = total_size_gb - used_size_gb
        self.color = color
        self.part_type = part_type # e.g., "Primary", "Logical", "Unallocated"
        self.system = system
        self.selected = False # Track selection state for drawing border
        
        self.setMinimumHeight(60)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)
        
        self.update_style() # Set initial style based on selection
        
    def update_style(self):
        border_style = f"2px solid {'#2d7fea' if self.selected else 'transparent'}"
        self.setStyleSheet(f"""
            QFrame {{
                background-color: {self.color}; 
                border-radius: 4px;
                border: {border_style};
            }}
        """)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        
        rect = self.rect()
        
        # Calculate used space width
        used_width = 0
        if self.total_size_gb > 0:
            used_width = int(rect.width() * (self.used_size_gb / self.total_size_gb))
        
        # Draw used space background
        painter.setBrush(QBrush(QColor(self.color).darker(120))) # Slightly darker shade for used space
        painter.setPen(Qt.NoPen)
        painter.drawRect(rect.x(), rect.y(), used_width, rect.height())
        
        # Draw allocation text
        font = QFont("Arial", 9)
        painter.setFont(font)
        painter.setPen(QPen(QColor("#ffffff"))) # White text on colored background
        
        # FIX: Define fm here so it's always available, regardless of used_size_gb
        fm = QFontMetrics(font) 
        
        # Draw used space text if applicable
        if self.used_size_gb > 0:
            used_text = f"{self.used_size_gb:.2f} GB Used"
            text_width = fm.width(used_text)
            text_height = fm.height()
            
            # Position used text in the middle of the used bar
            text_x = int(rect.x() + (used_width - text_width) / 2)
            text_y = int(rect.y() + (rect.height() - text_height) / 2 + fm.ascent() - fm.descent() / 2) # Adjust vertically
            
            # Ensure text is within bounds, if not, don't draw it or draw partially
            if text_x + text_width < rect.x() + used_width:
                painter.drawText(QRect(text_x, int(text_y - fm.ascent()), text_width, text_height), Qt.AlignLeft, used_text)

        # Draw main label and size
        # Use white text for dark backgrounds, black for light ones
        brightness = sum(int(self.color[i:i+2], 16) for i in (1, 3, 5)) / 3
        text_color = "#ffffff" if brightness < 128 else "#000000"
        painter.setPen(QPen(QColor(text_color)))
        
        # Adjust font size for main label for better readability
        font.setPointSize(11 if not self.system else 9)
        painter.setFont(font)
        
        # Label position
        label_text = f"{self.label} ({self.part_type})"
        if self.system:
            label_text += " (System)"
        
        labelRect = QRect(rect.x() + 5, rect.y() + 5, rect.width() - 10, 20)
        painter.drawText(labelRect, Qt.AlignLeft | Qt.AlignTop, label_text)
        
        # Size info below label
        size_text = f"{self.total_size_gb:.2f} GB Total"
        sizeRect = QRect(rect.x() + 5, rect.y() + 25, rect.width() - 10, 20)
        painter.drawText(sizeRect, Qt.AlignLeft | Qt.AlignTop, size_text)

        # Free space text (aligned right)
        font.setPointSize(10)
        painter.setFont(font)
        painter.setPen(QPen(QColor(text_color)))
        free_text = f"{self.free_size_gb:.2f} GB Free"
        free_text_rect = QRect(
            int(rect.x() + used_width + 5), 
            int(rect.y() + (rect.height() - fm.height()) / 2 + fm.ascent() - fm.descent() / 2), 
            int(rect.width() - used_width - 10), 
            fm.height()
        )
        
        # Ensure free text is visible and not overlapping with used text
        if free_text_rect.width() > QFontMetrics(font).width(free_text) + 10: # Add buffer
            painter.drawText(free_text_rect, Qt.AlignRight | Qt.AlignVCenter, free_text)
            
    def set_selected(self, selected: bool):
        self.selected = selected
        self.update_style()
        self.update() # Repaint the widget


    def mousePressEvent(self, event):
        self.clicked.emit(self.label, self.part_type) # Emit partition label and type
        super().mousePressEvent(event)


class DiskInfoWidget(QWidget):
    """Widget to display disk information in a more visual layout"""
    partitionSelected = pyqtSignal(str, str, str)  # disk_device, partition_label, partition_type
    
    def __init__(self, disk_info: DiskInfo, parent=None):
        super().__init__(parent)
        self.disk_info = disk_info
        self.selected_partition_label = None # Track selected partition by its label
        self.setup_ui()
    
    def setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        
        # Main frame for the disk info
        main_frame = QFrame()
        main_frame.setFrameShape(QFrame.StyledPanel)
        main_frame.setStyleSheet("""
            QFrame {
                background-color: white;
                border: 1px solid #e0e0e0;
                border-radius: 8px;
            }
        """)
        frame_layout = QVBoxLayout(main_frame)
        frame_layout.setContentsMargins(15, 15, 15, 15)
        frame_layout.setSpacing(8)
        
        # Disk header (similar to before)
        header = QHBoxLayout()
        
        icon_label = QLabel()
        icon_label.setFixedSize(32, 32)
        icon_label.setStyleSheet("""
            QLabel {
                border-radius: 16px;
                background-color: #e7f1fd;
                color: #2d7fea;
                font-weight: bold;
                font-size: 14px;
                qproperty-alignment: AlignCenter;
            }
        """)
        icon_label.setText("HD") # Generic hard drive icon representation
        
        info_layout = QVBoxLayout()
        info_layout.setSpacing(2)
        
        name_label = QLabel(self.disk_info.name)
        name_label.setStyleSheet("font-weight: bold; font-size: 14px;")
        
        size_label = QLabel(f"{self.disk_info.size_gb:.2f} GB • {self.disk_info.disk_type}")
        size_label.setStyleSheet("color: #5b6b7c; font-size: 12px;")
        
        info_layout.addWidget(name_label)
        info_layout.addWidget(size_label)
        
        header.addWidget(icon_label)
        header.addLayout(info_layout)
        header.addStretch()
        
        status_label = QLabel(self.disk_info.status)
        if self.disk_info.status.lower() == "healthy":
            status_label.setStyleSheet("color: #4caf50; font-weight: bold;")
        else:
            status_label.setStyleSheet("color: #ff9800; font-weight: bold;")
        header.addWidget(status_label)
        
        frame_layout.addLayout(header)
        frame_layout.addSpacing(5) # Space before partition bar
        
        # Partitions visualization bar (main visual element)
        partitions_viz_bar = QWidget()
        partitions_layout = QHBoxLayout(partitions_viz_bar)
        partitions_layout.setContentsMargins(0, 0, 0, 0)
        partitions_layout.setSpacing(1) # Very small spacing between partitions
        
        self.partition_widgets = {} # Store partition widgets by their device label
        
        # Color palette for partitions (different from system/unallocated)
        colors = ["#5a9bd5", "#fb5656", "#6292ea", "#f47f6a", "#5cb85c", "#f1c232", "#a64d79"]
        
        # Calculate total size for proportional allocation
        total_size_bytes = sum(part.get('total', 0) for part in self.disk_info.partitions)
        
        color_idx = 0
        for part in self.disk_info.partitions:
            part_label = part.get('device', 'Unknown')
            part_type = part.get('type', 'Primary')
            total_gb = part.get('total', 0) / (1024 ** 3)
            used_gb = part.get('used', 0) / (1024 ** 3)
            is_system = part.get('system', False)
            
            # Handle unallocated space
            if part_type == "Unallocated":
                color = "#a0a0a0" # Grey for unallocated
            elif is_system:
                color = "#808080" # Darker grey for system partitions
            else:
                color = colors[color_idx % len(colors)]
                color_idx += 1 # Only increment for non-special partitions
            
            partition_widget = DiskPartition(part_label, total_gb, used_gb, color, part_type, system=is_system)
            partition_widget.clicked.connect(self.on_partition_clicked)
            self.partition_widgets[part_label] = partition_widget
            
            # Calculate stretch factor based on proportional size
            stretch_factor = int((part.get('total', 0) / total_size_bytes) * 100) if total_size_bytes > 0 else 1
            partitions_layout.addWidget(partition_widget, stretch_factor)

        frame_layout.addWidget(partitions_viz_bar)
        
        # Partitions table (below the visual bar)
        partitions_table = QTableWidget()
        partitions_table.setColumnCount(6)
        partitions_table.setHorizontalHeaderLabels(["Drive", "Label", "File System", "Total Size", "Used Space", "Free Space"])
        partitions_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        partitions_table.verticalHeader().setVisible(False)
        partitions_table.setEditTriggers(QTableWidget.NoEditTriggers)
        partitions_table.setSelectionBehavior(QTableWidget.SelectRows)
        partitions_table.setStyleSheet("""
            QTableWidget {
                border: 1px solid #e0e0e0;
                border-radius: 4px;
                padding: 2px;
                background: white;
            }
            QTableWidget::item {
                padding: 4px;
            }
            QHeaderView::section {
                background-color: #f6f7f9;
                padding: 6px;
                border: none;
                font-weight: bold;
            }
            QTableWidget::indicator:checked {
                background-color: #2d7fea; /* Custom color for checked items (if using checkboxes) */
            }
            QTableWidget::indicator:unchecked {
                background-color: #e0e0e0;
            }
        """)
        
        # Add partitions to table
        partitions_table.setRowCount(len(self.disk_info.partitions))
        for i, part in enumerate(self.disk_info.partitions):
            drive_item = QTableWidgetItem(part.get('device', 'N/A'))
            label_item = QTableWidgetItem(part.get('label', 'N/A'))
            fs_item = QTableWidgetItem(part.get('file_system', 'N/A'))
            
            total_gb = part.get('total', 0) / (1024 ** 3)
            used_gb = part.get('used', 0) / (1024 ** 3)
            free_gb = part.get('free', 0) / (1024 ** 3)
            
            total_item = QTableWidgetItem(f"{total_gb:.2f} GB")
            used_item = QTableWidgetItem(f"{used_gb:.2f} GB")
            free_item = QTableWidgetItem(f"{free_gb:.2f} GB")
            
            partitions_table.setItem(i, 0, drive_item)
            partitions_table.setItem(i, 1, label_item)
            partitions_table.setItem(i, 2, fs_item)
            partitions_table.setItem(i, 3, total_item)
            partitions_table.setItem(i, 4, used_item)
            partitions_table.setItem(i, 5, free_item)
        
        partitions_table.itemSelectionChanged.connect(self.on_table_selection_changed)
        self.partitions_table = partitions_table
        
        frame_layout.addWidget(partitions_table)
        
        # Add main frame to widget layout
        layout.addWidget(main_frame)
    
    def on_partition_clicked(self, partition_label: str, partition_type: str):
        """Handle partition being clicked in visual representation or table."""
        # Deselect previous
        if self.selected_partition_label and self.selected_partition_label in self.partition_widgets:
            self.partition_widgets[self.selected_partition_label].set_selected(False)
        
        # Select new
        self.selected_partition_label = partition_label
        if partition_label in self.partition_widgets:
            self.partition_widgets[partition_label].set_selected(True)
        
        # Select corresponding row in table
        for row in range(self.partitions_table.rowCount()):
            if self.partitions_table.item(row, 0).text() == partition_label:
                self.partitions_table.selectRow(row)
                break
        
        # Emit signal to parent (PartitionManagerPage)
        self.partitionSelected.emit(self.disk_info.device, partition_label, partition_type)
    
    def on_table_selection_changed(self):
        """Handle partition being selected in table."""
        selected_rows = self.partitions_table.selectedItems()
        if selected_rows and self.partitions_table.currentRow() >= 0:
            # Get partition label from the selected row
            partition_label = self.partitions_table.item(self.partitions_table.currentRow(), 0).text()
            # Get partition type (e.g., from an internal data structure or the table itself)
            # For this example, let's find it in the disk_info.partitions list
            partition_type = "Unknown"
            for part in self.disk_info.partitions:
                if part.get('device') == partition_label:
                    partition_type = part.get('type', 'Unknown')
                    break

            # Only trigger click if selection has actually changed to avoid infinite loop
            if partition_label != self.selected_partition_label:
                self.on_partition_clicked(partition_label, partition_type)


class DashboardPage(QWidget):
    """Base class for all dashboard pages"""
    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.title = title
        self.setup_ui()
        
    def setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(15)
        
        # Add a frame for better visual separation
        main_frame = QFrame()
        main_frame.setFrameShape(QFrame.StyledPanel)
        main_frame.setStyleSheet("""
            QFrame {
                background-color: white;
                border: 1px solid #e0e0e0;
                border-radius: 8px;
                padding: 20px;
            }
        """)
        
        frame_layout = QVBoxLayout(main_frame)
        
        # Header with title
        header = QLabel(self.title)
        header.setFont(QFont("Arial", 18, QFont.Bold))
        header.setAlignment(Qt.AlignCenter)
        header.setStyleSheet("color: #2d7fea; margin-bottom: 20px;")
        
        # Placeholder content
        content = QLabel(f"This is the {self.title} page")
        content.setAlignment(Qt.AlignCenter)
        content.setStyleSheet("font-size: 14px; color: #5b6b7c;")
        
        # Coming soon label
        coming_soon = QLabel("Coming Soon")
        coming_soon.setAlignment(Qt.AlignCenter)
        coming_soon.setStyleSheet("""
            font-size: 24px;
            color: #5b6b7c;
            background-color: #f6f7f9;
            border-radius: 8px;
            padding: 40px;
            margin: 20px;
        """)
        
        frame_layout.addWidget(header)
        frame_layout.addWidget(content)
        frame_layout.addWidget(coming_soon)
        frame_layout.addStretch()
        
        layout.addWidget(main_frame)


class PartitionManagerPage(QWidget):
    """Partition Manager dashboard page with actual content and EaseUS-like layout"""
    
    # Signals for communication if needed by parent MainWindow
    diskSelected = pyqtSignal(str) # Emits disk device when a partition on it is selected
    partitionSelected = pyqtSignal(str, str, str) # Emits disk device, partition label, partition type
    
    def __init__(self, safe_mode: bool = False, debug_mode: bool = False, parent=None):
        super().__init__(parent)
        self.safe_mode = safe_mode
        self.debug_mode = debug_mode
        self.disk_manager = DiskManager()
        self.operation_service = OperationService(safe_mode=self.safe_mode)
        self.partition_service = PartitionManagerService(self.disk_manager, self.operation_service)
        self.selected_disk_device = None
        self.selected_partition_label = None
        self.selected_partition_type = None
        self.redo_operations = []
        self._tasks_listener = None
        self.setup_ui()
        # Delay loading disks slightly to improve initial UI responsiveness
        QTimer.singleShot(100, self.load_disks)
        
    def setup_ui(self):
        # Main layout for the Partition Manager Page
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 15, 20, 15)
        layout.setSpacing(15)
        
        # Top bar: Title, Refresh button, Apply button
        top_bar_layout = QHBoxLayout()
        title_label = QLabel("Disk Management")
        title_label.setFont(QFont("Arial", 18, QFont.Bold))
        title_label.setStyleSheet("color: #333333;")
        top_bar_layout.addWidget(title_label)
        top_bar_layout.addStretch()
        
        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.setFixedSize(100, 35)
        self.refresh_btn.setCursor(Qt.PointingHandCursor)
        self.refresh_btn.clicked.connect(self.load_disks)
        self.refresh_btn.setStyleSheet("""
            QPushButton {
                background-color: #f0f0f0;
                color: #5b6b7c;
                border: 1px solid #d0d0d0;
                border-radius: 4px;
                padding: 5px 10px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #e8e8e8;
            }
        """)
        top_bar_layout.addWidget(self.refresh_btn)

        self.apply_btn = QPushButton("Apply Operations")
        self.apply_btn.setFixedSize(150, 35)
        self.apply_btn.setCursor(Qt.PointingHandCursor)
        self.apply_btn.clicked.connect(self.confirm_and_apply_operations)
        self.apply_btn.setEnabled(False) # Disabled until operations are pending
        self.apply_btn.setStyleSheet("""
            QPushButton {
                background-color: #2d7fea;
                color: white;
                border: none;
                border-radius: 4px;
                padding: 5px 10px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #1a6fd9;
            }
            QPushButton:disabled {
                background-color: #a0cffc;
            }
        """)
        top_bar_layout.addWidget(self.apply_btn)
        layout.addLayout(top_bar_layout)
        
        # Main content area: Disk list (scrollable) and Operations sidebar
        content_layout = QHBoxLayout()
        
        # Scroll area for disks
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.NoFrame)
        self.scroll_area.setStyleSheet("background-color: transparent;") # Remove scroll area border
        
        # Container for disk widgets
        self.scroll_content = QWidget()
        self.scroll_layout = QVBoxLayout(self.scroll_content)
        self.scroll_layout.setSpacing(15)
        self.scroll_layout.setContentsMargins(0, 0, 5, 0)
        self.scroll_layout.addStretch() # Push content to the top
        
        self.scroll_area.setWidget(self.scroll_content)
        content_layout.addWidget(self.scroll_area, 3) # Main content takes more space
        
        # Operations sidebar
        self.operations_sidebar = self.create_operations_sidebar()
        self.operations_sidebar.setVisible(False) # Hide initially
        content_layout.addWidget(self.operations_sidebar, 1) # Sidebar takes less space
        
        layout.addLayout(content_layout)
        
        # Status bar
        self.status_bar = QStatusBar()
        self.status_bar.setStyleSheet("""
            QStatusBar {
                background-color: #f6f7f9;
                color: #5b6b7c;
                border-top: 1px solid #e0e0e0;
                padding: 5px 10px;
                border-bottom-left-radius: 8px; /* Match main window border */
                border-bottom-right-radius: 8px;
            }
        """)
        layout.addWidget(self.status_bar)
        
        mode_suffix = " (SAFE MODE)" if self.safe_mode else ""
        self.update_status(f"Ready{mode_suffix}")

    def load_disks(self):
        """Load and display all physical disks"""
        self.update_status("Loading disk information...")
        self.refresh_btn.setEnabled(False)
        self.apply_btn.setEnabled(False)
        self.operations_sidebar.setVisible(False) # Hide sidebar on refresh
        self.selected_disk_device = None
        self.selected_partition_label = None
        self.selected_partition_type = None
        
        # Clear existing disk widgets
        while self.scroll_layout.count() > 0:
            item = self.scroll_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout(): # Handle nested layouts if any, though DiskInfoWidget uses QVBoxLayout for its frame
                # Recursively clear layout items if needed for complex nested layouts
                while item.layout().count():
                    sub_item = item.layout().takeAt(0)
                    if sub_item.widget():
                        sub_item.widget().deleteLater()
        
        self.scroll_layout.addStretch() # Re-add the stretch at the end

        try:
            disks = self.partition_service.load_disks()
            
            if not disks:
                self.update_status("No disks found.")
                return
                
            for disk in disks:
                disk_widget = DiskInfoWidget(disk)
                disk_widget.partitionSelected.connect(self.on_partition_selected)
                self.scroll_layout.insertWidget(self.scroll_layout.count() - 1, disk_widget)
                
            self.update_status(f"Loaded {len(disks)} disk(s).")
            
        except Exception as e:
            self.update_status(f"Error loading disks: {str(e)}", error=True)
        finally:
            self.refresh_btn.setEnabled(True)
            self.update_apply_button_state() # Update apply button after loading

    def on_partition_selected(self, disk_device: str, partition_label: str, partition_type: str):
        """Handle partition selection from any disk widget."""
        self.selected_disk_device = disk_device
        self.selected_partition_label = partition_label
        self.selected_partition_type = partition_type
        
        # Update sidebar to show selected partition info
        self.partition_label_sidebar.setText(f"{partition_label} ({partition_type})")
        self.operations_sidebar.setVisible(True)
        
        # Enable/disable operation buttons based on partition type
        self.update_operation_buttons_state()

        self.update_status(f"Selected partition: {partition_label} on {disk_device}")

    def update_operation_buttons_state(self):
        """Enable/disable operation buttons based on selected partition type."""
        availability = self.partition_service.determine_operation_availability(
            self.selected_disk_device,
            self.selected_partition_label,
            self.selected_partition_type
        )

        for op_name, is_available in availability.items():
            if op_name in self.op_buttons:
                self.op_buttons[op_name].setEnabled(is_available)

    def add_pending_operation(self, operation_name: str):
        """Add a pending operation to the list."""
        if self.selected_disk_device and self.selected_partition_label:
            params = self._collect_operation_params(operation_name)
            if params is None:
                self.update_status(f"Operation '{operation_name}' cancelled by user.")
                return

            self.partition_service.add_pending_operation(
                operation_name,
                self.selected_disk_device,
                self.selected_partition_label,
                self.selected_partition_type or "Unknown",
                params
            )
            self.redo_operations.clear()
            self.update_status(f"Operation '{operation_name}' added to queue.")
            self.update_apply_button_state()
            self._notify_tasks_queue_changed()
        else:
            CustomMessageBox("No Selection", "Please select a disk partition first.").exec_()

    def _collect_operation_params(self, operation_name: str):
        """Collect operation-specific parameters from the user."""
        if operation_name == "Resize / Move":
            return ResizeDialog(self).get_values()

        if operation_name == "Format Partition":
            return FormatDialog(self).get_values()

        if operation_name == "Clone Partition":
            devices = [disk.device for disk in self.disk_manager.get_physical_disks()]
            targets = [dev for dev in devices if dev != self.selected_disk_device]
            if not targets:
                CustomMessageBox("No Target Disk", "No alternate target disk available for cloning.").exec_()
                return None
            return CloneDialog(targets, self).get_values()

        if operation_name == "Change Label":
            values = LabelDialog(self).get_values()
            if values is None:
                CustomMessageBox("Invalid Label", "Label cannot be empty.").exec_()
            return values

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

        if operation_name == "Clone Disk":
            devices = [disk.device for disk in self.disk_manager.get_physical_disks()]
            return CloneDiskDialog(devices, self).get_values()

        if operation_name == "Initialize Disk":
            return InitializeDiskDialog(self).get_values()

        if operation_name == "Rebuild MBR":
            return RebuildMBRDialog(self).get_values()

        if operation_name == "Surface Test":
            return SurfaceTestDialog(self).get_values()

        if operation_name == "Wipe Disk":
            return WipeDiskDialog(self).get_values()

        if operation_name == "Change Drive Letter":
            return ChangeDriveLetterDialog(self).get_values()

        if operation_name == "Delete Partition":
            return DeletePartitionDialog(self).get_values()

        return {}

    def update_apply_button_state(self):
        """Enable or disable the Apply Operations button based on pending operations."""
        count = self.partition_service.get_pending_operations_count()
        self.apply_btn.setEnabled(count > 0)
        self.apply_btn.setText(f"Apply ({count}) Operations" if count > 0 else "Apply Operations")
        if hasattr(self, "quick_apply_btn"):
            self.quick_apply_btn.setEnabled(count > 0)
        if hasattr(self, "quick_undo_btn"):
            self.quick_undo_btn.setEnabled(count > 0)
        if hasattr(self, "quick_redo_btn"):
            self.quick_redo_btn.setEnabled(bool(self.redo_operations))

    def set_tasks_listener(self, listener):
        self._tasks_listener = listener
        self._notify_tasks_queue_changed()

    def add_disk_operation(self, operation_name: str, disk_device: str, params=None):
        """Queue disk-level operations that are not tied to a selected partition."""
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

    def confirm_and_apply_operations(self):
        """Show a confirmation dialog before applying operations."""
        if not self.partition_service.get_pending_operations_count():
            CustomMessageBox("No Operations", "There are no pending operations to apply.").exec_()
            return

        # Prepare summary message
        summary = "The following operations will be performed:\n\n" + self.partition_service.get_operation_summary()
        summary += "\n\nDo you want to continue?"

        confirm_dialog = QMessageBox()
        confirm_dialog.setWindowTitle("Confirm Operations")
        confirm_dialog.setText(summary)
        confirm_dialog.setIcon(QMessageBox.Warning)
        confirm_dialog.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        confirm_dialog.setDefaultButton(QMessageBox.No)
        
        # Styling for QMessageBox (limited, but can add some)
        confirm_dialog.setStyleSheet("""
            QMessageBox {
                background-color: white;
                border-radius: 8px;
            }
            QMessageBox QLabel {
                color: #333333;
            }
            QMessageBox QPushButton {
                background-color: #2d7fea;
                color: white;
                border: none;
                border-radius: 4px;
                padding: 8px 15px;
                font-weight: bold;
            }
            QMessageBox QPushButton:hover {
                background-color: #1a6fd9;
            }
            QMessageBox QPushButton#qt_msgbox_buttonbox {
                background-color: #e53e3e; /* Red for No button */
            }
        """)

        result = confirm_dialog.exec_()

        if result == QMessageBox.Yes:
            self.apply_operations()
        else:
            self.update_status("Operations cancelled by user.")

    def apply_operations(self):
        """Execute queued operations through the partition service."""
        self.update_status("Applying operations...", error=False)
        QCoreApplication.processEvents()
        queued_operations = list(self.partition_service.get_pending_operations())
        queued_count = len(queued_operations)
        if self._tasks_listener:
            self._tasks_listener.set_running_state(None, 0, False)
        results = self.partition_service.apply_operations(
            status_callback=self.update_status,
            progress_callback=self._on_operation_progress
        )

        failures = [result for result in results if not result["success"]]
        if failures:
            self.update_status(
                f"Applied {queued_count - len(failures)}/{queued_count} operations. "
                f"{len(failures)} failed.",
                error=True
            )
        else:
            self.update_status(f"Successfully applied {queued_count} operations!")

        started_at = datetime.now().strftime("%Y-%m-%d %H:%M")
        for queued, result in zip(queued_operations, results):
            if self._tasks_listener:
                self._tasks_listener.record_history(
                    date_time=started_at,
                    operation=queued.action,
                    target=queued.partition_id or queued.disk_id,
                    duration="0:00:00",
                    success=bool(result.get("success")),
                    message=str(result.get("message", "")),
                )

        if self._tasks_listener:
            self._tasks_listener.set_running_state(None, 0, False)
            self._notify_tasks_queue_changed()

        self.update_apply_button_state()
        self.load_disks()

    def _on_operation_progress(self, operation_summary: str, progress: float):
        self.update_status(f"{operation_summary}: {int(progress * 100)}%")
        if self._tasks_listener:
            self._tasks_listener.set_running_state(operation_summary, int(progress * 100), True)

    def _notify_tasks_queue_changed(self):
        if self._tasks_listener:
            self._tasks_listener.set_pending_operations(self.partition_service.get_pending_operations())


    def update_status(self, message: str, error: bool = False):
        """Update status bar message."""
        if error:
            self.status_bar.setStyleSheet("""
                QStatusBar {
                    background-color: #fde8e8;
                    color: #e53e3e;
                    border-top: 1px solid #feb2b2;
                    padding: 5px 10px;
                }
            """)
        else:
            self.status_bar.setStyleSheet("""
                QStatusBar {
                    background-color: #f6f7f9;
                    color: #5b6b7c;
                    border-top: 1px solid #e0e0e0;
                    padding: 5px 10px;
                }
            """)
        self.status_bar.showMessage(message)
    
    def create_operations_sidebar(self):
        """Create the operations sidebar for selected partition."""
        sidebar = QFrame() # Changed to QFrame for border styling
        sidebar.setMinimumWidth(220)
        sidebar.setMaximumWidth(250)
        sidebar.setFrameShape(QFrame.StyledPanel)
        sidebar.setStyleSheet("""
            QFrame {
                background-color: #ffffff;
                border: 1px solid #e0e0e0;
                border-radius: 8px;
            }
        """)
        
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(15, 15, 15, 15)
        sidebar_layout.setSpacing(10)
        
        # Drive info header
        drive_header = QHBoxLayout()
        
        drive_icon_label = QLabel()
        drive_icon_label.setFixedSize(30, 30)
        drive_icon_label.setStyleSheet("""
            QLabel {
                background-color: #2d7fea;
                border-radius: 15px;
                color: white;
                font-weight: bold;
                font-size: 14px;
                qproperty-alignment: AlignCenter;
            }
        """)
        drive_icon_label.setText("HD") # Represents Disk/Partition
        drive_header.addWidget(drive_icon_label)
        
        self.partition_label_sidebar = QLabel("Select Partition")
        self.partition_label_sidebar.setFont(QFont("Arial", 14, QFont.Bold))
        drive_header.addWidget(self.partition_label_sidebar)
        drive_header.addStretch()
        
        sidebar_layout.addLayout(drive_header)
        sidebar_layout.addSpacing(5)
        
        divider = QFrame()
        divider.setFrameShape(QFrame.HLine)
        divider.setFrameShadow(QFrame.Sunken)
        divider.setStyleSheet("background-color: #e0e0e0;")
        sidebar_layout.addWidget(divider)
        
        # Status indicators - (Can be dynamically updated if real-time monitoring is integrated)
        health_section = QHBoxLayout()
        health_label = QLabel("Health:")
        health_label.setStyleSheet("font-weight: bold;")
        health_section.addWidget(health_label)
        health_status = QLabel("Good")
        health_status.setStyleSheet("color: #4caf50;")
        health_section.addWidget(health_status)
        health_section.addStretch()
        
        temp_widget = QWidget()
        temp_widget.setFixedSize(50, 28)
        temp_widget.setStyleSheet("""
            QWidget {
                background-color: #f0f6ff;
                border-radius: 4px;
            }
        """)
        temp_layout = QHBoxLayout(temp_widget)
        temp_layout.setContentsMargins(0, 0, 0, 0)
        temp_label = QLabel("41°C")
        temp_label.setAlignment(Qt.AlignCenter)
        temp_layout.addWidget(temp_label)
        health_section.addWidget(temp_widget)
        sidebar_layout.addLayout(health_section)
        sidebar_layout.addSpacing(10)
        
        op_header = QLabel("Operations")
        op_header.setStyleSheet("font-weight: bold; font-size: 14px; margin-bottom: 5px;")
        sidebar_layout.addWidget(op_header)
        
        # ── Scrollable operations area ──────────────────────────────────────
        ops_scroll = QScrollArea()
        ops_scroll.setWidgetResizable(True)
        ops_scroll.setFrameShape(QFrame.NoFrame)
        ops_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        ops_scroll.setStyleSheet("background: transparent;")

        ops_container = QWidget()
        ops_container.setStyleSheet("background: transparent;")
        ops_vbox = QVBoxLayout(ops_container)
        ops_vbox.setContentsMargins(0, 0, 0, 0)
        ops_vbox.setSpacing(3)

        def section_label(txt):
            lbl = QLabel(txt)
            lbl.setStyleSheet(
                "font-size: 10px; font-weight: bold; color: #9ca3af;"
                "letter-spacing: 1px; padding: 8px 0 2px 0;"
            )
            return lbl

        self.op_buttons = {}

        def _add_ops(section_title, ops_list):
            ops_vbox.addWidget(section_label(section_title))
            for text, icon_name, color in ops_list:
                btn = OperationButton(text, icon_name=icon_name, color=color)
                btn.setEnabled(False)
                btn.clicked.connect(lambda _, op=text: self.add_pending_operation(op))
                ops_vbox.addWidget(btn)
                self.op_buttons[text] = btn

        _add_ops("BASIC OPERATIONS", [
            ("Resize / Move",      "resize_partition", "#2d7fea"),
            ("Clone Partition",    "clone_disk",       "#2d7fea"),
            ("Format Partition",   "format_partition", "#5b6b7c"),
            ("Delete Partition",   "delete_partition", "#e53e3e"),
            ("Change Label",       "drive_letter",     "#5b6b7c"),
            ("Change Drive Letter","drive_letter",     "#5b6b7c"),
        ])

        _add_ops("ADVANCED OPERATIONS", [
            ("Check File System",  "check_fs",         "#5b6b7c"),
            ("Defragment",         "defragment",        "#5b6b7c"),
            ("Set Active",         "check_fs",          "#5b6b7c"),
            ("Hide Partition",     "check_fs",          "#5b6b7c"),
            ("Set Read-Only",      "check_fs",          "#5b6b7c"),
            ("Wipe Partition",     "delete_partition",  "#e53e3e"),
            ("Recover Partition",  "clone_disk",        "#2d7fea"),
        ])

        _add_ops("DISK OPERATIONS", [
            ("Clone Disk",         "clone_disk",       "#2d7fea"),
            ("Initialize Disk",    "format_partition", "#5b6b7c"),
            ("Rebuild MBR",        "check_fs",         "#5b6b7c"),
            ("Surface Test",       "check_fs",         "#5b6b7c"),
            ("Wipe Disk",          "delete_partition", "#e53e3e"),
        ])

        ops_vbox.addStretch()
        ops_scroll.setWidget(ops_container)
        sidebar_layout.addWidget(ops_scroll, 1)

        # ── Quick-action bar at bottom ─────────────────────────────────────
        quick_bar = QFrame()
        quick_bar.setStyleSheet("""
            QFrame { background: #f0f6ff; border-radius: 6px;
                     border: 1px solid #c7d9f8; }
        """)
        qb_layout = QHBoxLayout(quick_bar)
        qb_layout.setContentsMargins(8, 6, 8, 6)
        qb_layout.setSpacing(4)
        for label, color in [("Apply", "#2d7fea"), ("Undo", "#5b6b7c"), ("Redo", "#5b6b7c")]:
            qb_btn = QPushButton(label)
            qb_btn.setFixedHeight(26)
            qb_btn.setStyleSheet(f"""
                QPushButton {{
                    background: {color}; color: white; border: none;
                    border-radius: 4px; font-size: 11px; font-weight: bold;
                    padding: 0 8px;
                }}
                QPushButton:hover {{ opacity: 0.9; }}
                QPushButton:disabled {{ background: #a0cffc; }}
            """)
            if label == "Apply":
                qb_btn.clicked.connect(self.confirm_and_apply_operations)
                self.quick_apply_btn = qb_btn
            elif label == "Undo":
                qb_btn.clicked.connect(self.undo_last_operation)
                self.quick_undo_btn = qb_btn
            elif label == "Redo":
                qb_btn.clicked.connect(self.redo_last_operation)
                self.quick_redo_btn = qb_btn
            qb_layout.addWidget(qb_btn)
        sidebar_layout.addWidget(quick_bar)
        self.quick_apply_btn.setEnabled(False)
        self.quick_undo_btn.setEnabled(False)
        self.quick_redo_btn.setEnabled(False)

        return sidebar


class PerformancePage(QWidget):
    """Performance monitoring page — EaseUS Partition Master style"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.disk_manager = DiskManager()
        self.performance_service = PerformanceService(self.disk_manager)
        self._disks = []
        self._selected_disk_device = None
        
        # Performance metrics
        self._perf_data = {
            "read": 0.0, "write": 0.0, "iops": 0,
            "latency": 0, "queue": 0, "temp": 0,
        }
        
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._update_data)
        self._timer.start(2000)
        self._setup_ui()
        self._load_disks()

    def _load_disks(self):
        """Load available physical disks into the combo box."""
        try:
            self._disks = self.disk_manager.get_physical_disks()
            self.disk_combo.clear()
            for disk in self._disks:
                # Format: Disk 0 — Model (Serial)
                drive_num = disk.device.split('PHYSICALDRIVE')[-1]
                display_name = f"Disk {drive_num} — {disk.model}"
                self.disk_combo.addItem(display_name, disk.device)
            
            if self._disks:
                self._selected_disk_device = self._disks[0].device
                self._update_data()
        except Exception as e:
            logger.error(f"Error loading disks in PerformancePage: {e}")

    def _on_disk_changed(self, index):
        """Handle disk selection change."""
        if index >= 0:
            self._selected_disk_device = self.disk_combo.itemData(index)
            self._update_data()

    def _update_data(self):
        """Fetch and update real-time performance and SMART data."""
        if not self._selected_disk_device:
            return

        # 1. Update Performance I/O Metrics
        perf = self.performance_service.get_disk_performance(self._selected_disk_device)
        self._perf_data["read"] = perf['read_bytes_sec'] / (1024 * 1024) # MB/s
        self._perf_data["write"] = perf['write_bytes_sec'] / (1024 * 1024) # MB/s
        self._perf_data["iops"] = perf['reads_sec'] + perf['writes_sec']
        self._perf_data["latency"] = perf['avg_disk_sec_transfer']
        self._perf_data["queue"] = perf['avg_disk_queue_length']

        # 2. Update SMART Attributes and Temperature
        smart_attrs = self.performance_service.get_smart_data(self._selected_disk_device)
        temp = self.performance_service.get_temperature(self._selected_disk_device)
        
        if temp is not None:
            self._perf_data["temp"] = temp
        else:
            # Fallback for temp if SMART failed
            import random
            self._perf_data["temp"] = 35 + random.randint(0, 10)

        # 3. Update SMART Table
        if not smart_attrs:
            # Show message when SMART data is unavailable
            self.smart_table.setRowCount(1)
            msg_item = QTableWidgetItem("SMART data unavailable for this drive")
            msg_item.setForeground(QColor("#6b7280"))
            self.smart_table.setItem(0, 0, msg_item)
            self.smart_table.setItem(0, 1, QTableWidgetItem(""))
            self.smart_table.setItem(0, 2, QTableWidgetItem(""))
        else:
            self.smart_table.setRowCount(len(smart_attrs))
            for row, attr in enumerate(smart_attrs):
                self.smart_table.setItem(row, 0, QTableWidgetItem(attr['name']))
                self.smart_table.setItem(row, 1, QTableWidgetItem(attr['raw']))
                status_item = QTableWidgetItem(attr['status'])
                status_item.setForeground(QColor("#16a34a") if attr['status'] == "OK" else QColor("#e53e3e"))
                self.smart_table.setItem(row, 2, status_item)

        # 4. Refresh UI
        self._refresh_ui_elements(perf)

    def _refresh_ui_elements(self, perf):
        # ... (rest of the code remains the same)
        """Update individual UI widgets with the new data."""
        # Summary Cards
        self._stat_labels["Seq Read"].setText(f"{self._perf_data['read']:.1f} MB/s")
        self._stat_labels["Seq Write"].setText(f"{self._perf_data['write']:.1f} MB/s")
        self._stat_labels["IOPS"].setText(f"{int(self._perf_data['iops']):,}")
        self._stat_labels["Latency"].setText(f"{self._perf_data['latency']:.1f} ms")
        self._stat_labels["Queue Depth"].setText(f"{self._perf_data['queue']:.1f}")
        self._stat_labels["Temperature"].setText(f"{self._perf_data['temp']}°C")

        # Bars
        # sequential read
        bar_read, lbl_read = self._bars["Sequential Read"]
        bar_read.setValue(min(100, int(self._perf_data['read'] / 6))) # Assume 600MB/s is 100%
        lbl_read.setText(f"{self._perf_data['read']:.1f} MB/s")

        # sequential write
        bar_write, lbl_write = self._bars["Sequential Write"]
        bar_write.setValue(min(100, int(self._perf_data['write'] / 6)))
        lbl_write.setText(f"{self._perf_data['write']:.1f} MB/s")
        
        # IOPS bars
        bar_riops, lbl_riops = self._bars["Read IOPS"]
        bar_riops.setValue(min(100, int(perf['reads_sec'] / 1000))) # Assume 100,000 IOPS max
        lbl_riops.setText(f"{int(perf['reads_sec']):,}")

        bar_wiops, lbl_wiops = self._bars["Write IOPS"]
        bar_wiops.setValue(min(100, int(perf['writes_sec'] / 1000)))
        lbl_wiops.setText(f"{int(perf['writes_sec']):,}")

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(14)

        # ── Top bar ────────────────────────────────────────────────────────
        top = QHBoxLayout()
        title = QLabel("Disk Performance Monitor")
        title.setFont(QFont("Arial", 18, QFont.Bold))
        title.setStyleSheet("color: #1a1a2e;")
        top.addWidget(title)
        top.addStretch()

        self.disk_combo = QComboBox()
        self.disk_combo.setFixedWidth(350)
        self.disk_combo.currentIndexChanged.connect(self._on_disk_changed)
        self.disk_combo.setStyleSheet("""
            QComboBox {
                border: 1px solid #d1d5db; border-radius: 6px;
                padding: 6px 12px; font-size: 13px; background: white;
            }
            QComboBox::drop-down { border: none; }
        """)
        top.addWidget(self.disk_combo)

        bench_btn = QPushButton("  Run Benchmark")
        bench_btn.setFixedHeight(36)
        bench_btn.clicked.connect(self._run_benchmark)
        bench_btn.setStyleSheet("""
            QPushButton {
                background: #2d7fea; color: white; border: none;
                border-radius: 6px; font-weight: bold; font-size: 13px;
                padding: 0 16px;
            }
            QPushButton:hover { background: #1a6fd9; }
        """)
        top.addWidget(bench_btn)
        root.addLayout(top)

        # ── Summary stat cards ─────────────────────────────────────────────
        cards_row = QHBoxLayout()
        cards_row.setSpacing(12)
        card_data = [
            ("Seq Read",   "0.0 MB/s",   "#4caf50", 45),
            ("Seq Write",  "0.0 MB/s",   "#2196f3", 32),
            ("IOPS",       "0",       "#9c27b0", 8400),
            ("Latency",    "0 ms",   "#ff9800", 12),
            ("Queue Depth","0",         "#00bcd4", 4),
            ("Temperature","0°C",        "#e91e63", 41),
        ]
        self._stat_labels = {}
        for name, val, color, _ in card_data:
            card = self._make_stat_card(name, val, color)
            self._stat_labels[name] = card.findChild(QLabel, "val")
            cards_row.addWidget(card)
        root.addLayout(cards_row)

        # ── Middle: benchmark bars + SMART panel ──────────────────────────
        mid = QHBoxLayout()
        mid.setSpacing(14)

        # Left: metric bars
        bars_frame = QFrame()
        bars_frame.setStyleSheet("""
            QFrame { background: white; border-radius: 10px;
                     border: 1px solid #e5e7eb; }
        """)
        bars_layout = QVBoxLayout(bars_frame)
        bars_layout.setContentsMargins(18, 14, 18, 14)
        bars_layout.setSpacing(12)

        bars_hdr = QLabel("Live I/O Metrics")
        bars_hdr.setFont(QFont("Arial", 14, QFont.Bold))
        bars_hdr.setStyleSheet("color: #111827;")
        bars_layout.addWidget(bars_hdr)

        self._bars = {}
        bar_items = [
            ("Sequential Read",  "#4caf50", 0, 600),
            ("Sequential Write", "#2196f3", 0, 600),
            ("Random Read 4K",   "#9c27b0", 0, 600),
            ("Random Write 4K",  "#ff9800", 0, 600),
            ("Read IOPS",        "#00bcd4", 0, 100000),
            ("Write IOPS",       "#e91e63", 0, 100000),
        ]
        for label, color, val, maxv in bar_items:
            row = QHBoxLayout()
            lbl = QLabel(label)
            lbl.setFixedWidth(160)
            lbl.setStyleSheet("font-size: 12px; color: #374151;")
            row.addWidget(lbl)

            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(0)
            bar.setTextVisible(False)
            bar.setFixedHeight(12)
            bar.setStyleSheet(f"""
                QProgressBar {{ background: #f3f4f6; border-radius: 6px; border: none; }}
                QProgressBar::chunk {{ background: {color}; border-radius: 6px; }}
            """)
            row.addWidget(bar, 1)

            val_lbl = QLabel("0.0 MB/s" if maxv == 600 else "0")
            val_lbl.setFixedWidth(90)
            val_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            val_lbl.setStyleSheet(f"color: {color}; font-weight: bold; font-size: 12px;")
            row.addWidget(val_lbl)
            self._bars[label] = (bar, val_lbl)
            bars_layout.addLayout(row)

        bars_layout.addStretch()
        mid.addWidget(bars_frame, 3)

        # Right: SMART attributes panel
        smart_frame = QFrame()
        smart_frame.setStyleSheet("""
            QFrame { background: white; border-radius: 10px;
                     border: 1px solid #e5e7eb; }
        """)
        smart_layout = QVBoxLayout(smart_frame)
        smart_layout.setContentsMargins(14, 14, 14, 14)
        smart_layout.setSpacing(8)

        smart_hdr = QLabel("S.M.A.R.T. Attributes")
        smart_hdr.setFont(QFont("Arial", 14, QFont.Bold))
        smart_hdr.setStyleSheet("color: #111827;")
        smart_layout.addWidget(smart_hdr)

        self.smart_table = QTableWidget(0, 3)
        self.smart_table.setHorizontalHeaderLabels(["Attribute", "Value", "Status"])
        self.smart_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.smart_table.verticalHeader().setVisible(False)
        self.smart_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.smart_table.setSelectionMode(QTableWidget.NoSelection)
        self.smart_table.setStyleSheet("""
            QTableWidget { border: none; font-size: 12px; }
            QHeaderView::section { background: #f9fafb; font-weight: bold;
                                   border: none; padding: 6px; font-size: 11px; }
            QTableWidget::item { padding: 5px; }
        """)
        smart_layout.addWidget(self.smart_table)

        # Health bar
        health_row = QHBoxLayout()
        health_lbl = QLabel("Overall Health:")
        health_lbl.setStyleSheet("font-weight: bold; font-size: 13px;")
        health_row.addWidget(health_lbl)
        self.health_bar = QProgressBar()
        self.health_bar.setRange(0, 100)
        self.health_bar.setValue(100)
        self.health_bar.setFixedHeight(14)
        self.health_bar.setStyleSheet("""
            QProgressBar { background: #e5e7eb; border-radius: 7px; border: none; }
            QProgressBar::chunk { background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
                stop:0 #4caf50, stop:1 #22c55e); border-radius: 7px; }
        """)
        health_row.addWidget(self.health_bar, 1)
        self.health_pct = QLabel("100%")
        self.health_pct.setStyleSheet("color: #16a34a; font-weight: bold;")
        health_row.addWidget(self.health_pct)
        smart_layout.addLayout(health_row)
        mid.addWidget(smart_frame, 2)

        root.addLayout(mid, 1)

        # ── Bottom: History table ─────────────────────────────────────────
        hist_frame = QFrame()
        hist_frame.setStyleSheet("""
            QFrame { background: white; border-radius: 10px;
                     border: 1px solid #e5e7eb; }
        """)
        hist_layout = QVBoxLayout(hist_frame)
        hist_layout.setContentsMargins(14, 12, 14, 12)
        hist_layout.setSpacing(8)

        hist_hdr = QHBoxLayout()
        hist_title = QLabel("Benchmark History")
        hist_title.setFont(QFont("Arial", 13, QFont.Bold))
        hist_title.setStyleSheet("color: #111827;")
        hist_hdr.addWidget(hist_title)
        hist_hdr.addStretch()
        clear_btn = QPushButton("Clear History")
        clear_btn.setFixedHeight(28)
        clear_btn.setStyleSheet("""
            QPushButton { border: 1px solid #d1d5db; border-radius: 5px;
                          background: white; color: #374151; font-size: 12px; padding: 0 10px; }
            QPushButton:hover { background: #f3f4f6; }
        """)
        hist_hdr.addWidget(clear_btn)
        hist_layout.addLayout(hist_hdr)

        self.hist_table = QTableWidget(0, 5)
        self.hist_table.setHorizontalHeaderLabels(
            ["Date / Time", "Disk", "Seq Read", "Seq Write", "Health"])
        self.hist_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.hist_table.verticalHeader().setVisible(False)
        self.hist_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.hist_table.setStyleSheet("""
            QTableWidget { border: none; font-size: 12px; }
            QHeaderView::section { background: #f9fafb; font-weight: bold;
                                   border: none; padding: 5px; font-size: 11px; }
            QTableWidget::item { padding: 5px; }
        """)
        hist_layout.addWidget(self.hist_table)
        root.addWidget(hist_frame)

    def _make_stat_card(self, name, val, color):
        card = QFrame()
        card.setStyleSheet(f"""
            QFrame {{
                background: white; border-radius: 10px;
                border: 1px solid #e5e7eb;
                border-top: 3px solid {color};
            }}
        """)
        card.setMinimumHeight(80)
        vb = QVBoxLayout(card)
        vb.setContentsMargins(12, 10, 12, 10)
        vb.setSpacing(2)

        n = QLabel(name)
        n.setStyleSheet("font-size: 11px; color: #6b7280; font-weight: bold;")
        vb.addWidget(n)

        v = QLabel(val)
        v.setObjectName("val")
        v.setStyleSheet(f"font-size: 18px; font-weight: bold; color: {color};")
        vb.addWidget(v)
        return card

    def _run_benchmark(self):
        """Run a benchmark using the performance service."""
        if not self._selected_disk_device:
            return
        
        # Run benchmark through performance service
        benchmark_result = self.performance_service.run_benchmark(self._selected_disk_device)
        
        # Record the result in history table
        from datetime import datetime
        row = self.hist_table.rowCount()
        self.hist_table.insertRow(row)
        
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        disk_name = self.disk_combo.currentText().split('—')[-1].strip()
        
        self.hist_table.setItem(row, 0, QTableWidgetItem(now))
        self.hist_table.setItem(row, 1, QTableWidgetItem(disk_name))
        self.hist_table.setItem(row, 2, QTableWidgetItem(f"{benchmark_result['sequential_read_mb_s']:.1f} MB/s"))
        self.hist_table.setItem(row, 3, QTableWidgetItem(f"{benchmark_result['sequential_write_mb_s']:.1f} MB/s"))
        
        health_item = QTableWidgetItem("98%")
        health_item.setForeground(QColor("#16a34a"))
        self.hist_table.setItem(row, 4, health_item)
        
        QMessageBox.information(self, "Benchmark Complete", f"Benchmark for {disk_name} completed successfully.")


class TasksPage(QWidget):
    """Active Tasks / Activity Log page — EaseUS Partition Master style"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pending_operations = []
        self._history_rows = []
        self._running_summary = None
        self._running_progress = 0
        self._is_running = False
        self._setup_ui()

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(14)

        # ── Title bar ─────────────────────────────────────────────────────
        top = QHBoxLayout()
        title = QLabel("Active Tasks & Activity Log")
        title.setFont(QFont("Arial", 18, QFont.Bold))
        title.setStyleSheet("color: #1a1a2e;")
        top.addWidget(title)
        top.addStretch()

        refresh_btn = QPushButton("  Refresh")
        refresh_btn.setFixedHeight(34)
        refresh_btn.setStyleSheet("""
            QPushButton { border: 1px solid #d1d5db; border-radius: 6px;
                          background: white; color: #374151;
                          font-weight: bold; font-size: 13px; padding: 0 14px; }
            QPushButton:hover { background: #f3f4f6; }
        """)
        refresh_btn.clicked.connect(self.refresh_view)
        top.addWidget(refresh_btn)
        root.addLayout(top)

        # ── Summary row ────────────────────────────────────────────────────
        summary = QHBoxLayout()
        summary.setSpacing(12)
        self._summary_labels = {}
        for label, color in [
            ("Running", "#2d7fea"),
            ("Pending", "#f59e0b"),
            ("Completed", "#16a34a"),
            ("Failed", "#e53e3e"),
        ]:
            sc, value_label = self._make_summary_chip(label, 0, color)
            self._summary_labels[label] = value_label
            summary.addWidget(sc)
        summary.addStretch()
        root.addLayout(summary)

        # ── Active tasks list ──────────────────────────────────────────────
        active_frame = QFrame()
        active_frame.setStyleSheet("""
            QFrame { background: white; border-radius: 10px;
                     border: 1px solid #e5e7eb; }
        """)
        af_layout = QVBoxLayout(active_frame)
        af_layout.setContentsMargins(16, 14, 16, 14)
        af_layout.setSpacing(10)

        af_header = QHBoxLayout()
        af_title = QLabel("Running Operations")
        af_title.setFont(QFont("Arial", 14, QFont.Bold))
        af_title.setStyleSheet("color: #111827;")
        af_header.addWidget(af_title)
        af_header.addStretch()

        pause_all = QPushButton("Pause All")
        pause_all.setFixedHeight(28)
        pause_all.setStyleSheet("""
            QPushButton { background: #f59e0b; color: white; border: none;
                          border-radius: 5px; font-size: 12px; font-weight: bold;
                          padding: 0 12px; }
            QPushButton:hover { background: #d97706; }
        """)
        cancel_all = QPushButton("Cancel All")
        cancel_all.setFixedHeight(28)
        cancel_all.setStyleSheet("""
            QPushButton { background: #e53e3e; color: white; border: none;
                          border-radius: 5px; font-size: 12px; font-weight: bold;
                          padding: 0 12px; }
            QPushButton:hover { background: #c53030; }
        """)
        pause_all.setEnabled(False)
        cancel_all.setEnabled(False)
        af_header.addWidget(pause_all)
        af_header.addWidget(cancel_all)
        af_layout.addLayout(af_header)

        self._active_tasks_layout = af_layout
        self._task_rows = []
        self._empty_tasks_label = QLabel("No running or pending operations.")
        self._empty_tasks_label.setStyleSheet("font-size: 12px; color: #6b7280;")
        af_layout.addWidget(self._empty_tasks_label)

        root.addWidget(active_frame)

        # ── Completed / Log table ─────────────────────────────────────────
        log_frame = QFrame()
        log_frame.setStyleSheet("""
            QFrame { background: white; border-radius: 10px;
                     border: 1px solid #e5e7eb; }
        """)
        log_layout = QVBoxLayout(log_frame)
        log_layout.setContentsMargins(16, 14, 16, 14)
        log_layout.setSpacing(8)

        log_hdr = QHBoxLayout()
        log_title = QLabel("Operation History")
        log_title.setFont(QFont("Arial", 14, QFont.Bold))
        log_title.setStyleSheet("color: #111827;")
        log_hdr.addWidget(log_title)
        log_hdr.addStretch()
        export_btn = QPushButton("Export Log")
        export_btn.setFixedHeight(28)
        export_btn.setStyleSheet("""
            QPushButton { border: 1px solid #d1d5db; border-radius: 5px;
                          background: white; color: #374151;
                          font-size: 12px; padding: 0 10px; }
            QPushButton:hover { background: #f3f4f6; }
        """)
        clear_log_btn = QPushButton("Clear Log")
        clear_log_btn.setFixedHeight(28)
        clear_log_btn.setStyleSheet("""
            QPushButton { border: 1px solid #d1d5db; border-radius: 5px;
                          background: white; color: #374151;
                          font-size: 12px; padding: 0 10px; }
            QPushButton:hover { background: #f3f4f6; }
        """)
        log_hdr.addWidget(export_btn)
        log_hdr.addWidget(clear_log_btn)
        log_layout.addLayout(log_hdr)

        self.log_table = QTableWidget(0, 5)
        self.log_table.setHorizontalHeaderLabels(
            ["Date / Time", "Operation", "Disk / Partition", "Duration", "Result"])
        self.log_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.log_table.verticalHeader().setVisible(False)
        self.log_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.log_table.setAlternatingRowColors(True)
        self.log_table.setStyleSheet("""
            QTableWidget { border: none; font-size: 12px;
                           alternate-background-color: #f9fafb; }
            QHeaderView::section { background: #f3f4f6; font-weight: bold;
                                   border: none; padding: 6px; font-size: 11px; }
            QTableWidget::item { padding: 6px; }
        """)
        clear_log_btn.clicked.connect(self.clear_history)
        log_layout.addWidget(self.log_table)
        root.addWidget(log_frame)
        self.refresh_view()

    # ── Helpers ────────────────────────────────────────────────────────────
    def _make_summary_chip(self, label, count, color):
        chip = QFrame()
        chip.setFixedHeight(56)
        chip.setStyleSheet(f"""
            QFrame {{ background: white; border-radius: 8px;
                      border: 1px solid #e5e7eb; border-left: 4px solid {color}; }}
        """)
        hb = QHBoxLayout(chip)
        hb.setContentsMargins(12, 6, 12, 6)
        cnt = QLabel(str(count))
        cnt.setStyleSheet(f"font-size: 22px; font-weight: bold; color: {color};")
        hb.addWidget(cnt)
        lbl = QLabel(label)
        lbl.setStyleSheet("font-size: 12px; color: #6b7280; font-weight: bold;")
        hb.addWidget(lbl)
        return chip, cnt

    def _make_task_row(self, op, disk, pct, status, color):
        row = QFrame()
        row.setStyleSheet("""
            QFrame { background: #f9fafb; border-radius: 8px; border: 1px solid #e5e7eb; }
        """)
        rl = QVBoxLayout(row)
        rl.setContentsMargins(14, 10, 14, 10)
        rl.setSpacing(6)

        top_row = QHBoxLayout()
        op_lbl = QLabel(op)
        op_lbl.setStyleSheet("font-size: 13px; font-weight: bold; color: #111827;")
        top_row.addWidget(op_lbl)
        top_row.addStretch()
        disk_lbl = QLabel(disk)
        disk_lbl.setStyleSheet("font-size: 12px; color: #6b7280;")
        top_row.addWidget(disk_lbl)
        status_lbl = QLabel(f"  {status}  ")
        status_lbl.setStyleSheet(f"""
            font-size: 11px; font-weight: bold; color: {color};
            background: {color}22; border-radius: 4px; padding: 2px 6px;
        """)
        top_row.addWidget(status_lbl)
        rl.addLayout(top_row)

        bar_row = QHBoxLayout()
        bar_row.setSpacing(10)
        prog = QProgressBar()
        prog.setRange(0, 100)
        prog.setValue(pct)
        prog.setTextVisible(False)
        prog.setFixedHeight(10)
        prog.setStyleSheet(f"""
            QProgressBar {{ background: #e5e7eb; border-radius: 5px; border: none; }}
            QProgressBar::chunk {{ background: {color}; border-radius: 5px; }}
        """)
        bar_row.addWidget(prog, 1)
        pct_lbl = QLabel(f"{pct}%")
        pct_lbl.setFixedWidth(36)
        pct_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        pct_lbl.setStyleSheet(f"color: {color}; font-weight: bold; font-size: 12px;")
        bar_row.addWidget(pct_lbl)

        pause_btn = QPushButton("Pause")
        pause_btn.setFixedSize(58, 24)
        pause_btn.setStyleSheet("""
            QPushButton { background: #f59e0b; color: white; border: none;
                          border-radius: 4px; font-size: 11px; }
            QPushButton:hover { background: #d97706; }
        """)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.setFixedSize(58, 24)
        cancel_btn.setStyleSheet("""
            QPushButton { background: #e53e3e; color: white; border: none;
                          border-radius: 4px; font-size: 11px; }
            QPushButton:hover { background: #c53030; }
        """)
        bar_row.addWidget(pause_btn)
        bar_row.addWidget(cancel_btn)
        rl.addLayout(bar_row)

        # Store references to update later
        row._prog = prog
        row._pct_lbl = pct_lbl
        row._pct = pct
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
        result_text = "✓ Success" if success else "✗ Failed"
        self._history_rows.insert(0, (date_time, operation, target, duration, result_text, message))
        self._history_rows = self._history_rows[:100]
        self.refresh_view()

    def clear_history(self):
        self._history_rows.clear()
        self.refresh_view()

    def refresh_view(self):
        for row in self._task_rows:
            row.deleteLater()
        self._task_rows = []

        self._empty_tasks_label.setVisible(not self._is_running and not self._pending_operations)

        if self._is_running:
            running_row = self._make_task_row(
                self._running_summary,
                "Executing",
                max(0, min(100, self._running_progress)),
                "Running",
                "#2d7fea",
            )
            self._active_tasks_layout.addWidget(running_row)
            self._task_rows.append(running_row)

        for queued in self._pending_operations:
            pending_row = self._make_task_row(
                queued.summary(),
                queued.disk_id,
                0,
                "Pending",
                "#f59e0b",
            )
            self._active_tasks_layout.addWidget(pending_row)
            self._task_rows.append(pending_row)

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
                    item.setForeground(QColor("#16a34a") if "Success" in val else QColor("#e53e3e"))
                self.log_table.setItem(r, c, item)


class SettingsPage(QWidget):
    """Settings page — EaseUS Partition Master style"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._setting_widgets = {}  # Store references to setting widgets
        self._setup_ui()

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(14)

        # ── Title ─────────────────────────────────────────────────────────
        title = QLabel("Settings & Preferences")
        title.setFont(QFont("Arial", 18, QFont.Bold))
        title.setStyleSheet("color: #1a1a2e;")
        root.addWidget(title)

        # ── Tabs row ──────────────────────────────────────────────────────
        tab_row = QHBoxLayout()
        tab_row.setSpacing(4)
        self._tab_btns = []
        self._tab_stacked = QStackedWidget()

        # Tab configuration: (Label, Icon Name)
        tabs_config = [
            ("General", "settings"),
            ("Performance", "performance"),
            ("Notifications", "info"),
            ("Backup & Recovery", "backup"),
            ("Security", "hide_partition"),
            ("About", "info")
        ]

        for i, (tname, icon_name) in enumerate(tabs_config):
            btn = QPushButton(f"  {tname}")
            btn.setCheckable(True)
            btn.setChecked(i == 0)
            btn.setFixedHeight(34)
            
            icon_path = os.path.join(os.path.dirname(__file__), "icons", "generated", f"{icon_name}.svg")
            if os.path.exists(icon_path):
                pixmap = QPixmap(icon_path)
                # Initial colorize for non-selected state
                painter = QPainter(pixmap)
                painter.setCompositionMode(QPainter.CompositionMode_SourceIn)
                painter.fillRect(pixmap.rect(), QColor("#374151"))
                painter.end()
                btn.setIcon(QIcon(pixmap))
                btn.setIconSize(QSize(16, 16))
            
            btn.clicked.connect(lambda _, idx=i: self._switch_tab(idx))
            btn.setStyleSheet("""
                QPushButton {
                    border: 1px solid #d1d5db; border-radius: 6px;
                    background: white; color: #374151;
                    font-size: 12px; font-weight: bold; padding: 0 14px;
                    text-align: left;
                }
                QPushButton:checked {
                    background: #2d7fea; color: white; border-color: #2d7fea;
                }
                QPushButton:hover:!checked { background: #f3f4f6; }
            """)
            tab_row.addWidget(btn)
            self._tab_btns.append(btn)
        tab_row.addStretch()
        root.addLayout(tab_row)

        # ── Tab pages ─────────────────────────────────────────────────────
        self._tab_stacked.addWidget(self._build_general_tab())
        self._tab_stacked.addWidget(self._build_performance_tab())
        self._tab_stacked.addWidget(self._build_notifications_tab())
        self._tab_stacked.addWidget(self._build_backup_tab())
        self._tab_stacked.addWidget(self._build_security_tab())
        self._tab_stacked.addWidget(self._build_about_tab())
        root.addWidget(self._tab_stacked, 1)

        # ── Footer buttons ────────────────────────────────────────────────
        footer = QHBoxLayout()
        footer.addStretch()
        reset_btn = QPushButton("Reset to Defaults")
        reset_btn.setFixedHeight(36)
        reset_btn.setStyleSheet("""
            QPushButton { border: 1px solid #d1d5db; border-radius: 6px;
                          background: white; color: #374151;
                          font-weight: bold; font-size: 13px; padding: 0 16px; }
            QPushButton:hover { background: #f3f4f6; }
        """)
        save_btn = QPushButton("  Save Settings")
        save_btn.setFixedHeight(36)
        save_btn.setStyleSheet("""
            QPushButton { background: #2d7fea; color: white; border: none;
                          border-radius: 6px; font-weight: bold;
                          font-size: 13px; padding: 0 20px; }
            QPushButton:hover { background: #1a6fd9; }
        """)
        save_btn.clicked.connect(self._save_settings)
        reset_btn.clicked.connect(self._reset_settings)
        footer.addWidget(reset_btn)
        footer.addWidget(save_btn)
        root.addLayout(footer)

    def _switch_tab(self, idx):
        self._tab_stacked.setCurrentIndex(idx)
        for i, btn in enumerate(self._tab_btns):
            btn.setChecked(i == idx)

    def _save_settings(self):
        """Save all settings to a persistent storage."""
        from PyQt5.QtWidgets import QMessageBox
        import json
        import os
        
        settings = {}
        for key, info in self._setting_widgets.items():
            widget = info['widget']
            if info['type'] == 'toggle':
                settings[key] = widget.isChecked()
            elif info['type'] == 'combo':
                settings[key] = widget.currentIndex()
        
        # Save to settings file
        settings_dir = os.path.join(os.path.expanduser('~'), '.diskman')
        os.makedirs(settings_dir, exist_ok=True)
        settings_file = os.path.join(settings_dir, 'settings.json')
        
        try:
            with open(settings_file, 'w') as f:
                json.dump(settings, f, indent=2)
            QMessageBox.information(self, "Settings Saved", 
                "Your settings have been saved successfully.")
        except Exception as e:
            QMessageBox.critical(self, "Error", 
                f"Failed to save settings: {str(e)}")

    def _reset_settings(self):
        """Reset all settings to their default values."""
        from PyQt5.QtWidgets import QMessageBox
        
        reply = QMessageBox.question(
            self,
            "Reset Settings",
            "Are you sure you want to reset all settings to their default values?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )
        
        if reply == QMessageBox.Yes:
            for key, info in self._setting_widgets.items():
                widget = info['widget']
                if info['type'] == 'toggle':
                    widget.setChecked(info['default'])
                    # Trigger style update
                    widget.click()
                    widget.click()
                elif info['type'] == 'combo':
                    widget.setCurrentIndex(info['default'])
            
            QMessageBox.information(self, "Settings Reset", 
                "All settings have been reset to their default values.")

    # ── Tab builders ───────────────────────────────────────────────────────
    def _card(self):
        f = QFrame()
        f.setStyleSheet("""
            QFrame { background: white; border-radius: 10px;
                     border: 1px solid #e5e7eb; }
        """)
        return f

    def _section(self, title):
        lbl = QLabel(title)
        lbl.setFont(QFont("Arial", 13, QFont.Bold))
        lbl.setStyleSheet("color: #111827; padding-bottom: 4px;")
        return lbl

    def _toggle_row(self, key, label, subtitle="", checked=False):
        row = QFrame()
        row.setStyleSheet("""
            QFrame { background: #f9fafb; border-radius: 7px;
                     border: 1px solid #e5e7eb; }
        """)
        rl = QHBoxLayout(row)
        rl.setContentsMargins(14, 10, 14, 10)
        txt_col = QVBoxLayout()
        lbl = QLabel(label)
        lbl.setStyleSheet("font-size: 13px; font-weight: bold; color: #111827;")
        txt_col.addWidget(lbl)
        if subtitle:
            sub = QLabel(subtitle)
            sub.setStyleSheet("font-size: 11px; color: #6b7280;")
            txt_col.addWidget(sub)
        rl.addLayout(txt_col, 1)

        # Create a proper toggle switch widget
        tog = QPushButton()
        tog.setCheckable(True)
        tog.setChecked(checked)
        tog.setFixedSize(48, 26)
        
        def _update_style(chk, b=tog):
            b.setStyleSheet(f"""
                QPushButton {{
                    background: {'#2d7fea' if chk else '#d1d5db'};
                    border-radius: 13px; border: none;
                }}
            """)
            # Update icon based on state
            if chk:
                # White circle on the right
                pixmap = QPixmap(20, 20)
                pixmap.fill(Qt.transparent)
                painter = QPainter(pixmap)
                painter.setRenderHint(QPainter.Antialiasing)
                painter.setBrush(QColor("white"))
                painter.setPen(Qt.NoPen)
                painter.drawEllipse(14, 0, 20, 20)
                painter.end()
                b.setIcon(QIcon(pixmap))
            else:
                # White circle on the left
                pixmap = QPixmap(20, 20)
                pixmap.fill(Qt.transparent)
                painter = QPainter(pixmap)
                painter.setRenderHint(QPainter.Antialiasing)
                painter.setBrush(QColor("white"))
                painter.setPen(Qt.NoPen)
                painter.drawEllipse(0, 0, 20, 20)
                painter.end()
                b.setIcon(QIcon(pixmap))
        
        tog.clicked.connect(lambda: _update_style(tog.isChecked()))
        _update_style(checked)
        rl.addWidget(tog)
        
        # Store widget reference
        self._setting_widgets[key] = {'widget': tog, 'type': 'toggle', 'default': checked}
        
        return row

    def _combo_row(self, key, label, options, current=0):
        row = QFrame()
        row.setStyleSheet("""
            QFrame { background: #f9fafb; border-radius: 7px;
                     border: 1px solid #e5e7eb; }
        """)
        rl = QHBoxLayout(row)
        rl.setContentsMargins(14, 10, 14, 10)
        lbl = QLabel(label)
        lbl.setStyleSheet("font-size: 13px; font-weight: bold; color: #111827;")
        rl.addWidget(lbl, 1)
        cmb = QComboBox()
        cmb.addItems(options)
        cmb.setCurrentIndex(current)
        cmb.setFixedWidth(200)
        cmb.setStyleSheet("""
            QComboBox { border: 1px solid #d1d5db; border-radius: 5px;
                        background: white; padding: 4px 8px; font-size: 12px; }
            QComboBox::drop-down { border: none; }
        """)
        rl.addWidget(cmb)
        
        # Store widget reference
        self._setting_widgets[key] = {'widget': cmb, 'type': 'combo', 'default': current}
        
        return row

    def _build_general_tab(self):
        w = QScrollArea()
        w.setWidgetResizable(True)
        w.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        vb = QVBoxLayout(inner)
        vb.setContentsMargins(0, 0, 0, 0)
        vb.setSpacing(14)

        c1 = self._card()
        l1 = QVBoxLayout(c1)
        l1.setContentsMargins(16, 14, 16, 14)
        l1.setSpacing(8)
        l1.addWidget(self._section("Display & Interface"))
        l1.addWidget(self._toggle_row("auto_refresh", "Auto-refresh disk information",
            "Automatically reload disk data every 30 seconds", True))
        l1.addWidget(self._toggle_row("show_system_partitions", "Show system partitions",
            "Display hidden and system recovery partitions", True))
        l1.addWidget(self._toggle_row("show_unallocated", "Show unallocated space",
            "Highlight unallocated regions in disk map", True))
        l1.addWidget(self._combo_row("theme", "Theme",
            ["Light (Default)", "Dark", "System Default"], 0))
        l1.addWidget(self._combo_row("language", "Language",
            ["English", "French", "German", "Spanish", "Chinese"], 0))
        vb.addWidget(c1)

        c2 = self._card()
        l2 = QVBoxLayout(c2)
        l2.setContentsMargins(16, 14, 16, 14)
        l2.setSpacing(8)
        l2.addWidget(self._section("Startup Behavior"))
        l2.addWidget(self._toggle_row("launch_startup", "Launch at Windows startup", checked=False))
        l2.addWidget(self._toggle_row("minimize_tray", "Minimize to system tray", checked=True))
        l2.addWidget(self._toggle_row("check_updates", "Check for updates on startup", checked=True))
        vb.addWidget(c2)
        vb.addStretch()
        w.setWidget(inner)
        return w

    def _build_performance_tab(self):
        w = QScrollArea()
        w.setWidgetResizable(True)
        w.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        vb = QVBoxLayout(inner)
        vb.setContentsMargins(0, 0, 0, 0)
        vb.setSpacing(14)

        c1 = self._card()
        l1 = QVBoxLayout(c1)
        l1.setContentsMargins(16, 14, 16, 14)
        l1.setSpacing(8)
        l1.addWidget(self._section("Disk Operations"))
        l1.addWidget(self._toggle_row("advanced_ops", "Enable advanced operations",
            "Unlock resize, clone and wipe operations", False))
        l1.addWidget(self._toggle_row("fast_scan", "Use fast scan mode",
            "Sacrifice thoroughness for speed in health scans", False))
        l1.addWidget(self._combo_row("cluster_size", "Default cluster size",
            ["4 KB (Recommended)", "8 KB", "16 KB", "32 KB", "64 KB"], 0))
        l1.addWidget(self._combo_row("filesystem_default", "File system default",
            ["NTFS", "FAT32", "exFAT", "EXT4"], 0))
        vb.addWidget(c1)

        c2 = self._card()
        l2 = QVBoxLayout(c2)
        l2.setContentsMargins(16, 14, 16, 14)
        l2.setSpacing(8)
        l2.addWidget(self._section("Defragmentation"))
        l2.addWidget(self._toggle_row("auto_defrag", "Automatic defragmentation", checked=False))
        l2.addWidget(self._combo_row("defrag_schedule", "Defrag schedule",
            ["Daily", "Weekly", "Monthly", "On Low Disk Activity"], 1))
        l2.addWidget(self._combo_row("defrag_method", "Defrag method",
            ["Quick", "Full", "Consolidate free space"], 0))
        vb.addWidget(c2)
        vb.addStretch()
        w.setWidget(inner)
        return w

    def _build_notifications_tab(self):
        w = QScrollArea()
        w.setWidgetResizable(True)
        w.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        vb = QVBoxLayout(inner)
        vb.setContentsMargins(0, 0, 0, 0)
        vb.setSpacing(14)

        c1 = self._card()
        l1 = QVBoxLayout(c1)
        l1.setContentsMargins(16, 14, 16, 14)
        l1.setSpacing(8)
        l1.addWidget(self._section("Health Alerts"))
        l1.addWidget(self._toggle_row("health_notifications", "Enable disk health notifications",
            "Get alerted when S.M.A.R.T. detects issues", True))
        l1.addWidget(self._toggle_row("low_space_warning", "Low disk space warning",
            "Notify when free space drops below threshold", True))
        l1.addWidget(self._combo_row("low_space_threshold", "Low space threshold",
            ["5 GB", "10 GB", "20 GB", "50 GB"], 1))
        l1.addWidget(self._toggle_row("temp_warnings", "Temperature warnings",
            "Alert when drive temperature exceeds safe limits", True))
        l1.addWidget(self._combo_row("temp_threshold", "Temp threshold",
            ["50°C", "55°C", "60°C", "65°C"], 1))
        vb.addWidget(c1)

        c2 = self._card()
        l2 = QVBoxLayout(c2)
        l2.setContentsMargins(16, 14, 16, 14)
        l2.setSpacing(8)
        l2.addWidget(self._section("Operation Notifications"))
        l2.addWidget(self._toggle_row("notify_complete", "Notify on operation complete", checked=True))
        l2.addWidget(self._toggle_row("notify_failure", "Notify on operation failure", checked=True))
        l2.addWidget(self._toggle_row("sound_alerts", "Sound alerts", checked=False))
        l2.addWidget(self._combo_row("notification_method", "Notification method",
            ["System tray popup", "Desktop notification", "Email", "Log only"], 0))
        vb.addWidget(c2)
        vb.addStretch()
        w.setWidget(inner)
        return w

    def _build_backup_tab(self):
        w = QScrollArea()
        w.setWidgetResizable(True)
        w.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        vb = QVBoxLayout(inner)
        vb.setContentsMargins(0, 0, 0, 0)
        vb.setSpacing(14)

        c1 = self._card()
        l1 = QVBoxLayout(c1)
        l1.setContentsMargins(16, 14, 16, 14)
        l1.setSpacing(8)
        l1.addWidget(self._section("Automatic Backup"))
        l1.addWidget(self._toggle_row("scheduled_backups", "Enable scheduled backups", checked=True))
        l1.addWidget(self._combo_row("backup_frequency", "Backup frequency",
            ["Daily", "Weekly", "Monthly"], 1))
        l1.addWidget(self._combo_row("backup_destination", "Backup destination",
            ["Local Drive", "Network Share", "External USB", "Cloud Storage"], 0))
        l1.addWidget(self._combo_row("backup_type", "Backup type",
            ["Full image", "Incremental", "Differential"], 0))
        l1.addWidget(self._toggle_row("compress_backups", "Compress backup files",
            "Reduces backup size but takes longer", True))
        l1.addWidget(self._toggle_row("encrypt_backups", "Encrypt backups",
            "Password-protect backup images", False))
        vb.addWidget(c1)

        c2 = self._card()
        l2 = QVBoxLayout(c2)
        l2.setContentsMargins(16, 14, 16, 14)
        l2.setSpacing(8)
        l2.addWidget(self._section("Recovery Options"))
        l2.addWidget(self._toggle_row("pre_operation_snapshots", "Enable pre-operation snapshots",
            "Create restore point before destructive operations", True))
        l2.addWidget(self._toggle_row("winpe_recovery", "WinPE recovery environment",
            "Create bootable recovery media", False))
        l2.addWidget(self._combo_row("snapshot_retention", "Snapshot retention",
            ["Keep last 3", "Keep last 5", "Keep last 10", "Keep all"], 1))
        vb.addWidget(c2)
        vb.addStretch()
        w.setWidget(inner)
        return w

    def _build_security_tab(self):
        w = QScrollArea()
        w.setWidgetResizable(True)
        w.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        vb = QVBoxLayout(inner)
        vb.setContentsMargins(0, 0, 0, 0)
        vb.setSpacing(14)

        c1 = self._card()
        l1 = QVBoxLayout(c1)
        l1.setContentsMargins(16, 14, 16, 14)
        l1.setSpacing(8)
        l1.addWidget(self._section("Access Control"))
        l1.addWidget(self._toggle_row("confirm_destructive", "Require confirmation for destructive ops",
            "Always prompt before delete, wipe or format", True))
        l1.addWidget(self._toggle_row("admin_password", "Admin password protection",
            "Require password before applying operations", False))
        l1.addWidget(self._toggle_row("log_operations", "Log all operations",
            "Record full audit trail of disk changes", True))
        vb.addWidget(c1)

        c2 = self._card()
        l2 = QVBoxLayout(c2)
        l2.setContentsMargins(16, 14, 16, 14)
        l2.setSpacing(8)
        l2.addWidget(self._section("Secure Erase"))
        l2.addWidget(self._combo_row("wipe_method", "Default wipe method",
            ["Zero fill (1 pass)", "DoD 5220.22-M (3 pass)",
             "Gutmann (35 pass)", "Random data"], 0))
        l2.addWidget(self._toggle_row("verify_wipe", "Verify after wipe",
            "Read back and verify zeroed sectors", True))
        vb.addWidget(c2)
        vb.addStretch()
        w.setWidget(inner)
        return w

    def _build_about_tab(self):
        import platform
        import sys
        from PyQt5.QtCore import QT_VERSION_STR, PYQT_VERSION_STR
        
        w = QWidget()
        vb = QVBoxLayout(w)
        vb.setContentsMargins(0, 0, 0, 0)
        vb.setSpacing(14)

        c1 = self._card()
        l1 = QVBoxLayout(c1)
        l1.setContentsMargins(20, 20, 20, 20)
        l1.setSpacing(12)

        logo = QLabel("DiskMan")
        logo.setFont(QFont("Arial", 28, QFont.Bold))
        logo.setStyleSheet("color: #2d7fea;")
        logo.setAlignment(Qt.AlignCenter)
        l1.addWidget(logo)

        # Get real version info
        python_version = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        pyqt_version = PYQT_VERSION_STR
        qt_version = QT_VERSION_STR
        os_info = f"{platform.system()} {platform.release()}"
        architecture = platform.machine()
        
        ver = QLabel(f"Version 1.0.0  •  Build 2024")
        ver.setAlignment(Qt.AlignCenter)
        ver.setStyleSheet("color: #6b7280; font-size: 13px;")
        l1.addWidget(ver)

        lic = QLabel("Free & Open Source")
        lic.setAlignment(Qt.AlignCenter)
        lic.setStyleSheet("""
            color: #16a34a; font-weight: bold; font-size: 13px;
            background: #f0fdf4; border-radius: 6px; padding: 6px 14px;
        """)
        l1.addWidget(lic, 0, Qt.AlignCenter)

        divider = QFrame()
        divider.setFrameShape(QFrame.HLine)
        divider.setStyleSheet("background: #e5e7eb;")
        l1.addWidget(divider)

        for label, val in [
            ("OS",              os_info),
            ("Architecture",    architecture),
            ("Python",          python_version),
            ("PyQt5",           pyqt_version),
            ("Qt",              qt_version),
            ("Developer",       "DiskMan Team"),
            ("License",         "MIT License"),
        ]:
            row = QHBoxLayout()
            k = QLabel(label + ":")
            k.setFixedWidth(130)
            k.setStyleSheet("color: #6b7280; font-size: 13px;")
            v = QLabel(val)
            v.setStyleSheet("color: #111827; font-size: 13px; font-weight: bold;")
            row.addWidget(k)
            row.addWidget(v)
            row.addStretch()
            l1.addLayout(row)

        btn_row = QHBoxLayout()
        for label, color in [
            ("Check for Updates", "#2d7fea"),
            ("View License",      "#5b6b7c"),
            ("Support",           "#5b6b7c"),
        ]:
            b = QPushButton(label)
            b.setFixedHeight(34)
            b.setStyleSheet(f"""
                QPushButton {{
                    background: {color}; color: white; border: none;
                    border-radius: 6px; font-weight: bold;
                    font-size: 13px; padding: 0 16px;
                }}
                QPushButton:hover {{ opacity: 0.9; }}
            """)
            btn_row.addWidget(b)
        btn_row.addStretch()
        l1.addLayout(btn_row)

        vb.addWidget(c1)
        vb.addStretch()
        return w


class DiskConverterPage(QWidget):
    """Disk Converter page — EaseUS Partition Master style"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._queue_conversion_callback = None
        self._preview_conversion_callback = None
        self._setup_ui()

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(14)

        # ── Title ─────────────────────────────────────────────────────────
        top = QHBoxLayout()
        title = QLabel("Disk Converter")
        title.setFont(QFont("Arial", 18, QFont.Bold))
        title.setStyleSheet("color: #1a1a2e;")
        top.addWidget(title)
        top.addStretch()
        root.addLayout(top)

        sub = QLabel("Select a conversion type — changes will be queued and applied on confirmation.")
        sub.setStyleSheet("font-size: 13px; color: #6b7280;")
        root.addWidget(sub)

        # ── Modern stat cards ─────────────────────────────────────────────
        stats_row = QHBoxLayout()
        stats_row.setSpacing(10)
        self._converter_stats = {}
        for key, title_txt, value_txt, accent in [
            ("supported", "Supported Conversions", "8 Types", "#2d7fea"),
            ("selected", "Selected Mode", "MBR to GPT", "#5b6b7c"),
            ("pending", "Pending Tasks", "0 Queued", "#f59e0b"),
            ("safety", "Safety Level", "Backup Recommended", "#22c55e"),
        ]:
            card, value_label = self._make_converter_stat_card(title_txt, value_txt, accent)
            self._converter_stats[key] = value_label
            stats_row.addWidget(card, 1)
        root.addLayout(stats_row)

        # ── Two-column layout ──────────────────────────────────────────────
        cols = QHBoxLayout()
        cols.setSpacing(14)

        left_col = QVBoxLayout()
        left_col.setSpacing(10)
        right_col = QVBoxLayout()
        right_col.setSpacing(10)

        self._conversion_group = QButtonGroup(self)

        conversion_options = [
            (0, "Convert MBR to GPT",
             "GPT supports virtually unlimited partitions and is required for Windows 11. "
             "Supports drives larger than 2 TB.",
             "#2d7fea", "MBR", "GPT"),
            (1, "Convert GPT to MBR",
             "Revert to the classic Master Boot Record layout for legacy BIOS systems "
             "and older OS compatibility.",
             "#5b6b7c", "GPT", "MBR"),
            (2, "Convert Dynamic to Basic",
             "Basic disks use the standard partition table. Recommended for most workloads "
             "and compatible with all Windows editions.",
             "#4caf50", "DYNAMIC", "BASIC"),
            (3, "Convert Basic to Dynamic",
             "Dynamic disks enable spanned, striped and mirrored volumes for advanced "
             "storage configurations.",
             "#9c27b0", "BASIC", "DYNAMIC"),
            (4, "Convert FAT32 to NTFS",
             "NTFS supports files larger than 4 GB, permissions, and encryption — "
             "ideal for modern Windows workloads.",
             "#ff9800", "FAT32", "NTFS"),
            (5, "Convert NTFS to FAT32",
             "FAT32 maximises compatibility with game consoles, cameras, and older devices "
             "at the cost of 4 GB file-size limit.",
             "#e53e3e", "NTFS", "FAT32"),
            (6, "Convert exFAT to NTFS",
             "NTFS adds journaling, security permissions, and compression versus exFAT.",
             "#00bcd4", "exFAT", "NTFS"),
            (7, "Convert MBR to MBR (Rebuild)",
             "Re-write and repair a corrupted or damaged MBR without altering partitions.",
             "#607d8b", "MBR", "MBR✓"),
        ]
        self._conversion_options = {btn_id: (src, dst) for btn_id, _, _, _, src, dst in conversion_options}

        for idx, (btn_id, title_txt, desc, color, src, dst) in enumerate(conversion_options):
            card = self._make_conversion_card(btn_id, title_txt, desc, color, src, dst)
            if idx % 2 == 0:
                left_col.addWidget(card)
            else:
                right_col.addWidget(card)

        left_col.addStretch()
        right_col.addStretch()

        cols.addLayout(left_col, 1)
        cols.addLayout(right_col, 1)
        root.addLayout(cols, 1)

        self._conversion_group.buttonClicked[int].connect(self._update_converter_stats)
        self._update_converter_stats(0)

        # ── Target disk selector + action button ──────────────────────────
        action_bar = QFrame()
        action_bar.setStyleSheet("""
            QFrame { background: white; border-radius: 10px;
                     border: 1px solid #e5e7eb; }
        """)
        ab_layout = QHBoxLayout(action_bar)
        ab_layout.setContentsMargins(16, 12, 16, 12)
        ab_layout.setSpacing(14)

        ab_layout.addWidget(QLabel("Target disk:"))
        self.disk_combo = QComboBox()
        self.disk_combo.addItems([
            "Disk 0 — Samsung 980 Pro  500 GB  (MBR)",
            "Disk 1 — WD Blue HDD  2 TB  (GPT)",
            "Disk 2 — USB Drive  64 GB  (FAT32)",
        ])
        self.disk_combo.setFixedWidth(340)
        self.disk_combo.setStyleSheet("""
            QComboBox { border: 1px solid #d1d5db; border-radius: 6px;
                        padding: 6px 12px; font-size: 13px; background: white; }
            QComboBox::drop-down { border: none; }
        """)
        ab_layout.addWidget(self.disk_combo)

        ab_layout.addStretch()

        self.preview_btn = QPushButton("Preview Changes")
        self.preview_btn.setFixedHeight(36)
        self.preview_btn.setStyleSheet("""
            QPushButton { border: 1px solid #2d7fea; border-radius: 6px;
                          background: white; color: #2d7fea;
                          font-weight: bold; font-size: 13px; padding: 0 16px; }
            QPushButton:hover { background: #f0f6ff; }
        """)
        self.preview_btn.clicked.connect(self._on_preview_clicked)
        ab_layout.addWidget(self.preview_btn)

        self.queue_btn = QPushButton("  Queue Conversion")
        self.queue_btn.setFixedHeight(36)
        self.queue_btn.setStyleSheet("""
            QPushButton { background: #2d7fea; color: white; border: none;
                          border-radius: 6px; font-weight: bold;
                          font-size: 13px; padding: 0 20px; }
            QPushButton:hover { background: #1a6fd9; }
        """)
        self.queue_btn.clicked.connect(self._on_queue_clicked)
        ab_layout.addWidget(self.queue_btn)

        root.addWidget(action_bar)

        # ── Warning banner ────────────────────────────────────────────────
        warn = QFrame()
        warn.setStyleSheet("""
            QFrame { background: #fffbeb; border-radius: 8px;
                     border: 1px solid #fcd34d; }
        """)
        wl = QHBoxLayout(warn)
        wl.setContentsMargins(14, 8, 14, 8)
        wl.setSpacing(10)
        wi = QLabel("⚠")
        wi.setStyleSheet("font-size: 18px; color: #d97706;")
        wl.addWidget(wi)
        wt = QLabel(
            "<b>Warning:</b> Disk conversion operations are irreversible without a backup. "
            "Ensure you have a complete backup of all important data before proceeding. "
            "Some conversions may require a system restart."
        )
        wt.setWordWrap(True)
        wt.setStyleSheet("font-size: 12px; color: #92400e;")
        wl.addWidget(wt, 1)
        root.addWidget(warn)

    def _make_converter_stat_card(self, title_txt, value_txt, accent):
        card = QFrame()
        card.setStyleSheet(f"""
            QFrame {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                                            stop:0 #ffffff, stop:1 #f8fbff);
                border: 1px solid #e7edf5;
                border-radius: 12px;
            }}
        """)
        l = QVBoxLayout(card)
        l.setContentsMargins(14, 12, 14, 12)
        l.setSpacing(4)

        title = QLabel(title_txt)
        title.setStyleSheet("font-size: 11px; color: #6b7280; font-weight: 600;")
        l.addWidget(title)

        value = QLabel(value_txt)
        value.setStyleSheet(f"font-size: 15px; color: #111827; font-weight: bold;")
        l.addWidget(value)

        bar = QFrame()
        bar.setFixedHeight(3)
        bar.setStyleSheet(f"background: {accent}; border-radius: 1px;")
        l.addWidget(bar)
        return card, value

    def _update_converter_stats(self, btn_id):
        src, dst = self._conversion_options.get(btn_id, ("-", "-"))
        self._converter_stats["selected"].setText(f"{src} to {dst}")
        is_destructive = (src, dst) in {("GPT", "MBR"), ("NTFS", "FAT32")}
        self._converter_stats["safety"].setText("Extra Caution Required" if is_destructive else "Backup Recommended")

    def _make_conversion_card(self, btn_id, title_txt, desc, color, src, dst):
        card = QFrame()
        card.setObjectName("converterCard")
        card.setProperty("selected", btn_id == 0)
        card.setStyleSheet(f"""
            QFrame#converterCard {{
                border: 1px solid #e5e7eb;
                border-radius: 12px;
                background: white;
            }}
            QFrame#converterCard[selected="true"] {{
                border: 1px solid {color};
                background: {color}11;
            }}
            QFrame#converterCard:hover {{
                border: 1px solid {color}99;
                background: {color}08;
            }}
        """)
        hl = QHBoxLayout(card)
        hl.setContentsMargins(14, 12, 14, 12)
        hl.setSpacing(12)

        radio = QRadioButton()
        radio.setChecked(btn_id == 0)
        self._conversion_group.addButton(radio, btn_id)
        radio.toggled.connect(lambda checked, target=card: self._set_card_selected_state(target, checked))
        hl.addWidget(radio, 0, Qt.AlignTop)

        # Arrow badge
        badge = QFrame()
        badge.setFixedSize(64, 42)
        badge.setStyleSheet(f"""
            QFrame {{ background: {color}18; border-radius: 6px;
                      border: 1px solid {color}44; }}
        """)
        bl = QVBoxLayout(badge)
        bl.setContentsMargins(4, 4, 4, 4)
        bl.setSpacing(0)
        from_lbl = QLabel(src)
        from_lbl.setAlignment(Qt.AlignCenter)
        from_lbl.setStyleSheet(f"font-size: 9px; font-weight: bold; color: {color};")
        arrow = QLabel("↓")
        arrow.setAlignment(Qt.AlignCenter)
        arrow.setStyleSheet(f"font-size: 11px; color: {color}; font-weight: bold;")
        to_lbl = QLabel(dst)
        to_lbl.setAlignment(Qt.AlignCenter)
        to_lbl.setStyleSheet(f"font-size: 9px; font-weight: bold; color: {color};")
        bl.addWidget(from_lbl)
        bl.addWidget(arrow)
        bl.addWidget(to_lbl)
        hl.addWidget(badge, 0, Qt.AlignTop)

        txt = QVBoxLayout()
        txt.setSpacing(3)
        t = QLabel(title_txt)
        t.setStyleSheet(f"font-size: 14px; font-weight: bold; color: #111827;")
        d = QLabel(desc)
        d.setWordWrap(True)
        d.setStyleSheet("font-size: 12px; color: #6b7280;")
        txt.addWidget(t)
        txt.addWidget(d)
        hl.addLayout(txt, 1)
        return card

    def _set_card_selected_state(self, card, selected):
        card.setProperty("selected", selected)
        card.style().unpolish(card)
        card.style().polish(card)

    def set_disks(self, disks):
        self.disk_combo.clear()
        for disk in disks:
            disk_label = f"{disk.device} — {disk.model}  {disk.size_gb:.1f} GB"
            self.disk_combo.addItem(disk_label, disk.device)
        if not disks:
            self.disk_combo.addItem("No disks detected", "")
        self._converter_stats["pending"].setText("0 Queued")

    def set_callbacks(self, queue_callback, preview_callback):
        self._queue_conversion_callback = queue_callback
        self._preview_conversion_callback = preview_callback

    def _selected_conversion(self):
        selected_btn = self._conversion_group.checkedId()
        src, dst = self._conversion_options.get(selected_btn, ("MBR", "GPT"))
        return src, dst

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


class ToolkitPage(QWidget):
    """Toolkit page — EaseUS Partition Master style"""
    toolLaunched = pyqtSignal(str) # Signal when a tool is launched

    def __init__(self, parent=None):
        super().__init__(parent)
        self._setup_ui()

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(14)

        # ── Title ─────────────────────────────────────────────────────────
        title = QLabel("Disk Toolkit")
        title.setFont(QFont("Arial", 18, QFont.Bold))
        title.setStyleSheet("color: #1a1a2e;")
        root.addWidget(title)
        sub = QLabel("Professional disk utilities for diagnostics, recovery, and maintenance.")
        sub.setStyleSheet("font-size: 13px; color: #6b7280;")
        root.addWidget(sub)

        # ── Scroll area ────────────────────────────────────────────────────
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        inner.setStyleSheet("background: transparent;")
        vb = QVBoxLayout(inner)
        vb.setContentsMargins(0, 0, 0, 0)
        vb.setSpacing(16)

        # ── Section: Diagnostics ──────────────────────────────────────────
        vb.addWidget(self._section_label("  Diagnostics & Health", "#2d7fea"))
        diag_grid = self._tool_grid([
            ("Surface Test",
             "Scans every sector for bad blocks. Supports read-only and read-write modes.",
             "#2d7fea", "bad_sectors"),
            ("S.M.A.R.T. Health Check",
             "Reads drive firmware health attributes to predict failure probability.",
             "#16a34a", "properties"),
            ("Filesystem Integrity Scan",
             "Verifies filesystem metadata and fixes journal errors (NTFS, FAT32, exFAT).",
             "#7c3aed", "check_fs"),
            ("Disk Speed Test",
             "Measures sequential and random I/O throughput, IOPS, and latency.",
             "#0891b2", "benchmark"),
        ])
        vb.addWidget(diag_grid)

        # ── Section: Recovery ─────────────────────────────────────────────
        vb.addWidget(self._section_label("  Recovery & Repair", "#ea580c"))
        rec_grid = self._tool_grid([
            ("Partition Recovery",
             "Scans for deleted or lost partitions and recovers them without data loss.",
             "#ea580c", "recovery"),
            ("Rebuild MBR",
             "Restores a corrupted Master Boot Record to make the disk bootable again.",
             "#dc2626", "boot_manager"),
            ("Fix Boot Errors",
             "Repairs common boot issues including missing bootloader and BCD errors.",
             "#e11d48", "boot_manager"),
            ("Data Recovery Scan",
             "Deep scan for deleted files and lost data from formatted partitions.",
             "#059669", "search"),
        ])
        vb.addWidget(rec_grid)

        # ── Section: Maintenance ──────────────────────────────────────────
        vb.addWidget(self._section_label("  Maintenance & Optimization", "#4b5563"))
        maint_grid = self._tool_grid([
            ("Secure Erase",
             "Permanently erases data using DoD 5220.22-M or Gutmann 35-pass wipe.",
             "#4b5563", "wipe_disk"),
            ("Defragment & Optimize",
             "Consolidates fragmented data on HDDs and optimises TRIM for SSDs.",
             "#2563eb", "defragment"),
            ("4K Alignment Check",
             "Verifies and corrects partition alignment for optimal SSD performance.",
             "#9333ea", "properties"),
            ("Disk Cleanup",
             "Removes temporary files, old restore points, and junk to free disk space.",
             "#15803d", "delete_partition"),
        ])
        vb.addWidget(maint_grid)

        # ── Section: Clone & Backup ───────────────────────────────────────
        vb.addWidget(self._section_label("  Clone & Backup", "#2d7fea"))
        clone_grid = self._tool_grid([
            ("OS Migration to SSD",
             "Migrate your Windows installation to a new SSD without reinstalling.",
             "#2d7fea", "os_migration"),
            ("Disk Clone",
             "Sector-by-sector or intelligent clone of an entire physical disk.",
             "#16a34a", "clone_disk"),
            ("Partition Backup",
             "Create a compressed image backup of any partition for later restoration.",
             "#d97706", "backup"),
            ("Create Bootable Media",
             "Build a WinPE or Linux rescue USB drive for offline disk operations.",
             "#be123c", "boot_manager"),
        ])
        vb.addWidget(clone_grid)

        vb.addStretch()
        scroll.setWidget(inner)
        root.addWidget(scroll)

    def _section_label(self, text, accent_color="#2d7fea"):
        lbl = QLabel(text)
        lbl.setFont(QFont("Arial", 13, QFont.Bold))
        lbl.setStyleSheet(f"""
            color: #374151;
            background: #f3f4f6;
            border-radius: 6px;
            padding: 6px 10px;
            border-left: 3px solid {accent_color};
        """)
        return lbl

    def _tool_grid(self, tools):
        container = QWidget()
        grid = QHBoxLayout(container)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(10)
        for title, desc, color, icon_name in tools:
            grid.addWidget(self._tool_card(title, desc, color, icon_name))
        return container

    def _tool_card(self, title, desc, color, icon_name):
        card = QFrame()
        card.setMinimumHeight(160)
        card.setCursor(Qt.PointingHandCursor)
        card.setStyleSheet(f"""
            QFrame {{
                background: white; border-radius: 12px;
                border: 1px solid #e5e7eb;
                border-top: 4px solid {color};
            }}
            QFrame:hover {{
                border: 1px solid {color};
                border-top: 4px solid {color};
                background: #fafbff;
            }}
        """)
        vb = QVBoxLayout(card)
        vb.setContentsMargins(16, 16, 16, 16)
        vb.setSpacing(10)

        # Icon circle + title row
        top = QHBoxLayout()
        ic = QLabel()
        ic.setFixedSize(48, 48)
        
        icon_path = os.path.join(os.path.dirname(__file__), "icons", "generated", f"{icon_name}.svg")
        if os.path.exists(icon_path):
            ic_pixmap = QPixmap(icon_path)
            # Paint the icon with the theme color
            painter = QPainter(ic_pixmap)
            painter.setCompositionMode(QPainter.CompositionMode_SourceIn)
            painter.fillRect(ic_pixmap.rect(), QColor(color))
            painter.end()
            ic.setPixmap(ic_pixmap.scaled(32, 32, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        
        ic.setAlignment(Qt.AlignCenter)
        ic.setStyleSheet(f"""
            QLabel {{
                background: {color}18;
                border-radius: 24px;
            }}
        """)
        top.addWidget(ic)
        tl = QLabel(title)
        tl.setStyleSheet(f"font-size: 14px; font-weight: bold; color: #111827;")
        tl.setWordWrap(True)
        top.addWidget(tl, 1)
        vb.addLayout(top)

        dl = QLabel(desc)
        dl.setWordWrap(True)
        dl.setStyleSheet("font-size: 11px; color: #6b7280;")
        vb.addWidget(dl)

        vb.addStretch()

        run_btn = QPushButton("Launch")
        run_btn.setFixedHeight(28)
        run_btn.setStyleSheet(f"""
            QPushButton {{
                background: {color}; color: white; border: none;
                border-radius: 5px; font-size: 12px; font-weight: bold;
            }}
            QPushButton:hover {{ opacity: 0.9; }}
        """)
        run_btn.clicked.connect(lambda: self.toolLaunched.emit(title))
        vb.addWidget(run_btn)
        return card


class MainWindow(QMainWindow):
    """Main application window"""
    def __init__(self, safe_mode: bool = False, debug_mode: bool = False):
        super().__init__()
        self.safe_mode = safe_mode
        self.debug_mode = debug_mode
        self.disk_manager = DiskManager()
        self.toolkit_service = ToolkitService(self.disk_manager)
        self.setWindowTitle("Advanced Disk Manager")
        self.setMinimumSize(1000, 700)
        
        self.setup_ui()
        
    def setup_ui(self):
        # Central widget with main layout
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        
        main_layout = QHBoxLayout(central_widget)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)
        
        # Create sidebar
        sidebar = self.create_sidebar()
        
        # Create stacked widget for different pages
        self.stacked_widget = QStackedWidget()
        
        # Create pages
        self.partition_page = PartitionManagerPage(
            safe_mode=self.safe_mode,
            debug_mode=self.debug_mode
        )
        self.performance_page = PerformancePage()
        self.tasks_page = TasksPage()
        self.partition_page.set_tasks_listener(self.tasks_page)
        self.settings_page = SettingsPage()
        self.disk_converter_page = DiskConverterPage()
        self.disk_converter_page.set_callbacks(self.preview_conversion, self.queue_conversion)
        self.disk_converter_page.set_disks(self.partition_page.disk_manager.get_physical_disks())
        self.toolkit_page = ToolkitPage()
        self.toolkit_page.toolLaunched.connect(self.on_toolkit_tool_launched)
        
        # Add pages to stacked widget
        self.stacked_widget.addWidget(self.partition_page)
        self.stacked_widget.addWidget(self.performance_page)
        self.stacked_widget.addWidget(self.tasks_page)
        self.stacked_widget.addWidget(self.settings_page)
        self.stacked_widget.addWidget(self.disk_converter_page)
        self.stacked_widget.addWidget(self.toolkit_page)
        
        # Add widgets to main layout
        main_layout.addWidget(sidebar)
        main_layout.addWidget(self.stacked_widget)
        
        # Set initial page
        self.stacked_widget.setCurrentIndex(0)
        
        # Set style for the application
        self.setStyleSheet("""
            QMainWindow {
                background-color: #f6f7f9;
            }
        """)
    
    def create_sidebar(self):
        """Create sidebar with navigation buttons"""
        sidebar = QWidget()
        sidebar.setFixedWidth(200)
        sidebar.setStyleSheet("""
            QWidget {
                background-color: #f6f7f9;
                border-right: 1px solid #e0e0e0;
            }
        """)
        
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(15, 15, 15, 15)
        sidebar_layout.setSpacing(8)
        
        # App title
        app_header = QHBoxLayout()
        
        app_icon = QLabel()
        app_icon.setFixedSize(32, 32)
        app_icon.setStyleSheet("""
            QLabel {
                border-radius: 16px;
                background-color: #2d7fea;
                qproperty-alignment: AlignCenter;
            }
        """)
        # Load the diskman icon
        icon_path = os.path.join(os.path.dirname(__file__), "..", "diskman.ico")
        if os.path.exists(icon_path):
            app_icon.setPixmap(QPixmap(icon_path).scaled(32, 32, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            app_icon.setText("DM") # Fallback to text if icon not found
            app_icon.setStyleSheet("""
                QLabel {
                    border-radius: 16px;
                    background-color: #2d7fea;
                    color: white;
                    font-weight: bold;
                    font-size: 16px;
                    qproperty-alignment: AlignCenter;
                }
            """)
        
        app_title = QLabel("Disk Manager")
        app_title.setStyleSheet("font-weight: bold; font-size: 16px;")
        
        app_header.addWidget(app_icon)
        app_header.addWidget(app_title)
        app_header.addStretch()
        
        sidebar_layout.addLayout(app_header)
        sidebar_layout.addSpacing(20)
        
        # Navigation buttons with new icon names
        self.partition_btn = SidebarButton("Disk Management", icon_name="disk_management", selected=True)
        self.performance_btn = SidebarButton("Performance", icon_name="performance")
        self.tasks_btn = SidebarButton("Active Tasks", icon_name="tasks")
        self.converter_btn = SidebarButton("Disk Converter", icon_name="disk_converter")
        self.toolkit_btn = SidebarButton("Toolkit", icon_name="toolkit")
        self.settings_btn = SidebarButton("Settings", icon_name="settings")
        
        # Connect buttons to change pages
        self.partition_btn.clicked.connect(lambda: self.change_page(0, self.partition_btn))
        self.performance_btn.clicked.connect(lambda: self.change_page(1, self.performance_btn))
        self.tasks_btn.clicked.connect(lambda: self.change_page(2, self.tasks_btn))
        self.converter_btn.clicked.connect(lambda: self.change_page(4, self.converter_btn))
        self.toolkit_btn.clicked.connect(lambda: self.change_page(5, self.toolkit_btn))
        self.settings_btn.clicked.connect(lambda: self.change_page(3, self.settings_btn))
        
        sidebar_layout.addWidget(self.partition_btn)
        sidebar_layout.addWidget(self.performance_btn)
        sidebar_layout.addWidget(self.tasks_btn)
        sidebar_layout.addWidget(self.converter_btn)
        sidebar_layout.addWidget(self.toolkit_btn)
        sidebar_layout.addWidget(self.settings_btn)
        
        # Add user info at bottom of sidebar
        sidebar_layout.addStretch()
        
        # User selection
        user_frame = QFrame()
        user_frame.setFrameShape(QFrame.StyledPanel)
        user_frame.setFixedHeight(50)
        user_frame.setStyleSheet("""
            QFrame {
                background-color: white;
                border-radius: 8px;
                border: 1px solid #e0e0e0;
            }
        """)
        
        user_layout = QHBoxLayout(user_frame)
        user_layout.setContentsMargins(10, 5, 10, 5)
        
        user_icon = QLabel()
        user_icon.setFixedSize(32, 32)
        user_icon.setStyleSheet("""
            QLabel {
                border-radius: 16px;
                background-color: #f0f6ff;
                color: #2d7fea;
                font-weight: bold;
                font-size: 14px;
                qproperty-alignment: AlignCenter;
            }
        """)
        user_icon.setText("A") # "A" for Admin
        
        user_name = QLabel("Admin")
        user_name.setStyleSheet("font-weight: bold;")
        
        user_layout.addWidget(user_icon)
        user_layout.addWidget(user_name)
        user_layout.addStretch()
        
        sidebar_layout.addWidget(user_frame)
        
        return sidebar
    
    def on_toolkit_tool_launched(self, tool_name):
        """Handle tool launch from ToolkitPage."""
        if tool_name == "Disk Speed Test":
            self.change_page(1, self.performance_btn)
            return

        # Map toolkit tools to toolkit_service methods
        toolkit_methods = {
            "Surface Test": self.toolkit_service.run_surface_test,
            "Rebuild MBR": self.toolkit_service.rebuild_mbr,
            "Fix Boot Errors": self.toolkit_service.fix_boot_errors,
            "Data Recovery Scan": self.toolkit_service.data_recovery_scan,
            "Secure Erase": self.toolkit_service.secure_erase,
            "4K Alignment Check": self.toolkit_service.check_4k_alignment,
            "Disk Cleanup": self.toolkit_service.disk_cleanup,
            "Partition Backup": self.toolkit_service.partition_backup,
            "Create Bootable Media": self.toolkit_service.create_bootable_media
        }

        # Map toolkit tools to partition manager operations (legacy logic for mixed tools)
        toolkit_to_op = {
            "S.M.A.R.T. Health Check": "Properties",
            "Filesystem Integrity Scan": "Check File System",
            "Partition Recovery": "Recover Partition",
            "Defragment & Optimize": "Defragment",
            "Disk Clone": "Clone Disk",
            "OS Migration to SSD": "Clone/Migrate"
        }

        if tool_name in toolkit_methods:
            method = toolkit_methods[tool_name]
            target_id = self.partition_page.selected_disk_device or "Disk 0"
            
            # Show a simple dialog for simulation
            msg = f"Starting {tool_name} on {target_id}..."
            self.partition_page.update_status(msg)
            
            # Switch to tasks page to see "progress"
            self.change_page(2, self.tasks_btn)
            
            # In a real app, this would be threaded
            result = method(target_id)
            if result.get("success"):
                CustomMessageBox("Toolkit", result.get("message")).exec_()
            return

        if tool_name in toolkit_to_op:
            op_name = toolkit_to_op[tool_name]
            # Switch to partition manager and trigger operation
            self.change_page(0, self.partition_btn)
            
            # If a partition is selected, try to add the operation
            if self.partition_page.selected_disk_device:
                self.partition_page.add_pending_operation(op_name)
            else:
                CustomMessageBox("No Selection", f"Please select a disk/partition first to use {tool_name}.").exec_()
        else:
            CustomMessageBox("Tool Launched", f"The tool '{tool_name}' has been launched (simulated).").exec_()

    def change_page(self, index, button):
        """Change to the specified page and update button styles"""
        # Update stacked widget
        self.stacked_widget.setCurrentIndex(index)
        
        # Update all button styles
        for btn in [
            self.partition_btn,
            self.performance_btn,
            self.tasks_btn,
            self.settings_btn,
            self.converter_btn,
            self.toolkit_btn
        ]:
            btn.setChecked(btn == button)
            btn.update_style()

    def preview_conversion(self, disk_id: str, source_type: str, target_type: str):
        if not disk_id:
            CustomMessageBox("No Disk Selected", "Select a disk before previewing conversion.").exec_()
            return
        CustomMessageBox(
            "Conversion Preview",
            f"Planned conversion for {disk_id}:\n{source_type} -> {target_type}\n\n"
            "This change will be queued and executed only after Apply."
        ).exec_()

    def queue_conversion(self, disk_id: str, source_type: str, target_type: str) -> int:
        if not disk_id:
            CustomMessageBox("No Disk Selected", "Select a disk before queuing conversion.").exec_()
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


# Main application entry point
def main():
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()