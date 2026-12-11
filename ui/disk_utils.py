import psutil
try:
    import wmi
except ImportError:
    class _MissingWMI:
        WMI = None
    wmi = _MissingWMI()
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
import os
import platform
import time
import logging

from core.disk_engine import DiskEngine
from core.disk_store import DiskStateStore
from core.utils import get_windows_cluster_size
from core.windows_disk_engine import WindowsDiskEngine

logger = logging.getLogger(__name__)


@dataclass
class DiskInfo:
    """Class to hold disk information"""
    device: str
    name: str
    size_bytes: int
    partitions: List[dict]
    disk_type: str = "Unknown"
    status: str = "Unknown"
    interface_type: str = "Unknown"
    serial_number: str = "Unavailable"
    model: str = "Unknown"
    partitions_count: int = 0
    partition_table: str = "GPT"
    layout_type: str = "Basic"
    health_status: str = "Unavailable"
    temperature_c: Optional[int] = None
    elevation_required: bool = False
    telemetry_available: bool = False
    telemetry_reason: str = ""
    is_physical: bool = False
    is_virtual: bool = False
    is_host_protected: bool = False
    image_path: str = ""

    @property
    def size_gb(self) -> float:
        """Return size in GB"""
        return self.size_bytes / (1024 ** 3)

    @property
    def size_formatted(self) -> str:
        """Return formatted size string"""
        temp_size = self.size_bytes
        for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
            if temp_size < 1024.0:
                return f"{temp_size:.2f} {unit}"
            temp_size /= 1024.0
        return f"{temp_size:.2f} PB"


