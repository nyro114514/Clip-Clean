# ClipClean — 剪贴板链接清理托盘工具（AI-Native / 便携单目录）

Windows 轻量托盘软件：监听剪贴板文本，自动清理复制链接中的跟踪参数，不改动周围文字。

- **小黑盒分享链接**：`https://api.xiaoheihe.cn/v3/bbs/app/api/web/share?...&link_id=975873014d5a&...`
  自动改写为 `https://www.xiaoheihe.cn/app/bbs/link/975873014d5a`
- **网盘链接**：保留 `pwd`/`code`/`password` 等提取码参数（以及链接外文案里的 `提取码：xxxx`），删除 `spm`/`from`/`utm_*` 等跟踪参数（支持百度、夸克、阿里云盘、123、迅雷、天翼、移动、115、UC、蓝奏等）。
- **通用/AI 搜索跟踪参数**：`utm_*`、`spm`、`srsltid`（Google AI 概览）、`fbclid`、`gclid`、`msclkid`、`_r`、`ai_source` 等自动去除。
- **托盘面板**：自动修改总开关、立即清理当前剪贴板、最近 10 条改写历史（点击可复制干净链接）、开机自启/托盘提示设置、数据目录/缓存清理/API 信息/打开 AI 指南。
- **AI-Native 规则管理**：SQLite 规则库 + CLI / 本机 HTTP API / MCP stdio，支持 schema、自动试跑 examples、版本历史与回滚、JSONL 导入导出。
- **便携单目录**：全部数据在程序同级 `data/` 下；定时清理缓存/日志/临时文件/旧备份，核心文件永不清理。

## 运行

依赖 Python 3.10+：

```powershell
python -m pip install -r requirements.txt
python clipclean\main.py
```

打包：

```powershell
build.bat
```

输出到 `release\`：`ClipClean.exe`（GUI）与 `clipclean-cli.exe`（CLI），两者放同一目录共享 `release\data\`。

## 数据目录

首次运行自动生成 `<程序目录>\data\`（可用环境变量 `CLIPCLEAN_DATA_DIR` 覆盖；程序目录不可写时回退到 `%LOCALAPPDATA%\ClipClean\data` 单一目录）：

```
data/
  config.json          # 配置（核心）
  rules.db             # SQLite 规则库（核心）
  api_token.txt        # HTTP API token（核心）
  AI_GUIDE.md          # AI 规则管理指南副本
  backups/             # 自动备份（保留最近 20 份 / 30 天）
  logs/                # 运行日志（5MB 轮转，保留 14 天 / 最近 5 个）
  cache/               # 缓存（保留 7 天 / 总量 50MB）
  tmp/                 # 临时文件（24 小时）
  maintenance.json     # 上次清理时间与释放空间
```

卸载或迁移 = 删除/移动整个程序文件夹。定时清理可在 `config.json` 的 `cleanup` 中调整，也可用面板“清理缓存”或 `clipclean-cli cleanup` 手动执行（`--dry-run` 预览）。

## 托盘与面板

- 托盘左键/“打开面板”弹出小面板；右键菜单：打开面板、自动修改开关、立即清理当前剪贴板、退出。
- 自动关闭时不会修改剪贴板；“立即清理”仍可手动触发一次。
- “无感改写”= 静默写回不抢焦点、不弹窗；托盘气泡可在面板关闭。
- 改写历史仅保存在内存（最近 10 条），不落盘。

## AI 规则管理

完整指南见 [`clipclean/rules/ai_guide.md`](clipclean/rules/ai_guide.md) 或运行 `clipclean-cli guide` / `guide`。

```powershell
# 开发期把 clipclean-cli 换成 python -m clipclean.cli
clipclean-cli schema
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

- 每条规则写入前做 JSON Schema 校验、正则编译检查并实际试跑所有 `examples`，全部通过才保存；失败整批不落库。
- **HTTP API**：默认 `http://127.0.0.1:17321`（仅本机），Bearer token 见 `data/api_token.txt`，`/health` 与 `/schema` 免认证。端点与示例见 AI 指南。
- **MCP**：`clipclean-cli mcp` 启动 stdio MCP 服务，暴露 `rule_schema`、`rule_guide`、`rule_list`、`rule_get`、`rule_upsert`、`rule_delete`、`rule_test`、`tracking_params_manage`、`rule_rollback`。
- 规则更新后 App 约 1 秒内自动热重载，无需重启。

## 开发与测试

```powershell
python -m pytest tests -q
```

测试覆盖：链接清理规则、规则校验与 examples、批量原子性、版本历史/回滚、导入导出、CLI/HTTP/MCP、统一数据目录与清理保留策略、1 万条规则匹配性能。
