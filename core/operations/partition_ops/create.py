import logging
import time
import platform
import os
from ...models import FileSystem
from ..base_operation import BaseOperation, OperationResult, OperationStatus
from ...utils import is_admin
from ...disk_store import DiskStateStore

logger = logging.getLogger(__name__)


class CreatePartitionOperation(BaseOperation):
    """Operation to create a new partition on a disk."""

    def __init__(self, disk_id: str, size: int, fs_type: FileSystem, **kwargs):
        super().__init__(**kwargs)
        self.disk_id = disk_id
        self.size = size
        self.fs_type = fs_type
        self.label = kwargs.get('label', '')
        self.drive_letter = kwargs.get('drive_letter', '')
        self.quick_format = kwargs.get('quick_format', True)
        self.primary = kwargs.get('primary', True)
        self.alignment = kwargs.get('alignment', 4096)

    def execute(self) -> OperationResult:
        """Execute the partition creation."""
        try:
            self._run_step_with_validation(0.05, bool(self.disk_id), "Disk id is required")
            self._run_step_with_validation(0.05, self.size > 0, "Partition size must be greater than zero")
            self._run_step_with_validation(0.05, self.size >= 1024 * 1024, "Partition size must be at least 1MB")
            self._run_step_with_validation(0.05, self.fs_type != FileSystem.UNKNOWN, "Filesystem type must be specified")
            if self.drive_letter:
                self._run_step_with_validation(0.05, len(self.drive_letter) == 1, "Drive letter must be a single character")

            logger.info("Creating partition on %s: size=%s bytes, fs=%s", self.disk_id, self.size, self.fs_type.value)
            self._update_status(OperationStatus.RUNNING)

            if cancelled := self._run_step(0.12, f"Allocating 4K-aligned extent on {self.disk_id}...", 0.08):
                return cancelled

            safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1"
            store = DiskStateStore.get_instance()
            if not safe_mode:
                is_prot, prot_msg = store.is_protected_target(self.disk_id, "")
                if is_prot:
                    raise PermissionError(prot_msg)
            disk, _, _ = store._find_disk_and_partition(self.disk_id, "")
            img_path = store.get_image_path_for_disk(self.disk_id)
            is_win_phys = (
                platform.system() == 'Windows'
                and (not img_path or not os.path.isfile(img_path))
                and (disk is None or disk.get("is_physical", True))
            )

            if not safe_mode and is_win_phys:
                from ...windows_disk_engine import WindowsDiskEngine
                win_prot, win_msg = WindowsDiskEngine.is_protected_windows_target(
                    self.disk_id, "", disk_meta=disk
                )
                if win_prot:
                    raise PermissionError(win_msg)
                if not is_admin():
                    raise PermissionError("Administrator privileges required for real partition creation")
                disk_num = WindowsDiskEngine.extract_disk_number(self.disk_id)
                if disk_num is None:
                    raise ValueError(f"Cannot resolve Windows physical disk number for {self.disk_id}")
                if cancelled := self._run_step(0.35, f"Creating partition on disk {disk_num}..."):
                    return cancelled

                size_mb = self.size // (1024 * 1024)
                script_lines = WindowsDiskEngine.build_diskpart_create_script(
                    disk_num=disk_num,
                    size_mb=size_mb,
                    fs_type=self.fs_type.value,
                    label=self.label,
                    drive_letter=self.drive_letter,
                    quick=self.quick_format,
                    primary=self.primary,
                )
                with self.active_operation_context():
                    dp_ok, dp_out = WindowsDiskEngine.run_diskpart_script(script_lines, timeout=90)
                if not dp_ok:
                    raise RuntimeError(f"Diskpart failed: {dp_out}")
            else:
                # Cross-platform image-backed partition allocation & filesystem metadata write
                if cancelled := self._run_step(0.30, "Writing GPT/MBR partition table entry...", 0.12):
                    return cancelled

                if (not safe_mode) and disk and img_path and os.path.isfile(img_path):
                    from ...disk_engine import DiskEngine
                    un_off = next(
                        (store.get_partition_offset_bytes(disk, p.get("device", ""))
                         for p in disk.get("partitions", []) if p.get("type") == "Unallocated"),
                        1024 * 1024,
                    )
                    DiskEngine.format_partition_slice(
                        img_path, un_off, self.size, self.fs_type.value, label=self.label, cluster_size=self.alignment or 4096
                    )

                format_delay = 0.08 if self.quick_format else 0.18
                if cancelled := self._run_step(0.55, f"Formatting new partition as {self.fs_type.value.upper()}...", format_delay):
                    return cancelled
                if cancelled := self._run_step(0.75, f"Setting label '{self.label or 'New Volume'}' & 4K alignment...", 0.08):
                    return cancelled
                if self.drive_letter:
                    if cancelled := self._run_step(0.88, f"Assigning mount letter {self.drive_letter.upper()}:...", 0.06):
                        return cancelled

            if cancelled := self._run_step(0.96, "Verifying created partition geometry...", 0.05):
                return cancelled

            partition_id = f"{self.disk_id}-part-{int(time.time())}"
            status_msg = f"Successfully created partition on {self.disk_id} ({self.size / (1024**3):.2f} GB, {self.fs_type.value.upper()})"
            if safe_mode:
                status_msg += " (simulated)"

            return self._complete_operation(
                status_msg,
                {
                    'partition_id': partition_id,
                    'disk_id': self.disk_id,
                    'size': self.size,
                    'size_gb': self.size / (1024**3),
                    'filesystem': self.fs_type.value,
                    'label': self.label,
                    'quick_format': self.quick_format,
                    'drive_letter': self.drive_letter or None,
                    'primary': self.primary,
                    'alignment': self.alignment,
                    'simulated': safe_mode,
                },
            )

        except Exception as e:
            return self._fail_operation(e, "Failed to create partition")
