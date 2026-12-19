from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from .. import paths
from . import builtin
from .matcher import Ruleset, clean_text, clean_url_with_trace, compile_ruleset
from .schema import (
    normalize_rule,
    schema_document,
    validate_param_pattern,
    validate_rule,
)
from .store import RuleStore


class RuleService:
    def __init__(self, store: RuleStore | None = None):
        self.store = store or RuleStore()

    def _builtin_map(self) -> dict[str, dict[str, Any]]:
        result: dict[str, dict[str, Any]] = {}
        for raw in builtin.builtin_rules():
            rule = normalize_rule(raw)
            rule["source"] = "builtin"
            rule["created_at"] = ""
            rule["updated_at"] = ""
            rule["builtin_overridden"] = False
            result[rule["id"]] = rule
        return result

    def effective_rules(self) -> list[dict[str, Any]]:
        merged = self._builtin_map()
        for user_rule in self.store.list_rules():
            rule = copy.deepcopy(user_rule)
            if rule["id"] in merged:
                rule["builtin_overridden"] = True
            else:
                rule["builtin_overridden"] = False
            merged[rule["id"]] = rule
        return [merged[key] for key in sorted(merged)]

    def get_rule(self, rule_id: str) -> dict[str, Any] | None:
        user_rule = self.store.get_rule(rule_id)
        builtin_map = self._builtin_map()
        if user_rule:
            rule = copy.deepcopy(user_rule)
            rule["builtin_overridden"] = rule_id in builtin_map
            return rule
        return builtin_map.get(rule_id)

    @staticmethod
    def _host_matches(rule: dict[str, Any], host: str) -> bool:
        host = host.lower().rstrip(".")
        for pattern in rule.get("match", {}).get("hosts", []):
            pattern = pattern.lower().rstrip(".")
            if pattern.startswith("*."):
                suffix = pattern[2:]
                if host == suffix or host.endswith("." + suffix):
                    return True
            elif host == pattern:
                return True
        return False

    def list_rules(
        self,
        host: str | None = None,
        action_type: str | None = None,
        enabled: bool | None = None,
        source: str | None = None,
        query: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        rules = self.effective_rules()
        if host:
            rules = [rule for rule in rules if self._host_matches(rule, host)]
        if action_type:
            rules = [rule for rule in rules if rule.get("action", {}).get("type") == action_type]
        if enabled is not None:
            rules = [rule for rule in rules if bool(rule.get("enabled", True)) is enabled]
        if source:
            rules = [rule for rule in rules if rule.get("source") == source]
        if query:
            needle = query.lower()
            rules = [
                rule
                for rule in rules
                if needle in rule["id"].lower()
                or needle in (rule.get("name") or "").lower()
                or needle in (rule.get("notes") or "").lower()
            ]
        if offset:
            rules = rules[offset:]
        if limit is not None:
            rules = rules[:limit]
        return rules

    def build_ruleset(
        self,
        override_rules: list[dict[str, Any]] | None = None,
        force_enable_ids: set[str] | None = None,
    ) -> Ruleset:
        rules = self.effective_rules()
        if override_rules:
            base = {rule["id"]: rule for rule in rules}
            for candidate in override_rules:
                item = copy.deepcopy(candidate)
                if force_enable_ids and item["id"] in force_enable_ids:
                    item["enabled"] = True
                item.setdefault("source", "validation")
                base[item["id"]] = item
            rules = list(base.values())
        params = self.store.enabled_params()
        return compile_ruleset(rules, params, revision=self.store.get_revision())

    @staticmethod
    def _validate_schema_batch(rules: list[Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        normalized: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for index, raw in enumerate(rules):
            problems = validate_rule(raw)
            if problems:
                errors.append({"index": index, "id": raw.get("id") if isinstance(raw, dict) else None, "errors": problems})
                continue
            rule = normalize_rule(raw)
            if rule["id"] in seen_ids:
                errors.append({"index": index, "id": rule["id"], "errors": ["批次内 id 重复"]})
                continue
            seen_ids.add(rule["id"])
            normalized.append(rule)
        return normalized, errors

    def _validate_examples_batch(
        self, candidates: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        forced = {rule["id"] for rule in candidates}
        ruleset = self.build_ruleset(override_rules=candidates, force_enable_ids=forced)
        failures: list[dict[str, Any]] = []
        for rule in candidates:
            for index, example in enumerate(rule.get("examples", [])):
                actual, _changes = clean_text(example["input"], ruleset)
                if actual != example["expected"]:
                    failures.append(
                        {
                            "rule_id": rule["id"],
                            "example_index": index,
                            "input": example["input"],
                            "expected": example["expected"],
                            "actual": actual,
                            "description": example.get("description", ""),
                        }
                    )
        return failures

    def validate_rules(self, rules: list[Any]) -> dict[str, Any]:
        normalized, errors = self._validate_schema_batch(rules)
        if errors:
            return {"ok": False, "error": "validation_error", "details": errors}
        failures = self._validate_examples_batch(normalized)
        if failures:
            return {"ok": False, "error": "example_failed", "details": failures}
        return {"ok": True, "valid_count": len(normalized), "rules": normalized}

    def upsert_rules(
        self,
        rules: list[Any],
        dry_run: bool = False,
        source: str = "user",
        actor: str | None = None,
    ) -> dict[str, Any]:
        validation = self.validate_rules(rules)
        if not validation["ok"]:
            return validation
        normalized = validation["rules"]
        ids = [rule["id"] for rule in normalized]
        if dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "would_upsert": ids,
                "revision": self.store.get_revision(),
            }
        stored = self.store.upsert_rules(normalized, source=source, actor=actor)
        return {
            "ok": True,
            "dry_run": False,
            "upserted": [
                {
                    "id": rule["id"],
                    "name": rule["name"],
                    "source": rule["source"],
                    "revision": self.store.get_revision(),
                }
                for rule in stored
            ],
            "revision": self.store.get_revision(),
        }

    def set_enabled(
        self,
        rule_id: str,
        enabled: bool,
        dry_run: bool = False,
        source: str = "user",
        actor: str | None = None,
    ) -> dict[str, Any]:
        user_rule = self.store.get_rule(rule_id)
        if user_rule:
            rule = {
                key: user_rule[key]
                for key in ("id", "name", "enabled", "priority", "match", "action", "examples", "notes")
            }
        else:
            builtin_map = self._builtin_map()
            if rule_id not in builtin_map:
                return {"ok": False, "error": "not_found", "message": f"规则不存在: {rule_id}"}
            rule = {
                key: builtin_map[rule_id][key]
                for key in ("id", "name", "enabled", "priority", "match", "action", "examples", "notes")
            }
        rule["enabled"] = bool(enabled)
        validation = self.validate_rules([rule])
        if not validation["ok"]:
            return validation
        if dry_run:
            return {"ok": True, "dry_run": True, "id": rule_id, "enabled": bool(enabled)}
        stored = self.store.upsert_rule(validation["rules"][0], source=source, actor=actor)
        return {
            "ok": True,
            "dry_run": False,
            "id": rule_id,
            "enabled": stored["enabled"],
            "source": stored["source"],
            "revision": self.store.get_revision(),
        }

    def delete_rule(
        self,
        rule_id: str,
        dry_run: bool = False,
        source: str = "user",
        actor: str | None = None,
    ) -> dict[str, Any]:
        user_rule = self.store.get_rule(rule_id)
        if not user_rule:
            if rule_id in self._builtin_map():
                return {
                    "ok": False,
                    "error": "builtin_readonly",
                    "message": "内置规则不可直接删除；可用 disable <id> 禁用，或同 id upsert 覆盖后再删除覆盖",
                }
            return {"ok": False, "error": "not_found", "message": f"规则不存在: {rule_id}"}
        if dry_run:
            return {"ok": True, "dry_run": True, "would_delete": rule_id}
        before = self.store.delete_rule(rule_id, source=source, actor=actor)
        return {
            "ok": True,
            "dry_run": False,
            "deleted": rule_id,
            "previous": before,
            "revision": self.store.get_revision(),
        }

    def test_url(self, url: str) -> dict[str, Any]:
        ruleset = self.build_ruleset()
        output, trace = clean_url_with_trace(url, ruleset)
        return {
            "ok": True,
            "input": url,
            "output": output,
            "changed": trace["changed"],
            "host": trace.get("host"),
            "rule_id": trace.get("rule_id"),
            "rule_name": trace.get("rule_name"),
            "action": trace.get("action"),
            "reason": trace.get("reason"),
            "removed_params": trace.get("removed_params", []),
            "trace": trace,
            "revision": ruleset.revision,
        }

    def test_text(self, text: str) -> dict[str, Any]:
        ruleset = self.build_ruleset()
        output, changes = clean_text(text, ruleset)
        return {
            "ok": True,
            "input": text,
            "output": output,
            "changed": bool(changes),
            "changes": changes,
            "revision": ruleset.revision,
        }

    def params_list(self) -> list[dict[str, Any]]:
        return self.store.list_params()

    def add_param(
        self,
        pattern: str,
        note: str = "",
        source: str = "user",
        actor: str | None = None,
    ) -> dict[str, Any]:
        problems = validate_param_pattern(pattern)
        if problems:
            return {"ok": False, "error": "validation_error", "details": problems}
        result = self.store.set_param(pattern, True, note, source=source, actor=actor)
        return {"ok": True, "param": result, "revision": self.store.get_revision()}

    def remove_param(
        self, pattern: str, source: str = "user", actor: str | None = None
    ) -> dict[str, Any]:
        problems = validate_param_pattern(pattern)
        if problems:
            return {"ok": False, "error": "validation_error", "details": problems}
        result = self.store.remove_param(pattern, source=source, actor=actor)
        if result is None:
            return {"ok": False, "error": "not_found", "message": f"参数不存在: {pattern}"}
        mode, before = result
        return {
            "ok": True,
            "pattern": pattern,
            "mode": mode,
            "previous": before,
            "revision": self.store.get_revision(),
        }

    @staticmethod
    def parse_import_lines(lines: list[str]) -> tuple[list[Any], list[Any], list[str]]:
        rules: list[Any] = []
        params: list[dict[str, Any]] = []
        errors: list[str] = []
        for line_no, line in enumerate(lines, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                item = json.loads(stripped)
            except json.JSONDecodeError as exc:
                errors.append(f"第 {line_no} 行 JSON 解析失败: {exc}")
                continue
            if isinstance(item, dict) and item.get("type") == "rule" and isinstance(item.get("rule"), dict):
                rules.append(item["rule"])
            elif isinstance(item, dict) and item.get("type") == "tracking_param":
                pattern = item.get("pattern")
                params.append(
                    {
                        "pattern": pattern,
                        "enabled": bool(item.get("enabled", True)),
                        "note": item.get("note", ""),
                    }
                )
            elif isinstance(item, dict) and "pattern" in item and "id" not in item and "match" not in item:
                params.append(
                    {
                        "pattern": item.get("pattern"),
                        "enabled": bool(item.get("enabled", True)),
                        "note": item.get("note", ""),
                    }
                )
            elif isinstance(item, dict) and "id" in item and "match" in item and "action" in item:
                rules.append(item)
            else:
                errors.append(f"第 {line_no} 行不是合法规则或跟踪参数")
        return rules, params, errors

    def import_items(
        self,
        raw_items: list[Any],
        mode: str = "merge",
        dry_run: bool = False,
        source: str = "user",
        actor: str | None = None,
    ) -> dict[str, Any]:
        if mode not in ("merge", "replace"):
            return {"ok": False, "error": "validation_error", "details": ["mode 只能是 merge 或 replace"]}
        rules_raw: list[Any] = []
        params_raw: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        for index, item in enumerate(raw_items):
            if isinstance(item, dict) and item.get("type") == "rule" and isinstance(item.get("rule"), dict):
                rules_raw.append(item["rule"])
            elif isinstance(item, dict) and item.get("type") == "tracking_param":
                params_raw.append(item)
            elif isinstance(item, dict) and "pattern" in item and "id" not in item and "match" not in item:
                params_raw.append(item)
            elif isinstance(item, dict) and "id" in item and "match" in item and "action" in item:
                rules_raw.append(item)
            else:
                errors.append({"index": index, "error": "不是合法规则或跟踪参数"})
        validation = self.validate_rules(rules_raw)
        if not validation["ok"]:
            return validation
        normalized = validation["rules"]
        for index, param in enumerate(params_raw):
            pattern = param.get("pattern")
            problems = validate_param_pattern(pattern) if isinstance(pattern, str) else ["缺少 pattern"]
            if problems:
                errors.append({"index": index, "pattern": pattern, "errors": problems})
        if errors:
            return {"ok": False, "error": "validation_error", "details": errors}
        if dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "mode": mode,
                "would_import_rules": [rule["id"] for rule in normalized],
                "would_import_params": [param["pattern"] for param in params_raw],
                "revision": self.store.get_revision(),
            }
        backup_path = self.store.backup(label=f"pre-import-{mode}")
        if mode == "replace":
            for rule in normalized:
                rule["source"] = source
            self.store.replace_all(normalized, params_raw, source=source, actor=actor, merge=False)
        else:
            if normalized:
                self.store.upsert_rules(normalized, source=source, actor=actor, action_name="import")
            for param in params_raw:
                self.store.set_param(
                    param["pattern"],
                    enabled=bool(param.get("enabled", True)),
                    note=param.get("note", ""),
                    source=source,
                    actor=actor,
                )
        return {
            "ok": True,
            "dry_run": False,
            "mode": mode,
            "imported_rules": [rule["id"] for rule in normalized],
            "imported_params": [param["pattern"] for param in params_raw],
            "backup": backup_path,
            "revision": self.store.get_revision(),
        }

    def history(self, rule_id: str | None = None, limit: int = 50) -> dict[str, Any]:
        return {"ok": True, "history": self.store.history(rule_id=rule_id, limit=limit)}

    def rollback(
        self,
        revision_id: int,
        dry_run: bool = False,
        source: str = "user",
        actor: str | None = None,
    ) -> dict[str, Any]:
        entry = self.store.get_revision_entry(revision_id)
        if not entry:
            return {"ok": False, "error": "not_found", "message": f"revision 不存在: {revision_id}"}
        if dry_run:
            return {"ok": True, "dry_run": True, "would_restore": entry["before"], "entry": entry}
        backup_path = self.store.backup(label="pre-rollback")
        result = self.store.rollback(revision_id, source=source, actor=actor)
        return {
            "ok": True,
            "dry_run": False,
            "rollback": result,
            "reverted_entry": entry,
            "backup": backup_path,
            "revision": self.store.get_revision(),
        }

    def export_jsonl(self) -> str:
        lines = self.store.export_lines()
        return "\n".join(lines) + ("\n" if lines else "")

    def stats(self) -> dict[str, Any]:
        stats = self.store.stats()
        rules = self.effective_rules()
        stats.update(
            {
                "hosts": sum(len(rule.get("match", {}).get("hosts", [])) for rule in rules),
                "effective_rules": len(rules),
                "enabled_rules": sum(1 for rule in rules if rule.get("enabled", True)),
                "user_defined_rules": sum(1 for rule in rules if rule.get("source") != "builtin"),
                "builtin_overridden": sum(1 for rule in rules if rule.get("builtin_overridden")),
                "data_dir": str(paths.data_dir()),
            }
        )
        return stats

    @staticmethod
    def schema() -> dict[str, Any]:
        return schema_document()

    @staticmethod
    def guide() -> str:
        guide_file = Path(__file__).resolve().parent / "ai_guide.md"
        try:
            return guide_file.read_text(encoding="utf-8")
        except OSError:
            return "AI_GUIDE.md 缺失"

    def sync_guide_copy(self) -> None:
        target = paths.guide_path()
        try:
            content = self.guide()
            if not target.exists() or target.read_text(encoding="utf-8") != content:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
        except OSError:
            pass
