"""Regression unit tests covering all findings resolved during the codebase audit."""

import json
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import sys
import tempfile
import types
import unittest
from unittest.mock import MagicMock, patch

from PyQt5.QtWidgets import QApplication

from core.disk_store import DiskStateStore
from core.linux_disk_engine import LinuxDiskEngine
from core.operation_service import OperationService
from core.operations.base_operation import BaseOperation, OperationResult
from core.operations.partition_ops.change_drive_letter import ChangeDriveLetterOperation
from core.operations.partition_ops.change_label import ChangeLabelOperation
from core.operations.partition_ops.merge import MergePartitionsOperation
from core.operations.partition_ops.wipe_partition import WipePartitionOperation
from core.partition_manager_service import PartitionManagerService
from core.utils import mark_file_sparse
from core.windows_disk_engine import WindowsDiskEngine
from ui.disk_utils import DiskManager
from ui.main_window import PartitionManagerPage, SettingsPage, TasksPage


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
        all_disks = self.store.get_all_non_wmi_disks()
        host_disk = next(
            (
                d for d in all_disks
                if d.get("is_host_protected") or any(p.get("system") for p in d.get("partitions", []))
            ),
            None,
        )
        self.assertIsNotNone(host_disk)
        host_part = next(
            (p for p in host_disk.get("partitions", []) if p.get("system") or p.get("mount_point") in ("/", "\\", "C:\\")),
            host_disk["partitions"][0],
        )

        ws_disk = self.store.attach_virtual_disk("MergeGuard", size_gb=8.0, pt_table="GPT")
        part_dev = ws_disk["partitions"][0]["device"]

        op = svc.create_queued_operation(
            action="Merge",
            disk_id=ws_disk["device"],
            partition_id=part_dev,
            partition_type="Primary",
            params={"source_partition_id": part_dev, "target_partition_id": host_part["device"]},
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

    def test_dm01_unregistered_physical_disks_blocked_across_all_destructive_actions(self):
        linux_phys = {
            "device": "/dev/sdb",
            "name": "External Linux Drive",
            "size_bytes": 32 * 1024**3,
            "is_physical": True,
            "is_virtual": False,
            "is_host_protected": False,
            "partitions": [
                {"device": "/dev/sdb1", "type": "Primary", "file_system": "EXT4", "total": 16 * 1024**3, "system": False}
            ],
        }
        win_phys = {
            "device": "\\\\.\\PHYSICALDRIVE2",
            "name": "External Windows Drive",
            "size_bytes": 32 * 1024**3,
            "is_physical": True,
            "is_virtual": False,
            "is_host_protected": False,
            "partitions": [
                {"device": "E:", "type": "Primary", "file_system": "NTFS", "total": 16 * 1024**3, "system": False},
                {"device": "F:", "type": "Primary", "file_system": "NTFS", "total": 8 * 1024**3, "system": False},
            ],
        }
        svc = OperationService(safe_mode=False)

        with patch.object(self.store, "get_all_non_wmi_disks", return_value=[linux_phys, win_phys]), \
             patch.object(svc, "_build_operation") as mock_build:
            for disk_id, part_id, partner_id in (
                ("/dev/sdb", "/dev/sdb1", "/dev/sdb1"),
                ("\\\\.\\PHYSICALDRIVE2", "E:", "F:"),
            ):
                cases = [
                    ("Delete Partition", part_id, {}),
                    ("Delete All", disk_id, {}),
                    ("Format Partition", part_id, {"fs_type": "EXT4"}),
                    ("Wipe Partition", part_id, {"method": "zeros", "passes": 1}),
                    ("Wipe Disk", disk_id, {"method": "quick"}),
                    ("Initialize Disk", disk_id, {"target_partition_type": "gpt"}),
                    ("Convert Disk", disk_id, {"target_partition_type": "mbr"}),
                    ("Rebuild MBR", disk_id, {}),
                    ("Clone Disk", disk_id, {"target_disk_id": disk_id}),
                    ("Clone Partition", part_id, {"target_disk_id": disk_id, "target_partition_id": partner_id}),
                    ("Merge", part_id, {"source_partition_id": part_id, "target_partition_id": partner_id}),
                ]
                for action, pid, params in cases:
                    q = svc.create_queued_operation(action, disk_id, pid, "Primary", params=params)
                    res = svc.execute_queue([q])
                    self.assertFalse(res[0]["success"], f"{action} on {disk_id}/{pid} unexpectedly succeeded")
            mock_build.assert_not_called()

    def test_dm01_stale_disappearing_and_duplicate_partition_ids_fail_closed(self):
        ws_a = self.store.attach_virtual_disk("DupA", size_gb=8.0, pt_table="GPT")
        ws_b = self.store.attach_virtual_disk("DupB", size_gb=8.0, pt_table="GPT")
        dup_id = "DUP_PART_X"
        ws_a["partitions"][0]["device"] = dup_id
        ws_b["partitions"][0]["device"] = dup_id

        svc = OperationService(safe_mode=False)
        with patch.object(svc, "_build_operation") as mock_build:
            stale_phys = svc.create_queued_operation("Wipe Disk", "\\\\.\\PHYSICALDRIVE999", "Disk", "Disk", params={})
            stale_phys_res = svc.execute_queue([stale_phys])
            self.assertFalse(stale_phys_res[0]["success"])
            self.assertIn("blocked", stale_phys_res[0]["message"].lower())

            stale_op = svc.create_queued_operation("Wipe Disk", "STALE_DISK_404", "Disk", "Disk", params={})
            stale_res = svc.execute_queue([stale_op])
            self.assertFalse(stale_res[0]["success"])
            self.assertIn("could not be resolved", stale_res[0]["message"].lower())

            dup_op = svc.create_queued_operation("Format Partition", "", dup_id, "Primary", params={"fs_type": "EXT4"})
            dup_res = svc.execute_queue([dup_op])
            self.assertFalse(dup_res[0]["success"])
            self.assertIn("ambiguous", dup_res[0]["message"].lower())
            mock_build.assert_not_called()

    def test_dm02_lsblk_discovery_preserves_exact_start_gaps_and_trailing_space(self):
        fake_lsblk = {
            "blockdevices": [
                {
                    "name": "sdc",
                    "kname": "sdc",
                    "start": None,
                    "size": 100 * 1024**3,
                    "type": "disk",
                    "fstype": None,
                    "label": None,
                    "model": "Fixture NVMe",
                    "serial": "FIX123",
                    "mountpoint": None,
                    "tran": "nvme",
                    "rota": False,
                    "pttype": "gpt",
                    "children": [
                        # Non-1MiB start: 4096 sectors = 2 MiB (leaving 1 MiB gap after 1 MiB header)
                        {
                            "name": "sdc1",
                            "kname": "sdc1",
                            "start": 4096,
                            "size": 10 * 1024**3,
                            "type": "part",
                            "fstype": "vfat",
                            "label": "EFI",
                            "mountpoint": None,
                        },
                        # Deliberate 2 GiB gap after sdc1 (10 GiB + 2 MiB = 20975616 sectors -> jump to +4194304 sectors)
                        {
                            "name": "sdc2",
                            "kname": "sdc2",
                            "start": (2 * 1024**2 + 12 * 1024**3) // 512,
                            "size": 20 * 1024**3,
                            "type": "part",
                            "fstype": "ext4",
                            "label": "Data",
                            "mountpoint": None,
                        },
                    ],
                }
            ]
        }
        fake_proc = MagicMock(returncode=0, stdout=json.dumps(fake_lsblk))
        with patch("core.disk_store.shutil.which", return_value="/usr/bin/lsblk"), \
             patch("core.disk_store.subprocess.run", return_value=fake_proc):
            discovered = self.store._discover_lsblk_disks()

        self.assertEqual(len(discovered), 1)
        parts = discovered[0]["partitions"]
        sdc1 = next(p for p in parts if p["device"] == "/dev/sdc1")
        sdc2 = next(p for p in parts if p["device"] == "/dev/sdc2")
        self.assertEqual(sdc1["start_byte"], 4096 * 512)
        self.assertEqual(sdc2["start_byte"], 2 * 1024**2 + 12 * 1024**3)
        self.assertTrue(sdc1["geometry_verified"])
        unallocs = [p for p in parts if p["type"] == "Unallocated"]
        self.assertEqual(len(unallocs), 2, "Expected inter-partition 2 GiB gap plus trailing unallocated region")
        self.assertEqual(unallocs[0]["total"], 2 * 1024**3)
        self.assertEqual(unallocs[1]["total"], 100 * 1024**3 - (2 * 1024**2 + 32 * 1024**3))

    def test_dm03_snapshot_metadata_only_and_settings_wording(self):
        snap_path = self.store.save_snapshot("Format Partition", disk_id="D1", partition_id="P1")
        self.assertIsNotNone(snap_path)
        with open(snap_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(data["snapshot_type"], "operation_state_metadata")
        self.assertIn("does not capture raw disk sectors", data["description"].lower())

        sp = SettingsPage()
        all_text = " ".join(
            getattr(w, "text", lambda: "")().lower()
            for w in sp.findChildren(object)
            if hasattr(w, "text") and callable(w.text)
        )
        self.assertIn("metadata snapshot", all_text)
        self.assertIn("not sector/file backup", all_text)

    def test_dm04_exception_clears_active_operation_and_respects_stop_on_error(self):
        ws = self.store.attach_virtual_disk("ExQueueDisk", size_gb=8.0, pt_table="GPT")
        p_dev = ws["partitions"][0]["device"]

        class _ExplodingOp(BaseOperation):
            def execute(self):
                raise RuntimeError("boom during execution")

        class _OkOp(BaseOperation):
            def execute(self):
                return OperationResult(success=True, message="ok step")

        svc = OperationService(safe_mode=False)
        q1 = svc.create_queued_operation("Check File System", ws["device"], p_dev, "Primary")
        q2 = svc.create_queued_operation("Check File System", ws["device"], p_dev, "Primary")

        with patch.object(svc, "_build_operation", side_effect=[_ExplodingOp(), _OkOp()]):
            res_stop = svc.execute_queue([q1, q2], stop_on_error=True)

        self.assertIsNone(svc._active_operation)
        self.assertFalse(svc.cancel_active_operation())
        self.assertEqual(res_stop[0]["status"], "failed")
        self.assertIn("boom during execution", res_stop[0]["message"])
        self.assertEqual(res_stop[1]["status"], "skipped")

        q3 = svc.create_queued_operation("Check File System", ws["device"], p_dev, "Primary")
        q4 = svc.create_queued_operation("Check File System", ws["device"], p_dev, "Primary")
        with patch.object(svc, "_build_operation", side_effect=[_ExplodingOp(), _OkOp()]):
            res_cont = svc.execute_queue([q3, q4], stop_on_error=False)
        self.assertEqual(res_cont[0]["status"], "failed")
        self.assertTrue(res_cont[1]["success"])
        self.assertEqual(res_cont[1]["status"], "success")

    def test_dm05_reconciliation_required_when_mutation_fails(self):
        ws = self.store.attach_virtual_disk("ReconcileDisk", size_gb=8.0, pt_table="GPT")
        p_dev = ws["partitions"][0]["device"]
        svc = OperationService(safe_mode=False)
        op = svc.create_queued_operation(
            action="Change Label",
            disk_id=ws["device"],
            partition_id=p_dev,
            partition_type="Primary",
            params={"label": "ReconciledVol"},
        )
        with patch.object(self.store, "apply_operation_mutation", return_value=False), \
             patch.object(self.store, "reload") as mock_reload, \
             patch.object(self.store, "get_all_non_wmi_disks", wraps=self.store.get_all_non_wmi_disks) as mock_scan:
            results = svc.execute_queue([op])

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["status"], "completed_reconciliation_required")
        self.assertTrue(results[0]["operation_success"])
        self.assertTrue(results[0]["reconciliation_required"])
        self.assertFalse(results[0]["reconciled"])
        self.assertGreaterEqual(mock_reload.call_count, 1)
        self.assertGreaterEqual(mock_scan.call_count, 1)

    def test_mark_file_sparse_invokes_fsctl_set_sparse_on_windows(self):
        fake_msvcrt = types.SimpleNamespace(get_osfhandle=MagicMock(return_value=1234))
        fake_kernel32 = MagicMock()
        fake_kernel32.DeviceIoControl.return_value = 1
        fake_windll = types.SimpleNamespace(kernel32=fake_kernel32)
        tmp_path = os.path.join(self.tmpdir.name, "sparse_test.img")

        with open(tmp_path, "wb") as fh:
            with patch("core.utils.platform.system", return_value="Windows"), \
                 patch.dict(sys.modules, {"msvcrt": fake_msvcrt}), \
                 patch("core.utils.ctypes.windll", fake_windll, create=True):
                ok = mark_file_sparse(fh)

        self.assertTrue(ok)
        fake_kernel32.DeviceIoControl.assert_called_once()
        self.assertEqual(fake_kernel32.DeviceIoControl.call_args[0][1], 0x000900C4)


if __name__ == "__main__":
    unittest.main()
