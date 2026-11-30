# DiskMan Architecture

This document outlines the internal architecture of **DiskMan** for contributors extending disk operations, toolkit utilities, or the PyQt5 workstation interface.

---

## Layered Design

DiskMan separates UI presentation, operation orchestration, and storage backends into three distinct layers:

1. **Presentation Layer (`ui/`)**
   - `ui/main_window.py`: Hosts the frameless `MainWindow`, left navigation rail, `PartitionManagerPage`, `PerformancePage`, `TasksPage`, `SettingsPage`, and `ToolkitPage`.
   - `ui/widgets/diskman_pages.py`: Reusable `DiskManDiskCard`, `DiskManPartitionBlock`, `DiskManTelemetryChip`, and multi-step pages (`DiscoveryPage`, `DiskClonePage`, `PartitionRecoveryPage`, `BootableMediaPage`).
   - `ui/widgets/dialogs.py`: `DiskManStyledDialog` frameless dialog base and all interactive modals (`ResizeDialog`, `MergeDialog`, `SurfaceTestDialog`, `DiskHealthDialog`, `ToolkitExecutionDialog`, etc.).

2. **Service & Orchestration Layer (`core/`)**
   - `core/partition_manager_service.py`: Validates operation availability per disk/partition state, manages the pending/undo/redo queues, and executes queued operations sequentially.
   - `core/operation_service.py`: Maps high-level UI intents to concrete `BaseOperation` subclasses, wires progress/status/error callbacks, and supports cooperative mid-operation cancellation.
   - `core/performance_service.py` & `core/toolkit/toolkit_service.py`: Provide live drive benchmarking, S.M.A.R.T. telemetry aggregation, and 14 maintenance/diagnostic tools.

3. **Storage & Operation Engine (`core/disk_store.py`, `core/operations/`)**
   - `core/operations/base_operation.py`: Base class implementing step validation, cancellation checkpoints (`_run_step`), structured `OperationResult` payloads, and normalized `0.0`–`1.0` progress reporting.
   - `core/disk_store.py`: Persistent sparse-image disk store (`~/.DiskMan/disks/*.img` + `~/.DiskMan/disk_registry.json`) alongside live host filesystem inspection so every disk and partition action runs end-to-end across platforms without mutating the host OS root (`system=True`).
   - On Windows hosts with administrator privileges, `ui/disk_utils.py` (`DiskManager`) and `core/operations/*` additionally interface with native WMI and OS utilities.

---

## Asynchronous Progress Flow

Long-running operations never block the Qt event loop:

1. UI components spawn dedicated `QThread` workers (`_OperationWorker`, `_CloneWorker`, `_RecoveryScanWorker`, `_BootableBuildWorker`, `_SurfaceScanWorker`, `_ToolkitWorker`).
2. Workers invoke `BaseOperation` / `ToolkitService` methods passing progress callbacks.
3. Progress signals update live widgets across the UI:
   - Target `DiskManDiskCard` inline progress banner
   - Contextual right-hand actions sidebar progress card
   - Bottom pending queue bar with a live **Cancel** button
   - `TasksPage` live task progress row and operation history table

---

## Extending DiskMan

### Adding a New Operation
1. Create a subclass of `BaseOperation` under `core/operations/disk_ops/` or `core/operations/partition_ops/`.
2. Emit step progress via `self._run_step(progress, description, delay)` so cancellation and progress bars work automatically.
3. Register the operation mapping in `core/operation_service.py` and availability rules in `core/partition_manager_service.py`.
4. Add or bind a frameless `DiskManStyledDialog` in `ui/widgets/dialogs.py` and wire it in `PartitionManagerPage`.

### Safe Mode
Passing `--safe` sets `DISKMAN_SAFE_MODE=1`. All validation and progress steps still execute while destructive disk writes are bypassed, making UI and integration debugging safe on developer machines.
