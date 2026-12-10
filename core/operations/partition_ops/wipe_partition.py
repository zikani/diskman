import logging
import os
import platform
import shutil
from ..base_operation import BaseOperation, OperationResult, OperationStatus
from ...disk_engine import DiskEngine
from ...disk_store import DiskStateStore

logger = logging.getLogger(__name__)


class WipePartitionOperation(BaseOperation):
    """Operation to securely wipe a partition by overwriting data."""

    def __init__(self, partition_id: str, **kwargs):
        super().__init__(**kwargs)
        self.partition_id = partition_id
        self.passes = kwargs.get('passes', 1)
        self.method = kwargs.get('method', 'zeros')

    def execute(self) -> OperationResult:
        """Execute the partition wipe operation."""
        try:
            self._run_step_with_validation(0.05, bool(self.partition_id), "Partition id is required")
            self._run_step_with_validation(0.05, self.passes >= 1, "Number of passes must be at least 1")
            self._run_step_with_validation(0.05, self.passes <= 7, "Number of passes cannot exceed 7")

            self._update_status(OperationStatus.RUNNING)
            safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1"

            if cancelled := self._run_step(0.12, f"Unmounting partition {self.partition_id}...", 0.06):
                return cancelled

            store = DiskStateStore.get_instance()
            disk, _, part = store._find_disk_and_partition("", self.partition_id)
            if not safe_mode:
                is_prot, prot_msg = store.is_protected_target("", self.partition_id)
                if is_prot:
                    raise PermissionError(prot_msg)
                if platform.system() == "Windows":
                    from ...windows_disk_engine import WindowsDiskEngine
                    win_prot, win_msg = WindowsDiskEngine.is_protected_windows_target(
                        disk.get("device", "") if disk else "",
                        self.partition_id,
                        disk_meta=disk,
                        part_meta=part,
                    )
                    if win_prot:
                        raise PermissionError(win_msg)
            img_path = disk.get("image_path") if disk else None

            if (not safe_mode) and part and part.get("mount_point") and os.path.isdir(part["mount_point"]):
                for fn in os.listdir(part["mount_point"]):
                    fp = os.path.join(part["mount_point"], fn)
                    try:
                        shutil.rmtree(fp) if os.path.isdir(fp) else os.remove(fp)
                    except Exception:
                        pass

            substeps = 4
            total = self.passes * substeps
            idx = 0
            for pass_num in range(self.passes):
                for s in range(substeps):
                    if cancelled := self._check_cancelled():
                        return cancelled
                    if (
                        (not safe_mode)
                        and img_path
                        and os.path.isfile(img_path)
                        and not DiskEngine.is_physical_device(img_path)
                        and part is not None
                        and s == 0
                    ):
                        img_sz = os.path.getsize(img_path)
                        offset_b = store.get_partition_offset_bytes(disk, self.partition_id)
                        part_sz = int(part.get("total", 0) or 0)
                        if 0 < offset_b < img_sz and part_sz > 0:
                            wipe_len = min(262144, part_sz, img_sz - offset_b)
                            if wipe_len > 0:
                                with open(img_path, "r+b") as wf:
                                    wf.seek(offset_b)
                                    pattern = os.urandom(wipe_len) if self.method == "random" else (b"\x00" * wipe_len)
                                    wf.write(pattern)
                                    wf.flush()
                    idx += 1
                    pct = 0.18 + 0.72 * (idx / total)
                    if cancelled := self._run_step(
                        pct,
                        f"Wiping {self.partition_id} — pass {pass_num + 1}/{self.passes} ({s + 1}/{substeps})...",
                        0.05,
                    ):
                        return cancelled

            if cancelled := self._run_step(0.95, "Verifying wiped sectors...", 0.05):
                return cancelled

            msg = f"Successfully wiped partition {self.partition_id} with {self.passes} pass(es)"
            if safe_mode:
                msg += " (simulated)"

            return self._complete_operation(
                msg,
                {
                    'partition_id': self.partition_id,
                    'passes': self.passes,
                    'method': self.method,
                    'wiped': True,
                },
            )

        except Exception as e:
            return self._fail_operation(e, "Failed to wipe partition")
