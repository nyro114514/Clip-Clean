from __future__ import annotations

import copy
import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

from . import paths

DEFAULT_CONFIG: dict[str, Any] = {
    "auto_enabled": True,
    "start_with_windows": True,
    "notify_on_rewrite": True,
    "http_api_enabled": True,
    "http_port": 17321,
    "cleanup": {
        "auto_cleanup": True,
        "interval_hours": 24,
        "tmp_max_age_hours": 24,
        "cache_max_days": 7,
        "cache_max_mb": 50,
        "log_max_days": 14,
        "log_max_files": 5,
        "log_max_mb": 5,
        "backup_max_count": 20,
        "backup_max_days": 30,
    },
}

_lock = threading.RLock()


def _merge_defaults(data: dict[str, Any], defaults: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(defaults)
    for key, value in data.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _merge_defaults(value, result[key])
        elif key in result:
            result[key] = value
    return result


def load_config(path: Path | None = None) -> dict[str, Any]:
    target = Path(path) if path else paths.config_path()
    with _lock:
        if not target.exists():
            cfg = copy.deepcopy(DEFAULT_CONFIG)
            save_config(cfg, target)
            return cfg
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raw = {}
        return _merge_defaults(raw if isinstance(raw, dict) else {}, DEFAULT_CONFIG)


def save_config(cfg: dict[str, Any], path: Path | None = None) -> None:
    target = Path(path) if path else paths.config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(cfg, ensure_ascii=False, indent=2)
    with _lock:
        fd, tmp_name = tempfile.mkstemp(prefix=".config-", suffix=".tmp", dir=str(target.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
            os.replace(tmp_name, target)
        finally:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)


def update_config(patch: dict[str, Any], path: Path | None = None) -> dict[str, Any]:
    with _lock:
        cfg = load_config(path)
        cfg = _merge_defaults(patch, cfg)
        save_config(cfg, path)
        return cfg
