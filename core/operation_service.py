"""
Service layer for building and executing queued disk operations.
Enforces protected system/host volume guards, pre-operation snapshots, and complete op routing.
"""

from dataclasses import dataclass, field
import time
import uuid
from typing import Callable, Dict, List, Optional, Tuple

from .disk_store import DiskStateStore
from .models import FileSystem
from .settings_service import SettingsService
from .operations.disk_ops import (
    CloneDiskOperation,
    ConvertDiskOperation,
    RebuildMBROperation,
    SurfaceTestOperation,
    WipeDiskOperation,
    MigrateOSOperation,
)
from .operations.disk_ops.convert import PartitionTableType
from .operations.disk_ops.wipe import WipeMethod
from .operations.partition_ops import (
    ChangeDriveLetterOperation,
    ChangeLabelOperation,
    CreatePartitionOperation,
    DeletePartitionOperation,
    ResizePartitionOperation,
    FormatPartitionOperation,
    ClonePartitionOperation,
    CheckFilesystemOperation,
    DefragmentOperation,
    SetActiveOperation,
    HidePartitionOperation,
    SetReadOnlyOperation,
    WipePartitionOperation,
    RecoverPartitionOperation,
    MergePartitionsOperation,
    ConvertPartitionTypeOperation,
    ChangeClusterSizeOperation,
)


@dataclass
class QueuedOperation:
    action: str
    disk_id: str
    partition_id: str
    partition_type: str
    operation_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    status: str = "pending"
    params: Optional[Dict[str, object]] = None

    def summary(self) -> str:
        details = []
        params = self.params or {}
        if self.action == "Resize / Move" and params.get("new_size"):
            details.append(f"new_size={params['new_size']}")
        if self.action == "Format Partition" and params.get("fs_type"):
            details.append(f"fs={params['fs_type']}")
        if self.action == "Clone Partition" and params.get("target_disk_id"):
            details.append(f"target={params['target_disk_id']}")
        if self.action == "Change Label" and params.get("label"):
            details.append(f"label={params['label']}")
        suffix = f" ({', '.join(details)})" if details else ""
        return f"{self.action} {self.partition_id} on {self.disk_id}{suffix}"


