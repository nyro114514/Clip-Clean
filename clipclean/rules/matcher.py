from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable
from urllib.parse import parse_qsl, quote, unquote_plus, urlsplit, urlunsplit

URL_RE = re.compile(r"https?://[^\s<>\"'`\u3000-\u303f\uff00-\uffef]+", re.IGNORECASE)
PLACEHOLDER_RE = re.compile(r"\{([^{}]*)\}")
TRAILING_PUNCT = ".,;:!?)]}>\"'"


def param_matches(key: str, patterns: Iterable[str]) -> bool:
    for pattern in patterns:
        if pattern == "*":
            return True
        if pattern.endswith("*") and len(pattern) > 1:
            if key.startswith(pattern[:-1]):
                return True
        elif key == pattern:
            return True
    return False


@dataclass(slots=True)
class CompiledRule:
    id: str
    name: str
    priority: int
    enabled: bool
    action: dict[str, Any]
    match: dict[str, Any]
    path_regex: re.Pattern[str] | None
    scheme: str | None
    source: str
    updated_at: str


@dataclass(slots=True)
class _IndexEntry:
    priority: int
    specificity: int
    updated_at: str
    rule: CompiledRule


@dataclass
class Ruleset:
    rules_count: int = 0
    exact_index: dict[str, list[_IndexEntry]] = field(default_factory=dict)
    suffix_index: dict[str, list[_IndexEntry]] = field(default_factory=dict)
    tracking_patterns: tuple[str, ...] = ()
    revision: int | None = None


def compile_ruleset(
    rules: list[dict[str, Any]],
    tracking_patterns: Iterable[str],
    revision: int | None = None,
) -> Ruleset:
    ruleset = Ruleset(tracking_patterns=tuple(tracking_patterns), revision=revision)
    compiled_count = 0
    for raw in rules:
        if not raw.get("enabled", True):
            continue
        match = raw.get("match") or {}
        path_pattern = match.get("path_regex")
        try:
            path_re = re.compile(path_pattern) if path_pattern else None
        except re.error:
            continue
        compiled = CompiledRule(
            id=raw["id"],
            name=raw.get("name") or raw["id"],
            priority=int(raw.get("priority", 100)),
            enabled=True,
            action=raw["action"],
            match=match,
            path_regex=path_re,
            scheme=match.get("scheme"),
            source=raw.get("source", "user"),
            updated_at=raw.get("updated_at") or "",
        )
        used = False
        for host in match.get("hosts", []):
            host = host.lower().rstrip(".")
            if host.startswith("*."):
                suffix = host[2:]
                ruleset.suffix_index.setdefault(suffix, []).append(
                    _IndexEntry(compiled.priority, len(suffix), compiled.updated_at, compiled)
                )
            else:
                ruleset.exact_index.setdefault(host, []).append(
                    _IndexEntry(compiled.priority, 10000 + len(host), compiled.updated_at, compiled)
                )
            used = True
        if used:
            compiled_count += 1
    for index in (ruleset.exact_index, ruleset.suffix_index):
        for entries in index.values():
            entries.sort(
                key=lambda item: (item.priority, item.specificity, item.updated_at),
                reverse=True,
            )
    ruleset.rules_count = compiled_count
    return ruleset


def _find_best_rule(parts: Any, host: str, ruleset: Ruleset) -> CompiledRule | None:
    labels = host.split(".")
    suffixes = [".".join(labels[i:]) for i in range(len(labels))]
    candidates: list[tuple[int, int, str, CompiledRule]] = []
    seen: set[str] = set()
    path = parts.path or "/"
    scheme = parts.scheme.lower()
    entry_groups: list[tuple[_IndexEntry, ...]] = [tuple(ruleset.exact_index.get(host, ()))]
    entry_groups.extend(tuple(ruleset.suffix_index.get(suffix, ())) for suffix in suffixes)
    for entries in entry_groups:
        for entry in entries:
            rule = entry.rule
            if rule.id in seen:
                continue
            if rule.scheme and rule.scheme != scheme:
                continue
            if rule.path_regex is not None and not rule.path_regex.search(path):
                continue
            seen.add(rule.id)
            candidates.append((entry.priority, entry.specificity, entry.updated_at, rule))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
    return candidates[0][3]


def _rebuild(parts: Any, query: str) -> str:
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, parts.fragment))


def _rewrite(rule: CompiledRule, parts: Any, host: str) -> tuple[str, dict[str, Any]]:
    action = rule.action
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    query_map: dict[str, str] = {}
    for key, value in pairs:
        if key not in query_map:
            query_map[key] = value
    for key in action.get("require", []):
        if key not in query_map or query_map[key] == "":
            return "", {"changed": False, "reason": f"missing_required:{key}"}

    def replace(match: re.Match[str]) -> str:
        token = match.group(1)
        if token == "host":
            return host
        if token == "path":
            return parts.path
        if token.startswith("query."):
            key = token[len("query."):]
            if key in query_map:
                return quote(query_map[key], safe="")
        return match.group(0)

    new_url = PLACEHOLDER_RE.sub(replace, action["template"])
    if "{" in new_url or "}" in new_url:
        return "", {"changed": False, "reason": "unresolved_placeholder"}
    if parts.fragment and not action.get("drop_fragment"):
        new_url = f"{new_url}#{parts.fragment}"
    return new_url, {"changed": True, "reason": "rewritten"}


