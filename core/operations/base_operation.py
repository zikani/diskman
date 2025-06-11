from abc import ABC, abstractmethod
from typing import Any, Dict, Optional
from dataclasses import dataclass
from enum import Enum, auto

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
        self.result = None
        self._is_cancelled = False
        self._callbacks = {
            'progress': [],
            'status_change': [],
            'completed': []
        }
    
    @abstractmethod
    def execute(self) -> OperationResult:
        """Execute the operation."""
        pass
    
    def cancel(self):
        """Request cancellation of the operation."""
        self._is_cancelled = True
        self._update_status(OperationStatus.CANCELLED)
    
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
    
    def on_status_change(self, callback):
        """Register status change callback."""
        self._callbacks['status_change'].append(callback)
        return self
    
    def on_completed(self, callback):
        """Register completion callback."""
        self._callbacks['completed'].append(callback)
        return self
