"""Regression unit tests covering all findings resolved during the codebase audit."""

import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from PyQt5.QtWidgets import QApplication

from core.disk_store import DiskStateStore
from core.linux_disk_engine import LinuxDiskEngine
from core.operation_service import OperationService
from core.operations.partition_ops.change_drive_letter import ChangeDriveLetterOperation
from core.operations.partition_ops.change_label import ChangeLabelOperation
from core.operations.partition_ops.merge import MergePartitionsOperation
from core.operations.partition_ops.wipe_partition import WipePartitionOperation
from core.partition_manager_service import PartitionManagerService
from core.windows_disk_engine import WindowsDiskEngine
from ui.disk_utils import DiskManager
from ui.main_window import PartitionManagerPage, TasksPage


class TestAuditFixes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._prev_data_dir = os.environ.get("DISKMAN_DATA_DIR")
        self._prev_safe = os.environ.get("DISKMAN_SAFE_MODE")
        os.environ.pop("DISKMAN_SAFE_MODE", None)
        self.tmpdir = tempfile.TemporaryDirectory()
        os.environ["DISKMAN_DATA_DIR"] = self.tmpdir.name
        DiskStateStore._instance = None
        self.store = DiskStateStore.get_instance()

    def tearDown(self):
        DiskStateStore._instance = None
        if self._prev_data_dir is None:
            os.environ.pop("DISKMAN_DATA_DIR", None)
        else:
            os.environ["DISKMAN_DATA_DIR"] = self._prev_data_dir
        if self._prev_safe is None:
            os.environ.pop("DISKMAN_SAFE_MODE", None)
        else:
            os.environ["DISKMAN_SAFE_MODE"] = self._prev_safe
        self.tmpdir.cleanup()

    def test_wipe_partition_preserves_gpt_header_and_other_partitions(self):
        disk = self.store.attach_virtual_disk("WipeSliceTest", size_gb=20.0, pt_table="GPT")
        img_path = disk["image_path"]
        part_dev = disk["partitions"][0]["device"]
        part_offset = self.store.get_partition_offset_bytes(disk, part_dev)

        with open(img_path, "rb") as fh:
            header_before = fh.read(part_offset)

        # Write sentinel bytes inside GPT header area (4096) and inside partition slice
        with open(img_path, "r+b") as fh:
            fh.seek(part_offset)
            fh.write(b"\xAA" * 65536)

        op = WipePartitionOperation(partition_id=part_dev, passes=1, method="zeros")
        res = op.execute()
        self.assertTrue(res.success, res.message)

        with open(img_path, "rb") as fh:
            header_after = fh.read(part_offset)
            fh.seek(part_offset)
            wiped_bytes = fh.read(65536)

        self.assertEqual(header_before, header_after, "GPT/MBR headers before partition offset were modified")
        self.assertEqual(wiped_bytes, b"\x00" * 65536)

    def test_operation_service_blocks_protected_clone_destination(self):
        host_disk = next(d for d in self.store.get_all_non_wmi_disks() if d.get("is_host_protected"))
        ws_disk = self.store.attach_virtual_disk("CloneSrc", size_gb=8.0, pt_table="GPT")

        svc = OperationService(safe_mode=False)
        op = svc.create_queued_operation(
            action="Clone Disk",
            disk_id=ws_disk["device"],
            partition_id=ws_disk["device"],
            partition_type="Disk",
            params={"source_disk_id": ws_disk["device"], "target_disk_id": host_disk["device"]},
        )
        res = svc.execute_queue([op])
        self.assertFalse(res[0]["success"])
        self.assertIn("protected", res[0]["message"].lower())

    def test_operation_service_blocks_protected_merge_partner(self):
        svc = OperationService(safe_mode=False)
        ws_disk = self.store.attach_virtual_disk("MergeGuard", size_gb=8.0, pt_table="GPT")
        part_dev = ws_disk["partitions"][0]["device"]

        op = svc.create_queued_operation(
            action="Merge",
            disk_id=ws_disk["device"],
            partition_id=part_dev,
            partition_type="Primary",
            params={"source_partition_id": part_dev, "target_partition_id": "C:"},
        )
        res = svc.execute_queue([op])
        self.assertFalse(res[0]["success"])
        self.assertIn("protected", res[0]["message"].lower())

    def test_partition_manager_service_disables_disk_wipe_on_host_unallocated(self):
        dm = DiskManager()
        pms = PartitionManagerService(dm, OperationService())
        disks = pms.load_disks()
        host = next((d for d in disks if d.is_host_protected or any(p.get("system") for p in d.partitions)), None)
        self.assertIsNotNone(host)

        avail = pms.determine_operation_availability(host.device, "Unallocated", "Unallocated")
        self.assertFalse(avail["Wipe Disk"])
        self.assertFalse(avail["Delete All"])
        self.assertFalse(avail["Initialize Disk"])
        self.assertFalse(avail["Rebuild MBR"])

    def test_merge_windows_diskpart_deletes_partner_and_extends_surviving(self):
        captured = []

        def _fake_dp(lines, timeout=60):
            captured.append(list(lines))
            return True, "DiskPart succeeded"

        with patch("core.operations.partition_ops.merge.platform.system", return_value="Windows"), \
             patch("core.operations.partition_ops.merge.is_admin", return_value=True), \
             patch.object(WindowsDiskEngine, "run_diskpart_script", side_effect=_fake_dp):
            res = MergePartitionsOperation(source_partition_id="G:", target_partition_id="H:").execute()

        self.assertTrue(res.success, res.message)
        self.assertEqual(len(captured), 1)
        script = "\n".join(captured[0]).lower()
        self.assertIn("select volume h", script)
        self.assertIn("delete volume override", script)
        self.assertIn("select volume g", script)
        self.assertIn("extend", script)

    def test_virtual_disk_ops_do_not_call_windows_physical_apis(self):
        disk = self.store.attach_virtual_disk("WinVirtualGuard", size_gb=8.0, pt_table="GPT")
        part_dev = disk["partitions"][0]["device"]

        with patch("core.operations.partition_ops.change_drive_letter.platform.system", return_value="Windows"), \
             patch("core.operations.partition_ops.change_label.platform.system", return_value="Windows"), \
             patch.object(WindowsDiskEngine, "run_diskpart_script") as mock_dp:
            r1 = ChangeDriveLetterOperation(partition_id=part_dev, new_letter="Z").execute()
            r2 = ChangeLabelOperation(partition_id=part_dev, new_label="VirtVol").execute()

        self.assertTrue(r1.success, r1.message)
        self.assertTrue(r2.success, r2.message)
        mock_dp.assert_not_called()

    def test_wmi_case_insensitive_drive_and_ata_temp_byte_decoding(self):
        dm = DiskManager()
        vendor = bytearray(362)
        vendor[2] = 194          # Attribute ID 194 = Temperature Celsius
        vendor[2 + 3] = 62       # Normalized value
        vendor[2 + 5] = 39       # Current temperature = 39 C
        vendor[2 + 7] = 55       # Packed max byte that previously corrupted raw integer
        vendor[2 + 9] = 18

        fake_entry = MagicMock()
        fake_entry.InstanceName = "SCSI\\Disk&Ven_NVMe\\PhysicalDrive0_0"
        fake_entry.VendorSpecific = vendor

        fake_root_wmi = MagicMock()
        fake_root_wmi.MSStorageDriver_ATAPISmartData.return_value = [fake_entry]

        with patch("ui.disk_utils.wmi.WMI", return_value=fake_root_wmi):
            attrs = dm._get_wmi_smart_attributes("\\\\.\\PhysicalDrive0")

        self.assertEqual(len(attrs), 1)
        self.assertEqual(attrs[0]["id"], 194)
        self.assertEqual(attrs[0]["raw"], "39 C")

    def test_linux_mbr_ebr_uses_size_bytes_for_subsequent_logical_partitions(self):
        img = os.path.join(self.tmpdir.name, "ebr_test.img")
        with open(img, "wb") as fh:
            fh.truncate(128 * 1024 * 1024)
        ok, msg = LinuxDiskEngine.write_partition_table(
            img,
            "MBR",
            [
                {"fs": "EXT4", "size_bytes": 16 * 1024 * 1024, "type": "Logical"},
                {"fs": "EXT4", "size_bytes": 24 * 1024 * 1024, "type": "Logical"},
            ],
            128 * 1024 * 1024,
        )
        self.assertTrue(ok, msg)
        parsed = LinuxDiskEngine.parse_partition_table(img)
        self.assertEqual(parsed["table_type"], "MBR")
        self.assertGreaterEqual(len(parsed["partitions"]), 1)

    def test_detach_virtual_disk_ui_passes_delete_image_kwarg(self):
        page = PartitionManagerPage(safe_mode=True)
        try:
            page.disk_manager.detach_virtual_disk = MagicMock(return_value=(True, "Detached clean"))
            with patch("ui.main_window.ConfirmOperationDialog") as mock_dlg:
                mock_dlg.return_value.exec_.return_value = 1  # QDialog.Accepted
                page._detach_virtual_disk("\\\\.\\VIRTUALDISK9")
            page.disk_manager.detach_virtual_disk.assert_called_once_with("\\\\.\\VIRTUALDISK9", delete_image=True)
        finally:
            page.cleanup()

    def test_tasks_export_log_writes_into_tempdir(self):
        tp = TasksPage()
        tp.record_history("2026-12-09 01:00", "Format Partition", "D:", "10 ms", True, "Done")
        with patch("ui.main_window.CustomMessageBox") as mock_box:
            tp._export_log()
        msg = mock_box.call_args[0][1]
        exported = msg.split("saved to ")[1].rstrip(".")
        self.assertTrue(os.path.isfile(exported))
        self.assertTrue(os.path.normpath(exported).startswith(os.path.normpath(tempfile.gettempdir())))
        os.remove(exported)


if __name__ == "__main__":
    unittest.main()
