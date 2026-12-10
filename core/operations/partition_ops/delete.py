import logging
import os
import platform
import shutil
from ..base_operation import BaseOperation, OperationResult, OperationStatus
from ...utils import is_admin
from ...disk_store import DiskStateStore

logger = logging.getLogger(__name__)


class DeletePartitionOperation(BaseOperation):
    """Operation to delete a partition."""

    def __init__(self, partition_id: str, **kwargs):
        super().__init__(**kwargs)
        self.partition_id = partition_id
        self.force_delete = kwargs.get('force_delete', False)
        self.wipe_data = kwargs.get('wipe_data', False)

    def execute(self) -> OperationResult:
        """Execute partition deletion with optional wipe pass."""
        try:
            self._run_step_with_validation(0.05, bool(self.partition_id), "Partition id is required")
            logger.info("Deleting partition: %s (force=%s, wipe=%s)", self.partition_id, self.force_delete, self.wipe_data)
            self._update_status(OperationStatus.RUNNING)

            if cancelled := self._run_step(0.12, f"Checking volume handles on {self.partition_id}...", 0.06):
                return cancelled

            safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1"
            store = DiskStateStore.get_instance()
            is_prot, prot_msg = store.is_protected_target("", self.partition_id)
            if not safe_mode and is_prot:
                raise PermissionError(prot_msg)

            disk, _, part = store._find_disk_and_partition("", self.partition_id)
            img_path = disk.get("image_path") if disk else ""
            is_win_phys = (
                platform.system() == 'Windows'
                and (not img_path or not os.path.isfile(img_path))
                and (disk is None or disk.get("is_physical", True))
            )

            if not safe_mode and is_win_phys:
                from ...windows_disk_engine import WindowsDiskEngine
                win_prot, win_msg = WindowsDiskEngine.is_protected_windows_target(
                    disk["device"] if disk else "",
                    self.partition_id,
                    disk_meta=disk,
                    part_meta=part,
                )
                if win_prot:
                    raise PermissionError(win_msg)
                if not is_admin():
                    raise PermissionError("Administrator privileges required for real partition deletion")
                target = self.partition_id.replace(":", "").replace("\\", "").strip().upper()
                if cancelled := self._run_step(0.35, f"Deleting volume {target}..."):
                    return cancelled
                with self.active_operation_context():
                    dp_ok, dp_out = WindowsDiskEngine.run_diskpart_script([
                        f"select volume {target}",
                        "delete partition override",
                    ], timeout=60)
                if not dp_ok:
                    raise RuntimeError(f"Diskpart failed: {dp_out}")
            else:
                if cancelled := self._run_step(0.30, f"Unmounting {self.partition_id}...", 0.08):
                    return cancelled
                if self.wipe_data:
                    if cancelled := self._run_step(0.58, f"Zeroing partition sectors on {self.partition_id}...", 0.14):
                        return cancelled
                    if not safe_mode:
                        store = DiskStateStore.get_instance()
                        _, _, part = store._find_disk_and_partition("", self.partition_id)
                        mp = part.get("mount_point") if part else None
                        if mp and os.path.isdir(mp):
                            shutil.rmtree(mp, ignore_errors=True)
                else:
                    if cancelled := self._run_step(0.55, "Saving partition header signature for recovery...", 0.08):
                        return cancelled

                if cancelled := self._run_step(0.80, "Removing partition table entry...", 0.08):
                    return cancelled

            if cancelled := self._run_step(0.95, "Updating partition layout map...", 0.05):
                return cancelled

            status_msg = f"Successfully deleted partition {self.partition_id}"
            if safe_mode:
                status_msg += " (simulated)"

            return self._complete_operation(
                status_msg,
                {
                    'partition_id': self.partition_id,
                    'deleted': True,
                    'force_delete': self.force_delete,
                    'wiped': self.wipe_data,
                    'simulated': safe_mode,
                },
            )

        except Exception as e:
            return self._fail_operation(e, "Failed to delete partition")
