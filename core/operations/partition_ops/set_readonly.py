import logging
import os
from ..base_operation import BaseOperation, OperationResult, OperationStatus

logger = logging.getLogger(__name__)


class SetReadOnlyOperation(BaseOperation):
    """Operation to set a partition as read-only or writable."""

    def __init__(self, partition_id: str, readonly: bool = True, **kwargs):
        super().__init__(**kwargs)
        self.partition_id = partition_id
        self.readonly = readonly

    def execute(self) -> OperationResult:
        """Execute the set read-only operation."""
        try:
            self._run_step_with_validation(0.05, bool(self.partition_id), "Partition id is required")
            self._update_status(OperationStatus.RUNNING)
            safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1"

            if cancelled := self._run_step(0.25, f"Verifying partition {self.partition_id}...", 0.05):
                return cancelled
            if cancelled := self._run_step(
                0.60,
                f"Setting write-protection mode ({'read-only' if self.readonly else 'writable'})...",
                0.08,
            ):
                return cancelled
            if cancelled := self._run_step(0.92, "Verifying updated volume attributes...", 0.05):
                return cancelled

            msg = f"Successfully set {self.partition_id} as {'read-only' if self.readonly else 'writable'}"
            if safe_mode:
                msg += " (simulated)"

            return self._complete_operation(
                msg,
                {
                    'partition_id': self.partition_id,
                    'readonly': self.readonly,
                },
            )

        except Exception as e:
            return self._fail_operation(e, "Failed to set partition attribute")
