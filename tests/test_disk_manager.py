"""Unit tests for operation lifecycle and queue execution."""
import unittest

from core.models import FileSystem
from core.operation_service import OperationService
from core.operations.base_operation import BaseOperation, OperationStatus
from core.operations.disk_ops.clone import CloneDiskOperation
from core.operations.disk_ops.convert import ConvertDiskOperation, PartitionTableType
from core.operations.disk_ops.wipe import WipeDiskOperation, WipeMethod
from core.operations.partition_ops.create import CreatePartitionOperation
from core.operations.partition_ops.delete import DeletePartitionOperation
from core.operations.partition_ops.format import FormatPartitionOperation
from core.operations.partition_ops.resize import ResizePartitionOperation


class DummyOperation(BaseOperation):
    def execute(self):
        self._update_status(OperationStatus.RUNNING)
        self._update_progress(1.0)
        self._update_status(OperationStatus.COMPLETED)
        return None


class TestOperationLifecycle(unittest.TestCase):
    def test_base_operation_callbacks(self):
        op = DummyOperation()
        progress_events = []
        status_events = []
        op.on_progress(progress_events.append)
        op.on_status_change(status_events.append)

        op.execute()

        self.assertIn(1.0, progress_events)
        self.assertEqual(status_events[0], OperationStatus.RUNNING)
        self.assertEqual(status_events[-1], OperationStatus.COMPLETED)

    def test_format_operation_validation(self):
        operation = FormatPartitionOperation(partition_id="", fs_type=FileSystem.NTFS)
        result = operation.execute()

        self.assertFalse(result.success)
        self.assertIn("Partition id is required", result.message)

    def test_safe_mode_blocks_destructive_operation(self):
        service = OperationService(safe_mode=True)
        queued = service.create_queued_operation(
            action="Format",
            disk_id="Disk0",
            partition_id="C:",
            partition_type="Primary"
        )

        results = service.execute_queue([queued])

        self.assertEqual(len(results), 1)
        self.assertFalse(results[0]["success"])
        self.assertIn("Blocked in safe mode", results[0]["message"])

    def test_resize_queue_uses_explicit_new_size(self):
        import os
        import tempfile
        from core.disk_store import DiskStateStore

        prev_dir = os.environ.get("DISKMAN_DATA_DIR")
        with tempfile.TemporaryDirectory() as tmpdir:
            os.environ["DISKMAN_DATA_DIR"] = tmpdir
            DiskStateStore._instance = None
            try:
                store = DiskStateStore.get_instance()
                vdisk = store.attach_virtual_disk("ResizeTarget", size_gb=12.0, pt_table="GPT")
                part_id = vdisk["partitions"][0]["device"]

                service = OperationService(safe_mode=False)
                queued = service.create_queued_operation(
                    action="Resize/Move",
                    disk_id=vdisk["device"],
                    partition_id=part_id,
                    partition_type="Primary",
                    params={"new_size": 5 * 1024**3}
                )
                results = service.execute_queue([queued])
                self.assertTrue(results[0]["success"], results[0]["message"])
                self.assertIn("resized/moved", results[0]["message"])

                blocked = service.create_queued_operation(
                    action="Resize/Move",
                    disk_id="Disk0",
                    partition_id="C:",
                    partition_type="Primary",
                    params={"new_size": 5 * 1024**3}
                )
                blocked_res = service.execute_queue([blocked])
                self.assertFalse(blocked_res[0]["success"])
                self.assertIn("protected", blocked_res[0]["message"].lower())
            finally:
                DiskStateStore._instance = None
                if prev_dir is None:
                    os.environ.pop("DISKMAN_DATA_DIR", None)
                else:
                    os.environ["DISKMAN_DATA_DIR"] = prev_dir

    def test_clone_queue_requires_target_disk_from_params(self):
        import os
        import tempfile
        from core.disk_store import DiskStateStore

        prev_dir = os.environ.get("DISKMAN_DATA_DIR")
        with tempfile.TemporaryDirectory() as tmpdir:
            os.environ["DISKMAN_DATA_DIR"] = tmpdir
            DiskStateStore._instance = None
            try:
                store = DiskStateStore.get_instance()
                src_disk = store.attach_virtual_disk("CloneSrc", size_gb=8.0, pt_table="GPT")
                dst_disk = store.attach_virtual_disk("CloneDst", size_gb=8.0, pt_table="GPT")

                service = OperationService(safe_mode=False)
                queued = service.create_queued_operation(
                    action="Clone/Migrate",
                    disk_id=src_disk["device"],
                    partition_id=src_disk["partitions"][0]["device"],
                    partition_type="Primary",
                    params={"target_disk_id": dst_disk["device"], "verify": True}
                )
                results = service.execute_queue([queued])
                self.assertTrue(results[0]["success"], results[0]["message"])
                self.assertIn(f"cloned disk {src_disk['device']} to {dst_disk['device']}", results[0]["message"])

                unregistered = service.create_queued_operation(
                    action="Clone/Migrate",
                    disk_id=src_disk["device"],
                    partition_id=src_disk["partitions"][0]["device"],
                    partition_type="Primary",
                    params={"target_disk_id": "DiskGhostUnregistered", "verify": True}
                )
                blocked = service.execute_queue([unregistered])
                self.assertFalse(blocked[0]["success"])
                self.assertIn("could not be resolved", blocked[0]["message"].lower())
            finally:
                DiskStateStore._instance = None
                if prev_dir is None:
                    os.environ.pop("DISKMAN_DATA_DIR", None)
                else:
                    os.environ["DISKMAN_DATA_DIR"] = prev_dir

    def test_create_partition_requires_positive_size(self):
        operation = CreatePartitionOperation(
            disk_id="Disk0",
            size=0,
            fs_type=FileSystem.NTFS
        )
        result = operation.execute()
        self.assertFalse(result.success)
        self.assertIn("greater than zero", result.message)

    def test_resize_partition_requires_change_target(self):
        operation = ResizePartitionOperation(partition_id="C:")
        result = operation.execute()
        self.assertFalse(result.success)
        self.assertIn("At least one of new_size or new_start", result.message)

    def test_delete_partition_validates_partition_id(self):
        operation = DeletePartitionOperation(partition_id="")
        result = operation.execute()
        self.assertFalse(result.success)
        self.assertIn("Partition id is required", result.message)

    def test_clone_disk_rejects_same_source_target(self):
        operation = CloneDiskOperation(source_disk_id="Disk0", target_disk_id="Disk0")
        result = operation.execute()
        self.assertFalse(result.success)
        self.assertIn("must be different", result.message)

    def test_convert_disk_success_with_target_type(self):
        operation = ConvertDiskOperation(
            disk_id="Disk1",
            target_type=PartitionTableType.GPT
        )
        result = operation.execute()
        self.assertTrue(result.success)
        self.assertIn("GPT", result.message)

    def test_wipe_disk_rejects_invalid_pass_count(self):
        operation = WipeDiskOperation(disk_id="Disk2", method=WipeMethod.ZERO, passes=0)
        result = operation.execute()
        self.assertFalse(result.success)
        self.assertIn("at least 1", result.message)


if __name__ == "__main__":
    unittest.main()
