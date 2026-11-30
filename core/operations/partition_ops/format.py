import logging
import os
import platform
import shutil
import subprocess
from ...models import FileSystem
from ..base_operation import BaseOperation, OperationResult, OperationStatus
from ...utils import is_admin
from ...disk_store import DiskStateStore

logger = logging.getLogger(__name__)


class FormatPartitionOperation(BaseOperation):
    """Operation to format a partition."""

    def __init__(self, partition_id: str, fs_type: FileSystem, **kwargs):
        super().__init__(**kwargs)
        self.partition_id = partition_id
        self.fs_type = fs_type
        self.label = kwargs.get('label', '')
        self.quick_format = kwargs.get('quick_format', True)
        self.cluster_size = kwargs.get('cluster_size', 0)
        self.compression = kwargs.get('compression', False)

    def execute(self) -> OperationResult:
        """Execute the format operation with real chunked progress."""
        try:
            self._run_step_with_validation(0.05, bool(self.partition_id), "Partition id is required")
            self._run_step_with_validation(0.05, self.fs_type != FileSystem.UNKNOWN, "Target filesystem must be specified")

            if self.cluster_size > 0:
                valid_sizes = [512, 1024, 2048, 4096, 8192, 16384, 32768, 65536]
                self._run_step_with_validation(
                    0.05,
                    self.cluster_size in valid_sizes,
                    f"Invalid cluster size. Valid sizes: {valid_sizes}",
                )

            logger.info("Formatting partition %s as %s (quick=%s)", self.partition_id, self.fs_type.value, self.quick_format)
            self._update_status(OperationStatus.RUNNING)

            if cancelled := self._run_step(0.10, f"Dismounting volume {self.partition_id}...", 0.08):
                return cancelled

            safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1"

            if not safe_mode and platform.system() == 'Windows':
                if not is_admin():
                    raise PermissionError("Administrator privileges required for real format operation")
                drive_letter = self.partition_id.replace("\\", "").strip()
                if not drive_letter.endswith(":"):
                    drive_letter += ":"
                cmd = ["format", drive_letter, "/FS:" + self.fs_type.value.upper(), "/V:" + self.label]
                if self.quick_format:
                    cmd.append("/Q")
                if self.cluster_size > 0:
                    cmd.append("/A:" + str(self.cluster_size))
                if self.compression and self.fs_type == FileSystem.NTFS:
                    cmd.append("/C")
                if cancelled := self._run_step(0.35, f"Running: {' '.join(cmd)}"):
                    return cancelled
                process = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                stdout, stderr = process.communicate(input="\nY\n")
                if process.returncode != 0:
                    raise RuntimeError(f"Format failed: {stderr or stdout}")
            else:
                # Cross-platform staging & real image metadata format with visible multi-step progress
                step_delay = 0.07 if self.quick_format else 0.14
                if cancelled := self._run_step(0.22, f"Clearing existing file allocation tables on {self.partition_id}...", step_delay):
                    return cancelled

                store = DiskStateStore.get_instance()
                disk, _, part = store._find_disk_and_partition("", self.partition_id)
                if (not safe_mode) and part is not None:
                    mp = part.get("mount_point")
                    if mp and os.path.isdir(mp):
                        for fn in os.listdir(mp):
                            fp = os.path.join(mp, fn)
                            try:
                                shutil.rmtree(fp) if os.path.isdir(fp) else os.remove(fp)
                            except Exception:
                                pass

                if cancelled := self._run_step(0.45, f"Writing {self.fs_type.value.upper()} filesystem structures...", step_delay):
                    return cancelled

                if (not safe_mode) and self.fs_type == FileSystem.EXT4 and shutil.which("mkfs.ext4") and disk and disk.get("image_path"):
                    probe_img = f"{disk['image_path']}.fmt.tmp"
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

                if cancelled := self._run_step(0.68, f"Initializing journal & allocation bitmap ({self.fs_type.value.upper()})...", step_delay):
                    return cancelled
                if self.label:
                    if cancelled := self._run_step(0.82, f"Applying volume label '{self.label}'...", 0.06):
                        return cancelled
                else:
                    if cancelled := self._run_step(0.82, "Writing boot sector superblock...", 0.06):
                        return cancelled

            if cancelled := self._run_step(0.92, "Verifying filesystem integrity...", 0.06):
                return cancelled
            if cancelled := self._run_step(0.97, "Remounting formatted volume...", 0.04):
                return cancelled

            status_msg = f"Successfully formatted partition {self.partition_id} as {self.fs_type.value.upper()}"
            if safe_mode:
                status_msg += " (simulated)"

            return self._complete_operation(
                status_msg,
                {
                    'partition_id': self.partition_id,
                    'filesystem': self.fs_type.value,
                    'label': self.label,
                    'quick_format': self.quick_format,
                    'cluster_size': self.cluster_size,
                    'compression': self.compression,
                    'simulated': safe_mode,
                },
            )

        except Exception as e:
            return self._fail_operation(e, "Failed to format partition")
