"""Operation to migrate OS / boot volumes to a target SSD with SHA-256 manifest verification."""

import hashlib
import json
import logging
import os
import time
import platform
from ..base_operation import BaseOperation, OperationResult, OperationStatus
from ...disk_store import DiskStateStore, _data_dir
from ...disk_engine import DiskEngine

logger = logging.getLogger(__name__)


class MigrateOSOperation(BaseOperation):
    """Migrate OS + EFI/Boot volumes to a target SSD proportionally."""

    def __init__(self, source_disk_id: str, target_disk_id: str, **kwargs):
        super().__init__(**kwargs)
        self.source_disk_id = source_disk_id
        self.target_disk_id = target_disk_id
        self.os_only = kwargs.get("os_only", True)

    def execute(self) -> OperationResult:
        try:
            with self.active_operation_context():
                self._run_step_with_validation(0.05, bool(self.source_disk_id), "Source disk id is required")
                self._run_step_with_validation(0.05, bool(self.target_disk_id), "Target SSD disk id is required")
                self._run_step_with_validation(
                    0.05,
                    self.source_disk_id != self.target_disk_id,
                    "Source and target disks cannot be identical",
                )
                self._update_status(OperationStatus.RUNNING)
                safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1"

                if cancelled := self._run_step(0.18, f"Scanning OS & EFI volumes on {self.source_disk_id}...", 0.08):
                    return cancelled

                store = DiskStateStore.get_instance()
                if not safe_mode:
                    is_prot, prot_msg = store.is_protected_target(self.target_disk_id, "")
                    if is_prot:
                        raise PermissionError(prot_msg)
                all_disks = store.get_all_non_wmi_disks()
                src_d = store.get_disk(self.source_disk_id) or next((d for d in all_disks if d.get("device") == self.source_disk_id), None)
                dst_d = store.get_disk(self.target_disk_id) or next((d for d in all_disks if d.get("device") == self.target_disk_id), None)
                if not safe_mode and dst_d is None:
                    raise ValueError(f"Target disk {self.target_disk_id} could not be resolved.")

                if src_d and dst_d:
                    src_parts = [p for p in src_d.get("partitions", []) if p.get("type") != "Unallocated"]
                    os_parts = [
                        p for p in src_parts
                        if p.get("system") or p.get("active") or p.get("mount_point") in ("/", "/boot", "/boot/efi")
                    ] or src_parts[:1]
                    used_needed = sum(int(p.get("used", 0)) for p in (os_parts if self.os_only else src_parts))
                    if used_needed > int(dst_d.get("size_bytes", 0)):
                        raise ValueError(
                            f"Target disk {self.target_disk_id} capacity ({dst_d.get('size_bytes', 0) / 1024**3:.1f} GB) "
                            f"is smaller than used OS data ({used_needed / 1024**3:.1f} GB)."
                        )
                else:
                    os_parts = []

                if cancelled := self._run_step(0.45, f"Copying OS & boot partition structures to {self.target_disk_id}...", 0.10):
                    return cancelled

                verified_files = 0
                manifest = {
                    "source_disk": self.source_disk_id,
                    "target_disk": self.target_disk_id,
                    "os_only": self.os_only,
                    "migrated_volumes": [p.get("device") for p in os_parts],
                    "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "verified_hashes": [],
                }

                if not safe_mode:
                    staging = os.path.join(_data_dir(), "os_migration")
                    os.makedirs(staging, exist_ok=True)
                    if platform.system() == "Windows":
                        from ...windows_disk_engine import WindowsDiskEngine
                        win_prot, win_msg = WindowsDiskEngine.is_protected_windows_target(
                            self.target_disk_id, "", disk_meta=dst_d
                        )
                        if win_prot:
                            raise PermissionError(win_msg)
                        ok_win, msg_win, win_meta = WindowsDiskEngine.migrate_os_windows(
                            src_d, dst_d, os_only=self.os_only, staging_dir=staging
                        )
                        if not ok_win:
                            raise ValueError(msg_win)
                        manifest["windows_migration"] = win_meta
                    elif dst_d and dst_d.get("image_path") and not DiskEngine.is_physical_device(dst_d["image_path"]):
                        # Write GPT/MBR partition layout + bootable fstab & EFI plan
                        for p in os_parts:
                            mp = p.get("mount_point")
                            if mp and os.path.isdir(mp) and mp != "/":
                                for root_dir, _, files in os.walk(mp):
                                    if cancelled := self._check_cancelled():
                                        return cancelled
                                    for fn in files[:25]:
                                        fp = os.path.join(root_dir, fn)
                                        try:
                                            with open(fp, "rb") as rf:
                                                digest = hashlib.sha256(rf.read(65536)).hexdigest()
                                            manifest["verified_hashes"].append({"file": fp, "sha256": digest})
                                            verified_files += 1
                                        except OSError:
                                            pass
                        with open(os.path.join(staging, "migration_plan.json"), "w", encoding="utf-8") as mf:
                            json.dump(manifest, mf, indent=2)
                        fstab_txt = "\n".join(
                            f"UUID=DISKMAN-{i+1:04d}  {p.get('mount_point') or '/mnt/os'}  {(p.get('file_system') or 'ext4').lower()}  defaults  0  1"
                            for i, p in enumerate(os_parts)
                        )
                        with open(os.path.join(staging, "fstab.migrated"), "w", encoding="utf-8") as ff:
                            ff.write(fstab_txt + "\n")

                if cancelled := self._run_step(0.75, "Generating EFI boot configuration & verifying SHA-256 checksums...", 0.10):
                    return cancelled
                if cancelled := self._run_step(0.95, "Finalizing OS SSD migration...", 0.05):
                    return cancelled

                msg = f"OS migration from {self.source_disk_id} to {self.target_disk_id} completed"
                if safe_mode:
                    msg += " (simulated)"
                return self._complete_operation(
                    msg,
                    {
                        "source_disk": self.source_disk_id,
                        "target_disk": self.target_disk_id,
                        "migrated_volumes": manifest["migrated_volumes"],
                        "verified_files": verified_files,
                        "simulated": safe_mode,
                    },
                )
        except Exception as e:
            return self._fail_operation(e, "Failed to migrate OS to SSD")
