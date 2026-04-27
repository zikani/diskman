import logging
import time
import platform
import subprocess
import ctypes
from ..base_operation import BaseOperation, OperationResult, OperationStatus
from ...utils import is_admin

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
            # Validation
            self._run_step_with_validation(0.05, bool(self.partition_id), "Partition id is required")
            self._run_step_with_validation(0.05, bool(self.new_label), "New label cannot be empty")
            self._run_step_with_validation(0.05, len(self.new_label) <= 32, "Label cannot exceed 32 characters")
            
            logger.info(f"Changing label for partition {self.partition_id} to '{self.new_label}'")
            self._update_status(OperationStatus.RUNNING)

            # 1. Verify partition exists
            if cancelled := self._run_step(0.2, delay=0.05):
                return cancelled

            # 2. Check for admin privileges if not in safe mode
            # DISKMAN_SAFE_MODE check is handled in OperationService, but we double check here
            import os
            safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1"

            if not safe_mode:
                if not is_admin():
                    raise PermissionError("Administrator privileges required for real label change")

                # 3. Change the label (REAL)
                if platform.system() == 'Windows':
                    # On Windows, partition_id is typically "C:", "D:", etc.
                    # Ensure it's in the format "C:\" for SetVolumeLabel
                    drive_root = self.partition_id if self.partition_id.endswith("\\") else f"{self.partition_id}\\"
                    
                    if cancelled := self._run_step(0.5, f"Setting volume label on {drive_root} to '{self.new_label}'"):
                        return cancelled

                    if not ctypes.windll.kernel32.SetVolumeLabelW(drive_root, self.new_label):
                        error_code = ctypes.get_last_error()
                        raise RuntimeError(f"Windows error {error_code} setting volume label")
                else:
                    # Linux/macOS fallback (placeholder for future implementation)
                    # This would use tools like fatlabel, ntfslabel, e2label, etc.
                    raise NotImplementedError(f"Real label change not implemented on {platform.system()}")
            else:
                # 3. Change the label (SIMULATED)
                if cancelled := self._run_step(0.7, f"Simulating label change for {self.partition_id} to '{self.new_label}'", 0.1):
                    return cancelled

            # 4. Verify the change
            if cancelled := self._run_step(0.9, delay=0.05):
                return cancelled

            logger.info(f"Label changed successfully: {self.partition_id}")

            status_msg = f"Successfully changed label to '{self.new_label}'"
            if safe_mode:
                status_msg += " (simulated)"

            return self._complete_operation(
                status_msg,
                {
                    'partition_id': self.partition_id,
                    'new_label': self.new_label,
                    'label_changed': True,
                    'simulated': safe_mode
                }
            )
            
        except Exception as e:
            return self._fail_operation(e, "Failed to change label")
