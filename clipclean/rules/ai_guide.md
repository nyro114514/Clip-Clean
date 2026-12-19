# ClipClean AI 规则管理指南

你（AI）可以通过 CLI（推荐）、本机 HTTP API 或 MCP 快速查询、测试、添加和管理链接清理规则。
所有数据集中在程序目录的 `data/` 下；规则库是 `data/rules.db`（SQLite），不要手工改库，统一走接口。

## 快速流程（添加/修复一条链接规则）

1. 了解字段：`clipclean-cli schema`（JSON Schema + 动作语义），或 `clipclean-cli guide`。
2. 看当前效果与原因：`clipclean-cli test --url "<完整链接>"`
   - 输出包含 `host`、命中规则 `rule_id`、`action`、`reason`、`removed_params`、`output`。
3. 查重：`clipclean-cli find --host <host>`、`clipclean-cli list --query <关键词>`。
4. 写规则 JSON（必须有 `examples`，input/expected 为 `clean_text(input)` 的完整期望输出）。
5. 预检：`clipclean-cli validate --file rule.json` 或 `clipclean-cli upsert --file rule.json --dry-run`
6. 提交：`clipclean-cli upsert --file rule.json --source ai --actor <你的名字>`
7. 验证：`clipclean-cli test --url "<链接>"`；App 约 1 秒内通过 revision 自动热重载，无需重启。
8. 回退：`clipclean-cli history <rule_id>` → `clipclean-cli rollback <revision_id>`。

开发期命令前缀为 `python -m clipclean.cli`（把 `clipclean-cli` 替换即可）。

## 动作类型

### rewrite（把分享链接改写成干净地址）
```json
{
  "id": "xiaoheihe-share",
  "name": "小黑盒分享链接转网页帖",
  "enabled": true,
  "priority": 200,
  "match": {
    "hosts": ["api.xiaoheihe.cn"],
    "path_regex": "^/v3/bbs/app/api/web/share/?$"
  },
  "action": {
    "type": "rewrite",
    "template": "https://www.xiaoheihe.cn/app/bbs/link/{query.link_id}",
    "require": ["link_id"]
  },
  "examples": [
    {
      "input": "https://api.xiaoheihe.cn/v3/bbs/app/api/web/share?h_camp=link&h_session_id=27poaqN2y9K7h4tF&h_src=YXBwX3NoYXJl&link_id=975873014d5a&new_post_share_style_v2=1",
      "expected": "https://www.xiaoheihe.cn/app/bbs/link/975873014d5a"
    }
  ],
  "notes": "帖子 ID 在 query.link_id"
}
```
- `template` 支持 `{host}`、`{path}`、`{query.<key>}`；query 值会被 URL 编码。
- `require` 中任一键缺失或为空则不改写（保持原链接）。
- 可选 `drop_fragment: true` 丢弃原 fragment；默认保留原 fragment 到末尾。

### query（保留/删除 query 参数）
网盘保留提取码用 `keep` 白名单：
```json
{
  "id": "cloud-baidu",
  "name": "百度网盘保留提取码",
  "enabled": true,
  "priority": 150,
  "match": { "hosts": ["pan.baidu.com", "yun.baidu.com"] },
  "action": {
    "type": "query",
    "mode": "keep",
    "params": ["pwd", "password", "passcode", "code", "extract", "surl"]
  },
  "examples": [
    {
      "input": "https://pan.baidu.com/s/1abcDEF?pwd=x7k2&spm=a.b&from=share",
      "expected": "https://pan.baidu.com/s/1abcDEF?pwd=x7k2"
    }
  ],
  "notes": "keep 模式会删掉 params 以外的全部 query 参数"
}
```
- `mode: "keep"`：只保留 `params` 命中的参数，其余全删；`params: []` 表示删除全部 query。
- `mode: "drop"`：只删 `params` 命中的参数，其余保留；该模式下也会叠加全局 `tracking_params` 清理。
- `params` 支持精确键名、`prefix_*` 前缀通配（`drop` 支持 `*`）。
- `fragment: "keep"`（默认）或 `"drop"`。
- 若站点把分享标识放在 query 键本身（如移动云盘 `/m/i?2abcXYZ`），不要用 `keep`，请用 `drop` 只删跟踪参数。

## 匹配优先级
1. 命中同一 host 的规则按 `priority` 降序（默认 100，内置精确规则约 180–200，网盘 150）。
2. 同优先级：精确主机 > 更长后缀 > 更新 `updated_at`。
3. 命中 `rewrite` 直接输出结果；命中 `query(keep)` 只执行白名单；命中 `query(drop)` 或无站点规则时再应用全局 `tracking_params` 删除。
4. 主机通配 `*.example.com` 匹配 `example.com` 及其所有子域。精确 host 只匹配该 host。

