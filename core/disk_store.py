"""
Persistent disk state and real binary/sparse-image storage engine for Linux & cross-platform management.
Discovers real host filesystems/block devices via psutil/lsblk/sysfs and manages real image-backed disks
with MBR/GPT partition tables, binary superblock/VBR slices, safety guards, and snapshots.
"""

import errno
import json
import logging
import os
import platform
import shutil
import subprocess
import time
from typing import Dict, List, Optional, Tuple

import psutil

from core.disk_engine import DiskEngine
from core.linux_disk_engine import LinuxDiskEngine
from core.utils import mark_file_sparse
from core.windows_disk_engine import WindowsDiskEngine

logger = logging.getLogger(__name__)

MIB = 1024 * 1024
DEFAULT_FIRST_OFFSET = MIB  # 1 MiB alignment


def _data_dir() -> str:
    base = os.getenv("DISKMAN_DATA_DIR")
    if not base:
        home = os.getenv("APPDATA") or os.path.expanduser("~")
        base = os.path.join(home, ".DiskMan")
    os.makedirs(base, exist_ok=True)
    return base


def _disks_dir() -> str:
    d = os.path.join(_data_dir(), "disks")
    os.makedirs(d, exist_ok=True)
    return d


def _snapshots_dir() -> str:
    d = os.path.join(_data_dir(), "snapshots")
    os.makedirs(d, exist_ok=True)
    return d


def _registry_path() -> str:
    return os.path.join(_data_dir(), "disk_registry.json")


def _host_machine_id() -> str:
    for path in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as mf:
                    raw = mf.read().strip()
                if raw:
                    return f"HOST-{raw[:8].upper()}"
            except OSError:
                pass
    return platform.node() or "Unavailable"


