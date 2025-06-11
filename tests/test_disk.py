import sys
import os
import wmi

# Add the parent directory to the Python path to allow relative imports
# This is typically needed when running a submodule directly
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

# Import DiskManager from the ui.disk_utils module
from ui.disk_utils import DiskManager, DiskInfo

def run_disk_test():
    """
    Initializes DiskManager and prints detected disk information.
    """
    print("Attempting to detect physical disks...")
    try:
        disk_manager = DiskManager()
        disks = disk_manager.get_physical_disks()

        if disks:
            print(f"\nFound {len(disks)} physical disk(s):\n")
            for i, disk in enumerate(disks):
                print(f"--- Disk {i} ---")
                print(f"  Device: {disk.device}")
                print(f"  Name: {disk.name}")
                print(f"  Size: {disk.size_gb:.2f} GB ({disk.size_bytes} bytes)")
                print(f"  Type: {disk.disk_type}")
                print(f"  Status: {disk.status}")
                print(f"  Interface: {disk.interface_type}")
                print(f"  Serial: {disk.serial_number}")
                print(f"  Model: {disk.model}")
                print(f"  Partitions Count: {disk.partitions_count}")
                
                if disk.partitions:
                    print(f"  Partitions ({len(disk.partitions)}):")
                    for j, part in enumerate(disk.partitions):
                        print(f"    - Partition {j}:")
                        print(f"      Device: {part.get('device', 'N/A')}")
                        print(f"      Label: {part.get('label', 'N/A')}")
                        print(f"      Mount Point: {part.get('mount_point', 'N/A')}")
                        print(f"      File System: {part.get('file_system', 'N/A')}")
                        print(f"      Total: {part.get('total', 0) / (1024**3):.2f} GB")
                        print(f"      Used: {part.get('used', 0) / (1024**3):.2f} GB")
                        print(f"      Free: {part.get('free', 0) / (1024**3):.2f} GB")
                        print(f"      Percent Used: {part.get('percent', 'N/A')}%")
                        print(f"      Type: {part.get('type', 'N/A')}")
                        print(f"      System: {part.get('system', False)}")
                else:
                    print("  No partitions found for this disk.")
                print("-" * 20)
        else:
            print("No physical disks found by DiskManager.")

    except Exception as e:
        print(f"\nAn error occurred during disk detection: {e}")
        print("Please ensure you have 'psutil' and 'wmi' (on Windows) installed:")
        print("pip install psutil wmi")

if __name__ == "__main__":
    run_disk_test()
