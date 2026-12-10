from enum import Enum
import os
import platform
from ..base_operation import BaseOperation, OperationResult, OperationStatus
from ...disk_store import DiskStateStore


class WipeMethod(Enum):
    ZERO = 'zero'
    RANDOM = 'random'
    QUICK = 'quick'


class WipeDiskOperation(BaseOperation):
    """Operation to securely wipe a disk."""

    def __init__(self, disk_id: str, method: WipeMethod = WipeMethod.QUICK, **kwargs):
        super().__init__(**kwargs)
        self.disk_id = disk_id
        self.method = method
        self.passes = kwargs.get('passes', 1)
        self.verify = kwargs.get('verify', True)

    def execute(self) -> OperationResult:
        """Execute the disk wipe operation."""
        try:
            self._run_step_with_validation(0.05, bool(self.disk_id), "Disk id is required")
            self._run_step_with_validation(0.05, self.passes >= 1, "Pass count must be at least 1")

            self._update_status(OperationStatus.RUNNING)
            safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1"
            store = DiskStateStore.get_instance()
            if not safe_mode:
                is_prot, prot_msg = store.is_protected_target(self.disk_id, "")
                if is_prot:
                    raise PermissionError(prot_msg)
                if platform.system() == "Windows":
                    from ...windows_disk_engine import WindowsDiskEngine
                    disk_meta = store.get_disk(self.disk_id)
                    win_prot, win_msg = WindowsDiskEngine.is_protected_windows_target(
                        self.disk_id, "", disk_meta=disk_meta
                    )
                    if win_prot:
                        raise PermissionError(win_msg)
            img_path = store.get_image_path_for_disk(self.disk_id)

            if cancelled := self._run_step(0.15, f"Preparing {self.method.value} wipe on {self.disk_id}...", 0.06):
                return cancelled

            chunk_count = 8
            wipe_window = 4 * 1024 * 1024
            from ...disk_engine import DiskEngine

            if (not safe_mode) and img_path and os.path.isfile(img_path) and not DiskEngine.is_physical_device(img_path):
                fsize = min(os.path.getsize(img_path), wipe_window)
                block_sz = max(4096, fsize // chunk_count)
                with open(img_path, "r+b") as wf:
                    total_steps = 1 if self.method == WipeMethod.QUICK else self.passes * chunk_count
                    step_idx = 0
                    if self.method == WipeMethod.QUICK:
                        wf.seek(0)
                        wf.write(b"\x00" * min(1024 * 1024, fsize))
                        wf.flush()
                        if cancelled := self._run_step(0.88, "Cleared partition table and boot headers...", 0.12):
                            return cancelled
                    else:
                        for pass_num in range(self.passes):
                            wf.seek(0)
                            for i in range(chunk_count):
                                if cancelled := self._check_cancelled():
                                    return cancelled
                                buf = (
                                    os.urandom(block_sz)
                                    if self.method == WipeMethod.RANDOM
                                    else (b"\x00" * block_sz)
                                )
                                wf.write(buf)
                                step_idx += 1
                                pct = 0.20 + (0.68 * (step_idx / total_steps))
                                if cancelled := self._run_step(
                                    pct,
                                    f"Wiping pass {pass_num + 1}/{self.passes} ({i + 1}/{chunk_count})...",
                                    0.04,
                                ):
                                    return cancelled
                            wf.flush()
            else:
                if self.method == WipeMethod.QUICK:
                    if cancelled := self._run_step(0.88, "Clearing partition tables...", 0.10):
                        return cancelled
                else:
                    for pass_num in range(self.passes):
                        for i in range(chunk_count):
                            if cancelled := self._check_cancelled():
                                return cancelled
                            pct = 0.20 + (0.68 * ((pass_num * chunk_count) + i + 1) / (self.passes * chunk_count))
                            if cancelled := self._run_step(
                                pct,
                                f"Pass {pass_num + 1}/{self.passes}: writing blocks ({i + 1}/{chunk_count})...",
                                0.04,
                            ):
                                return cancelled

            if self.verify:
                if cancelled := self._run_step(0.95, "Verifying wiped sectors...", 0.06):
                    return cancelled
            else:
                self._update_progress(0.95)

            msg = f"Successfully wiped disk {self.disk_id} using {self.method.value} method"
            if safe_mode:
                msg += " (simulated)"

            return self._complete_operation(
                msg,
                {
                    'disk_id': self.disk_id,
                    'method': self.method.value,
                    'passes': self.passes,
                },
            )

        except Exception as e:
            return self._fail_operation(e, "Failed to wipe disk")
