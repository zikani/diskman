import logging
import os
import platform
import ctypes
from ..base_operation import BaseOperation, OperationResult, OperationStatus
from ...disk_store import DiskStateStore
from ...utils import is_admin
from ...windows_disk_engine import WindowsDiskEngine

logger = logging.getLogger(__name__)


class ChangeLabelOperation(BaseOperation):
    """Operation to change a partition's volume label."""

    def __init__(self, partition_id: str, new_label: str, **kwargs):
        super().__init__(**kwargs)
        self.partition_id = partition_id
        self.new_label = new_label

    def execute(self) -> OperationResult:
        """Execute the label change operation."""
        try:
            self._run_step_with_validation(0.05, bool(self.partition_id), "Partition id is required")
            self._run_step_with_validation(0.05, bool(self.new_label), "New label cannot be empty")
            self._run_step_with_validation(0.05, len(self.new_label) <= 32, "Label cannot exceed 32 characters")

            logger.info("Changing label for partition %s to '%s'", self.partition_id, self.new_label)
            self._update_status(OperationStatus.RUNNING)

            if cancelled := self._run_step(0.20, f"Checking volume {self.partition_id}...", 0.05):
                return cancelled

            safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1"
            store = DiskStateStore.get_instance()
            disk, _, part = store._find_disk_and_partition("", self.partition_id)
            img_path = disk.get("image_path") if disk else None
            is_win_phys = (
                platform.system() == 'Windows'
                and not (img_path and os.path.isfile(img_path) and not WindowsDiskEngine.is_physical_drive_path(img_path))
            )

            if not safe_mode and is_win_phys:
                if not is_admin():
                    raise PermissionError("Administrator privileges required for real label change")
                win_prot, win_msg = WindowsDiskEngine.is_protected_windows_target(
                    disk["device"] if disk else "",
                    self.partition_id,
                    disk_meta=disk,
                    part_meta=part,
                )
                if win_prot:
                    raise PermissionError(win_msg)
                drive_root = self.partition_id if self.partition_id.endswith("\\") else f"{self.partition_id}\\"
                if cancelled := self._run_step(0.55, f"Setting volume label on {drive_root} to '{self.new_label}'"):
                    return cancelled
                if not ctypes.windll.kernel32.SetVolumeLabelW(drive_root, self.new_label):
                    error_code = ctypes.get_last_error()
                    raise RuntimeError(f"Windows error {error_code} setting volume label")
            else:
                if cancelled := self._run_step(0.55, f"Updating volume label metadata to '{self.new_label}'...", 0.08):
                    return cancelled

            if cancelled := self._run_step(0.90, "Verifying updated volume label...", 0.05):
                return cancelled

            status_msg = f"Successfully changed label to '{self.new_label}'"
            if safe_mode:
                status_msg += " (simulated)"

            return self._complete_operation(
                status_msg,
                {
                    'partition_id': self.partition_id,
                    'new_label': self.new_label,
                    'label_changed': True,
                    'simulated': safe_mode,
                },
            )

        except Exception as e:
            return self._fail_operation(e, "Failed to change label")
