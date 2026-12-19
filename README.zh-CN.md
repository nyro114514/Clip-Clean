# ClipClean v1.0.0

[**English**](./README.md) | **简体中文**

![Version](https://img.shields.io/badge/version-1.0.0-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![Platform](https://img.shields.io/badge/platform-Windows-lightgrey)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)

## 项目定位

ClipClean 是一个轻量的 Windows 剪贴板链接清理托盘工具：监听剪贴板文本，自动清理复制链接中的跟踪参数，不改动周围文字。它面向经常从内容平台和网盘复制链接、想要干净可分享 URL 的 Windows 用户。全部运行数据集中保存在程序同级的便携数据目录中，规则可通过面向机器的 CLI、本机 HTTP API 和 MCP 接口管理。

| 痛点 | 解决方案 |
|---|---|
| 分享链接带满跟踪参数 | 按站点规则改写与清理 |
| 网盘链接的提取码被误删 | 保留 `pwd`/`code`/`password` 及“提取码：xxxx”文案，只删跟踪参数 |
| 规则散落在配置文件里难维护 | SQLite 规则库，支持 Schema 校验、版本历史与回滚 |

## 功能

- **小黑盒分享链接** — 将 `https://api.xiaoheihe.cn/v3/bbs/app/api/web/share?...&link_id=...&...` 改写为 `https://www.xiaoheihe.cn/app/bbs/link/<link_id>`。
- **网盘链接** — 保留提取码参数（`pwd`/`code`/`password` 及链接外“提取码：xxxx”文案），删除百度、夸克、阿里云盘、123、迅雷、天翼、移动、115、UC、蓝奏等网盘的跟踪参数。
- **通用与 AI 搜索跟踪参数** — 自动去除 `utm_*`、`spm`、`srsltid`、`fbclid`、`gclid`、`msclkid`、`_r`、`ai_source` 等常见参数。
- **托盘面板** — 自动修改总开关、立即清理当前剪贴板、最近 10 条改写历史（点击复制）、开机自启与托盘提示设置、打开数据目录、清理缓存、查看 API 信息、打开 AI 指南。
- **AI-Native 规则管理** — SQLite 规则库 + JSON CLI + 本机 HTTP API + stdio MCP；写入前做 JSON Schema 校验并实际试跑全部 `examples`；支持版本历史与回滚、JSONL 导入导出。
- **便携单目录** — 运行数据都在程序同级 `data/` 下；定时清理 `cache/logs/tmp/backups`，核心文件永不删除。

## 运作原理

```text
剪贴板文本
  -> 规则匹配（SQLite 站点规则 + 内置全局跟踪参数）
  -> 改写（规范链接）或 query 清理（保留/删除参数）
  -> 写回干净文本（默认静默） / 加入内存改写历史
```

规则保存在 SQLite 中并带 revision。GUI、CLI、HTTP API 与 MCP 服务共用同一个规则服务，运行中的 App 约 1 秒内自动热重载规则变更，无需重启。

## 快速安装

要求 Windows + Python 3.10+。

```powershell
python -m pip install -r requirements.txt
python clipclean\main.py
```

验证 CLI 是否正常：

```powershell
python -m clipclean.cli schema
```

期望输出：以 `"ok": true` 开头的 JSON，包含描述规则格式的 `rule_schema` 对象。

打包独立可执行文件：

```powershell
build.bat
```

产物：`release\ClipClean.exe`（GUI）与 `release\clipclean-cli.exe`（CLI）。把两个文件放在同一目录，它们共享 `release\data\`。

## AI 规则管理

开发期 CLI 为 `python -m clipclean.cli`；打包后为 `clipclean-cli.exe`。所有命令输出 JSON。

```powershell
clipclean-cli schema
clipclean-cli guide
clipclean-cli test --url "https://api.xiaoheihe.cn/v3/bbs/app/api/web/share?h_camp=link&h_src=x&link_id=975873014d5a"
clipclean-cli find --host pan.baidu.com
clipclean-cli validate --file rule.json
clipclean-cli upsert --file rule.json --dry-run --source ai
clipclean-cli upsert --file rule.json --source ai --actor my-agent
clipclean-cli params add "my_track_*" --note "自定义跟踪参数"
clipclean-cli history my-rule
clipclean-cli rollback <revision_id>
clipclean-cli import --file rules.jsonl --merge
clipclean-cli export --file rules.jsonl
clipclean-cli cleanup --dry-run
clipclean-cli mcp
```

- **规则校验**：每次写入都会校验 Schema、编译正则，并实际试跑全部 `examples`，全部通过才保存。
- **HTTP API**：默认 `http://127.0.0.1:17321`（仅本机）；Bearer token 见 `data/api_token.txt`，`/health` 与 `/schema` 免认证。
- **MCP**：`clipclean-cli mcp` 启动 stdio MCP 服务，暴露 `rule_schema`、`rule_guide`、`rule_list`、`rule_get`、`rule_upsert`、`rule_delete`、`rule_test`、`tracking_params_manage`、`rule_rollback`。
- 完整规则管理指南见 [`clipclean/rules/ai_guide.md`](./clipclean/rules/ai_guide.md) 或运行 `clipclean-cli guide`。

## 数据目录与配置

首次运行会在 `<程序目录>\data\` 创建数据目录：

| 路径 | 用途 |
|---|---|
| `data/config.json` | 配置（核心文件） |
| `data/rules.db` | SQLite 规则库（核心文件） |
| `data/api_token.txt` | 本机 HTTP API token（核心文件） |
| `data/AI_GUIDE.md` | AI 规则管理指南副本 |
| `data/backups/` | 自动备份（保留最近 20 份 / 30 天） |
| `data/logs/` | 轮转日志（5 MB 轮转，保留 14 天 / 最近 5 个） |
| `data/cache/` | 缓存（保留 7 天 / 总量 50 MB） |
| `data/tmp/` | 临时文件（24 小时） |
| `data/maintenance.json` | 上次清理时间与释放空间 |

可用环境变量 `CLIPCLEAN_DATA_DIR` 覆盖数据目录；程序目录不可写时回退到 `%LOCALAPPDATA%\ClipClean\data`。卸载或迁移 = 删除/移动整个程序文件夹。

## 文件结构

```text
Clip-Clean/
├── clipclean/              # 应用源码
│   ├── main.py             # GUI 托盘入口
│   ├── cli.py              # JSON CLI 入口
│   ├── cleaner.py          # rules/matcher.py 的重导出入口
│   ├── paths.py            # 便携数据目录解析
│   ├── maintenance.py      # 定时清理任务
│   └── rules/              # 规则 Schema、存储、服务、匹配器、HTTP/MCP 适配
├── tests/                  # pytest 测试
├── assets/                 # 应用图标
├── build.bat               # PyInstaller 打包脚本（输出到 release/）
├── requirements.txt
├── README.md               # 英文（主文档）
├── README.zh-CN.md         # 简体中文
├── MAINTENANCE.md          # 维护与代码地图文档
├── AGENTS.md               # Agent 指南（指向 MAINTENANCE.md）
├── LICENSE                 # MIT
└── .gitattributes
```

运行目录（`data/`、`release/`）与缓存不入库。

## 变更日志

### v1.0.0

- **新增**：首次公开发布，包含剪贴板链接清理、托盘面板、SQLite 规则引擎、CLI/HTTP/MCP 规则接口与便携数据目录。

## 许可证

MIT，见 [LICENSE](./LICENSE)。

## 致谢

ClipClean 使用以下开源软件：Python 及其标准库、pywin32、pystray、Pillow、PyInstaller、pytest。感谢维护者。

## 免责声明

ClipClean 是个人 Windows 工具，按“现状”提供，不附带任何担保。启用自动修改后，程序会把清理后的文本写回剪贴板；启用前请用 `test --url` 核对规则行为。你需自行对处理的链接、文本以及遵守适用法律和平台条款负责。
