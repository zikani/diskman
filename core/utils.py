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
        bool: True if relaunch was successful (caller should exit), False otherwise.
    """
    try:
        if is_admin():
            return True

        if platform.system() == 'Windows':
            import subprocess
            script = os.path.abspath(sys.argv[0]) if sys.argv else ""
            cmd_args = ([script] + list(sys.argv[1:])) if not getattr(sys, "frozen", False) and script else list(sys.argv[1:])
            params = subprocess.list2cmdline(cmd_args)
            ret = ctypes.windll.shell32.ShellExecuteW(
                None, "runas", sys.executable, params, os.getcwd(), 1
            )
            return int(ret) > 32
        else:
            # Use pkexec when available under GUI, else sudo
            import shutil
            if shutil.which("pkexec") and os.environ.get("DISPLAY"):
                os.execvp("pkexec", ["pkexec", sys.executable] + sys.argv)
                return True
            args = ['sudo', sys.executable] + sys.argv
            os.execvp('sudo', args)
            return True
    except Exception as e:
        logger.error(f"Failed to relaunch as admin: {e}")
    return False


def get_logical_drives_mask() -> set:
    """Return assigned drive letters (e.g. {'C:', 'D:'}) on Windows via GetLogicalDrives()."""
    used = set()
    if platform.system() != 'Windows':
        return used
    try:
        bitmask = int(ctypes.windll.kernel32.GetLogicalDrives())
        for idx in range(26):
            if bitmask & (1 << idx):
                used.add(f"{chr(ord('A') + idx)}:")
    except Exception as exc:
        logger.debug("GetLogicalDrives failed: %s", exc)
    return used


def get_windows_cluster_size(root_path: str) -> Optional[int]:
    """Query real filesystem cluster size (bytes per cluster) on Windows via GetDiskFreeSpaceW."""
    if platform.system() != 'Windows' or not root_path:
        return None
    try:
        normalized = root_path if root_path.endswith("\\") else f"{root_path.rstrip('/')}\\"
        spc = ctypes.c_ulong(0)
        bps = ctypes.c_ulong(0)
        free_c = ctypes.c_ulong(0)
        tot_c = ctypes.c_ulong(0)
        ok = ctypes.windll.kernel32.GetDiskFreeSpaceW(
            ctypes.c_wchar_p(normalized),
            ctypes.byref(spc),
            ctypes.byref(bps),
            ctypes.byref(free_c),
            ctypes.byref(tot_c),
        )
        if ok and spc.value > 0 and bps.value > 0:
            return int(spc.value * bps.value)
    except Exception as exc:
        logger.debug("GetDiskFreeSpaceW failed for %s: %s", root_path, exc)
    return None


def lock_volume(drive_letter: str, dismount: bool = False) -> Optional[int]:
    """Lock (and optionally dismount) a volume on Windows using FSCTL_LOCK_VOLUME / FSCTL_DISMOUNT_VOLUME.

    Args:
        drive_letter: Drive letter like 'C:' or 'D:'
        dismount: When True, also send FSCTL_DISMOUNT_VOLUME (0x00090020)

    Returns:
        int: Handle to the volume if successful, None otherwise.
    """
    if platform.system() != 'Windows':
        return None

    try:
        clean_letter = drive_letter.replace('\\', '').strip()
        if not clean_letter.endswith(':'):
            clean_letter += ':'
        drive_path = f"\\\\.\\{clean_letter}"

        # GENERIC_READ | GENERIC_WRITE = 0x80000000 | 0x40000000
        # FILE_SHARE_READ | FILE_SHARE_WRITE = 0x00000001 | 0x00000002
        # OPEN_EXISTING = 3, INVALID_HANDLE_VALUE = -1 (or 0xFFFFFFFF / pointer-sized)
        handle = ctypes.windll.kernel32.CreateFileW(
            drive_path,
            0x80000000 | 0x40000000,
            0x00000001 | 0x00000002,
            None,
            3,
            0,
            None
        )

        invalid_val = ctypes.c_void_p(-1).value
        if handle in (-1, 0, invalid_val):
            logger.error(f"Failed to open volume {drive_letter} for locking: {ctypes.get_last_error()}")
            return None

        bytes_returned = ctypes.c_ulong(0)
        # FSCTL_LOCK_VOLUME = 0x00090018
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

        if dismount:
            # FSCTL_DISMOUNT_VOLUME = 0x00090020
            ctypes.windll.kernel32.DeviceIoControl(
                handle,
                0x00090020,
                None, 0,
                None, 0,
                ctypes.byref(bytes_returned),
                None
            )

        return handle
    except Exception as e:
        logger.error(f"Error locking volume {drive_letter}: {e}")
        return None


def dismount_and_lock_volume(drive_letter: str) -> Optional[int]:
    """Convenience wrapper that locks and dismounts a Windows volume before raw write/format."""
    return lock_volume(drive_letter, dismount=True)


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

def mark_file_sparse(file_obj) -> bool:
    """Mark an open file handle as sparse on Windows NTFS via FSCTL_SET_SPARSE."""
    if platform.system() != 'Windows':
        return True
    try:
        msvcrt = __import__("msvcrt")
        handle = msvcrt.get_osfhandle(file_obj.fileno())
        bytes_ret = ctypes.c_ulong(0)
        # FSCTL_SET_SPARSE = 0x000900C4
        return bool(ctypes.windll.kernel32.DeviceIoControl(
            handle, 0x000900C4, None, 0, None, 0, ctypes.byref(bytes_ret), None
        ))
    except Exception as exc:
        logger.debug("FSCTL_SET_SPARSE skipped: %s", exc)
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