def _query_action(
    rule: CompiledRule, parts: Any, tracking_patterns: tuple[str, ...]
) -> tuple[str, dict[str, Any]]:
    action = rule.action
    mode = action["mode"]
    patterns = list(action.get("params", []))
    segments = [seg for seg in (parts.query.split("&") if parts.query else []) if seg]
    kept: list[str] = []
    removed: list[str] = []
    for segment in segments:
        raw_key = segment.split("=", 1)[0]
        key = unquote_plus(raw_key)
        if mode == "keep":
            keep = param_matches(key, patterns)
        else:
            drop = param_matches(key, patterns) or param_matches(key, tracking_patterns)
            keep = not drop
        if keep:
            kept.append(segment)
        else:
            removed.append(key)
    fragment = "" if action.get("fragment") == "drop" else parts.fragment
    new_query = "&".join(kept)
    new_url = urlunsplit((parts.scheme, parts.netloc, parts.path, new_query, fragment))
    if new_url == urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, parts.fragment)):
        return "", {"changed": False, "reason": "no_change", "removed_params": []}
    return new_url, {"changed": True, "reason": f"query_{mode}", "removed_params": removed}


def _strip_global(parts: Any, patterns: tuple[str, ...]) -> tuple[str, dict[str, Any]]:
    if not parts.query:
        return "", {"changed": False, "reason": "no_query", "removed_params": []}
    segments = [seg for seg in parts.query.split("&") if seg]
    kept: list[str] = []
    removed: list[str] = []
    for segment in segments:
        raw_key = segment.split("=", 1)[0]
        key = unquote_plus(raw_key)
        if param_matches(key, patterns):
            removed.append(key)
        else:
            kept.append(segment)
    if not removed:
        return "", {"changed": False, "reason": "no_tracking_params", "removed_params": []}
    new_query = "&".join(kept)
    new_url = urlunsplit((parts.scheme, parts.netloc, parts.path, new_query, parts.fragment))
    return new_url, {"changed": True, "reason": "global_strip", "removed_params": removed}


def clean_url_with_trace(url: str, ruleset: Ruleset) -> tuple[str, dict[str, Any]]:
    trace: dict[str, Any] = {
        "input": url,
        "output": url,
        "changed": False,
        "host": None,
        "rule_id": None,
        "rule_name": None,
        "action": None,
        "reason": "",
        "removed_params": [],
    }
    try:
        parts = urlsplit(url)
    except ValueError as exc:
        trace["reason"] = f"parse_error:{exc}"
        return url, trace
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https") or not parts.hostname:
        trace["reason"] = "not_http_url"
        return url, trace
    host = parts.hostname.lower().rstrip(".")
    trace["host"] = host

    rule = _find_best_rule(parts, host, ruleset)
    if rule is not None:
        trace["rule_id"] = rule.id
        trace["rule_name"] = rule.name
        trace["action"] = rule.action.get("type")
        if rule.action.get("type") == "rewrite":
            new_url, info = _rewrite(rule, parts, host)
            if new_url and new_url != url:
                trace.update(output=new_url, changed=True, reason=info["reason"])
                return new_url, trace
            trace["reason"] = info.get("reason", "no_change")
            return url, trace
        new_url, info = _query_action(rule, parts, ruleset.tracking_patterns)
        trace["removed_params"] = info.get("removed_params", [])
        if new_url and new_url != url:
            trace.update(output=new_url, changed=True, reason=info["reason"])
            return new_url, trace
        trace["reason"] = info.get("reason", "no_change")
        if rule.action.get("mode") == "keep":
            return url, trace
    new_url, info = _strip_global(parts, ruleset.tracking_patterns)
    trace["removed_params"] = info.get("removed_params", [])
    if new_url and new_url != url:
        if rule is None:
            trace["action"] = "global_strip"
        trace.update(output=new_url, changed=True, reason=info["reason"])
        return new_url, trace
    if not trace["reason"]:
        trace["reason"] = info.get("reason", "no_change")
    return url, trace


def clean_url(url: str, ruleset: Ruleset) -> str:
    return clean_url_with_trace(url, ruleset)[0]


def clean_text(text: str, ruleset: Ruleset) -> tuple[str, list[dict[str, Any]]]:
    if not isinstance(text, str) or "http" not in text.lower():
        return text, []
    changes: list[dict[str, Any]] = []

    def replace(match: re.Match[str]) -> str:
        token = match.group(0)
        trimmed = token.rstrip(TRAILING_PUNCT)
        suffix = token[len(trimmed):]
        new_url, trace = clean_url_with_trace(trimmed, ruleset)
        if trace["changed"] and new_url != trimmed:
            changes.append(
                {
                    "original": trimmed,
                    "cleaned": new_url,
                    "host": trace.get("host"),
                    "rule_id": trace.get("rule_id"),
                    "action": trace.get("action"),
                    "removed_params": trace.get("removed_params", []),
                }
            )
            return new_url + suffix
        return token

    new_text = URL_RE.sub(replace, text)
    return new_text, changes
