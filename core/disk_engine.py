"""
Unified cross-platform DiskEngine facade routing operations and telemetry cleanly
between WindowsDiskEngine (Windows) and LinuxDiskEngine (Linux/POSIX) while sharing
pure-Python MBR/GPT/VBR/ISO9660 image primitives across both platforms.
"""

from __future__ import annotations

import platform
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.linux_disk_engine import (
    LinuxDiskEngine,
    TelemetryProbeResult,
)
from core.windows_disk_engine import WindowsDiskEngine


class DiskEngine:
    """Cross-platform storage facade delegating to native Windows or Linux engines."""

    @staticmethod
    def is_windows() -> bool:
        return platform.system() == "Windows"

    @classmethod
    def is_admin(cls) -> bool:
        return WindowsDiskEngine.is_admin() if cls.is_windows() else LinuxDiskEngine.is_admin()

    @classmethod
    def is_physical_device(cls, path: str) -> bool:
        return WindowsDiskEngine.is_physical_drive_path(path) or LinuxDiskEngine.is_physical_block_device(path)

    @classmethod
    def query_block_geometry(cls, target_path: str) -> Dict[str, Any]:
        if cls.is_windows():
            return WindowsDiskEngine.query_block_geometry(target_path)
        return LinuxDiskEngine.query_block_geometry(target_path)

    @classmethod
    def inspect_filesystem_metadata(
        cls,
        target_path: str,
        offset_bytes: int = 0,
        reported_fs: str = "",
        reported_cluster: Optional[int] = None,
    ) -> Dict[str, Any]:
        if cls.is_windows():
            return WindowsDiskEngine.inspect_filesystem_metadata(
                target_path,
                offset_bytes=offset_bytes,
                reported_fs=reported_fs,
                reported_cluster=reported_cluster,
            )
        return LinuxDiskEngine.inspect_filesystem_metadata(
            target_path,
            offset_bytes=offset_bytes,
            reported_fs=reported_fs,
            reported_cluster=reported_cluster,
        )

    @classmethod
    def probe_smart_and_temp(cls, device_id: str, image_path: str = "", model: str = "") -> TelemetryProbeResult:
        if cls.is_windows():
            return WindowsDiskEngine.probe_smart_and_temp(device_id, image_path=image_path, model=model)
        return LinuxDiskEngine.probe_smart_and_temp(device_id, image_path=image_path, model=model)

    @classmethod
    def read_temperature(cls) -> Optional[int]:
        if cls.is_windows():
            return None  # Windows thermal sensors are per-drive via Storage WMI / NVMe ioctl
        return LinuxDiskEngine.read_sysfs_temperature()

    @classmethod
    def write_partition_table(
        cls,
        img_path: str,
        table_type: str,
        partitions: List[Dict[str, Any]],
        disk_size_bytes: int,
    ) -> Tuple[bool, str]:
        return LinuxDiskEngine.write_partition_table(img_path, table_type, partitions, disk_size_bytes)

    @classmethod
    def parse_partition_table(cls, img_path: str) -> Dict[str, Any]:
        return LinuxDiskEngine.parse_partition_table(img_path)

    @classmethod
    def format_partition_slice(
        cls,
        img_path: str,
        offset_bytes: int,
        size_bytes: int,
        fs_type: str,
        label: str = "",
        cluster_size: int = 4096,
    ) -> Tuple[bool, str]:
        return LinuxDiskEngine.format_partition_slice(
            img_path, offset_bytes, size_bytes, fs_type, label=label, cluster_size=cluster_size
        )

    @classmethod
    def check_filesystem_slice(
        cls,
        target: str,
        offset_bytes: int,
        size_bytes: int,
        fs_type: str,
        fix_errors: bool = True,
    ) -> Tuple[bool, str]:
        if cls.is_windows():
            return WindowsDiskEngine.check_filesystem(
                target, offset_bytes=offset_bytes, size_bytes=size_bytes, fs_type=fs_type, fix_errors=fix_errors
            )
        return LinuxDiskEngine.check_filesystem_slice(
            target, offset_bytes, size_bytes, fs_type, fix_errors=fix_errors
        )

    @classmethod
    def resize_filesystem_slice(
        cls,
        img_path: str,
        offset_bytes: int,
        new_size_bytes: int,
        fs_type: str,
        new_offset_bytes: Optional[int] = None,
        label: str = "",
        cluster_size: int = 4096,
    ) -> Tuple[bool, str]:
        return LinuxDiskEngine.resize_filesystem_slice(
            img_path,
            offset_bytes,
            offset_bytes if new_offset_bytes is None else new_offset_bytes,
            new_size_bytes,
            fs_type,
            label=label,
            cluster_size=cluster_size,
        )

    @classmethod
    def run_real_benchmark(cls, target_path: str, sample_mb: int = 4) -> Dict[str, Any]:
        if cls.is_windows():
            return WindowsDiskEngine.run_real_benchmark(target_path, sample_mb=sample_mb)
        return LinuxDiskEngine.run_real_benchmark(target_path, sample_mb=sample_mb)

    @classmethod
    def build_iso9660_image(
        cls,
        output_path: str,
        os_type: str = "Linux Rescue",
        label: str = "DISKMAN_RESCUE",
        source_iso: str = "",
        progress_cb: Optional[Callable[[int, str], None]] = None,
    ) -> Tuple[bool, str]:
        if cls.is_windows():
            return WindowsDiskEngine.build_iso9660_image(
                output_path=output_path, os_type=os_type, label=label, source_iso=source_iso, progress_cb=progress_cb
            )
        return LinuxDiskEngine.build_iso9660_image(
            output_path=output_path, os_type=os_type, label=label, source_iso=source_iso, progress_cb=progress_cb
        )

    @classmethod
    def detect_removable_target(cls, kind: str = "usb") -> str:
        if cls.is_windows():
            return WindowsDiskEngine.detect_removable_targets(kind)
        import json
        import subprocess
        try:
            proc = subprocess.run(
                ["lsblk", "-J", "-d", "-o", "NAME,RM,TYPE,MODEL"],
                capture_output=True, text=True, timeout=3, check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                data = json.loads(proc.stdout)
                for dev in data.get("blockdevices", []):
                    dtype = str(dev.get("type", "")).lower()
                    rm = bool(dev.get("rm"))
                    name = dev.get("name", "")
                    if kind == "optical" and dtype == "rom" and name:
                        return f"/dev/{name}"
                    if kind == "usb" and rm and dtype == "disk" and name:
                        return f"/dev/{name}"
        except Exception:
            pass
        return cls.default_media_target(kind)

    @classmethod
    def default_media_target(cls, kind: str = "iso") -> str:
        import os
        import tempfile
        filename = "diskman-usb.img" if kind == "usb" else "diskman-rescue.iso"
        if cls.is_windows():
            return os.path.join(tempfile.gettempdir(), filename)
        return f"/tmp/{filename}"
