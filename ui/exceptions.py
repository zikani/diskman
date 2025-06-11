"""
Custom exceptions for the DiskMan application.
"""

class DiskManError(Exception):
    """Base exception for all DiskMan errors."""
    pass

class DiskOperationError(DiskManError):
    """Raised when a disk operation fails."""
    pass

class PartitionError(DiskManError):
    """Raised when a partition operation fails."""
    pass

class PermissionError(DiskManError):
    """Raised when the operation requires elevated permissions."""
    pass

class UnsupportedOperationError(DiskManError):
    """Raised when an operation is not supported on the current platform."""
    pass

class DiskFullError(DiskOperationError):
    """Raised when a disk operation fails due to insufficient space."""
    pass

class InvalidPartitionError(PartitionError):
    """Raised when an invalid partition is specified."""
    pass

class MountError(DiskOperationError):
    """Raised when a mount operation fails."""
    pass
