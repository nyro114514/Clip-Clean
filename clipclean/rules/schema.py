from __future__ import annotations

import re
from typing import Any

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
HOST_RE = re.compile(r"^(?:\*\.)?[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)*$")
PARAM_RE = re.compile(r"^(?:\*|[A-Za-z0-9_.-]+\*?)$")
PLACEHOLDER_RE = re.compile(r"\{([^{}]*)\}")

TOP_LEVEL_KEYS = {"id", "name", "enabled", "priority", "match", "action", "examples", "notes"}
MATCH_KEYS = {"hosts", "path_regex", "scheme"}
EXAMPLE_KEYS = {"input", "expected", "description"}
REWRITE_KEYS = {"type", "template", "require", "drop_fragment"}
QUERY_KEYS = {"type", "mode", "params", "fragment"}


def _err(errors: list[str], message: str) -> None:
    errors.append(message)


def normalize_host(value: str) -> str | None:
    if not isinstance(value, str):
        return None
    host = value.strip().lower().rstrip(".")
    if not host or not HOST_RE.match(host):
        return None
    if host.startswith("*.") and "." not in host[2:]:
        return None
    return host


def normalize_param(value: str) -> str | None:
    if not isinstance(value, str):
        return None
    pattern = value.strip()
    if not pattern or not PARAM_RE.match(pattern):
        return None
    return pattern


def validate_param_pattern(pattern: str) -> list[str]:
    errors: list[str] = []
    if not isinstance(pattern, str) or not pattern:
        return ["参数模式必须是非空字符串"]
    if pattern != pattern.strip():
        errors.append("参数模式不能包含首尾空白")
    if not PARAM_RE.match(pattern):
        errors.append(
            "参数模式不合法：只允许精确键名、prefix_* 通配或 *，仅允许字母/数字/._-"
        )
    return errors


def _validate_template(template: str, errors: list[str]) -> None:
    if not isinstance(template, str) or not template:
        _err(errors, "action.template 必须是非空字符串")
        return
    if not (template.startswith("http://") or template.startswith("https://")):
        _err(errors, "action.template 必须以 http:// 或 https:// 开头")
    rest = template
    for match in PLACEHOLDER_RE.finditer(template):
        token = match.group(1)
        rest = rest.replace(match.group(0), "", 1)
        if token in ("host", "path"):
            continue
        if token.startswith("query.") and len(token) > len("query."):
            key = token[len("query."):]
            if not key or "{" in key or "}" in key:
                _err(errors, f"action.template 占位符不合法: {{{token}}}")
            continue
        _err(
            errors,
            f"action.template 不支持的占位符 {{{token}}}，允许 {{host}}、{{path}}、{{query.<key>}}",
        )
    if "{" in rest or "}" in rest:
        _err(errors, "action.template 含未闭合或多余的花括号")


