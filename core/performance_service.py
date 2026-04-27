"""Performance monitoring service for disk performance and SMART data."""

import logging
import json
import os
from typing import Dict, List, Optional
from datetime import datetime

logger = logging.getLogger(__name__)


class PerformanceService:
    """Service for monitoring disk performance and SMART data."""
    
    def __init__(self, disk_manager):
        """Initialize performance service with a disk manager instance."""
        self.disk_manager = disk_manager
        self._performance_history: List[Dict] = []
        self._max_history_size = 100
        appdata = os.getenv("APPDATA") or os.path.expanduser("~")
        self._history_path = os.path.join(appdata, "DiskMan", "performance_history.json")
        os.makedirs(os.path.dirname(self._history_path), exist_ok=True)
        self._load_history()
    
    def get_disk_performance(self, device_id: str) -> Dict:
        """Get performance metrics for a specific disk."""
        return self.disk_manager.get_disk_performance(device_id)
    
    def get_smart_data(self, device_id: str) -> List[Dict]:
        """Get SMART data for a specific disk."""
        return self.disk_manager.get_smart_data(device_id)
    
    def get_temperature(self, device_id: str) -> Optional[int]:
        """Extract temperature from SMART data."""
        smart_attrs = self.get_smart_data(device_id)
        for attr in smart_attrs:
            if attr.get('id') == 194:  # Temperature Celsius
                raw = str(attr.get('raw', '')).strip()
                if raw:
                    return int(raw)
        return None
    
    def record_performance_snapshot(self, device_id: str) -> Dict:
        """Record a performance snapshot for historical tracking."""
        perf = self.get_disk_performance(device_id)
        smart_attrs = self.get_smart_data(device_id)
        
        snapshot = {
            'timestamp': datetime.now().isoformat(),
            'device_id': device_id,
            'performance': perf,
            'smart_attributes': smart_attrs
        }
        
        self._performance_history.append(snapshot)
        if len(self._performance_history) > self._max_history_size:
            self._performance_history.pop(0)
        self._save_history()
        
        return snapshot
    
    def get_performance_history(self, device_id: str = None) -> List[Dict]:
        """Get performance history, optionally filtered by device."""
        if device_id:
            return [s for s in self._performance_history if s['device_id'] == device_id]
        return self._performance_history
    
    def run_benchmark(self, device_id: str) -> Dict:
        """Run a benchmark on the specified disk."""
        # Take a performance snapshot as a simple benchmark
        snapshot = self.record_performance_snapshot(device_id)
        
        # Calculate benchmark metrics
        perf = snapshot['performance']
        benchmark_result = {
            'timestamp': snapshot['timestamp'],
            'device_id': device_id,
            'sequential_read_mb_s': perf['read_bytes_sec'] / (1024 * 1024),
            'sequential_write_mb_s': perf['write_bytes_sec'] / (1024 * 1024),
            'random_read_iops': perf['reads_sec'],
            'random_write_iops': perf['writes_sec'],
            'avg_latency_ms': perf['avg_disk_sec_transfer'],
            'avg_queue_length': perf['avg_disk_queue_length']
        }
        
        logger.info(f"Benchmark completed for {device_id}: {benchmark_result}")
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
                self._performance_history = payload[-self._max_history_size:]
            else:
                self._performance_history = []
        except Exception:
            self._performance_history = []

    def _save_history(self):
        try:
            with open(self._history_path, "w", encoding="utf-8") as f:
                json.dump(self._performance_history[-self._max_history_size:], f, indent=2)
        except Exception as e:
            logger.debug("Failed to persist performance history: %s", e)
