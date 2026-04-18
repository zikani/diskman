"""
Core exception hierarchy for DiskMan domain logic.
"""


class DiskManError(Exception):
    """Base exception for DiskMan core errors."""


class DiskOperationError(DiskManError):
    """Raised when a disk operation fails."""


class PartitionError(DiskManError):
    """Raised when a partition operation fails."""


class PermissionError(DiskManError):
    """Raised when an operation requires elevated permissions."""


class UnsupportedOperationError(DiskManError):
    """Raised when operation is unsupported on current platform."""
