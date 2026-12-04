"""Application settings persistence service with complete defaults and change listeners."""

import json
import os
from typing import Any, Callable, Dict, List


def _default_backup_dir() -> str:
    base = os.getenv("DISKMAN_DATA_DIR") or os.getenv("APPDATA") or os.path.expanduser("~")
    if os.getenv("DISKMAN_DATA_DIR"):
        return os.path.join(base, "backups")
    return os.path.join(base, ".DiskMan", "backups")


class SettingsService:
    """Persist, validate, and broadcast UI/runtime settings."""

    _listeners: List[Callable[[Dict[str, Any]], None]] = []

    DEFAULTS: Dict[str, Any] = {
        "auto_refresh_disk_info": True,
        "show_system_partitions": True,
        "show_unallocated_space": True,
        "theme": "Light (Default)",
        "language": "English",
        "performance_poll_interval_ms": 2000,
        "notifications_enabled": True,
        "low_space_warning": True,
        "low_space_threshold_gb": 10,
        "temp_warnings": True,
        "temp_threshold_c": 55,
        "require_destructive_confirmation": True,
        "default_wipe_method": "Zero fill (1 pass)",
        "verify_after_wipe": True,
        "cluster_size": "4 KB (Recommended)",
        "filesystem_default": "EXT4",
        "fast_scan": True,
        "pre_operation_snapshots": True,
        "compress_backups": True,
        "backup_destination": "",
    }

    def __init__(self, file_path: str = None):
        if file_path:
            self.file_path = file_path
        else:
            base = os.getenv("DISKMAN_DATA_DIR")
            if base:
                self.file_path = os.path.join(base, "settings.json")
            else:
                appdata = os.getenv("APPDATA") or os.path.expanduser("~")
                self.file_path = os.path.join(appdata, "DiskMan", "settings.json")
        os.makedirs(os.path.dirname(self.file_path), exist_ok=True)
        self._settings = self.load()

    @classmethod
    def subscribe(cls, callback: Callable[[Dict[str, Any]], None]) -> None:
        if callback not in cls._listeners:
            cls._listeners.append(callback)

    @classmethod
    def unsubscribe(cls, callback: Callable[[Dict[str, Any]], None]) -> None:
        if callback in cls._listeners:
            cls._listeners.remove(callback)

    @classmethod
    def _notify_listeners(cls, settings: Dict[str, Any]) -> None:
        for cb in list(cls._listeners):
            try:
                cb(dict(settings))
            except Exception:
                pass

    def load(self) -> Dict[str, Any]:
        defaults = dict(self.DEFAULTS)
        if not defaults.get("backup_destination"):
            defaults["backup_destination"] = _default_backup_dir()
        if not os.path.exists(self.file_path):
            self._settings = defaults
            return dict(self._settings)
        try:
            with open(self.file_path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            self._settings = self._validated(raw)
            return dict(self._settings)
        except Exception:
            self._settings = defaults
            return dict(self._settings)

    def save(self, settings: Dict[str, Any]) -> Dict[str, Any]:
        self._settings = self._validated(settings)
        with open(self.file_path, "w", encoding="utf-8") as f:
            json.dump(self._settings, f, indent=2)
        self._notify_listeners(self._settings)
        return dict(self._settings)

    def reset(self) -> Dict[str, Any]:
        defaults = dict(self.DEFAULTS)
        defaults["backup_destination"] = _default_backup_dir()
        return self.save(defaults)

    def get(self, key: str, default=None):
        if key == "backup_destination" and not self._settings.get("backup_destination"):
            return _default_backup_dir()
        return self._settings.get(key, default)

    def set(self, key: str, value: Any) -> None:
        updated = dict(self._settings)
        updated[key] = value
        self.save(updated)

    def all(self) -> Dict[str, Any]:
        return dict(self._settings)

    def _validated(self, incoming: Dict[str, Any]) -> Dict[str, Any]:
        validated = dict(self.DEFAULTS)
        validated["backup_destination"] = _default_backup_dir()
        if not isinstance(incoming, dict):
            return validated
        for k, v in incoming.items():
            if v is not None:
                validated[k] = v
        if not validated.get("backup_destination"):
            validated["backup_destination"] = _default_backup_dir()
        if validated.get("cluster_size") == "4 KB (Default)":
            validated["cluster_size"] = "4 KB (Recommended)"
        try:
            validated["performance_poll_interval_ms"] = max(
                1000, min(10000, int(validated["performance_poll_interval_ms"]))
            )
        except Exception:
            validated["performance_poll_interval_ms"] = self.DEFAULTS["performance_poll_interval_ms"]
        try:
            validated["low_space_threshold_gb"] = max(
                1, min(500, int(validated["low_space_threshold_gb"]))
            )
        except Exception:
            validated["low_space_threshold_gb"] = self.DEFAULTS["low_space_threshold_gb"]
        try:
            validated["temp_threshold_c"] = max(40, min(90, int(validated["temp_threshold_c"])))
        except Exception:
            validated["temp_threshold_c"] = self.DEFAULTS["temp_threshold_c"]
        return validated
