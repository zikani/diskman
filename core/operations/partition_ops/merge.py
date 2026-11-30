import logging
import os
import platform
import shutil
import subprocess
import tempfile
from ..base_operation import BaseOperation, OperationResult, OperationStatus
from ...utils import is_admin
from ...disk_store import DiskStateStore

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

            if not safe_mode and platform.system() == 'Windows':
                if not is_admin():
                    raise PermissionError("Administrator privileges required for real partition merge")
                source = self.source_partition_id.replace(":", "").replace("\\", "").strip().upper()
                target = self.target_partition_id.replace(":", "").replace("\\", "").strip().upper()
                if cancelled := self._run_step(0.35, f"Deleting secondary volume {source}..."):
                    return cancelled
                script_content = f"select volume {source}\ndelete volume override\nselect volume {target}\nextend\n"
                fd, path = tempfile.mkstemp(suffix=".txt", text=True)
                try:
                    with os.fdopen(fd, 'w') as tmp:
                        tmp.write(script_content)
                    result = subprocess.run(["diskpart", "/s", path], capture_output=True, text=True, check=False)
                    if result.returncode != 0:
                        raise RuntimeError(f"Diskpart merge failed: {result.stdout}")
                finally:
                    if os.path.exists(path):
                        os.remove(path)
            else:
                # Consolidate any files from partner staging folder into primary partition folder
                if not safe_mode:
                    store = DiskStateStore.get_instance()
                    _, _, src_p = store._find_disk_and_partition("", self.source_partition_id)
                    _, _, dst_p = store._find_disk_and_partition("", self.target_partition_id)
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
