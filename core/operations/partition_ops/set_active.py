import logging
import time
from ..base_operation import BaseOperation, OperationResult, OperationStatus

logger = logging.getLogger(__name__)


class SetActiveOperation(BaseOperation):
    """Operation to set a partition as the active/boot partition."""
    
    def __init__(self, partition_id: str, **kwargs):
        super().__init__(**kwargs)
        self.partition_id = partition_id
    
    def execute(self) -> OperationResult:
        """Execute the set active operation (validated simulation)."""
        try:
            # Validation
            self._run_step_with_validation(0.05, bool(self.partition_id), "Partition id is required")
            
            logger.info(f"Setting partition {self.partition_id} as active/boot partition")
            self._update_status(OperationStatus.RUNNING)

            # 1. Verify partition exists
            if cancelled := self._run_step(0.2, delay=0.05):
                return cancelled

            # 2. Check if partition is bootable
            if cancelled := self._run_step(0.3, delay=0.05):
                return cancelled

            # 3. Remove active flag from current active partition
            if cancelled := self._run_step(0.5, "Removing active flag from current partition...", 0.1):
                return cancelled

            # 4. Set active flag on target partition
            if cancelled := self._run_step(0.7, f"Setting active flag on {self.partition_id}...", 0.1):
                return cancelled

            # 5. Update boot configuration
            if cancelled := self._run_step(0.85, "Updating boot configuration...", 0.1):
                return cancelled

            # 6. Final verification
            if cancelled := self._run_step(0.95, delay=0.05):
                return cancelled

            logger.info(f"Active partition set successfully: {self.partition_id}")

            return self._complete_operation(
                f"Successfully set {self.partition_id} as active partition (simulated)",
                {
                    'partition_id': self.partition_id,
                    'is_active': True
                }
            )
            
        except Exception as e:
            return self._fail_operation(e, "Failed to set active partition")
