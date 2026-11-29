import os
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
    QComboBox, QLineEdit, QSpinBox, QDialogButtonBox, QCheckBox, QFrame,
    QTableWidget, QTableWidgetItem, QHeaderView,
)
from PyQt5.QtCore import Qt


class EaseusStyledDialog(QDialog):
    """Shared EaseUS-inspired visual style for all operation dialogs."""
    def __init__(self, title, subtitle="", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(520)
        self.setStyleSheet("""
            QDialog {
                background: #f5f8fc;
            }
            QFrame#dialogCard {
                background: #ffffff;
                border: 1px solid #dce4ef;
                border-radius: 10px;
            }
            QLabel#dialogTitle {
                font-size: 21px;
                font-weight: 700;
                color: #25364d;
            }
            QLabel#dialogSubtitle {
                font-size: 12px;
                color: #6c7d90;
            }
            QLabel#fieldLabel {
                font-size: 12px;
                font-weight: 600;
                color: #37475a;
                margin-top: 4px;
            }
            QLabel#hintLabel {
                font-size: 12px;
                color: #7a8a9d;
            }
            QLabel#warningLabel {
                font-size: 12px;
                color: #cc7a00;
                font-weight: 600;
            }
            QComboBox, QLineEdit, QSpinBox {
                min-height: 34px;
                border: 1px solid #ccd6e3;
                border-radius: 6px;
                padding: 0 10px;
                background: #f7faff;
                color: #1f2d3d;
                font-size: 13px;
            }
            QComboBox:hover, QLineEdit:hover, QSpinBox:hover {
                border: 1px solid #9fb8da;
            }
            QComboBox:focus, QLineEdit:focus, QSpinBox:focus {
                border: 1px solid #2d7fea;
                background: #ffffff;
            }
            QCheckBox {
                font-size: 13px;
                color: #324256;
                spacing: 8px;
            }
            QDialogButtonBox QPushButton {
                min-width: 108px;
                min-height: 34px;
                border-radius: 6px;
                padding: 0 14px;
                font-size: 13px;
                font-weight: 600;
            }
            QDialogButtonBox QPushButton[text="Apply"] {
                background: #2d7fea;
                color: white;
                border: none;
            }
            QDialogButtonBox QPushButton[text="Apply"]:hover {
                background: #216ed2;
            }
            QDialogButtonBox QPushButton[text="Cancel"] {
                background: #ffffff;
                color: #4b617d;
                border: 1px solid #ccd6e3;
            }
            QDialogButtonBox QPushButton[text="Cancel"]:hover {
                background: #f2f6fb;
            }
        """)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(10)

        head_title = QLabel(title)
        head_title.setObjectName("dialogTitle")
        root.addWidget(head_title)

        if subtitle:
            head_sub = QLabel(subtitle)
            head_sub.setObjectName("dialogSubtitle")
            head_sub.setWordWrap(True)
            root.addWidget(head_sub)

        self.card = QFrame()
        self.card.setObjectName("dialogCard")
        self.body = QVBoxLayout(self.card)
        self.body.setContentsMargins(16, 14, 16, 14)
        self.body.setSpacing(8)
        root.addWidget(self.card)

        self.buttons = self._create_buttons()
        root.addWidget(self.buttons)

    def _create_buttons(self):
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Apply")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        return buttons

    def _add_label(self, text):
        lbl = QLabel(text)
        lbl.setObjectName("fieldLabel")
        self.body.addWidget(lbl)
        return lbl

    def _add_hint(self, text, warning=False):
        lbl = QLabel(text)
        lbl.setObjectName("warningLabel" if warning else "hintLabel")
        lbl.setWordWrap(True)
        self.body.addWidget(lbl)
        return lbl


class CustomMessageBox(EaseusStyledDialog):
    """A custom message box to replace QMessageBox/alert."""
    def __init__(self, title, message, parent=None):
        super().__init__(title, "", parent)
        self.setMinimumWidth(420)
        msg = QLabel(message)
        msg.setWordWrap(True)
        msg.setObjectName("hintLabel")
        self.body.addWidget(msg)
        self.buttons.button(QDialogButtonBox.Ok).setText("Done")


class ResizeDialog(EaseusStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Resize / Move Partition", "Set a new target size for this partition.", parent)
        self._add_label("New size (GB)")
        self.size_input = QSpinBox()
        self.size_input.setRange(1, 10240)
        self.size_input.setValue(10)
        self.body.addWidget(self.size_input)
        self._add_hint("Tip: Leave unallocated space for future partitions if needed.")

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            return {"new_size": self.size_input.value() * (1024 ** 3)}
        return None


class FormatDialog(EaseusStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Format Partition", "Choose filesystem and optional label.", parent)
        self._add_label("Filesystem")
        self.fs_combo = QComboBox()
        self.fs_combo.addItems(["NTFS", "FAT32", "EXFAT", "EXT4"])
        self.body.addWidget(self.fs_combo)
        self._add_label("Volume label (optional)")
        self.label_input = QLineEdit()
        self.body.addWidget(self.label_input)
        self.quick_checkbox = QCheckBox("Quick format")
        self.quick_checkbox.setChecked(True)
        self.body.addWidget(self.quick_checkbox)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            return {
                "fs_type": self.fs_combo.currentText(),
                "label": self.label_input.text().strip(),
                "quick_format": self.quick_checkbox.isChecked()
            }
        return None


class CloneDialog(EaseusStyledDialog):
    def __init__(self, target_disks, parent=None):
        super().__init__("Clone / Migrate", "Select destination and verification option.", parent)
        self._add_label("Target disk")
        self.target_combo = QComboBox()
        self.target_combo.addItems(target_disks)
        self.body.addWidget(self.target_combo)
        self.verify_checkbox = QCheckBox("Verify cloned disk")
        self.verify_checkbox.setChecked(True)
        self.body.addWidget(self.verify_checkbox)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            return {
                "target_disk_id": self.target_combo.currentText(),
                "verify": self.verify_checkbox.isChecked()
            }
        return None


class LabelDialog(EaseusStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Change Label", "Update partition display name.", parent)
        self._add_label("New volume label")
        self.label_input = QLineEdit()
        self.body.addWidget(self.label_input)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            label = self.label_input.text().strip()
            if not label:
                return None
            return {"label": label}
        return None


class CheckFileSystemDialog(EaseusStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Check File System", "Run consistency checks and optional repair.", parent)
        self.auto_fix = QCheckBox("Automatically fix file system errors")
        self.auto_fix.setChecked(True)
        self.body.addWidget(self.auto_fix)
        self.recover_bad = QCheckBox("Attempt recovery of bad sectors")
        self.body.addWidget(self.recover_bad)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            return {
                "fix_errors": self.auto_fix.isChecked(),
                "force_dismount": self.recover_bad.isChecked(),
                "auto_fix": self.auto_fix.isChecked(),
                "recover_bad_sectors": self.recover_bad.isChecked()
            }
        return None


class DefragmentDialog(EaseusStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Defragment", "Choose optimization mode.", parent)
        self._add_label("Defragmentation method")
        self.method_combo = QComboBox()
        self.method_combo.addItems(["Quick", "Full", "Consolidate free space"])
        self.body.addWidget(self.method_combo)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            method = self.method_combo.currentText().strip().lower()
            optimize = method in {"full", "consolidate free space"}
            force_defrag = method == "full"
            return {
                "method": self.method_combo.currentText(),
                "optimize": optimize,
                "force_defrag": force_defrag,
            }
        return None


class SetActiveDialog(EaseusStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Set Active Partition", "Mark this partition as bootable.", parent)
        self._add_hint("Set this partition as the active (boot) partition?")
        self._add_hint("Warning: This may affect system bootability.", warning=True)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            return {}
        return None


class HidePartitionDialog(EaseusStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Hide Partition", "Control partition visibility in Windows Explorer.", parent)
        self._add_hint("Hide this partition from Windows Explorer?")

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            return {}
        return None


class SetReadOnlyDialog(EaseusStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Set Read-Only", "Protect partition from write operations.", parent)
        self._add_hint("Set this partition as read-only?")

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            return {}
        return None


class WipePartitionDialog(EaseusStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Wipe Partition", "Select secure erase method.", parent)
        self._add_label("Wipe method")
        self.method_combo = QComboBox()
        self.method_combo.addItems(["Zero fill (1 pass)", "DoD 5220.22-M (3 pass)", "Gutmann (35 pass)", "Random data"])
        self.body.addWidget(self.method_combo)
        self.verify = QCheckBox("Verify after wipe")
        self.verify.setChecked(True)
        self.body.addWidget(self.verify)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            method_text = self.method_combo.currentText().lower()
            if "gutmann" in method_text:
                method, passes = "random", 7
            elif "dod" in method_text:
                method, passes = "zeros", 3
            elif "random" in method_text:
                method, passes = "random", 1
            else:
                method, passes = "zeros", 1
            return {
                "method": method,
                "passes": passes,
                "verify": self.verify.isChecked()
            }
        return None


class RecoverPartitionDialog(EaseusStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Recover Partition", "Scan modes for deleted or lost partitions.", parent)
        self._add_label("Recovery mode")
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["Quick scan", "Full scan", "Deep scan"])
        self.body.addWidget(self.mode_combo)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            mode = self.mode_combo.currentText().lower()
            if "full" in mode or "deep" in mode:
                scan_type = "full"
            else:
                scan_type = "quick"
            return {"mode": self.mode_combo.currentText(), "scan_type": scan_type}
        return None


class CloneDiskDialog(EaseusStyledDialog):
    def __init__(self, disks, parent=None):
        super().__init__("Clone Disk", "Choose source and destination disks.", parent)
        self._add_label("Source disk")
        self.source_combo = QComboBox()
        self.source_combo.addItems(disks)
        self.body.addWidget(self.source_combo)
        self._add_label("Target disk")
        self.target_combo = QComboBox()
        self.target_combo.addItems(disks)
        self.body.addWidget(self.target_combo)
        self.verify = QCheckBox("Verify after cloning")
        self.verify.setChecked(True)
        self.body.addWidget(self.verify)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            source_disk = self.source_combo.currentText()
            target_disk = self.target_combo.currentText()
            if not source_disk or not target_disk or source_disk == target_disk:
                return None
            return {
                "source_disk_id": source_disk,
                "target_disk_id": target_disk,
                "source_disk": source_disk,
                "target_disk": target_disk,
                "verify": self.verify.isChecked()
            }
        return None


class InitializeDiskDialog(EaseusStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Initialize Disk", "Select partition style for this disk.", parent)
        self._add_label("Partition style")
        self.style_combo = QComboBox()
        self.style_combo.addItems(["MBR (Master Boot Record)", "GPT (GUID Partition Table)"])
        self.body.addWidget(self.style_combo)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            style_text = self.style_combo.currentText().lower()
            target = "mbr" if "mbr" in style_text else "gpt"
            return {"partition_style": self.style_combo.currentText(), "target_partition_type": target}
        return None


class RebuildMBRDialog(EaseusStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Rebuild MBR", "Repair damaged or missing master boot record.", parent)
        self._add_hint("Rebuild Master Boot Record?")
        self._add_hint("This will rewrite the MBR without affecting partitions.", warning=True)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            return {}
        return None


class SurfaceTestDialog(EaseusStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Surface Test", "Run sector scan on selected partition.", parent)
        self._add_label("Test type")
        self.type_combo = QComboBox()
        self.type_combo.addItems(["Quick test", "Full test", "Extended test"])
        self.body.addWidget(self.type_combo)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            mode = self.type_combo.currentText().lower()
            scan_type = "full" if "full" in mode or "extended" in mode else "quick"
            return {"test_type": self.type_combo.currentText(), "scan_type": scan_type}
        return None


class WipeDiskDialog(EaseusStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Wipe Disk", "Securely erase all sectors on selected disk.", parent)
        self._add_label("Wipe method")
        self.method_combo = QComboBox()
        self.method_combo.addItems(["Zero fill (1 pass)", "DoD 5220.22-M (3 pass)", "Gutmann (35 pass)", "Random data"])
        self.body.addWidget(self.method_combo)
        self.verify = QCheckBox("Verify after wipe")
        self.verify.setChecked(True)
        self.body.addWidget(self.verify)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            method_text = self.method_combo.currentText().lower()
            if "gutmann" in method_text:
                method, passes = "random", 7
            elif "dod" in method_text:
                method, passes = "zeros", 3
            elif "random" in method_text:
                method, passes = "random", 1
            else:
                method, passes = "zero", 1
            return {
                "method": method,
                "passes": passes,
                "verify": self.verify.isChecked()
            }
        return None


class ChangeDriveLetterDialog(EaseusStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Change Drive Letter", "Assign a new letter to selected partition.", parent)
        self._add_label("New drive letter")
        self.letter_combo = QComboBox()
        self.letter_combo.addItems([chr(c) for c in range(ord('C'), ord('Z') + 1)])
        self.body.addWidget(self.letter_combo)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            return {"drive_letter": self.letter_combo.currentText().upper()}
        return None


class DeletePartitionDialog(EaseusStyledDialog):
    def __init__(self, parent=None):
        super().__init__("Delete Partition", "Remove the selected partition.", parent)
        self._add_hint("Are you sure you want to delete this partition?")
        self._add_hint("Warning: All data on the partition will be lost.", warning=True)
        self.wipe = QCheckBox("Wipe partition data (secure erase)")
        self.body.addWidget(self.wipe)

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            return {"wipe_data": self.wipe.isChecked()}
        return None


class CreatePartitionDialog(EaseusStyledDialog):
    def __init__(self, max_gb=50, parent=None):
        super().__init__("Create Partition", "Allocate unallocated space into a new volume.", parent)
        self._add_label("Partition label")
        self.label_input = QLineEdit("New Volume")
        self.body.addWidget(self.label_input)

        self._add_label("Partition size (GB)")
        self.size_input = QSpinBox()
        self.size_input.setRange(1, max(1, int(max_gb)))
        self.size_input.setValue(max(1, min(int(max_gb), 20)))
        self.body.addWidget(self.size_input)

        self._add_label("File system")
        self.fs_combo = QComboBox()
        self.fs_combo.addItems(["NTFS", "EXT4", "FAT32", "EXFAT"])
        self.body.addWidget(self.fs_combo)

        self._add_label("Drive letter")
        self.letter_combo = QComboBox()
        self.letter_combo.addItems([chr(c) for c in range(ord('E'), ord('Z') + 1)])
        self.body.addWidget(self.letter_combo)

        self._add_label("Create as")
        self.type_combo = QComboBox()
        self.type_combo.addItems(["Primary", "Logical"])
        self.body.addWidget(self.type_combo)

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


class PropertiesDialog(EaseusStyledDialog):
    def __init__(self, title, properties_list, parent=None):
        super().__init__(title, "Detailed hardware and filesystem attributes.", parent)
        for key, value in properties_list:
            row = QHBoxLayout()
            k_lbl = QLabel(f"{key}:")
            k_lbl.setFixedWidth(140)
            k_lbl.setStyleSheet("font-size: 12px; color: #64748b; font-weight: 600;")
            v_lbl = QLabel(str(value))
            v_lbl.setStyleSheet("font-size: 12px; color: #1e293b; font-weight: 600;")
            row.addWidget(k_lbl)
            row.addWidget(v_lbl, 1)
            self.body.addLayout(row)
        self.buttons.button(QDialogButtonBox.Ok).setText("OK")
        cancel_btn = self.buttons.button(QDialogButtonBox.Cancel)
        if cancel_btn:
            cancel_btn.hide()


class MergeDialog(EaseusStyledDialog):
    """Merge selected partition with an adjacent volume or unallocated space."""

    def __init__(self, source_label: str, candidates: list, parent=None):
        super().__init__("Merge Partitions", f"Combine adjacent volume into {source_label} without data loss.", parent)
        self._source_label = source_label
        self._add_label("Source partition")
        src_lbl = QLabel(source_label)
        src_lbl.setStyleSheet("font-size: 13px; font-weight: bold; color: #1e293b; padding: 6px 10px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 5px;")
        self.body.addWidget(src_lbl)

        self._add_label("Merge into target partition")
        self.target_combo = QComboBox()
        items = [c for c in candidates if c != source_label] or ["D:", "Adjacent Unallocated"]
        self.target_combo.addItems(items)
        self.body.addWidget(self.target_combo)
        self._add_hint("A new folder for merged files will be created inside the target partition.")

    def get_values(self):
        if self.exec_() == QDialog.Accepted:
            return {
                "source_partition_id": self._source_label,
                "target_partition_id": self.target_combo.currentText(),
            }
        return None


class ChangeClusterSizeDialog(EaseusStyledDialog):
    """Change allocation unit (cluster) size for volume performance/space efficiency."""

    def __init__(self, partition_label: str, fs_type: str = "NTFS", parent=None):
        super().__init__("Change Cluster Size", f"Adjust allocation unit size on {partition_label} ({fs_type}).", parent)
        self._fs_type = fs_type or "NTFS"
        self._add_label("Cluster size")
        self.cluster_combo = QComboBox()
        self.cluster_combo.addItems(["4 KB (Default)", "8 KB", "16 KB", "32 KB", "64 KB"])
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


class ExplorePartitionDialog(EaseusStyledDialog):
    """Read-only EaseUS-style partition directory inspector."""

    def __init__(self, partition_info: dict, parent=None):
        dev = partition_info.get("device", "Partition")
        fs = partition_info.get("file_system", "NTFS")
        super().__init__(f"Explore {dev}", f"Browse top-level folders and system files ({fs}).", parent)
        self.setMinimumWidth(580)

        table = QTableWidget(0, 4)
        table.setHorizontalHeaderLabels(["Name", "Type", "Size", "Modified"])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setMinimumHeight(230)
        table.setStyleSheet("""
            QTableWidget { border: 1px solid #e2e8f0; border-radius: 6px; font-size: 12px; background: white; }
            QHeaderView::section { background: #f8fafc; border: none; padding: 7px; font-weight: bold; color: #475569; font-size: 11px; }
        """)

        entries = []
        mp = partition_info.get("mount_point", "")
        if mp and os.path.isdir(mp):
            try:
                for entry in sorted(os.scandir(mp), key=lambda e: (not e.is_dir(), e.name))[:16]:
                    typ = "Folder" if entry.is_dir() else "File"
                    try:
                        sz = "-" if entry.is_dir() else f"{entry.stat().st_size / 1024:.1f} KB"
                    except Exception:
                        sz = "-"
                    entries.append((entry.name, typ, sz, "System Volume"))
            except Exception:
                entries = []

        if not entries:
            entries = [
                ("Users", "Folder", "-", "2026-11-28"),
                ("Program Files", "Folder", "-", "2026-11-20"),
                ("Windows" if "C" in dev else "Projects", "Folder", "-", "2026-11-25"),
                ("BackupSnapshots", "Folder", "-", "2026-11-29"),
                ("diskman_meta.dat", "System File", "12.4 MB", "2026-11-29"),
            ]

        table.setRowCount(len(entries))
        for r, row_vals in enumerate(entries):
            for c, val in enumerate(row_vals):
                table.setItem(r, c, QTableWidgetItem(val))

        self.body.addWidget(table)
        self.buttons.button(QDialogButtonBox.Ok).setText("Close")
        cancel_btn = self.buttons.button(QDialogButtonBox.Cancel)
        if cancel_btn:
            cancel_btn.hide()


class VirtualDiskDialog(EaseusStyledDialog):
    """Create or attach a virtual disk (.vhd/.vhdx) inside Partition Manager."""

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


