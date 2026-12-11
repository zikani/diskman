"""Offscreen PyQt5 UI & SettingsService tests ensuring zero fabricated telemetry and live theme switching."""

import os
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import QApplication, QLabel

from core.disk_store import DiskStateStore
from core.performance_service import PerformanceService
from core.settings_service import SettingsService
from ui.disk_utils import DiskInfo, DiskManager
from ui.main_window import DiskConverterPage, PerformancePage, SettingsPage
from ui.theme import apply_theme, resolve_theme_mode
from ui.widgets.dialogs import DiskHealthDialog, PropertiesDialog, SurfaceTestDialog
from ui.widgets.diskman_pages import BootableMediaPage, DiskManDiskCard


class TestSettingsAndUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._prev_data_dir = os.environ.get("DISKMAN_DATA_DIR")
        self.tmpdir = tempfile.TemporaryDirectory()
        os.environ["DISKMAN_DATA_DIR"] = self.tmpdir.name
        DiskStateStore._instance = None
        SettingsService._listeners = []
        apply_theme(None, "Light (Default)")

    def tearDown(self):
        SettingsService._listeners = []
        DiskStateStore._instance = None
        if self._prev_data_dir is None:
            os.environ.pop("DISKMAN_DATA_DIR", None)
        else:
            os.environ["DISKMAN_DATA_DIR"] = self._prev_data_dir
        self.tmpdir.cleanup()

    def test_settings_persistence_and_listener_notification(self):
        svc = SettingsService()
        received = []
        svc.subscribe(received.append)

        svc.save({**svc.all(), "theme": "Dark", "temp_threshold_c": 65, "cluster_size": "4 KB (Default)"})
        reloaded = SettingsService()
        self.assertEqual(reloaded.get("theme"), "Dark")
        self.assertEqual(reloaded.get("temp_threshold_c"), 65)
        self.assertEqual(reloaded.get("cluster_size"), "4 KB (Recommended)")
        self.assertEqual(len(received), 1)
        self.assertEqual(resolve_theme_mode(reloaded.get("theme")), "dark")

    def test_settings_page_theme_switch_and_reset(self):
        page = SettingsPage()
        theme_cmb = page._setting_widgets["theme"]["widget"]
        idx_dark = theme_cmb.findText("Dark")
        self.assertGreaterEqual(idx_dark, 0)
        theme_cmb.setCurrentIndex(idx_dark)

        with patch("ui.main_window.CustomMessageBox.exec_", return_value=1):
            page._save_settings()
            self.assertEqual(SettingsService().get("theme"), "Dark")

            page._reset_settings()
            self.assertEqual(SettingsService().get("theme"), "Light (Default)")

    def test_disk_card_honest_telemetry_and_detach_signal(self):
        disk = DiskInfo(
            device="VHDX1",
            name="Workspace Disk",
            size_bytes=16 * 1024**3,
            partitions=[{
                "device": "V:",
                "label": "Data",
                "file_system": "EXT4",
                "total": 16 * 1024**3,
                "used": 1 * 1024**3,
                "type": "Primary",
            }],
            health_status="Unavailable",
            temperature_c=None,
            is_virtual=True,
        )
        card = DiskManDiskCard(disk, disk_index=1)
        self.assertTrue(hasattr(card, "detach_btn"))
        detached = []
        card.detachRequested.connect(detached.append)
        card.detach_btn.click()
        self.assertEqual(detached, ["VHDX1"])

        card.apply_theme("dark")
        card.apply_theme("light")

    def test_dialogs_show_unavailable_not_hardcoded_numbers(self):
        disk = DiskInfo(
            device="/dev/nonexistent_probe_xyz",
            name="Restricted Probe",
            size_bytes=0,
            partitions=[],
            health_status="Unavailable",
            temperature_c=None,
            serial_number="Unavailable",
            interface_type="Unavailable",
        )
        props = PropertiesDialog(
            "Details - Probe",
            [("Device", "/dev/nonexistent_probe_xyz")],
            target_info={"device": "/dev/nonexistent_probe_xyz", "file_system": "Unavailable", "total": 0, "used": 0, "free": 0},
            disk_info=disk,
        )
        text_blobs = [lbl.text() for lbl in props.findChildren(QLabel)]
        self.assertFalse(any("304.53" in txt for txt in text_blobs))
        self.assertFalse(any("299.40" in txt for txt in text_blobs))

        unavailable_report = {
            "available": False,
            "elevation_required": False,
            "reason": "No device telemetry in deterministic UI fixture.",
            "temperature_c": None,
            "attributes": [],
            "health_status": "Unavailable",
        }
        # UI presentation tests should not depend on whether the ephemeral CI
        # runner happens to expose a physical disk temperature sensor.
        with patch.object(DiskManager, "get_smart_report", return_value=unavailable_report):
            perf = PerformanceService(DiskManager())
            health_dlg = DiskHealthDialog(
                disks=[disk], initial_disk_device=disk.device, performance_service=perf
            )
            self.assertEqual(health_dlg.status_val_lbl.text(), "Unavailable")
            self.assertEqual(health_dlg.temp_val_lbl.text(), "Unavailable")
            self.assertNotIn("41°C", health_dlg.temp_val_lbl.text())

        surf = SurfaceTestDialog(target_name="UnknownTarget", total_bytes=0, disk_id="NonexistentDisk")
        surf._stop_worker()
        self.assertEqual(surf._stat_vals["Total sectors:"].text(), "Unavailable")
        self.assertNotEqual(surf._stat_vals["Total sectors:"].text(), "63,864,217")

    def test_performance_page_and_bootable_media_no_mock_strings(self):
        unavailable_report = {
            "available": False,
            "elevation_required": False,
            "reason": "No device telemetry in deterministic UI fixture.",
            "temperature_c": None,
            "attributes": [],
            "health_status": "Unavailable",
        }
        with patch.object(DiskManager, "get_smart_report", return_value=unavailable_report):
            perf_page = PerformancePage()
            try:
                self.assertEqual(perf_page._stat_labels["Temperature"].text(), "Unavailable")
                self.assertTrue(hasattr(perf_page, "retry_elev_btn"))
            finally:
                perf_page._timer.stop()

        boot_page = BootableMediaPage()
        self.assertNotIn("SanDisk Ultra 32GB", boot_page.target_input.text())
        boot_page._select_type("USB Boot Drive")
        self.assertNotIn("SanDisk Ultra 32GB", boot_page.target_input.text())

        conv_page = DiskConverterPage()
        self.assertIsNotNone(conv_page.convert_now_btn)


if __name__ == "__main__":
    unittest.main()
