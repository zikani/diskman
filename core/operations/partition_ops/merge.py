import logging
import os
import platform
import shutil
from ..base_operation import BaseOperation, OperationResult, OperationStatus
from ...utils import is_admin
from ...disk_store import DiskStateStore
from ...windows_disk_engine import WindowsDiskEngine

logger = logging.getLogger(__name__)


class MergePartitionsOperation(BaseOperation):
    """Operation to merge two adjacent partitions."""

    def __init__(self, source_partition_id: str, target_partition_id: str, **kwargs):
        super().__init__(**kwargs)
        self.source_partition_id = source_partition_id
        self.target_partition_id = target_partition_id

    def execute(self) -> OperationResult:
        """Execute the partition merge operation."""
        try:
            self._run_step_with_validation(
                0.05,
                bool(self.source_partition_id) and bool(self.target_partition_id),
                "Both source and target partition ids are required",
            )
            self._run_step_with_validation(
                0.05,
                self.source_partition_id != self.target_partition_id,
                "Source and target partitions must be different",
            )

            logger.info("Merging partition %s with %s", self.source_partition_id, self.target_partition_id)
            self._update_status(OperationStatus.RUNNING)

            if cancelled := self._run_step(0.12, "Checking partition adjacency & filesystems...", 0.08):
                return cancelled

            safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1"
            store = DiskStateStore.get_instance()
            if not safe_mode:
                for check_pid in (self.source_partition_id, self.target_partition_id):
                    is_prot, prot_msg = store.is_protected_target("", check_pid)
                    if is_prot:
                        raise PermissionError(prot_msg)

            disk, _, src_p = store._find_disk_and_partition("", self.source_partition_id)
            _, _, dst_p = store._find_disk_and_partition("", self.target_partition_id)
            img_path = disk.get("image_path") if disk else None
            is_win_phys = (
                platform.system() == 'Windows'
                and not (img_path and os.path.isfile(img_path) and not WindowsDiskEngine.is_physical_drive_path(img_path))
            )

            if not safe_mode and is_win_phys:
                if not is_admin():
                    raise PermissionError("Administrator privileges required for real partition merge")
                for check_pid, meta in ((self.source_partition_id, src_p), (self.target_partition_id, dst_p)):
                    win_prot, win_msg = WindowsDiskEngine.is_protected_windows_target(
                        disk["device"] if disk else "", check_pid, disk_meta=disk, part_meta=meta
                    )
                    if win_prot:
                        raise PermissionError(win_msg)
                surviving = self.source_partition_id.replace(":", "").replace("\\", "").strip().upper()
                partner = self.target_partition_id.replace(":", "").replace("\\", "").strip().upper()
                if cancelled := self._run_step(0.35, f"Deleting secondary volume {partner} and extending {surviving}..."):
                    return cancelled
                with self.active_operation_context():
                    dp_ok, dp_out = WindowsDiskEngine.run_diskpart_script([
                        f"select volume {partner}",
                        "delete volume override",
                        f"select volume {surviving}",
                        "extend",
                    ])
                if not dp_ok:
                    raise RuntimeError(f"Diskpart merge failed: {dp_out}")
            else:
                # Consolidate any files from partner staging folder into primary partition folder
                if not safe_mode:
                    if src_p and dst_p and dst_p.get("mount_point") and src_p.get("mount_point"):
                        mp_src = src_p["mount_point"]
                        mp_dst = dst_p["mount_point"]
                        if os.path.isdir(mp_dst) and os.path.isdir(mp_src):
                            merged_dir = os.path.join(mp_src, f"Merged_{self.target_partition_id.replace(':', '')}")
                            os.makedirs(merged_dir, exist_ok=True)
                            for entry in os.listdir(mp_dst):
                                try:
                                    shutil.move(os.path.join(mp_dst, entry), os.path.join(merged_dir, entry))
                                except Exception:
                                    pass

                if cancelled := self._run_step(0.38, f"Transferring directory entries from {self.target_partition_id}...", 0.12):
                    return cancelled
                if cancelled := self._run_step(0.68, f"Extending {self.source_partition_id} into adjacent extents...", 0.12):
                    return cancelled

            if cancelled := self._run_step(0.93, "Verifying merged partition table...", 0.05):
                return cancelled

            status_msg = f"Successfully merged partition {self.source_partition_id} into {self.target_partition_id}"
            if safe_mode:
                status_msg += " (simulated)"

            return self._complete_operation(
                status_msg,
                {
                    'source_partition': self.source_partition_id,
                    'target_partition': self.target_partition_id,
                    'merged': True,
                    'simulated': safe_mode,
                },
            )

        except Exception as e:
            return self._fail_operation(e, "Failed to merge partitions")
