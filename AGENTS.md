# ClipClean — Agent Guide

ClipClean 是一个 Windows 剪贴板链接清理托盘工具（Python + tkinter + pystray + SQLite）。
本文件告诉 AI/自动化代理如何快速了解项目、管理链接规则与运行测试。
发布流程、版本纪律与完整代码地图见 [MAINTENANCE.md](MAINTENANCE.md)。

## 关键位置
- 规则管理指南：`clipclean/rules/ai_guide.md`（运行后同步到 `data/AI_GUIDE.md`）
- 规则模型与 JSON Schema：`clipclean/rules/schema.py`
- 内置规则与跟踪参数：`clipclean/rules/builtin.py`
- SQLite 规则库：`data/rules.db`（位于程序目录的 `data/`，可用 `CLIPCLEAN_DATA_DIR` 覆盖）
- 规则服务与接口适配：`clipclean/rules/{service,store,matcher,http_api,mcp_server}.py`
- 清理任务：`clipclean/maintenance.py`
- 测试：`tests/`

## 管理规则（AI 主接口是 CLI）
开发期使用 `python -m clipclean.cli`；打包后使用与 GUI exe 同目录的 `clipclean-cli.exe`。所有命令输出 JSON。

```text
<cli> schema                                  # 获取规则 JSON Schema + 命令说明
<cli> guide                                   # 获取 AI 规则管理指南
<cli> test --url "<链接>"                      # 查看命中规则、reason、removed_params 与清理结果
<cli> find --host <host>                      # 查重/查看该主机生效规则
<cli> list [--host H] [--type rewrite|query] [--enabled true|false] [--source builtin|user|ai]
<cli> get <id>
<cli> upsert --file rule.json --dry-run --source ai
<cli> upsert --file rule.json --source ai --actor <name>
<cli> delete <id> / enable <id> / disable <id>
<cli> params list | params add <pattern> | params remove <pattern>
<cli> history <id> | rollback <revision_id>
<cli> export --file rules.jsonl | import --file rules.jsonl --merge
<cli> cleanup --dry-run | cleanup
```

### 添加规则的固定流程
1. `<cli> schema` / `<cli> guide` 了解字段。
2. `<cli> test --url "<链接>"` 查看当前行为与 trace。
3. `<cli> find --host <host>` 查重，避免与已有规则冲突。
4. 写规则 JSON（必须含 `examples`，覆盖真实场景），先 `validate` 或 `upsert --dry-run`。
5. 正式 `upsert`；服务端会校验 schema + 试跑 examples，全部通过才写入并递增 revision。
6. App 每约 1 秒检查 revision 自动热重载，无需重启；用 `test --url` 验证。
7. 出错用 `history` / `rollback <revision_id>` 回退。

要点：
- 动作只有 `rewrite` 与 `query` 两种；网盘保留提取码用 `query mode=keep`；只删跟踪参数用 `query mode=drop` 或全局 `params`。
- 内置规则只读：同 id `upsert` 覆盖，`delete` 覆盖会还原内置；`disable` 内置会创建禁用覆盖。
- 本机 HTTP API（默认 `http://127.0.0.1:17321`，Bearer token 在 `data/api_token.txt`）与 MCP stdio（`clipclean-cli mcp`）与 CLI 共用同一 `RuleService`。

## 数据与清理
- 所有数据集中 `<程序目录>/data/`：`config.json`、`rules.db`、`api_token.txt`、`AI_GUIDE.md`、`backups/`、`logs/`、`cache/`、`tmp/`、`maintenance.json`。
- 定时清理按保留策略处理 `tmp/cache/logs/backups`，核心文件永不删除；`cleanup --dry-run` 可预览。

## 开发与测试
- Python 3.10+，安装依赖：`python -m pip install -r requirements.txt`
- 测试：`python -m pytest tests -q`
- 运行 GUI（开发）：`python clipclean/main.py`
- 打包：`build.bat`，输出 `release/ClipClean.exe` 与 `release/clipclean-cli.exe`。
