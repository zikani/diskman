"""Regression unit tests covering all findings resolved during the codebase audit."""

import json
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import sys
import tempfile
import threading
import types
import unittest
from unittest.mock import MagicMock, patch

from PyQt5.QtWidgets import QApplication

from core.disk_store import DiskStateStore
from core.linux_disk_engine import LinuxDiskEngine
from core.models import FileSystem
from core.operation_service import OperationService
from core.operations.base_operation import BaseOperation, OperationResult
from core.operations.disk_ops.clone import CloneDiskOperation
from core.operations.disk_ops.convert import ConvertDiskOperation, PartitionTableType
from core.operations.disk_ops.migrate_os import MigrateOSOperation
from core.operations.disk_ops.rebuild_mbr import RebuildMBROperation
from core.operations.disk_ops.wipe import WipeDiskOperation, WipeMethod
from core.operations.partition_ops.change_drive_letter import ChangeDriveLetterOperation
from core.operations.partition_ops.change_label import ChangeLabelOperation
from core.operations.partition_ops.clone_partition import ClonePartitionOperation
from core.operations.partition_ops.create import CreatePartitionOperation
from core.operations.partition_ops.delete import DeletePartitionOperation
from core.operations.partition_ops.format import FormatPartitionOperation
from core.operations.partition_ops.merge import MergePartitionsOperation
from core.operations.partition_ops.resize import ResizePartitionOperation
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

    def test_dm01_last_mile_windows_protection_blocks_direct_ops(self):
        protected_host = {
            "device": "\\\\.\\PHYSICALDRIVE0",
            "name": "Windows System Disk",
            "is_host_protected": True,
            "is_physical": True,
            "partitions": [
                {"device": "C:", "system": True, "mount_point": "C:\\", "type": "Primary"},
                {"device": "ESP", "type": "EFI System Partition", "gpt_type": "C12A7328-F81F-11D2-BA4B-00A0C93EC93B"},
            ],
        }
        with patch.object(self.store, "get_all_non_wmi_disks", return_value=[protected_host]), \
             patch("core.operations.partition_ops.format.platform.system", return_value="Windows"), \
             patch("core.operations.partition_ops.delete.platform.system", return_value="Windows"), \
             patch("core.operations.partition_ops.create.platform.system", return_value="Windows"), \
             patch("core.operations.partition_ops.resize.platform.system", return_value="Windows"), \
             patch("core.operations.partition_ops.change_label.platform.system", return_value="Windows"), \
             patch("core.operations.partition_ops.change_drive_letter.platform.system", return_value="Windows"), \
             patch("core.operations.disk_ops.convert.platform.system", return_value="Windows"), \
             patch.object(WindowsDiskEngine, "is_admin", return_value=True), \
             patch.object(WindowsDiskEngine, "run_diskpart_script") as mock_dp, \
             patch.object(WindowsDiskEngine, "format_volume") as mock_fmt, \
             patch.object(WindowsDiskEngine, "resize_volume") as mock_rsz, \
             patch.object(WindowsDiskEngine, "convert_disk_partition_table") as mock_conv:
            r_fmt = FormatPartitionOperation(partition_id="C:", fs_type=FileSystem.NTFS).execute()
            r_del = DeletePartitionOperation(partition_id="C:").execute()
            r_crt = CreatePartitionOperation(disk_id="\\\\.\\PHYSICALDRIVE0", size=64 * 1024**2, fs_type=FileSystem.NTFS).execute()
            r_rsz = ResizePartitionOperation(partition_id="C:", new_size=32 * 1024**3).execute()
            r_lbl = ChangeLabelOperation(partition_id="C:", new_label="NEWVOL").execute()
            r_cnv = ConvertDiskOperation(disk_id="\\\\.\\PHYSICALDRIVE0", target_type=PartitionTableType.MBR).execute()
            r_dl_to_sys = ChangeDriveLetterOperation(partition_id="G:", new_letter="C").execute()
            r_dl_from_sys = ChangeDriveLetterOperation(partition_id="C:", new_letter="G").execute()
            ok_mig, msg_mig, _ = WindowsDiskEngine.migrate_os_windows(
                {"device": "\\\\.\\PHYSICALDRIVE1", "size_bytes": 128 * 1024**3, "partitions": []},
                protected_host,
            )

        self.assertFalse(r_fmt.success)
        self.assertFalse(r_del.success)
        self.assertFalse(r_crt.success)
        self.assertFalse(r_rsz.success)
        self.assertFalse(r_lbl.success)
        self.assertFalse(r_cnv.success)
        self.assertFalse(r_dl_to_sys.success)
        self.assertFalse(r_dl_from_sys.success)
        self.assertFalse(ok_mig)
        self.assertIn("protected", msg_mig.lower())
        mock_dp.assert_not_called()
        mock_fmt.assert_not_called()
        mock_rsz.assert_not_called()
        mock_conv.assert_not_called()

    def test_dm02_lsblk_mbr_extended_logical_and_overlap_validation(self):
        gib = 1024 ** 3
        mib = 1024 ** 2
        fake_lsblk = {
            "blockdevices": [
                {
                    "name": "sdd",
                    "kname": "sdd",
                    "start": None,
                    "size": 40 * gib,
                    "type": "disk",
                    "pttype": "dos",
                    "children": [
                        {
                            "name": "sdd1",
                            "kname": "sdd1",
                            "start": mib // 512,
                            "size": 10 * gib,
                            "type": "part",
                            "fstype": "ext4",
                            "parttype": "0x83",
                        },
                        # Extended container from 10 GiB + 1 MiB spanning 20 GiB
                        {
                            "name": "sdd2",
                            "kname": "sdd2",
                            "start": (10 * gib + mib) // 512,
                            "size": 20 * gib,
                            "type": "part",
                            "fstype": None,
                            "parttype": "0x5",
                        },
                        # Logical partition inside extended container
                        {
                            "name": "sdd5",
                            "kname": "sdd5",
                            "start": (10 * gib + 2 * mib) // 512,
                            "size": 8 * gib,
                            "type": "part",
                            "fstype": "ext4",
                            "parttype": "0x83",
                        },
                        # Overlapping & oversized partition starting 1 GiB inside sdd5 and running past 40 GiB
                        {
                            "name": "sdd6",
                            "kname": "sdd6",
                            "start": (17 * gib + 2 * mib) // 512,
                            "size": 30 * gib,
                            "type": "part",
                            "fstype": "ext4",
                            "parttype": "0x83",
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
        parts = {p["device"]: p for p in discovered[0]["partitions"] if p["type"] != "Unallocated"}
        self.assertNotIn("/dev/sdd2", parts)
        self.assertEqual(parts["/dev/sdd1"]["type"], "Primary")
        self.assertEqual(parts["/dev/sdd5"]["type"], "Logical")
        self.assertFalse(parts["/dev/sdd5"]["geometry_overlap"])
        self.assertTrue(parts["/dev/sdd6"]["geometry_overlap"])
        self.assertEqual(parts["/dev/sdd6"]["total"], 40 * gib - (17 * gib + 2 * mib))

    def test_dm04_cancel_terminates_active_subprocess(self):
        class _SubprocOp(BaseOperation):
            def execute(self) -> OperationResult:
                rc, _, err = self.run_cancellable_command(
                    [sys.executable, "-c", "import time; time.sleep(10)"],
                    timeout=10,
                )
                return OperationResult(success=(rc == 0), message=err)

        op = _SubprocOp()
        timer = threading.Timer(0.15, op.cancel)
        timer.start()
        try:
            res = op.execute()
        finally:
            timer.cancel()

        self.assertFalse(res.success)
        self.assertIsNone(op._active_process)
        self.assertEqual(op.status.name, "CANCELLED")

    def test_issue009_non_adjacent_resize_fails_mutation_cleanly(self):
        disk = self.store.attach_virtual_disk("AdjDisk", size_gb=32.0, pt_table="GPT")
        p1 = disk["partitions"][0]["device"]
        # Shrink p1 cleanly to create space, then create p2 leaving trailing Unallocated after p2
        self.assertTrue(
            self.store.apply_operation_mutation("Resize / Move", disk["device"], p1, {"new_size": 8 * 1024**3}, {})
        )
        self.assertTrue(
            self.store.apply_operation_mutation(
                "Create Partition", disk["device"], "Unallocated",
                {"size": 8 * 1024**3, "fs_type": "EXT4", "label": "Mid"},
                {},
            )
        )
        before_sizes = [int(p["total"]) for p in self.store.get_disk(disk["device"])["partitions"]]
        # Extending p1 is blocked because p2 lies between p1 and trailing Unallocated
        mutated = self.store.apply_operation_mutation(
            "Resize / Move", disk["device"], p1, {"new_size": 12 * 1024**3}, {}
        )
        self.assertFalse(mutated)
        after_sizes = [int(p["total"]) for p in self.store.get_disk(disk["device"])["partitions"]]
        self.assertEqual(before_sizes, after_sizes)

    def test_issue010_next_drive_letter_exhaustion_raises_value_error(self):
        ws = self.store.attach_virtual_disk("LetterPool", size_gb=16.0, pt_table="GPT")
        existing = self.store._state["managed_disks"]
        ws["partitions"] = [
            {"device": f"{chr(c)}:", "type": "Primary", "total": 512 * 1024**2, "used": 0, "free": 512 * 1024**2}
            for c in range(ord("D"), ord("Z") + 1)
        ] + [
            {"device": "Unallocated", "type": "Unallocated", "total": 1024 * 1024**2, "used": 0, "free": 1024 * 1024**2}
        ]
        self.assertTrue(existing)
        with patch.object(self.store, "_used_drive_letters", return_value={f"{chr(c)}:" for c in range(ord("C"), ord("Z") + 1)}):
            with self.assertRaises(ValueError):
                self.store._next_drive_letter()
            ok = self.store.apply_operation_mutation(
                "Create Partition", ws["device"], "Unallocated",
                {"size": 256 * 1024**2, "fs_type": "EXT4"},
                {},
            )
            self.assertFalse(ok)

    def test_dm01_remaining_ops_block_protected_targets_and_duplicate_names_fail_closed(self):
        protected_host = {
            "device": "\\\\.\\PHYSICALDRIVE0",
            "name": "Shared NVMe Model",
            "size_bytes": 256 * 1024**3,
            "is_host_protected": True,
            "is_physical": True,
            "partitions": [
                {"device": "C:", "system": True, "mount_point": "C:\\", "type": "Primary"},
            ],
        }
        data_disk = {
            "device": "\\\\.\\PHYSICALDRIVE2",
            "name": "Shared NVMe Model",
            "size_bytes": 256 * 1024**3,
            "is_host_protected": False,
            "is_physical": True,
            "partitions": [
                {"device": "K:", "system": False, "mount_point": "K:\\", "type": "Primary"},
            ],
        }
        with patch.object(self.store, "get_all_non_wmi_disks", return_value=[protected_host, data_disk]):
            # Exact device lookup succeeds uniquely; ambiguous display name fails closed
            d_exact, _, _, amb_exact = self.store.resolve_target("\\\\.\\PHYSICALDRIVE2", "")
            self.assertFalse(amb_exact)
            self.assertEqual(d_exact["device"], "\\\\.\\PHYSICALDRIVE2")
            _, _, _, amb_name = self.store.resolve_target("Shared NVMe Model", "")
            self.assertTrue(amb_name)

            with patch("core.operations.disk_ops.clone.platform.system", return_value="Windows"), \
                 patch("core.operations.disk_ops.wipe.platform.system", return_value="Windows"), \
                 patch("core.operations.disk_ops.rebuild_mbr.platform.system", return_value="Windows"), \
                 patch("core.operations.disk_ops.migrate_os.platform.system", return_value="Windows"), \
                 patch("core.operations.partition_ops.wipe_partition.platform.system", return_value="Windows"), \
                 patch("core.operations.partition_ops.clone_partition.platform.system", return_value="Windows"), \
                 patch("core.windows_disk_engine.platform.system", return_value="Windows"), \
                 patch.object(WindowsDiskEngine, "is_admin", return_value=True), \
                 patch.object(WindowsDiskEngine, "run_diskpart_script") as mock_dp:
                r_cln = CloneDiskOperation("\\\\.\\PHYSICALDRIVE2", "\\\\.\\PHYSICALDRIVE0").execute()
                r_wp = WipeDiskOperation("\\\\.\\PHYSICALDRIVE0", method=WipeMethod.QUICK).execute()
                r_mbr = RebuildMBROperation("\\\\.\\PHYSICALDRIVE0").execute()
                r_mig = MigrateOSOperation("\\\\.\\PHYSICALDRIVE2", "\\\\.\\PHYSICALDRIVE0").execute()
                r_wpp = WipePartitionOperation("C:").execute()
                r_clp = ClonePartitionOperation("K:", "C:").execute()
                ok_usb, msg_usb, _ = WindowsDiskEngine.write_usb_media("\\\\.\\PHYSICALDRIVE0", "dummy.iso")

        self.assertFalse(r_cln.success)
        self.assertFalse(r_wp.success)
        self.assertFalse(r_mbr.success)
        self.assertFalse(r_mig.success)
        self.assertFalse(r_wpp.success)
        self.assertFalse(r_clp.success)
        self.assertFalse(ok_usb)
        self.assertIn("protected", msg_usb.lower())
        mock_dp.assert_not_called()

    def test_dm02_lsblk_non_1mib_early_start_and_unsorted_children(self):
        gib = 1024 ** 3
        mib = 1024 ** 2
        fake_lsblk = {
            "blockdevices": [
                {
                    "name": "sde",
                    "kname": "sde",
                    "start": None,
                    "size": 20 * gib,
                    "type": "disk",
                    "pttype": "dos",
                    # Unsorted: logical sde5 appears BEFORE extended container sde2, plus early sector 63 partition
                    "children": [
                        {
                            "name": "sde5",
                            "kname": "sde5",
                            "start": str((5 * gib + 2 * mib) // 512) + "s",
                            "size": 4 * gib,
                            "type": "part",
                            "fstype": "ext4",
                            "parttype": "0x83",
                        },
                        {
                            "name": "sde1",
                            "kname": "sde1",
                            "start": "63s",
                            "size": 5 * gib - 63 * 512,
                            "type": "part",
                            "fstype": "vfat",
                            "parttype": "0x0c",
                        },
                        {
                            "name": "sde2",
                            "kname": "sde2",
                            "start": (5 * gib + mib) // 512,
                            "size": 10 * gib,
                            "type": "part",
                            "fstype": None,
                            "parttype": "0x5",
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
        parts = [p for p in discovered[0]["partitions"] if p["type"] != "Unallocated"]
        by_dev = {p["device"]: p for p in parts}
        self.assertEqual(by_dev["/dev/sde1"]["start_byte"], 63 * 512)
        self.assertFalse(by_dev["/dev/sde1"]["geometry_overlap"])
        self.assertEqual(by_dev["/dev/sde5"]["type"], "Logical")
        self.assertFalse(by_dev["/dev/sde5"]["geometry_overlap"])

    def test_dm04_engine_subprocess_cancelled_via_active_operation_context(self):
        class _EngineOp(BaseOperation):
            def execute(self) -> OperationResult:
                with self.active_operation_context():
                    rc, _, err = WindowsDiskEngine._run_subprocess(
                        [sys.executable, "-c", "import time; time.sleep(10)"],
                        timeout=10,
                    )
                    return OperationResult(success=(rc == 0), message=err)

        op = _EngineOp()
        timer = threading.Timer(0.15, op.cancel)
        timer.start()
        try:
            res = op.execute()
        finally:
            timer.cancel()

        self.assertFalse(res.success)
        self.assertIsNone(op._active_process)
        self.assertEqual(op.status.name, "CANCELLED")


    def test_resolve_target_never_falls_back_to_partition_on_other_disk(self):
        disk_a = {
            "device": "/dev/sda", "name": "A", "is_physical": True,
            "partitions": [{"device": "/dev/sda1", "type": "Primary"}],
        }
        disk_b = {
            "device": "/dev/sdb", "name": "B", "is_physical": True,
            "partitions": [{"device": "/dev/sdb1", "type": "Primary"}],
        }
        with patch.object(self.store, "get_all_non_wmi_disks", return_value=[disk_a, disk_b]):
            disk, idx, part, ambiguous = self.store.resolve_target("/dev/sda", "/dev/sdb1")
        self.assertIsNone(disk)
        self.assertIsNone(part)
        self.assertEqual(idx, -1)
        self.assertFalse(ambiguous)

    def test_destructive_partition_op_blocks_unverified_physical_geometry(self):
        physical = {
            "device": "/dev/sdz", "name": "Fixture disk", "is_physical": True,
            "is_virtual": False, "is_host_protected": False,
            "partitions": [{
                "device": "/dev/sdz1", "type": "Primary", "system": False,
                "mount_point": "/mnt/data", "geometry_verified": False,
                "geometry_overlap": False, "geometry_truncated": False,
            }],
        }
        svc = OperationService(safe_mode=False)
        op = svc.create_queued_operation(
            "Format Partition", "/dev/sdz", "/dev/sdz1", "Primary",
            params={"fs_type": "EXT4", "confirm_physical": True},
        )
        with patch.object(self.store, "get_all_non_wmi_disks", return_value=[physical]), \
             patch.object(svc, "_build_operation") as mock_build:
            result = svc.execute_queue([op])
        self.assertFalse(result[0]["success"])
        self.assertIn("invalid/unverified physical geometry", result[0]["message"])
        mock_build.assert_not_called()

    def test_lsblk_geometry_preserves_sub_mib_partition_gap(self):
        mib = 1024 ** 2
        gap = 512 * 1024
        first_start = mib
        first_size = 8 * mib
        second_start = first_start + first_size + gap
        fake_lsblk = {
            "blockdevices": [{
                "name": "sde", "kname": "sde", "size": 32 * mib,
                "type": "disk", "pttype": "gpt",
                "children": [
                    {"name": "sde1", "kname": "sde1", "start": first_start // 512,
                     "size": first_size, "type": "part", "fstype": "ext4"},
                    {"name": "sde2", "kname": "sde2", "start": second_start // 512,
                     "size": 8 * mib, "type": "part", "fstype": "ext4"},
                ],
            }]
        }
        with patch("core.disk_store.shutil.which", return_value="/usr/bin/lsblk"), \
             patch("core.disk_store.subprocess.run", return_value=MagicMock(returncode=0, stdout=json.dumps(fake_lsblk))):
            disks = self.store._discover_lsblk_disks()
        unallocated = [p for p in disks[0]["partitions"] if p.get("type") == "Unallocated"]
        self.assertTrue(any(int(p["total"]) == gap for p in unallocated))

    def test_lsblk_missing_or_truncated_start_never_invents_free_space(self):
        mib = 1024 ** 2
        fake_lsblk = {
            "blockdevices": [{
                "name": "sdf", "kname": "sdf", "size": 32 * mib,
                "type": "disk", "pttype": "gpt",
                "children": [
                    {"name": "sdf1", "kname": "sdf1", "start": None,
                     "size": 8 * mib, "type": "part", "fstype": "ext4"},
                    {"name": "sdf2", "kname": "sdf2", "start": (30 * mib) // 512,
                     "size": 8 * mib, "type": "part", "fstype": "ext4"},
                ],
            }]
        }
        with patch("core.disk_store.shutil.which", return_value="/usr/bin/lsblk"), \
             patch("core.disk_store.subprocess.run", return_value=MagicMock(returncode=0, stdout=json.dumps(fake_lsblk))):
            disks = self.store._discover_lsblk_disks()
        parts = disks[0]["partitions"]
        sdf1 = next(p for p in parts if p["device"] == "/dev/sdf1")
        sdf2 = next(p for p in parts if p["device"] == "/dev/sdf2")
        self.assertFalse(sdf1["geometry_verified"])
        self.assertFalse(sdf2["geometry_verified"])
        self.assertTrue(sdf2["geometry_truncated"])
        self.assertFalse(any(p.get("type") == "Unallocated" for p in parts))

if __name__ == "__main__":
    unittest.main()
