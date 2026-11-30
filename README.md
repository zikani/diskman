# DiskMan

[![CI](https://github.com/zikani/diskman/actions/workflows/ci.yml/badge.svg)](https://github.com/zikani/diskman/actions/workflows/ci.yml)
[![Release](https://github.com/zikani/diskman/actions/workflows/release.yml/badge.svg)](https://github.com/zikani/diskman/actions/workflows/release.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.8+](https://img.shields.io/badge/Python-3.8%2B-blue.svg)](https://www.python.org/)

**DiskMan** is a modern, cross-platform desktop disk and partition manager built with Python and PyQt5. It pairs a clean, frameless workstation interface with an asynchronous operation engine, live chunked progress tracking, hardware S.M.A.R.T. telemetry, and an integrated 14-tool disk maintenance suite.

---

## Key Features

### Disk & Partition Management
- **Dual Layout Views:** Switch between interactive proportional disk tile cards and a structured partition table (`Partition Manager`).
- **Full Partition Lifecycle:** Create, delete, resize/move, extend/shrink, merge adjacent volumes, format (`NTFS`, `EXT4`, `FAT32`, `exFAT`), clone, hide/unhide, set active/read-only, change drive letter, relabel, check filesystem integrity, defragment, and wipe partitions.
- **Disk-Level Operations:** Disk cloning, OS migration, MBR/GPT partition-table conversion, MBR rebuilding, disk wiping, and surface bad-sector scanning.
- **Queued Execution with Undo/Redo:** Stage changes in the pending queue, inspect updated capacity properties before committing, undo/redo queued actions, or execute immediately.

### Real-Time Progress & Safety
- **Multi-Surface Live Progress Bars:** Long-running operations run off the UI thread (`QThread`) and stream live step descriptions and percentages across disk cards, the contextual actions sidebar, the pending operations bar (with mid-operation cancel support), active tasks view, and tool dialogs.
- **System Volume Protection:** Automatically flags host OS root mounts (`system=True`) to prevent accidental destructive writes.
- **Cross-Platform Storage Engine:** Integrates native Windows/WMI disk telemetry on Windows and Linux host volume discovery + persistent sparse virtual disks (`~/.DiskMan/disks/` & `~/.DiskMan/disk_registry.json`) on Linux/macOS.
- **Safe Dry-Run Mode:** Launch with `--safe` to validate workflows without mutating disk data.

### Built-In Workstation Modules
- **Discovery Dashboard:** Storage capacity overview, drive health status summary, and quick launch cards.
- **Disk Clone & OS Migration:** Source-to-target visual preview, SSD 4K alignment toggle, sector verification, and direct live cloning.
- **Disk Converter:** Non-destructive MBR ↔ GPT workflow and preview.
- **Partition Recovery:** Quick and deep scans backed by persistent deleted-partition metadata and live progress feedback.
- **Bootable Media Creator:** Rescue ISO and USB media builder backed by `ToolkitService`.
- **DiskMan Toolkit (14 Utilities):** 4K Alignment Check, Disk Cleanup, Boot Repair, Data Recovery Scan, Partition Backup, Filesystem Integrity Scan, System Optimization, Drive Defragmentation, and more via frameless live-progress dialogs.
- **Performance & S.M.A.R.T. Health Monitor:** Live I/O gauges, drive temperature indicators, and S.M.A.R.T. attribute inspection (`DiskMan DiskHealth`).
- **Active Tasks & Settings:** Live execution tracking, operation history log, and persistent configuration.

---

## Requirements

- **Python:** 3.8 or newer (`3.10`–`3.12` tested in CI)
- **Runtime Packages:** `PyQt5>=5.15.0`, `psutil>=5.8.0`
- **Windows Only (auto-selected via environment markers):** `wmi>=1.5.1`, `pywin32>=300`

---

## Installation & Quick Start

1. **Clone the repository:**
   ```sh
   git clone https://github.com/zikani/diskman.git
   cd diskman
   ```

2. **Install dependencies:**
   ```sh
   pip install -r requirements.txt
   ```

3. **Run DiskMan:**
   ```sh
   python main.py
   ```

### Command-Line Options

| Flag | Description |
| :--- | :--- |
| `--debug` | Enable verbose debug logging to console and log handlers |
| `--safe` | Run in non-destructive safe mode (validates pipelines without writing to disk) |

Example:
```sh
python main.py --debug --safe
```

---

## Architecture & Project Structure

```text
diskman/
├── .github/
│   └── workflows/
│       ├── ci.yml                  # Cross-platform lint, unit tests & headless UI smoke CI
│       └── release.yml             # Automated Linux & Windows standalone build releases
├── core/
│   ├── disk_store.py               # Host discovery & persistent sparse-image disk registry
│   ├── operation_service.py        # Operation factory, queue orchestration & cancellation
│   ├── partition_manager_service.py# Partition availability rules & queued task manager
│   ├── performance_service.py      # I/O benchmarking & S.M.A.R.T. health telemetry
│   ├── settings_service.py         # Persistent JSON application settings
│   ├── toolkit/
│   │   └── toolkit_service.py      # 14 maintenance, recovery, alignment & rescue tools
│   └── operations/
│       ├── base_operation.py       # BaseOperation lifecycle, validation & progress hooks
│       ├── disk_ops/               # Clone, Convert, Rebuild MBR, Surface Test, Wipe Disk
│       └── partition_ops/          # Create, Delete, Resize, Format, Merge, Recover, etc.
├── docs/
│   └── ARCHITECTURE.md             # Developer architecture & extension guide
├── ui/
│   ├── main_window.py              # Frameless MainWindow & workspace navigation
│   ├── disk_utils.py               # DiskManager cross-platform data adapter
│   ├── icons/                      # Vector SVG asset set & generated UI icons
│   └── widgets/
│       ├── diskman_pages.py        # DiskManDiskCard, Discovery, Clone, Recovery & Media pages
│       └── dialogs.py              # Frameless DiskManStyledDialog modals & progress dialogs
├── tests/
│   ├── test_disk.py                # Disk discovery & WMI adapter unit tests
│   └── test_disk_manager.py        # Operation validation, queue & safe-mode tests
├── main.py                         # CLI bootstrap, privilege check & app entry point
├── requirements.txt                # Platform-aware Python dependencies
└── setup.py                        # Package configuration & console entry point
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for details on adding operations, toolkit modules, or custom frameless UI dialogs.

---

## Testing & Verification

Run the full unit test suite:

```sh
python -m unittest discover -s tests -v
```

Run syntax verification across the application:

```sh
python -m py_compile main.py ui/main_window.py ui/disk_utils.py ui/widgets/dialogs.py ui/widgets/diskman_pages.py
```

---

## GitHub Workflows

DiskMan includes two automated GitHub Actions workflows in `.github/workflows/`:

- **`ci.yml` (Continuous Integration):** Runs on every push and pull request across Ubuntu (`Python 3.10`, `3.11`, `3.12`) and Windows (`Python 3.11`). Executes syntax compilation, unit tests, and an offscreen PyQt5 UI smoke test under Xvfb.
- **`release.yml` (Release Builds):** Triggers on semantic version tags (`v*`) or manual dispatch to build standalone Linux and Windows binaries via PyInstaller and attach them to GitHub Releases.

---

## Contributing

Contributions, bug reports, and feature proposals are welcome. Open an issue to discuss changes before submitting a pull request, and make sure the test suite passes locally.

---

## License

This project is licensed under the MIT License — see [LICENSE](LICENSE) for details.