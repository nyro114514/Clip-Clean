from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from clipclean import paths
from clipclean.config import load_config
from clipclean.maintenance import run_cleanup
from clipclean.rules.service import RuleService
from clipclean.rules.store import RuleStore


def _configure_utf8() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass


def _emit(result: Any) -> None:
    text = json.dumps(result, ensure_ascii=False, indent=2)
    sys.stdout.write(text + "\n")


def _fail(error: str, message: str | None = None, **extra: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {"ok": False, "error": error}
    if message:
        payload["message"] = message
    payload.update(extra)
    return payload


def _bool_arg(value: str) -> bool:
    lowered = value.strip().lower()
    if lowered in ("1", "true", "yes", "on"):
        return True
    if lowered in ("0", "false", "no", "off"):
        return False
    raise argparse.ArgumentTypeError("需要 true/false")


def _service() -> RuleService:
    paths.ensure_dirs()
    service = RuleService(RuleStore())
    service.sync_guide_copy()
    return service


def _read_text(file_arg: str | None, use_stdin: bool) -> str:
    if use_stdin or file_arg == "-":
        return sys.stdin.read()
    if file_arg:
        return Path(file_arg).read_text(encoding="utf-8")
    return ""


def _parse_items(text: str) -> tuple[list[Any], list[str]]:
    stripped = text.strip()
    if not stripped:
        return [], ["输入为空"]
    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError:
        items: list[Any] = []
        errors: list[str] = []
        for line_no, line in enumerate(stripped.splitlines(), start=1):
            line = line.strip()
            if not line:
                continue
            try:
                items.append(json.loads(line))
            except json.JSONDecodeError as exc:
                errors.append(f"第 {line_no} 行 JSON 解析失败: {exc}")
        return items, errors
    if isinstance(parsed, dict):
        return [parsed], []
    if isinstance(parsed, list):
        return parsed, []
    return [], ["JSON 顶层必须是对象或数组"]


def _extract_rules(items: list[Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    rules: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for index, item in enumerate(items):
        if isinstance(item, dict) and isinstance(item.get("rules"), list):
            for sub_index, sub in enumerate(item["rules"]):
                if isinstance(sub, dict):
                    rules.append(sub)
                else:
                    errors.append({"index": f"{index}.{sub_index}", "error": "规则必须是对象"})
            continue
        if isinstance(item, dict) and item.get("type") == "rule" and isinstance(item.get("rule"), dict):
            rules.append(item["rule"])
        elif isinstance(item, dict) and item.get("type") == "tracking_param":
            errors.append({"index": index, "error": "upsert 只接受规则；tracking_param 请用 params 或 import"})
        elif isinstance(item, dict) and "pattern" in item and "id" not in item and "match" not in item:
            errors.append({"index": index, "error": "upsert 只接受规则；跟踪参数请用 params 或 import"})
        elif isinstance(item, dict) and "id" in item and "match" in item and "action" in item:
            rules.append(item)
        else:
            errors.append({"index": index, "error": "不是合法规则对象"})
    return rules, errors


def cmd_schema(_args: argparse.Namespace) -> dict[str, Any]:
    doc = RuleService.schema()
    return {"ok": True, **doc}


def cmd_guide(_args: argparse.Namespace) -> dict[str, Any]:
    return {"ok": True, "guide": RuleService.guide()}


def cmd_paths(_args: argparse.Namespace) -> dict[str, Any]:
    dirs = paths.ensure_dirs()
    return {
        "ok": True,
        "app_dir": str(paths.app_dir()),
        "data_dir": str(paths.data_dir()),
        "frozen": paths.is_frozen(),
        "config": str(paths.config_path()),
        "rules_db": str(paths.db_path()),
        "api_token": str(paths.token_path()),
        "ai_guide": str(paths.guide_path()),
        "maintenance": str(paths.maintenance_path()),
        "backups": str(dirs["backups"]),
        "logs": str(dirs["logs"]),
        "cache": str(dirs["cache"]),
        "tmp": str(dirs["tmp"]),
    }


def cmd_stats(_args: argparse.Namespace) -> dict[str, Any]:
    service = _service()
    return {"ok": True, **service.stats()}


def cmd_find(args: argparse.Namespace) -> dict[str, Any]:
    service = _service()
    rules = service.list_rules(host=args.host, limit=args.limit, offset=args.offset or 0)
    return {"ok": True, "host": args.host, "count": len(rules), "rules": rules}


def cmd_list(args: argparse.Namespace) -> dict[str, Any]:
    service = _service()
    rules = service.list_rules(
        host=args.host,
        action_type=args.type,
        enabled=args.enabled,
        source=args.source,
        query=args.query,
        limit=args.limit,
        offset=args.offset or 0,
    )
    return {"ok": True, "count": len(rules), "rules": rules}


def cmd_get(args: argparse.Namespace) -> dict[str, Any]:
    service = _service()
    rule = service.get_rule(args.id)
    if not rule:
        return _fail("not_found", f"规则不存在: {args.id}")
    return {"ok": True, "rule": rule}


def cmd_validate(args: argparse.Namespace) -> dict[str, Any]:
    service = _service()
    text = _read_text(args.file, args.stdin)
    items, errors = _parse_items(text)
    if errors:
        return _fail("validation_error", details=errors)
    rules, extract_errors = _extract_rules(items)
    if extract_errors:
        return _fail("validation_error", details=extract_errors)
    return service.validate_rules(rules)


def cmd_upsert(args: argparse.Namespace) -> dict[str, Any]:
    service = _service()
    text = _read_text(args.file, args.stdin)
    items, errors = _parse_items(text)
    if errors:
        return _fail("validation_error", details=errors)
    rules, extract_errors = _extract_rules(items)
    if extract_errors:
        return _fail("validation_error", details=extract_errors)
    return service.upsert_rules(
        rules, dry_run=args.dry_run, source=args.source, actor=args.actor
    )


def cmd_delete(args: argparse.Namespace) -> dict[str, Any]:
    service = _service()
    return service.delete_rule(args.id, dry_run=args.dry_run, source=args.source, actor=args.actor)


def cmd_enable(args: argparse.Namespace, enabled: bool) -> dict[str, Any]:
    service = _service()
    return service.set_enabled(
        args.id, enabled, dry_run=args.dry_run, source=args.source, actor=args.actor
    )


def cmd_test(args: argparse.Namespace) -> dict[str, Any]:
    service = _service()
    return service.test_url(args.url)


def cmd_test_text(args: argparse.Namespace) -> dict[str, Any]:
    service = _service()
    text = args.text if args.text is not None else sys.stdin.read()
    return service.test_text(text)


def cmd_params_list(_args: argparse.Namespace) -> dict[str, Any]:
    service = _service()
    return {"ok": True, "params": service.params_list()}


def cmd_params_add(args: argparse.Namespace) -> dict[str, Any]:
    service = _service()
    return service.add_param(args.pattern, note=args.note or "", source=args.source, actor=args.actor)


def cmd_params_remove(args: argparse.Namespace) -> dict[str, Any]:
    service = _service()
    return service.remove_param(args.pattern, source=args.source, actor=args.actor)


def cmd_import(args: argparse.Namespace) -> dict[str, Any]:
    service = _service()
    text = _read_text(args.file, args.stdin)
    items, errors = _parse_items(text)
    if errors:
        return _fail("validation_error", details=errors)
    mode = args.mode
    return service.import_items(
        items, mode=mode, dry_run=args.dry_run, source=args.source, actor=args.actor
    )


def cmd_export(args: argparse.Namespace) -> dict[str, Any]:
    service = _service()
    content = service.export_jsonl()
    if args.file:
        target = Path(args.file)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return {"ok": True, "file": str(target.resolve()), "lines": len(content.splitlines())}
    return {"ok": True, "jsonl": content, "lines": len(content.splitlines())}


def cmd_backup(args: argparse.Namespace) -> dict[str, Any]:
    _service()
    store = RuleStore()
    target = store.backup(label=args.label)
    return {"ok": True, "backup": target}


def cmd_history(args: argparse.Namespace) -> dict[str, Any]:
    service = _service()
    return service.history(rule_id=args.id, limit=args.limit)


def cmd_rollback(args: argparse.Namespace) -> dict[str, Any]:
    service = _service()
    return service.rollback(
        args.revision_id, dry_run=args.dry_run, source=args.source, actor=args.actor
    )


def cmd_cleanup(args: argparse.Namespace) -> dict[str, Any]:
    cfg = load_config()
    report = run_cleanup(config=cfg, dry_run=args.dry_run, vacuum=args.vacuum)
    report["ok"] = bool(report.get("ok", True))
    return report


def cmd_mcp(_args: argparse.Namespace) -> dict[str, Any]:
    from clipclean.rules.mcp_server import run_mcp_server

    service = _service()
    run_mcp_server(service)
    return {"ok": True}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="clipclean-cli",
        description="ClipClean 规则管理与测试 CLI（默认 JSON 输出）",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("schema", help="输出规则 JSON Schema 与命令说明").set_defaults(func=cmd_schema)
    sub.add_parser("guide", help="输出 AI 规则管理指南").set_defaults(func=cmd_guide)
    sub.add_parser("paths", help="输出数据目录与文件布局").set_defaults(func=cmd_paths)
    sub.add_parser("stats", help="输出规则统计").set_defaults(func=cmd_stats)

    p_find = sub.add_parser("find", help="按 host 查找生效规则")
    p_find.add_argument("--host", required=True)
    p_find.add_argument("--limit", type=int)
    p_find.add_argument("--offset", type=int, default=0)
    p_find.set_defaults(func=cmd_find)

    p_list = sub.add_parser("list", help="列出规则")
    p_list.add_argument("--host")
    p_list.add_argument("--type", choices=["rewrite", "query"])
    p_list.add_argument("--enabled", type=_bool_arg)
    p_list.add_argument("--source")
    p_list.add_argument("--query")
    p_list.add_argument("--limit", type=int)
    p_list.add_argument("--offset", type=int, default=0)
    p_list.set_defaults(func=cmd_list)

    p_get = sub.add_parser("get", help="获取单条规则")
    p_get.add_argument("id")
    p_get.set_defaults(func=cmd_get)

    for name, fn, help_text in (
        ("validate", cmd_validate, "校验规则文件并试跑 examples"),
        ("upsert", cmd_upsert, "新增/覆盖规则（校验+试跑通过才写入）"),
    ):
        p = sub.add_parser(name, help=help_text)
        group = p.add_mutually_exclusive_group(required=True)
        group.add_argument("--file", help="规则 JSON/JSONL 文件，- 表示 stdin")
        group.add_argument("--stdin", action="store_true", help="从 stdin 读取")
        if name == "upsert":
            p.add_argument("--dry-run", action="store_true")
            p.add_argument("--source", default="user", choices=["user", "ai"])
            p.add_argument("--actor")
        p.set_defaults(func=fn)

    p_delete = sub.add_parser("delete", help="删除用户规则/覆盖")
    p_delete.add_argument("id")
    p_delete.add_argument("--dry-run", action="store_true")
    p_delete.add_argument("--source", default="user", choices=["user", "ai"])
    p_delete.add_argument("--actor")
    p_delete.set_defaults(func=cmd_delete)

    for name, flag, help_text in (("enable", True, "启用规则"), ("disable", False, "禁用规则")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("id")
        p.add_argument("--dry-run", action="store_true")
        p.add_argument("--source", default="user", choices=["user", "ai"])
        p.add_argument("--actor")
        p.set_defaults(func=lambda args, value=flag: cmd_enable(args, value))

    p_test = sub.add_parser("test", help="测试单个 URL 的清理结果与匹配轨迹")
    p_test.add_argument("--url", required=True)
    p_test.set_defaults(func=cmd_test)

    p_test_text = sub.add_parser("test-text", help="测试整段文本（保留非 URL 文字）")
    p_test_text.add_argument("--text")
    p_test_text.add_argument("--stdin", action="store_true")
    p_test_text.set_defaults(func=cmd_test_text)

    p_params = sub.add_parser("params", help="管理全局跟踪参数")
    params_sub = p_params.add_subparsers(dest="params_command", required=True)
    params_sub.add_parser("list", help="列出跟踪参数").set_defaults(func=cmd_params_list)
    p_padd = params_sub.add_parser("add", help="添加/启用跟踪参数模式")
    p_padd.add_argument("pattern")
    p_padd.add_argument("--note", default="")
    p_padd.add_argument("--source", default="user", choices=["user", "ai"])
    p_padd.add_argument("--actor")
    p_padd.set_defaults(func=cmd_params_add)
    p_prem = params_sub.add_parser("remove", help="移除/禁用跟踪参数模式")
    p_prem.add_argument("pattern")
    p_prem.add_argument("--source", default="user", choices=["user", "ai"])
    p_prem.add_argument("--actor")
    p_prem.set_defaults(func=cmd_params_remove)

    p_import = sub.add_parser("import", help="批量导入规则/参数（JSONL 或 JSON）")
    group = p_import.add_mutually_exclusive_group(required=True)
    group.add_argument("--file", help="JSON/JSONL 文件，- 表示 stdin")
    group.add_argument("--stdin", action="store_true")
    mode_group = p_import.add_mutually_exclusive_group()
    mode_group.add_argument("--merge", dest="mode", action="store_const", const="merge")
    mode_group.add_argument("--replace", dest="mode", action="store_const", const="replace")
    p_import.set_defaults(mode="merge", dry_run=False, source="user", actor=None, func=cmd_import)
    p_import.add_argument("--dry-run", action="store_true")
    p_import.add_argument("--source", default="user", choices=["user", "ai"])
    p_import.add_argument("--actor")

    p_export = sub.add_parser("export", help="导出用户规则/参数为 JSONL")
    p_export.add_argument("--file")
    p_export.set_defaults(func=cmd_export)

    p_backup = sub.add_parser("backup", help="备份规则库到 data/backups")
    p_backup.add_argument("--label", default="manual")
    p_backup.set_defaults(func=cmd_backup)

    p_history = sub.add_parser("history", help="查看规则变更历史")
    p_history.add_argument("id", nargs="?")
    p_history.add_argument("--limit", type=int, default=50)
    p_history.set_defaults(func=cmd_history)

    p_rollback = sub.add_parser("rollback", help="回滚到指定 revision 之前的状态")
    p_rollback.add_argument("revision_id", type=int)
    p_rollback.add_argument("--dry-run", action="store_true")
    p_rollback.add_argument("--source", default="user", choices=["user", "ai"])
    p_rollback.add_argument("--actor")
    p_rollback.set_defaults(func=cmd_rollback)

    p_cleanup = sub.add_parser("cleanup", help="清理 tmp/cache/logs/backups 过期文件")
    p_cleanup.add_argument("--dry-run", action="store_true")
    p_cleanup.add_argument("--vacuum", action="store_true")
    p_cleanup.set_defaults(func=cmd_cleanup)

    p_mcp = sub.add_parser("mcp", help="启动 MCP stdio 服务")
    p_mcp.set_defaults(func=cmd_mcp)

    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_utf8()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = args.func(args)
    except SystemExit:
        raise
    except Exception as exc:
        result = _fail("internal_error", str(exc))
    if getattr(args, "command", None) == "mcp" and isinstance(result, dict) and result.get("ok"):
        return 0
    if not isinstance(result, dict) or "ok" not in result:
        result = {"ok": True, "result": result}
    _emit(result)
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
