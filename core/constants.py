"""
Application-wide constants for DiskMan.
"""
from enum import Enum

# Application metadata
APP_NAME = "DiskMan"
APP_VERSION = "1.0.0"
APP_DESCRIPTION = "A modern disk partition manager"

# Default values
DEFAULT_SECTOR_SIZE = 512  # bytes
DEFAULT_PARTITION_ALIGNMENT = 1048576  # 1MB alignment

# Filesystem specific constants
class FilesystemLimits(Enum):
    """Filesystem-specific limits."""
    FAT32_MAX_SIZE = 2 * 1024 ** 4  # 2TB
    FAT32_MAX_FILE_SIZE = 4 * 1024 ** 3 - 1  # 4GB - 1
    NTFS_MAX_SIZE = 256 * 1024 ** 4  # 256TB
    EXT4_MAX_SIZE = 1 * 1024 ** 5  # 1EB

# Operation status codes
class OperationStatus(Enum):
    """Status codes for disk operations."""
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"

# UI constants
class UIConstants:
    """UI-related constants."""
    # Default window size
    WINDOW_WIDTH = 1200
    WINDOW_HEIGHT = 800
    
    # Colors
    COLOR_PRIMARY = "#2d7fea"
    COLOR_SUCCESS = "#28a745"
    COLOR_WARNING = "#ffc107"
    COLOR_DANGER = "#dc3545"
    COLOR_INFO = "#17a2b8"
    
    # Disk visualization
    DISK_HEIGHT = 60
    PARTITION_HEIGHT = 50
    
    # Animation durations (ms)
    ANIMATION_FAST = 150
    ANIMATION_NORMAL = 250
    ANIMATION_SLOW = 400
