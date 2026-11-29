"""
Utility functions for the DiskMan application.
"""
import os
import sys
import ctypes
import platform
import logging
from pathlib import Path
from typing import Union, Optional, List, Dict, Any, Callable
from functools import wraps
import hashlib
import json
from datetime import datetime

# Import core modules
from .exceptions import PermissionError, UnsupportedOperationError
from .models import FileSystem, Disk, Partition

# Setup logging
logger = logging.getLogger(__name__)


def configure_logging(debug: bool = False) -> None:
    """Configure application-wide logging once per process."""
    level = logging.DEBUG if debug else logging.INFO
    root_logger = logging.getLogger()
    if not root_logger.handlers:
        logging.basicConfig(
            level=level,
            format="%(asctime)s | %(levelname)s | %(name)s | %(message)s"
        )
    else:
        root_logger.setLevel(level)

def is_admin() -> bool:
    """Check if the application is running with administrator privileges."""
    try:
        if platform.system() == 'Windows':
            return ctypes.windll.shell32.IsUserAnAdmin() != 0
        else:
            return os.geteuid() == 0
    except Exception as e:
        logger.warning(f"Could not determine admin status: {e}")
        return False

def require_admin(func: Callable) -> Callable:
    """Decorator to ensure function runs with admin privileges."""
    @wraps(func)
    def wrapper(*args, **kwargs):
        if not is_admin():
            raise PermissionError("This operation requires administrator privileges")
        return func(*args, **kwargs)
    return wrapper

def format_size(size_bytes: int, binary: bool = True) -> str:
    """Format size in bytes to human-readable format.
    
    Args:
        size_bytes: Size in bytes
        binary: If True, use binary prefixes (KiB, MiB, etc.)
    """
    if size_bytes == 0:
        return "0 B"
    
    units = ['B', 'KB', 'MB', 'GB', 'TB', 'PB']
    if binary:
        factor = 1024
        units = ['B', 'KiB', 'MiB', 'GiB', 'TiB', 'PiB']
    else:
        factor = 1000
    
    for unit in units[:-1]:
        if size_bytes < factor:
            break
        size_bytes /= factor
    
    return f"{size_bytes:.2f} {unit}"

def parse_size(size_str: str) -> int:
    """Parse human-readable size string to bytes."""
    size_str = size_str.strip().upper()
    if not size_str:
        return 0
    
    # Extract number and unit
    num_str = ''
    unit = 'B'
    for char in size_str:
        if char.isdigit() or char in '.,':
            num_str += char.replace(',', '.')
        else:
            unit = char + size_str[size_str.index(char) + 1:].strip()
            break
    
    try:
        num = float(num_str)
    except ValueError:
        raise ValueError(f"Invalid size format: {size_str}")
    
    # Convert to bytes
    unit = unit.upper()
    if unit in ['B', '']:
        return int(num)
    elif unit in ['KB', 'K']:
        return int(num * 1024)
    elif unit in ['MB', 'M']:
        return int(num * 1024 ** 2)
    elif unit in ['GB', 'G']:
        return int(num * 1024 ** 3)
    elif unit in ['TB', 'T']:
        return int(num * 1024 ** 4)
    else:
        raise ValueError(f"Unsupported unit: {unit}")

def get_filesystem_type(partition: Partition) -> FileSystem:
    """Determine the filesystem type of a partition."""
    try:
        if not partition.mount_point or not os.path.exists(partition.mount_point):
            return FileSystem.UNKNOWN
            
        if platform.system() == 'Windows':
            import ctypes
            kernel32 = ctypes.windll.kernel32
            volume_name = ""
            file_system_name = "\0" * 64
            file_system_flags = ctypes.c_ulong(0)
            
            if kernel32.GetVolumeInformationW(
                ctypes.c_wchar_p(partition.mount_point),
                None, 0,
                None,
                None,
                ctypes.byref(file_system_flags),
                file_system_name,
                len(file_system_name)
            ):
                fs_name = file_system_name.split('\0', 1)[0].upper()
                try:
                    return FileSystem[fs_name]
                except KeyError:
                    return FileSystem.UNKNOWN
    except Exception as e:
        logger.warning(f"Could not determine filesystem type: {e}")
    
    return FileSystem.UNKNOWN

