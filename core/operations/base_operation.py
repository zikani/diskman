from abc import ABC, abstractmethod
from typing import Any, Dict, Optional, Callable, List, Tuple
import contextlib
from dataclasses import dataclass
from enum import Enum, auto
import subprocess
import threading
import time
import logging

logger = logging.getLogger(__name__)

_ACTIVE_OP_TLS = threading.local()

class OperationStatus(Enum):
    PENDING = auto()
    RUNNING = auto()
    COMPLETED = auto()
    FAILED = auto()
    CANCELLED = auto()

@dataclass
class OperationResult:
    success: bool
    message: str
    data: Dict[str, Any] = None
    error: Optional[Exception] = None

class BaseOperation(ABC):
    """Base class for all disk and partition operations."""
    
    def __init__(self, **kwargs):
        self.status = OperationStatus.PENDING
        self.progress = 0.0  # 0.0 to 1.0
        self.current_step = ""
        self.result = None
        self._is_cancelled = False
        self._active_process: Optional[subprocess.Popen] = None
        self._callbacks = {
            'progress': [],
            'status_change': [],
            'completed': [],
            'step': [],
        }
    
    @abstractmethod
    def execute(self) -> OperationResult:
        """Execute the operation."""
        pass

    @classmethod
    def current_operation(cls) -> Optional["BaseOperation"]:
        """Return the active BaseOperation bound to the current thread, if any."""
        stack = getattr(_ACTIVE_OP_TLS, "stack", None)
        return stack[-1] if stack else None

    @contextlib.contextmanager
    def active_operation_context(self):
        """Bind this operation to the current thread so nested engine subprocesses respect cancel()."""
        stack = getattr(_ACTIVE_OP_TLS, "stack", None)
        if stack is None:
            stack = []
            _ACTIVE_OP_TLS.stack = stack
        stack.append(self)
        try:
            yield self
        finally:
            if stack and stack[-1] is self:
                stack.pop()
            elif self in stack:
                stack.remove(self)

    def register_process(self, proc: Optional[subprocess.Popen]):
        """Track an active subprocess so cancel() can terminate it promptly."""
        self._active_process = proc

    def clear_process(self, proc: Optional[subprocess.Popen] = None):
        """Clear tracked subprocess once completed."""
        if proc is None or self._active_process is proc:
            self._active_process = None

    def run_cancellable_command(
        self,
        cmd: List[str],
        timeout: int = 60,
        input_text: Optional[str] = None,
    ) -> Tuple[int, str, str]:
        """Run a subprocess with cancellation awareness and bounded wait."""
        if self._is_cancelled:
            self._update_status(OperationStatus.CANCELLED)
            return -1, "", "Operation cancelled"
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE if input_text is not None else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.register_process(proc)
        if input_text is not None and proc.stdin is not None:
            try:
                proc.stdin.write(input_text)
                proc.stdin.close()
            except OSError:
                pass
        try:
            deadline = time.monotonic() + max(1, timeout)
            while proc.poll() is None:
                if self._is_cancelled:
                    proc.terminate()
                    try:
                        proc.wait(timeout=1.5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    out, err = proc.communicate()
                    self._update_status(OperationStatus.CANCELLED)
                    return -1, out or "", err or "Operation cancelled"
                if time.monotonic() >= deadline:
                    proc.terminate()
                    try:
                        proc.wait(timeout=1.5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    raise subprocess.TimeoutExpired(cmd, timeout)
                time.sleep(0.05)
            out, err = proc.communicate()
            return proc.returncode, out or "", err or ""
        finally:
            self.clear_process(proc)
    
    def cancel(self):
        """Request cancellation of the operation and terminate any active subprocess."""
        self._is_cancelled = True
        self._update_status(OperationStatus.CANCELLED)
        proc = self._active_process
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                try:
                    proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
            except OSError:
                pass
    
    def _update_progress(self, progress: float):
        """Update operation progress (0.0 to 1.0)."""
        self.progress = max(0.0, min(1.0, progress))
        for callback in self._callbacks['progress']:
            callback(self.progress)
    
    def _update_status(self, status: OperationStatus):
        """Update operation status."""
        self.status = status
        for callback in self._callbacks['status_change']:
            callback(status)
    
    def on_progress(self, callback):
        """Register progress callback."""
        self._callbacks['progress'].append(callback)
        return self

    def on_step(self, callback):
        """Register step description callback."""
        self._callbacks['step'].append(callback)
        return self
    
    def on_status_change(self, callback):
        """Register status change callback."""
        self._callbacks['status_change'].append(callback)
        return self
    
    def on_completed(self, callback):
        """Register completion callback."""
        self._callbacks['completed'].append(callback)
        return self
    
    def _check_cancelled(self) -> Optional[OperationResult]:
        """Check if operation was cancelled and return cancellation result if so."""
        if self._is_cancelled:
            self._update_status(OperationStatus.CANCELLED)
            return OperationResult(success=False, message="Operation cancelled by user")
        return None
    
    def _run_step(self, progress: float, step_name: str = "", delay: float = 0.0) -> Optional[OperationResult]:
        """Run a single operation step with progress update, optional delay, and cancellation check."""
        if step_name:
            self.current_step = step_name
            logger.info(step_name)
            for callback in self._callbacks['step']:
                callback(step_name)
        self._update_progress(progress)
        if delay > 0:
            time.sleep(delay)
        return self._check_cancelled()
    
    def _run_step_with_validation(self, progress: float, condition: bool, error_msg: str) -> Optional[OperationResult]:
        """Run a validation step that raises ValueError if condition fails."""
        if not condition:
            raise ValueError(error_msg)
        return self._run_step(progress)
    
    def _complete_operation(self, success_message: str, data: Dict[str, Any] = None) -> OperationResult:
        """Complete the operation with success status."""
        self._update_progress(1.0)
        self._update_status(OperationStatus.COMPLETED)
        return OperationResult(
            success=True,
            message=success_message,
            data=data or {}
        )
    
    def _fail_operation(self, error: Exception, message_prefix: str = "Failed to complete operation") -> OperationResult:
        """Fail the operation with error status."""
        self._update_status(OperationStatus.FAILED)
        error_msg = f"{message_prefix}: {str(error)}"
        logger.error(error_msg)
        return OperationResult(
            success=False,
            message=error_msg,
            error=error
        )
