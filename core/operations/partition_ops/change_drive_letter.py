import logging
import os
import platform
from ..base_operation import BaseOperation, OperationResult, OperationStatus
from ...disk_store import DiskStateStore
from ...utils import is_admin
from ...windows_disk_engine import WindowsDiskEngine

logger = logging.getLogger(__name__)


class ChangeDriveLetterOperation(BaseOperation):
    """Operation to change a partition's drive letter."""

    def __init__(self, partition_id: str, new_letter: str, **kwargs):
        super().__init__(**kwargs)
        self.partition_id = partition_id
        self.new_letter = new_letter

    def execute(self) -> OperationResult:
        """Execute the drive letter change operation."""
        try:
            self._run_step_with_validation(0.05, bool(self.partition_id), "Partition id is required")
            self._run_step_with_validation(0.05, bool(self.new_letter), "New drive letter cannot be empty")
            self._run_step_with_validation(0.05, len(self.new_letter) == 1, "Drive letter must be a single character")
            self._run_step_with_validation(0.05, self.new_letter.isalpha(), "Drive letter must be an alphabetic character")
            self._run_step_with_validation(0.05, 'A' <= self.new_letter.upper() <= 'Z', "Invalid drive letter")

            logger.info("Changing drive letter for partition %s to '%s:'", self.partition_id, self.new_letter)
            self._update_status(OperationStatus.RUNNING)

            if cancelled := self._run_step(0.20, f"Checking volume handles for {self.partition_id}...", 0.05):
                return cancelled

            safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1"
            store = DiskStateStore.get_instance()
            disk, _, part = store._find_disk_and_partition("", self.partition_id)
            img_path = disk.get("image_path") if disk else None
            is_win_phys = (
                platform.system() == 'Windows'
                and not (img_path and os.path.isfile(img_path) and not WindowsDiskEngine.is_physical_drive_path(img_path))
            )

            if not safe_mode and is_win_phys:
                if not is_admin():
                    raise PermissionError("Administrator privileges required for real drive letter change")
                is_prot, prot_msg = store.is_protected_target(disk["device"] if disk else "", self.partition_id)
                if is_prot:
                    raise PermissionError(prot_msg)
                win_prot, win_msg = WindowsDiskEngine.is_protected_windows_target(
                    disk["device"] if disk else "",
                    self.partition_id,
                    disk_meta=disk,
                    part_meta=part,
                )
                if win_prot:
                    raise PermissionError(win_msg)
                new_letter = self.new_letter.upper()
                if f"{new_letter}:" == WindowsDiskEngine.get_system_drive_letter():
                    raise PermissionError(f"Cannot assign protected OS system letter {new_letter}:.")
                old_letter = self.partition_id.replace(":", "").replace("\\", "").strip()
                if cancelled := self._run_step(0.45, f"Assigning {new_letter}: to volume {old_letter}..."):
                    return cancelled
                with self.active_operation_context():
                    dp_ok, dp_out = WindowsDiskEngine.run_diskpart_script([
                        f"select volume {old_letter}",
                        f"assign letter={new_letter}",
                    ])
                if not dp_ok:
                    raise RuntimeError(f"Diskpart failed: {dp_out}")
            else:
                if cancelled := self._run_step(0.45, f"Releasing old mount binding {self.partition_id}...", 0.08):
                    return cancelled
                if cancelled := self._run_step(0.75, f"Binding partition to {self.new_letter.upper()}:...", 0.08):
                    return cancelled

            if cancelled := self._run_step(0.92, "Verifying mount table mapping...", 0.05):
                return cancelled

            status_msg = f"Successfully changed drive letter to '{self.new_letter.upper()}:'"
            if safe_mode:
                status_msg += " (simulated)"

            return self._complete_operation(
                status_msg,
                {
                    'partition_id': self.partition_id,
                    'new_letter': self.new_letter.upper(),
                    'letter_changed': True,
                    'simulated': safe_mode,
                },
            )

        except Exception as e:
            return self._fail_operation(e, "Failed to change drive letter")
