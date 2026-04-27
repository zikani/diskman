import logging
import time
from ..base_operation import BaseOperation, OperationResult, OperationStatus

logger = logging.getLogger(__name__)


class SetReadOnlyOperation(BaseOperation):
    """Operation to set a partition as read-only or writable."""
    
    def __init__(self, partition_id: str, readonly: bool = True, **kwargs):
        super().__init__(**kwargs)
        self.partition_id = partition_id
        self.readonly = readonly
    
    def execute(self) -> OperationResult:
        """Execute the set read-only operation (validated simulation)."""
        try:
            # Validation
            self._run_step_with_validation(0.05, bool(self.partition_id), "Partition id is required")
            
            action = "setting read-only" if self.readonly else "setting writable"
            logger.info(f"{action.capitalize()} for partition {self.partition_id}")
            self._update_status(OperationStatus.RUNNING)

            # 1. Verify partition exists
            if cancelled := self._run_step(0.2, delay=0.05):
                return cancelled

            # 2. Check if partition is system/boot partition
            if cancelled := self._run_step(0.3, delay=0.05):
                return cancelled

            # 3. Unmount partition if needed
            if cancelled := self._run_step(0.4, "Unmounting partition...", 0.1):
                return cancelled

            # 4. Set partition attributes
            if cancelled := self._run_step(0.6, f"Setting partition as {'read-only' if self.readonly else 'writable'}...", 0.1):
                return cancelled

            # 5. Remount partition
            if cancelled := self._run_step(0.8, "Remounting partition...", 0.1):
                return cancelled

            # 6. Final verification
            if cancelled := self._run_step(0.95, delay=0.05):
                return cancelled

            logger.info(f"Partition attribute set successfully: {self.partition_id}")

            return self._complete_operation(
                f"Successfully set {self.partition_id} as {'read-only' if self.readonly else 'writable'} (simulated)",
                {
                    'partition_id': self.partition_id,
                    'readonly': self.readonly
                }
            )
            
        except Exception as e:
            return self._fail_operation(e, "Failed to set partition attribute")
