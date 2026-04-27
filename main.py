import argparse
import os
import sys
from PyQt5.QtWidgets import QApplication, QMessageBox
from PyQt5.QtGui import QIcon
from ui.main_window import MainWindow
from core.utils import configure_logging, is_admin, run_as_admin

def parse_args():
    parser = argparse.ArgumentParser(description="DiskMan application")
    parser.add_argument("--debug", action="store_true", help="Enable debug logging")
    parser.add_argument("--safe", action="store_true", help="Run in safe mode (no write operations)")
    return parser.parse_args()


def main():
    args = parse_args()
    configure_logging(debug=args.debug)
    os.environ["DISKMAN_SAFE_MODE"] = "1" if args.safe else "0"

    # Create the application
    app = QApplication(sys.argv)
    
    # Check for admin privileges if not in safe mode
    if not args.safe and not is_admin():
        reply = QMessageBox.question(
            None, 
            "Administrator Privileges Required",
            "DiskMan requires administrator privileges to manage disks. \n\n"
            "Would you like to restart the application as administrator?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes
        )
        if reply == QMessageBox.Yes:
            if run_as_admin():
                sys.exit(0)
            else:
                QMessageBox.critical(
                    None,
                    "Elevation Failed",
                    "Failed to restart with administrator privileges. \n"
                    "Please run the application manually as administrator."
                )
                sys.exit(1)
        else:
            # User declined, but we can still run in safe mode or exit
            QMessageBox.warning(
                None,
                "Limited Privileges",
                "DiskMan will run in SAFE MODE because administrator privileges were declined. \n"
                "Write operations will be disabled."
            )
            os.environ["DISKMAN_SAFE_MODE"] = "1"
            args.safe = True
    
    # Set application style
    app.setStyle('Fusion')
    
    # Set application icon globally
    icon_path = os.path.join(os.path.dirname(__file__), "diskman.ico")
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))
    
    # Create and show the main window
    window = MainWindow(safe_mode=args.safe, debug_mode=args.debug)
    window.show()
    
    # Run the application
    sys.exit(app.exec_())

if __name__ == "__main__":
    main()