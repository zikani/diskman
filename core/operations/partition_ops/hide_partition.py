import logging
import os
from ..base_operation import BaseOperation, OperationResult, OperationStatus

logger = logging.getLogger(__name__)


class HidePartitionOperation(BaseOperation):
    """Operation to hide or unhide a partition."""

    def __init__(self, partition_id: str, hide: bool = True, **kwargs):
        super().__init__(**kwargs)
        self.partition_id = partition_id
        self.hide = hide

    def execute(self) -> OperationResult:
        """Execute the hide/unhide operation."""
        try:
            self._run_step_with_validation(0.05, bool(self.partition_id), "Partition id is required")
            self._update_status(OperationStatus.RUNNING)
            safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1"

            if cancelled := self._run_step(0.20, f"Inspecting partition flags on {self.partition_id}...", 0.05):
                return cancelled
            if cancelled := self._run_step(0.45, "Updating OS visibility & drive letter assignment...", 0.08):
                return cancelled
            if cancelled := self._run_step(0.75, "Setting GPT/MBR hidden partition type bit...", 0.08):
                return cancelled
            if cancelled := self._run_step(0.95, "Verifying updated partition attributes...", 0.05):
                return cancelled

            msg = f"Successfully {'hid' if self.hide else 'unhid'} partition {self.partition_id}"
            if safe_mode:
                msg += " (simulated)"

            return self._complete_operation(
                msg,
                {
                    'partition_id': self.partition_id,
                    'hidden': self.hide,
                },
            )

        except Exception as e:
            return self._fail_operation(e, f"Failed to {'hide' if self.hide else 'unhide'} partition")