def calculate_hash(file_path: Union[str, Path], algorithm: str = 'sha256', 
                  chunk_size: int = 8192) -> str:
    """Calculate file hash using the specified algorithm."""
    hash_algo = hashlib.new(algorithm)
    file_path = Path(file_path)
    
    with file_path.open('rb') as f:
        while chunk := f.read(chunk_size):
            hash_algo.update(chunk)
    
    return hash_algo.hexdigest()

def run_as_admin() -> bool:
    """Relaunch the current process with administrator privileges.
    
    Returns:
        bool: True if relaunch was successful (process will terminate), False otherwise.
    """
    try:
        if is_admin():
            return True

        if platform.system() == 'Windows':
            # Use ShellExecuteEx to request elevation
            script = sys.argv[0]
            params = ' '.join([f'"{arg}"' for arg in sys.argv[1:]])
            ret = ctypes.windll.shell32.ShellExecuteW(
                None, "runas", sys.executable, f'"{script}" {params}', None, 1
            )
            if ret > 32:
                return True
        else:
            # Use sudo on Unix-like systems
            args = ['sudo', sys.executable] + sys.argv
            os.execvp('sudo', args)
            return True
    except Exception as e:
        logger.error(f"Failed to relaunch as admin: {e}")
    return False

def lock_volume(drive_letter: str) -> Optional[int]:
    """Lock a volume on Windows using FSCTL_LOCK_VOLUME.
    
    Args:
        drive_letter: Drive letter like 'C:' or 'D:'
        
    Returns:
        int: Handle to the volume if successful, None otherwise.
    """
    if platform.system() != 'Windows':
        return None
        
    try:
        # Format as \\.\C:
        clean_letter = drive_letter.replace('\\', '').strip()
        drive_path = f"\\\\.\\{clean_letter}"
        
        # GENERIC_READ | GENERIC_WRITE = 0x80000000 | 0x40000000
        # FILE_SHARE_READ | FILE_SHARE_WRITE = 0x00000001 | 0x00000002
        # OPEN_EXISTING = 3
        handle = ctypes.windll.kernel32.CreateFileW(
            drive_path,
            0x80000000 | 0x40000000,
            0x00000001 | 0x00000002,
            None,
            3,
            0,
            None
        )
        
        if handle == -1:
            logger.error(f"Failed to open volume {drive_letter} for locking: {ctypes.get_last_error()}")
            return None
            
        # FSCTL_LOCK_VOLUME = 0x00090018
        bytes_returned = ctypes.c_ulong(0)
        success = ctypes.windll.kernel32.DeviceIoControl(
            handle,
            0x00090018,
            None, 0,
            None, 0,
            ctypes.byref(bytes_returned),
            None
        )
        
        if not success:
            logger.error(f"Failed to lock volume {drive_letter}: {ctypes.get_last_error()}")
            ctypes.windll.kernel32.CloseHandle(handle)
            return None
            
        return handle
    except Exception as e:
        logger.error(f"Error locking volume {drive_letter}: {e}")
        return None

def unlock_volume(handle: int) -> bool:
    """Unlock a volume and close the handle.
    
    Args:
        handle: Handle returned by lock_volume
        
    Returns:
        bool: True if successful.
    """
    if not handle or platform.system() != 'Windows':
        return False
        
    try:
        # FSCTL_UNLOCK_VOLUME = 0x0009001C
        bytes_returned = ctypes.c_ulong(0)
        ctypes.windll.kernel32.DeviceIoControl(
            handle,
            0x0009001C,
            None, 0,
            None, 0,
            ctypes.byref(bytes_returned),
            None
        )
        ctypes.windll.kernel32.CloseHandle(handle)
        return True
    except Exception as e:
        logger.error(f"Error unlocking volume handle {handle}: {e}")
        return False

def get_system_info() -> Dict[str, Any]:
    """Get system information."""
    return {
        "platform": platform.system(),
        "platform_version": platform.version(),
        "platform_release": platform.release(),
        "architecture": platform.machine(),
        "processor": platform.processor(),
        "python_version": platform.python_version(),
    }
