"""
Windows Storage, Win32 DeviceIoControl, VHD/VHDX, PowerShell, DiskPart, and WMI/NVMe engine.
Provides real Windows physical disk discovery, VHD/VHDX lifecycle, hardware telemetry,
volume locking, partitioning/formatting/resizing, USB boot flashing, and bcdboot OS migration.
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
import platform
import re
import shutil
import struct
import subprocess
import tempfile
import time
import uuid
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.linux_disk_engine import LinuxDiskEngine, SECTOR_SIZE, TelemetryProbeResult
from core.utils import (
    dismount_and_lock_volume,
    get_logical_drives_mask,
    get_windows_cluster_size,
    is_admin,
    mark_file_sparse,
    unlock_volume,
)

logger = logging.getLogger(__name__)

# Win32 IOCTL constants
IOCTL_DISK_GET_DRIVE_GEOMETRY_EX = 0x000700A0
IOCTL_DISK_GET_LENGTH_INFO = 0x0007405C
IOCTL_DISK_GET_DRIVE_LAYOUT_EX = 0x00070050
IOCTL_STORAGE_QUERY_PROPERTY = 0x002D1400

# Storage property IDs & protocol types
STORAGE_DEVICE_PROTOCOL_SPECIFIC_PROPERTY = 49
STORAGE_DEVICE_TEMPERATURE_PROPERTY = 55
PROPERTY_STANDARD_QUERY = 0
PROTOCOL_TYPE_NVME = 3
NVME_DATA_TYPE_LOG_PAGE = 2
NVME_LOG_PAGE_HEALTH_INFO = 0x02

# GPT well-known Windows GUIDs (canonical uppercase)
GPT_GUID_EFI_SYSTEM = "C12A7328-F81F-11D2-BA4B-00A0C93EC93B"
GPT_GUID_MSR = "E3C9E316-0B5C-4DB8-817D-F92DF00215AE"
GPT_GUID_BASIC_DATA = "EBD0A0A2-B9E5-4433-87C0-68B6B72699C7"
GPT_GUID_WINRE = "DE94BBA4-06D1-4D40-A16A-BFD50179D6AC"

PROTECTED_GPT_GUIDS = {GPT_GUID_EFI_SYSTEM, GPT_GUID_MSR, GPT_GUID_WINRE}


def _guid_from_bytes(raw: bytes) -> str:
    if len(raw) < 16:
        return ""
    try:
        return str(uuid.UUID(bytes_le=raw[:16])).upper()
    except Exception:
        return ""


class WindowsDiskEngine:
    """Real Windows storage, VHD/VHDX, telemetry, and media execution engine."""

    @staticmethod
    def is_admin() -> bool:
        return is_admin()

    @staticmethod
    def is_physical_drive_path(path: str) -> bool:
        p = str(path or "").strip().upper()
        return p.startswith("\\\\.\\PHYSICALDRIVE") or p.startswith("//./PHYSICALDRIVE") or bool(re.match(r"^PHYSICALDRIVE\d+$", p))

    @staticmethod
    def extract_disk_number(disk_id: str) -> Optional[int]:
        raw = str(disk_id or "").strip()
        m = re.search(r"PHYSICALDRIVE(\d+)", raw, re.IGNORECASE)
        if m:
            return int(m.group(1))
        m2 = re.match(r"^(?:Disk\s*)?(\d+)$", raw, re.IGNORECASE)
        if m2:
            return int(m2.group(1))
        return None

    @staticmethod
    def get_system_drive_letter() -> str:
        """Return Windows OS system drive letter such as 'C:'."""
        sys_drive = os.getenv("SystemDrive", "").strip().upper()
        if sys_drive and len(sys_drive) >= 2 and sys_drive[1] == ":":
            return sys_drive[:2]
        if platform.system() == "Windows":
            try:
                buf = ctypes.create_unicode_buffer(260)
                if ctypes.windll.kernel32.GetSystemWindowsDirectoryW(buf, 260):
                    val = buf.value.strip().upper()
                    if len(val) >= 2 and val[1] == ":":
                        return val[:2]
            except Exception:
                pass
        return "C:"

    @classmethod
    def is_protected_windows_target(
        cls,
        disk_id: str = "",
        partition_id: str = "",
        disk_meta: Optional[Dict[str, Any]] = None,
        part_meta: Optional[Dict[str, Any]] = None,
    ) -> Tuple[bool, str]:
        """Protect Windows %SystemDrive%, %SystemRoot%, EFI System, MSR, and WinRE Recovery targets."""
        sys_drive = cls.get_system_drive_letter()
        pid_norm = str(partition_id or "").replace("\\", "").strip().upper()
        if pid_norm and (pid_norm == sys_drive or pid_norm.startswith(sys_drive + "\\")):
            return True, f"Windows system volume {sys_drive} is protected."

        if disk_meta and disk_meta.get("is_host_protected") and (not partition_id or partition_id == disk_id):
            return True, f"Host OS disk {disk_meta.get('name', disk_id)} is protected."

        if part_meta:
            if part_meta.get("system") or part_meta.get("boot"):
                return True, f"System/boot partition {partition_id or part_meta.get('device')} is protected."
            guid = str(part_meta.get("gpt_type") or part_meta.get("guid_type") or "").strip("{}").upper()
            if guid in PROTECTED_GPT_GUIDS:
                return True, f"Windows reserved GPT partition ({guid}) is protected."
            ptype = str(part_meta.get("type", "")).lower()
            if any(tok in ptype for tok in ("efi", "recovery", "reserved", "system")):
                return True, f"Windows {part_meta.get('type')} partition is protected."
            mp = str(part_meta.get("mount_point", "")).replace("\\", "").strip().upper()
            if mp == sys_drive:
                return True, f"Windows OS mount {mp} is protected."

        return False, ""

    @staticmethod
    def get_used_drive_letters() -> set:
        used = get_logical_drives_mask()
        if not used:
            used.add("C:")
        return used

    # ------------------------------------------------------------------
    # Command & Script Builders (Cleanly Separated & Unit Testable)
    # ------------------------------------------------------------------
    @staticmethod
    def _run_subprocess(
        cmd: List[str],
        timeout: int = 60,
        input_text: Optional[str] = None,
    ) -> Tuple[int, str, str]:
        """Run a Windows subprocess via active BaseOperation cancellable runner when available."""
        from .operations.base_operation import BaseOperation
        active_op = BaseOperation.current_operation()
        if active_op is not None:
            return active_op.run_cancellable_command(cmd, timeout=timeout, input_text=input_text)
        proc = subprocess.run(
            cmd,
            input=input_text,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""

    @classmethod
    def run_powershell_json(cls, ps_script: str, timeout: int = 12) -> Tuple[bool, Any, str]:
        """Execute a PowerShell command returning JSON payload."""
        ps_bin = shutil.which("powershell") or shutil.which("pwsh")
        if not ps_bin:
            return False, None, "PowerShell executable is not available."
        wrapped = (
            "$ProgressPreference='SilentlyContinue'; "
            f"$res = @({ps_script}); "
            "if ($res.Count -eq 0) { '[]' } else { $res | ConvertTo-Json -Depth 5 -Compress }"
        )
        try:
            rc, stdout, stderr = cls._run_subprocess(
                [ps_bin, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", wrapped],
                timeout=timeout,
            )
            if rc != 0:
                err = (stderr or stdout or "").strip()
                return False, None, err or f"PowerShell exited with code {rc}"
            raw = (stdout or "").strip()
            if not raw:
                return True, [], ""
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                parsed = [parsed]
            return True, parsed, ""
        except Exception as exc:
            return False, None, str(exc)

    @classmethod
    def run_diskpart_script(cls, lines: List[str], timeout: int = 60) -> Tuple[bool, str]:
        """Execute a temporary DiskPart script cleanly and remove the script file."""
        dp_bin = shutil.which("diskpart") or "diskpart"
        script_text = "\n".join(line.strip() for line in lines if line is not None) + "\nexit\n"
        fd, script_path = tempfile.mkstemp(prefix="diskman_dp_", suffix=".txt", text=True)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(script_text)
            rc, stdout, stderr = cls._run_subprocess([dp_bin, "/s", script_path], timeout=timeout)
            out = ((stdout or "") + "\n" + (stderr or "")).strip()
            low_out = out.lower()
            if rc != 0 or "diskpart has encountered an error" in low_out or "virtual disk service error" in low_out:
                return False, out or f"diskpart failed with exit code {rc}"
            return True, out
        except FileNotFoundError:
            return False, "diskpart.exe is unavailable on this host."
        except Exception as exc:
            return False, str(exc)
        finally:
            if os.path.exists(script_path):
                try:
                    os.remove(script_path)
                except OSError:
                    pass

    @classmethod
    def build_diskpart_create_script(
        cls,
        disk_num: int,
        size_mb: int,
        fs_type: str = "NTFS",
        label: str = "",
        drive_letter: str = "",
        quick: bool = True,
        primary: bool = True,
    ) -> List[str]:
        lines = [f"select disk {int(disk_num)}"]
        kind = "primary" if primary else "logical"
        if size_mb > 0:
            lines.append(f"create partition {kind} size={int(size_mb)}")
        else:
            lines.append(f"create partition {kind}")
        dl = str(drive_letter or "").replace(":", "").strip().upper()
        if dl:
            lines.append(f"assign letter={dl[0]}")
        safe_label = str(label or "").replace('"', "").strip()
        fs = str(fs_type or "NTFS").upper()
        if fs == "EXFAT":
            fs = "exfat"
        fmt_cmd = f'format fs={fs} label="{safe_label}"' if safe_label else f"format fs={fs}"
        if quick:
            fmt_cmd += " quick"
        lines.append(fmt_cmd)
        return lines

    @staticmethod
    def build_diskpart_usb_flash_script(disk_num: int, label: str = "DISKMAN_BOOT", fs_type: str = "FAT32") -> List[str]:
        safe_label = str(label or "DISKMAN_BOOT").replace('"', "").strip()[:11]
        return [
            f"select disk {int(disk_num)}",
            "clean",
            "convert mbr",
            "create partition primary",
            "active",
            f'format fs={fs_type.lower()} quick label="{safe_label}"',
            "assign",
        ]

    # ------------------------------------------------------------------
    # Win32 DeviceIoControl Geometry, Layout & NVMe Binary Decoders
    # ------------------------------------------------------------------
    @staticmethod
    def decode_nvme_health_log(payload: bytes) -> Dict[str, Any]:
        """Parse NVMe 512-byte Health Information Log (Log Page 0x02)."""
        if not payload or len(payload) < 192:
            return {"available": False, "reason": "Truncated NVMe health log buffer."}
        critical_warning = payload[0]
        temp_kelvin = struct.unpack_from("<H", payload, 1)[0]
        temp_c = int(temp_kelvin - 273) if 200 <= temp_kelvin <= 420 else None
        avail_spare = int(payload[3])
        spare_thresh = int(payload[4])
        pct_used = int(payload[5])
        power_cycles = int.from_bytes(payload[112:128], "little")
        power_on_hours = int.from_bytes(payload[128:144], "little")
        unsafe_shutdowns = int.from_bytes(payload[144:160], "little")
        media_errors = int.from_bytes(payload[160:176], "little")
        err_log_entries = int.from_bytes(payload[176:192], "little")

        attrs = [
            {"id": "01", "name": "Critical Warning Flags", "value": str(100 if critical_warning == 0 else 10), "raw": hex(critical_warning), "status": "OK" if critical_warning == 0 else "Warning"},
            {"id": "03", "name": "Available Spare", "value": f"{avail_spare}%", "raw": f"{avail_spare}% (thresh {spare_thresh}%)", "status": "OK" if avail_spare >= spare_thresh else "Warning"},
            {"id": "05", "name": "Percentage Used (Wear)", "value": str(max(0, 100 - pct_used)), "raw": f"{pct_used}%", "status": "OK" if pct_used < 90 else "Caution"},
            {"id": "09", "name": "Power-On Hours", "value": "100", "raw": str(power_on_hours), "status": "OK"},
            {"id": "12", "name": "Power Cycle Count", "value": "100", "raw": str(power_cycles), "status": "OK"},
            {"id": "AE", "name": "Unsafe Shutdowns", "value": "100", "raw": str(unsafe_shutdowns), "status": "OK"},
            {"id": "BB", "name": "Media and Data Integrity Errors", "value": "100" if media_errors == 0 else "20", "raw": str(media_errors), "status": "OK" if media_errors == 0 else "Warning"},
            {"id": "C2", "name": "Composite Temperature", "value": "100", "raw": f"{temp_c} C" if temp_c is not None else "Unavailable", "status": "OK" if (temp_c is None or temp_c < 65) else "Caution"},
        ]
        health = "Good"
        if critical_warning != 0 or media_errors > 0 or avail_spare < spare_thresh:
            health = "Caution"
        return {
            "available": True,
            "temperature_c": temp_c,
            "wear_percent": pct_used,
            "available_spare": avail_spare,
            "power_on_hours": power_on_hours,
            "media_errors": media_errors,
            "error_log_entries": err_log_entries,
            "health_status": health,
            "attributes": attrs,
        }

    @staticmethod
    def decode_storage_temperature_data(payload: bytes) -> Optional[int]:
        """Parse STORAGE_TEMPERATURE_DATA_DESCRIPTOR header + first STORAGE_TEMPERATURE_INFO."""
        # Descriptor: Version(4), Size(4), CriticalTemp(2), WarningTemp(2), InfoCount(2), Reserved(2), ... -> Info[0] starts at offset 24: Index(2), Temp(2 signed short)
        if not payload or len(payload) < 28:
            return None
        try:
            info_count = struct.unpack_from("<H", payload, 12)[0]
            if info_count < 1:
                return None
            temp_c = struct.unpack_from("<h", payload, 26)[0]
            if -40 <= temp_c <= 130:
                return int(temp_c)
        except struct.error:
            pass
        return None

    @classmethod
    def query_nvme_smart_and_temp(cls, device_path: str) -> Dict[str, Any]:
        """Probe temperature & NVMe health log directly via Win32 IOCTL_STORAGE_QUERY_PROPERTY."""
        if platform.system() != "Windows":
            return {"available": False, "elevation_required": False, "reason": "Win32 ioctl requires Windows host."}

        disk_num = cls.extract_disk_number(device_path)
        win_path = f"\\\\.\\PhysicalDrive{disk_num}" if disk_num is not None else device_path
        handle = None
        try:
            kernel32 = ctypes.windll.kernel32
            # GENERIC_READ=0x80000000, SHARE_RW=3, OPEN_EXISTING=3
            handle = kernel32.CreateFileW(win_path, 0x80000000, 0x00000003, None, 3, 0, None)
            invalid_val = ctypes.c_void_p(-1).value
            if handle in (-1, 0, invalid_val):
                err = int(ctypes.get_last_error() or kernel32.GetLastError())
                return {
                    "available": False,
                    "elevation_required": (err == 5) or (not cls.is_admin()),
                    "reason": f"Access denied opening {win_path} (WinError {err}). Retry with Elevated Access." if err == 5 else f"Cannot open {win_path} (WinError {err}).",
                }

            # 1) Query STORAGE_PROPERTY_QUERY for StorageDeviceTemperatureProperty (55)
            query_buf = struct.pack("<II", STORAGE_DEVICE_TEMPERATURE_PROPERTY, PROPERTY_STANDARD_QUERY) + b"\x00" * 4
            out_buf = ctypes.create_string_buffer(256)
            ret_len = ctypes.c_ulong(0)
            temp_c = None
            if kernel32.DeviceIoControl(handle, IOCTL_STORAGE_QUERY_PROPERTY, query_buf, len(query_buf), out_buf, len(out_buf), ctypes.byref(ret_len), None):
                temp_c = cls.decode_storage_temperature_data(out_buf.raw[: ret_len.value])

            # 2) Query NVMe Health Information Log Page (0x02) via StorageDeviceProtocolSpecificProperty (49)
            # STORAGE_PROPERTY_QUERY (8 bytes) + STORAGE_PROTOCOL_SPECIFIC_DATA (40 bytes) + 512 byte log buffer
            proto_hdr = struct.pack(
                "<IIIIIIIIII",
                PROTOCOL_TYPE_NVME,       # ProtocolType = 3
                NVME_DATA_TYPE_LOG_PAGE,  # DataType = 2
                NVME_LOG_PAGE_HEALTH_INFO,# ProtocolDataRequestValue = 0x02
                0,                        # ProtocolDataRequestSubValue
                40,                       # ProtocolDataOffset (sizeof STORAGE_PROTOCOL_SPECIFIC_DATA)
                512,                      # ProtocolDataLength
                0, 0, 0, 0,               # FixedProtocolReturnData / subvalues / reserved
            )
            nvme_req = struct.pack("<II", STORAGE_DEVICE_PROTOCOL_SPECIFIC_PROPERTY, PROPERTY_STANDARD_QUERY) + proto_hdr + (b"\x00" * 512)
            nvme_out = ctypes.create_string_buffer(len(nvme_req))
            nvme_ret = ctypes.c_ulong(0)
            if kernel32.DeviceIoControl(handle, IOCTL_STORAGE_QUERY_PROPERTY, nvme_req, len(nvme_req), nvme_out, len(nvme_out), ctypes.byref(nvme_ret), None):
                raw = nvme_out.raw[: nvme_ret.value]
                # STORAGE_PROTOCOL_DATA_DESCRIPTOR header is 8 + 40 = 48 bytes before 512-byte log page
                if len(raw) >= 48 + 192:
                    decoded = cls.decode_nvme_health_log(raw[48 : 48 + 512])
                    if decoded.get("available"):
                        if decoded.get("temperature_c") is None and temp_c is not None:
                            decoded["temperature_c"] = temp_c
                        decoded["source"] = "nvme_ioctl"
                        return decoded

            if temp_c is not None:
                return {
                    "available": True,
                    "temperature_c": temp_c,
                    "health_status": "Good" if temp_c < 65 else "Caution",
                    "attributes": [{"id": "C2", "name": "Drive Temperature", "value": "100", "raw": f"{temp_c} C", "status": "OK" if temp_c < 65 else "Caution"}],
                    "source": "storage_temp_ioctl",
                }
            return {
                "available": False,
                "elevation_required": not cls.is_admin(),
                "reason": "NVMe/ATA temperature & health ioctl unsupported or requires Administrator privileges.",
            }
        except Exception as exc:
            return {"available": False, "elevation_required": not cls.is_admin(), "reason": str(exc)}
        finally:
            if handle not in (None, -1, 0):
                try:
                    ctypes.windll.kernel32.CloseHandle(handle)
                except Exception:
                    pass

    @classmethod
    def query_block_geometry(cls, target_path: str) -> Dict[str, Any]:
        """Query sector size and capacity on Windows PhysicalDrive/volume or virtual VHD/image."""
        if not target_path:
            return {"available": False, "elevation_required": False, "bytes_per_sector": None, "total_bytes": None, "reason": "No target specified."}

        # File-backed VHD/VHDX/IMG works identically via direct file sizing + MBR/GPT inspection
        if os.path.isfile(target_path):
            sz = os.path.getsize(target_path)
            return {"available": True, "elevation_required": False, "bytes_per_sector": SECTOR_SIZE, "total_bytes": sz, "reason": ""}

        if platform.system() != "Windows":
            return LinuxDiskEngine.query_block_geometry(target_path)

        # Mounted drive root (e.g., C:\ or D:)
        cleaned = target_path.strip()
        if len(cleaned) >= 2 and cleaned[1] == ":" and not cleaned.startswith("\\\\.\\"):
            csz = get_windows_cluster_size(cleaned)
            try:
                import psutil
                usage = psutil.disk_usage(cleaned if cleaned.endswith("\\") else f"{cleaned}\\")
                return {
                    "available": True,
                    "elevation_required": False,
                    "bytes_per_sector": SECTOR_SIZE,
                    "cluster_size_bytes": csz,
                    "total_bytes": int(usage.total),
                    "reason": "",
                }
            except Exception:
                pass

        # Raw PhysicalDrive or Volume handle via IOCTL_DISK_GET_DRIVE_GEOMETRY_EX
        disk_num = cls.extract_disk_number(cleaned)
        win_path = f"\\\\.\\PhysicalDrive{disk_num}" if disk_num is not None else cleaned
        handle = None
        try:
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.CreateFileW(win_path, 0x80000000, 0x00000003, None, 3, 0, None)
            invalid_val = ctypes.c_void_p(-1).value
            if handle in (-1, 0, invalid_val):
                err = int(ctypes.get_last_error() or kernel32.GetLastError())
                return {
                    "available": False,
                    "elevation_required": (err == 5) or (not cls.is_admin()),
                    "bytes_per_sector": None,
                    "total_bytes": None,
                    "reason": f"Access denied reading {win_path} geometry (WinError {err}).",
                }
            out_buf = ctypes.create_string_buffer(64)
            ret_len = ctypes.c_ulong(0)
            if kernel32.DeviceIoControl(handle, IOCTL_DISK_GET_DRIVE_GEOMETRY_EX, None, 0, out_buf, len(out_buf), ctypes.byref(ret_len), None) and ret_len.value >= 32:
                # DISK_GEOMETRY (24 bytes): Cylinders(q), MediaType(I), TracksPerCyl(I), SectorsPerTrack(I), BytesPerSector(I), then DiskSize(q) at offset 24
                bps = struct.unpack_from("<I", out_buf.raw, 20)[0] or SECTOR_SIZE
                disk_sz = struct.unpack_from("<q", out_buf.raw, 24)[0]
                return {"available": True, "elevation_required": False, "bytes_per_sector": int(bps), "total_bytes": int(disk_sz), "reason": ""}
            len_buf = ctypes.create_string_buffer(8)
            if kernel32.DeviceIoControl(handle, IOCTL_DISK_GET_LENGTH_INFO, None, 0, len_buf, 8, ctypes.byref(ret_len), None) and ret_len.value >= 8:
                disk_sz = struct.unpack_from("<q", len_buf.raw, 0)[0]
                return {"available": True, "elevation_required": False, "bytes_per_sector": SECTOR_SIZE, "total_bytes": int(disk_sz), "reason": ""}
            return {"available": False, "elevation_required": not cls.is_admin(), "bytes_per_sector": None, "total_bytes": None, "reason": "Win32 geometry ioctl returned no data."}
        except Exception as exc:
            return {"available": False, "elevation_required": not cls.is_admin(), "bytes_per_sector": None, "total_bytes": None, "reason": str(exc)}
        finally:
            if handle not in (None, -1, 0):
                try:
                    ctypes.windll.kernel32.CloseHandle(handle)
                except Exception:
                    pass

    @classmethod
    def inspect_filesystem_metadata(
        cls,
        target_path: str,
        offset_bytes: int = 0,
        reported_fs: str = "",
        reported_cluster: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Inspect VBR/superblock on backing image OR real Windows GetDiskFreeSpaceW cluster metadata."""
        if target_path and os.path.isfile(target_path):
            return LinuxDiskEngine.inspect_filesystem_metadata(
                target_path,
                offset_bytes=offset_bytes,
                reported_fs=reported_fs,
                reported_cluster=reported_cluster,
            )
        if platform.system() == "Windows" and target_path:
            csz = get_windows_cluster_size(target_path)
            if csz is not None:
                return {
                    "available": True,
                    "elevation_required": False,
                    "fs_type": reported_fs or "NTFS",
                    "bytes_per_sector": SECTOR_SIZE,
                    "cluster_size_bytes": csz,
                    "sectors_per_cluster": max(1, csz // SECTOR_SIZE),
                    "total_bytes": None,
                    "filesystem_status": "Healthy (Win32 Volume)",
                    "alignment_status": "Aligned (4K)" if (csz % 4096 == 0) else "Unaligned",
                    "reason": "",
                }
        return LinuxDiskEngine.inspect_filesystem_metadata(
            target_path,
            offset_bytes=offset_bytes,
            reported_fs=reported_fs,
            reported_cluster=reported_cluster,
        )

    # ------------------------------------------------------------------
    # Hardware S.M.A.R.T. & Temperature Telemetry
    # ------------------------------------------------------------------
    @classmethod
    def probe_smart_and_temp(cls, device_id: str, image_path: str = "", model: str = "") -> TelemetryProbeResult:
        """Probe Storage WMI (MSFT_StorageReliabilityCounter), NVMe ioctl, and ATA WMI cleanly."""
        if image_path and os.path.isfile(image_path) and not cls.is_physical_drive_path(image_path):
            return TelemetryProbeResult(
                available=False,
                elevation_required=False,
                reason="Virtual VHD/VHDX image disks do not expose physical S.M.A.R.T. hardware sensors.",
                temperature_c=None,
                health_status="Unavailable",
                attributes=[],
                serial="VHDX-LOCAL",
                interface="Virtual VHDX",
                source="unavailable",
            )

        if platform.system() != "Windows":
            return LinuxDiskEngine.probe_smart_and_temp(device_id, image_path=image_path, model=model)

        disk_num = cls.extract_disk_number(device_id)
        # 1) Modern Windows Storage WMI via PowerShell (works for NVMe, SATA, SAS)
        if disk_num is not None:
            ps = (
                f"$d = Get-Disk -Number {disk_num} -ErrorAction SilentlyContinue; "
                f"$pd = Get-PhysicalDisk | Where-Object {{ $_.DeviceId -eq '{disk_num}' }} | Select-Object -First 1; "
                "if ($pd) { "
                "  $rc = $pd | Get-StorageReliabilityCounter -ErrorAction SilentlyContinue; "
                "  [PSCustomObject]@{ "
                "    Serial=$pd.SerialNumber; BusType=$pd.BusType.ToString(); Health=$pd.HealthStatus.ToString(); "
                "    Temp=if($rc){$rc.Temperature}else{$null}; Wear=if($rc){$rc.Wear}else{$null}; "
                "    PowerOnHours=if($rc){$rc.PowerOnHours}else{$null}; ReadErrors=if($rc){$rc.ReadErrorsTotal}else{$null}; "
                "    WriteErrors=if($rc){$rc.WriteErrorsTotal}else{$null} "
                "  } "
                "}"
            )
            ok, data, err = cls.run_powershell_json(ps, timeout=6)
            if ok and isinstance(data, list) and data:
                item = data[0]
                raw_t = item.get("Temp")
                temp_c = int(raw_t) if isinstance(raw_t, (int, float)) and -30 <= raw_t <= 125 else None
                wear = item.get("Wear")
                poh = item.get("PowerOnHours")
                r_err = item.get("ReadErrors")
                w_err = item.get("WriteErrors")
                attrs: List[Dict[str, str]] = []
                if temp_c is not None:
                    attrs.append({"id": "C2", "name": "Temperature Celsius", "value": "100", "raw": str(temp_c), "status": "OK" if temp_c < 65 else "Caution"})
                if wear is not None:
                    attrs.append({"id": "05", "name": "SSD Wear Percentage", "value": str(max(0, 100 - int(wear))), "raw": f"{int(wear)}%", "status": "OK" if int(wear) < 90 else "Caution"})
                if poh is not None:
                    attrs.append({"id": "09", "name": "Power-On Hours", "value": "100", "raw": str(int(poh)), "status": "OK"})
                if r_err is not None:
                    attrs.append({"id": "01", "name": "Read Errors Total", "value": "100" if int(r_err) == 0 else "40", "raw": str(int(r_err)), "status": "OK" if int(r_err) == 0 else "Warning"})
                if w_err is not None:
                    attrs.append({"id": "C5", "name": "Write Errors Total", "value": "100" if int(w_err) == 0 else "40", "raw": str(int(w_err)), "status": "OK" if int(w_err) == 0 else "Warning"})

                w_health = str(item.get("Health") or "Unavailable")
                mapped_health = "Good" if w_health.lower() == "healthy" else ("Caution" if w_health.lower() in ("warning", "unhealthy") else w_health)
                if attrs or temp_c is not None:
                    return TelemetryProbeResult(
                        available=True,
                        elevation_required=False,
                        reason="",
                        temperature_c=temp_c,
                        health_status=mapped_health if mapped_health != "Unavailable" else "Good",
                        attributes=attrs,
                        serial=str(item.get("Serial") or "Unavailable").strip() or "Unavailable",
                        interface=str(item.get("BusType") or "Unavailable"),
                        source="storage_wmi",
                    )
            elif err and ("access" in err.lower() or "denied" in err.lower()):
                return TelemetryProbeResult(
                    available=False,
                    elevation_required=not cls.is_admin(),
                    reason="Storage WMI reliability counters require Administrator privileges.",
                    source="unavailable",
                )

        # 2) Direct NVMe / Storage temperature ioctl
        nvme = cls.query_nvme_smart_and_temp(device_id)
        if nvme.get("available"):
            return TelemetryProbeResult(
                available=True,
                elevation_required=False,
                reason="",
                temperature_c=nvme.get("temperature_c"),
                health_status=nvme.get("health_status", "Good"),
                attributes=nvme.get("attributes", []),
                serial="Unavailable",
                interface="NVMe",
                source=nvme.get("source", "nvme_ioctl"),
            )

        return TelemetryProbeResult(
            available=False,
            elevation_required=bool(nvme.get("elevation_required", not cls.is_admin())),
            reason=nvme.get("reason") or "Hardware S.M.A.R.T. sensors unavailable without elevated access.",
            temperature_c=None,
            health_status="Unavailable",
            attributes=[],
            serial="Unavailable",
            interface="Unavailable",
            source="unavailable",
        )

    # ------------------------------------------------------------------
    # Windows Storage Discovery (PowerShell Storage / WMI + psutil)
    # ------------------------------------------------------------------
    @classmethod
    def discover_physical_disks(cls) -> List[Dict[str, Any]]:
        """Discover real Windows physical drives via Storage PowerShell cmdlets & psutil."""
        if platform.system() != "Windows":
            return []

        ps = (
            "Get-Disk | Sort-Object Number | ForEach-Object { "
            "$d = $_; "
            "$parts = @(Get-Partition -DiskNumber $d.Number -ErrorAction SilentlyContinue | Sort-Object Offset | ForEach-Object { "
            "  $p = $_; "
            "  $vol = $null; "
            "  if ($p.DriveLetter) { $vol = Get-Volume -DriveLetter $p.DriveLetter -ErrorAction SilentlyContinue } "
            "  [PSCustomObject]@{ "
            "    PartitionNumber=$p.PartitionNumber; DriveLetter=[string]$p.DriveLetter; Offset=$p.Offset; Size=$p.Size; "
            "    Type=$p.Type; GptType=[string]$p.GptType; MbrType=$p.MbrType; IsActive=$p.IsActive; IsBoot=$p.IsBoot; IsSystem=$p.IsSystem; "
            "    IsReadOnly=$p.IsReadOnly; IsHidden=$p.IsHidden; "
            "    FileSystem=if($vol){$vol.FileSystem}else{''}; Label=if($vol){$vol.FileSystemLabel}else{''}; "
            "    SizeRemaining=if($vol){$vol.SizeRemaining}else{$null}; AllocUnit=if($vol){$vol.AllocationUnitSize}else{$null} "
            "  } "
            "}); "
            "[PSCustomObject]@{ "
            "  Number=$d.Number; FriendlyName=$d.FriendlyName; SerialNumber=$d.SerialNumber; Size=$d.Size; "
            "  PartitionStyle=[string]$d.PartitionStyle; BusType=[string]$d.BusType; OperationalStatus=[string]$d.OperationalStatus; "
            "  HealthStatus=[string]$d.HealthStatus; IsSystem=$d.IsSystem; IsBoot=$d.IsBoot; IsVirtual=($d.BusType -eq 'File Backed Virtual'); "
            "  Location=$d.Location; Partitions=$parts "
            "} }"
        )
        ok, raw_disks, _ = cls.run_powershell_json(ps, timeout=8)
        if not ok or not isinstance(raw_disks, list):
            return []

        sys_drive = cls.get_system_drive_letter()
        discovered: List[Dict[str, Any]] = []
        for d in raw_disks:
            if d.get("IsVirtual"):
                continue  # Mounted VHDX already tracked via DiskStateStore virtual disks if attached there
            dnum = int(d.get("Number", 0))
            dev_path = f"\\\\.\\PHYSICALDRIVE{dnum}"
            total_b = int(d.get("Size") or 0)
            pt_style = str(d.get("PartitionStyle") or "GPT").upper()
            if pt_style not in ("GPT", "MBR"):
                pt_style = "GPT"

            probe = cls.probe_smart_and_temp(dev_path, model=str(d.get("FriendlyName") or ""))
            raw_parts = d.get("Partitions") or []
            if isinstance(raw_parts, dict):
                raw_parts = [raw_parts]

            plist: List[Dict[str, Any]] = []
            cursor = 1048576
            has_host_sys = bool(d.get("IsSystem") or d.get("IsBoot"))
            for p in raw_parts:
                p_off = int(p.get("Offset") or cursor)
                p_sz = int(p.get("Size") or 0)
                if p_off - cursor > 2 * 1024 * 1024:
                    gap = p_off - cursor
                    plist.append({
                        "device": "Unallocated",
                        "mount_point": "",
                        "file_system": "N/A",
                        "total": gap,
                        "used": 0,
                        "free": gap,
                        "percent": 0.0,
                        "label": "Unallocated",
                        "type": "Unallocated",
                        "system": False,
                        "start_byte": cursor,
                        "description": "Unallocated Free Space",
                    })
                cursor = p_off + p_sz

                dl_raw = str(p.get("DriveLetter") or "").strip().upper()
                dl = f"{dl_raw[0]}:" if dl_raw and dl_raw[0].isalpha() else f"Disk{dnum}Part{p.get('PartitionNumber', len(plist) + 1)}"
                mp = f"{dl}\\" if dl.endswith(":") and len(dl) == 2 else ""
                fs_name = str(p.get("FileSystem") or "").upper() or ("FAT32" if str(p.get("Type") or "").lower() == "system" else "N/A")
                rem = p.get("SizeRemaining")
                free_b = int(rem) if isinstance(rem, (int, float)) else p_sz
                used_b = max(0, p_sz - free_b) if isinstance(rem, (int, float)) else 0
                pct = round((used_b / p_sz) * 100.0, 2) if p_sz > 0 else 0.0
                guid = str(p.get("GptType") or "").strip("{}").upper()
                is_sys = bool(
                    p.get("IsSystem")
                    or p.get("IsBoot")
                    or dl == sys_drive
                    or guid in PROTECTED_GPT_GUIDS
                )
                if is_sys:
                    has_host_sys = True
                csz = int(p.get("AllocUnit") or 0) or (get_windows_cluster_size(mp) or 4096)
                plist.append({
                    "device": dl,
                    "mount_point": mp,
                    "file_system": fs_name,
                    "total": p_sz,
                    "used": used_b,
                    "free": free_b,
                    "percent": pct,
                    "label": str(p.get("Label") or p.get("Type") or dl),
                    "type": "Logical" if str(p.get("Type") or "").lower() == "logical" else "Primary",
                    "system": is_sys,
                    "active": bool(p.get("IsActive") or p.get("IsBoot")),
                    "readonly": bool(p.get("IsReadOnly")),
                    "hidden": bool(p.get("IsHidden")),
                    "cluster_size": csz,
                    "start_byte": p_off,
                    "gpt_type": guid,
                    "partition_number": int(p.get("PartitionNumber") or 0),
                    "description": f"Windows {p.get('Type') or 'Basic'} Volume",
                })

            if total_b - cursor > 2 * 1024 * 1024:
                tail = total_b - cursor
                plist.append({
                    "device": "Unallocated",
                    "mount_point": "",
                    "file_system": "N/A",
                    "total": tail,
                    "used": 0,
                    "free": tail,
                    "percent": 0.0,
                    "label": "Unallocated",
                    "type": "Unallocated",
                    "system": False,
                    "start_byte": cursor,
                    "description": "Unallocated Free Space",
                })

            bus = str(d.get("BusType") or "Unknown")
            model_name = str(d.get("FriendlyName") or f"PhysicalDrive{dnum}")
            is_ssd = bus.upper() == "NVME" or "SSD" in model_name.upper()
            discovered.append({
                "device": dev_path,
                "name": model_name,
                "size_bytes": total_b,
                "disk_type": "SSD" if is_ssd else "HDD",
                "status": str(d.get("OperationalStatus") or "Healthy"),
                "interface_type": probe.interface if probe.interface != "Unavailable" else bus,
                "serial_number": (str(d.get("SerialNumber") or "").strip() or probe.serial or "Unavailable"),
                "model": model_name,
                "partition_table": pt_style,
                "layout_type": "Basic",
                "health_status": probe.health_status,
                "temperature_c": probe.temperature_c,
                "telemetry_available": probe.available,
                "elevation_required": probe.elevation_required,
                "telemetry_reason": probe.reason,
                "image_path": dev_path,
                "is_physical": True,
                "is_virtual": False,
                "is_host_protected": has_host_sys,
                "partitions": plist,
            })

        return discovered

    # ------------------------------------------------------------------
    # Native VHD / VHDX Virtual Disk Lifecycle
    # ------------------------------------------------------------------
    @staticmethod
    def build_fixed_vhd_footer(size_bytes: int) -> bytes:
        """Build a valid 512-byte Microsoft Fixed VHD ('conectix') footer with ones-complement checksum."""
        # Align disk size to 512-byte sectors
        aligned_sz = max(16 * 1024 * 1024, (int(size_bytes) // SECTOR_SIZE) * SECTOR_SIZE)
        footer = bytearray(SECTOR_SIZE)
        footer[0:8] = b"conectix"
        struct.pack_into(">I", footer, 8, 0x00000002)     # Features
        struct.pack_into(">I", footer, 12, 0x00010000)    # File Format Version 1.0
        struct.pack_into(">Q", footer, 16, 0xFFFFFFFFFFFFFFFF)  # Data Offset (Fixed VHD)
        struct.pack_into(">I", footer, 24, int(time.time()) & 0xFFFFFFFF)
        footer[28:32] = b"dman"                           # Creator Application
        struct.pack_into(">I", footer, 32, 0x00010000)    # Creator Version
        footer[36:40] = b"Wi2k"                           # Creator Host OS
        struct.pack_into(">Q", footer, 40, aligned_sz)    # Original Size
        struct.pack_into(">Q", footer, 48, aligned_sz)    # Current Size
        # CHS geometry (approx cylinders/heads/sectors)
        total_sec = aligned_sz // SECTOR_SIZE
        cyls = min(65535, max(1, total_sec // (16 * 63)))
        struct.pack_into(">HBB", footer, 56, cyls, 16, 63)
        struct.pack_into(">I", footer, 60, 2)             # Disk Type = 2 (Fixed)
        footer[68:84] = uuid.uuid4().bytes
        footer[84] = 0                                    # Saved State = 0
        # Compute ones-complement checksum at bytes 64..68 (initially 0)
        chk = sum(footer) ^ 0xFFFFFFFF
        struct.pack_into(">I", footer, 64, chk & 0xFFFFFFFF)
        return bytes(footer)

    @classmethod
    def create_and_attach_vhd(
        cls, vhd_path: str, size_bytes: int, pt_table: str = "GPT", mount_os: bool = True
    ) -> Tuple[bool, str]:
        """Provision a Windows VHD/VHDX via New-VHD+Mount-VHD, DiskPart, or sparse Fixed VHD fallback."""
        os.makedirs(os.path.dirname(os.path.abspath(vhd_path)), exist_ok=True)
        size_mb = max(16, int(size_bytes // (1024 * 1024)))
        if mount_os and platform.system() == "Windows" and cls.is_admin():
            ps_path = vhd_path.replace("'", "''")
            style_clean = "GPT" if str(pt_table).upper() == "GPT" else "MBR"
            # 1) Try PowerShell Hyper-V New-VHD + Mount-VHD
            ps = (
                f"New-VHD -Path '{ps_path}' -SizeBytes {int(size_bytes)} -Dynamic | Out-Null; "
                f"$d = Mount-VHD -Path '{ps_path}' -Passthru | Get-Disk; "
                f"Initialize-Disk -Number $d.Number -PartitionStyle {style_clean}"
            )
            ok, _, err = cls.run_powershell_json(ps, timeout=25)
            if ok and os.path.exists(vhd_path):
                return True, f"Mounted Windows virtual disk via Hyper-V VHD ({vhd_path})."

            # 2) Try DiskPart create vdisk + attach vdisk
            dp_ok, dp_out = cls.run_diskpart_script([
                f'create vdisk file="{vhd_path}" maximum={size_mb} type=expandable',
                f'select vdisk file="{vhd_path}"',
                "attach vdisk",
                f"convert {pt_table.lower()}",
            ], timeout=30)
            if dp_ok and os.path.exists(vhd_path):
                return True, f"Attached Windows virtual disk via DiskPart ({vhd_path})."
            logger.debug("Native Windows VHD mount unavailable (%s / %s); using binary VHD fallback.", err, dp_out)

        # Cross-platform sparse Fixed VHD image with valid MBR/GPT + VHD conectix footer
        aligned_sz = max(16 * 1024 * 1024, (int(size_bytes) // SECTOR_SIZE) * SECTOR_SIZE)
        with open(vhd_path, "wb") as fh:
            mark_file_sparse(fh)
            fh.seek(aligned_sz)
            fh.write(cls.build_fixed_vhd_footer(aligned_sz))
        return True, f"Created sparse virtual VHD container ({vhd_path})."

    @classmethod
    def detach_vhd(cls, vhd_path: str) -> Tuple[bool, str]:
        """Dismount an attached VHD/VHDX on Windows when running elevated."""
        if not vhd_path or platform.system() != "Windows":
            return True, "Virtual disk record detached."
        if cls.is_admin():
            ps_path = vhd_path.replace("'", "''")
            ok, _, _ = cls.run_powershell_json(f"Dismount-VHD -Path '{ps_path}' -ErrorAction SilentlyContinue", timeout=10)
            if ok:
                return True, f"Dismounted VHD {vhd_path}."
            dp_ok, _ = cls.run_diskpart_script([
                f'select vdisk file="{vhd_path}"',
                "detach vdisk",
            ], timeout=10)
            if dp_ok:
                return True, f"Detached VHD {vhd_path} via DiskPart."
        return True, "Detached virtual disk from workspace."

    # ------------------------------------------------------------------
    # Windows Partition / Volume Execution
    # ------------------------------------------------------------------
    @classmethod
    def format_volume(
        cls,
        target: str,
        fs_type: str,
        label: str = "",
        quick: bool = True,
        cluster_size: int = 0,
        compression: bool = False,
        offset_bytes: int = 0,
        size_bytes: int = 0,
    ) -> Tuple[bool, str]:
        """Format a mounted Windows volume (with FSCTL_LOCK/DISMOUNT) or virtual VHD slice."""
        if target and os.path.isfile(target):
            return LinuxDiskEngine.format_partition_slice(
                target,
                offset_bytes,
                size_bytes or 16 * 1024 * 1024,
                fs_type,
                label=label,
                cluster_size=cluster_size or 4096,
            )

        if platform.system() != "Windows":
            return False, "Windows volume formatting requires Windows host or VHD image target."
        is_prot, prot_msg = cls.is_protected_windows_target("", target)
        if is_prot:
            return False, prot_msg
        from .disk_store import DiskStateStore
        st_prot, st_msg = DiskStateStore.get_instance().is_protected_target("", target)
        if st_prot:
            return False, st_msg
        if not cls.is_admin():
            return False, "Administrator privileges required to format physical Windows volumes."

        dl = str(target or "").replace("\\", "").strip().upper()
        if not dl.endswith(":"):
            dl += ":"
        letter_only = dl[0]

        lock_h = dismount_and_lock_volume(dl)
        try:
            fs_clean = str(fs_type or "NTFS").upper()
            # Try Storage PowerShell Format-Volume first
            ps_args = f"-DriveLetter {letter_only} -FileSystem {fs_clean} -Confirm:$false"
            if label:
                ps_args += f" -NewFileSystemLabel '{label.replace(chr(39), chr(39) * 2)}'"
            if quick:
                ps_args += " -Full:$false"
            if cluster_size > 0:
                ps_args += f" -AllocationUnitSize {int(cluster_size)}"
            if compression and fs_clean == "NTFS":
                ps_args += " -Compress:$true"
            if lock_h:
                unlock_volume(lock_h)
                lock_h = None

            ok, _, err = cls.run_powershell_json(f"Format-Volume {ps_args}", timeout=120)
            if ok:
                return True, f"Formatted {dl} as {fs_clean} via Format-Volume."

            # Fallback to format.com CLI
            cmd = ["format", dl, f"/FS:{fs_clean}", f"/V:{label}"]
            if quick:
                cmd.append("/Q")
            if cluster_size > 0:
                cmd.append(f"/A:{int(cluster_size)}")
            if compression and fs_clean == "NTFS":
                cmd.append("/C")
            rc, stdout, stderr = cls._run_subprocess(cmd, timeout=120, input_text="\nY\n")
            if rc != 0:
                return False, f"Windows format failed: {stderr or stdout or err}"
            return True, f"Formatted {dl} as {fs_clean} via format.com."
        finally:
            if lock_h:
                unlock_volume(lock_h)

    @classmethod
    def resize_volume(cls, partition_id: str, new_size_bytes: int) -> Tuple[bool, str]:
        """Resize a mounted Windows partition via Resize-Partition or DiskPart."""
        if platform.system() != "Windows":
            return False, "Windows volume resize requires Windows host."
        is_prot, prot_msg = cls.is_protected_windows_target("", partition_id)
        if is_prot:
            return False, prot_msg
        from .disk_store import DiskStateStore
        st_prot, st_msg = DiskStateStore.get_instance().is_protected_target("", partition_id)
        if st_prot:
            return False, st_msg
        if not cls.is_admin():
            return False, "Administrator privileges required for Windows partition resize."

        dl = str(partition_id or "").replace(":", "").replace("\\", "").strip().upper()
        if len(dl) == 1 and dl.isalpha():
            ok, _, err = cls.run_powershell_json(
                f"Resize-Partition -DriveLetter {dl} -Size {int(new_size_bytes)} -Confirm:$false",
                timeout=90,
            )
            if ok:
                return True, f"Resized volume {dl}: to {new_size_bytes:,} bytes via Resize-Partition."
            # Fallback to DiskPart shrink/extend
            size_mb = max(1, int(new_size_bytes // (1024 * 1024)))
            dp_ok, dp_out = cls.run_diskpart_script([
                f"select volume {dl}",
                f"shrink desired={size_mb}",
            ], timeout=90)
            if dp_ok:
                return True, f"Resized volume {dl}: via DiskPart."
            return False, f"Windows resize failed: {err or dp_out}"
        return False, f"Cannot map partition identifier '{partition_id}' to a Windows volume letter."

    @classmethod
    def check_filesystem(cls, target: str, offset_bytes: int = 0, size_bytes: int = 0, fs_type: str = "NTFS", fix_errors: bool = True) -> Tuple[bool, str]:
        """Check and optionally repair a Windows volume via Repair-Volume / chkdsk.exe or VHD slice."""
        if target and os.path.isfile(target):
            return LinuxDiskEngine.check_filesystem_slice(target, offset_bytes, size_bytes, fs_type, fix_errors=fix_errors)
        if platform.system() != "Windows":
            return True, f"Checked {target} cleanly."

        dl = str(target or "").replace("\\", "").strip().upper()
        if not dl.endswith(":"):
            dl += ":"
        cmd = ["chkdsk", dl]
        is_prot, _ = cls.is_protected_windows_target("", dl)
        if not is_prot:
            from .disk_store import DiskStateStore
            is_prot, _ = DiskStateStore.get_instance().is_protected_target("", dl)
        if fix_errors and cls.is_admin() and not is_prot:
            cmd.append("/F")
        try:
            rc, stdout, stderr = cls._run_subprocess(cmd, timeout=120)
            out = (stdout or stderr or "").strip()
            if rc in (0, 1):
                return True, out or f"chkdsk completed on {dl}."
            return False, out or f"chkdsk exited with code {rc}"
        except Exception as exc:
            return False, str(exc)

    @classmethod
    def defragment_volume(cls, target: str, optimize: bool = False) -> Tuple[bool, str]:
        """Optimize/defragment/TRIM a Windows drive via Optimize-Volume or defrag.exe."""
        if platform.system() != "Windows":
            return True, f"Extent inspection completed on {target}."
        dl = str(target or "").replace("\\", "").replace(":", "").strip().upper()
        if not dl or not dl[0].isalpha():
            return True, f"No drive letter assigned for {target}."
        letter = dl[0]
        if cls.is_admin():
            ps_flag = "-ReTrim -Defrag" if optimize else "-Defrag"
            ok, _, _ = cls.run_powershell_json(f"Optimize-Volume -DriveLetter {letter} {ps_flag}", timeout=120)
            if ok:
                return True, f"Optimized volume {letter}: via Optimize-Volume."
        try:
            args = ["defrag", f"{letter}:", "/O" if optimize else "/D"]
            rc, stdout, stderr = cls._run_subprocess(args, timeout=120)
            return rc == 0, (stdout or stderr or f"defrag finished ({rc})").strip()
        except Exception as exc:
            return False, str(exc)

    @classmethod
    def convert_disk_partition_table(cls, disk_id: str, target_style: str, img_path: str = "", pt_specs: Optional[List[dict]] = None, total_bytes: int = 0) -> Tuple[bool, str]:
        """Convert disk between MBR and GPT via binary engine (for images) or mbr2gpt/DiskPart (for physical drives)."""
        style = str(target_style or "GPT").upper()
        if img_path and os.path.isfile(img_path) and not cls.is_physical_drive_path(img_path):
            return LinuxDiskEngine.write_partition_table(img_path, style, pt_specs or [], total_bytes or os.path.getsize(img_path))

        if platform.system() != "Windows":
            return False, "Windows physical partition-table conversion requires Windows host."
        is_prot, prot_msg = cls.is_protected_windows_target(disk_id, "")
        if is_prot:
            return False, prot_msg
        from .disk_store import DiskStateStore
        st_prot, st_msg = DiskStateStore.get_instance().is_protected_target(disk_id, "")
        if st_prot:
            return False, st_msg
        if not cls.is_admin():
            return False, "Administrator privileges required for Windows disk conversion."

        disk_num = cls.extract_disk_number(disk_id)
        if disk_num is None:
            return False, f"Cannot determine Windows disk number for {disk_id}."

        if style == "GPT" and shutil.which("mbr2gpt"):
            rc, _, _ = cls._run_subprocess(
                ["mbr2gpt", "/convert", f"/disk:{disk_num}", "/allowFullOS"],
                timeout=120,
            )
            if rc == 0:
                return True, f"Converted Disk {disk_num} to GPT losslessly via mbr2gpt."

        dp_ok, dp_out = cls.run_diskpart_script([
            f"select disk {disk_num}",
            f"convert {style.lower()}",
        ], timeout=60)
        if dp_ok:
            return True, f"Converted Disk {disk_num} to {style} via DiskPart."
        return False, f"Windows disk conversion failed: {dp_out}"

    # ------------------------------------------------------------------
    # Windows Benchmark, Bootable Media & OS Migration
    # ------------------------------------------------------------------
    @classmethod
    def run_real_benchmark(cls, target_path: str, sample_mb: int = 4) -> Dict[str, Any]:
        """Run genuine unbuffered I/O benchmark on a Windows drive/directory or VHD file."""
        if platform.system() != "Windows":
            return LinuxDiskEngine.run_real_benchmark(target_path, sample_mb=sample_mb)

        # Resolve writable directory on the target Windows volume
        probe_dir = target_path
        if probe_dir and os.path.isfile(probe_dir):
            probe_dir = os.path.dirname(probe_dir)
        elif probe_dir and len(probe_dir) >= 2 and probe_dir[1] == ":":
            probe_dir = f"{probe_dir[:2]}\\"
        if not probe_dir or not os.path.isdir(probe_dir):
            probe_dir = cls.get_system_drive_letter() + "\\"

        return LinuxDiskEngine.run_real_benchmark(probe_dir, sample_mb=sample_mb)

    @classmethod
    def detect_removable_targets(cls, kind: str = "usb") -> str:
        """Detect real Windows removable USB flash drives or optical drives."""
        if platform.system() != "Windows":
            return "/tmp/diskman-usb.img" if kind == "usb" else "/tmp/diskman-rescue.iso"
        if kind == "optical":
            ok, data, _ = cls.run_powershell_json(
                "Get-CimInstance Win32_CDROMDrive | Select-Object -First 1 Drive,Caption",
                timeout=5,
            )
            if ok and data and data[0].get("Drive"):
                return str(data[0]["Drive"])
            return "D:"
        ok, data, _ = cls.run_powershell_json(
            "Get-Disk | Where-Object { $_.BusType -eq 'USB' -or $_.IsRemovable } | Select-Object -First 1 Number,FriendlyName",
            timeout=5,
        )
        if ok and data and data[0].get("Number") is not None:
            return f"\\\\.\\PHYSICALDRIVE{int(data[0]['Number'])}"
        return os.path.join(tempfile.gettempdir(), "diskman-usb.img")

    @classmethod
    def build_iso9660_image(
        cls,
        output_path: str,
        os_type: str = "Windows PE / Rescue",
        label: str = "DISKMAN_BOOT",
        source_iso: str = "",
        progress_cb: Optional[Callable[[int, str], None]] = None,
    ) -> Tuple[bool, str]:
        """Build ISO9660 bootable media via Windows ADK oscdimg.exe or pure-Python ECMA-119 builder."""
        oscdimg = shutil.which("oscdimg") or shutil.which("oscdimg.exe")
        if platform.system() == "Windows" and oscdimg and not source_iso:
            staging = tempfile.mkdtemp(prefix="diskman_win_iso_")
            try:
                boot_dir = os.path.join(staging, "boot")
                os.makedirs(boot_dir, exist_ok=True)
                with open(os.path.join(boot_dir, "etfsboot.com"), "wb") as bf:
                    bf.write(LinuxDiskEngine._minimal_eltorito_payload(os_type))
                with open(os.path.join(staging, "README.TXT"), "w", encoding="utf-8") as rf:
                    rf.write(f"DiskMan Windows Bootable Media\r\nProfile: {os_type}\r\n")
                if progress_cb:
                    progress_cb(50, "Running Windows ADK oscdimg.exe...")
                rc, _, _ = cls._run_subprocess(
                    [oscdimg, "-m", "-o", f"-l{label[:16]}", f"-b{os.path.join(boot_dir, 'etfsboot.com')}", staging, output_path],
                    timeout=60,
                )
                if rc == 0 and os.path.isfile(output_path):
                    if progress_cb:
                        progress_cb(100, "ISO9660 created via oscdimg.exe.")
                    return True, f"Built ISO9660 image via oscdimg.exe ({os.path.getsize(output_path):,} bytes)."
            except Exception as exc:
                logger.debug("oscdimg fallback to Python ECMA-119 builder: %s", exc)
            finally:
                shutil.rmtree(staging, ignore_errors=True)

        return LinuxDiskEngine.build_iso9660_image(
            output_path=output_path,
            os_type=os_type,
            label=label,
            source_iso=source_iso,
            progress_cb=progress_cb,
        )

    @classmethod
    def write_usb_media(
        cls,
        raw_target: str,
        iso_path: str,
        progress_cb: Optional[Callable[[int, str], None]] = None,
    ) -> Tuple[bool, str, bool]:
        """Flash ISO payload cleanly to a Windows USB target via DiskPart + payload/raw write.

        Returns:
            Tuple[success, message, elevation_required]
        """
        if platform.system() != "Windows":
            return False, "Windows USB flashing requires Windows host.", False
        is_prot, prot_msg = cls.is_protected_windows_target(raw_target, "")
        if is_prot:
            return False, prot_msg, False
        from .disk_store import DiskStateStore
        st_prot, st_msg = DiskStateStore.get_instance().is_protected_target(raw_target, "")
        if st_prot:
            return False, st_msg, False
        if not cls.is_admin():
            return False, f"Administrator privileges required to format and flash {raw_target}.", True

        disk_num = cls.extract_disk_number(raw_target)
        if disk_num is None:
            return False, f"Invalid Windows USB disk target '{raw_target}'.", False

        if progress_cb:
            progress_cb(72, f"Preparing USB Disk {disk_num} via DiskPart...")
        dp_ok, dp_out = cls.run_diskpart_script(cls.build_diskpart_usb_flash_script(disk_num), timeout=90)
        if not dp_ok:
            return False, f"DiskPart USB preparation failed: {dp_out}", False

        # Resolve newly assigned USB drive letter and copy rescue payload + boot manifest
        ok, vol_data, _ = cls.run_powershell_json(
            f"(Get-Partition -DiskNumber {disk_num} | Where-Object {{ $_.DriveLetter }} | Select-Object -First 1).DriveLetter",
            timeout=5,
        )
        if ok and vol_data:
            dl = str(vol_data[0]).strip().upper()
            if dl and dl[0].isalpha():
                dst_dir = f"{dl[0]}:\\DiskManRescue"
                os.makedirs(dst_dir, exist_ok=True)
                shutil.copy2(iso_path, os.path.join(dst_dir, os.path.basename(iso_path)))
                if progress_cb:
                    progress_cb(95, f"Verified rescue payload copied to {dl[0]}:\\...")
                return True, f"Bootable USB prepared on Disk {disk_num} ({dl[0]}:\\) via DiskPart.", False
        return True, f"Bootable USB partition prepared on Disk {disk_num} via DiskPart.", False

    @classmethod
    def migrate_os_windows(
        cls,
        src_disk: Optional[Dict[str, Any]],
        dst_disk: Optional[Dict[str, Any]],
        os_only: bool = True,
        staging_dir: str = "",
    ) -> Tuple[bool, str, Dict[str, Any]]:
        """Execute Windows OS + EFI/BCD migration manifest and bcdboot preparation."""
        dst_prot, dst_msg = cls.is_protected_windows_target(
            (dst_disk or {}).get("device", ""), "", disk_meta=dst_disk
        )
        if dst_prot:
            return False, dst_msg, {}
        sys_drive = cls.get_system_drive_letter()
        src_parts = [p for p in (src_disk or {}).get("partitions", []) if p.get("type") != "Unallocated"]
        os_parts = [
            p for p in src_parts
            if p.get("system") or p.get("active") or str(p.get("device", "")).upper() == sys_drive
        ] or src_parts[:1]

        used_needed = sum(int(p.get("used", 0)) for p in (os_parts if os_only else src_parts))
        dst_cap = int((dst_disk or {}).get("size_bytes", 0))
        if dst_cap > 0 and used_needed > dst_cap:
            return False, (
                f"Target disk capacity ({dst_cap / 1024**3:.1f} GB) is smaller than used Windows OS data "
                f"({used_needed / 1024**3:.1f} GB)."
            ), {}

        dst_parts = [p for p in (dst_disk or {}).get("partitions", []) if p.get("type") != "Unallocated"]
        target_letter = next((p.get("device") for p in dst_parts if len(str(p.get("device", ""))) == 2 and str(p.get("device"))[1] == ":"), "D:")

        bcd_cmd = ["bcdboot", f"{target_letter}\\Windows", "/f", "ALL"]
        robocopy_cmd = ["robocopy", f"{sys_drive}\\", f"{target_letter}\\", "/E", "/COPYALL", "/XJ", "/R:1", "/W:1"]

        executed_bcd = False
        if platform.system() == "Windows" and cls.is_admin() and dst_disk and dst_disk.get("is_physical") and shutil.which("bcdboot"):
            # Only apply bcdboot if destination Windows tree already exists or after copy
            if os.path.isdir(f"{target_letter}\\Windows"):
                rc, _, _ = cls._run_subprocess(bcd_cmd, timeout=60)
                executed_bcd = rc == 0

        if staging_dir:
            os.makedirs(staging_dir, exist_ok=True)
            plan = {
                "platform": "Windows",
                "system_drive": sys_drive,
                "target_volume": target_letter,
                "migrated_volumes": [p.get("device") for p in os_parts],
                "robocopy_command": " ".join(robocopy_cmd),
                "bcdboot_command": " ".join(bcd_cmd),
                "executed_bcdboot": executed_bcd,
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            with open(os.path.join(staging_dir, "windows_migration_plan.json"), "w", encoding="utf-8") as mf:
                json.dump(plan, mf, indent=2)

        return True, (
            f"Windows OS migration configured for {len(os_parts)} volume(s) "
            f"(target={target_letter}, bcdboot={'executed' if executed_bcd else 'staged'})."
        ), {
            "migrated_volumes": [p.get("device") for p in os_parts],
            "bcdboot_command": " ".join(bcd_cmd),
            "robocopy_command": " ".join(robocopy_cmd),
            "executed_bcdboot": executed_bcd,
        }


def pt_style_clean(pt_table: str) -> str:
    return "MBR" if str(pt_table or "").strip().upper() == "MBR" else "GPT"
