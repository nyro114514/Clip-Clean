# ClipClean v1.0.0

**English** | [**简体中文**](./README.zh-CN.md)

![Version](https://img.shields.io/badge/version-1.0.0-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![Platform](https://img.shields.io/badge/platform-Windows-lightgrey)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)

## Project Positioning

ClipClean is a lightweight Windows system tray utility that watches clipboard text and automatically removes tracking parameters from copied links without changing the surrounding text. It is built for Windows users who copy links from content platforms and cloud drives and want clean, share-ready URLs. All runtime data lives in a single portable data directory beside the program, and rules can be managed through machine-usable CLI, local HTTP, and MCP interfaces.

| Pain point | Solution |
|---|---|
| Share links full of tracking parameters | Host-aware rewrite and cleanup rules |
| Cloud-drive links losing their extraction code | Keeps pwd/code/password and 提取码 text while dropping trackers |
| Rule maintenance scattered across config files | SQLite rule store with schema validation, version history, and rollback |

## Features

- **Xiaoheihe share links** — rewrites `https://api.xiaoheihe.cn/v3/bbs/app/api/web/share?...&link_id=...&...` to `https://www.xiaoheihe.cn/app/bbs/link/<link_id>`.
- **Cloud-drive links** — keeps extraction codes (`pwd`/`code`/`password` and `提取码：xxxx` text) and drops tracking parameters for Baidu, Quark, Aliyun Drive, 123, Xunlei, Tianyi, China Mobile, 115, UC, Lanzou, and others.
- **General and AI-search tracking parameters** — removes `utm_*`, `spm`, `srsltid`, `fbclid`, `gclid`, `msclkid`, `_r`, `ai_source`, and other common trackers.
- **Tray panel** — toggle auto-clean, clean the current clipboard immediately, view the last 10 rewrites (click to copy), configure launch at login and tray bubbles, open the data directory, clean cache, view API info, and open the AI guide.
- **AI-native rule management** — SQLite rule store plus JSON CLI, local HTTP API, and stdio MCP server; writes are validated against JSON Schema and all `examples` are run before saving; revision history and rollback plus JSONL import/export are supported.
- **Portable single directory** — all runtime data stays under `data/` beside the program; scheduled cleanup handles cache/log/tmp/old backups while core files are never deleted.

## How It Works

```text
Clipboard text
  -> rule match (SQLite site rules + built-in global tracking parameters)
  -> rewrite (canonical link) or query cleanup (keep/drop parameters)
  -> write cleaned text back (silent by default) / add to in-memory history
```

Rules are stored in SQLite with revision tracking. The GUI, CLI, HTTP API, and MCP server share the same rule service, and the running app hot-reloads rule changes in about one second without a restart.

## Quick Start

Requires Python 3.10+ on Windows.

```powershell
python -m pip install -r requirements.txt
python clipclean\main.py
```

Verify the CLI is wired up correctly:

```powershell
python -m clipclean.cli schema
```

Expected: JSON output starting with `"ok": true` and a `rule_schema` object describing the rule format.

Build standalone executables:

```powershell
build.bat
```

Build output: `release\ClipClean.exe` (GUI) and `release\clipclean-cli.exe` (CLI). Put both files in the same directory; they share `release\data\`.

## AI Rule Management

The development CLI is `python -m clipclean.cli`; the packaged CLI is `clipclean-cli.exe`. Every command outputs JSON.

```powershell
clipclean-cli schema
clipclean-cli guide
clipclean-cli test --url "https://api.xiaoheihe.cn/v3/bbs/app/api/web/share?h_camp=link&h_src=x&link_id=975873014d5a"
clipclean-cli find --host pan.baidu.com
clipclean-cli validate --file rule.json
clipclean-cli upsert --file rule.json --dry-run --source ai
clipclean-cli upsert --file rule.json --source ai --actor my-agent
clipclean-cli params add "my_track_*" --note "custom tracking parameter"
clipclean-cli history my-rule
clipclean-cli rollback <revision_id>
clipclean-cli import --file rules.jsonl --merge
clipclean-cli export --file rules.jsonl
clipclean-cli cleanup --dry-run
clipclean-cli mcp
```

- **Rule validation**: every write is schema-checked, regular expressions are compiled, and all `examples` are executed before the rule is saved.
- **HTTP API**: `http://127.0.0.1:17321` by default (localhost only); bearer token is in `data/api_token.txt`. `/health` and `/schema` require no auth.
- **MCP**: `clipclean-cli mcp` starts a stdio MCP server exposing `rule_schema`, `rule_guide`, `rule_list`, `rule_get`, `rule_upsert`, `rule_delete`, `rule_test`, `tracking_params_manage`, and `rule_rollback`.
- The complete rule-management guide is in [`clipclean/rules/ai_guide.md`](./clipclean/rules/ai_guide.md) or via `clipclean-cli guide`.

## Data Directory & Configuration

On first run the app creates `<program directory>\data\`; the current working directory is not used for storage.

| Path | Purpose |
|---|---|
| `data/config.json` | Configuration (core file) |
| `data/rules.db` | SQLite rule store (core file) |
| `data/api_token.txt` | Local HTTP API token (core file) |
| `data/AI_GUIDE.md` | Copy of the AI rule-management guide |
| `data/backups/` | Automatic backups (last 20 / 30 days) |
| `data/logs/` | Rotating logs (5 MB rotation, 14 days / last 5 files) |
| `data/cache/` | Cache (7 days / 50 MB cap) |
| `data/tmp/` | Temporary files (24 hours) |
| `data/maintenance.json` | Last cleanup time and freed space |

Set `CLIPCLEAN_DATA_DIR` to override the data directory. If the program directory is not writable, the app falls back to `%LOCALAPPDATA%\ClipClean\data`. Uninstall or migrate by deleting or moving the whole program folder.

## File Structure

```text
Clip-Clean/
├── clipclean/              # application source
│   ├── main.py             # GUI tray entry point
│   ├── cli.py              # JSON CLI entry point
│   ├── cleaner.py          # re-export facade for rules/matcher.py
│   ├── paths.py            # portable data directory resolution
│   ├── maintenance.py      # scheduled cleanup tasks
│   └── rules/              # rule schema, store, service, matcher, HTTP/MCP adapters
├── tests/                  # pytest suite
├── assets/                 # application icon
├── build.bat               # PyInstaller build script (outputs to release/)
├── requirements.txt
├── README.md               # English (canonical)
├── README.zh-CN.md         # Simplified Chinese
├── MAINTENANCE.md          # maintainer and agent guide
├── AGENTS.md               # agent guide (points to MAINTENANCE.md)
├── LICENSE                 # MIT
└── .gitattributes
```

Runtime directories (`data/`, `release/`) and caches are not tracked.

## Changelog

### v1.0.0

- **Added**: Initial public release with clipboard link cleaning, tray panel, SQLite rule engine, CLI/HTTP/MCP rule interfaces, and portable data directory.

## License

MIT — see [LICENSE](./LICENSE).

## Acknowledgements

ClipClean is built on open-source software: Python and its standard library, pywin32, pystray, Pillow, PyInstaller, and pytest. Thanks to their maintainers.

## Disclaimer

ClipClean is a personal Windows utility provided as-is, without warranty of any kind. When auto-clean is enabled, the program writes cleaned text back to the clipboard; check rule behavior with `test --url` before enabling it. You are responsible for the links and text you process and for complying with applicable laws and platform terms.
