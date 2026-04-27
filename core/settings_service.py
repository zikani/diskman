"""Application settings persistence service."""

import json
import os
from typing import Any, Dict


class SettingsService:
    """Persist and validate UI settings."""

    DEFAULTS: Dict[str, Any] = {
        "auto_refresh_disk_info": True,
        "show_system_partitions": True,
        "show_unallocated_space": True,
        "theme": "Light (Default)",
        "language": "English",
        "performance_poll_interval_ms": 2000,
        "notifications_enabled": True,
        "low_space_threshold_gb": 10,
        "temp_threshold_c": 55,
        "require_destructive_confirmation": True,
        "default_wipe_method": "Zero fill (1 pass)",
        "verify_after_wipe": True,
    }

    def __init__(self, file_path: str = None):
        if file_path:
            self.file_path = file_path
        else:
            appdata = os.getenv("APPDATA") or os.path.expanduser("~")
            self.file_path = os.path.join(appdata, "DiskMan", "settings.json")
        os.makedirs(os.path.dirname(self.file_path), exist_ok=True)
        self._settings = self.load()

    def load(self) -> Dict[str, Any]:
        if not os.path.exists(self.file_path):
            self._settings = dict(self.DEFAULTS)
            return dict(self._settings)
        try:
            with open(self.file_path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            self._settings = self._validated(raw)
            return dict(self._settings)
        except Exception:
            self._settings = dict(self.DEFAULTS)
            return dict(self._settings)

    def save(self, settings: Dict[str, Any]) -> Dict[str, Any]:
        self._settings = self._validated(settings)
        with open(self.file_path, "w", encoding="utf-8") as f:
            json.dump(self._settings, f, indent=2)
        return dict(self._settings)

    def reset(self) -> Dict[str, Any]:
        return self.save(dict(self.DEFAULTS))

    def get(self, key: str, default=None):
        return self._settings.get(key, default)

    def set(self, key: str, value: Any) -> None:
        updated = dict(self._settings)
        updated[key] = value
        self.save(updated)

    def all(self) -> Dict[str, Any]:
        return dict(self._settings)

    def _validated(self, incoming: Dict[str, Any]) -> Dict[str, Any]:
        validated = dict(self.DEFAULTS)
        if not isinstance(incoming, dict):
            return validated
        validated.update(incoming)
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
