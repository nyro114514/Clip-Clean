from __future__ import annotations

import json
import shutil
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from . import builtin
from .. import paths

SCHEMA_VERSION = 1

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS rules (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    enabled INTEGER NOT NULL,
    priority INTEGER NOT NULL,
    match_json TEXT NOT NULL,
    action_json TEXT NOT NULL,
    examples_json TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'user',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rule_hosts (
    rule_id TEXT NOT NULL,
    host TEXT NOT NULL,
    kind TEXT NOT NULL,
    PRIMARY KEY (rule_id, host, kind)
);
CREATE INDEX IF NOT EXISTS idx_rule_hosts_host ON rule_hosts(host, kind, rule_id);
CREATE TABLE IF NOT EXISTS tracking_params (
    pattern TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 1,
    source TEXT NOT NULL DEFAULT 'user',
    note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS rule_revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rule_id TEXT NOT NULL,
    action TEXT NOT NULL,
    before_json TEXT,
    after_json TEXT,
    source TEXT,
    actor TEXT,
    ts TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=False)


def _loads(value: str | None) -> Any:
    if not value:
        return None
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return None


def row_to_rule(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "enabled": bool(row["enabled"]),
        "priority": row["priority"],
        "match": _loads(row["match_json"]) or {},
        "action": _loads(row["action_json"]) or {},
        "examples": _loads(row["examples_json"]) or [],
        "notes": row["notes"] or "",
        "source": row["source"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


class RuleStore:
    def __init__(self, db_file: Path | str | None = None):
        self.path = Path(db_file) if db_file else paths.db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init(self) -> None:
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA_SQL)
            conn.execute(
                "INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )
            conn.execute("INSERT OR IGNORE INTO meta(key, value) VALUES ('revision', '0')")
            for param in builtin.builtin_params():
                conn.execute(
                    "INSERT INTO tracking_params(pattern, enabled, source, note) VALUES (?, 1, 'builtin', ?) "
                    "ON CONFLICT(pattern) DO UPDATE SET note=excluded.note WHERE source='builtin'",
                    (param["pattern"], param.get("note", "")),
                )

    def get_revision(self) -> int:
        with self.connect() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key='revision'").fetchone()
            return int(row["value"]) if row else 0

    def _bump_revision(self, conn: sqlite3.Connection) -> int:
        row = conn.execute("SELECT value FROM meta WHERE key='revision'").fetchone()
        current = int(row["value"]) if row else 0
        new_value = current + 1
        conn.execute(
            "INSERT INTO meta(key, value) VALUES ('revision', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (str(new_value),),
        )
        return new_value

    def _record_revision(
        self,
        conn: sqlite3.Connection,
        rule_id: str,
        action: str,
        before: Any,
        after: Any,
        source: str,
        actor: str | None,
    ) -> None:
        conn.execute(
            "INSERT INTO rule_revisions(rule_id, action, before_json, after_json, source, actor, ts) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                rule_id,
                action,
                _dumps(before) if before is not None else None,
                _dumps(after) if after is not None else None,
                source,
                actor,
                _now(),
            ),
        )

    def _get_rule_tx(self, conn: sqlite3.Connection, rule_id: str) -> dict[str, Any] | None:
        row = conn.execute("SELECT * FROM rules WHERE id=?", (rule_id,)).fetchone()
        if not row:
            return None
        return row_to_rule(row)

    def _write_hosts(self, conn: sqlite3.Connection, rule: dict[str, Any]) -> None:
        conn.execute("DELETE FROM rule_hosts WHERE rule_id=?", (rule["id"],))
        seen: set[tuple[str, str]] = set()
        for host in rule["match"].get("hosts", []):
            host = host.lower().rstrip(".")
            if host.startswith("*."):
                key = (host[2:], "suffix")
            else:
                key = (host, "exact")
            if key in seen:
                continue
            seen.add(key)
            conn.execute(
                "INSERT INTO rule_hosts(rule_id, host, kind) VALUES (?, ?, ?)",
                (rule["id"], key[0], key[1]),
            )

    def _upsert_rule_tx(
        self,
        conn: sqlite3.Connection,
        rule: dict[str, Any],
        source: str,
        actor: str | None,
        action_name: str = "upsert",
        record_revision: bool = True,
    ) -> dict[str, Any]:
        rule_id = rule["id"]
        before = self._get_rule_tx(conn, rule_id)
        ts = _now()
        created = before["created_at"] if before else ts
        conn.execute(
            "INSERT INTO rules(id, name, enabled, priority, match_json, action_json, examples_json, "
            "notes, source, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET name=excluded.name, enabled=excluded.enabled, "
            "priority=excluded.priority, match_json=excluded.match_json, action_json=excluded.action_json, "
            "examples_json=excluded.examples_json, notes=excluded.notes, source=excluded.source, "
            "updated_at=excluded.updated_at",
            (
                rule_id,
                rule["name"],
                int(rule["enabled"]),
                int(rule["priority"]),
                _dumps(rule["match"]),
                _dumps(rule["action"]),
                _dumps(rule["examples"]),
                rule.get("notes", ""),
                source,
                created,
                ts,
            ),
        )
        self._write_hosts(conn, rule)
        after = dict(rule)
        after["source"] = source
        after["updated_at"] = ts
        after["created_at"] = created
        if record_revision:
            self._record_revision(conn, rule_id, action_name, before, after, source, actor)
        return after

    def upsert_rules(
        self,
        rules: list[dict[str, Any]],
        source: str = "user",
        actor: str | None = None,
        action_name: str = "upsert",
    ) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        with self.connect() as conn:
            for rule in rules:
                result.append(
                    self._upsert_rule_tx(
                        conn, rule, source, actor, action_name=action_name, record_revision=True
                    )
                )
            self._bump_revision(conn)
        return result

    def upsert_rule(
        self, rule: dict[str, Any], source: str = "user", actor: str | None = None
    ) -> dict[str, Any]:
        return self.upsert_rules([rule], source=source, actor=actor)[0]

    def get_rule(self, rule_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM rules WHERE id=?", (rule_id,)).fetchone()
            return row_to_rule(row) if row else None

    def list_rules(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM rules ORDER BY id").fetchall()
            return [row_to_rule(row) for row in rows]

    def delete_rule(
        self, rule_id: str, source: str = "user", actor: str | None = None
    ) -> dict[str, Any] | None:
        with self.connect() as conn:
            before = self._get_rule_tx(conn, rule_id)
            if before is None:
                return None
            conn.execute("DELETE FROM rule_hosts WHERE rule_id=?", (rule_id,))
            conn.execute("DELETE FROM rules WHERE id=?", (rule_id,))
            self._record_revision(conn, rule_id, "delete", before, None, source, actor)
            self._bump_revision(conn)
            return before

    def replace_all(
        self,
        rules: list[dict[str, Any]],
        params: list[dict[str, Any]],
        source: str = "user",
        actor: str | None = None,
        merge: bool = False,
    ) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE tracking_params SET enabled=1 WHERE source='builtin'")
            if not merge:
                existing = [row_to_rule(row) for row in conn.execute("SELECT * FROM rules").fetchall()]
                for rule in existing:
                    conn.execute("DELETE FROM rule_hosts WHERE rule_id=?", (rule["id"],))
                    self._record_revision(conn, rule["id"], "delete", rule, None, source, actor)
                conn.execute("DELETE FROM rules")
                conn.execute("DELETE FROM tracking_params WHERE source != 'builtin'")
            for rule in rules:
                self._upsert_rule_tx(
                    conn, rule, rule.get("source") or source, actor, action_name="import"
                )
            for param in params:
                self._set_param_tx(
                    conn,
                    param["pattern"],
                    bool(param.get("enabled", True)),
                    param.get("note", ""),
                    param.get("source") or source,
                    actor,
                    action_name="import",
                )
            self._bump_revision(conn)

    def _set_param_tx(
        self,
        conn: sqlite3.Connection,
        pattern: str,
        enabled: bool,
        note: str,
        source: str,
        actor: str | None,
        action_name: str = "param_upsert",
    ) -> dict[str, Any]:
        row = conn.execute("SELECT * FROM tracking_params WHERE pattern=?", (pattern,)).fetchone()
        before = dict(row) if row else None
        existing = conn.execute(
            "SELECT source FROM tracking_params WHERE pattern=?", (pattern,)
        ).fetchone()
        if existing and existing["source"] == "builtin" and source != "builtin":
            conn.execute(
                "UPDATE tracking_params SET enabled=? WHERE pattern=?",
                (int(enabled), pattern),
            )
        else:
            conn.execute(
                "INSERT INTO tracking_params(pattern, enabled, source, note) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(pattern) DO UPDATE SET enabled=excluded.enabled, source=excluded.source, "
                "note=excluded.note",
                (pattern, int(enabled), source, note),
            )
        row = conn.execute("SELECT * FROM tracking_params WHERE pattern=?", (pattern,)).fetchone()
        after = dict(row) if row else None
        self._record_revision(conn, "__params__", action_name, before, after, source, actor)
        return after or {"pattern": pattern, "enabled": enabled, "source": source, "note": note}

    def set_param(
        self,
        pattern: str,
        enabled: bool = True,
        note: str = "",
        source: str = "user",
        actor: str | None = None,
    ) -> dict[str, Any]:
        with self.connect() as conn:
            result = self._set_param_tx(conn, pattern, enabled, note, source, actor)
            self._bump_revision(conn)
            return result

    def remove_param(
        self, pattern: str, source: str = "user", actor: str | None = None
    ) -> tuple[str, dict[str, Any]] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM tracking_params WHERE pattern=?", (pattern,)).fetchone()
            if not row:
                return None
            before = dict(row)
            if row["source"] == "builtin":
                conn.execute("UPDATE tracking_params SET enabled=0 WHERE pattern=?", (pattern,))
                mode = "disabled_builtin"
            else:
                conn.execute("DELETE FROM tracking_params WHERE pattern=?", (pattern,))
                mode = "removed"
            self._record_revision(
                conn,
                "__params__",
                "param_remove",
                before,
                {"pattern": pattern, "enabled": False},
                source,
                actor,
            )
            self._bump_revision(conn)
            return mode, before

    def list_params(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT pattern, enabled, source, note FROM tracking_params ORDER BY pattern"
            ).fetchall()
            return [
                {
                    "pattern": row["pattern"],
                    "enabled": bool(row["enabled"]),
                    "source": row["source"],
                    "note": row["note"] or "",
                }
                for row in rows
            ]

    def enabled_params(self) -> list[str]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT pattern FROM tracking_params WHERE enabled=1 ORDER BY pattern"
            ).fetchall()
            return [row["pattern"] for row in rows]

    def history(self, rule_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if rule_id:
                rows = conn.execute(
                    "SELECT * FROM rule_revisions WHERE rule_id=? ORDER BY id DESC LIMIT ?",
                    (rule_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM rule_revisions ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
        return [
            {
                "revision_id": row["id"],
                "rule_id": row["rule_id"],
                "action": row["action"],
                "before": _loads(row["before_json"]),
                "after": _loads(row["after_json"]),
                "source": row["source"],
                "actor": row["actor"],
                "ts": row["ts"],
            }
            for row in rows
        ]

    def get_revision_entry(self, revision_id: int) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM rule_revisions WHERE id=?", (revision_id,)
            ).fetchone()
        if not row:
            return None
        return {
            "revision_id": row["id"],
            "rule_id": row["rule_id"],
            "action": row["action"],
            "before": _loads(row["before_json"]),
            "after": _loads(row["after_json"]),
            "source": row["source"],
            "actor": row["actor"],
            "ts": row["ts"],
        }

    def rollback(
        self, revision_id: int, source: str = "user", actor: str | None = None
    ) -> dict[str, Any] | None:
        entry = self.get_revision_entry(revision_id)
        if not entry:
            return None
        rule_id = entry["rule_id"]
        target = entry["before"]
        with self.connect() as conn:
            if rule_id == "__params__":
                if target is None:
                    if entry["after"]:
                        pattern = entry["after"].get("pattern")
                        if pattern:
                            conn.execute(
                                "DELETE FROM tracking_params WHERE pattern=? AND source != 'builtin'",
                                (pattern,),
                            )
                else:
                    pattern = target.get("pattern")
                    if pattern:
                        conn.execute(
                            "UPDATE tracking_params SET enabled=? WHERE pattern=?",
                            (int(bool(target.get("enabled", True))), pattern),
                        )
                self._record_revision(conn, rule_id, "rollback", entry["after"], target, source, actor)
                self._bump_revision(conn)
                return {"rule_id": rule_id, "restored": target}
            current = self._get_rule_tx(conn, rule_id)
            if target is None:
                if current is not None:
                    conn.execute("DELETE FROM rule_hosts WHERE rule_id=?", (rule_id,))
                    conn.execute("DELETE FROM rules WHERE id=?", (rule_id,))
            else:
                clean_rule = {
                    key: target[key]
                    for key in ("id", "name", "enabled", "priority", "match", "action", "examples", "notes")
                    if key in target
                }
                self._upsert_rule_tx(
                    conn,
                    clean_rule,
                    target.get("source") or source,
                    actor,
                    action_name="rollback",
                    record_revision=False,
                )
            self._record_revision(conn, rule_id, "rollback", current, target, source, actor)
            self._bump_revision(conn)
            return {"rule_id": rule_id, "restored": target}

    def export_lines(self) -> list[str]:
        lines: list[str] = []
        for rule in self.list_rules():
            payload = {
                key: rule[key]
                for key in ("id", "name", "enabled", "priority", "match", "action", "examples", "notes")
            }
            lines.append(_dumps({"type": "rule", "rule": payload}))
        for param in self.list_params():
            if param["source"] == "builtin":
                continue
            lines.append(
                _dumps(
                    {
                        "type": "tracking_param",
                        "pattern": param["pattern"],
                        "enabled": param["enabled"],
                        "note": param["note"],
                    }
                )
            )
        return lines

    def stats(self) -> dict[str, Any]:
        with self.connect() as conn:
            user_rules = conn.execute("SELECT COUNT(*) AS n FROM rules").fetchone()["n"]
            hosts = conn.execute("SELECT COUNT(*) AS n FROM rule_hosts").fetchone()["n"]
            params_enabled = conn.execute(
                "SELECT COUNT(*) AS n FROM tracking_params WHERE enabled=1"
            ).fetchone()["n"]
            params_total = conn.execute("SELECT COUNT(*) AS n FROM tracking_params").fetchone()["n"]
            revisions = conn.execute("SELECT COUNT(*) AS n FROM rule_revisions").fetchone()["n"]
            revision = int(
                conn.execute("SELECT value FROM meta WHERE key='revision'").fetchone()["value"]
            )
        db_size = self.path.stat().st_size if self.path.exists() else 0
        return {
            "user_rules": user_rules,
            "hosts": hosts,
            "enabled_params": params_enabled,
            "total_params": params_total,
            "revisions": revisions,
            "revision": revision,
            "db_path": str(self.path),
            "db_size_bytes": db_size,
            "builtin_rules": len(builtin.BUILTIN_RULES),
        }

    def backup(self, label: str = "auto") -> str:
        backups_dir = paths.subdir("backups")
        stamp = time.strftime("%Y%m%d-%H%M%S")
        millis = int((time.time() % 1) * 1000)
        target = backups_dir / f"rules-{stamp}-{millis:03d}-{label}.db"
        src = sqlite3.connect(str(self.path), timeout=10.0)
        dst = sqlite3.connect(str(target))
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        return str(target)

    def copy_backup_file(self, source_path: Path, label: str = "pre-restore") -> str:
        backups_dir = paths.subdir("backups")
        stamp = time.strftime("%Y%m%d-%H%M%S")
        target = backups_dir / f"rules-{stamp}-{label}.db"
        shutil.copy2(source_path, target)
        return str(target)

    def wal_checkpoint(self) -> None:
        with self.connect() as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