class DiskStateStore:
    """Manages real host volumes plus persistent image-backed disks for full partition/disk operations."""

    _instance = None

    def __init__(self):
        self._registry_file = _registry_path()
        self._state = self._load_or_initialize()

    @classmethod
    def get_instance(cls) -> "DiskStateStore":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def reload(self):
        self._state = self._load_or_initialize()

    def _save(self):
        try:
            with open(self._registry_file, "w", encoding="utf-8") as f:
                json.dump(self._state, f, indent=2)
        except Exception as e:
            logger.warning("Failed to save disk registry: %s", e)

    def _ensure_sparse_image(self, filename: str, size_bytes: int) -> str:
        path = os.path.join(_disks_dir(), filename)
        target_sz = max(16 * MIB, int(size_bytes))
        if not os.path.exists(path):
            try:
                with open(path, "wb") as f:
                    mark_file_sparse(f)
                    f.truncate(target_sz)
            except OSError as exc:
                if exc.errno == errno.ENOSPC:
                    try:
                        with open(path, "wb") as f:
                            f.truncate(min(target_sz, 32 * MIB))
                    except OSError as exc2:
                        logger.warning("Could not allocate fallback image %s: %s", path, exc2)
                else:
                    logger.warning("Could not allocate sparse image %s: %s", path, exc)
        return path

    @staticmethod
    def recalculate_offsets(disk: Dict) -> None:
        """Maintain deterministic 1 MiB-aligned start_byte values across all partition slots."""
        cursor = DEFAULT_FIRST_OFFSET
        for p in disk.get("partitions", []):
            p["start_byte"] = cursor
            cursor += max(0, int(p.get("total", 0)))

    def get_partition_offset_bytes(self, disk: Optional[Dict], partition_id: str) -> int:
        """Resolve exact byte offset for partition_id inside disk."""
        if not disk:
            return DEFAULT_FIRST_OFFSET
        cursor = DEFAULT_FIRST_OFFSET
        for p in disk.get("partitions", []):
            if p.get("device") == partition_id:
                sb = p.get("start_byte")
                return int(sb) if sb is not None else cursor
            cursor += max(0, int(p.get("total", 0)))
        return DEFAULT_FIRST_OFFSET

    def _sync_backing_image_layout(self, disk: Dict, reformat_partitions: bool = False) -> None:
        """Write real binary MBR/GPT tables (and optionally format slices) to disk backing image."""
        img_path = disk.get("image_path")
        if not img_path or DiskEngine.is_physical_device(img_path):
            return
        self.recalculate_offsets(disk)
        pt_specs = []
        for p in disk.get("partitions", []):
            if p.get("type") == "Unallocated":
                pt_specs.append({"fs": "Unallocated", "size_gb": 0})
            else:
                pt_specs.append(
                    {
                        "fs": p.get("file_system", "NTFS"),
                        "size_gb": float(p.get("total", 0)) / (1024 ** 3),
                        "start_byte": int(p.get("start_byte", DEFAULT_FIRST_OFFSET)),
                        "label": p.get("label", ""),
                        "type": p.get("type", "Primary"),
                        "role": "system" if p.get("system") or p.get("active") else "data",
                        "letter": p.get("device", ""),
                    }
                )
        total_b = int(disk.get("size_bytes") or 64 * 1024 ** 3)
        LinuxDiskEngine.write_partition_table(
            img_path, disk.get("partition_table", "GPT"), pt_specs, total_b
        )
        if reformat_partitions:
            img_actual_sz = os.path.getsize(img_path) if os.path.exists(img_path) else 0
            for p in disk.get("partitions", []):
                if p.get("type") == "Unallocated":
                    continue
                off_b = int(p.get("start_byte", DEFAULT_FIRST_OFFSET))
                if img_actual_sz < off_b + 65536 and platform.system() == "Windows":
                    # Non-sparse FS fallback: avoid failing when volume cannot expand sparsely
                    continue
                LinuxDiskEngine.format_partition_slice(
                    img_path=img_path,
                    offset_bytes=off_b,
                    size_bytes=int(p.get("total", 16 * MIB)),
                    fs_type=p.get("file_system", "EXT4"),
                    label=p.get("label", ""),
                    cluster_size=int(p.get("cluster_size") or 4096),
                )

    def _discover_host_partitions(self) -> List[Dict]:
        """Query all real mounted host filesystems via psutil (no hardcoded path whitelist)."""
        parts: List[Dict] = []
        seen_mounts = set()
        skip_fs = {
            "squashfs", "tmpfs", "devtmpfs", "proc", "sysfs", "cgroup", "cgroup2",
            "devpts", "mqueue", "hugetlbfs", "debugfs", "tracefs", "securityfs",
            "pstore", "fusectl", "configfs", "binfmt_misc", "autofs", "efivarfs",
            "rpc_pipefs", "nsfs",
        }
        protected_mounts = {"/", "/boot", "/boot/efi"}

        for p in psutil.disk_partitions(all=True):
            fstype = (p.fstype or "").lower()
            if p.mountpoint in seen_mounts or fstype in skip_fs or not fstype:
                continue
            try:
                usage = psutil.disk_usage(p.mountpoint)
            except OSError as exc:
                logger.debug("Skipping unreadable mount %s: %s", p.mountpoint, exc)
                continue
            if usage.total <= 0:
                continue
            seen_mounts.add(p.mountpoint)
            is_root = p.mountpoint == "/"
            is_protected = p.mountpoint in protected_mounts
            is_ro = "ro" in (p.opts or "").split(",")
            meta = LinuxDiskEngine.inspect_filesystem_metadata(p.mountpoint)
            cluster_sz = meta.get("cluster_size_bytes") or 4096
            parts.append({
                "device": "C:" if is_root else (p.device or p.mountpoint),
                "mount_point": p.mountpoint,
                "file_system": (p.fstype or "EXT4").upper(),
                "total": int(usage.total),
                "used": int(usage.used),
                "free": int(usage.free),
                "percent": round(float(usage.percent), 2),
                "label": "System Root (/)" if is_root else (os.path.basename(p.mountpoint) or p.mountpoint),
                "type": "Primary",
                "system": is_protected,
                "active": is_root,
                "readonly": is_ro,
                "hidden": False,
                "cluster_size": int(cluster_sz),
                "description": f"Host Mounted Volume ({p.mountpoint})",
            })

        if not parts:
            is_win = platform.system() == "Windows"
            fallback_dev = WindowsDiskEngine.get_system_drive_letter() if is_win else "C:"
            fallback_mp = f"{fallback_dev}\\" if is_win else "/"
            fallback_fs = "NTFS" if is_win else "EXT4"
            usage = psutil.disk_usage(fallback_mp)
            parts.append({
                "device": fallback_dev,
                "mount_point": fallback_mp,
                "file_system": fallback_fs,
                "total": int(usage.total),
                "used": int(usage.used),
                "free": int(usage.free),
                "percent": round(float(usage.percent), 2),
                "label": f"System Root ({fallback_mp})",
                "type": "Primary",
                "system": True,
                "active": True,
                "readonly": False,
                "hidden": False,
                "cluster_size": 4096,
                "description": "Host Root Filesystem",
            })
        return parts

    def _discover_lsblk_disks(self) -> List[Dict]:
        """Discover real Linux physical block devices via lsblk using real partition START offsets."""
        if not shutil.which("lsblk"):
            return []
        try:
            res = subprocess.run(
                [
                    "lsblk", "-J", "-b", "-o",
                    "NAME,KNAME,START,SIZE,TYPE,FSTYPE,LABEL,MODEL,SERIAL,MOUNTPOINT,TRAN,ROTA,PTTYPE,PARTTYPE",
                ],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            if res.returncode != 0 or not res.stdout.strip():
                return []
            data = json.loads(res.stdout)
            found = []
            for idx, dev in enumerate(data.get("blockdevices", [])):
                if dev.get("type") != "disk":
                    continue
                size_b = int(dev.get("size") or 0)
                if size_b <= 0:
                    continue
                dev_path = f"/dev/{dev.get('kname') or dev.get('name')}"
                probe = LinuxDiskEngine.probe_smart_and_temp(dev_path, model=dev.get("model") or "")
                pttype = str(dev.get("pttype") or "GPT").lower()
                children = dev.get("children") or []
                raw_parts = []
                extended_spans: List[Tuple[int, int]] = []
                for c in children:
                    c_sz = max(0, int(c.get("size") or 0))
                    raw_start = c.get("start")
                    start_byte: Optional[int] = None
                    if raw_start is not None and str(raw_start).strip() != "":
                        try:
                            start_text = str(raw_start).strip().rstrip("sS").strip()
                            parsed_start = int(start_text) * 512
                            if 0 <= parsed_start < size_b:
                                start_byte = parsed_start
                        except (TypeError, ValueError):
                            start_byte = None
                    mp = c.get("mountpoint") or ""
                    parttype = str(c.get("parttype") or "").strip().lower()
                    is_ext_container = (
                        parttype in {"0x5", "0xf", "0x85", "5", "f", "85"}
                        or (pttype == "dos" and c_sz <= 2048 and not c.get("fstype") and not mp)
                    )
                    if is_ext_container:
                        if start_byte is not None and c_sz > 2048:
                            extended_spans.append((start_byte, min(size_b, start_byte + c_sz)))
                        continue

                    c_used = 0
                    c_free = c_sz
                    c_pct = 0.0
                    if mp and os.path.exists(mp):
                        try:
                            u = psutil.disk_usage(mp)
                            c_used, c_free, c_pct = int(u.used), int(u.free), float(u.percent)
                        except OSError as exc:
                            logger.debug("disk_usage failed on %s: %s", mp, exc)
                    clamped_sz = min(c_sz, size_b - start_byte) if start_byte is not None else min(c_sz, size_b)
                    if not (mp and os.path.exists(mp)):
                        c_free = max(0, clamped_sz - c_used)
                    part_kind = "Primary"
                    if start_byte is not None and any(es <= start_byte < ee for es, ee in extended_spans):
                        part_kind = "Logical"
                    raw_parts.append({
                        "device": f"/dev/{c.get('kname') or c.get('name')}",
                        "mount_point": mp,
                        "file_system": (c.get("fstype") or "RAW").upper(),
                        "total": clamped_sz,
                        "used": c_used,
                        "free": c_free,
                        "percent": c_pct,
                        "label": c.get("label") or c.get("name") or "Partition",
                        "type": part_kind,
                        "system": mp in ("/", "/boot", "/boot/efi"),
                        "cluster_size": 4096,
                        "start_byte": start_byte,
                        "geometry_verified": (
                            start_byte is not None and c_sz <= size_b - start_byte
                        ),
                        "geometry_truncated": (
                            start_byte is not None and c_sz > size_b - start_byte
                        ),
                        "geometry_overlap": False,
                        "description": f"Linux Partition ({c.get('name')})",
                    })

                plist: List[Dict] = []
                verified = [p for p in raw_parts if p.get("start_byte") is not None]
                unverified = [p for p in raw_parts if p.get("start_byte") is None]
                verified.sort(key=lambda item: int(item["start_byte"]))

                # Start at the first verified partition to avoid treating the
                # reserved partition-table/alignment area as free allocatable space.
                # Thereafter preserve every positive inter-partition gap exactly.
                prev_end = int(verified[0]["start_byte"]) if verified else DEFAULT_FIRST_OFFSET
                for p in verified:
                    sb = int(p["start_byte"])
                    if any(es <= sb < ee for es, ee in extended_spans):
                        p["type"] = "Logical"
                    if sb > prev_end:
                        gap = sb - prev_end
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
                            "start_byte": prev_end,
                        })
                    elif sb < prev_end:
                        p["geometry_overlap"] = True
                        logger.warning("Overlapping/unaligned Linux partition geometry on %s at %s", dev_path, p.get("device"))
                    plist.append(p)
                    prev_end = max(prev_end, sb + int(p["total"]))

                plist.extend(unverified)
                if verified and size_b > prev_end:
                    rem = size_b - prev_end
                    plist.append({
                        "device": "Unallocated",
                        "mount_point": "",
                        "file_system": "N/A",
                        "total": rem,
                        "used": 0,
                        "free": rem,
                        "percent": 0.0,
                        "label": "Unallocated",
                        "type": "Unallocated",
                        "system": False,
                        "start_byte": prev_end,
                    })
                # Without at least one authoritative START offset, partition
                # sizes alone cannot establish free-space placement. Do not
                # synthesize an Unallocated region from summed sizes.


                is_ssd = str(dev.get("rota", "1")) == "0"
                found.append({
                    "device": dev_path,
                    "name": dev.get("model") or dev.get("name") or f"Disk {idx}",
                    "size_bytes": size_b,
                    "partitions": plist,
                    "disk_type": "SSD" if is_ssd else "HDD",
                    "status": "Healthy",
                    "interface_type": (dev.get("tran") or probe.interface or "SATA").upper(),
                    "serial_number": (dev.get("serial") or probe.serial or "Unavailable").strip(),
                    "model": (dev.get("model") or dev.get("name") or "Block Device").strip(),
                    "partition_table": (dev.get("pttype") or "GPT").upper(),
                    "layout_type": "Basic",
                    "health_status": probe.health_status,
                    "temperature_c": probe.temperature_c,
                    "telemetry_available": probe.available,
                    "elevation_required": probe.elevation_required,
                    "telemetry_reason": probe.reason,
                    "image_path": dev_path,
                    "is_physical": True,
                    "is_virtual": False,
                    "is_host_protected": any(p.get("system") for p in plist),
                })
            return found
        except Exception as e:
            logger.debug("lsblk discovery skipped: %s", e)
            return []

    def _load_or_initialize(self) -> Dict:
        if os.path.exists(self._registry_file):
            try:
                with open(self._registry_file, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict) and loaded.get("managed_disks"):
                    return loaded
            except Exception as e:
                logger.warning("Failed loading disk registry, rebuilding: %s", e)

        fixture_unit = 1024 ** 2 if (os.environ.get("CI") or os.environ.get("QT_QPA_PLATFORM") == "offscreen") else 1024 ** 3
        work_bytes = 256 * fixture_unit
        scratch_bytes = 128 * fixture_unit
        work_img = self._ensure_sparse_image("diskman_work_gpt.img", work_bytes)
        scratch_img = self._ensure_sparse_image("diskman_scratch_mbr.img", scratch_bytes)

        d_bytes = int(120 * fixture_unit)
        d_used = int(42 * fixture_unit)
        e_bytes = int(76 * fixture_unit)
        e_used = int(28 * fixture_unit)
        unalloc_bytes = work_bytes - d_bytes - e_bytes

        s1_bytes = int(64 * fixture_unit)
        s1_used = int(18 * fixture_unit)
        s_unalloc = scratch_bytes - s1_bytes

        measured_temp = LinuxDiskEngine.read_sysfs_temperature()

        state = {
            "managed_disks": [
                {
                    "device": r"\\.\DISKMAN_IMG0",
                    "name": "DiskMan Workspace GPT Image",
                    "size_bytes": work_bytes,
                    "disk_type": "SSD",
                    "status": "Healthy",
                    "interface_type": "Loop / NVMe Image",
                    "serial_number": "DM-IMG-0001",
                    "model": "DiskMan Sparse GPT Volume",
                    "partition_table": "GPT",
                    "layout_type": "Basic",
                    "health_status": "Unavailable",
                    "temperature_c": measured_temp,
                    "telemetry_available": False,
                    "elevation_required": False,
                    "telemetry_reason": "Virtual / image-backed workspace disks do not expose hardware S.M.A.R.T. sensors.",
                    "image_path": work_img,
                    "is_physical": False,
                    "is_virtual": False,
                    "is_host_protected": False,
                    "partitions": [
                        {
                            "device": "D:",
                            "mount_point": os.path.join(_disks_dir(), "vol_D"),
                            "file_system": "EXT4",
                            "total": d_bytes,
                            "used": d_used,
                            "free": d_bytes - d_used,
                            "percent": round(d_used / d_bytes * 100.0, 2),
                            "label": "Workspace",
                            "type": "Primary",
                            "system": False,
                            "active": False,
                            "readonly": False,
                            "hidden": False,
                            "cluster_size": 4096,
                            "start_byte": DEFAULT_FIRST_OFFSET,
                            "description": "Image-backed Primary EXT4 Partition",
                        },
                        {
                            "device": "E:",
                            "mount_point": os.path.join(_disks_dir(), "vol_E"),
                            "file_system": "NTFS",
                            "total": e_bytes,
                            "used": e_used,
                            "free": e_bytes - e_used,
                            "percent": round(e_used / e_bytes * 100.0, 2),
                            "label": "Archive",
                            "type": "Primary",
                            "system": False,
                            "active": False,
                            "readonly": False,
                            "hidden": False,
                            "cluster_size": 4096,
                            "start_byte": DEFAULT_FIRST_OFFSET + d_bytes,
                            "description": "Image-backed Primary NTFS Partition",
                        },
                        {
                            "device": "Unallocated",
                            "mount_point": "",
                            "file_system": "N/A",
                            "total": unalloc_bytes,
                            "used": 0,
                            "free": unalloc_bytes,
                            "percent": 0.0,
                            "label": "Unallocated",
                            "type": "Unallocated",
                            "system": False,
                            "start_byte": DEFAULT_FIRST_OFFSET + d_bytes + e_bytes,
                            "description": "Unallocated Free Space",
                        },
                    ],
                },
                {
                    "device": r"\\.\DISKMAN_IMG1",
                    "name": "DiskMan Secondary MBR Image",
                    "size_bytes": scratch_bytes,
                    "disk_type": "HDD",
                    "status": "Healthy",
                    "interface_type": "Loop / SATA Image",
                    "serial_number": "DM-IMG-0002",
                    "model": "DiskMan Sparse MBR Drive",
                    "partition_table": "MBR",
                    "layout_type": "Basic",
                    "health_status": "Unavailable",
                    "temperature_c": measured_temp,
                    "telemetry_available": False,
                    "elevation_required": False,
                    "telemetry_reason": "Virtual / image-backed workspace disks do not expose hardware S.M.A.R.T. sensors.",
                    "image_path": scratch_img,
                    "is_physical": False,
                    "is_virtual": False,
                    "is_host_protected": False,
                    "partitions": [
                        {
                            "device": "F:",
                            "mount_point": os.path.join(_disks_dir(), "vol_F"),
                            "file_system": "FAT32",
                            "total": s1_bytes,
                            "used": s1_used,
                            "free": s1_bytes - s1_used,
                            "percent": round(s1_used / s1_bytes * 100.0, 2),
                            "label": "Scratch",
                            "type": "Primary",
                            "system": False,
                            "active": True,
                            "readonly": False,
                            "hidden": False,
                            "cluster_size": 4096,
                            "start_byte": DEFAULT_FIRST_OFFSET,
                            "description": "Image-backed FAT32 Volume",
                        },
                        {
                            "device": "Unallocated",
                            "mount_point": "",
                            "file_system": "N/A",
                            "total": s_unalloc,
                            "used": 0,
                            "free": s_unalloc,
                            "percent": 0.0,
                            "label": "Unallocated",
                            "type": "Unallocated",
                            "system": False,
                            "start_byte": DEFAULT_FIRST_OFFSET + s1_bytes,
                            "description": "Unallocated Free Space",
                        },
                    ],
                },
            ],
            "deleted_partitions": [],
        }

        for disk in state["managed_disks"]:
            for p in disk["partitions"]:
                mp = p.get("mount_point")
                if mp:
                    os.makedirs(mp, exist_ok=True)
            self._sync_backing_image_layout(disk, reformat_partitions=True)
        self._state = state
        self._save()
        return state

    def get_workspace_disks(self) -> List[Dict]:
        """Return managed workspace disks and user-attached virtual VHD/VHDX drives."""
        return list(self._state.get("managed_disks", []))

    def get_all_non_wmi_disks(self) -> List[Dict]:
        """Return real host OS disks (Windows PowerShell/psutil or Linux lsblk/psutil) + managed disks."""
        if platform.system() == "Windows":
            win_disks = WindowsDiskEngine.discover_physical_disks()
            if win_disks:
                return win_disks + list(self._state.get("managed_disks", []))

        lsblk_disks = self._discover_lsblk_disks()
        host_parts = self._discover_host_partitions()
        root_target = "C:\\" if platform.system() == "Windows" else "/"
        host_total = sum(p["total"] for p in host_parts) or (psutil.disk_usage(root_target).total)

        root_dev = "" if platform.system() == "Windows" else LinuxDiskEngine._mountpoint_to_device("/")
        pt_type = "Unknown"
        if root_dev and os.path.exists(root_dev):
            parsed = DiskEngine.parse_partition_table(root_dev)
            if parsed.get("table_type") in ("GPT", "MBR"):
                pt_type = parsed["table_type"]

        probe = DiskEngine.probe_smart_and_temp(root_dev or "", image_path=root_target)
        host_disk = {
            "device": r"\\.\HOST_ROOT",
            "name": f"{platform.node() or platform.system()} System Volume",
            "size_bytes": host_total,
            "partitions": host_parts,
            "disk_type": "SSD",
            "status": "Healthy",
            "interface_type": probe.interface if probe.interface != "Unavailable" else "Host Filesystem",
            "serial_number": probe.serial if probe.serial != "Unavailable" else _host_machine_id(),
            "model": probe.model or f"{platform.system()} ({host_parts[0].get('file_system', 'NTFS')})",
            "partition_table": pt_type,
            "layout_type": "Basic",
            "health_status": probe.health_status,
            "temperature_c": probe.temperature_c,
            "telemetry_available": probe.available,
            "elevation_required": probe.elevation_required,
            "telemetry_reason": probe.reason,
            "image_path": root_dev or root_target,
            "is_physical": bool(root_dev and root_dev.startswith("/dev/")),
            "is_virtual": False,
            "is_host_protected": True,
        }
        base_disks = lsblk_disks if lsblk_disks else [host_disk]
        return base_disks + list(self._state.get("managed_disks", []))

    def attach_virtual_disk(self, name: str, size_gb: float = 64.0, pt_table: str = "GPT") -> Dict:
        total_bytes = int(max(1.0, float(size_gb)) * 1024 ** 3)
        idx = len(self._state.get("managed_disks", [])) + 2
        safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in name)
        headless_ci = bool(os.environ.get("CI") or os.environ.get("QT_QPA_PLATFORM") == "offscreen")
        if platform.system() == "Windows" and not headless_ci:
            ext = "vhdx" if WindowsDiskEngine.is_admin() else "vhd"
            img_path = os.path.join(_disks_dir(), f"vhdx_{idx}_{safe_name}.{ext}")
            if not os.path.exists(img_path):
                WindowsDiskEngine.create_and_attach_vhd(img_path, total_bytes, pt_table=pt_table)
        else:
            img_path = self._ensure_sparse_image(f"vhdx_{idx}_{safe_name}.img", total_bytes)
        alloc_bytes = total_bytes - DEFAULT_FIRST_OFFSET
        drive_letter = self._next_drive_letter()
        mount_dir = os.path.join(_disks_dir(), f"vol_{drive_letter[0]}")
        os.makedirs(mount_dir, exist_ok=True)
        disk_dict = {
            "device": rf"\\.\VIRTUALDISK{idx}",
            "name": name,
            "size_bytes": total_bytes,
            "disk_type": "Virtual VHDX",
            "status": "Healthy",
            "interface_type": "Virtual Storage",
            "serial_number": f"VHDX-{idx:04d}",
            "model": name,
            "partition_table": pt_table.upper(),
            "layout_type": "Basic",
            "health_status": "Unavailable",
            "temperature_c": DiskEngine.read_temperature(),
            "telemetry_available": False,
            "elevation_required": False,
            "telemetry_reason": "Virtual VHDX image disks do not expose hardware S.M.A.R.T. sensors.",
            "image_path": img_path,
            "is_physical": False,
            "is_virtual": True,
            "is_host_protected": False,
            "partitions": [
                {
                    "device": drive_letter,
                    "mount_point": mount_dir,
                    "file_system": "NTFS",
                    "total": alloc_bytes,
                    "used": 0,
                    "free": alloc_bytes,
                    "percent": 0.0,
                    "label": name,
                    "type": "Primary",
                    "system": False,
                    "active": False,
                    "readonly": False,
                    "hidden": False,
                    "cluster_size": 4096,
                    "start_byte": DEFAULT_FIRST_OFFSET,
                    "description": f"Attached Virtual VHDX ({pt_table})",
                }
            ],
        }
        self._sync_backing_image_layout(disk_dict, reformat_partitions=True)
        self._state.setdefault("managed_disks", []).append(disk_dict)
        self._save()
        return disk_dict

    def detach_virtual_disk(self, disk_id: str, delete_image: bool = False) -> Tuple[bool, str]:
        """Detach an attached virtual disk cleanly and optionally remove its backing image."""
        managed = self._state.get("managed_disks", [])
        target_idx = -1
        for idx, d in enumerate(managed):
            if d.get("device") == disk_id:
                target_idx = idx
                break
        if target_idx < 0:
            name_hits = [idx for idx, d in enumerate(managed) if d.get("name") == disk_id]
            if len(name_hits) > 1:
                return False, f"Ambiguous virtual disk display name '{disk_id}'; select by device ID."
            if len(name_hits) == 1:
                target_idx = name_hits[0]
        if target_idx < 0:
            return False, f"Disk {disk_id} was not found in attached workspace disks."

        disk = managed[target_idx]
        if disk.get("is_host_protected") or disk.get("is_physical"):
            return False, "Cannot detach protected host or physical disks."
        is_virt = bool(disk.get("is_virtual")) or disk.get("disk_type") == "Virtual VHDX" or "VIRTUALDISK" in str(disk.get("device", ""))
        if not is_virt:
            return False, f"Disk {disk.get('name', disk_id)} is a primary workspace disk, not an attached virtual VHDX."

        managed.pop(target_idx)
        self._state["deleted_partitions"] = [
            entry for entry in self._state.get("deleted_partitions", [])
            if entry.get("disk_id") != disk.get("device")
        ]
        img_path = disk.get("image_path")
        if img_path and platform.system() == "Windows":
            WindowsDiskEngine.detach_vhd(img_path)
        if delete_image and img_path and os.path.isfile(img_path):
            try:
                os.remove(img_path)
            except OSError as exc:
                self._save()
                return True, f"Detached {disk.get('name', disk_id)}, but could not delete image: {exc}"
        self._save()
        return True, f"Detached virtual disk {disk.get('name', disk_id)}."

    def is_protected_target(self, disk_id: str, partition_id: str = "") -> Tuple[bool, str]:
        """Check whether disk_id or partition_id refers to a host OS / system protected target."""
        # Legacy alias is safety-sensitive: never let Disk0/C: bypass host protection.
        if str(disk_id or "").strip().lower() in {"disk0", "disk 0"} and str(partition_id or "").strip().upper().startswith("C:"):
            return True, "Legacy Disk0/C: host system volume is protected."
        if platform.system() == "Windows":
            win_prot, win_msg = WindowsDiskEngine.is_protected_windows_target(disk_id, partition_id)
            if win_prot:
                return True, win_msg

        all_disks = self.get_all_non_wmi_disks()
        has_exact_device = any(disk_id and d.get("device") == disk_id for d in all_disks)
        for d in all_disks:
            d_match = disk_id and (
                d.get("device") == disk_id
                or (not has_exact_device and d.get("name") == disk_id)
            )
            if d_match and d.get("is_host_protected"):
                if not partition_id or partition_id == disk_id or partition_id == d.get("device"):
                    return True, f"Host disk {d.get('name', disk_id)} is protected."
            for p in d.get("partitions", []):
                if partition_id and p.get("device") == partition_id:
                    if platform.system() == "Windows":
                        p_prot, p_msg = WindowsDiskEngine.is_protected_windows_target(disk_id, partition_id, disk_meta=d, part_meta=p)
                        if p_prot:
                            return True, p_msg
                    if p.get("system") or p.get("mount_point") in ("/", "/boot", "/boot/efi"):
                        return True, f"System/host partition {partition_id} ({p.get('mount_point') or 'OS'}) is protected."
        return False, ""

    def save_snapshot(self, action: str, disk_id: str = "", partition_id: str = "") -> Optional[str]:
        """Save operation-state metadata snapshot (JSON registry only; not raw sector backup)."""
        ts = time.strftime("%Y%m%d_%H%M%S")
        safe_act = "".join(c if c.isalnum() else "_" for c in action)
        snap_path = os.path.join(_snapshots_dir(), f"{ts}_{safe_act}.json")
        try:
            payload = {
                "snapshot_type": "operation_state_metadata",
                "description": (
                    "DiskMan operation-state metadata snapshot (application disk registry only; "
                    "does not capture raw disk sectors or filesystem contents)."
                ),
                "timestamp": ts,
                "action": action,
                "disk_id": disk_id,
                "partition_id": partition_id,
                "state": self._state,
            }
            with open(snap_path, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2)
            # Prune old snapshots beyond 20
            snaps = sorted(
                f for f in os.listdir(_snapshots_dir()) if f.endswith(".json")
            )
            for old in snaps[:-20]:
                try:
                    os.remove(os.path.join(_snapshots_dir(), old))
                except OSError:
                    pass
            return snap_path
        except OSError as exc:
            logger.warning("Operation-state snapshot creation failed: %s", exc)
            return None

    def get_image_path_for_disk(self, disk_id: str) -> Optional[str]:
        disk, _, _, ambiguous = self.resolve_target(disk_id, disk_id)
        if ambiguous or not disk:
            return None
        if disk.get("is_physical") or disk.get("is_host_protected"):
            return None
        return disk.get("image_path")

    def get_deleted_partitions(self, disk_id: str = None) -> List[Dict]:
        deleted = self._state.get("deleted_partitions", [])
        if disk_id:
            return [d for d in deleted if d.get("disk_id") == disk_id]
        return list(deleted)

    def resolve_target(
        self,
        disk_id: str,
        partition_id: str = "",
        include_discovered: bool = True,
    ) -> Tuple[Optional[Dict], int, Optional[Dict], bool]:
        """Authoritative lookup across managed images and live discovered disks.

        Returns ``(disk_dict, partition_index, partition_dict, is_ambiguous)``.
        """
        managed = list(self._state.get("managed_disks", []))
        if include_discovered:
            seen_ids = {d.get("device") for d in managed}
            all_disks = managed + [
                d for d in self.get_all_non_wmi_disks() if d.get("device") not in seen_ids
            ]
        else:
            all_disks = managed

        # 1. Exact device ID match first; display name only if unique across all disks
        if disk_id:
            dev_matches = [d for d in all_disks if d.get("device") == disk_id]
            matched_disk: Optional[Dict] = None
            if len(dev_matches) > 1:
                return dev_matches[0], -1, None, True
            if len(dev_matches) == 1:
                matched_disk = dev_matches[0]
            else:
                name_matches = [d for d in all_disks if d.get("name") == disk_id]
                if len(name_matches) > 1:
                    return name_matches[0], -1, None, True
                if len(name_matches) == 1:
                    matched_disk = name_matches[0]
            if matched_disk is not None:
                if not partition_id or partition_id in (matched_disk.get("device"), "Disk"):
                    return matched_disk, -1, None, False
                part_matches = [
                    (i, p) for i, p in enumerate(matched_disk.get("partitions", []))
                    if p.get("device") == partition_id
                ]
                if len(part_matches) > 1 and partition_id != "Unallocated":
                    return matched_disk, part_matches[0][0], part_matches[0][1], True
                if len(part_matches) >= 1:
                    return matched_disk, part_matches[0][0], part_matches[0][1], False
                # A supplied disk identity is authoritative. Never fall back to
                # a same-named partition on another disk when this disk lacks it.
                return None, -1, None, False

        # 2. Match partition_id across authoritative registry only when disk_id
        # was omitted; otherwise a global fallback could silently retarget.
        if disk_id:
            return None, -1, None, False
        if partition_id:
            cross_matches: List[Tuple[Dict, int, Dict]] = []
            for d in all_disks:
                for i, p in enumerate(d.get("partitions", [])):
                    if p.get("device") == partition_id:
                        cross_matches.append((d, i, p))
            if len(cross_matches) > 1:
                return cross_matches[0][0], cross_matches[0][1], cross_matches[0][2], True
            if len(cross_matches) == 1:
                return cross_matches[0][0], cross_matches[0][1], cross_matches[0][2], False

        return None, -1, None, False

    def _find_disk_and_partition(
        self, disk_id: str, partition_id: str, include_discovered: bool = True
    ) -> Tuple[Optional[Dict], int, Optional[Dict]]:
        disk, p_idx, part, ambiguous = self.resolve_target(
            disk_id, partition_id, include_discovered=include_discovered
        )
        if ambiguous:
            return disk, p_idx, part
        return disk, p_idx, part

    def get_disk(self, disk_id: str, include_discovered: bool = True) -> Optional[Dict]:
        """Look up a disk entry across managed and discovered disks by device ID or name."""
        disk, _, _, _ = self.resolve_target(disk_id, "", include_discovered=include_discovered)
        return disk

    def find_partition(
        self, partition_id: str, include_discovered: bool = True
    ) -> Tuple[Optional[Dict], Optional[Dict]]:
        """Look up (disk_dict, partition_dict) by partition device ID."""
        disk, _, part, _ = self.resolve_target("", partition_id, include_discovered=include_discovered)
        return disk, part

    def _consolidate_unallocated(self, disk: Dict):
        """Merge adjacent Unallocated segments and remove tiny unallocated regions."""
        merged = []
        for p in disk["partitions"]:
            if p.get("type") == "Unallocated":
                if int(p.get("total", 0)) <= MIB:
                    continue
                if merged and merged[-1].get("type") == "Unallocated":
                    merged[-1]["total"] += int(p["total"])
                    merged[-1]["free"] = merged[-1]["total"]
                    continue
            merged.append(p)
        disk["partitions"] = merged
        self.recalculate_offsets(disk)

    def _used_drive_letters(self) -> set:
        used = {"C:"}
        if platform.system() == "Windows":
            used |= WindowsDiskEngine.get_used_drive_letters()
        for d in self._state.get("managed_disks", []):
            for p in d["partitions"]:
                dev = p.get("device", "")
                if len(dev) == 2 and dev[1] == ":":
                    used.add(dev.upper())
        return used

    def _next_drive_letter(self) -> str:
        used = self._used_drive_letters()
        for c in range(ord("D"), ord("Z") + 1):
            cand = f"{chr(c)}:"
            if cand not in used:
                return cand
        raise ValueError("No drive letters D:-Z: remain available; all 23 letters are already assigned.")

    def apply_operation_mutation(
        self,
        action: str,
        disk_id: str,
        partition_id: str,
        params: Dict,
        result_data: Dict,
    ) -> bool:
        """Apply real state + binary image changes to managed disks/partitions when an operation completes."""
        params = params or {}
        result_data = result_data or {}

        destructive_actions = {
            "Delete Partition",
            "Delete All",
            "Format Partition",
            "Format",
            "Wipe Partition",
            "Wipe Disk",
            "Clone Disk",
            "Clone/Migrate",
            "Clone/Migrate OS",
            "Clone Partition",
            "Merge",
            "Merge Partitions",
            "Initialize Disk",
            "Convert Disk",
            "Rebuild MBR",
        }
        if action in destructive_actions or action in {"Change Drive Letter", "Hide Partition"}:
            if action in {"Clone Disk", "Clone/Migrate", "Clone/Migrate OS"}:
                check_pairs = [(str(params.get("target_disk_id") or ""), "")]
            elif action == "Clone Partition":
                check_pairs = [(str(params.get("target_disk_id") or ""), str(params.get("target_partition_id") or ""))]
            elif action in {"Merge", "Merge Partitions"}:
                check_pairs = [
                    (disk_id, partition_id),
                    (disk_id, str(params.get("target_partition_id") or "")),
                ]
            else:
                check_pairs = [(disk_id, partition_id)]

            for t_disk, t_part in check_pairs:
                if not t_disk and not t_part:
                    continue
                is_prot, _ = self.is_protected_target(t_disk, t_part)
                if is_prot:
                    logger.warning("Blocked action '%s' on protected target %s / %s", action, t_disk, t_part)
                    return False

        disk, p_idx, part = self._find_disk_and_partition(disk_id, partition_id, include_discovered=False)
        if disk is None and action not in {"Clone Disk", "Clone/Migrate", "Clone/Migrate OS"}:
            return False

        if disk is not None and disk.get("is_physical") and action in destructive_actions:
            if not params.get("confirm_physical"):
                logger.warning("Blocked destructive action '%s' on unconfirmed physical drive %s", action, disk_id)
                return False

        if action == "Create Partition" and disk is not None:
            size_b = int(params.get("size") or result_data.get("size") or 10 * 1024 ** 3)
            fs = str(params.get("fs_type") or result_data.get("filesystem") or "NTFS").upper()
            label = str(params.get("label") or "New Volume").strip() or "New Volume"
            is_prim = bool(params.get("primary", True))

            # Validate MBR primary partition cap
            if disk.get("partition_table", "GPT").upper() == "MBR":
                existing_prim = sum(1 for p in disk["partitions"] if p.get("type") == "Primary")
                has_logical = any(p.get("type") == "Logical" for p in disk["partitions"])
                if is_prim and existing_prim >= (3 if has_logical else 4):
                    return False

            dl_raw = str(params.get("drive_letter") or "").strip().upper()
            try:
                dl = f"{dl_raw[0]}:" if dl_raw else self._next_drive_letter()
                if dl in self._used_drive_letters():
                    dl = self._next_drive_letter()
            except ValueError as exc:
                logger.warning("Create Partition failed: %s", exc)
                return False

            mount_dir = os.path.join(_disks_dir(), f"vol_{dl[0]}")
            os.makedirs(mount_dir, exist_ok=True)
            cluster_sz = int(params.get("cluster_size_bytes") or 4096)

            un_idx = next((i for i, p in enumerate(disk["partitions"]) if p.get("type") == "Unallocated"), -1)
            if un_idx >= 0:
                un = disk["partitions"][un_idx]
                actual_sz = min(size_b, int(un["total"]))
                rem = int(un["total"]) - actual_sz
                new_p = {
                    "device": dl,
                    "mount_point": mount_dir,
                    "file_system": fs,
                    "total": actual_sz,
                    "used": 0,
                    "free": actual_sz,
                    "percent": 0.0,
                    "label": label,
                    "type": "Primary" if is_prim else "Logical",
                    "system": False,
                    "active": False,
                    "readonly": False,
                    "hidden": False,
                    "cluster_size": cluster_sz,
                    "description": f"Created {fs} Partition",
                }
                disk["partitions"][un_idx] = new_p
                if rem > MIB:
                    disk["partitions"].insert(un_idx + 1, {
                        "device": "Unallocated",
                        "mount_point": "",
                        "file_system": "N/A",
                        "total": rem,
                        "used": 0,
                        "free": rem,
                        "percent": 0.0,
                        "label": "Unallocated",
                        "type": "Unallocated",
                        "system": False,
                        "description": "Unallocated Free Space",
                    })
                self._consolidate_unallocated(disk)
                self._sync_backing_image_layout(disk, reformat_partitions=False)
                if disk.get("image_path"):
                    LinuxDiskEngine.format_partition_slice(
                        disk["image_path"],
                        self.get_partition_offset_bytes(disk, dl),
                        actual_sz,
                        fs,
                        label=label,
                        cluster_size=cluster_sz,
                    )
                self._save()
                return True
            return False

        if action in {"Format Partition", "Format", "Change Cluster Size"} and part is not None:
            if part.get("system"):
                return False
            fs = str(params.get("fs_type") or result_data.get("filesystem") or part.get("file_system", "NTFS")).upper()
            part["file_system"] = fs
            if params.get("label"):
                part["label"] = str(params["label"]).strip()
            if params.get("cluster_size"):
                cs_val = params["cluster_size"]
                if isinstance(cs_val, int):
                    part["cluster_size"] = cs_val
                else:
                    cs_txt = str(cs_val)
                    for kb in (64, 32, 16, 8, 4, 2, 1):
                        if str(kb) in cs_txt:
                            part["cluster_size"] = kb * 1024
                            break
            if action != "Change Cluster Size":
                part["used"] = 0
                part["free"] = int(part["total"])
                part["percent"] = 0.0
                mp = part.get("mount_point")
                if mp and os.path.isdir(mp):
                    for fn in os.listdir(mp):
                        fp = os.path.join(mp, fn)
                        try:
                            shutil.rmtree(fp) if os.path.isdir(fp) else os.remove(fp)
                        except OSError as exc:
                            logger.debug("Could not wipe %s: %s", fp, exc)
                if disk and disk.get("image_path"):
                    LinuxDiskEngine.format_partition_slice(
                        disk["image_path"],
                        self.get_partition_offset_bytes(disk, part["device"]),
                        int(part["total"]),
                        fs,
                        label=part.get("label", ""),
                        cluster_size=int(part.get("cluster_size") or 4096),
                    )
            else:
                # Non-destructive cluster size update in VBR/superblock
                if disk and disk.get("image_path"):
                    LinuxDiskEngine.format_partition_slice(
                        disk["image_path"],
                        self.get_partition_offset_bytes(disk, part["device"]),
                        int(part["total"]),
                        fs,
                        label=part.get("label", ""),
                        cluster_size=int(part.get("cluster_size") or 4096),
                    )
            self._save()
            return True

        if action in {"Change Label"} and part is not None:
            part["label"] = str(params.get("label") or result_data.get("new_label") or part["label"]).strip()
            self._sync_backing_image_layout(disk)
            self._save()
            return True

        if action == "Primary to Logical" and disk is not None and part is not None:
            if disk.get("partition_table", "MBR").upper() != "MBR":
                return False
            current_type = part.get("type", "Primary")
            if current_type == "Primary":
                if part.get("active") or part.get("system"):
                    return False
                part["type"] = "Logical"
            else:
                prim_count = sum(1 for p in disk["partitions"] if p.get("type") == "Primary")
                other_logical = any(p is not part and p.get("type") == "Logical" for p in disk["partitions"])
                if prim_count >= (3 if other_logical else 4):
                    return False
                part["type"] = "Primary"
            self._sync_backing_image_layout(disk)
            self._save()
            return True

        if action == "Change Drive Letter" and part is not None:
            if part.get("system"):
                return False
            nl = str(params.get("drive_letter") or result_data.get("new_letter") or "").strip().upper()
            if nl:
                cand = f"{nl[0]}:"
                if cand != part.get("device") and cand in self._used_drive_letters():
                    return False
                part["device"] = cand
                part["hidden"] = False
                self._sync_backing_image_layout(disk)
                self._save()
                return True
            return False

        if action == "Hide Partition" and part is not None:
            if part.get("system"):
                return False
            currently_hidden = bool(part.get("hidden", False))
            if currently_hidden:
                part["hidden"] = False
                if part.get("saved_device"):
                    part["device"] = part.pop("saved_device")
            else:
                part["hidden"] = True
                if not part["device"].startswith("*:"):
                    part["saved_device"] = part["device"]
                    part["device"] = "*: (Hidden)"
            self._save()
            return True

        if action == "Set Read-Only" and part is not None:
            part["readonly"] = not bool(part.get("readonly", False))
            self._save()
            return True

        if action == "Set Active" and disk is not None and part is not None:
            for p in disk["partitions"]:
                p["active"] = False
            part["active"] = True
            self._sync_backing_image_layout(disk)
            self._save()
            return True

        if action in {"Resize / Move", "Resize/Move", "Extend/Shrink"} and disk is not None and part is not None:
            self.recalculate_offsets(disk)
            old_offset = int(part.get("start_byte", DEFAULT_FIRST_OFFSET))
            old_sz = int(part["total"])
            used_b = int(part.get("used", 0))
            new_sz = max(used_b + 64 * MIB, int(params.get("new_size") or result_data.get("new_size") or old_sz))
            new_start_param = params.get("new_start")

            # Handle start offset move into preceding unallocated slot if requested
            if new_start_param is not None and int(new_start_param) < old_offset:
                if p_idx > 0 and disk["partitions"][p_idx - 1].get("type") == "Unallocated":
                    prev_un = disk["partitions"][p_idx - 1]
                    shift = min(old_offset - int(new_start_param), int(prev_un["total"]))
                    prev_un["total"] -= shift
                    prev_un["free"] = prev_un["total"]
                    part["total"] += shift
                    old_sz = int(part["total"])

            delta = new_sz - old_sz
            if delta > 0:
                # Strict adjacency check: extend only into directly adjacent Unallocated neighbors
                taken = 0
                if p_idx + 1 < len(disk["partitions"]) and disk["partitions"][p_idx + 1].get("type") == "Unallocated":
                    next_un = disk["partitions"][p_idx + 1]
                    take = min(delta - taken, int(next_un["total"]))
                    next_un["total"] -= take
                    next_un["free"] = next_un["total"]
                    taken += take
                if taken < delta and p_idx - 1 >= 0 and disk["partitions"][p_idx - 1].get("type") == "Unallocated":
                    prev_un = disk["partitions"][p_idx - 1]
                    take = min(delta - taken, int(prev_un["total"]))
                    prev_un["total"] -= take
                    prev_un["free"] = prev_un["total"]
                    taken += take
                if taken <= 0:
                    return False
                part["total"] = old_sz + taken
            elif delta < 0:
                freed = old_sz - new_sz
                part["total"] = new_sz
                disk["partitions"].insert(p_idx + 1, {
                    "device": "Unallocated",
                    "mount_point": "",
                    "file_system": "N/A",
                    "total": freed,
                    "used": 0,
                    "free": freed,
                    "percent": 0.0,
                    "label": "Unallocated",
                    "type": "Unallocated",
                    "system": False,
                    "description": "Unallocated Free Space",
                })
            part["free"] = max(0, int(part["total"]) - int(part.get("used", 0)))
            part["percent"] = round((part.get("used", 0) / max(1, part["total"])) * 100.0, 2)
            self._consolidate_unallocated(disk)
            self._sync_backing_image_layout(disk)
            if disk.get("image_path"):
                LinuxDiskEngine.resize_filesystem_slice(
                    disk["image_path"],
                    old_offset,
                    int(part.get("start_byte", old_offset)),
                    int(part["total"]),
                    part.get("file_system", "EXT4"),
                    label=part.get("label", ""),
                    cluster_size=int(part.get("cluster_size") or 4096),
                )
            self._save()
            return True

        if action in {"Merge", "Merge Partitions"} and disk is not None and part is not None:
            if part.get("system"):
                return False
            partner_id = str(params.get("target_partition_id") or "")
            p2_idx = next((i for i, p in enumerate(disk["partitions"]) if p.get("device") == partner_id and i != p_idx), -1)
            if p2_idx >= 0 and abs(p2_idx - p_idx) == 1:
                if disk["partitions"][p2_idx].get("system"):
                    return False
                p2 = disk["partitions"].pop(p2_idx)
                part["total"] = int(part["total"]) + int(p2["total"])
                part["used"] = int(part.get("used", 0)) + int(p2.get("used", 0))
                part["free"] = max(0, int(part["total"]) - int(part["used"]))
                part["percent"] = round(part["used"] / max(1, part["total"]) * 100.0, 2)
                self._consolidate_unallocated(disk)
                self._sync_backing_image_layout(disk)
                self._save()
                return True
            return False

        if action in {"Delete Partition", "Wipe Partition"} and disk is not None and part is not None:
            if part.get("system"):
                return False
            removed = disk["partitions"].pop(p_idx)
            if action == "Delete Partition" and not params.get("wipe_data", False):
                self._state.setdefault("deleted_partitions", []).append({
                    "disk_id": disk["device"],
                    "partition": removed,
                    "deleted_at": time.strftime("%Y-%m-%d %H:%M"),
                })
            unalloc = {
                "device": "Unallocated",
                "mount_point": "",
                "file_system": "N/A",
                "total": int(removed["total"]),
                "used": 0,
                "free": int(removed["total"]),
                "percent": 0.0,
                "label": "Unallocated",
                "type": "Unallocated",
                "system": False,
                "description": "Unallocated Space",
            }
            disk["partitions"].insert(p_idx, unalloc)
            self._consolidate_unallocated(disk)
            self._sync_backing_image_layout(disk)
            self._save()
            return True

        if action in {"Wipe Disk", "Delete All"} and disk is not None:
            for p in disk["partitions"]:
                if p.get("system"):
                    return False
            for p in disk["partitions"]:
                if p.get("type") != "Unallocated":
                    mp = p.get("mount_point")
                    if mp and os.path.isdir(mp):
                        shutil.rmtree(mp, ignore_errors=True)
            disk["partitions"] = [{
                "device": "Unallocated",
                "mount_point": "",
                "file_system": "N/A",
                "total": int(disk["size_bytes"]),
                "used": 0,
                "free": int(disk["size_bytes"]),
                "percent": 0.0,
                "label": "Unallocated",
                "type": "Unallocated",
                "system": False,
                "start_byte": DEFAULT_FIRST_OFFSET,
                "description": "Unallocated Space",
            }]
            self._state["deleted_partitions"] = [
                d for d in self._state.get("deleted_partitions", [])
                if d.get("disk_id") != disk["device"]
            ]
            self._sync_backing_image_layout(disk)
            self._save()
            return True

        if action in {"Initialize Disk", "Convert Disk"} and disk is not None:
            t = str(params.get("target_partition_type") or result_data.get("partition_table") or "GPT").upper()
            target_pt = "MBR" if "MBR" in t else "GPT"
            if target_pt == "MBR":
                # Convert logicals if GPT -> MBR requires valid MBR count
                for p in disk["partitions"]:
                    if p.get("type") not in ("Unallocated", "Primary", "Logical"):
                        p["type"] = "Primary"
            disk["partition_table"] = target_pt
            self._sync_backing_image_layout(disk)
            self._save()
            return True

        if action == "Rebuild MBR" and disk is not None:
            disk["status"] = "Healthy"
            self._sync_backing_image_layout(disk)
            self._save()
            return True

        if action == "Recover Partition" and disk is not None:
            rec_list = [d for d in self._state.get("deleted_partitions", []) if d.get("disk_id") == disk["device"]]
            if rec_list:
                entry = rec_list.pop(-1)
                self._state["deleted_partitions"].remove(entry)
                restored = dict(entry["partition"])
                un_idx = next((i for i, p in enumerate(disk["partitions"]) if p.get("type") == "Unallocated" and p["total"] >= restored["total"]), -1)
                if un_idx >= 0:
                    un = disk["partitions"][un_idx]
                    rem = int(un["total"]) - int(restored["total"])
                    disk["partitions"][un_idx] = restored
                    if rem > MIB:
                        disk["partitions"].insert(un_idx + 1, {
                            "device": "Unallocated",
                            "mount_point": "",
                            "file_system": "N/A",
                            "total": rem,
                            "used": 0,
                            "free": rem,
                            "percent": 0.0,
                            "label": "Unallocated",
                            "type": "Unallocated",
                            "system": False,
                        })
                    self._consolidate_unallocated(disk)
                    self._sync_backing_image_layout(disk)
                    self._save()
                    return True
            return True

        if action in {"Clone Disk", "Clone/Migrate", "Clone/Migrate OS"}:
            src_id = str(params.get("source_disk_id") or disk_id)
            dst_id = str(params.get("target_disk_id") or "")
            src_d, _, _ = self._find_disk_and_partition(src_id, src_id)
            dst_d, _, _ = self._find_disk_and_partition(dst_id, dst_id)
            if dst_d and dst_d.get("is_physical") and not params.get("confirm_physical"):
                return False
            if dst_d and (dst_d.get("is_host_protected") or any(p.get("system") for p in dst_d.get("partitions", []))):
                return False
            if src_d and dst_d and src_d["device"] != dst_d["device"]:
                dst_d["partition_table"] = src_d["partition_table"]
                cloned_parts = []
                used_dl = self._used_drive_letters()
                running_sum = 0
                for p in src_d["partitions"]:
                    if p.get("type") == "Unallocated":
                        continue
                    if running_sum >= int(dst_d["size_bytes"]):
                        break
                    cp = dict(p)
                    new_tot = min(int(cp["total"]), int(dst_d["size_bytes"]) - running_sum)
                    cp["total"] = new_tot
                    cp["used"] = min(int(cp.get("used", 0)), new_tot)
                    cp["free"] = max(0, new_tot - cp["used"])
                    if cp.get("device") in used_dl:
                        try:
                            ndl = self._next_drive_letter()
                            used_dl.add(ndl)
                            cp["device"] = ndl
                        except ValueError:
                            return False
                    cloned_parts.append(cp)
                    running_sum += new_tot
                if int(dst_d["size_bytes"]) - running_sum > MIB:
                    rem = int(dst_d["size_bytes"]) - running_sum
                    cloned_parts.append({
                        "device": "Unallocated",
                        "mount_point": "",
                        "file_system": "N/A",
                        "total": rem,
                        "used": 0,
                        "free": rem,
                        "percent": 0.0,
                        "label": "Unallocated",
                        "type": "Unallocated",
                        "system": False,
                    })
                dst_d["partitions"] = cloned_parts
                self._consolidate_unallocated(dst_d)
                self._sync_backing_image_layout(dst_d, reformat_partitions=True)
                self._save()
                return True
            return False

        return True
