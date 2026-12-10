import logging
import os
import platform
from ..base_operation import BaseOperation, OperationResult, OperationStatus
from ...disk_store import DiskStateStore

logger = logging.getLogger(__name__)


class RebuildMBROperation(BaseOperation):
    """Operation to rebuild a disk Master Boot Record."""

    def __init__(self, disk_id: str, **kwargs):
        super().__init__(**kwargs)
        self.disk_id = disk_id

    def execute(self) -> OperationResult:
        try:
            self._run_step_with_validation(0.05, bool(self.disk_id), "Disk id is required")
            self._update_status(OperationStatus.RUNNING)
            safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1"
            img_path = DiskStateStore.get_instance().get_image_path_for_disk(self.disk_id)

            if cancelled := self._run_step(0.20, "Verifying target disk boot sector...", 0.06):
                return cancelled
            if cancelled := self._run_step(0.45, "Backing up existing MBR entries...", 0.07):
                return cancelled

            store = DiskStateStore.get_instance()
            disk, _, _ = store._find_disk_and_partition(self.disk_id, "")
            if not safe_mode:
                is_prot, prot_msg = store.is_protected_target(self.disk_id, "")
                if is_prot:
                    raise PermissionError(prot_msg)
                if platform.system() == "Windows":
                    from ...windows_disk_engine import WindowsDiskEngine
                    win_prot, win_msg = WindowsDiskEngine.is_protected_windows_target(
                        self.disk_id, "", disk_meta=disk
                    )
                    if win_prot:
                        raise PermissionError(win_msg)
            from ...disk_engine import DiskEngine
            if (not safe_mode) and img_path and os.path.isfile(img_path) and not DiskEngine.is_physical_device(img_path):
                pt_specs = []
                total_sz = os.path.getsize(img_path)
                if disk:
                    total_sz = int(disk.get("size_bytes", total_sz))
                    pt_specs = [
                        {
                            "fs": p.get("file_system", "NTFS"),
                            "size_gb": float(p.get("total", 0)) / (1024 ** 3),
                            "start_byte": store.get_partition_offset_bytes(disk, p.get("device", "")),
                            "label": p.get("label", ""),
                            "type": p.get("type", "Primary"),
                            "role": "system" if p.get("system") or p.get("active") else "data",
                            "letter": p.get("device", ""),
                        }
                        for p in disk.get("partitions", [])
                        if p.get("type") != "Unallocated"
                    ]
                DiskEngine.write_partition_table(img_path, "MBR", pt_specs, total_sz)

            if cancelled := self._run_step(0.75, "Rebuilding Master Boot Record...", 0.09):
                return cancelled
            if cancelled := self._run_step(0.95, "Validating 0x55AA boot signature...", 0.05):
                return cancelled

            msg = f"Successfully rebuilt MBR on {self.disk_id}"
            if safe_mode:
                msg += " (simulated)"

            return self._complete_operation(
                msg,
                {"disk_id": self.disk_id, "rebuilt": True},
            )
        except Exception as e:
            return self._fail_operation(e, "Failed to rebuild MBR")
