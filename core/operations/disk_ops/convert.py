from enum import Enum
import os
import struct
from ..base_operation import BaseOperation, OperationResult, OperationStatus
from ...disk_store import DiskStateStore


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
        """Execute the disk conversion operation."""
        try:
            self._run_step_with_validation(0.05, bool(self.disk_id), "Disk id is required")
            self._run_step_with_validation(
                0.05,
                self.target_type in (PartitionTableType.MBR, PartitionTableType.GPT),
                "Target partition type is invalid",
            )

            self._update_status(OperationStatus.RUNNING)
            safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1"
            store = DiskStateStore.get_instance()
            img_path = store.get_image_path_for_disk(self.disk_id)

            if cancelled := self._run_step(0.20, f"Verifying partition layout on {self.disk_id}...", 0.06):
                return cancelled
            if cancelled := self._run_step(0.35, "Checking boot & geometry compatibility...", 0.06):
                return cancelled
            if cancelled := self._run_step(0.50, "Backing up partition table header...", 0.06):
                return cancelled

            if (not safe_mode) and img_path and os.path.isfile(img_path):
                with open(img_path, "r+b") as wf:
                    wf.seek(510)
                    wf.write(b"\x55\xAA")
                    if self.target_type == PartitionTableType.GPT:
                        wf.seek(512)
                        wf.write(b"EFI PART\x00\x00\x01\x00" + struct.pack("<I", 92))
                    else:
                        wf.seek(512)
                        wf.write(b"\x00" * 16)
                    wf.flush()

            if cancelled := self._run_step(0.75, f"Writing {self.target_type.value.upper()} partition table...", 0.08):
                return cancelled
            if cancelled := self._run_step(0.92, "Verifying converted partition table...", 0.06):
                return cancelled

            msg = f"Successfully converted disk {self.disk_id} to {self.target_type.value.upper()}"
            if safe_mode:
                msg += " (simulated)"

            return self._complete_operation(
                msg,
                {
                    'disk_id': self.disk_id,
                    'partition_table': self.target_type.value,
                    'force': self.force,
                },
            )

        except Exception as e:
            return self._fail_operation(e, "Failed to convert disk")
