"""
Service layer for building and executing queued disk operations.
Enforces protected system/host volume guards, pre-operation snapshots, and complete op routing.
"""

from dataclasses import dataclass, field
import time
import uuid
from typing import Callable, Dict, List, Optional, Tuple

from .disk_engine import DiskEngine
from .disk_store import DiskStateStore
from .models import FileSystem
from .settings_service import SettingsService
from .operations.base_operation import OperationResult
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
        stop_on_error: bool = False,
    ) -> List[dict]:
        results = []
        store = DiskStateStore.get_instance()
        settings = SettingsService()
        take_snapshots = bool(settings.get("pre_operation_snapshots", True))
        halted_on_error = False

        for index, queued in enumerate(queued_ops, start=1):
            started_at = time.time()
            if halted_on_error:
                result = {
                    "operation_id": queued.operation_id,
                    "success": False,
                    "operation_success": False,
                    "reconciled": False,
                    "reconciliation_required": False,
                    "message": f"Skipped due to prior failure: {queued.summary()}",
                    "action": queued.action,
                    "status": "skipped",
                    "started_at": started_at,
                    "ended_at": time.time(),
                }
                queued.status = "skipped"
                results.append(result)
                continue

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
                    "operation_success": False,
                    "reconciled": False,
                    "reconciliation_required": False,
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
                if stop_on_error:
                    halted_on_error = True
                continue

            if queued.action in self.destructive_actions or queued.action in {
                "Change Drive Letter", "Hide Partition", "Resize / Move", "Resize/Move"
            }:
                check_targets = (
                    self._collect_overwritten_targets(queued)
                    if queued.action in self.destructive_actions
                    else [(queued.disk_id, queued.partition_id)]
                )
                blocked_msg = ""
                if not check_targets:
                    blocked_msg = f"Blocked {queued.action}: missing target device specification."
                for t_disk, t_part in check_targets:
                    is_prot, prot_msg = store.is_protected_target(t_disk, t_part)
                    if is_prot:
                        blocked_msg = f"Blocked destructive action on protected volume: {prot_msg}"
                        break
                    disk_obj, _, part_obj, ambiguous = store.resolve_target(t_disk, t_part)
                    if ambiguous:
                        blocked_msg = f"Ambiguous target partition '{t_part}'; multiple disks share that identifier."
                        break
                    if disk_obj is None:
                        if DiskEngine.is_physical_device(t_disk) or DiskEngine.is_physical_device(t_part):
                            blocked_msg = f"Blocked destructive action on unconfirmed/unregistered physical device {t_disk or t_part}."
                        else:
                            blocked_msg = f"Blocked {queued.action}: target '{t_disk or t_part}' could not be resolved in device registry."
                        break
                    is_whole_disk_op = queued.action in {
                        "Delete All", "Wipe Disk", "Initialize Disk", "Convert Disk",
                        "Rebuild MBR", "Clone Disk", "Clone/Migrate", "Clone/Migrate OS",
                    }
                    if not is_whole_disk_op and t_part and t_part not in (disk_obj.get("device"), "Disk", "Unallocated") and part_obj is None:
                        blocked_msg = f"Blocked {queued.action}: partition '{t_part}' was not found on {disk_obj.get('device')}."
                        break
                    # Linux lsblk imports explicitly mark missing/invalid START geometry.
                    # Do not permit partition-level destructive writes against an
                    # unverified, overlapping, or disk-boundary-truncated range.
                    if (
                        not is_whole_disk_op
                        and part_obj is not None
                        and disk_obj.get("is_physical")
                        and (
                            part_obj.get("geometry_verified") is False
                            or part_obj.get("geometry_overlap") is True
                            or part_obj.get("geometry_truncated") is True
                        )
                    ):
                        blocked_msg = (
                            f"Blocked {queued.action}: partition {t_part} on {t_disk} "
                            "has invalid/unverified physical geometry; refresh/reconcile first."
                        )
                        break
                    if (
                        queued.action in self.destructive_actions
                        and disk_obj.get("is_physical")
                        and not (queued.params or {}).get("confirm_physical")
                    ):
                        blocked_msg = f"Physical drive destructive protection active for {t_disk or t_part}; explicit confirmation required."
                        break
                if blocked_msg:
                    result = {
                        "operation_id": queued.operation_id,
                        "success": False,
                        "operation_success": False,
                        "reconciled": False,
                        "reconciliation_required": False,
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
                    if stop_on_error:
                        halted_on_error = True
                    continue

            if queued.action == "Format Partition" and queued.partition_type == "Unallocated":
                result = {
                    "operation_id": queued.operation_id,
                    "success": False,
                    "operation_success": False,
                    "reconciled": False,
                    "reconciliation_required": False,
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
                if stop_on_error:
                    halted_on_error = True
                continue

            operation = self._build_operation(queued)
            if operation is None:
                result = {
                    "operation_id": queued.operation_id,
                    "success": False,
                    "operation_success": False,
                    "reconciled": False,
                    "reconciliation_required": False,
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
                if stop_on_error:
                    halted_on_error = True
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
            try:
                with operation.active_operation_context():
                    operation_result = operation.execute()
                if operation_result is None:
                    operation_result = OperationResult(
                        success=False,
                        message=f"{queued.action} returned no result.",
                    )
            except Exception as exc:
                operation_result = OperationResult(
                    success=False,
                    message=f"{queued.action} failed with unexpected error: {exc}",
                    error=exc,
                )
            finally:
                self._active_operation = None

            mutated = False
            reconciliation_required = False
            if operation_result.success and not self.safe_mode:
                try:
                    mutated = bool(store.apply_operation_mutation(
                        queued.action,
                        queued.disk_id,
                        queued.partition_id,
                        queued.params or {},
                        operation_result.data or {},
                    ))
                except Exception:
                    mutated = False
                if not mutated:
                    reconciliation_required = True
                    store.reload()
                    store.get_all_non_wmi_disks()

            ended_at = time.time()
            if not operation_result.success:
                final_status = "failed"
                final_msg = operation_result.message
                if status_callback:
                    status_callback(final_msg, True)
                if stop_on_error:
                    halted_on_error = True
            elif reconciliation_required:
                final_status = "completed_reconciliation_required"
                final_msg = (
                    f"{operation_result.message} "
                    "(completed, reconciliation required — device state refreshed)"
                )
                if status_callback:
                    status_callback(final_msg, True)
            else:
                final_status = "success"
                final_msg = operation_result.message

            result = {
                "operation_id": queued.operation_id,
                "success": bool(operation_result.success),
                "operation_success": bool(operation_result.success),
                "reconciled": bool(mutated) if not self.safe_mode else bool(operation_result.success),
                "reconciliation_required": reconciliation_required,
                "message": final_msg,
                "action": queued.action,
                "status": final_status,
                "started_at": started_at,
                "ended_at": ended_at,
                "duration_ms": int((ended_at - started_at) * 1000),
                "data": operation_result.data or {},
                "mutated": mutated,
            }
            queued.status = final_status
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
