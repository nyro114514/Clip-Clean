from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from . import paths

CACHE_DIRS = ("tmp", "cache", "logs", "backups")


def _now_iso(ts: float | None = None) -> str:
    dt = datetime.fromtimestamp(ts if ts is not None else time.time(), tz=timezone.utc)
    return dt.isoformat(timespec="seconds")


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".maint-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def status_path(data_root: Path | None = None) -> Path:
    return (Path(data_root) if data_root else paths.data_dir()) / "maintenance.json"


def read_status(data_root: Path | None = None) -> dict[str, Any]:
    return _read_json(status_path(data_root))


def _iter_files(directory: Path, root: Path) -> list[Path]:
    result: list[Path] = []
    if not directory.exists():
        return result
    for dirpath, _dirnames, filenames in os.walk(directory, followlinks=False):
        base = Path(dirpath)
        if not paths.is_within(base, root):
            continue
        for name in filenames:
            item = base / name
            if item.is_symlink() or not item.is_file():
                continue
            if not paths.is_within(item, directory) or not paths.is_within(item, root):
                continue
            result.append(item)
    return result


def _usage_bytes(root: Path) -> int:
    total = 0
    for name in CACHE_DIRS:
        for item in _iter_files(root / name, root):
            try:
                total += item.stat().st_size
            except OSError:
                pass
    return total


def cache_usage_bytes(data_root: Path | str | None = None) -> int:
    root = Path(data_root).resolve() if data_root else paths.data_dir()
    return _usage_bytes(root)


def _add_candidate(
    candidates: list[dict[str, Any]],
    item: Path,
    root: Path,
    allowed_root: Path,
    reason: str,
) -> None:
    if item.is_symlink() or not item.is_file():
        return
    if not paths.is_within(item, allowed_root) or not paths.is_within(item, root):
        return
    try:
        size = item.stat().st_size
    except OSError:
        size = 0
    candidates.append(
        {
            "path": str(item.relative_to(root)),
            "abs_path": str(item),
            "size": size,
            "reason": reason,
        }
    )


