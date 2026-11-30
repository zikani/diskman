# DiskMan Engineering & UI Guidelines

This guide defines the concrete conventions used across DiskMan's core engine and PyQt5 desktop interface.

---

## 1. UI & Visual Design Guidelines

- **Frameless Window Hierarchy:**
  - `MainWindow` (`ui/main_window.py`) and every modal inheriting `DiskManStyledDialog` (`ui/widgets/dialogs.py`) use `Qt.FramelessWindowHint` with custom title bars, drag-to-move mouse handlers, and unified window action buttons.
- **Visual Design Tokens:**
  - Primary Accent: `#2d7fea` (hover `#1d6fd8`)
  - Canvas Background: `#f8fafc` / `#ffffff`
  - Border Neutral: `#e2e8f0` / `#cbd5e1`
  - Primary Text: `#1e293b`, Secondary Text: `#64748b`
  - Warning / Danger: `#f59e0b` / `#dc2626`
  - Healthy / Success: `#16a34a`
- **Live Progress Feedback:**
  - Queued partition/disk execution must stream real-time progress simultaneously to:
    1. Target `DiskManDiskCard` inline progress panel
    2. Right contextual actions sidebar (`sidebar_progress_card`)
    3. Bottom pending operations bar (`pending_progress_bar` + Cancel button)
    4. `TasksPage` live running indicator
  - Percentage labels must define a minimum width (`>= 42px`) and right alignment to prevent clipping at `100%`.
- **QSS Color Rules:**
  - Use `hex_to_rgba("#rrggbb", alpha)` for translucent surfaces; never write 8-character hex literals in QSS.

---

## 2. Backend Operation Guidelines

- **Operation Class Contract (`core/operations/base_operation.py`):**
  - Validate parameters up front via `self._run_step_with_validation(progress, condition, message)`.
  - Break work into meaningful steps using `self._run_step(progress, description, delay)`.
  - Return `cancelled` immediately whenever `_run_step()` or `_check_cancelled()` yields a cancellation `OperationResult`.
  - Populate structured metadata in `OperationResult.data` so callers and `DiskStateStore` can persist state reliably.
- **Service Mapping (`core/operation_service.py`):**
  - Normalize incoming dialog parameter keys inside `_normalize_params()` before constructing operation instances.
  - Reject destructive operations when `safe_mode=True`.
- **State Persistence (`core/disk_store.py`):**
  - Keep host root mounts marked `system=True` and `is_host_protected=True` read-only against format/wipe/delete mutations.
  - Always call `self._consolidate_unallocated(disk)` and `self._save()` after modifying partition layouts.

---

## 3. Cross-Platform Guidelines

- Gate Windows-only packages (`wmi`, `pywin32`) with `; sys_platform == 'win32'` in `requirements.txt` and `setup.py`.
- Guard Windows-only APIs (`wmi`, `diskpart`, `format`) behind `platform.system() == 'Windows'` or `self.wmi is not None`, providing cross-platform paths via `psutil` and `DiskStateStore`.
- Resolve asset/file paths dynamically relative to `Path(__file__).resolve().parent` or user data directories (`~/.DiskMan`); never hardcode developer workstation paths.

---

## 4. Testing Guidelines

- Mock external OS/WMI calls in unit tests (e.g., `tests/test_disk.py`) and isolate temporary state directories when testing `DiskStateStore`, `SettingsService`, or `ToolkitService`.
- Keep unit tests executable on both headless Linux (`ubuntu-latest`) and Windows (`windows-latest`) without requiring elevated hardware privileges.
