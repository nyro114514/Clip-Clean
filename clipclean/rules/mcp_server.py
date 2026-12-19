from __future__ import annotations

import json
import sys
from typing import Any

from .. import __version__
from .service import RuleService

PROTOCOL_VERSION = "2024-11-05"


def _tools() -> list[dict[str, Any]]:
    return [
        {
            "name": "rule_schema",
            "description": "获取 ClipClean 规则的完整 JSON Schema、动作语义与 CLI 命令列表。添加/修改规则前先调用。",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        },
        {
            "name": "rule_guide",
            "description": "获取 AI 规则管理指南（添加/测试/导入导出/回滚流程与示例）。",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        },
        {
            "name": "rule_list",
            "description": "列出/筛选规则（包含内置与用户规则）。可按 host、动作类型、启用状态、来源、关键词过滤与分页。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "host": {"type": "string"},
                    "type": {"type": "string", "enum": ["rewrite", "query"]},
                    "enabled": {"type": "boolean"},
                    "source": {"type": "string"},
                    "query": {"type": "string"},
                    "limit": {"type": "integer"},
                    "offset": {"type": "integer"},
                },
                "additionalProperties": False,
            },
        },
        {
            "name": "rule_get",
            "description": "按 id 获取单条规则（用户规则优先，其次内置规则）。",
            "inputSchema": {
                "type": "object",
                "properties": {"id": {"type": "string"}},
                "required": ["id"],
                "additionalProperties": False,
            },
        },
        {
            "name": "rule_upsert",
            "description": (
                "新增或覆盖规则。必须提供 examples，服务端会用完整规则集试跑全部 examples，通过才写入。"
                "内置规则同 id 会被覆盖；写入后 App 约 1 秒内自动热重载。"
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "rule": {"type": "object", "description": "完整规则对象，字段见 rule_schema"},
                    "dry_run": {"type": "boolean", "default": False},
                    "actor": {"type": "string"},
                },
                "required": ["rule"],
                "additionalProperties": False,
            },
        },
        {
            "name": "rule_delete",
            "description": "删除用户规则或用户覆盖；内置规则不可直接删除（可 disable 或覆盖）。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "dry_run": {"type": "boolean", "default": False},
                },
                "required": ["id"],
                "additionalProperties": False,
            },
        },
        {
            "name": "rule_test",
            "description": "测试 URL 或整段文本：返回 host、命中规则、动作、reason、removed_params 与清理前后结果。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "url": {"type": "string"},
                    "text": {"type": "string"},
                },
                "additionalProperties": False,
            },
        },
        {
            "name": "tracking_params_manage",
            "description": "管理全局跟踪参数：action=list 列出；add 添加/启用模式（精确、prefix_*、*）；remove 删除用户参数或禁用内置参数。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["list", "add", "remove"]},
                    "pattern": {"type": "string"},
                    "note": {"type": "string"},
                },
                "required": ["action"],
                "additionalProperties": False,
            },
        },
        {
            "name": "rule_rollback",
            "description": "回滚某次 revision 的变更；可先 dry_run 预览。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "revision_id": {"type": "integer"},
                    "dry_run": {"type": "boolean", "default": False},
                },
                "required": ["revision_id"],
                "additionalProperties": False,
            },
        },
    ]


def _dispatch_tool(service: RuleService, name: str, args: dict[str, Any]) -> dict[str, Any]:
    actor = str(args.get("actor") or "mcp")
    if name == "rule_schema":
        return {"ok": True, **service.schema()}
    if name == "rule_guide":
        return {"ok": True, "guide": service.guide()}
    if name == "rule_list":
        rules = service.list_rules(
            host=args.get("host"),
            action_type=args.get("type"),
            enabled=args.get("enabled"),
            source=args.get("source"),
            query=args.get("query"),
            limit=args.get("limit"),
            offset=int(args.get("offset") or 0),
        )
        return {"ok": True, "count": len(rules), "rules": rules}
    if name == "rule_get":
        rule = service.get_rule(str(args.get("id", "")))
        if not rule:
            return {"ok": False, "error": "not_found", "message": f"规则不存在: {args.get('id')}"}
        return {"ok": True, "rule": rule}
    if name == "rule_upsert":
        rule = args.get("rule")
        if not isinstance(rule, dict):
            return {"ok": False, "error": "validation_error", "details": ["rule 必须是对象"]}
        return service.upsert_rules(
            [rule], dry_run=bool(args.get("dry_run", False)), source="ai", actor=actor
        )
    if name == "rule_delete":
        return service.delete_rule(
            str(args.get("id", "")),
            dry_run=bool(args.get("dry_run", False)),
            source="ai",
            actor=actor,
        )
    if name == "rule_test":
        if isinstance(args.get("url"), str):
            return service.test_url(args["url"])
        if isinstance(args.get("text"), str):
            return service.test_text(args["text"])
        return {"ok": False, "error": "validation_error", "details": ["需要 url 或 text"]}
    if name == "tracking_params_manage":
        action = args.get("action")
        if action == "list":
            return {"ok": True, "params": service.params_list()}
        pattern = args.get("pattern")
        if not isinstance(pattern, str):
            return {"ok": False, "error": "validation_error", "details": ["缺少 pattern"]}
        if action == "add":
            return service.add_param(
                pattern, note=str(args.get("note", "")), source="ai", actor=actor
            )
        if action == "remove":
            return service.remove_param(pattern, source="ai", actor=actor)
        return {"ok": False, "error": "validation_error", "details": ["action 只能是 list/add/remove"]}
    if name == "rule_rollback":
        try:
            revision_id = int(args.get("revision_id"))
        except (TypeError, ValueError):
            return {"ok": False, "error": "validation_error", "details": ["revision_id 必须是整数"]}
        return service.rollback(
            revision_id,
            dry_run=bool(args.get("dry_run", False)),
            source="ai",
            actor=actor,
        )
    return {"ok": False, "error": "unknown_tool", "message": f"未知工具: {name}"}


def handle_message(service: RuleService, message: dict[str, Any]) -> dict[str, Any] | None:
    method = message.get("method")
    msg_id = message.get("id")
    is_notification = "id" not in message
    params = message.get("params") or {}

    if message.get("jsonrpc") != "2.0" or not isinstance(method, str):
        if is_notification:
            return None
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": -32600, "message": "Invalid Request"},
        }

    if method == "notifications/initialized" or method.startswith("notifications/"):
        return None
    if method == "initialize":
        result: Any = {
            "protocolVersion": params.get("protocolVersion", PROTOCOL_VERSION),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "ClipClean", "version": __version__},
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": _tools()}
    elif method == "tools/call":
        tool_name = params.get("name")
        arguments = params.get("arguments") or {}
        if not isinstance(tool_name, str) or not isinstance(arguments, dict):
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {"code": -32602, "message": "Invalid params"},
            }
        try:
            tool_result = _dispatch_tool(service, tool_name, arguments)
        except Exception as exc:
            tool_result = {"ok": False, "error": "internal_error", "message": str(exc)}
        result = {
            "content": [
                {"type": "text", "text": json.dumps(tool_result, ensure_ascii=False)}
            ],
            "isError": not bool(tool_result.get("ok")),
        }
    else:
        if is_notification:
            return None
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }
    if is_notification:
        return None
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def run_mcp_server(service: RuleService) -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError as exc:
            response: dict[str, Any] | None = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            message = None
        else:
            response = (
                handle_message(service, message)
                if isinstance(message, dict)
                else {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32600, "message": "Invalid Request"},
                }
            )
        if response is not None:
            sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            sys.stdout.flush()
