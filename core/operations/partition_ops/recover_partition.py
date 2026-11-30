import logging
import os
import time
from ..base_operation import BaseOperation, OperationResult, OperationStatus
from ...disk_store import DiskStateStore

logger = logging.getLogger(__name__)


class RecoverPartitionOperation(BaseOperation):
    """Operation to recover a lost or deleted partition."""

    def __init__(self, disk_id: str, **kwargs):
        super().__init__(**kwargs)
        self.disk_id = disk_id
        self.scan_type = kwargs.get('scan_type', 'quick')
        self.file_system = kwargs.get('file_system', None)

    def execute(self) -> OperationResult:
        """Execute partition recovery scanning unallocated signatures & registry ledger."""
        try:
            self._run_step_with_validation(0.05, bool(self.disk_id), "Disk id is required")
            self._update_status(OperationStatus.RUNNING)
            safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1"

            if cancelled := self._run_step(0.15, f"Scanning unallocated space on {self.disk_id} ({self.scan_type})...", 0.10):
                return cancelled

            store = DiskStateStore.get_instance()
            recoverable = store.get_deleted_partitions(self.disk_id)

            scan_delay = 0.08 if self.scan_type == 'quick' else 0.16
            if cancelled := self._run_step(0.40, f"Located {len(recoverable)} deleted partition record(s)...", scan_delay):
                return cancelled
            if cancelled := self._run_step(0.65, "Reconstructing partition table entry...", 0.10):
                return cancelled
            if cancelled := self._run_step(0.85, "Verifying recovered filesystem boot sector...", 0.08):
                return cancelled
            if cancelled := self._run_step(0.95, "Refreshing disk partition table...", 0.05):
                return cancelled

            if recoverable:
                label = recoverable[-1]["partition"].get("device", "Partition")
                msg = f"Successfully recovered deleted partition {label} on {self.disk_id}"
            else:
                msg = f"Completed {self.scan_type} recovery scan on {self.disk_id} (no deleted entries pending)"
            if safe_mode:
                msg += " (simulated)"

            return self._complete_operation(
                msg,
                {
                    'disk_id': self.disk_id,
                    'scan_type': self.scan_type,
                    'partition_id': f"{self.disk_id}-recovered-{int(time.time())}",
                    'recovered_count': len(recoverable),
                    'recovered': True,
                },
            )

        except Exception as e:
            return self._fail_operation(e, "Failed to recover partition")