def validate_rule(rule: Any) -> list[str]:
    errors: list[str] = []
    if not isinstance(rule, dict):
        return ["规则必须是 JSON 对象"]
    unknown = set(rule) - TOP_LEVEL_KEYS
    if unknown:
        _err(errors, f"未知顶层字段: {', '.join(sorted(unknown))}")

    rule_id = rule.get("id")
    if not isinstance(rule_id, str) or not ID_RE.match(rule_id):
        _err(errors, "id 必须是 1-64 位字母/数字/._-，且以字母或数字开头")
    if "name" in rule and (not isinstance(rule["name"], str) or not rule["name"].strip()):
        _err(errors, "name 必须是非空字符串")
    if "enabled" in rule and not isinstance(rule["enabled"], bool):
        _err(errors, "enabled 必须是布尔值")
    if "priority" in rule:
        if isinstance(rule["priority"], bool) or not isinstance(rule["priority"], int):
            _err(errors, "priority 必须是整数")
        elif not -100000 <= rule["priority"] <= 100000:
            _err(errors, "priority 超出范围 [-100000, 100000]")
    if "notes" in rule and not isinstance(rule["notes"], str):
        _err(errors, "notes 必须是字符串")

    match = rule.get("match")
    if not isinstance(match, dict):
        _err(errors, "match 必须是对象")
    else:
        unknown = set(match) - MATCH_KEYS
        if unknown:
            _err(errors, f"match 含未知字段: {', '.join(sorted(unknown))}")
        hosts = match.get("hosts")
        if not isinstance(hosts, list) or not hosts:
            _err(errors, "match.hosts 必须是非空字符串数组")
        else:
            for host in hosts:
                if normalize_host(host) is None:
                    _err(errors, f"match.hosts 含非法主机模式: {host!r}")
        if "path_regex" in match:
            pattern = match["path_regex"]
            if not isinstance(pattern, str) or not pattern:
                _err(errors, "match.path_regex 必须是非空字符串")
            else:
                try:
                    re.compile(pattern)
                except re.error as exc:
                    _err(errors, f"match.path_regex 无法编译: {exc}")
        if "scheme" in match and match["scheme"] not in ("http", "https"):
            _err(errors, "match.scheme 只能是 http 或 https")

    action = rule.get("action")
    if not isinstance(action, dict):
        _err(errors, "action 必须是对象")
    else:
        action_type = action.get("type")
        if action_type == "rewrite":
            unknown = set(action) - REWRITE_KEYS
            if unknown:
                _err(errors, f"rewrite 动作含未知字段: {', '.join(sorted(unknown))}")
            _validate_template(action.get("template"), errors)
            if "require" in action:
                require = action["require"]
                if not isinstance(require, list) or any(
                    not isinstance(item, str) or not item for item in require
                ):
                    _err(errors, "action.require 必须是非空字符串数组")
                elif any(re.search(r"[&=#?]", item) for item in require):
                    _err(errors, "action.require 的键名不能包含 &=#?")
            if "drop_fragment" in action and not isinstance(action["drop_fragment"], bool):
                _err(errors, "action.drop_fragment 必须是布尔值")
        elif action_type == "query":
            unknown = set(action) - QUERY_KEYS
            if unknown:
                _err(errors, f"query 动作含未知字段: {', '.join(sorted(unknown))}")
            mode = action.get("mode")
            if mode not in ("keep", "drop"):
                _err(errors, "action.mode 必须是 keep 或 drop")
            params = action.get("params")
            if not isinstance(params, list):
                _err(errors, "action.params 必须是字符串数组")
            else:
                if mode == "drop" and not params:
                    _err(errors, "drop 模式的 action.params 不能为空")
                for param in params:
                    normalized = normalize_param(param)
                    if normalized is None:
                        _err(errors, f"action.params 含非法模式: {param!r}")
            if "fragment" in action and action["fragment"] not in ("keep", "drop"):
                _err(errors, "action.fragment 只能是 keep 或 drop")
        else:
            _err(errors, "action.type 必须是 rewrite 或 query")

    examples = rule.get("examples")
    if not isinstance(examples, list) or not examples:
        _err(errors, "examples 必须至少包含 1 条 {input, expected}")
    else:
        for index, example in enumerate(examples):
            prefix = f"examples[{index}]"
            if not isinstance(example, dict):
                _err(errors, f"{prefix} 必须是对象")
                continue
            unknown = set(example) - EXAMPLE_KEYS
            if unknown:
                _err(errors, f"{prefix} 含未知字段: {', '.join(sorted(unknown))}")
            for field in ("input", "expected"):
                if not isinstance(example.get(field), str):
                    _err(errors, f"{prefix}.{field} 必须是字符串")
            if isinstance(example.get("input"), str) and "http" not in example["input"]:
                _err(errors, f"{prefix}.input 必须包含 http(s) 链接")
            if "description" in example and not isinstance(example["description"], str):
                _err(errors, f"{prefix}.description 必须是字符串")

    return errors


def normalize_rule(rule: dict[str, Any]) -> dict[str, Any]:
    match = rule["match"]
    hosts: list[str] = []
    for host in match["hosts"]:
        normalized = normalize_host(host)
        if normalized and normalized not in hosts:
            hosts.append(normalized)
    norm_match: dict[str, Any] = {"hosts": hosts}
    if match.get("path_regex"):
        norm_match["path_regex"] = match["path_regex"]
    if match.get("scheme"):
        norm_match["scheme"] = match["scheme"]

    action = rule["action"]
    if action["type"] == "rewrite":
        norm_action: dict[str, Any] = {
            "type": "rewrite",
            "template": action["template"],
        }
        if action.get("require"):
            seen: list[str] = []
            for item in action["require"]:
                if item not in seen:
                    seen.append(item)
            norm_action["require"] = seen
        if action.get("drop_fragment"):
            norm_action["drop_fragment"] = True
    else:
        norm_action = {
            "type": "query",
            "mode": action["mode"],
            "params": [normalize_param(p) for p in action.get("params", [])],
        }
        if action.get("fragment"):
            norm_action["fragment"] = action["fragment"]

    examples: list[dict[str, Any]] = []
    for example in rule["examples"]:
        item = {"input": example["input"], "expected": example["expected"]}
        if example.get("description"):
            item["description"] = example["description"]
        examples.append(item)

    return {
        "id": rule["id"],
        "name": rule.get("name") or rule["id"],
        "enabled": bool(rule.get("enabled", True)),
        "priority": int(rule.get("priority", 100)),
        "match": norm_match,
        "action": norm_action,
        "examples": examples,
        "notes": rule.get("notes", ""),
    }


