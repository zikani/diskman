# DiskMan Issue Tracker & Engineering Backlog

This backlog documents verified unimplemented features, missing wiring, fallback/simulated data, bugs, and technical debt identified during codebase auditing. Each issue includes affected modules, root cause, and concrete acceptance criteria.

---

## Summary Index

| ID | Category | Priority | Title |
| :--- | :--- | :--- | :--- |
| [ISSUE-001](#issue-001) | Feature Gap | High | Implement real Linux/macOS block-device execution backend |
| [ISSUE-002](#issue-002) | Feature Gap | High | Replace `Primary to Logical` label stub with real partition type conversion |
| [ISSUE-003](#issue-003) | Feature Gap | Medium | Build standards-compliant ISO9660 / USB flashing in `create_bootable_media` |
| [ISSUE-004](#issue-004) | Feature Gap | Medium | Implement dedicated OS Migration bootloader/fstab relocation |
| [ISSUE-005](#issue-005) | Feature Gap | Medium | Support non-destructive cluster size adjustment instead of reformatting |
| [ISSUE-006](#issue-006) | Bug / Wiring | High | Wire `SettingsPage` preferences to runtime UI and service behavior |
| [ISSUE-007](#issue-007) | Bug | High | Replace startup native `QMessageBox` popups in `main.py` with frameless dialogs |
| [ISSUE-008](#issue-008) | Bug | High | Enforce system/protected volume guards inside `BaseOperation` & `DiskStateStore` |
| [ISSUE-009](#issue-009) | Bug | Medium | Fix non-contiguous unallocated allocation & start-offset handling in resize |
| [ISSUE-010](#issue-010) | Bug | Medium | Handle drive letter exhaustion cleanly in `DiskStateStore._next_drive_letter()` |
| [ISSUE-011](#issue-011) | Bug | Low | Add subprocess timeout to Windows `format` execution in `format.py` |
| [ISSUE-012](#issue-012) | Missing UI | Medium | Add direct `Convert Now` execution + inline progress bar on `DiskConverterPage` |
| [ISSUE-013](#issue-013) | Missing UI | Medium | Add virtual disk detach/remove management in UI and `DiskStateStore` |
| [ISSUE-014](#issue-014) | Simulated Data | Medium | Replace synthesized Linux S.M.A.R.T., NTFS geometry, and fallback test speeds with real telemetry |
| [ISSUE-015](#issue-015) | Tech Debt | Medium | Remove orphaned `ui/widgets/disk_pages.py` duplicate and unused `ui/icons/generated/` assets |
| [ISSUE-016](#issue-016) | Tech Debt | High | Fix broken `tests/ui_demo.py` imports, eliminate silent `except Exception: pass`, and expand test coverage |

---

## Feature Gaps (Unimplemented / Metadata-Only)

### ISSUE-001
**Title:** Implement real Linux/macOS block-device execution backend  
**Labels:** `enhancement`, `core`, `linux`, `high-priority`  
**Affected Files:** `core/operations/disk_ops/*.py`, `core/operations/partition_ops/*.py`, `core/disk_store.py`  
**Description:**  
On Windows, operations invoke `diskpart` / `format`, whereas on Linux and macOS most operations (`resize.py`, `merge.py`, `delete.py`, `rebuild_mbr.py`, `set_active.py`, `hide_partition.py`, `set_readonly.py`, `defragment.py`, `change_drive_letter.py`, `recover_partition.py`) only update sparse `.img` headers or `disk_registry.json`. Meanwhile `format.py` and `create.py` execute `mkfs.ext4` against a temporary 4 MiB `.tmp` file that is immediately deleted, and `check_filesystem.py` runs read-only `e2fsck -n` on the disk image header.  
**Acceptance Criteria:**
- Add real loopback/image-offset partitioning (`parted`, `losetup`, `mkfs.*`, `resize2fs`, `e2fsck -p`) for managed `.img` files when elevated privileges/tools exist.
- Clearly distinguish image-backed managed disks from live physical block devices in operation logs and results.

---

### ISSUE-002
**Title:** Replace `Primary to Logical` stub with dedicated partition table conversion operation  
**Labels:** `bug`, `feature-gap`, `operations`  
**Affected Files:** `core/operation_service.py` (line 267), `core/disk_store.py` (line 627), `ui/main_window.py`  
**Description:**  
`OperationService._build_operation()` routes `"Primary to Logical"` into `ChangeLabelOperation` instead of a dedicated partition-type operation, and `DiskStateStore.apply_operation_mutation()` only flips `"Primary"` / `"Logical"` in JSON without validating MBR 4-slot / Extended partition constraints.  
**Acceptance Criteria:**
- Create `ConvertPartitionTypeOperation` under `core/operations/partition_ops/`.
- Validate that the target disk uses MBR (GPT disks do not use logical partitions) and enforce extended-container rules before conversion.

---

### ISSUE-003
**Title:** Build standards-compliant ISO9660 / USB flashing in `create_bootable_media`  
**Labels:** `enhancement`, `toolkit`, `bootable-media`  
**Affected Files:** `core/toolkit/toolkit_service.py` (line 335), `ui/widgets/diskman_pages.py`  
**Description:**  
`ToolkitService.create_bootable_media()` currently writes a 2 MiB padded file with a `DISKMAN-RESCUE-ISO-v1` header regardless of whether the user selected **USB Boot Drive**, **Export ISO**, or **Burn CD/DVD**.  
**Acceptance Criteria:**
- Generate a valid ISO9660 filesystem via `xorriso` / `genisoimage` when available, with graceful capability warning if unavailable.
- Add explicit confirmation and block-device writing support for removable USB drives (`USB Boot Drive`) and optical media (`Burn CD/DVD`).

---

### ISSUE-004
**Title:** Implement dedicated OS Migration bootloader and fstab/BCD relocation  
**Labels:** `enhancement`, `cloning`  
**Affected Files:** `core/toolkit/toolkit_service.py` (line 398), `ui/main_window.py` (line 2905)  
**Description:**  
Selecting **OS Migration to SSD** navigates to `DiskClonePage` and delegates directly to `CloneDiskOperation`, without selecting system/boot partitions specifically or updating EFI/BCD/`fstab` UUID references.  
**Acceptance Criteria:**
- Add a dedicated `MigrateOSOperation` targeting OS + EFI/Boot partitions, proportional shrinking when migrating to smaller SSDs, and boot entry verification.

---

### ISSUE-005
**Title:** Support non-destructive cluster size adjustment  
**Labels:** `enhancement`, `operations`  
**Affected Files:** `core/operation_service.py` (line 255), `core/disk_store.py` (line 596)  
**Description:**  
`Change Cluster Size` currently instantiates `FormatPartitionOperation`, and `DiskStateStore` only preserves data because it special-cases `if action != "Change Cluster Size"`.  
**Acceptance Criteria:**
- Implement a dedicated `ChangeClusterSizeOperation` that checks filesystem support (`NTFS` / `FAT32`) and preserves existing files.

---

## Bugs & Unwired Controls

### ISSUE-006
**Title:** Wire `SettingsPage` preferences to live application behavior  
**Labels:** `bug`, `settings`, `ui`, `high-priority`  
**Affected Files:** `ui/main_window.py` (lines 1982–2176), `core/settings_service.py`  
**Description:**  
All toggles and dropdowns in `SettingsPage` (`auto_refresh_disk_info`, `show_system_partitions`, `show_unallocated_space`, `theme`, `language`, `low_space_warning`, `temp_warnings`, `pre_operation_snapshots`, `require_destructive_confirmation`, `default_wipe_method`) save to JSON cleanly but are ignored by `MainWindow`, `PartitionManagerPage`, and `OperationService`.  
**Acceptance Criteria:**
- Apply `show_system_partitions` and `show_unallocated_space` when rendering `DiskManDiskCard` tiles.
- Honor `require_destructive_confirmation` in `confirm_and_apply_operations()` and `default_wipe_method` in `WipeDiskDialog` / `WipePartitionDialog`.
- Implement light/dark QSS theme switching and periodic refresh timer when enabled.

---

### ISSUE-007
**Title:** Replace startup native `QMessageBox` calls in `main.py` with frameless dialogs  
**Labels:** `bug`, `ui`, `frameless`  
**Affected Files:** `main.py` (lines 4, 26–54)  
**Description:**  
When `main.py` runs without `--safe` and without administrator/root privileges, it shows `QMessageBox.question`, `QMessageBox.critical`, and `QMessageBox.warning` instead of DiskMan's frameless `CustomMessageBox` / `ConfirmOperationDialog`.  
**Acceptance Criteria:**
- Replace all `QMessageBox` usage in `main.py` with frameless `DiskManStyledDialog` prompts matching the rest of the application.

---

### ISSUE-008
**Title:** Enforce system/protected volume guards inside `BaseOperation` and `DiskStateStore`  
**Labels:** `bug`, `security`, `safety`, `high-priority`  
**Affected Files:** `core/disk_store.py` (line 530), `core/operation_service.py`  
**Description:**  
Protection against formatting, deleting, or wiping system volumes (`system=True` / `is_host_protected=True`) is enforced only in UI button states (`PartitionManagerService.determine_operation_availability`). Programmatic callers queueing operations directly against `OperationService` or `DiskStateStore` bypass this guard.  
**Acceptance Criteria:**
- Reject destructive operations targeting protected/system volumes inside `OperationService.execute_queue()` and `DiskStateStore.apply_operation_mutation()`.
- Add unit tests verifying system-partition protection at the service and store layers.

---

### ISSUE-009
**Title:** Fix non-contiguous unallocated allocation & missing start-offset updates during Resize/Move  
**Labels:** `bug`, `core`, `partitions`  
**Affected Files:** `core/disk_store.py` (lines 667–703)  
**Description:**  
When growing a partition, `DiskStateStore.apply_operation_mutation()` takes capacity from the first `Unallocated` region anywhere on the disk rather than adjacent space, and `new_start` offset adjustments from `ResizeDialog` are ignored.  
**Acceptance Criteria:**
- Check adjacency before extending a partition and consume space from the neighboring `Unallocated` slot.
- Support shifting partition start offsets (`Move`) and updating surrounding unallocated segments accurately.

---

### ISSUE-010
**Title:** Handle drive letter exhaustion cleanly in `DiskStateStore._next_drive_letter()`  
**Labels:** `bug`, `core`  
**Affected Files:** `core/disk_store.py` (lines 513–528)  
**Description:**  
`_used_drive_letters()` always seeds `used = {"C:"}` and `_next_drive_letter()` silently returns `"Z:"` once `D:`–`Z:` are exhausted, creating duplicate device identifiers across partitions.  
**Acceptance Criteria:**
- Raise or return a clear error/empty state when all drive letters are exhausted, or assign Linux/numbered partition IDs (`/dev/imgNpM`) cleanly.

---

### ISSUE-011
**Title:** Add subprocess timeout to Windows `format` execution  
**Labels:** `bug`, `windows`, `reliability`  
**Affected Files:** `core/operations/partition_ops/format.py` (line 63)  
**Description:**  
`FormatPartitionOperation.execute()` calls `process.communicate(input="\nY\n")` without a `timeout`, risking an indefinite worker hang if `format` blocks on an interactive prompt or unresponsive volume.  
**Acceptance Criteria:**
- Add explicit timeout handling and terminate hung child processes gracefully on cancellation or timeout.

---

### ISSUE-012
**Title:** Add direct `Convert Now` execution & inline progress bar on `DiskConverterPage`  
**Labels:** `enhancement`, `ui`  
**Affected Files:** `ui/main_window.py` (lines 2209–2427)  
**Description:**  
`DiskConverterPage` only provides **Preview Changes** and **Queue Conversion**, unlike `DiskClonePage`, `PartitionRecoveryPage`, and `BootableMediaPage`, which include direct execution workers and inline live progress bars.  
**Acceptance Criteria:**
- Add a **Convert Now** button, background `QThread` conversion worker, and inline `QProgressBar` on `DiskConverterPage`.

---

### ISSUE-013
**Title:** Add virtual disk detach/remove management in UI and `DiskStateStore`  
**Labels:** `enhancement`, `ui`, `storage`  
**Affected Files:** `ui/widgets/dialogs.py` (line 2178), `core/disk_store.py` (line 421)  
**Description:**  
Users can attach new virtual disks through `VirtualDiskDialog`, but there is no UI or store action to detach a virtual disk or clean up its `.img` file.  
**Acceptance Criteria:**
- Add a **Detach Virtual Disk** action on virtual disk cards/sidebar and remove stale backing images cleanly on user confirmation.

---

## Simulated / Synthetic Telemetry

### ISSUE-014
**Title:** Replace synthesized Linux S.M.A.R.T., NTFS geometry, and benchmark/surface fallbacks with real telemetry  
**Labels:** `enhancement`, `telemetry`, `hardware`  
**Affected Files:** `ui/disk_utils.py` (lines 417–430), `core/performance_service.py` (line 68), `ui/main_window.py` (lines 1430–1445), `ui/widgets/dialogs.py` (lines 974–982, 1265, 1632, 1727)  
**Description:**  
Several hardware-reporting panels fall back to synthesized/static numbers:
- `ui/disk_utils.py`: `get_smart_data()` returns static attribute health values (`100`/`0`) instead of parsing `smartctl -A -j` output on Linux.
- `core/performance_service.py`: `run_benchmark()` records an instantaneous I/O snapshot instead of running sequential + 4K random read/write workloads; `PerformancePage` derives 4K random metrics via `read * 0.42` / `write * 0.38`.
- `PropertiesDialog`: Tab 3 displays fixed sector/cluster/alignment text rather than live filesystem metadata.
- `SurfaceTestDialog`: Uses a fallback `32,698,479,411` byte count if `total_bytes == 0` and `4200.0 MB/Min` speed when `bytes_verified == 0`.  
**Acceptance Criteria:**
- Query `smartctl` (when installed) and Linux `/sys/block/*/stat` / `blockdev` for real drive geometry & S.M.A.R.T. metrics.
- Implement real multi-block sequential + random 4K benchmark runs in `PerformanceService` inside a worker thread.
- Display `"Unavailable"` instead of hardcoded constants when hardware telemetry cannot be read.

---

## Tech Debt & Hygiene

### ISSUE-015
**Title:** Remove orphaned `ui/widgets/disk_pages.py` duplicate and consolidate icon assets  
**Labels:** `tech-debt`, `cleanup`  
**Affected Files:** `ui/widgets/disk_pages.py`, `ui/icons/generated/`, `assets_generator.py`  
**Description:**  
`ui/widgets/disk_pages.py` is an unreferenced duplicate of `ui/widgets/diskman_pages.py`. Additionally, `ui/widgets/diskman_pages.py` draws all UI icons programmatically in `QPainter` (`load_svg_icon()`), leaving 40+ generated files in `ui/icons/generated/` unused.  
**Acceptance Criteria:**
- Delete `ui/widgets/disk_pages.py` after verifying zero imports.
- Decide whether to load SVGs from `ui/icons/generated/` or prune unused generated files and update `assets_generator.py`.

---

### ISSUE-016
**Title:** Repair `tests/ui_demo.py`, replace silent `except Exception: pass`, and expand test suite  
**Labels:** `tech-debt`, `testing`, `high-priority`  
**Affected Files:** `tests/ui_demo.py`, `core/`, `ui/`, `tests/`  
**Description:**  
- `tests/ui_demo.py` imports removed classes `DiskInfoWidget` and `DiskPartition` from `ui.main_window` (`ImportError` at runtime) and contains mock disk lists + `QMessageBox`.
- Multiple bare `except Exception: pass` blocks in `core/disk_store.py`, `core/toolkit/toolkit_service.py`, `core/operations/partition_ops/{format,merge,wipe_partition}.py`, `ui/disk_utils.py`, and `ui/widgets/dialogs.py` silently swallow failures.
- Unit tests (`tests/`) only cover 12 cases and do not exercise `DiskStateStore`, `ToolkitService`, `PerformanceService`, `SettingsService`, or PyQt5 dialog/page flows.  
**Acceptance Criteria:**
- Update or remove `tests/ui_demo.py` so it runs cleanly against `DiskManDiskCard` / `DiskManPartitionBlock`.
- Log caught exceptions cleanly with `logger.debug` / `logger.warning`.
- Add automated test modules for `DiskStateStore`, `ToolkitService`, `PerformanceService`, `SettingsService`, and UI workflows.