def run_cleanup(
    config: dict[str, Any] | None = None,
    dry_run: bool = False,
    vacuum: bool = False,
    now: float | None = None,
    data_root: Path | str | None = None,
) -> dict[str, Any]:
    root = Path(data_root).resolve() if data_root else paths.data_dir()
    root.mkdir(parents=True, exist_ok=True)
    for name in CACHE_DIRS:
        (root / name).mkdir(parents=True, exist_ok=True)
    cfg = (config or {}).get("cleanup", {}) if config else {}
    if not cfg:
        from .config import load_config

        cfg = load_config().get("cleanup", {})

    now_ts = now if now is not None else time.time()
    tmp_age = float(cfg.get("tmp_max_age_hours", 24)) * 3600
    cache_days = float(cfg.get("cache_max_days", 7))
    cache_limit = float(cfg.get("cache_max_mb", 50)) * 1024 * 1024
    log_days = float(cfg.get("log_max_days", 14))
    log_max_files = int(cfg.get("log_max_files", 5))
    backup_count = int(cfg.get("backup_max_count", 20))
    backup_days = float(cfg.get("backup_max_days", 30))

    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()

    def schedule(item: Path, allowed: Path, reason: str) -> None:
        key = str(item)
        if key in seen:
            return
        seen.add(key)
        _add_candidate(candidates, item, root, allowed, reason)

    def mtime(item: Path) -> float:
        try:
            return item.stat().st_mtime
        except OSError:
            return 0.0

    tmp_dir = root / "tmp"
    for item in _iter_files(tmp_dir, root):
        if now_ts - mtime(item) > tmp_age:
            schedule(item, tmp_dir, "tmp_expired")

    cache_dir = root / "cache"
    cache_files = _iter_files(cache_dir, root)
    for item in cache_files:
        if now_ts - mtime(item) > cache_days * 86400:
            schedule(item, cache_dir, "cache_expired")
    remaining_cache = [item for item in cache_files if str(item) not in seen]
    remaining_cache.sort(key=mtime)
    total_cache = sum(item.stat().st_size for item in remaining_cache if item.exists())
    for item in remaining_cache:
        if total_cache <= cache_limit:
            break
        size = item.stat().st_size
        schedule(item, cache_dir, "cache_size")
        total_cache -= size

    logs_dir = root / "logs"
    log_files = _iter_files(logs_dir, root)
    for item in log_files:
        if now_ts - mtime(item) > log_days * 86400:
            schedule(item, logs_dir, "log_expired")
    remaining_logs = [item for item in log_files if str(item) not in seen]
    remaining_logs.sort(key=mtime, reverse=True)
    for item in remaining_logs[max(0, log_max_files):]:
        schedule(item, logs_dir, "log_count")

    backups_dir = root / "backups"
    backup_files = _iter_files(backups_dir, root)
    backup_files.sort(key=mtime, reverse=True)
    for index, item in enumerate(backup_files):
        if index >= max(1, backup_count):
            schedule(item, backups_dir, "backup_count")
        elif index > 0 and now_ts - mtime(item) > backup_days * 86400:
            schedule(item, backups_dir, "backup_expired")

    removed: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    freed = 0
    for candidate in candidates:
        item = Path(candidate["abs_path"])
        if dry_run:
            removed.append(
                {
                    "path": candidate["path"],
                    "size": candidate["size"],
                    "reason": candidate["reason"],
                }
            )
            freed += candidate["size"]
            continue
        try:
            item.unlink()
            removed.append(
                {
                    "path": candidate["path"],
                    "size": candidate["size"],
                    "reason": candidate["reason"],
                }
            )
            freed += candidate["size"]
        except OSError as exc:
            errors.append({"path": candidate["path"], "error": str(exc)})

    dirs_removed = 0
    if not dry_run:
        for base_name in ("tmp", "cache"):
            base = root / base_name
            for dirpath, _dirnames, _filenames in os.walk(base, topdown=False, followlinks=False):
                current = Path(dirpath)
                if current == base or not paths.is_within(current, base):
                    continue
                try:
                    if not any(current.iterdir()):
                        current.rmdir()
                        dirs_removed += 1
                except OSError:
                    pass

    vacuum_done = False
    if vacuum and not dry_run:
        db_file = root / "rules.db"
        if db_file.exists():
            try:
                conn = sqlite3.connect(str(db_file), timeout=10.0)
                try:
                    conn.execute("PRAGMA busy_timeout=5000")
                    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                finally:
                    conn.close()
                vacuum_done = True
            except sqlite3.Error as exc:
                errors.append({"path": "rules.db", "error": str(exc)})

    report: dict[str, Any] = {
        "ok": not errors,
        "dry_run": dry_run,
        "timestamp": _now_iso(now_ts),
        "data_dir": str(root),
        "removed_count": len(removed),
        "freed_bytes": freed,
        "removed": removed,
        "errors": errors,
        "vacuum": vacuum_done,
        "remaining_usage_bytes": _usage_bytes(root),
    }

    if not dry_run:
        status = read_status(root)
        status.update(
            {
                "last_cleanup": report["timestamp"],
                "last_freed_bytes": freed,
                "last_removed_count": len(removed),
                "last_errors": errors,
                "last_vacuum": vacuum_done,
            }
        )
        try:
            _write_json_atomic(status_path(root), status)
        except OSError as exc:
            errors.append({"path": "maintenance.json", "error": str(exc)})
    return report


class CleanupScheduler:
    def __init__(
        self,
        config_loader: Callable[[], dict[str, Any]],
        data_root: Path | str | None = None,
        initial_delay: float = 5.0,
        poll_seconds: float = 60.0,
    ):
        self.config_loader = config_loader
        self.data_root = Path(data_root) if data_root else None
        self.initial_delay = initial_delay
        self.poll_seconds = poll_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._run_lock = threading.Lock()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, name="ClipCleanCleanup", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)

    def _due(self, cfg: dict[str, Any], now: float) -> bool:
        cleanup_cfg = cfg.get("cleanup", {})
        if not cleanup_cfg.get("auto_cleanup", True):
            return False
        status = read_status(self.data_root)
        last = status.get("last_cleanup")
        interval = float(cleanup_cfg.get("interval_hours", 24)) * 3600
        if not last:
            return True
        try:
            last_dt = datetime.fromisoformat(last)
            if last_dt.tzinfo is None:
                last_dt = last_dt.replace(tzinfo=timezone.utc)
            return now - last_dt.timestamp() >= interval
        except (ValueError, TypeError):
            return True

    def run_if_due(self) -> dict[str, Any] | None:
        with self._run_lock:
            cfg = self.config_loader()
            now = time.time()
            if not self._due(cfg, now):
                return None
            return run_cleanup(config=cfg, dry_run=False, data_root=self.data_root, now=now)

    def _loop(self) -> None:
        if self._stop.wait(self.initial_delay):
            return
        while not self._stop.is_set():
            try:
                self.run_if_due()
            except Exception:
                pass
            if self._stop.wait(self.poll_seconds):
                break
