from __future__ import annotations

from pathlib import Path

from clipclean.rules.store import RuleStore


def test_store_seeds_builtin_params_and_meta(data_env):
    store = RuleStore()
    params = {item["pattern"]: item for item in store.list_params()}
    assert "utm_*" in params
    assert params["utm_*"]["source"] == "builtin"
    assert params["utm_*"]["enabled"] is True
    assert store.get_revision() == 0
    stats = store.stats()
    assert stats["user_rules"] == 0
    assert stats["builtin_rules"] > 0


def test_store_upsert_get_list_delete(data_env):
    store = RuleStore()
    rule = {
        "id": "raw-rule",
        "name": "Raw",
        "enabled": True,
        "priority": 100,
        "match": {"hosts": ["raw.example", "*.raw2.example"]},
        "action": {"type": "query", "mode": "drop", "params": ["spm"]},
        "examples": [{"input": "https://raw.example/a?spm=1", "expected": "https://raw.example/a"}],
        "notes": "n",
    }
    stored = store.upsert_rule(rule, source="ai", actor="tester")
    assert stored["id"] == "raw-rule"
    assert store.get_revision() == 1
    assert store.get_rule("raw-rule")["source"] == "ai"
    assert [item["id"] for item in store.list_rules()] == ["raw-rule"]
    with store.connect() as conn:
        hosts = {
            (row["host"], row["kind"])
            for row in conn.execute("SELECT host, kind FROM rule_hosts WHERE rule_id='raw-rule'")
        }
    assert hosts == {("raw.example", "exact"), ("raw2.example", "suffix")}
    deleted = store.delete_rule("raw-rule", source="ai", actor="tester")
    assert deleted["id"] == "raw-rule"
    assert store.get_rule("raw-rule") is None
    history = store.history("raw-rule")
    assert [entry["action"] for entry in history] == ["delete", "upsert"]


def test_store_export_and_backup(data_env):
    store = RuleStore()
    rule = {
        "id": "exp-rule",
        "name": "Exp",
        "enabled": True,
        "priority": 100,
        "match": {"hosts": ["exp.example"]},
        "action": {"type": "query", "mode": "drop", "params": ["spm"]},
        "examples": [],
        "notes": "",
    }
    store.upsert_rule(rule, source="user")
    lines = store.export_lines()
    assert any("exp-rule" in line for line in lines)
    backup = store.backup(label="test")
    backup_path = Path(backup)
    assert backup_path.exists()
    assert backup_path.parent == data_env / "backups"
    assert backup_path.stat().st_size > 0


def test_store_params_toggle_builtin(data_env):
    store = RuleStore()
    mode, before = store.remove_param("spm", source="ai")
    assert mode == "disabled_builtin"
    assert before["enabled"] == 1
    assert "spm" not in store.enabled_params()
    store.set_param("spm", enabled=True, source="user")
    assert "spm" in store.enabled_params()
    record = store.set_param("user_pat", enabled=True, note="x", source="ai")
    assert record["source"] == "ai"
    mode2, _ = store.remove_param("user_pat", source="ai")
    assert mode2 == "removed"
    assert store.remove_param("does_not_exist") is None
