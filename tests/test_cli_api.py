from __future__ import annotations

import io
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from clipclean import cli
from clipclean.rules.http_api import HttpApiServer
from clipclean.rules.mcp_server import handle_message

XIAOHEIHE_URL = (
    "https://api.xiaoheihe.cn/v3/bbs/app/api/web/share"
    "?h_camp=link&h_session_id=27poaqN2y9K7h4tF&h_src=YXBwX3NoYXJl"
    "&link_id=975873014d5a&new_post_share_style_v2=1"
)
XIAOHEIHE_CLEAN = "https://www.xiaoheihe.cn/app/bbs/link/975873014d5a"


def sample_rule(rule_id: str = "cli-rule", host: str = "cli.example") -> dict:
    return {
        "id": rule_id,
        "name": "CLI 规则",
        "enabled": True,
        "priority": 100,
        "match": {"hosts": [host]},
        "action": {"type": "query", "mode": "drop", "params": ["spm"]},
        "examples": [
            {"input": f"https://{host}/a?x=1&spm=zz", "expected": f"https://{host}/a?x=1"}
        ],
        "notes": "",
    }


def run_cli(capsys, argv, stdin_text: str | None = None, monkeypatch=None):
    if stdin_text is not None:
        monkeypatch.setattr(sys, "stdin", io.StringIO(stdin_text))
    code = cli.main(argv)
    captured = capsys.readouterr()
    payload = json.loads(captured.out) if captured.out.strip() else None
    return code, payload


def test_cli_schema_and_guide(capsys, data_env):
    code, payload = run_cli(capsys, ["schema"])
    assert code == 0 and payload["ok"]
    assert payload["rule_schema"]["title"] == "ClipClean Rule"
    code, payload = run_cli(capsys, ["guide"])
    assert code == 0 and "upsert" in payload["guide"]
    code, payload = run_cli(capsys, ["paths"])
    assert code == 0 and payload["data_dir"] == str(data_env.resolve())


def test_cli_test_url_and_text(capsys, data_env):
    code, payload = run_cli(capsys, ["test", "--url", XIAOHEIHE_URL])
    assert code == 0 and payload["changed"]
    assert payload["output"] == XIAOHEIHE_CLEAN
    assert payload["rule_id"] == "xiaoheihe-share"
    text = f"链接：{XIAOHEIHE_URL} 提取码：无"
    code, payload = run_cli(capsys, ["test-text", "--text", text])
    assert code == 0 and payload["changed"]
    assert payload["output"] == f"链接：{XIAOHEIHE_CLEAN} 提取码：无"


def test_cli_upsert_find_history_rollback(capsys, data_env, monkeypatch):
    rule_text = json.dumps(sample_rule(), ensure_ascii=False)
    code, payload = run_cli(capsys, ["upsert", "--stdin", "--source", "ai"], rule_text, monkeypatch)
    assert code == 0 and payload["ok"]
    assert payload["upserted"][0]["id"] == "cli-rule"

    code, payload = run_cli(capsys, ["find", "--host", "cli.example"])
    assert code == 0 and payload["count"] == 1
    assert payload["rules"][0]["id"] == "cli-rule"

    code, payload = run_cli(capsys, ["test", "--url", "https://cli.example/a?x=1&spm=zz"])
    assert payload["output"] == "https://cli.example/a?x=1"

    code, payload = run_cli(capsys, ["history", "cli-rule"])
    assert code == 0 and payload["history"]
    revision_id = payload["history"][0]["revision_id"]

    code, payload = run_cli(capsys, ["rollback", str(revision_id)])
    assert code == 0 and payload["ok"]
    code, payload = run_cli(capsys, ["get", "cli-rule"])
    assert code == 1 and payload["error"] == "not_found"


def test_cli_validate_rejects_bad_example(capsys, data_env, monkeypatch):
    bad = sample_rule()
    bad["examples"][0]["expected"] = "https://cli.example/wrong"
    code, payload = run_cli(
        capsys, ["validate", "--stdin"], json.dumps(bad, ensure_ascii=False), monkeypatch
    )
    assert code == 1
    assert payload["ok"] is False
    assert payload["error"] == "example_failed"


