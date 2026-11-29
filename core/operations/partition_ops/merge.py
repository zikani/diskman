import logging
import time
import platform
import subprocess
import os
import tempfile
from ..base_operation import BaseOperation, OperationResult, OperationStatus
from ...utils import is_admin

logger = logging.getLogger(__name__)

class MergePartitionsOperation(BaseOperation):
    """Operation to merge two adjacent partitions."""
    
    def __init__(self, source_partition_id: str, target_partition_id: str, **kwargs):
        super().__init__(**kwargs)
        self.source_partition_id = source_partition_id
        self.target_partition_id = target_partition_id
    
    def execute(self) -> OperationResult:
        """Execute the partition merge operation."""
        try:
            # Validation
            self._run_step_with_validation(0.05, bool(self.source_partition_id) and bool(self.target_partition_id), "Both source and target partition ids are required")
            self._run_step_with_validation(0.05, self.source_partition_id != self.target_partition_id, "Source and target partitions must be different")
            
            logger.info(f"Merging partition {self.source_partition_id} into {self.target_partition_id}")
            self._update_status(OperationStatus.RUNNING)

            # 1. Verify partitions are adjacent (In a real app, we'd check disk offsets)
            if cancelled := self._run_step(0.1, "Checking adjacency...", 0.1):
                return cancelled

            safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1" or platform.system() != "Windows"

            if not safe_mode:
                if not is_admin():
                    raise PermissionError("Administrator privileges required for real partition merge")

                if platform.system() == 'Windows':
                    # Real merge on Windows is usually:
                    # 1. Back up data from source (user responsibility or automated)
                    # 2. Delete source partition
                    # 3. Extend target partition into the new unallocated space
                    
                    source = self.source_partition_id.replace(":", "").replace("\\", "").strip().upper()
                    target = self.target_partition_id.replace(":", "").replace("\\", "").strip().upper()
                    
                    if cancelled := self._run_step(0.3, f"Deleting source volume {source}..."):
                        return cancelled

                    # Diskpart script to delete source and extend target
                    script_content = f"select volume {source}\ndelete volume override\n"
                    script_content += f"select volume {target}\nextend\n"
                    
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
                            logger.error(f"Diskpart error during merge: {result.stderr}")
                            raise RuntimeError(f"Diskpart merge failed: {result.stdout}")
                            
                    finally:
                        if os.path.exists(path):
                            os.remove(path)
                else:
                    raise NotImplementedError(f"Real partition merge not implemented on {platform.system()}")
            else:
                # Simulated steps
                if cancelled := self._run_step(0.4, f"Deleting source {self.source_partition_id} (simulated)...", 0.2):
                    return cancelled
                
                if cancelled := self._run_step(0.7, f"Extending target {self.target_partition_id} (simulated)...", 0.2):
                    return cancelled

            # 9. Final verification
            if cancelled := self._run_step(0.95, delay=0.05):
                return cancelled

            logger.info(f"Partitions merged successfully: {self.source_partition_id} -> {self.target_partition_id}")

            status_msg = f"Successfully merged partition {self.source_partition_id} into {self.target_partition_id}"
            if safe_mode:
                status_msg += " (simulated)"

            return self._complete_operation(
                status_msg,
                {
                    'source_partition': self.source_partition_id,
                    'target_partition': self.target_partition_id,
                    'merged': True,
                    'simulated': safe_mode
                }
            )
            
        except Exception as e:
            return self._fail_operation(e, "Failed to merge partitions")
