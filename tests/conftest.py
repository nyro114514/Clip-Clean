from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from clipclean import paths  # noqa: E402
from clipclean.rules.service import RuleService  # noqa: E402
from clipclean.rules.store import RuleStore  # noqa: E402


@pytest.fixture
def data_env(tmp_path, monkeypatch):
    data = tmp_path / "data"
    monkeypatch.setenv("CLIPCLEAN_DATA_DIR", str(data))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    paths._resolve_data_dir.cache_clear()
    paths.ensure_dirs()
    yield data
    paths._resolve_data_dir.cache_clear()


@pytest.fixture
def service(data_env):
    svc = RuleService(RuleStore())
    svc.sync_guide_copy()
    return svc
