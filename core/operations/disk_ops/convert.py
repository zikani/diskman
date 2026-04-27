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
            self._run_step_with_validation(0.05, bool(self.disk_id), "Disk id is required")
            self._run_step_with_validation(0.05, self.target_type in (PartitionTableType.MBR, PartitionTableType.GPT), "Target partition type is invalid")

            self._update_status(OperationStatus.RUNNING)

            # 1. Verify disk exists and is accessible
            if cancelled := self._run_step(0.2):
                return cancelled

            # 2. Check if conversion is possible/safe
            if cancelled := self._run_step(0.3):
                return cancelled

            # 3. Backup partition table
            if cancelled := self._run_step(0.4):
                return cancelled

            # 4. Perform the conversion
            if cancelled := self._run_step(0.7):
                return cancelled

            # 5. Verify the new partition table
            if cancelled := self._run_step(0.9):
                return cancelled

            return self._complete_operation(
                f"Successfully converted disk {self.disk_id} to {self.target_type.value.upper()} (simulated)",
                {
                    'disk_id': self.disk_id,
                    'partition_table': self.target_type.value,
                    'force': self.force
                }
            )
            
        except Exception as e:
            return self._fail_operation(e, "Failed to convert disk")
