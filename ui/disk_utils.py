import psutil
import wmi
from dataclasses import dataclass
from typing import List, Optional
import os
import logging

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
    serial_number: str = "Unknown"
    model: str = "Unknown"
    partitions_count: int = 0

    @property
    def size_gb(self) -> float:
        """Return size in GB"""
        return self.size_bytes / (1024 ** 3)
    
    @property
    def size_formatted(self) -> str:
        """Return formatted size string"""
        # Note: This property modifies self.size_bytes, which is not ideal.
        # It's better to work with a copy or pass size_bytes as an argument.
        # For display, the size_gb property is generally more useful.
        temp_size = self.size_bytes
        for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
            if temp_size < 1024.0:
                return f"{temp_size:.2f} {unit}"
            temp_size /= 1024.0
        return f"{temp_size:.2f} PB"

class DiskManager:
    """Class to manage disk operations and information"""
    
    def __init__(self):
        # Initialize WMI connection
        self.wmi = wmi.WMI()
    
    def get_physical_disks(self) -> List[DiskInfo]:
        """Get information about all physical disks and their partitions."""
        disks = []
        
        # Get all logical disks from psutil for usage information
        # This gives us mountpoints and accurate used/total/free sizes
        # Store them in a dict for easy lookup by mountpoint
        psutil_partitions_by_mountpoint = {}
        for p in psutil.disk_partitions(all=True):
            psutil_partitions_by_mountpoint[p.mountpoint] = p # Store the entire sdiskpart named tuple

        # Iterate through physical disk drives
        for physical_disk_wmi in self.wmi.Win32_DiskDrive():
            try:
                disk_partitions = []
                # Use a variable to track allocated space on this physical disk
                allocated_bytes_on_physical_disk = 0

                # Find partitions associated with this physical disk drive
                # Using associators is more robust for finding related WMI objects
                for disk_partition_wmi in physical_disk_wmi.associators("Win32_DiskDriveToDiskPartition"):
                    partition_size_bytes = int(disk_partition_wmi.Size) if disk_partition_wmi.Size else 0
                    allocated_bytes_on_physical_disk += partition_size_bytes
                    
                    # Find logical disks (e.g., C:, D:) associated with this partition
                    logical_disks_on_partition = disk_partition_wmi.associators("Win32_LogicalDiskToPartition")
                    
                    if logical_disks_on_partition:
                        for logical_disk_wmi in logical_disks_on_partition:
                            mount_point = logical_disk_wmi.DeviceID + "\\" # e.g., "C:\\"
                            
                            # Get usage info by calling psutil.disk_usage directly
                            usage_info = {'total': 0, 'used': 0, 'free': 0, 'percent': 0}
                            if mount_point in psutil_partitions_by_mountpoint:
                                try:
                                    # Call disk_usage on the mount point to get actual usage stats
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
                            
                            # Determine partition type and system status more safely
                            part_type = "Data"
                            is_system = False
                            
                            # Safely check for SystemPartition property
                            if getattr(logical_disk_wmi, 'SystemPartition', False):
                                is_system = True
                                part_type = "System (Boot)"
                            # Safely check for BootPartition property
                            elif getattr(logical_disk_wmi, 'BootPartition', False):
                                is_system = True
                                part_type = "System (Boot)" # Could be just "Boot" or combined
                            
                            # Check for common recovery partition names in VolumeName
                            if logical_disk_wmi.VolumeName and ("Recovery" in logical_disk_wmi.VolumeName or "System Reserved" in logical_disk_wmi.VolumeName):
                                is_system = True
                                part_type = "Recovery"
                            
                            # If it's a fixed drive and not yet classified as system/recovery, it's typically a data partition
                            elif logical_disk_wmi.DriveType == 3: # DRIVE_FIXED
                                # Keep as "Data" or more specific if needed
                                pass


                            disk_partitions.append({
                                'device': logical_disk_wmi.DeviceID, # e.g., "C:"
                                'mount_point': mount_point,
                                'file_system': logical_disk_wmi.FileSystem or 'Unknown',
                                'total': usage_info['total'], # Total size of the logical disk from psutil
                                'used': usage_info['used'],   # Used space on the logical disk from psutil
                                'free': usage_info['free'],   # Free space on the logical disk from psutil
                                'percent': usage_info['percent'], # Percentage used
                                'label': logical_disk_wmi.VolumeName or f"Local Disk ({logical_disk_wmi.DeviceID})", # Volume label or default
                                'type': part_type,
                                'system': is_system,
                                'description': logical_disk_wmi.Description or 'N/A'
                            })
                    else:
                        # This is a partition that does not have an associated logical disk (no drive letter)
                        # This includes EFI, Recovery, MSR, or unformatted primary partitions.
                        part_name = disk_partition_wmi.Caption or "Unknown Partition"
                        part_type = "Unknown"
                        is_system_part = False
                        
                        # Attempt to get partition type from WMI properties or infer
                        # PartitionType can indicate specific types like EFI, Recovery, etc.
                        wmi_partition_type = getattr(disk_partition_wmi, 'PartitionType', None)
                        if wmi_partition_type is not None:
                            if wmi_partition_type == 0x07: # NTFS (often used for data or primary with no drive letter)
                                part_type = "Primary (No Drive Letter)"
                            elif wmi_partition_type == 0xEE: # GPT Protective MBR (used for GPT disks)
                                part_type = "GPT Protective"
                                is_system_part = True
                            elif wmi_partition_type == 0xEF: # EFI System Partition (ESP)
                                part_type = "EFI System Partition"
                                is_system_part = True
                            elif wmi_partition_type == 0x27: # Windows Recovery Environment
                                part_type = "Recovery Partition"
                                is_system_part = True
                            elif wmi_partition_type == 0xDE: # Dell Utility Partition
                                part_type = "OEM Utility"
                                is_system_part = True
                            else:
                                part_type = f"Special ({hex(wmi_partition_type)})"

                        disk_partitions.append({
                            'device': disk_partition_wmi.DeviceID, # e.g., "Disk #Partition #"
                            'mount_point': '', # No mount point
                            'file_system': 'N/A',
                            'total': partition_size_bytes,
                            'used': 0, # Assume 0 used for unmounted/unformatted partitions
                            'free': partition_size_bytes,
                            'percent': 0,
                            'label': part_name,
                            'type': part_type,
                            'system': is_system_part,
                            'description': disk_partition_wmi.Description or 'N/A'
                        })


                # Add "Unallocated" space placeholder if actual physical disk size is greater
                # than the sum of all found partitions (logical + non-logical).
                physical_disk_total_size = int(physical_disk_wmi.Size) if physical_disk_wmi.Size else 0
                
                # Recalculate allocated_bytes_on_physical_disk from collected partitions
                # This ensures we account for all partition types (logical and non-logical)
                # if we have their sizes from WMI. If not, it falls back to the initial
                # sum from disk_partition_wmi.Size.
                current_allocated_bytes_sum = 0
                for part in disk_partitions:
                    current_allocated_bytes_sum += part.get('total', 0) # Use 'total' from our dict

                unallocated_size_bytes = physical_disk_total_size - current_allocated_bytes_sum
                
                # Only add unallocated if there's a significant amount.
                # A small delta might be due to rounding or reporting differences.
                if unallocated_size_bytes > 1024 * 1024: # Greater than 1MB
                    disk_partitions.append({
                        'device': '', # No device ID for unallocated
                        'mount_point': '',
                        'file_system': '',
                        'total': unallocated_size_bytes,
                        'used': 0,
                        'free': unallocated_size_bytes,
                        'percent': 0,
                        'label': 'Unallocated',
                        'type': 'Unallocated',
                        'system': False,
                        'description': 'Unallocated Space'
                    })

                # Create DiskInfo object
                disk = DiskInfo(
                    device=physical_disk_wmi.DeviceID,
                    name=physical_disk_wmi.Caption or "Unknown",
                    size_bytes=physical_disk_total_size,
                    partitions=disk_partitions,
                    disk_type="SSD" if "SSD" in (physical_disk_wmi.MediaType or "").upper() or \
                               (physical_disk_wmi.Model and "SSD" in physical_disk_wmi.Model.upper()) else "HDD",
                    status=physical_disk_wmi.Status or "Unknown",
                    interface_type=physical_disk_wmi.InterfaceType or "Unknown",
                    serial_number=physical_disk_wmi.SerialNumber.strip() if physical_disk_wmi.SerialNumber else "Unknown",
                    model=physical_disk_wmi.Model or "Unknown",
                    partitions_count=len(disk_partitions)
                )
                
                disks.append(disk)
                
            except Exception as e:
                # Log detailed error, but continue processing other disks
                logger.exception(
                    "Error getting disk info for %s (DeviceID: %s)",
                    physical_disk_wmi.Caption,
                    physical_disk_wmi.DeviceID
                )
                continue
                
        return disks
    
    def refresh_disk_list(self) -> List[DiskInfo]:
        """Refresh and return the list of disks"""
        return self.get_physical_disks()

    def get_disk_usage(self, mount_point: str) -> dict:
        """Get disk usage for a specific mount point"""
        try:
            usage = psutil.disk_usage(mount_point)
            return {
                'total': usage.total,
                'used': usage.used,
                'free': usage.free,
                'percent': usage.percent
            }
        except Exception as e:
            logger.warning("Error getting disk usage for %s: %s", mount_point, e)
            return {'total': 0, 'used': 0, 'free': 0, 'percent': 0}