class OperationService:
    """Translate UI intents to core operation objects and execute them."""

    destructive_actions = {
        "Delete Partition",
        "Delete All",
        "Format Partition",
        "Format",
        "Wipe Partition",
        "Wipe Disk",
        "Clone Disk",
        "Clone/Migrate",
        "Clone/Migrate OS",
        "Clone Partition",
        "Merge",
        "Merge Partitions",
        "Initialize Disk",
        "Convert Disk",
        "Rebuild MBR",
    }

    _destination_only_actions = {
        "Clone Disk",
        "Clone/Migrate",
        "Clone/Migrate OS",
        "Clone Partition",
    }

    def _collect_overwritten_targets(self, queued: QueuedOperation) -> List[Tuple[str, str]]:
        params = self._normalize_params(queued.action, queued.params or {})
        if queued.action in {"Clone Disk", "Clone/Migrate", "Clone/Migrate OS"}:
            dst_disk = str(params.get("target_disk_id") or "")
            return [(dst_disk, "")] if dst_disk else []
        if queued.action == "Clone Partition":
            dst_part = str(params.get("target_partition_id") or "")
            dst_disk = str(params.get("target_disk_id") or "")
            return [(dst_disk, dst_part)] if (dst_disk or dst_part) else []
        if queued.action in {"Merge", "Merge Partitions"}:
            targets = [(queued.disk_id, str(params.get("source_partition_id") or queued.partition_id))]
            partner = str(params.get("target_partition_id") or "")
            if partner:
                targets.append((queued.disk_id, partner))
            return targets
        return [(queued.disk_id, queued.partition_id)]

    def __init__(self, safe_mode: bool = False):
        self.safe_mode = safe_mode
        self._active_operation = None

    def create_queued_operation(
        self,
        action: str,
        disk_id: str,
        partition_id: str,
        partition_type: str,
        params: Optional[Dict[str, object]] = None,
    ) -> QueuedOperation:
        return QueuedOperation(
            action=action,
            disk_id=disk_id,
            partition_id=partition_id,
            partition_type=partition_type,
            params=params or {},
        )

    def execute_queue(
        self,
        queued_ops: List[QueuedOperation],
        status_callback: Optional[Callable[[str, bool], None]] = None,
        progress_callback: Optional[Callable[[str, float], None]] = None,
    ) -> List[dict]:
        results = []
        store = DiskStateStore.get_instance()
        settings = SettingsService()
        take_snapshots = bool(settings.get("pre_operation_snapshots", True))

        for index, queued in enumerate(queued_ops, start=1):
            started_at = time.time()
            queued.status = "running"
            if status_callback:
                status_callback(
                    f"Executing {index}/{len(queued_ops)}: {queued.summary()}",
                    False,
                )

            if self.safe_mode and queued.action in self.destructive_actions:
                result = {
                    "operation_id": queued.operation_id,
                    "success": False,
                    "message": f"Blocked in safe mode: {queued.summary()}",
                    "action": queued.action,
                    "status": "failed",
                    "started_at": started_at,
                    "ended_at": time.time(),
                }
                results.append(result)
                queued.status = "failed"
                if status_callback:
                    status_callback(result["message"], True)
                continue

            if queued.action in self.destructive_actions or queued.action in {"Change Drive Letter", "Hide Partition"}:
                check_targets = (
                    self._collect_overwritten_targets(queued)
                    if queued.action in self.destructive_actions
                    else [(queued.disk_id, queued.partition_id)]
                )
                blocked_msg = ""
                for t_disk, t_part in check_targets:
                    is_prot, prot_msg = store.is_protected_target(t_disk, t_part)
                    if is_prot:
                        blocked_msg = f"Blocked destructive action on protected volume: {prot_msg}"
                        break
                    disk_obj, _, _ = store._find_disk_and_partition(t_disk, t_part)
                    if (
                        queued.action in self.destructive_actions
                        and disk_obj
                        and disk_obj.get("is_physical")
                        and not (queued.params or {}).get("confirm_physical")
                    ):
                        blocked_msg = f"Physical drive destructive protection active for {t_disk or t_part}; explicit confirmation required."
                        break
                if blocked_msg:
                    result = {
                        "operation_id": queued.operation_id,
                        "success": False,
                        "message": blocked_msg,
                        "action": queued.action,
                        "status": "failed",
                        "started_at": started_at,
                        "ended_at": time.time(),
                    }
                    results.append(result)
                    queued.status = "failed"
                    if status_callback:
                        status_callback(result["message"], True)
                    continue

            if queued.action == "Format Partition" and queued.partition_type == "Unallocated":
                result = {
                    "operation_id": queued.operation_id,
                    "success": False,
                    "message": f"Cannot format unallocated space: {queued.summary()}",
                    "action": queued.action,
                    "status": "failed",
                    "started_at": started_at,
                    "ended_at": time.time(),
                }
                results.append(result)
                queued.status = "failed"
                if status_callback:
                    status_callback(result["message"], True)
                continue

            operation = self._build_operation(queued)
            if operation is None:
                result = {
                    "operation_id": queued.operation_id,
                    "success": False,
                    "message": f"Unsupported operation: {queued.action}",
                    "action": queued.action,
                    "status": "failed",
                    "started_at": started_at,
                    "ended_at": time.time(),
                }
                results.append(result)
                queued.status = "failed"
                if status_callback:
                    status_callback(result["message"], True)
                continue

            if take_snapshots and not self.safe_mode and queued.action in (
                self.destructive_actions | {"Resize / Move", "Merge", "Merge Partitions", "Convert Disk", "Primary to Logical"}
            ):
                store.save_snapshot(queued.action, queued.disk_id, queued.partition_id)

            def _on_prog(progress, q=queued, op=operation):
                if progress_callback:
                    label = f"{q.action}: {op.current_step}" if getattr(op, "current_step", "") else q.summary()
                    progress_callback(label, progress)

            operation.on_progress(_on_prog)
            self._active_operation = operation
            operation_result = operation.execute()
            self._active_operation = None

            mutated = False
            if operation_result.success and not self.safe_mode:
                mutated = bool(store.apply_operation_mutation(
                    queued.action,
                    queued.disk_id,
                    queued.partition_id,
                    queued.params or {},
                    operation_result.data or {},
                ))

            ended_at = time.time()
            result = {
                "operation_id": queued.operation_id,
                "success": operation_result.success,
                "message": operation_result.message,
                "action": queued.action,
                "status": "success" if operation_result.success else "failed",
                "started_at": started_at,
                "ended_at": ended_at,
                "duration_ms": int((ended_at - started_at) * 1000),
                "data": operation_result.data or {},
                "mutated": mutated,
            }
            queued.status = result["status"]
            results.append(result)
        return results

    def cancel_active_operation(self) -> bool:
        """Cancel currently running operation if present."""
        if self._active_operation is None:
            return False
        self._active_operation.cancel()
        return True

    def _build_operation(self, queued: QueuedOperation):
        params = self._normalize_params(queued.action, queued.params or {})

        if queued.action in {"Clone Disk", "Clone/Migrate"}:
            return CloneDiskOperation(
                source_disk_id=str(params.get("source_disk_id") or queued.disk_id),
                target_disk_id=str(params.get("target_disk_id") or queued.disk_id),
                verify=bool(params.get("verify", True)),
                sector_by_sector=bool(params.get("sector_by_sector", False)),
            )
        if queued.action == "Clone/Migrate OS":
            return MigrateOSOperation(
                source_disk_id=str(params.get("source_disk_id") or queued.disk_id),
                target_disk_id=str(params.get("target_disk_id") or queued.disk_id),
                os_only=bool(params.get("os_only", True)),
            )
        if queued.action == "Clone Partition":
            return ClonePartitionOperation(
                source_partition_id=queued.partition_id,
                target_partition_id=str(params.get("target_partition_id") or queued.partition_id),
                verify_data=bool(params.get("verify_data", params.get("verify", True))),
                resize_target=bool(params.get("resize_target", False)),
            )
        if queued.action in {"Merge", "Merge Partitions"}:
            return MergePartitionsOperation(
                source_partition_id=str(params.get("source_partition_id") or queued.partition_id),
                target_partition_id=str(params.get("target_partition_id") or "Adjacent"),
            )
        if queued.action == "Create Partition":
            fs_value = str(params.get("fs_type", "ntfs")).upper()
            try:
                fs_type = FileSystem[fs_value]
            except KeyError:
                fs_type = FileSystem.NTFS
            return CreatePartitionOperation(
                disk_id=queued.disk_id,
                size=int(params.get("size", 10 * 1024 ** 3)),
                fs_type=fs_type,
                label=str(params.get("label", "")).strip(),
                drive_letter=str(params.get("drive_letter", "")).strip(),
                quick_format=bool(params.get("quick_format", True)),
                primary=bool(params.get("primary", True)),
                alignment=int(params.get("cluster_size_bytes") or params.get("alignment") or 4096),
            )
        if queued.action in {"Resize / Move", "Resize/Move", "Extend/Shrink"}:
            return ResizePartitionOperation(
                partition_id=queued.partition_id,
                new_size=params.get("new_size"),
                new_start=params.get("new_start"),
            )
        if queued.action == "Delete Partition":
            return DeletePartitionOperation(
                partition_id=queued.partition_id,
                wipe_data=bool(params.get("wipe_data", False)),
                force_delete=bool(params.get("force_delete", False)),
            )
        if queued.action == "Delete All":
            return WipeDiskOperation(
                disk_id=queued.disk_id,
                method=WipeMethod.QUICK,
                passes=1,
                verify=False,
            )
        if queued.action in {"Format Partition", "Format"}:
            fs_value = str(params.get("fs_type", "ntfs")).upper()
            try:
                fs_type = FileSystem[fs_value]
            except KeyError:
                fs_type = FileSystem.NTFS
            return FormatPartitionOperation(
                partition_id=queued.partition_id,
                fs_type=fs_type,
                quick_format=bool(params.get("quick_format", True)),
                label=str(params.get("label", "")).strip(),
                cluster_size=ChangeClusterSizeOperation._parse_cluster_size(params.get("cluster_size", 4096)),
            )
        if queued.action == "Change Cluster Size":
            return ChangeClusterSizeOperation(
                partition_id=queued.partition_id,
                cluster_size=params.get("cluster_size", 4096),
                disk_id=queued.disk_id,
            )
        if queued.action == "Change Label":
            label_arg = str(params.get("label") or queued.partition_type or "Volume").strip()
            return ChangeLabelOperation(
                partition_id=queued.partition_id,
                new_label=label_arg,
            )
        if queued.action == "Primary to Logical":
            return ConvertPartitionTypeOperation(
                partition_id=queued.partition_id,
                target_type=str(params.get("target_type") or ""),
                disk_id=queued.disk_id,
            )
        if queued.action == "Change Drive Letter":
            return ChangeDriveLetterOperation(
                partition_id=queued.partition_id,
                new_letter=str(params.get("drive_letter", "")).strip(),
            )
        if queued.action in {"Initialize Disk", "Convert Disk"}:
            target = str(params.get("target_partition_type", "gpt")).lower()
            target_type = PartitionTableType.GPT if target == "gpt" else PartitionTableType.MBR
            return ConvertDiskOperation(
                disk_id=queued.disk_id,
                target_type=target_type,
                force=bool(params.get("force", False)),
            )
        if queued.action == "Rebuild MBR":
            return RebuildMBROperation(disk_id=queued.disk_id)
        if queued.action == "Surface Test":
            return SurfaceTestOperation(
                disk_id=queued.disk_id,
                scan_type=str(params.get("scan_type", "quick")),
            )
        if queued.action == "Check File System":
            return CheckFilesystemOperation(
                partition_id=queued.partition_id,
                fix_errors=bool(params.get("fix_errors", True)),
                force_dismount=bool(params.get("force_dismount", False)),
            )
        if queued.action == "Defragment":
            return DefragmentOperation(
                partition_id=queued.partition_id,
                optimize=bool(params.get("optimize", False)),
                force_defrag=bool(params.get("force_defrag", False)),
            )
        if queued.action == "Set Active":
            return SetActiveOperation(partition_id=queued.partition_id)
        if queued.action == "Hide Partition":
            return HidePartitionOperation(
                partition_id=queued.partition_id,
                hide=bool(params.get("hide", True)),
            )
        if queued.action == "Set Read-Only":
            return SetReadOnlyOperation(
                partition_id=queued.partition_id,
                readonly=bool(params.get("readonly", True)),
            )
        if queued.action == "Wipe Partition":
            return WipePartitionOperation(
                partition_id=queued.partition_id,
                passes=int(params.get("passes", 1) or 1),
                method=str(params.get("method", "zeros")),
            )
        if queued.action == "Recover Partition":
            return RecoverPartitionOperation(
                disk_id=queued.disk_id,
                scan_type=str(params.get("scan_type", "quick")),
            )
        if queued.action == "Wipe Disk":
            method_value = str(params.get("method", "quick")).lower()
            if method_value in {"zero", "zeros"}:
                wipe_method = WipeMethod.ZERO
            elif method_value in {"random", "rnd"}:
                wipe_method = WipeMethod.RANDOM
            else:
                wipe_method = WipeMethod.QUICK
            return WipeDiskOperation(
                disk_id=queued.disk_id,
                method=wipe_method,
                passes=int(params.get("passes", 1) or 1),
                verify=bool(params.get("verify", True)),
            )
        return None

    def _normalize_params(self, action: str, params: Dict[str, object]) -> Dict[str, object]:
        normalized = dict(params)

        if action == "Check File System":
            if "fix_errors" not in normalized:
                normalized["fix_errors"] = bool(normalized.get("auto_fix", True))
            if "force_dismount" not in normalized:
                normalized["force_dismount"] = bool(normalized.get("recover_bad_sectors", False))

        if action == "Defragment":
            method = str(normalized.get("method", "")).strip().lower()
            if "optimize" not in normalized:
                normalized["optimize"] = method in {"full", "consolidate free space"}
            if "force_defrag" not in normalized:
                normalized["force_defrag"] = method == "full"

        if action in {"Wipe Partition", "Wipe Disk"}:
            wipe_method, passes = self._normalize_wipe_method(normalized.get("method"))
            normalized.setdefault("method", wipe_method)
            normalized.setdefault("passes", passes)

        if action in {"Recover Partition", "Surface Test"}:
            mode = str(normalized.get("mode") or normalized.get("scan_type", "quick")).lower()
            normalized["scan_type"] = "full" if ("deep" in mode or "full" in mode) else "quick"

        if action in {"Initialize Disk", "Convert Disk"}:
            style = str(normalized.get("partition_style") or normalized.get("target_partition_type", "GPT")).lower()
            normalized["target_partition_type"] = "mbr" if "mbr" in style else "gpt"

        if action in {"Clone Disk", "Clone/Migrate", "Clone/Migrate OS"}:
            normalized.setdefault("target_disk_id", normalized.get("target_disk"))
            normalized.setdefault("source_disk_id", normalized.get("source_disk"))

        if action == "Clone Partition":
            normalized.setdefault("target_partition_id", normalized.get("target_disk_id"))

        return normalized

    @staticmethod
    def _normalize_wipe_method(method_value: object) -> Tuple[str, int]:
        method_text = str(method_value or "").strip().lower()
        if "gutmann" in method_text:
            return "random", 7
        if "dod" in method_text:
            return "zeros", 3
        if "random" in method_text:
            return "random", 1
        if "zero" in method_text:
            return "zeros", 1
        if method_text in {"random", "zeros", "zero", "quick"}:
            return ("zeros" if method_text in {"zero", "zeros"} else method_text), 1
        return "quick", 1