def rule_json_schema() -> dict[str, Any]:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "clipclean://schema/rule.json",
        "title": "ClipClean Rule",
        "description": (
            "ClipClean 链接清理规则。AI 通过 upsert 写入前会用 examples 实际试跑，全部通过才保存。"
            "优先级排序：priority 降序 -> 主机更具体（精确 > 更长后缀）-> updated_at 更新者。"
            "匹配到 rewrite 直接输出模板结果；匹配到 query 执行 keep/drop 策略；"
            "未命中站点规则或命中 drop 模式时再应用全局 tracking_params 清理跟踪参数。"
            f"最终匹配主机规则后若 query 仍含提取码等参数会按规则保留。"
            "内置规则只读，可用相同 id upsert 覆盖，或用 disable 创建覆盖。"
        ),
        "type": "object",
        "additionalProperties": False,
        "required": ["id", "match", "action", "examples"],
        "properties": {
            "id": {
                "type": "string",
                "pattern": "^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$",
                "description": "规则唯一 ID，例如 xiaoheihe-share 或 pan-baidu",
            },
            "name": {"type": "string", "description": "人类可读名称，默认等于 id"},
            "enabled": {"type": "boolean", "default": True},
            "priority": {
                "type": "integer",
                "default": 100,
                "description": "越大越优先；内置精确规则约 200，网盘规则 150，自定义默认 100",
            },
            "match": {
                "type": "object",
                "additionalProperties": False,
                "required": ["hosts"],
                "properties": {
                    "hosts": {
                        "type": "array",
                        "minItems": 1,
                        "items": {"type": "string"},
                        "description": (
                            "主机模式：精确如 api.xiaoheihe.cn；通配 *.example.com 匹配 "
                            "example.com 及其所有子域。归一化为小写，不含端口/路径/scheme。"
                        ),
                    },
                    "path_regex": {
                        "type": "string",
                        "description": "可选，对 URL path（含开头的 /）做正则匹配",
                    },
                    "scheme": {
                        "type": "string",
                        "enum": ["http", "https"],
                        "description": "可选，仅匹配指定协议",
                    },
                },
            },
            "action": {
                "description": (
                    "rewrite: {type:'rewrite', template:'https://.../{query.link_id}', "
                    "require:['link_id'], drop_fragment?:bool}；template 支持 {host}、{path}、"
                    "{query.<key>}，query 值会被 URL 编码，缺少 require 中任一键时不改写。"
                    "query: {type:'query', mode:'keep'|'drop', params:['pwd','utm_*'], "
                    "fragment?:'keep'|'drop'}；keep 仅保留 params 命中的 query 参数，drop 仅删除 "
                    "params 命中的参数；params 支持精确键与 prefix_* 通配（drop 支持 *）。"
                ),
                "oneOf": [
                    {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["type", "template"],
                        "properties": {
                            "type": {"const": "rewrite"},
                            "template": {"type": "string"},
                            "require": {"type": "array", "items": {"type": "string"}},
                            "drop_fragment": {"type": "boolean"},
                        },
                    },
                    {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["type", "mode", "params"],
                        "properties": {
                            "type": {"const": "query"},
                            "mode": {"enum": ["keep", "drop"]},
                            "params": {"type": "array", "items": {"type": "string"}},
                            "fragment": {"enum": ["keep", "drop"]},
                        },
                    },
                ],
            },
            "examples": {
                "type": "array",
                "minItems": 1,
                "description": (
                    "必填测试用例：input 可为 URL 或整段文本，expected 为 clean_text(input) 的完整期望输出。"
                    "upsert 前自动试跑，必须全部通过。"
                ),
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["input", "expected"],
                    "properties": {
                        "input": {"type": "string"},
                        "expected": {"type": "string"},
                        "description": {"type": "string"},
                    },
                },
            },
            "notes": {"type": "string", "description": "规则来源/维护说明"},
        },
    }


def schema_document() -> dict[str, Any]:
    return {
        "rule_schema": rule_json_schema(),
        "cli": {
            "binary": "clipclean-cli.exe（开发期: python -m clipclean.cli）",
            "commands": [
                "schema", "guide", "paths", "stats",
                "find --host <host>",
                "list [--host] [--type rewrite|query] [--enabled true|false] [--source builtin|user|ai] [--query] [--limit] [--offset]",
                "get <id>",
                "upsert --file <rule.json>|--stdin [--dry-run]",
                "validate --file <rule.json>",
                "delete <id> [--dry-run]",
                "enable <id>", "disable <id>",
                "test --url <url>", "test-text --text <text>",
                "params list", "params add <pattern> [--note]", "params remove <pattern>",
                "import --file <rules.jsonl> [--merge|--replace] [--dry-run]",
                "export [--file <out.jsonl>]",
                "backup",
                "history [id] [--limit N]",
                "rollback <revision_id> [--dry-run]",
                "cleanup [--dry-run] [--vacuum]",
                "mcp",
            ],
            "notes": "所有命令输出 JSON；成功 ok=true，失败 ok=false 且退出码 1。",
        },
        "tracking_params": {
            "description": "全局 query 参数删除模式，仅作用于未命中站点规则或命中 query(drop) 的链接。",
            "patterns": "精确键名、prefix_* 或 *",
        },
    }
