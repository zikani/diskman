# Contributing to DiskMan

Thank you for contributing to **DiskMan**. Please follow the guidelines below so code changes remain safe, cross-platform, and consistent with the existing architecture.

---

## Development Setup

1. **Clone and create a virtual environment:**
   ```sh
   git clone https://github.com/zikani/diskman.git
   cd diskman
   python -m venv .venv
   source .venv/bin/activate   # Windows: .venv\Scripts\activate
   ```

2. **Install dependencies:**
   ```sh
   pip install --upgrade pip
   pip install -r requirements.txt
   ```

3. **Launch safely during development:**
   ```sh
   python main.py --debug --safe
   ```
   > Always use `--safe` while iterating on UI flows or operation queuing so destructive steps do not mutate disk state unexpectedly.

---

## Engineering & Safety Rules

1. **Frameless UI Consistency:**
   - All modal dialogs must inherit from `DiskManStyledDialog` (`ui/widgets/dialogs.py`) using `Qt.FramelessWindowHint`.
   - Do not introduce native `QMessageBox` popups anywhere inside `MainWindow` or page widgets; use `CustomMessageBox` or `ConfirmOperationDialog`.

2. **Asynchronous Long-Running Work:**
   - Disk, clone, surface-scan, recovery, media creation, and toolkit actions must execute inside a `QThread` worker rather than on the main GUI thread.
   - Operations must report progress incrementally (`0.0` to `1.0`) and check `self._check_cancelled()` at every step.

3. **No Dummy or Hardcoded Fallback Telemetry:**
   - Do not ship fake model names, placeholder folder trees, or hardcoded metrics when discovery returns empty results. Render explicit empty states or propagate real errors cleanly.

4. **QSS Styling Compatibility:**
   - Never use 8-digit `#RRGGBBAA` hex colors in Qt stylesheets (Qt interprets `#XXXXXXXX` as `#AARRGGBB`). Always use `hex_to_rgba()` from `ui/widgets/diskman_pages.py`.

5. **Protect System Volumes:**
   - Destructive operations (`Delete Partition`, `Format Partition`, `Wipe Partition`, `Wipe Disk`) must refuse volumes flagged `system=True` both in UI availability checks and backend execution paths.

6. **Explicit Error Handling:**
   - Avoid silent `except Exception: pass` blocks; log exceptions with context via Python's `logging` module and surface actionable failure messages in `OperationResult`.

---

## Testing & Verification Checklist

Before opening a pull request, verify all checks locally:

```sh
# 1. Compile check
python -m py_compile main.py ui/main_window.py ui/disk_utils.py ui/widgets/dialogs.py ui/widgets/diskman_pages.py

# 2. Unit test suite
python -m unittest discover -s tests -v

# 3. Headless PyQt5 smoke check (Linux/CI)
QT_QPA_PLATFORM=offscreen python - <<'PY'
import sys
from PyQt5.QtWidgets import QApplication
from ui.main_window import MainWindow
app = QApplication(sys.argv)
win = MainWindow(safe_mode=True)
win.show()
app.processEvents()
win.close()
PY
```

---

## Pull Request Process

1. Check [docs/ISSUES.md](docs/ISSUES.md) or open a GitHub issue before large architectural changes.
2. Keep pull requests focused on one bug fix, feature, or tech-debt item.
3. Add or update unit tests in `tests/` whenever adding operations or modifying `OperationService`, `PartitionManagerService`, or `DiskStateStore`.
4. Ensure all GitHub Actions jobs in `.github/workflows/ci.yml` pass cleanly.
