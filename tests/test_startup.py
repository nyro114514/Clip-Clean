from __future__ import annotations

from clipclean import startup


def test_startup_registry_set_and_remove(monkeypatch):
    calls: dict = {}

    class FakeKey:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(
        startup.winreg, "OpenKey", lambda root, path, reserved, access: FakeKey()
    )
    monkeypatch.setattr(
        startup.winreg,
        "SetValueEx",
        lambda key, name, reserved, kind, value: calls.setdefault("set", (name, kind, value)),
    )
    monkeypatch.setattr(
        startup.winreg,
        "DeleteValue",
        lambda key, name: calls.setdefault("deleted", name),
    )
    monkeypatch.setattr(
        startup.winreg, "QueryValueEx", lambda key, name: ("value", 1)
    )

    assert startup.is_enabled() is True
    assert startup.set_enabled(True) is True
    assert calls["set"][0] == "ClipClean"
    assert calls["set"][1] == startup.winreg.REG_SZ
    command = calls["set"][2]
    assert "main.py" in command or "ClipClean.exe" in command

    assert startup.set_enabled(False) is True
    assert calls["deleted"] == "ClipClean"


def test_startup_handles_missing_registry_key(monkeypatch):
    def raise_oserror(*args, **kwargs):
        raise FileNotFoundError()

    monkeypatch.setattr(startup.winreg, "OpenKey", raise_oserror)
    monkeypatch.setattr(startup.winreg, "QueryValueEx", raise_oserror)
    assert startup.is_enabled() is False
    assert startup.set_enabled(True) is False
    assert startup.set_enabled(False) is False
