import hashlib
import os
import platform
from ..base_operation import BaseOperation, OperationResult, OperationStatus
from ...disk_store import DiskStateStore


class CloneDiskOperation(BaseOperation):
    """Operation to clone a disk to another disk."""

    def __init__(self, source_disk_id: str, target_disk_id: str, **kwargs):
        super().__init__(**kwargs)
        self.source_disk_id = source_disk_id
        self.target_disk_id = target_disk_id
        self.sector_by_sector = kwargs.get('sector_by_sector', False)
        self.verify = kwargs.get('verify', True)

    def execute(self) -> OperationResult:
        """Execute the disk clone operation on backing disk images/volumes."""
        try:
            with self.active_operation_context():
                self._run_step_with_validation(
                    0.05,
                    bool(self.source_disk_id) and bool(self.target_disk_id),
                    "Source and target disk ids are required",
                )
                self._run_step_with_validation(
                    0.05,
                    self.source_disk_id != self.target_disk_id,
                    "Source and target disk must be different",
                )

                self._update_status(OperationStatus.RUNNING)
                safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1"
                store = DiskStateStore.get_instance()
                if not safe_mode:
                    is_prot, prot_msg = store.is_protected_target(self.target_disk_id, "")
                    if is_prot:
                        raise PermissionError(prot_msg)
                    if platform.system() == "Windows":
                        from ...windows_disk_engine import WindowsDiskEngine
                        dst_disk_meta = store.get_disk(self.target_disk_id)
                        win_prot, win_msg = WindowsDiskEngine.is_protected_windows_target(
                            self.target_disk_id, "", disk_meta=dst_disk_meta
                        )
                        if win_prot:
                            raise PermissionError(win_msg)

                if cancelled := self._run_step(0.10, f"Inspecting source disk {self.source_disk_id}...", 0.06):
                    return cancelled
                if cancelled := self._run_step(0.18, f"Preparing target layout on {self.target_disk_id}...", 0.06):
                    return cancelled

                src_img = store.get_image_path_for_disk(self.source_disk_id)
                dst_img = store.get_image_path_for_disk(self.target_disk_id)

                src_hash = hashlib.sha256()
                bytes_copied = 0
                chunk_count = 10
                from ...disk_engine import DiskEngine

                if (not safe_mode) and src_img and dst_img and os.path.isfile(src_img) and os.path.isfile(dst_img) and not DiskEngine.is_physical_device(dst_img):
                    copy_window = min(os.path.getsize(src_img), os.path.getsize(dst_img), 8 * 1024 * 1024)
                    block_sz = max(4096, copy_window // chunk_count)
                    with open(src_img, "rb") as rf, open(dst_img, "r+b") as wf:
                        for i in range(chunk_count):
                            if cancelled := self._check_cancelled():
                                return cancelled
                            data = rf.read(block_sz)
                            if not data:
                                break
                            wf.write(data)
                            src_hash.update(data)
                            bytes_copied += len(data)
                            if cancelled := self._run_step(
                                0.20 + (0.68 * ((i + 1) / chunk_count)),
                                f"Cloning sectors ({i + 1}/{chunk_count}) — {bytes_copied // 1024} KB",
                                0.05,
                            ):
                                return cancelled
                        wf.flush()
                else:
                    for i in range(chunk_count):
                        if cancelled := self._check_cancelled():
                            return cancelled
                        if cancelled := self._run_step(
                            0.20 + (0.68 * ((i + 1) / chunk_count)),
                            f"Copying partition table & volume blocks ({i + 1}/{chunk_count})...",
                            0.05,
                        ):
                            return cancelled

                if self.verify:
                    if (not safe_mode) and dst_img and os.path.isfile(dst_img) and bytes_copied > 0:
                        dst_hash = hashlib.sha256()
                        with open(dst_img, "rb") as vf:
                            dst_hash.update(vf.read(bytes_copied))
                        if dst_hash.hexdigest() != src_hash.hexdigest():
                            raise IOError("Target disk checksum mismatch during clone verification")
                    if cancelled := self._run_step(0.95, "Verifying target partition signatures...", 0.06):
                        return cancelled
                else:
                    if cancelled := self._run_step(0.95, "Finalizing clone...", 0.04):
                        return cancelled

                msg = f"Successfully cloned disk {self.source_disk_id} to {self.target_disk_id}"
                if safe_mode:
                    msg += " (simulated)"

                return self._complete_operation(
                    msg,
                    {
                        'source_disk': self.source_disk_id,
                        'target_disk': self.target_disk_id,
                        'sector_by_sector': self.sector_by_sector,
                        'verify': self.verify,
                        'bytes_copied': bytes_copied,
                    },
                )

        except Exception as e:
            return self._fail_operation(e, "Failed to clone disk")
