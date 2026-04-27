import logging

from ..base_operation import BaseOperation, OperationResult, OperationStatus

logger = logging.getLogger(__name__)


class SurfaceTestOperation(BaseOperation):
    """Operation to scan disk surface for bad sectors (validated simulation)."""

    def __init__(self, disk_id: str, scan_type: str = "quick", **kwargs):
        super().__init__(**kwargs)
        self.disk_id = disk_id
        self.scan_type = scan_type

    def execute(self) -> OperationResult:
        try:
            self._run_step_with_validation(0.05, bool(self.disk_id), "Disk id is required")
            self._update_status(OperationStatus.RUNNING)

            if cancelled := self._run_step(0.15, "Preparing surface scan...", 0.05):
                return cancelled
            if cancelled := self._run_step(0.75, f"Running {self.scan_type} scan...", 0.2):
                return cancelled
            if cancelled := self._run_step(0.95, "Analyzing sector map...", 0.05):
                return cancelled

            return self._complete_operation(
                f"Surface test completed on {self.disk_id} ({self.scan_type}) (simulated)",
                {"disk_id": self.disk_id, "scan_type": self.scan_type, "bad_sectors": 0},
            )
        except Exception as e:
            return self._fail_operation(e, "Failed to run surface test")
