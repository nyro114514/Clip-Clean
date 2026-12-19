from __future__ import annotations

import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from .. import paths
from ..config import load_config
from ..maintenance import run_cleanup
from .service import RuleService


def get_or_create_token() -> str:
    target = paths.token_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        token = target.read_text(encoding="utf-8").strip()
    except OSError:
        token = ""
    if token:
        return token
    token = secrets.token_urlsafe(32)
    target.write_text(token + "\n", encoding="utf-8")
    return token


def _status_for(result: dict[str, Any]) -> int:
    if result.get("ok"):
        return 200
    error = result.get("error")
    if error == "not_found":
        return 404
    if error == "internal_error":
        return 500
    return 400


class _ApiHandler(BaseHTTPRequestHandler):
    server: "_ApiServer"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self, path: str) -> bool:
        if self.command == "GET" and path in ("/health", "/schema"):
            return True
        auth = self.headers.get("Authorization", "")
        if auth.lower().startswith("bearer "):
            supplied = auth[7:].strip()
            if secrets.compare_digest(supplied, self.server.token):
                return True
        self._send_json(401, {"ok": False, "error": "unauthorized", "message": "需要 Bearer token"})
        return False

    def _read_body(self) -> tuple[Any, bool]:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError:
            length = 0
        if length <= 0:
            return {}, True
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8")), True
        except (json.JSONDecodeError, UnicodeDecodeError):
            return None, False

    def do_GET(self) -> None:  # noqa: N802
        self._dispatch("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch("POST")

    def do_PUT(self) -> None:  # noqa: N802
        self._dispatch("PUT")

    def do_DELETE(self) -> None:  # noqa: N802
        self._dispatch("DELETE")

    def _dispatch(self, method: str) -> None:
        parts = urlsplit(self.path)
        path = parts.path.rstrip("/") or "/"
        if not self._authorized(path):
            return
        query = {key: values[-1] for key, values in parse_qs(parts.query).items()}
        service = self.server.service
        actor = self.headers.get("X-Actor") or query.get("actor") or "http"
        segments = [unquote(seg) for seg in path.split("/") if seg]

        try:
            if method == "GET":
                result = self._handle_get(service, segments, query)
            else:
                result = self._handle_write(method, service, segments, query, actor)
        except Exception as exc:
            result = {"ok": False, "error": "internal_error", "message": str(exc)}
        if result is None:
            result = {"ok": False, "error": "not_found", "message": "未知接口"}
        self._send_json(_status_for(result), result)

    @staticmethod
    def _flag(query: dict[str, str], name: str = "dry_run") -> bool:
        return query.get(name, "").lower() in ("1", "true", "yes")

    def _handle_get(
        self, service: RuleService, segments: list[str], query: dict[str, str]
    ) -> dict[str, Any] | None:
        if segments == ["health"]:
            return {"ok": True, "app": "ClipClean", "revision": service.store.get_revision()}
        if segments == ["schema"]:
            return {"ok": True, **service.schema()}
        if segments == ["guide"]:
            return {"ok": True, "guide": service.guide()}
        if segments == ["rules"]:
            enabled = query.get("enabled")
            enabled_flag = None
            if enabled is not None:
                enabled_flag = enabled.lower() in ("1", "true", "yes")
            limit = int(query["limit"]) if query.get("limit") else None
            offset = int(query.get("offset", "0") or "0")
            rules = service.list_rules(
                host=query.get("host"),
                action_type=query.get("type"),
                enabled=enabled_flag,
                source=query.get("source"),
                query=query.get("query"),
                limit=limit,
                offset=offset,
            )
            return {"ok": True, "count": len(rules), "rules": rules}
        if len(segments) == 2 and segments[0] == "rules":
            rule = service.get_rule(segments[1])
            if not rule:
                return {"ok": False, "error": "not_found", "message": f"规则不存在: {segments[1]}"}
            return {"ok": True, "rule": rule}
        if len(segments) == 2 and segments[0] == "history":
            limit = int(query.get("limit", "50") or "50")
            return service.history(rule_id=segments[1], limit=limit)
        if segments == ["params"]:
            return {"ok": True, "params": service.params_list()}
        if segments == ["export"]:
            content = service.export_jsonl()
            return {"ok": True, "jsonl": content, "lines": len(content.splitlines())}
        return None

    def _handle_write(
        self,
        method: str,
        service: RuleService,
        segments: list[str],
        query: dict[str, str],
        actor: str,
    ) -> dict[str, Any] | None:
        if not segments:
            return None
        dry_run_query = self._flag(query)
        if method == "PUT" and len(segments) == 2 and segments[0] == "rules":
            body, ok = self._read_body()
            if not ok:
                return {"ok": False, "error": "invalid_json", "message": "请求体不是合法 JSON"}
            rule_id = segments[1]
            dry_run = dry_run_query
            if isinstance(body, dict) and isinstance(body.get("rule"), dict):
                dry_run = bool(body.get("dry_run", dry_run))
                rule = dict(body["rule"])
                if body.get("actor"):
                    actor = str(body["actor"])
            elif isinstance(body, dict):
                rule = dict(body)
                if "dry_run" in rule:
                    dry_run = bool(rule.pop("dry_run"))
            else:
                return {"ok": False, "error": "validation_error", "details": ["请求体必须是规则对象"]}
            if not rule.get("id"):
                rule["id"] = rule_id
            elif rule["id"] != rule_id:
                return {
                    "ok": False,
                    "error": "validation_error",
                    "details": [f"URL 中的 id ({rule_id}) 与请求体 id ({rule['id']}) 不一致"],
                }
            return service.upsert_rules(
                [rule], dry_run=dry_run, source="ai", actor=actor
            )
        if method == "DELETE" and len(segments) == 2 and segments[0] == "rules":
            return service.delete_rule(
                segments[1], dry_run=dry_run_query, source="ai", actor=actor
            )
        if method == "DELETE" and len(segments) == 2 and segments[0] == "params":
            return service.remove_param(segments[1], source="ai", actor=actor)
        if method == "POST" and segments == ["rules", "batch"]:
            body, ok = self._read_body()
            if not ok:
                return {"ok": False, "error": "invalid_json", "message": "请求体不是合法 JSON"}
            if isinstance(body, list):
                rules = body
                dry_run = dry_run_query
            elif isinstance(body, dict):
                rules = body.get("rules")
                dry_run = bool(body.get("dry_run", dry_run_query))
                if body.get("actor"):
                    actor = str(body["actor"])
            else:
                rules = None
                dry_run = dry_run_query
            if not isinstance(rules, list):
                return {"ok": False, "error": "validation_error", "details": ["需要 rules 数组"]}
            return service.upsert_rules(rules, dry_run=dry_run, source="ai", actor=actor)
        if method == "POST" and segments == ["test"]:
            body, ok = self._read_body()
            if not ok or not isinstance(body, dict):
                return {"ok": False, "error": "invalid_json", "message": "请求体必须是 JSON 对象"}
            if isinstance(body.get("url"), str):
                return service.test_url(body["url"])
            if isinstance(body.get("text"), str):
                return service.test_text(body["text"])
            return {"ok": False, "error": "validation_error", "details": ["需要 url 或 text 字段"]}
        if method == "POST" and segments == ["params"]:
            body, ok = self._read_body()
            if not ok or not isinstance(body, dict):
                return {"ok": False, "error": "invalid_json", "message": "请求体必须是 JSON 对象"}
            pattern = body.get("pattern")
            if not isinstance(pattern, str):
                return {"ok": False, "error": "validation_error", "details": ["缺少 pattern"]}
            if body.get("enabled") is False:
                return service.remove_param(pattern, source="ai", actor=actor)
            if body.get("actor"):
                actor = str(body["actor"])
            return service.add_param(
                pattern, note=str(body.get("note", "")), source="ai", actor=actor
            )
        if method == "POST" and len(segments) == 2 and segments[0] == "rollback":
            body, ok = self._read_body()
            dry_run = dry_run_query
            if ok and isinstance(body, dict) and "dry_run" in body:
                dry_run = bool(body["dry_run"])
            try:
                revision_id = int(segments[1])
            except ValueError:
                return {"ok": False, "error": "validation_error", "details": ["revision 必须是整数"]}
            return service.rollback(revision_id, dry_run=dry_run, source="ai", actor=actor)
        if method == "POST" and segments == ["backup"]:
            body, _ok = self._read_body()
            label = body.get("label", "manual") if isinstance(body, dict) else "manual"
            target = service.store.backup(label=str(label))
            return {"ok": True, "backup": target}
        if method == "POST" and segments == ["cleanup"]:
            body, ok = self._read_body()
            dry_run = dry_run_query
            vacuum = False
            if ok and isinstance(body, dict):
                dry_run = bool(body.get("dry_run", dry_run))
                vacuum = bool(body.get("vacuum", False))
            report = run_cleanup(config=load_config(), dry_run=dry_run, vacuum=vacuum)
            return report
        return None


class _ApiServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr: tuple[str, int], service: RuleService, token: str):
        super().__init__(addr, _ApiHandler)
        self.service = service
        self.token = token


class HttpApiServer:
    def __init__(
        self,
        service: RuleService,
        host: str = "127.0.0.1",
        port: int = 17321,
        token: str | None = None,
    ):
        self.service = service
        self.host = host
        self.port = port
        self.token = token or get_or_create_token()
        self._server: _ApiServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> "HttpApiServer":
        self._server = _ApiServer((self.host, self.port), self.service, self.token)
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(
            target=self._server.serve_forever, name="ClipCleanHttpApi", daemon=True
        )
        self._thread.start()
        return self

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def stop(self) -> None:
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread:
            self._thread.join(timeout=3)
            self._thread = None
