"""
Core data models used by operation and utility layers.
"""
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional


class FileSystem(Enum):
    UNKNOWN = "unknown"
    NTFS = "ntfs"
    FAT32 = "fat32"
    EXT4 = "ext4"
    EXFAT = "exfat"


@dataclass
class Partition:
    id: str
    label: str = ""
    size_bytes: int = 0
    mount_point: Optional[str] = None
    filesystem: FileSystem = FileSystem.UNKNOWN
    is_system: bool = False


@dataclass
class Disk:
    id: str
    name: str = ""
    size_bytes: int = 0
    partitions: List[Partition] = field(default_factory=list)
