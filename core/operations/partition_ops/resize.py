from typing import Optional
from ..base_operation import BaseOperation, OperationResult, OperationStatus

class ResizePartitionOperation(BaseOperation):
    """Operation to resize/move a partition."""
    
    def __init__(self, partition_id: str, new_size: Optional[int] = None, 
                 new_start: Optional[int] = None, **kwargs):
        super().__init__(**kwargs)
        self.partition_id = partition_id
        self.new_size = new_size  # in bytes, None to keep current
        self.new_start = new_start  # in bytes, None to keep current
    
    def execute(self) -> OperationResult:
        """Execute the partition resize/move operation (validated simulation)."""
        try:
            if not self.partition_id:
                raise ValueError("Partition id is required")
            if self.new_size is not None and self.new_size <= 0:
                raise ValueError("New size must be greater than zero")
            if self.new_size is None and self.new_start is None:
                raise ValueError("At least one of new_size or new_start must be provided")

            self._update_status(OperationStatus.RUNNING)
            self._update_progress(0.1)

            # 1. Verify partition exists and can be resized/moved
            self._update_progress(0.2)

            if self._is_cancelled:
                self._update_status(OperationStatus.CANCELLED)
                return OperationResult(success=False, message="Operation cancelled by user")

            # 2. Check for filesystem support
            self._update_progress(0.3)

            if self._is_cancelled:
                self._update_status(OperationStatus.CANCELLED)
                return OperationResult(success=False, message="Operation cancelled by user")

            # 3. Perform resize/move operation (simulated)
            self._update_progress(0.7)

            # 4. Verify filesystem integrity
            self._update_progress(0.9)

            self._update_progress(1.0)
            self._update_status(OperationStatus.COMPLETED)

            return OperationResult(
                success=True,
                message=f"Successfully resized/moved partition {self.partition_id} (simulated)",
                data={
                    'partition_id': self.partition_id,
                    'new_size': self.new_size,
                    'new_start': self.new_start
                }
            )
            
        except Exception as e:
            self._update_status(OperationStatus.FAILED)
            return OperationResult(
                success=False,
                message=f"Failed to resize/move partition: {str(e)}",
                error=e
            )
