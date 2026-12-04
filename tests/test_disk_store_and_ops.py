"""Unit tests for DiskStateStore, image-backed disk lifecycle, host protection, snapshots, and partition/disk ops."""

import json
import os
import tempfile
import unittest

from core.disk_store import DiskStateStore
from core.linux_disk_engine import LinuxDiskEngine
from core.operation_service import OperationService
from core.operations.disk_ops.migrate_os import MigrateOSOperation
from core.operations.partition_ops.convert_type import ConvertPartitionTypeOperation
from core.toolkit.toolkit_service import ToolkitService
from ui.disk_utils import DiskManager


class TestDiskStoreAndOperations(unittest.TestCase):
    def setUp(self):
        self._prev_data_dir = os.environ.get("DISKMAN_DATA_DIR")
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
        self.tmpdir.cleanup()

    def test_attach_and_detach_virtual_disk_creates_real_image(self):
        disk = self.store.attach_virtual_disk("WorkspaceDrive", size_gb=16.0, pt_table="GPT")
        img_path = disk["image_path"]
        self.assertTrue(os.path.exists(img_path))
        self.assertEqual(disk["partition_table"], "GPT")

        ok, _ = self.store.detach_virtual_disk(disk["device"], delete_image=True)
        self.assertTrue(ok)
        self.assertFalse(os.path.exists(img_path))
        self.assertIsNone(self.store.get_disk(disk["device"]))

    def test_host_protection_blocks_destructive_operation_on_root(self):
        protected, reason = self.store.is_protected_target("Disk0", "C:")
        self.assertTrue(protected)
        self.assertIn("protected", reason.lower())

        svc = OperationService(safe_mode=False)
        op = svc.create_queued_operation(
            action="Format",
            disk_id="Disk0",
            partition_id="C:",
            partition_type="Primary",
            params={"fs_type": "EXT4", "label": "Root"},
        )
        res = svc.execute_queue([op])
        self.assertEqual(len(res), 1)
        self.assertFalse(res[0]["success"])
        self.assertIn("protected", res[0]["message"].lower())

    def test_pre_operation_snapshot_recorded_on_virtual_disk_op(self):
        disk = self.store.attach_virtual_disk("SnapDrive", size_gb=12.0, pt_table="GPT")
        part_dev = disk["partitions"][0]["device"]

        svc = OperationService(safe_mode=False)
        op = svc.create_queued_operation(
            action="Format Partition",
            disk_id=disk["device"],
            partition_id=part_dev,
            partition_type="Primary",
            params={"fs_type": "EXT4", "label": "Formatted"},
        )
        results = svc.execute_queue([op])
        self.assertTrue(results[0]["success"], results[0]["message"])

        snap_dir = os.path.join(self.tmpdir.name, "snapshots")
        self.assertTrue(os.path.isdir(snap_dir))
        snaps = os.listdir(snap_dir)
        self.assertGreaterEqual(len(snaps), 1)
        with open(os.path.join(snap_dir, snaps[0]), "r", encoding="utf-8") as f:
            payload = json.load(f)
        self.assertIn("state", payload)
        self.assertIn("managed_disks", payload["state"])

    def test_resize_adjacency_and_offset_recalculation(self):
        disk = self.store.attach_virtual_disk("ResizeDrive", size_gb=32.0, pt_table="GPT")
        parts = disk["partitions"]
        first = parts[0]
        first_dev = first["device"]
        old_size = int(first["total"])
        new_size = max(1 * 1024**3, old_size // 2)

        svc = OperationService(safe_mode=False)
        op = svc.create_queued_operation(
            action="Resize / Move",
            disk_id=disk["device"],
            partition_id=first_dev,
            partition_type="Primary",
            params={"new_size": new_size},
        )
        res = svc.execute_queue([op])
        self.assertTrue(res[0]["success"], res[0]["message"])

        updated = self.store.get_disk(disk["device"])
        self.assertEqual(int(updated["partitions"][0]["total"]), new_size)
        self.assertTrue(any(p.get("type") == "Unallocated" for p in updated["partitions"]))
        offset = self.store.get_partition_offset_bytes(updated, first_dev)
        self.assertGreater(offset, 0)

    def test_primary_to_logical_respects_mbr_only_and_converts_on_mbr(self):
        gpt_disk = self.store.attach_virtual_disk("GptDisk", size_gb=16.0, pt_table="GPT")
        gpt_part = gpt_disk["partitions"][0]["device"]

        res_gpt = ConvertPartitionTypeOperation(gpt_part, target_type="Logical", disk_id=gpt_disk["device"]).execute()
        self.assertFalse(res_gpt.success)
        self.assertIn("MBR", res_gpt.message)

        svc = OperationService(safe_mode=False)
        conv_op = svc.create_queued_operation(
            action="Convert Disk",
            disk_id=gpt_disk["device"],
            partition_id=gpt_disk["device"],
            partition_type="Disk",
            params={"target_partition_type": "mbr"},
        )
        conv_res = svc.execute_queue([conv_op])
        self.assertTrue(conv_res[0]["success"], conv_res[0]["message"])

        p2l_op = svc.create_queued_operation(
            action="Primary to Logical",
            disk_id=gpt_disk["device"],
            partition_id=gpt_part,
            partition_type="Primary",
            params={"target_type": "Logical"},
        )
        res_mbr = svc.execute_queue([p2l_op])
        self.assertTrue(res_mbr[0]["success"], res_mbr[0]["message"])
        reloaded = self.store.get_disk(gpt_disk["device"])
        self.assertEqual(reloaded["partitions"][0]["type"], "Logical")

    def test_change_cluster_size_updates_partition_and_vbr(self):
        disk = self.store.attach_virtual_disk("ClusterDrive", size_gb=16.0, pt_table="GPT")
        part_dev = disk["partitions"][0]["device"]

        svc = OperationService(safe_mode=False)
        fmt_op = svc.create_queued_operation(
            action="Format Partition",
            disk_id=disk["device"],
            partition_id=part_dev,
            partition_type="Primary",
            params={"fs_type": "NTFS", "label": "ClusterVol"},
        )
        fmt_res = svc.execute_queue([fmt_op])
        self.assertTrue(fmt_res[0]["success"], fmt_res[0]["message"])

        cls_op = svc.create_queued_operation(
            action="Change Cluster Size",
            disk_id=disk["device"],
            partition_id=part_dev,
            partition_type="Primary",
            params={"cluster_size": "16 KB"},
        )
        res = svc.execute_queue([cls_op])
        self.assertTrue(res[0]["success"], res[0]["message"])

        updated_disk, updated_part = self.store.find_partition(part_dev)
        self.assertIsNotNone(updated_part)
        self.assertEqual(int(updated_part["cluster_size"]), 16384)
        offset = self.store.get_partition_offset_bytes(updated_disk, part_dev)
        meta = LinuxDiskEngine.inspect_filesystem_metadata(updated_disk["image_path"], offset)
        self.assertEqual(meta.get("cluster_size_bytes"), 16384)

    def test_bootable_media_iso_and_migrate_os_on_virtual_target(self):
        iso_out = os.path.join(self.tmpdir.name, "boot_test.iso")
        tk = ToolkitService(DiskManager())
        boot_res = tk.create_bootable_media(iso_out, os_type="Linux Rescue")
        self.assertTrue(boot_res["success"], boot_res["message"])
        self.assertTrue(os.path.exists(iso_out))

        source = self.store.attach_virtual_disk("SourceOS", size_gb=8.0, pt_table="GPT")
        target = self.store.attach_virtual_disk("SsdTarget", size_gb=16.0, pt_table="GPT")
        mig = MigrateOSOperation(source_disk_id=source["device"], target_disk_id=target["device"]).execute()
        self.assertTrue(mig.success, mig.message)


if __name__ == "__main__":
    unittest.main()
