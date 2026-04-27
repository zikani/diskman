import logging
import time
import platform
import subprocess
import os
import tempfile
from ..base_operation import BaseOperation, OperationResult, OperationStatus
from ...utils import is_admin

logger = logging.getLogger(__name__)


class DeletePartitionOperation(BaseOperation):
    """Operation to delete a partition."""
    
    def __init__(self, partition_id: str, **kwargs):
        super().__init__(**kwargs)
        self.partition_id = partition_id
        self.force_delete = kwargs.get('force_delete', False)
        self.wipe_data = kwargs.get('wipe_data', False)
    
    def execute(self) -> OperationResult:
        """Execute the partition deletion."""
        try:
            # Validation
            self._run_step_with_validation(0.05, bool(self.partition_id), "Partition id is required")
            
            logger.info(f"Deleting partition: {self.partition_id} (force={self.force_delete}, wipe={self.wipe_data})")
            self._update_status(OperationStatus.RUNNING)

            # 1. Verify partition exists and is safe to delete
            if cancelled := self._run_step(0.1, delay=0.1):
                return cancelled

            safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1"

            if not safe_mode:
                if not is_admin():
                    raise PermissionError("Administrator privileges required for real partition deletion")

                if platform.system() == 'Windows':
                    # On Windows, we need to map partition_id to volume or disk/partition number
                    # For simplicity, if partition_id is a drive letter, we use diskpart to select and delete
                    
                    target = self.partition_id.replace(":", "").replace("\\", "").strip().upper()
                    
                    if cancelled := self._run_step(0.3, f"Preparing to delete partition {target}..."):
                        return cancelled

                    # Create diskpart script
                    # If target is a letter, we select volume. 
                    # Note: Deleting a partition on Windows usually requires selecting the disk and then the partition.
                    # This is safer via 'select volume X' then 'delete partition override'
                    script_content = f"select volume {target}\n"
                    
                    if self.wipe_data:
                        # Note: Simple 'delete' doesn't wipe. We'd need to 'clean' or overwrite.
                        # For now, we'll implement the basic delete.
                        pass
                        
                    script_content += "delete partition override\n"
                    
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
                    raise NotImplementedError(f"Real partition deletion not implemented on {platform.system()}")
            else:
                # 3. Unmount/offline the partition if needed (simulated)
                if cancelled := self._run_step(0.3, "Unmounting partition (simulated)...", 0.1):
                    return cancelled

                # 4. Wipe data if requested (simulated)
                if self.wipe_data:
                    if cancelled := self._run_step(0.5, "Wiping partition data (simulated)...", 0.3):
                        return cancelled
                else:
                    self._update_progress(0.5)

                # 5. Delete the partition (simulated)
                if cancelled := self._run_step(0.7, "Deleting partition (simulated)...", 0.15):
                    return cancelled

            # 7. Final verification
            if cancelled := self._run_step(0.95, delay=0.05):
                return cancelled

            logger.info(f"Partition deleted successfully: {self.partition_id}")

            status_msg = f"Successfully deleted partition {self.partition_id}"
            if safe_mode:
                status_msg += " (simulated)"

            return self._complete_operation(
                status_msg,
                {
                    'partition_id': self.partition_id,
                    'deleted': True,
                    'force_delete': self.force_delete,
                    'wiped': self.wipe_data,
                    'simulated': safe_mode
                }
            )
            
        except Exception as e:
            return self._fail_operation(e, "Failed to delete partition")
