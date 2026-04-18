from ...models import FileSystem
from ..base_operation import BaseOperation, OperationResult, OperationStatus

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
    
    def execute(self) -> OperationResult:
        """Execute the partition creation (validated simulation)."""
        try:
            if not self.disk_id:
                raise ValueError("Disk id is required")
            if self.size <= 0:
                raise ValueError("Partition size must be greater than zero")
            if self.fs_type == FileSystem.UNKNOWN:
                raise ValueError("Filesystem type must be specified")

            self._update_status(OperationStatus.RUNNING)
            self._update_progress(0.1)

            # 1. Validate disk and parameters
            self._update_progress(0.2)

            if self._is_cancelled:
                self._update_status(OperationStatus.CANCELLED)
                return OperationResult(success=False, message="Operation cancelled by user")

            # 2. Create partition (simulated)
            self._update_progress(0.5)

            if self._is_cancelled:
                self._update_status(OperationStatus.CANCELLED)
                return OperationResult(success=False, message="Operation cancelled by user")

            # 3. Format partition (simulated)
            self._update_progress(0.8)

            # 4. Assign drive letter if specified
            if self.drive_letter:
                self._update_progress(0.9)

            self._update_progress(1.0)
            self._update_status(OperationStatus.COMPLETED)

            partition_id = f"{self.disk_id}-part-{self.size}"
            return OperationResult(
                success=True,
                message=(
                    f"Successfully created partition on {self.disk_id} "
                    f"with {self.fs_type.value.upper()} filesystem (simulated)"
                ),
                data={
                    'partition_id': partition_id,
                    'disk_id': self.disk_id,
                    'size': self.size,
                    'filesystem': self.fs_type.value,
                    'quick_format': self.quick_format,
                    'drive_letter': self.drive_letter or None
                }
            )
            
        except Exception as e:
            self._update_status(OperationStatus.FAILED)
            return OperationResult(
                success=False,
                message=f"Failed to create partition: {str(e)}",
                error=e
            )
