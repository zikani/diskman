"""Performance monitoring service for real disk I/O benchmarking and S.M.A.R.T. telemetry."""

import logging
import json
import os
from typing import Dict, List, Optional
from datetime import datetime

from .disk_engine import DiskEngine
from .disk_store import DiskStateStore

logger = logging.getLogger(__name__)


class PerformanceService:
    """Service for monitoring disk performance, running real I/O benchmarks, and probing SMART data."""

    def __init__(self, disk_manager):
        """Initialize performance service with a disk manager instance."""
        self.disk_manager = disk_manager
        self._performance_history: List[Dict] = []
        self._max_history_size = 100
        base = os.getenv("DISKMAN_DATA_DIR") or os.getenv("APPDATA") or os.path.expanduser("~")
        sub = "performance_history.json" if os.getenv("DISKMAN_DATA_DIR") else os.path.join("DiskMan", "performance_history.json")
        self._history_path = os.path.join(base, sub)
        os.makedirs(os.path.dirname(self._history_path), exist_ok=True)
        self._load_history()

    def get_disk_performance(self, device_id: str) -> Dict:
        """Get performance metrics for a specific disk."""
        return self.disk_manager.get_disk_performance(device_id)

    def get_smart_report(self, device_id: str) -> Dict:
        """Get structured SMART & thermal probe report."""
        if hasattr(self.disk_manager, "get_smart_report"):
            return self.disk_manager.get_smart_report(device_id)
        return {
            "available": False,
            "elevation_required": False,
            "reason": "S.M.A.R.T. report unavailable",
            "temperature_c": None,
            "attributes": self.get_smart_data(device_id),
            "health_status": "Unavailable",
        }

    def get_smart_data(self, device_id: str) -> List[Dict]:
        """Get SMART attributes list for a specific disk."""
        return self.disk_manager.get_smart_data(device_id)

    def get_temperature(self, device_id: str) -> Optional[int]:
        """Extract real hardware temperature without inventing fallback constants."""
        report = self.get_smart_report(device_id)
        if report.get("temperature_c") is not None:
            return int(report["temperature_c"])
        for attr in report.get("attributes", []):
            aid = str(attr.get("id", "")).upper()
            if aid in ("194", "C2", "01") and "TEMP" in str(attr.get("name", "")).upper():
                raw = "".join(ch for ch in str(attr.get("raw", "")).split()[0] if ch.isdigit() or ch == "-")
                if raw:
                    try:
                        return int(raw)
                    except ValueError:
                        pass
        return None

    def record_performance_snapshot(self, device_id: str) -> Dict:
        """Record a performance snapshot for historical tracking."""
        perf = self.get_disk_performance(device_id)
        smart_attrs = self.get_smart_data(device_id)

        snapshot = {
            "timestamp": datetime.now().isoformat(),
            "device_id": device_id,
            "performance": perf,
            "smart_attributes": smart_attrs,
        }

        self._performance_history.append(snapshot)
        if len(self._performance_history) > self._max_history_size:
            self._performance_history.pop(0)
        self._save_history()
        return snapshot

    def get_performance_history(self, device_id: str = None) -> List[Dict]:
        """Get performance history, optionally filtered by device."""
        if device_id:
            return [s for s in self._performance_history if s["device_id"] == device_id]
        return self._performance_history

    def run_benchmark(self, device_id: str) -> Dict:
        """Run a real sequential + random 4K I/O benchmark on target disk storage."""
        store = DiskStateStore.get_instance()
        if hasattr(self.disk_manager, "_resolve_benchmark_target"):
            target_path = self.disk_manager._resolve_benchmark_target(device_id)
        else:
            target_path = store.get_image_path_for_disk(device_id) or ("C:\\" if os.name == "nt" else "/")
        bench = DiskEngine.run_real_benchmark(target_path, sample_mb=4)
        snapshot = self.record_performance_snapshot(device_id)
        perf = snapshot["performance"]

        if bench.get("available"):
            benchmark_result = {
                "timestamp": snapshot["timestamp"],
                "device_id": device_id,
                "available": True,
                "sequential_read_mb_s": bench["seq_read_mb_s"],
                "sequential_write_mb_s": bench["seq_write_mb_s"],
                "random_4k_read_mb_s": bench["rand_4k_read_mb_s"],
                "random_4k_write_mb_s": bench["rand_4k_write_mb_s"],
                "random_read_iops": bench["iops_read"],
                "random_write_iops": bench["iops_write"],
                "avg_latency_ms": bench["avg_latency_ms"],
                "avg_queue_length": perf.get("avg_disk_queue_length", 0.0),
            }
        else:
            benchmark_result = {
                "timestamp": snapshot["timestamp"],
                "device_id": device_id,
                "available": False,
                "reason": bench.get("reason", "Benchmark target unavailable"),
                "sequential_read_mb_s": None,
                "sequential_write_mb_s": None,
                "random_4k_read_mb_s": None,
                "random_4k_write_mb_s": None,
                "random_read_iops": None,
                "random_write_iops": None,
                "avg_latency_ms": None,
                "avg_queue_length": None,
            }

        logger.info("Benchmark completed for %s: %s", device_id, benchmark_result)
        return benchmark_result

    def clear_history(self):
        """Clear performance history."""
        self._performance_history.clear()
        self._save_history()

    def _load_history(self):
        if not os.path.exists(self._history_path):
            self._performance_history = []
            return
        try:
            with open(self._history_path, "r", encoding="utf-8") as f:
                payload = json.load(f)
            if isinstance(payload, list):
                self._performance_history = payload[-self._max_history_size :]
            else:
                self._performance_history = []
        except Exception:
            self._performance_history = []

    def _save_history(self):
        try:
            with open(self._history_path, "w", encoding="utf-8") as f:
                json.dump(self._performance_history[-self._max_history_size :], f, indent=2)
        except Exception as e:
            logger.debug("Failed to persist performance history: %s", e)
