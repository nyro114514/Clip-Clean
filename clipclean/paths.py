from __future__ import annotations

import functools
import os
import sys
from pathlib import Path

APP_NAME = "ClipClean"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_dir() -> Path:
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _writable(directory: Path) -> bool:
    try:
        directory.mkdir(parents=True, exist_ok=True)
        probe = directory / ".write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


@functools.lru_cache(maxsize=8)
def _resolve_data_dir(env_value: str | None, base: str) -> str:
    if env_value:
        path = Path(env_value).expanduser().resolve()
        path.mkdir(parents=True, exist_ok=True)
        return str(path)
    candidate = Path(base) / "data"
    if _writable(candidate):
        return str(candidate.resolve())
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    fallback = Path(local) / APP_NAME / "data"
    fallback.mkdir(parents=True, exist_ok=True)
    return str(fallback.resolve())


def data_dir() -> Path:
    return Path(_resolve_data_dir(os.environ.get("CLIPCLEAN_DATA_DIR"), str(app_dir())))


def subdir(name: str) -> Path:
    path = data_dir() / name
    path.mkdir(parents=True, exist_ok=True)
    return path


def ensure_dirs() -> dict[str, Path]:
    root = data_dir()
    root.mkdir(parents=True, exist_ok=True)
    return {
        "root": root,
        "backups": subdir("backups"),
        "logs": subdir("logs"),
        "cache": subdir("cache"),
        "tmp": subdir("tmp"),
    }


def config_path() -> Path:
    return data_dir() / "config.json"


def db_path() -> Path:
    return data_dir() / "rules.db"


def token_path() -> Path:
    return data_dir() / "api_token.txt"


def guide_path() -> Path:
    return data_dir() / "AI_GUIDE.md"


def maintenance_path() -> Path:
    return data_dir() / "maintenance.json"


def is_within(path: Path, root: Path) -> bool:
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
        return True
    except ValueError:
        return False
