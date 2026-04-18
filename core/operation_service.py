"""
Service layer for building and executing queued disk operations.
"""
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

from .models import FileSystem
from .operations import (
    CloneDiskOperation,
    CreatePartitionOperation,
    DeletePartitionOperation,
    FormatPartitionOperation,
    ResizePartitionOperation
)


@dataclass
class QueuedOperation:
    action: str
    disk_id: str
    partition_id: str
    partition_type: str
    params: Optional[Dict[str, object]] = None

    def summary(self) -> str:
        details = []
        params = self.params or {}
        if self.action == "Resize/Move" and params.get("new_size"):
            details.append(f"new_size={params['new_size']}")
        if self.action == "Format" and params.get("fs_type"):
            details.append(f"fs={params['fs_type']}")
        if self.action == "Clone/Migrate" and params.get("target_disk_id"):
            details.append(f"target={params['target_disk_id']}")
        if self.action == "Change Label" and params.get("label"):
            details.append(f"label={params['label']}")
        suffix = f" ({', '.join(details)})" if details else ""
        return f"{self.action} {self.partition_id} on {self.disk_id}{suffix}"


class OperationService:
    """Translate UI intents to core operation objects and execute them."""

    destructive_actions = {"Delete", "Format"}

    def __init__(self, safe_mode: bool = False):
        self.safe_mode = safe_mode

    def create_queued_operation(
        self,
        action: str,
        disk_id: str,
        partition_id: str,
        partition_type: str,
        params: Optional[Dict[str, object]] = None
    ) -> QueuedOperation:
        return QueuedOperation(
            action=action,
            disk_id=disk_id,
            partition_id=partition_id,
            partition_type=partition_type,
            params=params or {}
        )

    def execute_queue(
        self,
        queued_ops: List[QueuedOperation],
        status_callback: Optional[Callable[[str, bool], None]] = None,
        progress_callback: Optional[Callable[[str, float], None]] = None
    ) -> List[dict]:
        results = []
        for index, queued in enumerate(queued_ops, start=1):
            if status_callback:
                status_callback(
                    f"Executing {index}/{len(queued_ops)}: {queued.summary()}",
                    False
                )

            if self.safe_mode and queued.action in self.destructive_actions:
                result = {
                    "success": False,
                    "message": f"Blocked in safe mode: {queued.summary()}",
                    "action": queued.action
                }
                results.append(result)
                if status_callback:
                    status_callback(result["message"], True)
                continue

            if queued.action == "Format" and queued.partition_type == "Unallocated":
                result = {
                    "success": False,
                    "message": f"Cannot format unallocated space: {queued.summary()}",
                    "action": queued.action
                }
                results.append(result)
                if status_callback:
                    status_callback(result["message"], True)
                continue

            operation = self._build_operation(queued)
            operation.on_progress(
                lambda progress, summary=queued.summary(): (
                    progress_callback(summary, progress)
                    if progress_callback else None
                )
            )
            operation_result = operation.execute()
            result = {
                "success": operation_result.success,
                "message": operation_result.message,
                "action": queued.action
            }
            results.append(result)
        return results

    def _build_operation(self, queued: QueuedOperation):
        if queued.action == "Clone/Migrate":
            params = queued.params or {}
            return CloneDiskOperation(
                source_disk_id=queued.disk_id,
                target_disk_id=params.get("target_disk_id", queued.disk_id),
                verify=bool(params.get("verify", True)),
                sector_by_sector=bool(params.get("sector_by_sector", False))
            )
        if queued.action == "Resize/Move":
            params = queued.params or {}
            return ResizePartitionOperation(
                partition_id=queued.partition_id,
                new_size=params.get("new_size"),
                new_start=params.get("new_start")
            )
        if queued.action == "Delete":
            return DeletePartitionOperation(partition_id=queued.partition_id)
        if queued.action == "Format":
            params = queued.params or {}
            fs_value = str(params.get("fs_type", "ntfs")).upper()
            try:
                fs_type = FileSystem[fs_value]
            except KeyError:
                fs_type = FileSystem.NTFS
            return FormatPartitionOperation(
                partition_id=queued.partition_id,
                fs_type=fs_type,
                quick_format=bool(params.get("quick_format", True)),
                label=str(params.get("label", "")).strip()
            )
        if queued.action == "Change Label":
            params = queued.params or {}
            return FormatPartitionOperation(
                partition_id=queued.partition_id,
                fs_type=FileSystem.NTFS,
                quick_format=True,
                label=str(params.get("label", "")).strip()
            )
        if queued.action in {"Check", "Defragment"}:
            return ResizePartitionOperation(partition_id=queued.partition_id, new_start=0)
        return ResizePartitionOperation(partition_id=queued.partition_id, new_start=0)
