import sys
import math
import os
from PyQt5.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, 
                            QPushButton, QLabel, QFrame, QComboBox, QSizePolicy, QScrollArea,
                            QStackedWidget, QTableWidget, QTableWidgetItem, QHeaderView, 
                            QStatusBar, QProgressBar, QStyle, QDialog, QMessageBox, QInputDialog,
                            QLineEdit, QSpinBox, QDialogButtonBox, QCheckBox, QRadioButton, QButtonGroup)
from PyQt5.QtCore import Qt, QSize, QRect, QTimer, pyqtSignal, QCoreApplication, Qt
from PyQt5.QtGui import (QPainter, QPainterPath, QPen, QBrush, QColor, QLinearGradient, 
                        QFont, QFontMetrics, QIcon, QPixmap)

# Import disk utilities
from .disk_utils import DiskManager, DiskInfo
from core.operation_service import OperationService


class CustomMessageBox(QDialog):
    """A custom message box to replace QMessageBox/alert."""
    def __init__(self, title, message, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setFixedSize(350, 150)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint) # Make it frameless and always on top
        self.setAttribute(Qt.WA_DeleteOnClose) # Ensure it's deleted when closed

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(15)

        # Title label
        title_label = QLabel(title)
        title_label.setStyleSheet("font-size: 16px; font-weight: bold; color: #2d7fea;")
        title_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(title_label)

        # Message label
        message_label = QLabel(message)
        message_label.setStyleSheet("font-size: 13px; color: #333333;")
        message_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(message_label)
        layout.addStretch()

        # OK button
        ok_button = QPushButton("OK")
        ok_button.setFixedSize(100, 30)
        ok_button.setStyleSheet("""
            QPushButton {
                background-color: #2d7fea;
                color: white;
                border: none;
                border-radius: 4px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #1a6fd9;
            }
        """)
        ok_button.clicked.connect(self.accept)
        
        button_layout = QHBoxLayout()
        button_layout.addStretch()
        button_layout.addWidget(ok_button)
        button_layout.addStretch()
        layout.addLayout(button_layout)

        self.setStyleSheet("""
            QDialog {
                background-color: white;
                border: 2px solid #2d7fea;
                border-radius: 8px;
            }
        """)


class ResizeDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Resize / Move Partition")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("New size (GB):"))
        self.size_input = QSpinBox()
        self.size_input.setRange(1, 10240)
        self.size_input.setValue(10)
        layout.addWidget(self.size_input)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            return {"new_size": self.size_input.value() * (1024 ** 3)}
        return None


class FormatDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Format Partition")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Filesystem:"))
        self.fs_combo = QComboBox()
        self.fs_combo.addItems(["NTFS", "FAT32", "EXFAT", "EXT4"])
        layout.addWidget(self.fs_combo)
        layout.addWidget(QLabel("Volume label (optional):"))
        self.label_input = QLineEdit()
        layout.addWidget(self.label_input)
        self.quick_checkbox = QCheckBox("Quick format")
        self.quick_checkbox.setChecked(True)
        layout.addWidget(self.quick_checkbox)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            return {
                "fs_type": self.fs_combo.currentText(),
                "label": self.label_input.text().strip(),
                "quick_format": self.quick_checkbox.isChecked()
            }
        return None


class CloneDialog(QDialog):
    def __init__(self, target_disks, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Clone / Migrate")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Target disk:"))
        self.target_combo = QComboBox()
        self.target_combo.addItems(target_disks)
        layout.addWidget(self.target_combo)
        self.verify_checkbox = QCheckBox("Verify cloned disk")
        self.verify_checkbox.setChecked(True)
        layout.addWidget(self.verify_checkbox)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            return {
                "target_disk_id": self.target_combo.currentText(),
                "verify": self.verify_checkbox.isChecked()
            }
        return None


class LabelDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Change Label")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("New volume label:"))
        self.label_input = QLineEdit()
        layout.addWidget(self.label_input)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            label = self.label_input.text().strip()
            if not label:
                return None
            return {"label": label}
        return None


