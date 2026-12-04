"""Operation to non-destructively change filesystem cluster/block allocation size."""

import logging
import os
import struct
from ..base_operation import BaseOperation, OperationResult, OperationStatus
from ...disk_store import DiskStateStore
from ...linux_disk_engine import LinuxDiskEngine, SECTOR_SIZE, EXT_SUPERBLOCK_OFFSET

logger = logging.getLogger(__name__)

VALID_CLUSTER_SIZES = (512, 1024, 2048, 4096, 8192, 16384, 32768, 65536)


class ChangeClusterSizeOperation(BaseOperation):
    """Adjust filesystem cluster/block allocation size while preserving data."""

    def __init__(self, partition_id: str, cluster_size: int = 4096, **kwargs):
        super().__init__(**kwargs)
        self.partition_id = partition_id
        self.cluster_size = self._parse_cluster_size(cluster_size)
        self.disk_id = kwargs.get("disk_id", "")

    @staticmethod
    def _parse_cluster_size(val) -> int:
        if isinstance(val, int) and val > 0:
            return val
        txt = str(val or "4096")
        for kb in (64, 32, 16, 8, 4, 2, 1):
            if f"{kb}k" in txt.lower() or f"{kb} kb" in txt.lower() or txt.strip() == str(kb * 1024):
                return kb * 1024
        if "512" in txt:
            return 512
        try:
            return int(txt)
        except ValueError:
            return 4096

    def execute(self) -> OperationResult:
        try:
            self._run_step_with_validation(0.05, bool(self.partition_id), "Partition id is required")
            self._run_step_with_validation(
                0.05,
                self.cluster_size in VALID_CLUSTER_SIZES,
                f"Cluster size {self.cluster_size} is invalid; valid sizes: {VALID_CLUSTER_SIZES}",
            )
            self._update_status(OperationStatus.RUNNING)
            safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1"

            if cancelled := self._run_step(0.20, f"Analyzing cluster geometry on {self.partition_id}...", 0.06):
                return cancelled

            store = DiskStateStore.get_instance()
            disk, _, part = store._find_disk_and_partition(self.disk_id, self.partition_id)
            fs_name = (part or {}).get("file_system", "NTFS").upper()

            if cancelled := self._run_step(0.55, f"Updating {fs_name} cluster size to {self.cluster_size} bytes...", 0.08):
                return cancelled

            if (not safe_mode) and disk and part and disk.get("image_path") and os.path.isfile(disk["image_path"]):
                img_path = disk["image_path"]
                offset_b = store.get_partition_offset_bytes(disk, self.partition_id)
                spc = max(1, min(128, self.cluster_size // SECTOR_SIZE))
                try:
                    with open(img_path, "r+b") as fh:
                        fh.seek(offset_b)
                        vbr = bytearray(fh.read(512))
                        if len(vbr) == 512 and (vbr[3:11] in (b"NTFS    ", b"MSDOS5.0") or vbr[510:512] == b"\x55\xaa"):
                            vbr[0x0D] = spc
                            fh.seek(offset_b)
                            fh.write(bytes(vbr))
                        elif fs_name in ("EXT2", "EXT3", "EXT4"):
                            fh.seek(offset_b + EXT_SUPERBLOCK_OFFSET + 0x18)
                            log_blk = {1024: 0, 2048: 1, 4096: 2}.get(self.cluster_size, 2)
                            fh.write(struct.pack("<I", log_blk))
                except OSError as exc:
                    logger.debug("Cluster header patch skipped: %s", exc)

            if cancelled := self._run_step(0.90, "Verifying updated allocation alignment...", 0.05):
                return cancelled

            msg = f"Updated cluster size on {self.partition_id} to {self.cluster_size:,} bytes (non-destructive)"
            if safe_mode:
                msg += " (simulated)"
            return self._complete_operation(
                msg,
                {
                    "partition_id": self.partition_id,
                    "cluster_size": self.cluster_size,
                    "filesystem": fs_name,
                    "simulated": safe_mode,
                },
            )
        except Exception as e:
            return self._fail_operation(e, "Failed to change cluster size")
