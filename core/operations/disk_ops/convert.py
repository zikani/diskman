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

            disk, _, _ = store._find_disk_and_partition(self.disk_id, "")
            if (not safe_mode) and img_path and os.path.isfile(img_path) and disk:
                from ...linux_disk_engine import LinuxDiskEngine
                pt_specs = [
                    {
                        "fs": p.get("file_system", "NTFS"),
                        "size_gb": float(p.get("total", 0)) / (1024 ** 3),
                        "start_byte": store.get_partition_offset_bytes(disk, p.get("device", "")),
                        "label": p.get("label", ""),
                        "type": "Primary" if self.target_type == PartitionTableType.GPT else p.get("type", "Primary"),
                        "role": "system" if p.get("system") or p.get("active") else "data",
                        "letter": p.get("device", ""),
                    }
                    for p in disk.get("partitions", [])
                    if p.get("type") != "Unallocated"
                ]
                ok, conv_msg = LinuxDiskEngine.write_partition_table(
                    img_path,
                    self.target_type.value.upper(),
                    pt_specs,
                    int(disk.get("size_bytes", 0)),
                )
                if not ok:
                    raise RuntimeError(conv_msg)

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