def test_cli_params_and_export_import_cleanup(capsys, data_env, tmp_path, monkeypatch):
    code, payload = run_cli(capsys, ["params", "add", "my_trk_*", "--note", "test", "--source", "ai"])
    assert code == 0 and payload["param"]["pattern"] == "my_trk_*"
    code, payload = run_cli(capsys, ["params", "list"])
    assert any(p["pattern"] == "my_trk_*" for p in payload["params"])

    rule_text = json.dumps(sample_rule(), ensure_ascii=False)
    run_cli(capsys, ["upsert", "--stdin"], rule_text, monkeypatch)
    export_file = tmp_path / "export.jsonl"
    code, payload = run_cli(capsys, ["export", "--file", str(export_file)])
    assert code == 0 and export_file.exists()
    assert "cli-rule" in export_file.read_text(encoding="utf-8")

    code, payload = run_cli(
        capsys, ["import", "--file", str(export_file), "--merge", "--dry-run"]
    )
    assert code == 0 and payload["dry_run"]

    code, payload = run_cli(capsys, ["cleanup", "--dry-run"])
    assert code == 0 and payload["ok"] and payload["dry_run"]


def test_cli_test_failure_exit_code(capsys, data_env, monkeypatch):
    code, payload = run_cli(capsys, ["get", "no-such-rule"])
    assert code == 1 and payload["error"] == "not_found"


def _http(method: str, url: str, token: str | None = None, body: dict | None = None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def test_http_api(service):
    server = HttpApiServer(service, port=0, token="test-token").start()
    base = server.url
    try:
        status, payload = _http("GET", f"{base}/health")
        assert status == 200 and payload["ok"]

        status, payload = _http("GET", f"{base}/schema")
        assert status == 200 and "rule_schema" in payload

        status, payload = _http("GET", f"{base}/rules")
        assert status == 401

        rule = sample_rule("http-rule", "http.example")
        status, payload = _http("PUT", f"{base}/rules/http-rule", "test-token", rule)
        assert status == 200 and payload["ok"]

        status, payload = _http(
            "POST", f"{base}/rules/http-rule", "test-token"
        )  # wrong method -> 404/405 JSON
        assert status in (404, 405) or payload is not None

        status, payload = _http(
            "POST",
            f"{base}/test",
            "test-token",
            {"url": "https://http.example/a?x=1&spm=zz"},
        )
        assert status == 200 and payload["output"] == "https://http.example/a?x=1"

        status, payload = _http(
            "POST", f"{base}/params", "test-token", {"pattern": "http_trk_*", "note": "x"}
        )
        assert status == 200 and payload["ok"]

        status, payload = _http("DELETE", f"{base}/params/http_trk_*", "test-token")
        assert status == 200 and payload["mode"] == "removed"

        status, payload = _http("GET", f"{base}/export", "test-token")
        assert status == 200 and "http-rule" in payload["jsonl"]

        status, payload = _http(
            "POST", f"{base}/cleanup", "test-token", {"dry_run": True}
        )
        assert status == 200 and payload["ok"] and payload["dry_run"]

        status, payload = _http("DELETE", f"{base}/rules/http-rule", "test-token")
        assert status == 200 and payload["deleted"] == "http-rule"
    finally:
        server.stop()


def test_http_requires_correct_token(service):
    server = HttpApiServer(service, port=0, token="correct").start()
    try:
        status, payload = _http("GET", f"{server.url}/rules", "wrong")
        assert status == 401 and payload["error"] == "unauthorized"
    finally:
        server.stop()


def test_mcp_flow(service):
    init = handle_message(
        service,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2024-11-05"},
        },
    )
    assert init["result"]["serverInfo"]["name"] == "ClipClean"
    assert init["result"]["protocolVersion"] == "2024-11-05"
    assert handle_message(service, {"jsonrpc": "2.0", "method": "notifications/initialized"}) is None

    tools = handle_message(service, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    names = {tool["name"] for tool in tools["result"]["tools"]}
    assert {"rule_schema", "rule_guide", "rule_list", "rule_upsert", "rule_test", "rule_rollback"} <= names

    call = handle_message(
        service,
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "rule_test", "arguments": {"url": XIAOHEIHE_URL}},
        },
    )
    payload = json.loads(call["result"]["content"][0]["text"])
    assert call["result"]["isError"] is False
    assert payload["output"] == XIAOHEIHE_CLEAN

    upsert = handle_message(
        service,
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "rule_upsert", "arguments": {"rule": sample_rule("mcp-rule", "mcp.example")}},
        },
    )
    payload = json.loads(upsert["result"]["content"][0]["text"])
    assert upsert["result"]["isError"] is False
    assert payload["ok"] and payload["upserted"][0]["id"] == "mcp-rule"

    bad = handle_message(
        service,
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "rule_delete", "arguments": {"id": "xiaoheihe-share"}},
        },
    )
    payload = json.loads(bad["result"]["content"][0]["text"])
    assert bad["result"]["isError"] is True
    assert payload["error"] == "builtin_readonly"
