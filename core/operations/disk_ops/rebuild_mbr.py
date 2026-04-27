import logging

from ..base_operation import BaseOperation, OperationResult, OperationStatus

logger = logging.getLogger(__name__)


class RebuildMBROperation(BaseOperation):
    """Operation to rebuild a disk MBR (validated simulation)."""

    def __init__(self, disk_id: str, **kwargs):
        super().__init__(**kwargs)
        self.disk_id = disk_id

    def execute(self) -> OperationResult:
        try:
            self._run_step_with_validation(0.05, bool(self.disk_id), "Disk id is required")
            self._update_status(OperationStatus.RUNNING)

            if cancelled := self._run_step(0.2, "Verifying target disk...", 0.05):
                return cancelled
            if cancelled := self._run_step(0.45, "Backing up current MBR...", 0.08):
                return cancelled
            if cancelled := self._run_step(0.75, "Rebuilding MBR...", 0.1):
                return cancelled
            if cancelled := self._run_step(0.95, "Validating boot signature...", 0.05):
                return cancelled

            return self._complete_operation(
                f"Successfully rebuilt MBR on {self.disk_id} (simulated)",
                {"disk_id": self.disk_id, "rebuilt": True},
            )
        except Exception as e:
            return self._fail_operation(e, "Failed to rebuild MBR")
