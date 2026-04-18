import argparse
import os
import sys
from PyQt5.QtWidgets import QApplication
from ui.main_window import MainWindow
from core.utils import configure_logging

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
    
    # Set application style
    app.setStyle('Fusion')
    
    # Create and show the main window
    window = MainWindow(safe_mode=args.safe, debug_mode=args.debug)
    window.show()
    
    # Run the application
    sys.exit(app.exec_())

if __name__ == "__main__":
    main()