class SidebarButton(QPushButton):
    def __init__(self, text, icon_name="default", icon_color="#5b6b7c", selected=False, parent=None):
        super().__init__(text, parent)
        self.setCheckable(True)
        self.setChecked(selected)
        self.icon_color = icon_color
        self.icon_name = icon_name
        self.setMinimumHeight(40)
        self.setCursor(Qt.PointingHandCursor)
        self.update_style()
        
    def update_style(self):
        if self.isChecked():
            self.icon_color = "#2d7fea"
            # Add blue indicator bar for selected item
            self.setStyleSheet("""
                QPushButton {
                    border-radius: 8px;
                    text-align: left;
                    padding-left: 40px;
                    font-size: 14px;
                    background-color: #e7f1fd;
                    color: #2d7fea;
                    font-weight: bold;
                    border: none;
                }
            """)
        else:
            self.icon_color = "#5b6b7c"
            self.setStyleSheet("""
                QPushButton {
                    border-radius: 8px;
                    text-align: left;
                    padding-left: 40px;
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
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        
        # Set up icon color
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(self.icon_color)))
        
        # Icon position (adjust as needed for specific icons)
        icon_x = 15
        icon_y = 12
        icon_size = 16

        # Draw icons based on icon_name
        if self.icon_name == "disk_management":
            # Hard drive icon
            painter.drawRect(icon_x + 1, icon_y + 3, icon_size - 2, icon_size - 6) # Main body
            painter.drawEllipse(
                int(icon_x + icon_size * 0.25), 
                int(icon_y + icon_size * 0.4), 
                int(icon_size * 0.5), 
                int(icon_size * 0.5)
            ) # Disk center
            painter.setPen(QPen(QColor(self.icon_color), 1.5))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(icon_x, icon_y + 1, icon_size, icon_size - 2) # Outer casing
            
        elif self.icon_name == "performance":
            # Line graph icon
            path = QPainterPath()
            path.moveTo(icon_x, int(icon_y + icon_size * 0.8))
            path.lineTo(int(icon_x + icon_size * 0.25), int(icon_y + icon_size * 0.4))
            path.lineTo(int(icon_x + icon_size * 0.5), int(icon_y + icon_size * 0.6))
            path.lineTo(int(icon_x + icon_size * 0.75), int(icon_y + icon_size * 0.2))
            path.lineTo(icon_x + icon_size, int(icon_y + icon_size * 0.5))
            painter.setPen(QPen(QColor(self.icon_color), 2))
            painter.setBrush(Qt.NoBrush) # No fill for line graph
            painter.drawPath(path)
            
        elif self.icon_name == "tasks":
            # List/checklist icon
            painter.setPen(QPen(QColor(self.icon_color), 1.5))
            painter.drawLine(icon_x, icon_y + 3, icon_x + icon_size, icon_y + 3) # Top line
            painter.drawLine(icon_x + 3, icon_y + 8, icon_x + icon_size, icon_y + 8) # Middle line
            painter.drawLine(icon_x + 3, icon_y + 13, icon_x + icon_size, icon_y + 13) # Bottom line
            # Checkmark
            painter.setPen(QPen(QColor(self.icon_color), 2))
            painter.drawLine(
                int(icon_x + icon_size * 0.7), 
                icon_y + 10, 
                int(icon_x + icon_size * 0.9), 
                icon_y + 13
            )
            painter.drawLine(
                int(icon_x + icon_size * 0.9), 
                icon_y + 13, 
                int(icon_x + icon_size * 0.5), 
                icon_y + 10
            )
            
        elif self.icon_name == "settings":
            # Gear icon
            center_x = int(icon_x + icon_size / 2)
            center_y = int(icon_y + icon_size / 2)
            outer_radius = int(icon_size / 2.5)
            inner_radius = int(icon_size * 0.25)
            
            path = QPainterPath()
            # Draw a gear shape (simplified)
            for i in range(6): # 6 cogs
                angle_deg = i * (360 // 6)  # Use integer division
                rad = math.radians(angle_deg)
                rad_offset = math.radians(angle_deg + 30)  # 360/12 = 30 degrees
                
                # Outer point of cog
                x_outer = int(center_x + outer_radius * math.cos(rad))
                y_outer = int(center_y + outer_radius * math.sin(rad))
                
                # Inner point of cog (slightly offset for tooth shape)
                x_inner = int(center_x + outer_radius * 0.7 * math.cos(rad_offset))
                y_inner = int(center_y + outer_radius * 0.7 * math.sin(rad_offset))
                
                if i == 0:
                    path.moveTo(x_outer, y_outer)
                else:
                    path.lineTo(x_outer, y_outer)
                path.lineTo(x_inner, y_inner)
            path.closeSubpath()
            
            painter.drawPath(path)
            painter.drawEllipse(
                int(center_x - inner_radius), 
                int(center_y - inner_radius), 
                int(inner_radius * 2), 
                int(inner_radius * 2)
            ) # Center hole
        elif self.icon_name == "disk_converter":
            painter.setPen(QPen(QColor(self.icon_color), 1.8))
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(icon_x + 2, icon_y + 2, icon_size - 4, icon_size - 4)
            painter.drawArc(icon_x - 1, icon_y + 1, icon_size - 2, icon_size - 2, 40 * 16, 140 * 16)
            painter.drawArc(icon_x + 3, icon_y + 3, icon_size - 2, icon_size - 2, 220 * 16, 130 * 16)
        elif self.icon_name == "toolkit":
            painter.setPen(QPen(QColor(self.icon_color), 2))
            painter.setBrush(Qt.NoBrush)
            painter.drawLine(icon_x + 2, icon_y + 14, icon_x + 14, icon_y + 2)
            painter.drawLine(icon_x + 4, icon_y + 2, icon_x + 14, icon_y + 12)
            painter.drawRect(icon_x + 10, icon_y + 10, 5, 5)
        else:
            # Default circle icon if no match
            painter.drawEllipse(icon_x, icon_y, icon_size, icon_size)
        
        # Draw indicator bar if selected
        if self.isChecked():
            painter.setBrush(QBrush(QColor("#2d7fea")))
            painter.drawRect(0, 0, 5, 40)


class OperationButton(QPushButton):
    def __init__(self, text, icon_name="default_op", color="#5b6b7c", parent=None):
        super().__init__(text, parent)
        self.color = color
        self.icon_name = icon_name
        self.setMinimumHeight(35)
        self.setCursor(Qt.PointingHandCursor)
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
        
    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        
        # Get the widget rectangle
        rect = self.rect()
        
        # Initialize font metrics for text rendering
        font = QFont("Arial", 9)
        fm = QFontMetrics(font)
        
        # Set up icon color (using self.color for operations)
        current_color = self.color if self.isEnabled() else "#b0b0b0"
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(current_color)))
        
        # Icon position and size for operation buttons
        icon_x = 10
        icon_y = 7
        icon_size = 20

        # Draw icons based on icon_name
        if self.icon_name == "clone_migrate":
            # Two squares/disks with an arrow pointing right
            painter.drawRect(icon_x, icon_y + 5, 8, 10) # Left "disk"
            painter.drawRect(icon_x + icon_size - 8, icon_y + 5, 8, 10) # Right "disk"
            # Arrow
            path = QPainterPath()
            path.moveTo(icon_x + 8, icon_y + 10)
            path.lineTo(icon_x + icon_size - 8, icon_y + 10)
            path.lineTo(icon_x + icon_size - 11, icon_y + 7) # Arrowhead top
            path.moveTo(icon_x + icon_size - 8, icon_y + 10)
            path.lineTo(icon_x + icon_size - 11, icon_y + 13) # Arrowhead bottom
            painter.setPen(QPen(QColor(current_color), 2))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(path)
        elif self.icon_name == "resize_move":
            # Rectangle with horizontal arrows for resizing
            painter.drawRect(icon_x + 3, icon_y + 5, icon_size - 6, 10) # Represents partition
            # Left arrow
            path_l = QPainterPath()
            path_l.moveTo(icon_x, icon_y + 10)
            path_l.lineTo(icon_x + 5, icon_y + 7)
            path_l.moveTo(icon_x, icon_y + 10)
            path_l.lineTo(icon_x + 5, icon_y + 13)
            painter.setPen(QPen(QColor(current_color), 2))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(path_l)
            # Right arrow
            path_r = QPainterPath()
            path_r.moveTo(icon_x + icon_size, icon_y + 10)
            path_r.lineTo(icon_x + icon_size - 5, icon_y + 7)
            path_r.moveTo(icon_x + icon_size, icon_y + 10)
            path_r.lineTo(icon_x + icon_size - 5, icon_y + 13)
            painter.setPen(QPen(QColor(current_color), 2))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(path_r)
        elif self.icon_name == "delete":
            # Trash can icon
            painter.drawRect(icon_x + 5, icon_y + 1, 10, 2) # Lid
            painter.drawRect(icon_x + 3, icon_y + 3, 14, 14) # Body
            painter.drawLine(icon_x + 6, icon_y + 7, icon_x + 6, icon_y + 12) # Line 1
            painter.drawLine(icon_x + 10, icon_y + 7, icon_x + 10, icon_y + 12) # Line 2
            painter.drawLine(icon_x + 14, icon_y + 7, icon_x + 14, icon_y + 12) # Line 3
        elif self.icon_name == "format":
            # Circular arrow icon (like refresh)
            path = QPainterPath()
            # Start from bottom right, go clockwise
            path.arcMoveTo(icon_x, icon_y, icon_size, icon_size, 45) # Start angle for partial circle
            path.arcTo(icon_x, icon_y, icon_size, icon_size, 45, -270) # Draw 270 degrees clockwise
            painter.setPen(QPen(QColor(current_color), 2))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(path)
            # Arrowhead at the top right of the circle
            painter.drawLine(
                int(icon_x + icon_size * 0.7), 
                int(icon_y + 3), 
                int(icon_x + icon_size * 0.9), 
                int(icon_y + 8)
            )
            painter.drawLine(
                int(icon_x + icon_size * 0.7), 
                int(icon_y + 3), 
                int(icon_x + icon_size * 0.5), 
                int(icon_y + 8)
            )
        elif self.icon_name == "change_label":
            # Tag icon with a small 'A' for text
            path = QPainterPath()
            path.moveTo(icon_x, int(icon_y + icon_size * 0.25))
            path.lineTo(int(icon_x + icon_size * 0.75), int(icon_y + icon_size * 0.25))
            path.lineTo(icon_x + icon_size, int(icon_y + icon_size * 0.5))
            path.lineTo(int(icon_x + icon_size * 0.75), int(icon_y + icon_size * 0.75))
            path.lineTo(icon_x, int(icon_y + icon_size * 0.75))
            path.lineTo(int(icon_x + icon_size * 0.25), int(icon_y + icon_size * 0.5)) # Point for string
            path.closeSubpath()
            painter.drawPath(path)
            painter.drawEllipse(
                int(icon_x + icon_size * 0.22), 
                int(icon_y + icon_size * 0.45), 
                int(icon_size * 0.1), 
                int(icon_size * 0.1)
            ) # Hole
            
            # Draw a small 'A' on the tag
            font = QFont("Arial", 8)
            painter.setFont(font)
            painter.setPen(QPen(QColor(current_color)))
            painter.drawText(
                int(icon_x + icon_size * 0.35), 
                int(icon_y + icon_size * 0.65), 
                "A"
            )
            
        elif self.icon_name == "check":
            # Magnifying glass icon with a checkmark inside
            painter.drawEllipse(
                icon_x, 
                icon_y, 
                int(icon_size * 0.7), 
                int(icon_size * 0.7)
            ) # Lens
            painter.drawLine(
                int(icon_x + icon_size * 0.5), 
                int(icon_y + icon_size * 0.5), 
                int(icon_x + icon_size * 0.9), 
                int(icon_y + icon_size * 0.9)
            ) # Handle
            
            # Checkmark inside
            painter.setPen(QPen(QColor(current_color), 1.5))
            painter.drawLine(
                int(icon_x + icon_size * 0.2), 
                int(icon_y + icon_size * 0.4), 
                int(icon_x + icon_size * 0.35), 
                int(icon_y + icon_size * 0.6)
            )
            painter.drawLine(
                int(icon_x + icon_size * 0.35), 
                int(icon_y + icon_size * 0.6), 
                int(icon_x + icon_size * 0.55), 
                int(icon_y + icon_size * 0.25)
            )
            
        elif self.icon_name == "defragment":
            # Blocks being rearranged with an arrow
            painter.drawRect(icon_x, icon_y, 6, 6)
            painter.drawRect(icon_x + 10, icon_y, 6, 6) # Moved block
            painter.drawRect(icon_x + 5, icon_y + 8, 6, 6)
            # Arrow indicating movement
            path = QPainterPath()
            path.moveTo(icon_x + 6, icon_y + 3)
            path.lineTo(icon_x + 10, icon_y + 3)
            path.lineTo(icon_x + 8, icon_y + 1)
            path.moveTo(icon_x + 10, icon_y + 3)
            path.lineTo(icon_x + 8, icon_y + 5)
            painter.setPen(QPen(QColor(current_color), 1.5))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(path)
        else:
            # Default square icon if no match
            painter.drawRect(icon_x, icon_y, icon_size, icon_size)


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
        self.selected_disk_device = None
        self.selected_partition_label = None
        self.selected_partition_type = None
        self.pending_operations = [] # List to store pending operations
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
            disks = self.disk_manager.get_physical_disks()
            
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
        is_unallocated = (self.selected_partition_type == "Unallocated")
        is_primary_or_logical = (self.selected_partition_type in ["Primary", "Logical"])
        is_system_partition = False # Check if current partition is a system partition (e.g. 'Recovery' in mock data)
        # Iterate through actual disk info to find if it's a system partition
        for disk in self.disk_manager.get_physical_disks():
            if disk.device == self.selected_disk_device:
                for part in disk.partitions:
                    if part.get('device') == self.selected_partition_label and part.get('system', False):
                        is_system_partition = True
                        break
            if is_system_partition: break

        self.op_buttons["Clone/Migrate"].setEnabled(is_primary_or_logical)
        self.op_buttons["Resize/Move"].setEnabled(is_primary_or_logical or is_unallocated)
        self.op_buttons["Delete"].setEnabled(is_primary_or_logical and not is_system_partition) # Cannot delete system partition
        self.op_buttons["Format"].setEnabled(is_primary_or_logical and not is_system_partition)
        self.op_buttons["Change Label"].setEnabled(is_primary_or_logical)
        self.op_buttons["Check"].setEnabled(is_primary_or_logical)
        self.op_buttons["Defragment"].setEnabled(is_primary_or_logical)
        # "More Options..." button is always enabled for now, or based on specific conditions

    def add_pending_operation(self, operation_name: str):
        """Add a pending operation to the list."""
        if self.selected_disk_device and self.selected_partition_label:
            params = self._collect_operation_params(operation_name)
            if params is None:
                self.update_status(f"Operation '{operation_name}' cancelled by user.")
                return

            queued_op = self.operation_service.create_queued_operation(
                action=operation_name,
                disk_id=self.selected_disk_device,
                partition_id=self.selected_partition_label,
                partition_type=self.selected_partition_type or "Unknown",
                params=params
            )
            op_text = queued_op.summary()
            if not any(existing.summary() == op_text for existing in self.pending_operations):
                self.pending_operations.append(queued_op)
                self.update_status(f"Operation '{operation_name}' added to queue.")
                self.update_apply_button_state()
        else:
            CustomMessageBox("No Selection", "Please select a disk partition first.").exec_()

    def _collect_operation_params(self, operation_name: str):
        """Collect operation-specific parameters from the user."""
        if operation_name == "Resize/Move":
            return ResizeDialog(self).get_values()

        if operation_name == "Format":
            return FormatDialog(self).get_values()

        if operation_name == "Clone/Migrate":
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

        return {}


    def update_apply_button_state(self):
        """Enable or disable the Apply Operations button based on pending operations."""
        self.apply_btn.setEnabled(len(self.pending_operations) > 0)
        self.apply_btn.setText(f"Apply ({len(self.pending_operations)}) Operations" if len(self.pending_operations) > 0 else "Apply Operations")

    def confirm_and_apply_operations(self):
        """Show a confirmation dialog before applying operations."""
        if not self.pending_operations:
            CustomMessageBox("No Operations", "There are no pending operations to apply.").exec_()
            return

        # Prepare summary message
        summary = "The following operations will be performed:\n\n" + "\n".join(
            op.summary() for op in self.pending_operations
        )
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
        """Execute queued operations through the operation service."""
        self.update_status("Applying operations...", error=False)
        QCoreApplication.processEvents()
        queued_count = len(self.pending_operations)
        results = self.operation_service.execute_queue(
            self.pending_operations,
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

        self.pending_operations = []
        self.update_apply_button_state()
        self.load_disks()

    def _on_operation_progress(self, operation_summary: str, progress: float):
        self.update_status(f"{operation_summary}: {int(progress * 100)}%")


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
        
        # Operation buttons with new icon names and a dictionary for easy access
        operations_data = [
            ("Clone/Migrate", "clone_migrate", "#2d7fea"),
            ("Resize/Move", "resize_move", "#5b6b7c"),
            ("Delete", "delete", "#e53e3e"),  # Red for destructive actions
            ("Format", "format", "#5b6b7c"),
            ("Change Label", "change_label", "#5b6b7c"),
            ("Check", "check", "#5b6b7c"),
            ("Defragment", "defragment", "#5b6b7c")
        ]
        
        self.op_buttons = {} # Store button references
        for text, icon_name, color in operations_data:
            btn = OperationButton(text, icon_name=icon_name, color=color)
            btn.setEnabled(False) # Initially disabled
            btn.clicked.connect(lambda _, op=text: self.add_pending_operation(op)) # Connect to add to queue
            sidebar_layout.addWidget(btn)
            self.op_buttons[text] = btn # Store reference

        more_btn = QPushButton("More Options...")
        more_btn.setStyleSheet("""
            QPushButton {
                border: none;
                color: #2d7fea;
                font-weight: bold;
                text-align: center;
                padding: 5px;
            }
            QPushButton:hover {
                text-decoration: underline;
            }
        """)
        sidebar_layout.addWidget(more_btn)
        
        sidebar_layout.addStretch()
        
        return sidebar


class PerformancePage(DashboardPage):
    """Performance monitoring page"""
    def __init__(self, parent=None):
        super().__init__("Performance Monitor", parent)
        self.update_ui()
        
    def update_ui(self):
        # Remove default content
        layout = self.layout()
        main_frame = layout.itemAt(0).widget()
        frame_layout = main_frame.layout()
        
        # Clear default content
        while frame_layout.count():
            item = frame_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        
        # Create performance monitor layout
        header = QLabel("Disk Performance Monitor")
        header.setFont(QFont("Arial", 18, QFont.Bold))
        header.setAlignment(Qt.AlignCenter)
        header.setStyleSheet("color: #2d7fea; margin-bottom: 20px;")
        frame_layout.addWidget(header)
        
        # Disk selection
        disk_selection = QHBoxLayout()
        disk_selection.addWidget(QLabel("Select Disk:"))
        
        disk_combo = QComboBox()
        disk_combo.addItems(["Disk 0 (C:)", "Disk 1 (D:)", "Disk 2 (E:)"])
        disk_combo.setMinimumWidth(200)
        disk_selection.addWidget(disk_combo)
        disk_selection.addStretch()
        
        frame_layout.addLayout(disk_selection)
        
        # Performance metrics
        metrics_frame = QFrame()
        metrics_frame.setFrameShape(QFrame.StyledPanel)
        metrics_frame.setStyleSheet("""
            QFrame {
                background-color: #f6f7f9;
                border-radius: 8px;
                padding: 15px;
            }
        """)
        
        metrics_layout = QVBoxLayout(metrics_frame)
        
        # Add performance metrics
        read_speed = self.create_metric_widget("Read Speed", "45.6 MB/s", "#4caf50")
        write_speed = self.create_metric_widget("Write Speed", "32.1 MB/s", "#2196f3")
        response_time = self.create_metric_widget("Response Time", "12 ms", "#ff9800")
        
        metrics_layout.addWidget(read_speed)
        metrics_layout.addWidget(write_speed)
        metrics_layout.addWidget(response_time)
        
        frame_layout.addWidget(metrics_frame)
        frame_layout.addStretch()
    
    def create_metric_widget(self, name, value, color):
        """Create a widget to display a performance metric"""
        widget = QFrame()
        widget.setFrameShape(QFrame.NoFrame)
        widget.setMinimumHeight(60)
        
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(10, 5, 10, 5)
        
        # Metric name
        name_label = QLabel(name)
        name_label.setStyleSheet("font-weight: bold; font-size: 14px;")
        layout.addWidget(name_label)
        
        layout.addStretch()
        
        # Metric value
        value_label = QLabel(value)
        value_label.setStyleSheet(f"color: {color}; font-weight: bold; font-size: 16px;")
        layout.addWidget(value_label)
        
        # Progress bar for visual indicator
        progress = QProgressBar()
        progress.setMinimumWidth(200)
        progress.setRange(0, 100)
        progress.setValue(50)  # Example value
        progress.setTextVisible(False)
        progress.setStyleSheet(f"""
            QProgressBar {{
                background-color: #e0e0e0;
                border-radius: 5px;
                height: 10px;
            }}
            QProgressBar::chunk {{
                background-color: {color};
                border-radius: 5px;
            }}
        """)
        layout.addWidget(progress)
        
        return widget


class TasksPage(DashboardPage):
    """Disk tasks and operations page"""
    def __init__(self, parent=None):
        super().__init__("Active Tasks", parent)
        self.update_ui()
        
    def update_ui(self):
        # Remove default content
        layout = self.layout()
        main_frame = layout.itemAt(0).widget()
        frame_layout = main_frame.layout()
        
        # Clear default content
        while frame_layout.count():
            item = frame_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        
        # Create tasks layout
        header = QLabel("Active Disk Operations")
        header.setFont(QFont("Arial", 18, QFont.Bold))
        header.setAlignment(Qt.AlignCenter)
        header.setStyleSheet("color: #2d7fea; margin-bottom: 20px;")
        frame_layout.addWidget(header)
        
        # Tasks table
        tasks_table = QTableWidget()
        tasks_table.setColumnCount(4)
        tasks_table.setHorizontalHeaderLabels(["Task", "Disk", "Progress", "Status"])
        tasks_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        tasks_table.verticalHeader().setVisible(False)
        tasks_table.setEditTriggers(QTableWidget.NoEditTriggers)
        tasks_table.setStyleSheet("""
            QTableWidget {
                border: 1px solid #e0e0e0;
                border-radius: 4px;
                padding: 2px;
                background: white;
            }
            QTableWidget::item {
                padding: 8px;
            }
            QHeaderView::section {
                background-color: #f6f7f9;
                padding: 8px;
                border: none;
                font-weight: bold;
            }
        """)
        
        # Add sample tasks
        tasks_table.setRowCount(3)
        
        # Task 1
        tasks_table.setItem(0, 0, QTableWidgetItem("Defragmenting"))
        tasks_table.setItem(0, 1, QTableWidgetItem("C:"))
        progress1 = QProgressBar()
        progress1.setRange(0, 100)
        progress1.setValue(75)
        tasks_table.setCellWidget(0, 2, progress1)
        tasks_table.setItem(0, 3, QTableWidgetItem("Running"))
        
        # Task 2
        tasks_table.setItem(1, 0, QTableWidgetItem("Disk Check"))
        tasks_table.setItem(1, 1, QTableWidgetItem("D:"))
        progress2 = QProgressBar()
        progress2.setRange(0, 100)
        progress2.setValue(30)
        tasks_table.setCellWidget(1, 2, progress2)
        tasks_table.setItem(1, 3, QTableWidgetItem("Running"))
        
        # Task 3
        tasks_table.setItem(2, 0, QTableWidgetItem("Formatting"))
        tasks_table.setItem(2, 1, QTableWidgetItem("E:"))
        progress3 = QProgressBar()
        progress3.setRange(0, 100)
        progress3.setValue(100)
        tasks_table.setCellWidget(2, 2, progress3)
        tasks_table.setItem(2, 3, QTableWidgetItem("Completed"))
        
        frame_layout.addWidget(tasks_table)
        
        # Control buttons
        buttons_layout = QHBoxLayout()
        buttons_layout.setSpacing(10)
        
        pause_btn = QPushButton("Pause Selected")
        pause_btn.setStyleSheet("""
            QPushButton {
                background-color: #ff9800;
                color: white;
                border: none;
                border-radius: 4px;
                padding: 8px 15px;
            }
            QPushButton:hover {
                background-color: #e08600;
            }
        """)
        
        cancel_btn = QPushButton("Cancel Selected")
        cancel_btn.setStyleSheet("""
            QPushButton {
                background-color: #e53e3e;
                color: white;
                border: none;
                border-radius: 4px;
                padding: 8px 15px;
            }
            QPushButton:hover {
                background-color: #c53030;
            }
        """)
        
        buttons_layout.addStretch()
        buttons_layout.addWidget(pause_btn)
        buttons_layout.addWidget(cancel_btn)
        
        frame_layout.addLayout(buttons_layout)
        frame_layout.addStretch()


class SettingsPage(DashboardPage):
    """Settings page"""
    def __init__(self, parent=None):
        super().__init__("Settings", parent)
        self.update_ui()
        
    def update_ui(self):
        # Remove default content
        layout = self.layout()
        main_frame = layout.itemAt(0).widget()
        frame_layout = main_frame.layout()
        
        # Clear default content
        while frame_layout.count():
            item = frame_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        
        # Create settings layout
        header = QLabel("Disk Management Settings")
        header.setFont(QFont("Arial", 18, QFont.Bold))
        header.setAlignment(Qt.AlignCenter)
        header.setStyleSheet("color: #2d7fea; margin-bottom: 20px;")
        frame_layout.addWidget(header)
        
        # Settings options
        settings = [
            ("Auto-refresh disk information", True),
            ("Show system partitions", True),
            ("Enable advanced operations", False),
            ("Use dark theme", False),
            ("Enable disk health notifications", True),
            ("Automatic defragmentation", False)
        ]
        
        settings_layout = QVBoxLayout()
        settings_layout.setSpacing(12)
        
        for text, value in settings:
            option = self.create_setting_widget(text, value)
            settings_layout.addWidget(option)
        
        frame_layout.addLayout(settings_layout)
        
        # Save button
        save_btn = QPushButton("Save Settings")
        save_btn.setFixedWidth(150)
        save_btn.setStyleSheet("""
            QPushButton {
                background-color: #2d7fea;
                color: white;
                border: none;
                border-radius: 4px;
                padding: 10px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #1a6fd9;
            }
        """)
        
        frame_layout.addSpacing(20)
        frame_layout.addWidget(save_btn, 0, Qt.AlignCenter)
        frame_layout.addStretch()
    
    def create_setting_widget(self, text, value):
        """Create a toggle setting widget"""
        widget = QFrame()
        widget.setFrameShape(QFrame.StyledPanel)
        widget.setStyleSheet("""
            QFrame {
                background-color: #f6f7f9;
                border-radius: 6px;
                padding: 5px;
            }
        """)
        
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(15, 10, 15, 10)
        
        # Setting label
        label = QLabel(text)
        label.setStyleSheet("font-size: 14px;")
        
        # Toggle button
        toggle = QPushButton()
        toggle.setCheckable(True)
        toggle.setChecked(value)
        toggle.setFixedSize(50, 26)
        
        # Update toggle button style based on state
        def update_toggle_style(checked):
            # Clear existing stylesheet before setting new one to avoid conflicts
            toggle.setStyleSheet("") 
            if checked:
                toggle.setStyleSheet("""
                    QPushButton {
                        background-color: #4caf50;
                        border-radius: 13px;
                        border: none;
                        padding-left: 20px; 
                    }
                """)
            else:
                toggle.setStyleSheet("""
                    QPushButton {
                        background-color: #e0e0e0;
                        border-radius: 13px;
                        border: none;
                        padding-left: 5px; 
                    }
                """)
        
        toggle.clicked.connect(lambda: update_toggle_style(toggle.isChecked()))
        update_toggle_style(value) # Set initial style
        
        layout.addWidget(label)
        layout.addStretch()
        layout.addWidget(toggle)
        
        return widget


class DiskConverterPage(DashboardPage):
    """Disk converter dashboard page."""
    def __init__(self, parent=None):
        super().__init__("Disk Converter", parent)
        self.update_ui()

    def update_ui(self):
        layout = self.layout()
        main_frame = layout.itemAt(0).widget()
        frame_layout = main_frame.layout()
        while frame_layout.count():
            item = frame_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        main_frame.setStyleSheet("""
            QFrame {
                background-color: #ffffff;
                border: none;
            }
        """)

        header = QLabel("Disk Converter")
        header.setFont(QFont("Arial", 24, QFont.Bold))
        header.setAlignment(Qt.AlignLeft)
        header.setStyleSheet("color: #111111; margin-bottom: 4px;")
        frame_layout.addWidget(header)

        helper = QLabel("Choose your disk conversion operation")
        helper.setWordWrap(True)
        helper.setStyleSheet("font-size: 13px; color: #2d7fea; margin-bottom: 10px;")
        frame_layout.addWidget(helper)

        self.conversion_group = QButtonGroup(self)
        conversion_options = [
            (
                "Convert MBR to GPT",
                "GPT allows an almost unlimited number of partitions. Windows 11 explicitly requires a GPT partition style."
            ),
            (
                "Convert GPT to MBR",
                "MBR is a traditional partition style. It is applicable for old computer environments."
            ),
            (
                "Convert Dynamic to Basic",
                "Basic disk is a traditional hard disk data storage configuration. It supports all common Windows-based workflows."
            ),
            (
                "Convert Basic to Dynamic",
                "Dynamic disk enables more flexible volume management and advanced volume layouts."
            ),
        ]

        for idx, (title, description) in enumerate(conversion_options):
            card = self._create_conversion_option_card(title, description, idx)
            frame_layout.addWidget(card)

        convert_btn = QPushButton("Queue Selected Conversion")
        convert_btn.setStyleSheet("""
            QPushButton {
                background-color: #2d7fea;
                color: white;
                border: none;
                border-radius: 4px;
                padding: 10px 18px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #1a6fd9;
            }
        """)
        frame_layout.addWidget(convert_btn, 0, Qt.AlignLeft)
        frame_layout.addStretch()

    def _create_conversion_option_card(self, title: str, description: str, idx: int) -> QFrame:
        card = QFrame()
        card.setFrameShape(QFrame.StyledPanel)
        card.setStyleSheet("""
            QFrame {
                border: 1px solid #e5e7eb;
                border-radius: 6px;
                background-color: #ffffff;
            }
        """)

        layout = QHBoxLayout(card)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(12)

        radio = QRadioButton()
        radio.setStyleSheet("QRadioButton { spacing: 8px; }")
        if idx == 0:
            radio.setChecked(True)
        self.conversion_group.addButton(radio, idx)
        layout.addWidget(radio, 0, Qt.AlignVCenter)

        icon_label = QLabel()
        icon_label.setFixedSize(42, 42)
        icon_path = os.path.join(os.path.dirname(__file__), "icons", "disk_converter.svg")
        pixmap = QPixmap(icon_path)
        if not pixmap.isNull():
            icon_label.setPixmap(pixmap.scaled(42, 42, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        layout.addWidget(icon_label, 0, Qt.AlignVCenter)

        text_layout = QVBoxLayout()
        text_layout.setSpacing(4)
        title_label = QLabel(title)
        title_label.setStyleSheet("font-size: 20px; font-weight: bold; color: #111111;")
        desc_label = QLabel(description)
        desc_label.setWordWrap(True)
        desc_label.setStyleSheet("font-size: 13px; color: #6b7280;")
        text_layout.addWidget(title_label)
        text_layout.addWidget(desc_label)
        layout.addLayout(text_layout, 1)
        return card


class ToolkitPage(DashboardPage):
    """Toolkit dashboard page."""
    def __init__(self, parent=None):
        super().__init__("Toolkit", parent)
        self.update_ui()

    def update_ui(self):
        layout = self.layout()
        main_frame = layout.itemAt(0).widget()
        frame_layout = main_frame.layout()
        while frame_layout.count():
            item = frame_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        header = QLabel("Disk Toolkit")
        header.setFont(QFont("Arial", 18, QFont.Bold))
        header.setAlignment(Qt.AlignCenter)
        header.setStyleSheet("color: #2d7fea; margin-bottom: 20px;")
        frame_layout.addWidget(header)

        tools = [
            "Surface Test",
            "SMART Health Check",
            "Secure Erase (safe mode protected)",
            "Filesystem Integrity Scan"
        ]
        for tool in tools:
            btn = QPushButton(tool)
            btn.setMinimumHeight(36)
            frame_layout.addWidget(btn)
        frame_layout.addStretch()


class MainWindow(QMainWindow):
    """Main application window"""
    def __init__(self, safe_mode: bool = False, debug_mode: bool = False):
        super().__init__()
        self.safe_mode = safe_mode
        self.debug_mode = debug_mode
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
        self.settings_page = SettingsPage()
        self.disk_converter_page = DiskConverterPage()
        self.toolkit_page = ToolkitPage()
        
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
                color: white;
                font-weight: bold;
                font-size: 16px;
                qproperty-alignment: AlignCenter;
            }
        """)
        app_icon.setText("DM") # Disk Manager initials
        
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


# Main application entry point
def main():
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
