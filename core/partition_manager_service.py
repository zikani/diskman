"""Partition manager service for handling partition operations."""

import logging
import json
import hashlib
from typing import Dict, List, Optional, Tuple
from core.operation_service import OperationService, QueuedOperation

logger = logging.getLogger(__name__)


class PartitionManagerService:
    """Service for managing partition operations and state."""
    
    def __init__(self, disk_manager, operation_service: OperationService):
        """Initialize partition manager service."""
        self.disk_manager = disk_manager
        self.operation_service = operation_service
        self.pending_operations: List[QueuedOperation] = []
        self.operation_results: List[Dict] = []
    
    def load_disks(self) -> List:
        """Load all physical disks."""
        return self.disk_manager.get_physical_disks()
    
    def get_partition_by_label(self, disk_device: str, partition_label: str) -> Optional[Dict]:
        """Get partition information by disk device and partition label."""
        disks = self.load_disks()
        for disk in disks:
            if disk.device == disk_device:
                for partition in disk.partitions:
                    if partition.get('device') == partition_label:
                        return partition
        return None
    
    def is_system_partition(self, disk_device: str, partition_label: str) -> bool:
        """Check if a partition is a system partition."""
        partition = self.get_partition_by_label(disk_device, partition_label)
        return partition.get('system', False) if partition else False
    
    def get_partition_type(self, disk_device: str, partition_label: str) -> str:
        """Get the type of a partition."""
        partition = self.get_partition_by_label(disk_device, partition_label)
        return partition.get('type', 'Unknown') if partition else 'Unknown'
    
    def is_disk_protected(self, disk_device: str) -> bool:
        """Check if any partition on disk_device is a protected OS/system volume."""
        for disk in self.load_disks():
            if getattr(disk, "device", None) == disk_device:
                if getattr(disk, "is_host_protected", False):
                    return True
                for partition in getattr(disk, "partitions", []) or []:
                    if partition.get("system", False):
                        return True
        return False

    def determine_operation_availability(self, disk_device: str, partition_label: str, 
                                         partition_type: str) -> Dict[str, bool]:
        """Determine which operations are available for a given partition."""
        is_unallocated = (partition_type == "Unallocated")
        is_primary_or_logical = (partition_type in ["Primary", "Logical"])
        is_system_partition = self.is_system_partition(disk_device, partition_label)
        disk_protected = is_system_partition or self.is_disk_protected(disk_device)
        
        return {
            "Create Partition": is_unallocated,
            "Clone/Migrate OS": is_primary_or_logical and is_system_partition,
            "Clone Partition": is_primary_or_logical,
            "Resize / Move": is_primary_or_logical or is_unallocated,
            "Extend/Shrink": is_primary_or_logical,
            "Delete Partition": is_primary_or_logical and not is_system_partition,
            "Delete All": not disk_protected,
            "Merge": is_primary_or_logical,
            "Format Partition": is_primary_or_logical and not is_system_partition,
            "Change Label": is_primary_or_logical and not is_system_partition,
            "Change Drive Letter": is_primary_or_logical and not is_system_partition,
            "Primary to Logical": is_primary_or_logical and not is_system_partition,
            "Change Cluster Size": is_primary_or_logical and not is_system_partition,
            "Check File System": is_primary_or_logical,
            "Defragment": is_primary_or_logical,
            "Set Active": is_primary_or_logical and not is_system_partition,
            "Hide Partition": is_primary_or_logical and not is_system_partition,
            "Set Read-Only": is_primary_or_logical,
            "Explore": is_primary_or_logical,
            "Wipe Partition": is_primary_or_logical and not is_system_partition,
            "Recover Partition": True,
            "Clone Disk": True,
            "Initialize Disk": not disk_protected,
            "Rebuild MBR": not disk_protected,
            "Surface Test": True,
            "Wipe Disk": not disk_protected
        }
    
    def add_pending_operation(self, operation_name: str, disk_device: str, 
                              partition_label: str, partition_type: str, 
                              params: Dict = None) -> QueuedOperation:
        """Add a pending operation to the queue."""
        if params is None:
            params = {}
        
        queued_op = self.operation_service.create_queued_operation(
            action=operation_name,
            disk_id=disk_device,
            partition_id=partition_label,
            partition_type=partition_type or "Unknown",
            params=params
        )
        
        op_signature = self._operation_signature(queued_op)
        if not any(self._operation_signature(existing) == op_signature for existing in self.pending_operations):
            self.pending_operations.append(queued_op)
            logger.info(f"Operation '{operation_name}' added to queue.")
        else:
            logger.warning(f"Duplicate operation '{operation_name}' not added.")
        
        return queued_op
    
    def remove_pending_operation(self, operation: QueuedOperation):
        """Remove a pending operation from the queue."""
        if operation in self.pending_operations:
            self.pending_operations.remove(operation)
            logger.info(f"Operation removed from queue.")
    
    def clear_pending_operations(self):
        """Clear all pending operations."""
        self.pending_operations.clear()
        logger.info("All pending operations cleared.")

    def clear_operation_results(self):
        """Clear operation execution history."""
        self.operation_results.clear()
    
    def get_pending_operations_count(self) -> int:
        """Get the count of pending operations."""
        return len(self.pending_operations)
    
    def get_pending_operations(self) -> List[QueuedOperation]:
        """Get all pending operations."""
        return self.pending_operations
    
    def apply_operations(self, status_callback=None, progress_callback=None) -> List[Dict]:
        """Execute all pending operations."""
        if not self.pending_operations:
            return []
        
        queued_count = len(self.pending_operations)
        results = self.operation_service.execute_queue(
            self.pending_operations,
            status_callback=status_callback,
            progress_callback=progress_callback
        )
        
        failures = [result for result in results if not result["success"]]
        if failures:
            logger.warning(
                f"Applied {queued_count - len(failures)}/{queued_count} operations. "
                f"{len(failures)} failed."
            )
        else:
            logger.info(f"Successfully applied {queued_count} operations!")
        
        # Keep only failed operations for user retry; remove completed.
        failed_ids = {result["operation_id"] for result in failures}
        self.pending_operations = [
            queued for queued in self.pending_operations if queued.operation_id in failed_ids
        ]
        self.operation_results.extend(results)
        
        return results
    
    def get_operation_summary(self) -> str:
        """Get a summary of pending operations."""
        if not self.pending_operations:
            return "No pending operations."
        
        summaries = [op.summary() for op in self.pending_operations]
        return "\n".join(summaries)

    def _operation_signature(self, operation: QueuedOperation) -> str:
        payload = {
            "action": operation.action,
            "disk_id": operation.disk_id,
            "partition_id": operation.partition_id,
            "partition_type": operation.partition_type,
            "params": operation.params or {},
        }
        canonical = json.dumps(payload, sort_keys=True, default=str)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
