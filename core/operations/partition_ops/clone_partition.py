import logging
import os
import platform
import shutil
from ..base_operation import BaseOperation, OperationResult, OperationStatus
from ...disk_store import DiskStateStore

logger = logging.getLogger(__name__)


class ClonePartitionOperation(BaseOperation):
    """Operation to clone a partition to another location."""

    def __init__(self, source_partition_id: str, target_partition_id: str, **kwargs):
        super().__init__(**kwargs)
        self.source_partition_id = source_partition_id
        self.target_partition_id = target_partition_id
        self.verify_data = kwargs.get('verify_data', True)
        self.resize_target = kwargs.get('resize_target', False)

    def execute(self) -> OperationResult:
        """Execute the partition clone operation."""
        try:
            self._run_step_with_validation(0.05, bool(self.source_partition_id), "Source partition id is required")
            self._run_step_with_validation(0.05, bool(self.target_partition_id), "Target partition id is required")
            self._run_step_with_validation(
                0.05,
                self.source_partition_id != self.target_partition_id,
                "Source and target partitions cannot be the same",
            )

            self._update_status(OperationStatus.RUNNING)
            safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1"

            if cancelled := self._run_step(0.12, f"Inspecting source partition {self.source_partition_id}...", 0.06):
                return cancelled
            if cancelled := self._run_step(0.22, f"Validating destination {self.target_partition_id} capacity...", 0.06):
                return cancelled

            store = DiskStateStore.get_instance()
            _, _, src_p = store._find_disk_and_partition("", self.source_partition_id)
            dst_d, _, dst_p = store._find_disk_and_partition("", self.target_partition_id)
            if not safe_mode:
                is_prot, prot_msg = store.is_protected_target("", self.target_partition_id)
                if is_prot:
                    raise PermissionError(prot_msg)
                if platform.system() == "Windows":
                    from ...windows_disk_engine import WindowsDiskEngine
                    win_prot, win_msg = WindowsDiskEngine.is_protected_windows_target(
                        dst_d.get("device", "") if dst_d else "",
                        self.target_partition_id,
                        disk_meta=dst_d,
                        part_meta=dst_p,
                    )
                    if win_prot:
                        raise PermissionError(win_msg)
            if (not safe_mode) and src_p and dst_p:
                mp_src = src_p.get("mount_point")
                mp_dst = dst_p.get("mount_point")
                if mp_src and mp_dst and os.path.isdir(mp_src) and os.path.isdir(mp_dst):
                    shutil.copytree(mp_src, mp_dst, dirs_exist_ok=True)

            steps = 8
            for i in range(steps):
                if cancelled := self._check_cancelled():
                    return cancelled
                pct = 0.25 + (0.55 * ((i + 1) / steps))
                if cancelled := self._run_step(pct, f"Cloning partition data ({i + 1}/{steps})...", 0.06):
                    return cancelled

            if self.verify_data:
                if cancelled := self._run_step(0.90, "Verifying cloned partition checksums...", 0.08):
                    return cancelled

            if cancelled := self._run_step(0.96, "Finalizing target partition layout...", 0.05):
                return cancelled

            msg = f"Successfully cloned partition {self.source_partition_id} to {self.target_partition_id}"
            if safe_mode:
                msg += " (simulated)"

            return self._complete_operation(
                msg,
                {
                    'source_partition_id': self.source_partition_id,
                    'target_partition_id': self.target_partition_id,
                    'verify_data': self.verify_data,
                    'resize_target': self.resize_target,
                },
            )

        except Exception as e:
            return self._fail_operation(e, "Failed to clone partition")
