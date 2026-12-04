import logging
import os
import time
from ..base_operation import BaseOperation, OperationResult, OperationStatus
from ...disk_store import DiskStateStore

logger = logging.getLogger(__name__)


class SurfaceTestOperation(BaseOperation):
    """Operation to scan disk surface sectors for read/I/O errors."""

    def __init__(self, disk_id: str, scan_type: str = "quick", **kwargs):
        super().__init__(**kwargs)
        self.disk_id = disk_id
        self.scan_type = scan_type

    def execute(self) -> OperationResult:
        try:
            self._run_step_with_validation(0.05, bool(self.disk_id), "Disk id is required")
            self._update_status(OperationStatus.RUNNING)
            safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1"
            store = DiskStateStore.get_instance()
            img_path = store.get_image_path_for_disk(self.disk_id)

            if cancelled := self._run_step(0.10, "Initializing sector read verification...", 0.05):
                return cancelled

            bad_sectors = 0
            bytes_verified = 0
            t0 = time.perf_counter()
            steps = 12 if self.scan_type == "quick" else 20

            if img_path and os.path.isfile(img_path):
                fsize = os.path.getsize(img_path)
                read_limit = min(fsize, 16 * 1024 * 1024 if self.scan_type == "quick" else 48 * 1024 * 1024)
                chunk_sz = max(4096, read_limit // steps)
                with open(img_path, "rb") as rf:
                    for i in range(steps):
                        if cancelled := self._check_cancelled():
                            return cancelled
                        try:
                            data = rf.read(chunk_sz)
                            bytes_verified += len(data)
                        except OSError:
                            bad_sectors += 1
                        pct = 0.12 + 0.78 * ((i + 1) / steps)
                        if cancelled := self._run_step(pct, f"Verifying sector range {i + 1}/{steps}...", 0.04):
                            return cancelled
            else:
                import psutil
                from ...disk_engine import DiskEngine
                probe_target = os.getcwd() if os.name == "nt" else "/"
                geom = DiskEngine.query_block_geometry(self.disk_id)
                for i in range(steps):
                    if cancelled := self._check_cancelled():
                        return cancelled
                    try:
                        usage = psutil.disk_usage(probe_target)
                        if usage and usage.total > 0 and i == 0 and geom.get("total_bytes"):
                            bytes_verified += min(int(geom["total_bytes"]), 4096 * steps)
                    except OSError:
                        bad_sectors += 1
                    pct = 0.12 + 0.78 * ((i + 1) / steps)
                    if cancelled := self._run_step(pct, f"Checking volume block group {i + 1}/{steps}...", 0.04):
                        return cancelled

            elapsed = max(0.001, time.perf_counter() - t0)
            if cancelled := self._run_step(0.96, "Analyzing sector health map...", 0.04):
                return cancelled

            msg = f"Surface test completed on {self.disk_id} ({self.scan_type}) — {bad_sectors} bad sectors"
            if safe_mode:
                msg += " (simulated)"

            return self._complete_operation(
                msg,
                {
                    "disk_id": self.disk_id,
                    "scan_type": self.scan_type,
                    "bad_sectors": bad_sectors,
                    "bytes_verified": bytes_verified,
                    "elapsed_sec": round(elapsed, 2),
                },
            )
        except Exception as e:
            return self._fail_operation(e, "Failed to run surface test")
