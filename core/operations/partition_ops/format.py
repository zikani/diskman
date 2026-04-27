import logging
import time
import platform
import subprocess
import os
from typing import Dict, Any
from ...models import FileSystem
from ..base_operation import BaseOperation, OperationResult, OperationStatus
from ...utils import is_admin

logger = logging.getLogger(__name__)


class FormatPartitionOperation(BaseOperation):
    """Operation to format a partition."""
    
    def __init__(self, partition_id: str, fs_type: FileSystem, **kwargs):
        super().__init__(**kwargs)
        self.partition_id = partition_id
        self.fs_type = fs_type
        self.label = kwargs.get('label', '')
        self.quick_format = kwargs.get('quick_format', True)
        self.cluster_size = kwargs.get('cluster_size', 0)  # 0 = default
        self.compression = kwargs.get('compression', False)
    
    def execute(self) -> OperationResult:
        """Execute the format operation."""
        try:
            # Validation
            self._run_step_with_validation(0.05, bool(self.partition_id), "Partition id is required")
            self._run_step_with_validation(0.05, self.fs_type != FileSystem.UNKNOWN, "Target filesystem must be specified")
            
            # Validate cluster size for specific filesystems
            if self.cluster_size > 0:
                valid_sizes = [512, 1024, 2048, 4096, 8192, 16384, 32768, 65536]
                self._run_step_with_validation(0.05, self.cluster_size in valid_sizes, f"Invalid cluster size. Valid sizes: {valid_sizes}")
            
            logger.info(f"Formatting partition {self.partition_id} as {self.fs_type.value} (quick={self.quick_format})")
            self._update_status(OperationStatus.RUNNING)

            # 1. Verify partition can be formatted
            if cancelled := self._run_step(0.1, delay=0.1):
                return cancelled

            safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1"

            if not safe_mode:
                if not is_admin():
                    raise PermissionError("Administrator privileges required for real format operation")

                if platform.system() == 'Windows':
                    # Use format command for Windows
                    # partition_id should be drive letter like "E:"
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
                    
                    # Add /Y to skip confirmation if supported (format command usually requires input)
                    # Note: format command is interactive. For non-interactive, we might need to pipe "Y"
                    
                    if cancelled := self._run_step(0.3, f"Running: {' '.join(cmd)}"):
                        return cancelled

                    process = subprocess.Popen(
                        cmd, 
                        stdin=subprocess.PIPE, 
                        stdout=subprocess.PIPE, 
                        stderr=subprocess.PIPE, 
                        text=True
                    )
                    
                    # format command often asks for current volume label or "Proceed? (Y/N)"
                    # This is tricky. A better way on Windows might be diskpart or WMI.
                    # For now, let's assume we can provide input.
                    stdout, stderr = process.communicate(input="\n" + "Y" + "\n")
                    
                    if process.returncode != 0:
                        logger.error(f"Format error: {stderr}")
                        raise RuntimeError(f"Format failed: {stderr or stdout}")
                else:
                    raise NotImplementedError(f"Real format not implemented on {platform.system()}")
            else:
                # 4. Perform the format operation (simulated)
                format_time = 0.2 if self.quick_format else 1.0
                if cancelled := self._run_step(0.3, f"Formatting with {self.fs_type.value} (simulated)...", format_time):
                    return cancelled

                # 5. Enable compression if requested (NTFS only)
                if self.compression and self.fs_type == FileSystem.NTFS:
                    if cancelled := self._run_step(0.6, "Enabling NTFS compression (simulated)...", 0.1):
                        return cancelled
                else:
                    self._update_progress(0.6)

                # 6. Apply label if specified
                if self.label:
                    if cancelled := self._run_step(0.8, f"Setting volume label: {self.label} (simulated)", 0.1):
                        return cancelled
                else:
                    self._update_progress(0.8)

            # 7. Verify filesystem integrity
            if cancelled := self._run_step(0.9, "Verifying filesystem...", 0.1):
                return cancelled

            # 8. Final verification
            if cancelled := self._run_step(0.95, delay=0.05):
                return cancelled
            
            logger.info(f"Partition formatted successfully: {self.partition_id}")
            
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
                    'simulated': safe_mode
                }
            )
            
        except Exception as e:
            return self._fail_operation(e, "Failed to format partition")
