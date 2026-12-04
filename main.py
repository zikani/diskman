import argparse
import os
import sys
from PyQt5.QtWidgets import QApplication, QDialog
from PyQt5.QtGui import QIcon

from core.settings_service import SettingsService
from core.utils import configure_logging, is_admin, run_as_admin
from ui.main_window import MainWindow
from ui.theme import apply_theme
from ui.widgets.dialogs import ConfirmOperationDialog, CustomMessageBox


def parse_args():
    parser = argparse.ArgumentParser(description="DiskMan application")
    parser.add_argument("--debug", action="store_true", help="Enable debug logging")
    parser.add_argument("--safe", action="store_true", help="Run in safe mode (no write operations)")
    return parser.parse_args()


def main():
    args = parse_args()
    configure_logging(debug=args.debug)
    os.environ["DISKMAN_SAFE_MODE"] = "1" if args.safe else "0"

    app = QApplication(sys.argv)
    app.setStyle("Fusion")

    # Apply user's saved theme before displaying any frameless startup prompts
    settings = SettingsService()
    apply_theme(None, settings.get("theme", "Light (Default)"))

    icon_path = os.path.join(os.path.dirname(__file__), "diskman.ico")
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))

    # Check for admin privileges if not in safe mode using DiskMan frameless dialogs
    if not args.safe and not is_admin():
        prompt = ConfirmOperationDialog(
            "Administrator Privileges Required",
            "DiskMan requires administrator privileges to manage physical disks.",
            subtext="Would you like to restart the application with elevated privileges, or continue in Safe Mode with physical drive protection?",
            warning=True,
        )
        if prompt.exec_() == QDialog.Accepted:
            if run_as_admin():
                sys.exit(0)
            else:
                CustomMessageBox(
                    "Elevation Failed",
                    "Failed to restart with administrator privileges. Please run DiskMan manually with sudo or administrator access.",
                    warning=True,
                ).exec_()
                sys.exit(1)
        else:
            CustomMessageBox(
                "Limited Privileges",
                "DiskMan will run in SAFE MODE because elevated privileges were declined. Physical block write operations are disabled; workspace disk images remain available.",
                warning=True,
            ).exec_()
            os.environ["DISKMAN_SAFE_MODE"] = "1"
            args.safe = True

    window = MainWindow(safe_mode=args.safe, debug_mode=args.debug)
    window.show()

    sys.exit(app.exec_())


if __name__ == "__main__":
    main()