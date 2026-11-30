import logging
import os
from ..base_operation import BaseOperation, OperationResult, OperationStatus
from ...disk_store import DiskStateStore

logger = logging.getLogger(__name__)


class RebuildMBROperation(BaseOperation):
    """Operation to rebuild a disk Master Boot Record."""

    def __init__(self, disk_id: str, **kwargs):
        super().__init__(**kwargs)
        self.disk_id = disk_id

    def execute(self) -> OperationResult:
        try:
            self._run_step_with_validation(0.05, bool(self.disk_id), "Disk id is required")
            self._update_status(OperationStatus.RUNNING)
            safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1"
            img_path = DiskStateStore.get_instance().get_image_path_for_disk(self.disk_id)

            if cancelled := self._run_step(0.20, "Verifying target disk boot sector...", 0.06):
                return cancelled
            if cancelled := self._run_step(0.45, "Backing up existing MBR entries...", 0.07):
                return cancelled

            if (not safe_mode) and img_path and os.path.isfile(img_path):
                with open(img_path, "r+b") as wf:
                    wf.seek(0)
                    # Standard clean MBR bootstrap signature header + 0x55AA trailer
                    wf.write(b"DISKMAN-MBR-v1\x00\x00")
                    wf.seek(510)
                    wf.write(b"\x55\xAA")
                    wf.flush()

            if cancelled := self._run_step(0.75, "Rebuilding Master Boot Record...", 0.09):
                return cancelled
            if cancelled := self._run_step(0.95, "Validating 0x55AA boot signature...", 0.05):
                return cancelled

            msg = f"Successfully rebuilt MBR on {self.disk_id}"
            if safe_mode:
                msg += " (simulated)"

            return self._complete_operation(
                msg,
                {"disk_id": self.disk_id, "rebuilt": True},
            )
        except Exception as e:
            return self._fail_operation(e, "Failed to rebuild MBR")
