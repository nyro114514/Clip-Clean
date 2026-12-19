# ClipClean 维护文档

> 用途：告诉未来的你 / 模型——这个仓库怎么跑、怎么改、怎么发布。发布 / 改代码时同步更新本文件。

## 项目概览与目标

ClipClean 是 Windows 剪贴板链接清理托盘工具：监听剪贴板文本，按可热重载的 SQLite 规则自动去除链接跟踪参数，保留网盘提取码。**边界**：仅支持 Windows 桌面托盘运行；不做跨平台 GUI，不提供云端服务，不替代用户判断链接合法性；自动修改仅在用户启用开关后生效。

## 维护状态

个人维护项目，按需更新，PR 欢迎但不保证及时。改动前先看下方代码地图；规则管理流程见 `AGENTS.md` 与 `clipclean/rules/ai_guide.md`。

## 构建 / 运行 / 测试

- **运行（开发）**：`python -m pip install -r requirements.txt` 后 `python clipclean\main.py`（GUI）；CLI 用 `python -m clipclean.cli <command>`。
- **运行（打包）**：`release\ClipClean.exe` 与 `release\clipclean-cli.exe` 放同一目录，共享 `release\data\`。
- **测试**：`python -m pytest tests -q`（当前基线 50 项通过；2026-12-19 实测）。
- **构建**：`build.bat`，产物输出到 `release\`；`release/` 与 `data/` 均不入库，只通过 GitHub Release 或本地分发。

## 目录结构 / 代码地图

| 路径 | 职责 |
|---|---|
| `clipclean/main.py` | GUI 托盘入口、剪贴板监听、日志与清理调度 |
| `clipclean/cli.py` | JSON CLI 入口，共享 RuleService |
| `clipclean/cleaner.py` | 对 `rules.matcher` 的重导出 facade；实际清理逻辑在 `clipclean/rules/matcher.py` |
| `clipclean/config.py` | 配置读写 |
| `clipclean/paths.py` | 可移植数据目录解析（`CLIPCLEAN_DATA_DIR`、回退 `%LOCALAPPDATA%`） |
| `clipclean/maintenance.py` | 定时清理 backups/logs/cache/tmp 与保留策略 |
| `clipclean/panel.py`、`tray.py`、`startup.py`、`clipboard_win.py` | 面板、托盘、开机自启、Windows 剪贴板交互 |
| `clipclean/rules/` | Rule schema、SQLite store、service、matcher、HTTP API、MCP server、AI 指南 |
| `tests/` | pytest 测试（清理规则、规则校验、历史回滚、导入导出、CLI/HTTP/MCP、清理策略、性能） |
| `assets/icon.ico` | 应用图标 |
| `build.bat`、`requirements.txt` | 打包与依赖 |

## 发布流程（对齐 improve skill）

1. 改版本号：当前版本出现在 `README.md`、`README.zh-CN.md`（标题、version 徽章与变更日志）、本文件以及 `clipclean/__init__.py`（`__version__ = "1.0.0"`，供 MCP `serverInfo.version` 使用）；必须同时 `grep 'vX.Y.Z'` 与 `grep 'X.Y.Z'`（徽章与 Python 版本无 v 前缀）全改并复查零残留。没有独立的版本文件。
2. 在 `README.md` / `README.zh-CN.md` 的变更日志顶部加新版本段，两版同轮同步。
3. 发布前检查：旧版本号零残留；本机个性化信息（用户名 / 绝对路径 / 代理端口 / token）零残留；`data/`、`release/` 不入库。
4. 跑完整测试：`python -m pytest tests -q`。
5. 提交（Conventional Commits）→ 创建 annotated tag `v{版本号}` → push 分支与 tag → `gh release create v{版本号} --title v{版本号} --notes-file <notes>`。
6. 更新仓库 topics/description，并用 `gh release view` 回读核对。

## 提交规范

Conventional Commits 轻量 5 前缀：`feat` / `fix` / `docs` / `refactor` / `chore`。不重写已推送历史，不强推。

## 版本纪律

semver：破坏性→x+1、新功能→y+1、修 bug→z+1。当前版本 `v1.0.0`；已发布 tag：`v1.0.0`。标签订阅必须与 README 标题/徽章版本一致，禁止滞后。发布产物为源码仓库；如需分发 exe，走 Release 资产并记录构建来源。

## 本仓库特有坑 / 注意

- `data/` 含 `api_token.txt`、`rules.db` 与运行日志，绝不能提交；`.gitignore` 已排除。
- 规则写入走 `schema/guide → test --url → find → upsert --dry-run → upsert`，内置规则只读，覆盖用同 id。
- 规则变更后 App 约 1 秒热重载；测试时不要依赖固定数据目录，用临时目录或 `CLIPCLEAN_DATA_DIR`。
- `build.bat` 只在 Windows 可用；PyInstaller `--clean` 清空 `build/`、`dist/`，脚本用 `copy /Y` 覆盖 `release/` 中同名 exe（不清空 `release/` 里的其他文件）；不要把 `release/` 加回 git。
- 两份 README 必须同轮改、章节数一致（`grep -c '^## '` 相等）；语言切换条保持当前语言加粗无链接。
- `.gitattributes` 固定 LF；避免 CRLF 警告和跨机 diff 噪音。
