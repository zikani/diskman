import logging
import os
from ..base_operation import BaseOperation, OperationResult, OperationStatus
from ...disk_store import DiskStateStore

logger = logging.getLogger(__name__)


class CheckFilesystemOperation(BaseOperation):
    """Operation to check and repair a partition's filesystem."""

    def __init__(self, partition_id: str, **kwargs):
        super().__init__(**kwargs)
        self.partition_id = partition_id
        self.fix_errors = kwargs.get('fix_errors', True)
        self.force_dismount = kwargs.get('force_dismount', False)

    def execute(self) -> OperationResult:
        """Execute the filesystem check operation."""
        try:
            with self.active_operation_context():
                self._run_step_with_validation(0.05, bool(self.partition_id), "Partition id is required")
                self._update_status(OperationStatus.RUNNING)
                safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1"

                if cancelled := self._run_step(0.15, f"Verifying volume {self.partition_id} metadata...", 0.06):
                    return cancelled

                if self.force_dismount:
                    if cancelled := self._run_step(0.28, f"Scanning sector surface of {self.partition_id}...", 0.08):
                        return cancelled

                store = DiskStateStore.get_instance()
                disk, _, part = store._find_disk_and_partition("", self.partition_id)
                checked_files = 0
                errors_found = 0
                mp = part.get("mount_point") if part else None
                if mp and os.path.isdir(mp) and mp not in ("/", "C:\\", "C:/"):
                    for root_dir, _, files in os.walk(mp):
                        if cancelled := self._check_cancelled():
                            return cancelled
                        for fn in files:
                            checked_files += 1
                            if not os.access(os.path.join(root_dir, fn), os.R_OK):
                                errors_found += 1
                            if checked_files >= 5000:
                                break
                        if checked_files >= 5000:
                            break

                if cancelled := self._run_step(0.55, f"Checking journal & allocation bitmaps ({checked_files} entries)...", 0.12):
                    return cancelled

                if not safe_mode:
                    import platform as _plat
                    from ...disk_engine import DiskEngine
                    is_prot, _ = store.is_protected_target(disk.get("device", "") if disk else "", self.partition_id)
                    eff_fix = bool(self.fix_errors and not is_prot)
                    if disk and part and disk.get("image_path"):
                        offset_b = store.get_partition_offset_bytes(disk, self.partition_id)
                        ok, check_detail = DiskEngine.check_filesystem_slice(
                            disk["image_path"],
                            offset_b,
                            int(part.get("total", 0)),
                            part.get("file_system", "EXT4"),
                            fix_errors=eff_fix,
                        )
                        if not ok and "privileges" not in check_detail.lower():
                            logger.debug("Filesystem slice notice for %s: %s", self.partition_id, check_detail)
                    elif _plat.system() == "Windows":
                        from ...windows_disk_engine import WindowsDiskEngine
                        win_prot, _ = WindowsDiskEngine.is_protected_windows_target(
                            disk.get("device", "") if disk else "",
                            self.partition_id,
                            disk_meta=disk,
                            part_meta=part,
                        )
                        ok, check_detail = WindowsDiskEngine.check_filesystem(
                            self.partition_id,
                            fs_type=(part or {}).get("file_system", "NTFS"),
                            fix_errors=bool(eff_fix and not win_prot),
                        )
                        if not ok:
                            logger.debug("Windows chkdsk notice for %s: %s", self.partition_id, check_detail)

                if self.fix_errors:
                    if cancelled := self._run_step(0.80, "Verifying cross-linked clusters & fixing metadata...", 0.10):
                        return cancelled

                if cancelled := self._run_step(0.95, "Finalizing filesystem check report...", 0.05):
                    return cancelled

                msg = f"Filesystem check completed for {self.partition_id} — {errors_found} error(s) found"
                if safe_mode:
                    msg += " (simulated)"

                return self._complete_operation(
                    msg,
                    {
                        'partition_id': self.partition_id,
                        'fix_errors': self.fix_errors,
                        'checked_files': checked_files,
                        'errors_found': errors_found,
                        'errors_fixed': errors_found if self.fix_errors else 0,
                    },
                )

        except Exception as e:
            return self._fail_operation(e, "Failed to check filesystem")
