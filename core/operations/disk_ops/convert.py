from enum import Enum
from ..base_operation import BaseOperation, OperationResult, OperationStatus

class PartitionTableType(Enum):
    MBR = 'mbr'
    GPT = 'gpt'

class ConvertDiskOperation(BaseOperation):
    """Operation to convert a disk between partition table types (MBR/GPT)."""
    
    def __init__(self, disk_id: str, target_type: PartitionTableType, **kwargs):
        super().__init__(**kwargs)
        self.disk_id = disk_id
        self.target_type = target_type
        self.force = kwargs.get('force', False)
    
    def execute(self) -> OperationResult:
        """Execute the disk conversion operation (validated simulation)."""
        try:
            if not self.disk_id:
                raise ValueError("Disk id is required")
            if self.target_type not in (PartitionTableType.MBR, PartitionTableType.GPT):
                raise ValueError("Target partition type is invalid")

            self._update_status(OperationStatus.RUNNING)
            self._update_progress(0.1)

            # 1. Verify disk exists and is accessible
            self._update_progress(0.2)

            if self._is_cancelled:
                self._update_status(OperationStatus.CANCELLED)
                return OperationResult(success=False, message="Operation cancelled by user")

            # 2. Check if conversion is possible/safe
            self._update_progress(0.3)

            if self._is_cancelled:
                self._update_status(OperationStatus.CANCELLED)
                return OperationResult(success=False, message="Operation cancelled by user")

            # 3. Backup partition table
            self._update_progress(0.4)

            # 4. Perform the conversion
            self._update_progress(0.7)

            # 5. Verify the new partition table
            self._update_progress(0.9)

            self._update_progress(1.0)
            self._update_status(OperationStatus.COMPLETED)

            return OperationResult(
                success=True,
                message=(
                    f"Successfully converted disk {self.disk_id} to "
                    f"{self.target_type.value.upper()} (simulated)"
                ),
                data={
                    'disk_id': self.disk_id,
                    'partition_table': self.target_type.value,
                    'force': self.force
                }
            )
            
        except Exception as e:
            self._update_status(OperationStatus.FAILED)
            return OperationResult(
                success=False,
                message=f"Failed to convert disk: {str(e)}",
                error=e
            )
