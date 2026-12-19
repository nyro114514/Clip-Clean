from __future__ import annotations

import json
import os
import time
from pathlib import Path

from clipclean import paths
from clipclean.config import DEFAULT_CONFIG
from clipclean.maintenance import cache_usage_bytes, read_status, run_cleanup


def test_data_dir_defaults_to_program_folder(tmp_path, monkeypatch):
    app = tmp_path / "AppFolder"
    app.mkdir()
    monkeypatch.delenv("CLIPCLEAN_DATA_DIR", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(paths, "app_dir", lambda: app)
    paths._resolve_data_dir.cache_clear()
    try:
        assert paths.data_dir() == (app / "data").resolve()
        dirs = paths.ensure_dirs()
        assert dirs["root"] == (app / "data").resolve()
        assert paths.db_path() == (app / "data" / "rules.db").resolve()
        assert paths.config_path().parent == paths.data_dir()
        assert paths.token_path().parent == paths.data_dir()
        assert paths.guide_path().parent == paths.data_dir()
        assert dirs["backups"].parent == paths.data_dir()
        assert dirs["logs"].parent == paths.data_dir()
        assert dirs["cache"].parent == paths.data_dir()
        assert dirs["tmp"].parent == paths.data_dir()
    finally:
        paths._resolve_data_dir.cache_clear()


def test_data_dir_unwritable_falls_back_to_single_local_dir(tmp_path, monkeypatch):
    blocker = tmp_path / "not_a_directory"
    blocker.write_text("file", encoding="utf-8")
    local = tmp_path / "local"
    monkeypatch.delenv("CLIPCLEAN_DATA_DIR", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setattr(paths, "app_dir", lambda: blocker)
    paths._resolve_data_dir.cache_clear()
    try:
        resolved = paths.data_dir()
        assert resolved == (local / "ClipClean" / "data").resolve()
        assert resolved.is_dir()
    finally:
        paths._resolve_data_dir.cache_clear()


def test_data_dir_env_override(tmp_path, monkeypatch):
    custom = tmp_path / "custom-data"
    monkeypatch.setenv("CLIPCLEAN_DATA_DIR", str(custom))
    paths._resolve_data_dir.cache_clear()
    try:
        assert paths.data_dir() == custom.resolve()
    finally:
        paths._resolve_data_dir.cache_clear()


def _make_file(path: Path, size: int, mtime: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    os.utime(path, (mtime, mtime))


def test_cleanup_retention_and_dry_run(tmp_path):
    root = tmp_path / "data"
    for name in ("tmp", "cache", "logs", "backups"):
        (root / name).mkdir(parents=True, exist_ok=True)
    now = time.time()
    old = now - 40 * 86400
    expired = now - 10 * 86400

    core_config = root / "config.json"
    core_config.write_text("{}", encoding="utf-8")
    os.utime(core_config, (old, old))
    core_db = root / "rules.db"
    core_db.write_bytes(b"db")
    os.utime(core_db, (old, old))
    core_token = root / "api_token.txt"
    core_token.write_text("tok", encoding="utf-8")
    os.utime(core_token, (old, old))

    _make_file(root / "tmp" / "old.tmp", 10, old)
    _make_file(root / "tmp" / "new.tmp", 10, now - 60)

    _make_file(root / "cache" / "expired.bin", 50, expired)
    _make_file(root / "cache" / "a_oldest.bin", 100, now - 300)
    _make_file(root / "cache" / "b.bin", 100, now - 200)
    _make_file(root / "cache" / "c_newest.bin", 100, now - 100)

    for index in range(1, 6):
        _make_file(root / "logs" / f"log-{index}.txt", 10, now - (6 - index) * 60)
    _make_file(root / "logs" / "log-expired.txt", 10, expired)

    _make_file(root / "backups" / "b5-oldest.db", 10, now - 500)
    _make_file(root / "backups" / "b4.db", 10, now - 400)
    _make_file(root / "backups" / "b3.db", 10, now - 300)
    _make_file(root / "backups" / "b2-expired.db", 10, old)
    _make_file(root / "backups" / "b1-newest.db", 10, now - 100)

    cfg = {
        "cleanup": {
            "auto_cleanup": True,
            "interval_hours": 24,
            "tmp_max_age_hours": 24,
            "cache_max_days": 7,
            "cache_max_mb": 250 / (1024 * 1024),
            "log_max_days": 14,
            "log_max_files": 3,
            "log_max_mb": 5,
            "backup_max_count": 3,
            "backup_max_days": 30,
        }
    }

    dry = run_cleanup(config=cfg, dry_run=True, now=now, data_root=root)
    assert dry["ok"] and dry["dry_run"]
    assert dry["removed_count"] > 0
    assert dry["freed_bytes"] > 0
    assert not (root / "maintenance.json").exists()
    assert (root / "tmp" / "old.tmp").exists()
    assert (root / "cache" / "expired.bin").exists()

    report = run_cleanup(config=cfg, dry_run=False, now=now, data_root=root)
    assert report["ok"], report["errors"]
    assert not (root / "tmp" / "old.tmp").exists()
    assert (root / "tmp" / "new.tmp").exists()

    assert not (root / "cache" / "expired.bin").exists()
    assert not (root / "cache" / "a_oldest.bin").exists()
    assert (root / "cache" / "b.bin").exists()
    assert (root / "cache" / "c_newest.bin").exists()
    assert cache_usage_bytes(root) >= 200

    assert not (root / "logs" / "log-expired.txt").exists()
    assert sorted(p.name for p in (root / "logs").iterdir()) == [
        "log-3.txt",
        "log-4.txt",
        "log-5.txt",
    ]

    assert (root / "backups" / "b1-newest.db").exists()
    assert not (root / "backups" / "b2-expired.db").exists()
    assert (root / "backups" / "b3.db").exists()
    assert (root / "backups" / "b4.db").exists()
    assert not (root / "backups" / "b5-oldest.db").exists()

    assert core_config.exists()
    assert core_db.exists()
    assert core_token.exists()

    status = read_status(root)
    assert status["last_cleanup"]
    assert status["last_freed_bytes"] == report["freed_bytes"]
    assert status["last_removed_count"] == report["removed_count"]


def test_cleanup_keeps_newest_backup_even_if_old(tmp_path):
    root = tmp_path / "data"
    (root / "backups").mkdir(parents=True)
    old = time.time() - 100 * 86400
    _make_file(root / "backups" / "only.db", 10, old)
    cfg = {"cleanup": dict(DEFAULT_CONFIG["cleanup"], backup_max_days=1, backup_max_count=1)}
    report = run_cleanup(config=cfg, data_root=root)
    assert report["ok"]
    assert (root / "backups" / "only.db").exists()
