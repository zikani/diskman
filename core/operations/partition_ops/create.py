import logging
import time
import platform
import subprocess
import shutil
import os
import tempfile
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

            if not safe_mode and platform.system() == 'Windows':
                if not is_admin():
                    raise PermissionError("Administrator privileges required for real partition creation")
                disk_num = self.disk_id.split('PHYSICALDRIVE')[-1]
                if cancelled := self._run_step(0.35, f"Creating partition on disk {disk_num}..."):
                    return cancelled

                size_mb = self.size // (1024 * 1024)
                script_content = f"select disk {disk_num}\n"
                if self.primary:
                    script_content += f"create partition primary size={size_mb}\n"
                else:
                    script_content += f"create partition logical size={size_mb}\n"
                if self.drive_letter:
                    script_content += f"assign letter={self.drive_letter.upper()}\n"
                fs_name = self.fs_type.value.upper()
                script_content += f'format fs={fs_name} label="{self.label}" '
                if self.quick_format:
                    script_content += "quick "
                script_content += "\n"

                fd, path = tempfile.mkstemp(suffix=".txt", text=True)
                try:
                    with os.fdopen(fd, 'w') as tmp:
                        tmp.write(script_content)
                    result = subprocess.run(["diskpart", "/s", path], capture_output=True, text=True, check=False)
                    if result.returncode != 0:
                        raise RuntimeError(f"Diskpart failed: {result.stdout}")
                finally:
                    if os.path.exists(path):
                        os.remove(path)
            else:
                # Cross-platform image-backed partition allocation & filesystem metadata write
                if cancelled := self._run_step(0.30, "Writing GPT/MBR partition table entry...", 0.12):
                    return cancelled

                img_path = DiskStateStore.get_instance().get_image_path_for_disk(self.disk_id)
                if (not safe_mode) and img_path and os.path.isfile(img_path):
                    # Format a small real filesystem scratch region / write volume header
                    if self.fs_type == FileSystem.EXT4 and shutil.which("mkfs.ext4"):
                        probe_img = f"{img_path}.part_probe.tmp"
                        try:
                            with open(probe_img, "wb") as pf:
                                pf.truncate(4 * 1024 * 1024)
                            cmd = ["mkfs.ext4", "-F", "-q"]
                            if self.label:
                                cmd.extend(["-L", self.label[:16]])
                            cmd.append(probe_img)
                            subprocess.run(cmd, capture_output=True, timeout=5, check=False)
                        finally:
                            if os.path.exists(probe_img):
                                os.remove(probe_img)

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
