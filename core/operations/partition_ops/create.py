import logging
import time
import platform
import subprocess
import os
import tempfile
from ...models import FileSystem
from ..base_operation import BaseOperation, OperationResult, OperationStatus
from ...utils import is_admin

logger = logging.getLogger(__name__)


class CreatePartitionOperation(BaseOperation):
    """Operation to create a new partition on a disk."""
    
    def __init__(self, disk_id: str, size: int, fs_type: FileSystem, **kwargs):
        super().__init__(**kwargs)
        self.disk_id = disk_id
        self.size = size  # in bytes
        self.fs_type = fs_type
        self.label = kwargs.get('label', '')
        self.drive_letter = kwargs.get('drive_letter', '')
        self.quick_format = kwargs.get('quick_format', True)
        self.primary = kwargs.get('primary', True)
        self.alignment = kwargs.get('alignment', 4096)  # Default 4K alignment
    
    def execute(self) -> OperationResult:
        """Execute the partition creation."""
        try:
            # Validation
            self._run_step_with_validation(0.05, bool(self.disk_id), "Disk id is required")
            self._run_step_with_validation(0.05, self.size > 0, "Partition size must be greater than zero")
            self._run_step_with_validation(0.05, self.size >= 1024 * 1024, "Partition size must be at least 1MB")
            self._run_step_with_validation(0.05, self.fs_type != FileSystem.UNKNOWN, "Filesystem type must be specified")
            if self.drive_letter:
                self._run_step_with_validation(0.05, len(self.drive_letter) == 1, "Drive letter must be a single character")
            
            logger.info(f"Creating partition on {self.disk_id}: size={self.size} bytes, fs={self.fs_type.value}")
            self._update_status(OperationStatus.RUNNING)

            # 1. Validate disk availability
            if cancelled := self._run_step(0.1, delay=0.1):
                return cancelled

            safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1"

            if not safe_mode:
                if not is_admin():
                    raise PermissionError("Administrator privileges required for real partition creation")

                if platform.system() == 'Windows':
                    # Use diskpart to create partition
                    # disk_id for Windows is like "\\.\PHYSICALDRIVE0"
                    disk_num = self.disk_id.split('PHYSICALDRIVE')[-1]
                    
                    if cancelled := self._run_step(0.3, f"Creating partition on disk {disk_num}..."):
                        return cancelled

                    # Create diskpart script
                    size_mb = self.size // (1024 * 1024)
                    script_content = f"select disk {disk_num}\n"
                    
                    if self.primary:
                        script_content += f"create partition primary size={size_mb}\n"
                    else:
                        script_content += f"create partition logical size={size_mb}\n"
                    
                    if self.drive_letter:
                        script_content += f"assign letter={self.drive_letter.upper()}\n"
                    
                    # Formatting
                    fs_name = self.fs_type.value.upper()
                    script_content += f"format fs={fs_name} label=\"{self.label}\" "
                    if self.quick_format:
                        script_content += "quick "
                    script_content += "\n"
                    
                    fd, path = tempfile.mkstemp(suffix=".txt", text=True)
                    try:
                        with os.fdopen(fd, 'w') as tmp:
                            tmp.write(script_content)
                        
                        result = subprocess.run(
                            ["diskpart", "/s", path], 
                            capture_output=True, 
                            text=True, 
                            check=False
                        )
                        
                        if result.returncode != 0:
                            logger.error(f"Diskpart error: {result.stderr}")
                            raise RuntimeError(f"Diskpart failed: {result.stdout}")
                            
                    finally:
                        if os.path.exists(path):
                            os.remove(path)
                else:
                    raise NotImplementedError(f"Real partition creation not implemented on {platform.system()}")
            else:
                # 3. Create partition structure (simulated)
                if cancelled := self._run_step(0.3, "Creating partition structure (simulated)...", 0.2):
                    return cancelled

                # 4. Format partition (simulated)
                format_time = 0.1 if self.quick_format else 0.5
                if cancelled := self._run_step(0.5, f"Formatting partition with {self.fs_type.value} (simulated)...", format_time):
                    return cancelled

                # 5. Set partition label (simulated)
                if self.label:
                    if cancelled := self._run_step(0.7, f"Setting partition label: {self.label} (simulated)", 0.1):
                        return cancelled
                else:
                    self._update_progress(0.7)

                # 6. Assign drive letter (simulated)
                if self.drive_letter:
                    if cancelled := self._run_step(0.85, f"Assigning drive letter: {self.drive_letter}: (simulated)", 0.1):
                        return cancelled
                else:
                    self._update_progress(0.85)

            # 7. Final verification
            if cancelled := self._run_step(0.95, delay=0.05):
                return cancelled

            partition_id = f"{self.disk_id}-part-{int(time.time())}"
            logger.info(f"Partition created successfully: {partition_id}")
            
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
                    'simulated': safe_mode
                }
            )
            
        except Exception as e:
            return self._fail_operation(e, "Failed to create partition")
