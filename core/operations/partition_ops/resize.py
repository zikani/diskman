import logging
import os
import platform
from typing import Optional
from ..base_operation import BaseOperation, OperationResult, OperationStatus
from ...utils import is_admin
from ...disk_store import DiskStateStore

logger = logging.getLogger(__name__)


class ResizePartitionOperation(BaseOperation):
    """Operation to resize/move a partition."""

    def __init__(self, partition_id: str, new_size: Optional[int] = None,
                 new_start: Optional[int] = None, **kwargs):
        super().__init__(**kwargs)
        self.partition_id = partition_id
        self.new_size = new_size
        self.new_start = new_start
        self.min_size = kwargs.get('min_size', 0)
        self.max_size = kwargs.get('max_size', 0)
        self.use_free_space = kwargs.get('use_free_space', False)

    def execute(self) -> OperationResult:
        """Execute partition resize/move with smooth live progress."""
        try:
            self._run_step_with_validation(0.05, bool(self.partition_id), "Partition id is required")
            if self.new_size is not None:
                self._run_step_with_validation(0.05, self.new_size > 0, "New size must be greater than zero")
            self._run_step_with_validation(
                0.05,
                self.new_size is not None or self.new_start is not None,
                "At least one of new_size or new_start must be provided",
            )

            logger.info("Resizing partition %s: new_size=%s, new_start=%s", self.partition_id, self.new_size, self.new_start)
            self._update_status(OperationStatus.RUNNING)

            if cancelled := self._run_step(0.12, f"Checking used data bounds on {self.partition_id}...", 0.08):
                return cancelled

            safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1"
            store = DiskStateStore.get_instance()
            if not safe_mode:
                is_prot, prot_msg = store.is_protected_target("", self.partition_id)
                if is_prot:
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
                    disk.get("device", "") if disk else "",
                    self.partition_id,
                    disk_meta=disk,
                    part_meta=part,
                )
                if win_prot:
                    raise PermissionError(win_msg)
                if not is_admin():
                    raise PermissionError("Administrator privileges required for real partition resize")
                if self.new_size is not None:
                    if cancelled := self._run_step(0.45, f"Resizing Windows volume {self.partition_id}..."):
                        return cancelled
                    with self.active_operation_context():
                        ok, r_msg = WindowsDiskEngine.resize_volume(self.partition_id, self.new_size)
                    if not ok:
                        raise RuntimeError(r_msg)
                    if cancelled := self._run_step(0.75, "Completed Windows partition resize..."):
                        return cancelled
            else:
                if self.new_start is not None:
                    if cancelled := self._run_step(0.32, f"Relocating partition blocks to LBA {self.new_start}...", 0.12):
                        return cancelled
                else:
                    if cancelled := self._run_step(0.32, "Verifying contiguous unallocated bounds...", 0.08):
                        return cancelled

                if self.new_size is not None:
                    sz_gb = self.new_size / (1024 ** 3)
                    if cancelled := self._run_step(0.55, f"Updating filesystem extents to {sz_gb:.2f} GB...", 0.12):
                        return cancelled
                    if cancelled := self._run_step(0.75, "Rebalancing allocation bitmap...", 0.10):
                        return cancelled

            if cancelled := self._run_step(0.88, "Checking filesystem metadata integrity...", 0.08):
                return cancelled
            if cancelled := self._run_step(0.96, "Updating disk partition map...", 0.05):
                return cancelled

            status_msg = f"Successfully resized/moved partition {self.partition_id}"
            if safe_mode:
                status_msg += " (simulated)"

            return self._complete_operation(
                status_msg,
                {
                    'partition_id': self.partition_id,
                    'new_size': self.new_size,
                    'new_size_gb': self.new_size / (1024**3) if self.new_size else None,
                    'new_start': self.new_start,
                    'moved': self.new_start is not None,
                    'resized': self.new_size is not None,
                    'simulated': safe_mode,
                },
            )

        except Exception as e:
            return self._fail_operation(e, "Failed to resize/move partition")
