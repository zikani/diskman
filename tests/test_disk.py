import unittest
from unittest.mock import patch

from ui.disk_utils import DiskManager


class FakeLogicalDisk:
    DeviceID = "C:"
    FileSystem = "NTFS"
    VolumeName = "System"
    Description = "Local Fixed Disk"
    DriveType = 3
    SystemPartition = True
    BootPartition = True


class FakePartition:
    DeviceID = "Disk #0, Partition #1"
    Size = "21474836480"
    Caption = "Partition 1"
    Description = "Installable File System"
    PartitionType = 0x07

    def associators(self, rel_name):
        if rel_name == "Win32_LogicalDiskToPartition":
            return [FakeLogicalDisk()]
        return []


class FakeDisk:
    DeviceID = r"\\\\.\\PHYSICALDRIVE0"
    Caption = "FakeDisk"
    Size = str(50 * 1024 ** 3)
    MediaType = "SSD"
    Model = "Test SSD"
    Status = "OK"
    InterfaceType = "SATA"
    SerialNumber = "ABC123"

    def associators(self, rel_name):
        if rel_name == "Win32_DiskDriveToDiskPartition":
            return [FakePartition()]
        return []


class FakeWMI:
    def Win32_DiskDrive(self):
        return [FakeDisk()]


class TestDiskDiscovery(unittest.TestCase):
    @patch("ui.disk_utils.wmi.WMI", return_value=FakeWMI())
    @patch("ui.disk_utils.psutil.disk_usage")
    @patch("ui.disk_utils.psutil.disk_partitions")
    def test_get_physical_disks_maps_data(
        self, mock_disk_partitions, mock_disk_usage, _mock_wmi
    ):
        mock_disk_partitions.return_value = [type("P", (), {"mountpoint": "C:\\"})()]
        mock_disk_usage.return_value = type(
            "Usage",
            (),
            {"total": 20 * 1024**3, "used": 10 * 1024**3, "free": 10 * 1024**3, "percent": 50},
        )()

        manager = DiskManager()
        disks = manager.get_physical_disks()

        self.assertEqual(len(disks), 1)
        disk = disks[0]
        self.assertEqual(disk.name, "FakeDisk")
        self.assertGreaterEqual(len(disk.partitions), 1)
        self.assertEqual(disk.partitions[0]["device"], "C:")


if __name__ == "__main__":
    unittest.main()
