"""Unit tests for Windows integration: Win32 NVMe/temp decoders, VHD footers, Windows guards,
DiskPart script builders, Storage PowerShell discovery, elevation prompts, DiskManager WMI+VHDX merge,
Windows OS migration, and cross-platform DiskEngine dispatch.
"""

import os
import struct
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from core.disk_engine import DiskEngine
from core.disk_store import DiskStateStore
from core.operations.disk_ops.surface_test import SurfaceTestOperation
from core.windows_disk_engine import (
    GPT_GUID_EFI_SYSTEM,
    GPT_GUID_MSR,
    GPT_GUID_WINRE,
    WindowsDiskEngine,
)
from ui.disk_utils import DiskManager


class TestWindowsDiskEngine(unittest.TestCase):
    def setUp(self):
        self._prev_data_dir = os.environ.get("DISKMAN_DATA_DIR")
        self.tmpdir = tempfile.TemporaryDirectory()
        os.environ["DISKMAN_DATA_DIR"] = self.tmpdir.name
        DiskStateStore._instance = None

    def tearDown(self):
        DiskStateStore._instance = None
        if self._prev_data_dir is None:
            os.environ.pop("DISKMAN_DATA_DIR", None)
        else:
            os.environ["DISKMAN_DATA_DIR"] = self._prev_data_dir
        self.tmpdir.cleanup()

    def test_decode_nvme_health_log_and_temperature_descriptor(self):
        # Construct valid 512-byte NVMe Log Page 0x02 buffer
        buf = bytearray(512)
        buf[0] = 0  # Critical Warning = 0
        struct.pack_into("<H", buf, 1, 315)  # 315 K -> 42 C
        buf[3] = 98  # Available Spare 98%
        buf[4] = 10  # Threshold 10%
        buf[5] = 4   # Percentage Used 4%
        buf[112:128] = (45).to_bytes(16, "little")     # Power cycles
        buf[128:144] = (1234).to_bytes(16, "little")   # Power-On Hours
        buf[144:160] = (2).to_bytes(16, "little")      # Unsafe shutdowns
        buf[160:176] = (0).to_bytes(16, "little")      # Media errors
        buf[176:192] = (1).to_bytes(16, "little")      # Error log entries

        res = WindowsDiskEngine.decode_nvme_health_log(bytes(buf))
        self.assertTrue(res["available"])
        self.assertEqual(res["temperature_c"], 42)
        self.assertEqual(res["wear_percent"], 4)
        self.assertEqual(res["power_on_hours"], 1234)
        self.assertEqual(res["media_errors"], 0)
        self.assertEqual(res["health_status"], "Good")
        self.assertGreaterEqual(len(res["attributes"]), 6)

        # Warning flag triggers Caution
        buf[0] = 0x04
        res_warn = WindowsDiskEngine.decode_nvme_health_log(bytes(buf))
        self.assertEqual(res_warn["health_status"], "Caution")

        # STORAGE_TEMPERATURE_DATA_DESCRIPTOR decoder (Version, Size, Crit, Warn, InfoCount=1, ..., Temp at 26)
        desc = bytearray(36)
        struct.pack_into("<H", desc, 12, 1)   # InfoCount = 1
        struct.pack_into("<h", desc, 26, 39)  # 39 C
        self.assertEqual(WindowsDiskEngine.decode_storage_temperature_data(bytes(desc)), 39)

    def test_fixed_vhd_footer_checksum_and_sparse_attach(self):
        size_bytes = 32 * 1024 * 1024
        footer = bytearray(WindowsDiskEngine.build_fixed_vhd_footer(size_bytes))
        self.assertEqual(len(footer), 512)
        self.assertEqual(bytes(footer[0:8]), b"conectix")
        stored_chk = struct.unpack_from(">I", footer, 64)[0]
        struct.pack_into(">I", footer, 64, 0)
        expected_chk = (sum(footer) ^ 0xFFFFFFFF) & 0xFFFFFFFF
        self.assertEqual(stored_chk, expected_chk)

        vhd_path = os.path.join(self.tmpdir.name, "test.vhd")
        with patch("core.windows_disk_engine.platform.system", return_value="Windows"), \
             patch.object(WindowsDiskEngine, "is_admin", return_value=False):
            ok, msg = WindowsDiskEngine.create_and_attach_vhd(vhd_path, size_bytes, pt_table="GPT")
        self.assertTrue(ok, msg)
        self.assertTrue(os.path.exists(vhd_path))
        self.assertEqual(os.path.getsize(vhd_path), size_bytes + 512)

    def test_protected_windows_targets(self):
        with patch.object(WindowsDiskEngine, "get_system_drive_letter", return_value="C:"):
            prot, _ = WindowsDiskEngine.is_protected_windows_target(partition_id="C:")
            self.assertTrue(prot)

            for guid in (GPT_GUID_EFI_SYSTEM, GPT_GUID_MSR, GPT_GUID_WINRE):
                prot_g, _ = WindowsDiskEngine.is_protected_windows_target(
                    partition_id="Disk0Part1",
                    part_meta={"gpt_type": guid},
                )
                self.assertTrue(prot_g)

            prot_data, _ = WindowsDiskEngine.is_protected_windows_target(
                partition_id="E:",
                part_meta={"type": "Primary", "system": False, "mount_point": "E:\\"},
            )
            self.assertFalse(prot_data)

    def test_diskpart_script_builders(self):
        create_lines = WindowsDiskEngine.build_diskpart_create_script(
            disk_num=2, size_mb=20480, fs_type="NTFS", label="Projects", drive_letter="F", quick=True, primary=True
        )
        self.assertIn("select disk 2", create_lines)
        self.assertIn("create partition primary size=20480", create_lines)
        self.assertIn("assign letter=F", create_lines)
        self.assertIn('format fs=NTFS label="Projects" quick', create_lines)

        usb_lines = WindowsDiskEngine.build_diskpart_usb_flash_script(disk_num=3, label="RESCUE", fs_type="FAT32")
        self.assertEqual(usb_lines[0], "select disk 3")
        self.assertIn("clean", usb_lines)
        self.assertIn("active", usb_lines)
        self.assertIn('format fs=fat32 quick label="RESCUE"', usb_lines)

    def test_probe_smart_and_temp_windows_wmi_and_elevation_required(self):
        wmi_sample = [{
            "Serial": "S5P2NG0N12345",
            "BusType": "NVMe",
            "Health": "Healthy",
            "Temp": 38,
            "Wear": 2,
            "PowerOnHours": 410,
            "ReadErrors": 0,
            "WriteErrors": 0,
        }]
        with patch("core.windows_disk_engine.platform.system", return_value="Windows"), \
             patch.object(WindowsDiskEngine, "run_powershell_json", return_value=(True, wmi_sample, "")):
            report = WindowsDiskEngine.probe_smart_and_temp("\\\\.\\PHYSICALDRIVE0")
        self.assertTrue(report.available)
        self.assertEqual(report.temperature_c, 38)
        self.assertEqual(report.health_status, "Good")
        self.assertEqual(report.interface, "NVMe")
        self.assertFalse(report.elevation_required)

        # Access denied (non-elevated) -> Unavailable + elevation_required=True
        with patch("core.windows_disk_engine.platform.system", return_value="Windows"), \
             patch.object(WindowsDiskEngine, "is_admin", return_value=False), \
             patch.object(WindowsDiskEngine, "run_powershell_json", return_value=(False, None, "0x80041003 Access denied")):
            denied_report = WindowsDiskEngine.probe_smart_and_temp("\\\\.\\PHYSICALDRIVE0")
        self.assertFalse(denied_report.available)
        self.assertTrue(denied_report.elevation_required)
        self.assertEqual(denied_report.health_status, "Unavailable")
        self.assertIsNone(denied_report.temperature_c)

    def test_discover_physical_disks_windows_storage_json(self):
        fake_disks = [{
            "Number": 0,
            "FriendlyName": "Samsung SSD 980 PRO 1TB",
            "SerialNumber": "SSD980-001",
            "Size": 512 * 1024**3,
            "PartitionStyle": "GPT",
            "BusType": "NVMe",
            "OperationalStatus": "Online",
            "HealthStatus": "Healthy",
            "IsSystem": True,
            "IsBoot": True,
            "IsVirtual": False,
            "Partitions": [
                {
                    "PartitionNumber": 1,
                    "DriveLetter": "",
                    "Offset": 1048576,
                    "Size": 100 * 1024**2,
                    "Type": "System",
                    "GptType": f"{{{GPT_GUID_EFI_SYSTEM}}}",
                    "IsActive": True,
                    "IsBoot": True,
                    "IsSystem": True,
                    "FileSystem": "FAT32",
                    "Label": "EFI",
                    "SizeRemaining": 70 * 1024**2,
                    "AllocUnit": 1024,
                },
                {
                    "PartitionNumber": 2,
                    "DriveLetter": "C",
                    "Offset": 120 * 1024**2,
                    "Size": 300 * 1024**3,
                    "Type": "Basic",
                    "GptType": "{EBD0A0A2-B9E5-4433-87C0-68B6B72699C7}",
                    "IsActive": False,
                    "IsBoot": True,
                    "IsSystem": True,
                    "FileSystem": "NTFS",
                    "Label": "Windows",
                    "SizeRemaining": 150 * 1024**3,
                    "AllocUnit": 4096,
                },
            ],
        }]
        with patch("core.windows_disk_engine.platform.system", return_value="Windows"), \
             patch.object(WindowsDiskEngine, "get_system_drive_letter", return_value="C:"), \
             patch.object(WindowsDiskEngine, "run_powershell_json", return_value=(True, fake_disks, "")), \
             patch.object(WindowsDiskEngine, "probe_smart_and_temp", return_value=SimpleNamespace(
                 available=True, elevation_required=False, reason="", temperature_c=37,
                 health_status="Good", attributes=[], serial="SSD980-001", interface="NVMe"
             )):
            disks = WindowsDiskEngine.discover_physical_disks()

        self.assertEqual(len(disks), 1)
        d0 = disks[0]
        self.assertEqual(d0["device"], "\\\\.\\PHYSICALDRIVE0")
        self.assertEqual(d0["disk_type"], "SSD")
        self.assertTrue(d0["is_host_protected"])
        self.assertEqual(d0["temperature_c"], 37)
        # Should include EFI, C:, and trailing unallocated space
        types = [p["type"] for p in d0["partitions"]]
        self.assertIn("Unallocated", types)
        c_part = next(p for p in d0["partitions"] if p["device"] == "C:")
        self.assertEqual(c_part["cluster_size"], 4096)
        self.assertTrue(c_part["system"])

    def test_disk_manager_merges_wmi_physical_and_workspace_vhdx(self):
        store = DiskStateStore.get_instance()
        store.attach_virtual_disk("LabVHDX", size_gb=16.0, pt_table="GPT")

        fake_phys = SimpleNamespace(
            DeviceID="\\\\.\\PHYSICALDRIVE0",
            Caption="WD Black SN850",
            Model="WD Black SN850",
            Size=500 * 1024**3,
            MediaType="Fixed hard disk media",
            Status="OK",
            InterfaceType="SCSI",
            SerialNumber="WD-1234",
            Partitions=1,
            BytesPerSector=512,
            associators=lambda _rel: [],
        )
        fake_wmi = MagicMock()
        fake_wmi.Win32_DiskDrive.return_value = [fake_phys]

        dm = DiskManager()
        dm.wmi = fake_wmi
        with patch("ui.disk_utils.platform.system", return_value="Windows"), \
             patch.object(WindowsDiskEngine, "discover_physical_disks", return_value=[]):
            all_disks = dm.get_physical_disks()

        devices = [d.device for d in all_disks]
        self.assertIn("\\\\.\\PHYSICALDRIVE0", devices)
        self.assertTrue(any(d.is_virtual for d in all_disks), "Virtual VHDX workspace disks must appear alongside WMI physical drives.")

    def test_disk_engine_windows_dispatch(self):
        with patch("core.disk_engine.platform.system", return_value="Windows"), \
             patch.object(WindowsDiskEngine, "detect_removable_targets", return_value="\\\\.\\PHYSICALDRIVE4") as mock_det, \
             patch.object(WindowsDiskEngine, "probe_smart_and_temp") as mock_probe:
            self.assertEqual(DiskEngine.detect_removable_target("usb"), "\\\\.\\PHYSICALDRIVE4")
            mock_det.assert_called_once_with("usb")
            DiskEngine.probe_smart_and_temp("\\\\.\\PHYSICALDRIVE0")
            mock_probe.assert_called_once()
            self.assertTrue(DiskEngine.default_media_target("iso").endswith("diskman-rescue.iso"))

    def test_windows_os_migration_validation_and_staging(self):
        src_disk = {
            "device": "\\\\.\\PHYSICALDRIVE0",
            "size_bytes": 512 * 1024**3,
            "partitions": [
                {"device": "C:", "system": True, "used": 80 * 1024**3, "total": 200 * 1024**3, "type": "Primary"}
            ],
        }
        small_dst = {"device": "\\\\.\\PHYSICALDRIVE1", "size_bytes": 32 * 1024**3, "partitions": []}
        ok_small, msg_small, _ = WindowsDiskEngine.migrate_os_windows(src_disk, small_dst, os_only=True)
        self.assertFalse(ok_small)
        self.assertIn("smaller", msg_small.lower())

        big_dst = {
            "device": "\\\\.\\PHYSICALDRIVE1",
            "size_bytes": 256 * 1024**3,
            "partitions": [{"device": "E:", "type": "Primary", "total": 250 * 1024**3}],
        }
        staging = os.path.join(self.tmpdir.name, "win_mig")
        ok_big, _, meta = WindowsDiskEngine.migrate_os_windows(src_disk, big_dst, os_only=True, staging_dir=staging)
        self.assertTrue(ok_big)
        self.assertIn("bcdboot", meta["bcdboot_command"])
        self.assertIn("robocopy", meta["robocopy_command"])
        self.assertTrue(os.path.isfile(os.path.join(staging, "windows_migration_plan.json")))

    def test_surface_test_non_image_cross_platform_no_statvfs(self):
        op = SurfaceTestOperation("\\\\.\\PHYSICALDRIVE99", scan_type="quick")
        fake_usage = SimpleNamespace(total=100 * 1024**3, used=40 * 1024**3, free=60 * 1024**3, percent=40.0)
        with patch("psutil.disk_usage", return_value=fake_usage), \
             patch("core.operations.disk_ops.surface_test.os.statvfs", side_effect=AttributeError("no statvfs on Windows"), create=True):
            res = op.execute()
        self.assertTrue(res.success, res.message)


if __name__ == "__main__":
    unittest.main()
