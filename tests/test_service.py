from __future__ import annotations

import copy
import json

from clipclean.rules.builtin import BUILTIN_RULES
from clipclean.rules.service import RuleService


def sample_rule(rule_id: str = "site-example", host: str = "example.org") -> dict:
    return {
        "id": rule_id,
        "name": "示例站点清理",
        "enabled": True,
        "priority": 120,
        "match": {"hosts": [host]},
        "action": {"type": "query", "mode": "drop", "params": ["spm", "from"]},
        "examples": [
            {
                "input": f"https://{host}/a?x=1&spm=abc&from=share",
                "expected": f"https://{host}/a?x=1",
            }
        ],
        "notes": "",
    }


def test_upsert_dry_run_does_not_write(service):
    before = service.store.get_revision()
    result = service.upsert_rules([sample_rule()], dry_run=True, source="ai")
    assert result["ok"] and result["dry_run"]
    assert service.store.get_rule("site-example") is None
    assert service.store.get_revision() == before


def test_upsert_writes_and_increments_revision(service):
    before = service.store.get_revision()
    result = service.upsert_rules([sample_rule()], source="ai", actor="tester")
    assert result["ok"]
    assert result["revision"] == before + 1
    stored = service.get_rule("site-example")
    assert stored["source"] == "ai"
    assert stored["name"] == "示例站点清理"
    test = service.test_url("https://example.org/a?x=1&spm=abc&from=share")
    assert test["output"] == "https://example.org/a?x=1"


def test_example_failure_rejects_without_write(service):
    rule = sample_rule()
    rule["examples"][0]["expected"] = "https://example.org/wrong"
    before = service.store.get_revision()
    result = service.upsert_rules([rule])
    assert not result["ok"]
    assert result["error"] == "example_failed"
    assert result["details"][0]["rule_id"] == "site-example"
    assert service.store.get_rule("site-example") is None
    assert service.store.get_revision() == before


def test_schema_validation_rejects_unknown_fields(service):
    rule = sample_rule()
    rule["typo_field"] = 1
    result = service.upsert_rules([rule])
    assert not result["ok"]
    assert result["error"] == "validation_error"


def test_batch_is_atomic(service):
    good = sample_rule("site-good", "good.example")
    bad = sample_rule("site-bad", "bad.example")
    bad["examples"][0]["expected"] = "https://bad.example/nope"
    before = service.store.get_revision()
    result = service.upsert_rules([good, bad])
    assert not result["ok"]
    assert service.store.get_rule("site-good") is None
    assert service.store.get_rule("site-bad") is None
    assert service.store.get_revision() == before


def test_override_builtin_and_revert(service):
    base = service.get_rule("xiaoheihe-share")
    assert base["source"] == "builtin"
    override = copy.deepcopy(
        {key: base[key] for key in ("id", "name", "enabled", "priority", "match", "action", "examples", "notes")}
    )
    override["name"] = "自定义小黑盒"
    result = service.upsert_rules([override], source="user")
    assert result["ok"]
    assert service.get_rule("xiaoheihe-share")["builtin_overridden"] is True
    assert service.get_rule("xiaoheihe-share")["name"] == "自定义小黑盒"
    deleted = service.delete_rule("xiaoheihe-share")
    assert deleted["ok"]
    restored = service.get_rule("xiaoheihe-share")
    assert restored["source"] == "builtin"
    assert restored["name"] == base["name"]


def test_disable_builtin_creates_override(service):
    result = service.set_enabled("cloud-baidu", False, source="ai")
    assert result["ok"] and result["enabled"] is False
    assert service.get_rule("cloud-baidu")["source"] == "ai"
    url = "https://pan.baidu.com/s/1abc?pwd=ab12&spm=x"
    output = service.test_url(url)["output"]
    assert "pwd=ab12" in output
    assert "spm" not in output
    service.set_enabled("cloud-baidu", True, source="ai")
    assert service.get_rule("cloud-baidu")["enabled"] is True


def test_delete_builtin_readonly(service):
    result = service.delete_rule("xiaoheihe-share")
    assert not result["ok"]
    assert result["error"] == "builtin_readonly"


def test_history_and_rollback(service):
    rule = sample_rule()
    service.upsert_rules([rule], source="ai")
    first_rev = service.history("site-example")["history"][0]["revision_id"]
    rule2 = copy.deepcopy(rule)
    rule2["name"] = "改名后的规则"
    service.upsert_rules([rule2], source="ai")
    assert service.get_rule("site-example")["name"] == "改名后的规则"
    second_rev = service.history("site-example")["history"][0]["revision_id"]
    rolled = service.rollback(second_rev)
    assert rolled["ok"]
    assert service.get_rule("site-example")["name"] == "示例站点清理"
    rolled_delete = service.rollback(first_rev)
    assert rolled_delete["ok"]
    assert service.get_rule("site-example") is None


def test_params_add_remove(service):
    added = service.add_param("custom_track_*", note="测试")
    assert added["ok"]
    assert "custom_track_*" in service.store.enabled_params()
    test = service.test_url("https://example.com/a?custom_track_x=1&id=2")
    assert test["output"] == "https://example.com/a?id=2"
    removed = service.remove_param("custom_track_*")
    assert removed["ok"] and removed["mode"] == "removed"
    missing = service.remove_param("utm_source")
    assert not missing["ok"] and missing["error"] == "not_found"
    utm_removed = service.remove_param("utm_*")
    assert utm_removed["ok"] and utm_removed["mode"] == "disabled_builtin"
    assert "utm_*" not in service.store.enabled_params()
    service.add_param("utm_*")
    assert "utm_*" in service.store.enabled_params()


def test_import_merge_and_replace(service, data_env):
    rule = sample_rule("imported-rule", "imported.example")
    lines = [
        json.dumps({"type": "rule", "rule": rule}, ensure_ascii=False),
        json.dumps({"type": "tracking_param", "pattern": "imp_*", "enabled": True, "note": "imported"}),
    ]
    items = [json.loads(line) for line in lines]
    result = service.import_items(items, mode="merge", source="ai")
    assert result["ok"]
    assert service.get_rule("imported-rule") is not None
    assert "imp_*" in service.store.enabled_params()

    dry = service.import_items(
        [{"type": "rule", "rule": sample_rule("replace-rule", "replace.example")}],
        mode="replace",
        dry_run=True,
    )
    assert dry["ok"] and dry["dry_run"]
    assert service.get_rule("imported-rule") is not None

    replaced = service.import_items(
        [{"type": "rule", "rule": sample_rule("replace-rule", "replace.example")}],
        mode="replace",
        source="ai",
    )
    assert replaced["ok"]
    assert service.get_rule("imported-rule") is None
    assert service.get_rule("replace-rule") is not None
    assert service.get_rule("xiaoheihe-share")["source"] == "builtin"


def test_export_roundtrip(service):
    service.upsert_rules([sample_rule()], source="ai")
    exported = service.export_jsonl()
    assert "site-example" in exported
    lines = exported.splitlines()
    parsed = [json.loads(line) for line in lines]
    assert any(item.get("type") == "rule" for item in parsed)


def test_rule_service_validation_schema_stable():
    doc = RuleService.schema()
    assert "rule_schema" in doc
    schema = doc["rule_schema"]
    assert schema["required"] == ["id", "match", "action", "examples"]
    assert "rewrite" in json.dumps(schema["properties"]["action"], ensure_ascii=False)


def test_builtin_ids_unique():
    ids = [rule["id"] for rule in BUILTIN_RULES]
    assert len(ids) == len(set(ids))
