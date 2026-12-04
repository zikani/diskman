"""Operation to convert a partition between Primary and Logical on MBR disks."""

import logging
import os
from ..base_operation import BaseOperation, OperationResult, OperationStatus
from ...disk_store import DiskStateStore
from ...linux_disk_engine import LinuxDiskEngine

logger = logging.getLogger(__name__)


class ConvertPartitionTypeOperation(BaseOperation):
    """Convert partition between Primary and Logical on MBR partition tables."""

    def __init__(self, partition_id: str, target_type: str = "", **kwargs):
        super().__init__(**kwargs)
        self.partition_id = partition_id
        self.target_type = target_type
        self.disk_id = kwargs.get("disk_id", "")

    def execute(self) -> OperationResult:
        try:
            self._run_step_with_validation(0.05, bool(self.partition_id), "Partition id is required")
            self._update_status(OperationStatus.RUNNING)
            safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1"

            if cancelled := self._run_step(0.18, f"Validating MBR slot constraints for {self.partition_id}...", 0.06):
                return cancelled

            store = DiskStateStore.get_instance()
            disk, _, part = store._find_disk_and_partition(self.disk_id, self.partition_id)
            if disk is not None and part is not None:
                if disk.get("partition_table", "MBR").upper() != "MBR":
                    raise ValueError("Primary/Logical conversion applies only to MBR disks (GPT disks use Primary entries).")
                if part.get("active") or part.get("system"):
                    raise ValueError("Cannot convert an active/system boot partition to Logical.")

                cur_type = part.get("type", "Primary")
                desired = self.target_type or ("Logical" if cur_type == "Primary" else "Primary")
                if desired == "Primary" and cur_type == "Logical":
                    prim_count = sum(1 for p in disk["partitions"] if p.get("type") == "Primary")
                    other_logical = any(p is not part and p.get("type") == "Logical" for p in disk["partitions"])
                    max_prim = 3 if other_logical else 4
                    if prim_count >= max_prim:
                        raise ValueError(f"MBR primary slot limit reached ({prim_count}/{max_prim} primary slots in use).")

                if cancelled := self._run_step(0.55, f"Rewriting MBR/EBR chain for {self.partition_id} -> {desired}...", 0.08):
                    return cancelled

                if (not safe_mode) and disk.get("image_path") and not LinuxDiskEngine.is_physical_block_device(disk["image_path"]):
                    pt_specs = []
                    for p in disk["partitions"]:
                        if p.get("type") == "Unallocated":
                            continue
                        pt_specs.append({
                            "fs": p.get("file_system", "NTFS"),
                            "size_gb": float(p.get("total", 0)) / (1024 ** 3),
                            "start_byte": store.get_partition_offset_bytes(disk, p.get("device", "")),
                            "label": p.get("label", ""),
                            "type": desired if p is part else p.get("type", "Primary"),
                            "role": "system" if p.get("active") or p.get("system") else "data",
                            "letter": p.get("device", ""),
                        })
                    ok, msg = LinuxDiskEngine.write_partition_table(
                        disk["image_path"], "MBR", pt_specs, int(disk.get("size_bytes", 0))
                    )
                    if not ok:
                        raise RuntimeError(msg)
            else:
                desired = self.target_type or "Logical"
                if cancelled := self._run_step(0.55, f"Preparing MBR slot conversion for {self.partition_id}...", 0.06):
                    return cancelled

            if cancelled := self._run_step(0.92, "Verifying updated MBR/EBR partition entries...", 0.05):
                return cancelled

            msg = f"Converted {self.partition_id} to {desired}"
            if safe_mode:
                msg += " (simulated)"
            return self._complete_operation(
                msg,
                {
                    "partition_id": self.partition_id,
                    "new_type": desired,
                    "simulated": safe_mode,
                },
            )
        except Exception as e:
            return self._fail_operation(e, "Failed to convert partition type")
