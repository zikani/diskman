import logging
import os
from ..base_operation import BaseOperation, OperationResult, OperationStatus

logger = logging.getLogger(__name__)


class SetActiveOperation(BaseOperation):
    """Operation to set a partition as the active/boot partition."""

    def __init__(self, partition_id: str, **kwargs):
        super().__init__(**kwargs)
        self.partition_id = partition_id

    def execute(self) -> OperationResult:
        """Execute the set active operation."""
        try:
            self._run_step_with_validation(0.05, bool(self.partition_id), "Partition id is required")
            self._update_status(OperationStatus.RUNNING)
            safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1"

            if cancelled := self._run_step(0.25, f"Verifying partition {self.partition_id} boot eligibility...", 0.06):
                return cancelled
            if cancelled := self._run_step(0.55, "Clearing active flag on existing primary partitions...", 0.06):
                return cancelled
            if cancelled := self._run_step(0.82, f"Setting active boot flag on {self.partition_id}...", 0.07):
                return cancelled
            if cancelled := self._run_step(0.95, "Verifying bootable partition entry...", 0.05):
                return cancelled

            msg = f"Successfully set {self.partition_id} as active partition"
            if safe_mode:
                msg += " (simulated)"

            return self._complete_operation(
                msg,
                {
                    'partition_id': self.partition_id,
                    'is_active': True,
                },
            )

        except Exception as e:
            return self._fail_operation(e, "Failed to set active partition")
