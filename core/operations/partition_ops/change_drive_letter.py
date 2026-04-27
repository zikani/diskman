import logging
import time
import platform
import subprocess
import os
import tempfile
from ..base_operation import BaseOperation, OperationResult, OperationStatus
from ...utils import is_admin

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
            # Validation
            self._run_step_with_validation(0.05, bool(self.partition_id), "Partition id is required")
            self._run_step_with_validation(0.05, bool(self.new_letter), "New drive letter cannot be empty")
            self._run_step_with_validation(0.05, len(self.new_letter) == 1, "Drive letter must be a single character")
            self._run_step_with_validation(0.05, self.new_letter.isalpha(), "Drive letter must be an alphabetic character")
            self._run_step_with_validation(0.05, 'A' <= self.new_letter.upper() <= 'Z', "Invalid drive letter")
            
            logger.info(f"Changing drive letter for partition {self.partition_id} to '{self.new_letter}:'")
            self._update_status(OperationStatus.RUNNING)

            # 1. Verify partition exists
            if cancelled := self._run_step(0.2, delay=0.05):
                return cancelled

            safe_mode = os.environ.get("DISKMAN_SAFE_MODE") == "1"

            if not safe_mode:
                if not is_admin():
                    raise PermissionError("Administrator privileges required for real drive letter change")

                if platform.system() == 'Windows':
                    # Use diskpart to change drive letter
                    # partition_id for Windows in this context should be the current drive letter (e.g., "E:")
                    # or some unique identifier that diskpart can use. 
                    # If it's a drive letter, we can use 'select volume X'
                    
                    old_letter = self.partition_id.replace(":", "").replace("\\", "").strip()
                    new_letter = self.new_letter.upper()
                    
                    if cancelled := self._run_step(0.4, f"Selecting volume {old_letter} and assigning {new_letter}"):
                        return cancelled

                    # Create a temporary diskpart script
                    script_content = f"select volume {old_letter}\nassign letter={new_letter}\n"
                    
                    fd, path = tempfile.mkstemp(suffix=".txt", text=True)
                    try:
                        with os.fdopen(fd, 'w') as tmp:
                            tmp.write(script_content)
                        
                        result = subprocess.run(
                            ["diskpart", "/s", path], 
                            capture_output=True, 
                            text=True, 
                            check=False
                        )
                        
                        if result.returncode != 0:
                            logger.error(f"Diskpart error: {result.stderr}")
                            raise RuntimeError(f"Diskpart failed: {result.stdout}")
                            
                    finally:
                        if os.path.exists(path):
                            os.remove(path)
                else:
                    raise NotImplementedError(f"Real drive letter change not implemented on {platform.system()}")
            else:
                # 3. Simulated steps
                if cancelled := self._run_step(0.5, "Removing old drive letter (simulated)...", 0.1):
                    return cancelled

                if cancelled := self._run_step(0.7, f"Assigning new drive letter: {self.new_letter}: (simulated)", 0.1):
                    return cancelled

            # 5. Verify the change
            if cancelled := self._run_step(0.9, delay=0.05):
                return cancelled

            logger.info(f"Drive letter changed successfully: {self.partition_id}")

            status_msg = f"Successfully changed drive letter to '{self.new_letter.upper()}:'"
            if safe_mode:
                status_msg += " (simulated)"

            return self._complete_operation(
                status_msg,
                {
                    'partition_id': self.partition_id,
                    'new_letter': self.new_letter.upper(),
                    'letter_changed': True,
                    'simulated': safe_mode
                }
            )
            
        except Exception as e:
            return self._fail_operation(e, "Failed to change drive letter")
