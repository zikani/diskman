import logging
import time
from ..base_operation import BaseOperation, OperationResult, OperationStatus

logger = logging.getLogger(__name__)


class HidePartitionOperation(BaseOperation):
    """Operation to hide a partition (remove drive letter)."""
    
    def __init__(self, partition_id: str, hide: bool = True, **kwargs):
        super().__init__(**kwargs)
        self.partition_id = partition_id
        self.hide = hide  # True to hide, False to unhide
    
    def execute(self) -> OperationResult:
        """Execute the hide/unhide operation (validated simulation)."""
        try:
            # Validation
            self._run_step_with_validation(0.05, bool(self.partition_id), "Partition id is required")
            
            action = "hiding" if self.hide else "unhiding"
            logger.info(f"{action.capitalize()} partition {self.partition_id}")
            self._update_status(OperationStatus.RUNNING)

            # 1. Verify partition exists
            if cancelled := self._run_step(0.2, delay=0.05):
                return cancelled

            # 2. Check if partition is system/boot partition
            if cancelled := self._run_step(0.3, delay=0.05):
                return cancelled

            # 3. Remove or assign drive letter
            if self.hide:
                if cancelled := self._run_step(0.5, "Removing drive letter to hide partition...", 0.1):
                    return cancelled
            else:
                if cancelled := self._run_step(0.5, "Assigning drive letter to unhide partition...", 0.1):
                    return cancelled

            # 4. Update partition attributes
            if cancelled := self._run_step(0.7, "Updating partition attributes...", 0.1):
                return cancelled

            # 5. Final verification
            if cancelled := self._run_step(0.95, delay=0.05):
                return cancelled

            logger.info(f"Partition {'hidden' if self.hide else 'unhidden'} successfully: {self.partition_id}")

            return self._complete_operation(
                f"Successfully {'hid' if self.hide else 'unhid'} partition {self.partition_id} (simulated)",
                {
                    'partition_id': self.partition_id,
                    'hidden': self.hide
                }
            )
            
        except Exception as e:
            return self._fail_operation(e, f"Failed to {'hide' if self.hide else 'unhide'} partition")