## 全局跟踪参数（tracking_params）
- 查看：`clipclean-cli params list`
- 添加：`clipclean-cli params add "my_track_*" --note "来源" --source ai`
- 移除/禁用：`clipclean-cli params remove "my_track_*"`（内置参数会被禁用而不是删除）
- 内置已覆盖：`utm_*`、`spm`、`scm`、`from`、`share_*`、`h_camp`、`h_session_id`、`h_src`、`vd_source`、`bbid`、`ref*` 常见项、`fbclid`、`gclid`、`srsltid`（Google AI 概览）、`msclkid`、`ttclid`、`twclid`、`yclid`、`igshid`、`li_fat_id`、`mc_cid`、`mc_eid`、`mkt_tok`、`_hsenc`、`_hsmi`、`hsa_*`、`mtm_*`、`pk_*`、`_gl`、`ai_source`、`_r` 等。

## 常用命令速查（全部输出 JSON）
```
clipclean-cli schema
clipclean-cli guide
clipclean-cli paths
clipclean-cli stats
clipclean-cli find --host pan.baidu.com
clipclean-cli list --host example.com --type rewrite --enabled true --limit 20
clipclean-cli get <id>
clipclean-cli validate --file rule.json
clipclean-cli upsert --file rule.json --dry-run --source ai
clipclean-cli upsert --file rule.json --source ai --actor claude
cat rules.jsonl | clipclean-cli upsert --stdin --source ai
clipclean-cli delete <id>
clipclean-cli enable <id>
clipclean-cli disable <id>
clipclean-cli test --url "https://..."
clipclean-cli test-text --text "链接：https://... 提取码：abcd"
clipclean-cli params list
clipclean-cli params add "foo_*" --note "示例"
clipclean-cli params remove "foo_*"
clipclean-cli history <id> --limit 20
clipclean-cli rollback <revision_id>
clipclean-cli export --file rules.jsonl
clipclean-cli import --file rules.jsonl --merge --dry-run
clipclean-cli import --file rules.jsonl --merge
clipclean-cli backup
clipclean-cli cleanup --dry-run
clipclean-cli cleanup
clipclean-cli mcp
```
- `upsert --file/--stdin` 支持单个规则 JSON、规则数组或 JSONL（`{"type":"rule","rule":{...}}`、裸规则对象、`{"type":"tracking_param",...}`）。
- 每次写入都会做 schema 校验 + regex 编译 + examples 试跑；任何一条失败整批不落库，返回 `ok:false` 与差异。
- 内置规则只读；同 id `upsert` 会创建用户覆盖并可再 `delete` 还原内置。`disable` 内置会创建禁用覆盖。
- 每次写入递增 `meta.revision` 并记录 `rule_revisions`，可 `history`/`rollback`。

## HTTP API（本机）
- 地址默认 `http://127.0.0.1:17321`；认证头 `Authorization: Bearer <data/api_token.txt 内容>`。
- `GET /health`、`GET /schema`、`GET /guide`
- `GET /rules?host=&type=&enabled=&source=&query=&limit=&offset=`、`GET /rules/{id}`
- `PUT /rules/{id}`（body 为规则 JSON，可带 `dry_run`）
- `DELETE /rules/{id}`、`POST /rules/batch`（`{rules:[...], dry_run:false}`）
- `POST /test`（`{url}` 或 `{text}`）
- `GET /params`、`POST /params`（`{pattern, note}`）、`DELETE /params/{pattern}`
- `GET /history/{id}`、`POST /rollback/{rev}`、`GET /export`、`POST /backup`、`POST /cleanup`

## MCP
`clipclean-cli mcp` 启动 stdio MCP 服务，tools：`rule_schema`、`rule_guide`、`rule_list`、`rule_get`、`rule_upsert`、`rule_delete`、`rule_test`、`tracking_params_manage`、`rule_rollback`。

## 数据位置与安全
- `data/config.json`、`data/rules.db`、`data/api_token.txt` 为核心文件，清理任务不会删除。
- `data/backups/`（自动备份，import/rollback 前自动备份）、`data/logs/`、`data/cache/`、`data/tmp/` 按策略定时清理。
- 修改规则前先 `test --url` 与 `find --host`；新规则必须带能覆盖真实场景的 `examples`，避免误伤。