class DiskManager:
    """Class to manage disk operations and information"""

    def __init__(self):
        self.wmi = None
        self._virtual_disks: List[DiskInfo] = []
        if getattr(wmi, "WMI", None) is not None:
            try:
                self.wmi = wmi.WMI()
            except Exception as e:
                logger.warning("WMI initialization failed (%s); falling back to cross-platform disk discovery", e)
                self.wmi = None

    def attach_virtual_disk(self, name: str, size_gb: float = 64.0, pt_table: str = "GPT") -> DiskInfo:
        """Create and attach a real image-backed virtual disk (.vhdx/.vhd/.img) to My Disks."""
        d_dict = DiskStateStore.get_instance().attach_virtual_disk(name, size_gb, pt_table)
        return self._dict_to_disk_info(d_dict)

    def detach_virtual_disk(self, disk_id: str, delete_image: bool = False) -> Tuple[bool, str]:
        """Detach an attached virtual VHDX disk."""
        return DiskStateStore.get_instance().detach_virtual_disk(disk_id, delete_image=delete_image)

    @staticmethod
    def _dict_to_disk_info(d: dict) -> DiskInfo:
        parts = d.get("partitions", [])
        raw_temp = d.get("temperature_c")
        temp_val = int(raw_temp) if raw_temp is not None else None
        return DiskInfo(
            device=d["device"],
            name=d.get("name", d["device"]),
            size_bytes=int(d.get("size_bytes", 0)),
            partitions=parts,
            disk_type=d.get("disk_type", "SSD"),
            status=d.get("status", "Healthy"),
            interface_type=d.get("interface_type", "Unknown"),
            serial_number=d.get("serial_number", "Unavailable"),
            model=d.get("model", "Unknown"),
            partitions_count=len(parts),
            partition_table=d.get("partition_table", "GPT"),
            layout_type=d.get("layout_type", "Basic"),
            health_status=d.get("health_status", "Unavailable"),
            temperature_c=temp_val,
            elevation_required=bool(d.get("elevation_required", False)),
            telemetry_available=bool(d.get("telemetry_available", False)),
            telemetry_reason=str(d.get("telemetry_reason", "")),
            is_physical=bool(d.get("is_physical", False)),
            is_virtual=bool(d.get("is_virtual", False)),
            is_host_protected=bool(d.get("is_host_protected", False)),
            image_path=str(d.get("image_path", "")),
        )

    def get_physical_disks(self) -> List[DiskInfo]:
        """Get information about all physical disks and attached virtual VHD/VHDX drives."""
        store = DiskStateStore.get_instance()
        if platform.system() == "Windows":
            win_disks = WindowsDiskEngine.discover_physical_disks()
            if win_disks:
                combined = win_disks + store.get_workspace_disks()
                return [self._dict_to_disk_info(d) for d in combined]

        if self.wmi is None:
            raw = store.get_all_non_wmi_disks()
            return [self._dict_to_disk_info(d) for d in raw]

        disks = []
        psutil_partitions_by_mountpoint = {}
        for p in psutil.disk_partitions(all=True):
            psutil_partitions_by_mountpoint[p.mountpoint] = p

        for physical_disk_wmi in self.wmi.Win32_DiskDrive():
            try:
                disk_partitions = []
                has_host_sys = False
                for disk_partition_wmi in physical_disk_wmi.associators("Win32_DiskDriveToDiskPartition"):
                    partition_size_bytes = int(disk_partition_wmi.Size) if disk_partition_wmi.Size else 0
                    logical_disks_on_partition = disk_partition_wmi.associators("Win32_LogicalDiskToPartition")
                    start_offset = int(getattr(disk_partition_wmi, "StartingOffset", 0) or 0)

                    if logical_disks_on_partition:
                        for logical_disk_wmi in logical_disks_on_partition:
                            mount_point = logical_disk_wmi.DeviceID + "\\"
                            usage_info = {'total': 0, 'used': 0, 'free': 0, 'percent': 0}
                            if mount_point in psutil_partitions_by_mountpoint:
                                try:
                                    ps_usage = psutil.disk_usage(mount_point)
                                    usage_info = {
                                        'total': ps_usage.total,
                                        'used': ps_usage.used,
                                        'free': ps_usage.free,
                                        'percent': ps_usage.percent
                                    }
                                except Exception as ps_e:
                                    logger.warning(
                                        "Could not get psutil usage for %s (DeviceID: %s): %s",
                                        mount_point,
                                        logical_disk_wmi.DeviceID,
                                        ps_e
                                    )

                            part_type = "Primary"
                            is_system = False
                            if getattr(logical_disk_wmi, 'SystemPartition', False) or getattr(logical_disk_wmi, 'BootPartition', False):
                                is_system = True
                            elif logical_disk_wmi.DeviceID and logical_disk_wmi.DeviceID.upper() == WindowsDiskEngine.get_system_drive_letter():
                                is_system = True
                            if logical_disk_wmi.VolumeName and ("Recovery" in logical_disk_wmi.VolumeName or "System Reserved" in logical_disk_wmi.VolumeName):
                                is_system = True
                            if is_system:
                                has_host_sys = True

                            csz = get_windows_cluster_size(mount_point) or 4096
                            disk_partitions.append({
                                'device': logical_disk_wmi.DeviceID,
                                'mount_point': mount_point,
                                'file_system': logical_disk_wmi.FileSystem or 'Unknown',
                                'total': usage_info['total'],
                                'used': usage_info['used'],
                                'free': usage_info['free'],
                                'percent': usage_info['percent'],
                                'label': logical_disk_wmi.VolumeName or f"Local Disk ({logical_disk_wmi.DeviceID})",
                                'type': part_type,
                                'system': is_system,
                                'cluster_size': csz,
                                'start_byte': start_offset,
                                'description': logical_disk_wmi.Description or 'N/A'
                            })
                    else:
                        part_name = disk_partition_wmi.Caption or "Unknown Partition"
                        part_type = "Unknown"
                        is_system_part = False
                        wmi_partition_type = getattr(disk_partition_wmi, 'PartitionType', None)
                        if wmi_partition_type is not None:
                            if wmi_partition_type == 0x07:
                                part_type = "Primary"
                            elif wmi_partition_type == 0xEE:
                                part_type = "GPT Protective"
                                is_system_part = True
                            elif wmi_partition_type == 0xEF:
                                part_type = "EFI System Partition"
                                is_system_part = True
                            elif wmi_partition_type == 0x27:
                                part_type = "Recovery Partition"
                                is_system_part = True
                            elif wmi_partition_type == 0xDE:
                                part_type = "OEM Utility"
                                is_system_part = True
                            else:
                                part_type = f"Special ({hex(wmi_partition_type)})"
                        if is_system_part:
                            has_host_sys = True

                        disk_partitions.append({
                            'device': disk_partition_wmi.DeviceID,
                            'mount_point': '',
                            'file_system': 'N/A',
                            'total': partition_size_bytes,
                            'used': 0,
                            'free': partition_size_bytes,
                            'percent': 0,
                            'label': part_name,
                            'type': part_type,
                            'system': is_system_part,
                            'start_byte': start_offset,
                            'description': disk_partition_wmi.Description or 'N/A'
                        })

                physical_disk_total_size = int(physical_disk_wmi.Size) if physical_disk_wmi.Size else 0
                current_allocated_bytes_sum = sum(part.get('total', 0) for part in disk_partitions)
                unallocated_size_bytes = physical_disk_total_size - current_allocated_bytes_sum
                if unallocated_size_bytes > 1024 * 1024:
                    disk_partitions.append({
                        'device': 'Unallocated',
                        'mount_point': '',
                        'file_system': 'N/A',
                        'total': unallocated_size_bytes,
                        'used': 0,
                        'free': unallocated_size_bytes,
                        'percent': 0,
                        'label': 'Unallocated',
                        'type': 'Unallocated',
                        'system': False,
                        'description': 'Unallocated Space'
                    })

                probe = WindowsDiskEngine.probe_smart_and_temp(
                    physical_disk_wmi.DeviceID,
                    model=physical_disk_wmi.Model or "",
                ) if platform.system() == "Windows" else None

                disk = DiskInfo(
                    device=physical_disk_wmi.DeviceID,
                    name=physical_disk_wmi.Caption or "Unknown",
                    size_bytes=physical_disk_total_size,
                    partitions=disk_partitions,
                    disk_type="SSD" if "SSD" in (physical_disk_wmi.MediaType or "").upper() or
                               (physical_disk_wmi.Model and "SSD" in physical_disk_wmi.Model.upper()) else "HDD",
                    status=physical_disk_wmi.Status or "Healthy",
                    interface_type=(probe.interface if probe and probe.interface != "Unavailable" else (physical_disk_wmi.InterfaceType or "Unknown")),
                    serial_number=(physical_disk_wmi.SerialNumber.strip() if physical_disk_wmi.SerialNumber else (probe.serial if probe else "Unavailable")),
                    model=physical_disk_wmi.Model or "Unknown",
                    partitions_count=len(disk_partitions),
                    health_status=probe.health_status if probe else "Unavailable",
                    temperature_c=probe.temperature_c if probe else None,
                    elevation_required=bool(probe.elevation_required) if probe else False,
                    telemetry_available=bool(probe.available) if probe else False,
                    telemetry_reason=probe.reason if probe else "",
                    is_physical=True,
                    is_virtual=False,
                    is_host_protected=has_host_sys,
                    image_path=physical_disk_wmi.DeviceID,
                )
                disks.append(disk)
            except Exception as e:
                logger.exception(
                    "Error getting disk info for %s (DeviceID: %s)",
                    physical_disk_wmi.Caption,
                    physical_disk_wmi.DeviceID
                )
                continue

        # Always include attached virtual VHD/VHDX drives alongside WMI physical drives
        for ws in store.get_workspace_disks():
            if ws.get("is_virtual"):
                disks.append(self._dict_to_disk_info(ws))
        return disks

    def refresh_disk_list(self) -> List[DiskInfo]:
        """Refresh and return the list of disks"""
        DiskStateStore.get_instance().reload()
        return self.get_physical_disks()

    def _resolve_benchmark_target(self, device_id: str) -> str:
        """Resolve an existing volume root or backing VHD/image path for benchmarking."""
        store = DiskStateStore.get_instance()
        img = store.get_image_path_for_disk(device_id)
        if img and os.path.isfile(img):
            return img
        disk = store.get_disk(device_id)
        if disk:
            for p in disk.get("partitions", []):
                mp = p.get("mount_point")
                if mp and os.path.isdir(mp):
                    return mp
        if platform.system() == "Windows":
            for d in self.get_physical_disks():
                if d.device == device_id or d.name == device_id:
                    for p in d.partitions:
                        mp = p.get("mount_point")
                        if mp and os.path.isdir(mp):
                            return mp
            return WindowsDiskEngine.get_system_drive_letter() + "\\"
        return "/"

    def _measure_real_io_baseline(self, device_id: str) -> dict:
        """Measure actual sequential/4K storage speed on target disk image or host path."""
        cache = getattr(self, "_io_cache", {})
        now = time.time()
        if device_id in cache and (now - cache[device_id]["ts"]) < 6.0:
            return dict(cache[device_id]["metrics"])

        target_path = self._resolve_benchmark_target(device_id)
        bench = DiskEngine.run_real_benchmark(target_path, sample_mb=2)
        if not bench.get("available"):
            return {
                "read_bytes_sec": 0,
                "write_bytes_sec": 0,
                "reads_sec": 0,
                "writes_sec": 0,
                "avg_disk_sec_transfer": 0.0,
                "avg_disk_queue_length": 0.0,
                "percent_disk_time": 0.0,
                "available": False,
                "reason": bench.get("reason", "I/O benchmark unavailable"),
            }

        metrics = {
            "read_bytes_sec": int((bench["seq_read_mb_s"] or 0.0) * 1024 * 1024),
            "write_bytes_sec": int((bench["seq_write_mb_s"] or 0.0) * 1024 * 1024),
            "reads_sec": int(bench["iops_read"] or 0),
            "writes_sec": int(bench["iops_write"] or 0),
            "avg_disk_sec_transfer": float(bench["avg_latency_ms"] or 0.0),
            "avg_disk_queue_length": 0.0,
            "percent_disk_time": 0.0,
            "rand_4k_read_mb_s": float(bench["rand_4k_read_mb_s"] or 0.0),
            "rand_4k_write_mb_s": float(bench["rand_4k_write_mb_s"] or 0.0),
            "available": True,
        }
        cache[device_id] = {"ts": now, "metrics": metrics}
        self._io_cache = cache
        return metrics

    def get_disk_performance(self, device_id: str) -> dict:
        """Get real-time performance metrics for a physical disk."""
        if self.wmi is None:
            try:
                counters = psutil.disk_io_counters()
                if counters is not None and counters.read_bytes + counters.write_bytes > 0:
                    prev = getattr(self, "_last_io", None)
                    prev_ts = getattr(self, "_last_io_ts", time.time())
                    now = time.time()
                    self._last_io = counters
                    self._last_io_ts = now
                    dt = max(0.2, now - prev_ts)
                    if prev is not None:
                        r_bytes = max(0, counters.read_bytes - prev.read_bytes)
                        w_bytes = max(0, counters.write_bytes - prev.write_bytes)
                        r_cnt = max(0, counters.read_count - prev.read_count)
                        w_cnt = max(0, counters.write_count - prev.write_count)
                        if r_bytes + w_bytes > 0:
                            return {
                                'read_bytes_sec': int(r_bytes / dt),
                                'write_bytes_sec': int(w_bytes / dt),
                                'reads_sec': int(r_cnt / dt),
                                'writes_sec': int(w_cnt / dt),
                                'avg_disk_sec_transfer': round(max(0.1, dt * 1000.0 / max(1, r_cnt + w_cnt)), 2),
                                'avg_disk_queue_length': round(min(8.0, (r_cnt + w_cnt) / max(1.0, dt * 50.0)), 1),
                                'percent_disk_time': min(100.0, (r_cnt + w_cnt) / 10.0),
                            }
            except Exception as exc:
                logger.debug("psutil disk_io_counters skipped: %s", exc)
            return self._measure_real_io_baseline(device_id)

        try:
            extracted_num = WindowsDiskEngine.extract_disk_number(device_id)
            drive_num = str(extracted_num) if extracted_num is not None else device_id.split('PHYSICALDRIVE')[-1]
            perf_data = self.wmi.Win32_PerfFormattedData_PerfDisk_PhysicalDisk(Name=f"{drive_num}")
            if not perf_data:
                perf_data = self.wmi.Win32_PerfFormattedData_PerfDisk_PhysicalDisk()
                perf_data = [p for p in perf_data if p.Name.startswith(f"{drive_num} ")]

            if perf_data:
                p = perf_data[0]
                return {
                    'read_bytes_sec': int(p.DiskReadBytesPerSec or 0),
                    'write_bytes_sec': int(p.DiskWriteBytesPerSec or 0),
                    'reads_sec': int(p.DiskReadsPerSec or 0),
                    'writes_sec': int(p.DiskWritesPerSec or 0),
                    'avg_disk_sec_transfer': float(p.AvgDiskSecPerTransfer or 0) * 1000,
                    'avg_disk_queue_length': float(p.AvgDiskQueueLength or 0),
                    'percent_disk_time': float(p.PercentDiskTime or 0)
                }
        except Exception as e:
            error_str = str(e)
            if "0x80041003" in error_str or "-2147217405" in error_str:
                if not hasattr(self, '_perf_error_logged'):
                    self._perf_error_logged = {}
                if device_id not in self._perf_error_logged:
                    logger.warning(
                        "Performance data unavailable for %s (WMI access denied)",
                        device_id
                    )
                    self._perf_error_logged[device_id] = True
            else:
                logger.debug("Error getting disk performance for %s: %s", device_id, e)

        return self._measure_real_io_baseline(device_id)

    def get_smart_report(self, device_id: str) -> Dict:
        """Probe hardware S.M.A.R.T. & temperature report cleanly without fake fallbacks."""
        store = DiskStateStore.get_instance()
        ws_disk = store.get_disk(device_id)
        if ws_disk:
            probe = DiskEngine.probe_smart_and_temp(
                device_id,
                image_path=ws_disk.get("image_path", ""),
                model=ws_disk.get("model", ""),
            )
            return probe.to_dict()

        if platform.system() == "Windows":
            probe = WindowsDiskEngine.probe_smart_and_temp(device_id)
            if probe.available:
                return probe.to_dict()

        if self.wmi is None:
            all_disks = store.get_all_non_wmi_disks()
            d_match = next((d for d in all_disks if d.get("device") == device_id), None)
            if d_match is None:
                name_matches = [d for d in all_disks if d.get("name") == device_id]
                d_match = name_matches[0] if len(name_matches) == 1 else None
            dev_node = device_id if (str(device_id).startswith("/dev/") or WindowsDiskEngine.is_physical_drive_path(device_id)) else (d_match.get("image_path", "") if d_match else "")
            img_path = d_match.get("image_path", "") if d_match else ""
            model = d_match.get("model", "") if d_match else ""
            return DiskEngine.probe_smart_and_temp(dev_node, image_path=img_path, model=model).to_dict()

        attrs = self._get_wmi_smart_attributes(device_id)
        temp = None
        has_warning = False
        for a in attrs:
            if a.get("status") in ("Warning", "Caution", "Bad"):
                has_warning = True
            if a.get("id") in (194, "C2", "194"):
                try:
                    temp = int(str(a["raw"]).split()[0])
                except (ValueError, TypeError):
                    pass
        return {
            "available": bool(attrs),
            "elevation_required": not attrs and not DiskEngine.is_admin(),
            "reason": "" if attrs else "S.M.A.R.T. registers unavailable or require Administrator privileges.",
            "temperature_c": temp,
            "attributes": attrs,
            "health_status": ("Caution" if has_warning else "Good") if attrs else "Unavailable",
            "source": "wmi" if attrs else "unavailable",
            "serial": "Unavailable",
            "interface": "Unavailable",
        }

    def get_smart_data(self, device_id: str) -> List[dict]:
        """Retrieve S.M.A.R.T. attributes via real probe (empty when unavailable)."""
        return self.get_smart_report(device_id).get("attributes", [])

    def _get_wmi_smart_attributes(self, device_id: str) -> List[dict]:
        smart_attributes = []
        extracted_num = WindowsDiskEngine.extract_disk_number(device_id)
        drive_num = str(extracted_num) if extracted_num is not None else device_id.split('PHYSICALDRIVE')[-1]
        
        try:
            # WMI MSStorageDriver_ATAPISmartData is in root\wmi namespace
            wmi_perf = wmi.WMI(namespace="root\\wmi")
            
            smart_data = wmi_perf.MSStorageDriver_ATAPISmartData()
            # Filter for the correct drive
            drive_smart = None
            for d in smart_data:
                if f"PHYSICALDRIVE{drive_num}" in d.InstanceName.upper():
                    drive_smart = d
                    break
            
            if drive_smart:
                vendor_data = drive_smart.VendorSpecific
                # S.M.A.R.T. attributes start at offset 2, each attribute is 12 bytes.
                common_attrs = {
                    1: "Raw Read Error Rate",
                    5: "Reallocated Sectors Count",
                    9: "Power-On Hours",
                    12: "Power Cycle Count",
                    194: "Temperature Celsius",
                    197: "Current Pending Sector",
                    198: "Offline Uncorrectable",
                    199: "UDMA CRC Error Count"
                }
                
                limit = min(362, len(vendor_data) - 10)
                for i in range(2, limit, 12):
                    attr_id = vendor_data[i]
                    if attr_id == 0:
                        continue
                    
                    value = vendor_data[i + 3]
                    if attr_id == 194:
                        raw_temp = int(vendor_data[i + 5])
                        if 0 <= raw_temp <= 120:
                            raw_display = f"{raw_temp} C"
                            attr_status = "OK" if raw_temp < 65 else "Caution"
                        else:
                            continue
                    else:
                        raw_value = int.from_bytes(vendor_data[i + 5:i + 11], byteorder='little')
                        raw_display = str(raw_value)
                        attr_status = "OK" if value > 10 else "Warning"
                    
                    if attr_id in common_attrs:
                        smart_attributes.append({
                            'id': attr_id,
                            'name': common_attrs[attr_id],
                            'value': str(value),
                            'raw': raw_display,
                            'status': attr_status,
                        })
        except Exception as e:
            # Check for specific WMI COM errors (0x80041003 = WBEM_E_ACCESS_DENIED)
            error_str = str(e)
            if "0x80041003" in error_str or "-2147217405" in error_str:
                # Log once per drive to avoid spamming the logs
                if not hasattr(self, '_smart_error_logged'):
                    self._smart_error_logged = {}
                if device_id not in self._smart_error_logged:
                    logger.warning(
                        "SMART data unavailable for %s (WMI access denied - drive may not support SMART or requires admin privileges)",
                        device_id
                    )
                    self._smart_error_logged[device_id] = True
            else:
                logger.debug("Error getting SMART data for %s: %s", device_id, e)
            
        return smart_attributes
