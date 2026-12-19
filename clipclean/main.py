from __future__ import annotations

import ctypes
import json
import logging
import os
import queue
import sys
import threading
import time
import tkinter as tk
from collections import deque
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from clipclean import paths, startup
from clipclean.clipboard_win import ClipboardMonitor, read_clipboard_text, write_clipboard_text
from clipclean.config import load_config, update_config
from clipclean.maintenance import CleanupScheduler, run_cleanup
from clipclean.panel import Panel
from clipclean.rules.http_api import HttpApiServer, get_or_create_token
from clipclean.rules.matcher import clean_text
from clipclean.rules.service import RuleService
from clipclean.rules.store import RuleStore
from clipclean.tray import create_tray

log = logging.getLogger("clipclean")


def setup_logging() -> None:
    try:
        log_dir = paths.subdir("logs")
        root_logger = logging.getLogger()
        for handler in root_logger.handlers:
            if getattr(handler, "_clipclean", False):
                return
        handler = RotatingFileHandler(
            log_dir / "clipclean.log",
            maxBytes=5 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        handler._clipclean = True  # type: ignore[attr-defined]
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
        )
        root_logger.addHandler(handler)
        root_logger.setLevel(logging.INFO)
    except OSError:
        pass


def _acquire_single_instance():
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, False, "Local\\ClipCleanSingleton")
    if not handle:
        return None
    if kernel32.GetLastError() == 183:
        kernel32.CloseHandle(handle)
        return None
    return handle


def _short(text: str, limit: int = 44) -> str:
    if len(text) <= limit:
        return text
    half = max(4, (limit - 1) // 2)
    return text[:half] + "…" + text[-half:]


class AppController:
    def __init__(self, root: tk.Tk):
        paths.ensure_dirs()
        self.root = root
        self.config = load_config()
        self.service = RuleService(RuleStore())
        self.service.sync_guide_copy()
        get_or_create_token()
        self._ruleset = self.service.build_ruleset()
        self._ruleset_revision = self._ruleset.revision
        self.history: deque[dict[str, Any]] = deque(maxlen=10)
        self.events: queue.Queue[tuple[Any, ...]] = queue.Queue()
        self.auto_enabled = bool(self.config.get("auto_enabled", True))
        self._clip_lock = threading.Lock()
        self._last_written: str | None = None
        self._last_text: str | None = None
        self._stop = threading.Event()
        self._shutdown_done = False
        self.icon = None
        self.panel: Panel | None = None
        self.http_server: HttpApiServer | None = None
        self.http_error = ""
        self.monitor = ClipboardMonitor(self.handle_clipboard)
        self.scheduler = CleanupScheduler(lambda: self.config, initial_delay=5.0)
        self._reload_thread: threading.Thread | None = None

        startup.sync(bool(self.config.get("start_with_windows", True)))

        if self.config.get("http_api_enabled", True):
            try:
                port = int(self.config.get("http_port", 17321))
                self.http_server = HttpApiServer(self.service, port=port).start()
                log.info("HTTP API 已启动: %s", self.http_server.url)
            except OSError as exc:
                self.http_error = str(exc)
                log.warning("HTTP API 启动失败: %s", exc)

    def attach_ui(self, panel: Panel, icon) -> None:
        self.panel = panel
        self.icon = icon

    def post_action(self, name: str) -> None:
        self.events.put(("action", name))

    def start_services(self) -> None:
        try:
            self.monitor.start()
            log.info("剪贴板监听已启动")
        except Exception as exc:
            log.error("剪贴板监听启动失败: %s", exc)
        self.scheduler.start()
        self._reload_thread = threading.Thread(
            target=self._reload_loop, name="ClipCleanRulesReload", daemon=True
        )
        self._reload_thread.start()

    def _reload_loop(self) -> None:
        while not self._stop.wait(1.0):
            try:
                current = self.service.store.get_revision()
                if current != self._ruleset_revision:
                    new_ruleset = self.service.build_ruleset()
                    self._ruleset = new_ruleset
                    self._ruleset_revision = current
                    self.events.put(("rules_reloaded", new_ruleset.rules_count))
            except Exception as exc:
                log.warning("规则热重载失败: %s", exc)

    def handle_clipboard(self) -> None:
        with self._clip_lock:
            text = read_clipboard_text()
            if text is None:
                return
            if self._last_written is not None and text == self._last_written:
                self._last_written = None
                self._last_text = text
                return
            if text == self._last_text:
                return
            self._last_text = text
            if not self.auto_enabled:
                return
            new_text, changes = clean_text(text, self._ruleset)
            if not changes or new_text == text:
                return
            self._last_written = new_text
            ok = write_clipboard_text(new_text)
            if not ok:
                self._last_written = None
                log.warning("写回剪贴板失败")
                return
            self._last_text = new_text
            timestamp = time.time()
            for change in changes:
                self.history.appendleft(
                    {
                        "original": change["original"],
                        "cleaned": change["cleaned"],
                        "rule_id": change.get("rule_id"),
                        "ts": timestamp,
                    }
                )
            self.events.put(("rewritten", changes, new_text))

    def _notify_rewrite(self, changes: list[dict[str, Any]]) -> None:
        if not self.config.get("notify_on_rewrite", True) or self.icon is None:
            return
        first = changes[0]
        message = f"已清理：{_short(first['original'], 36)} → {_short(first['cleaned'], 36)}"
        if len(changes) > 1:
            message += f"（共 {len(changes)} 处）"
        try:
            self.icon.notify(message, "ClipClean")
        except Exception as exc:
            log.warning("托盘通知失败: %s", exc)

    def poll_events(self) -> None:
        try:
            while True:
                event = self.events.get_nowait()
                kind = event[0]
                if kind == "action":
                    self._handle_action(event[1])
                elif kind == "rewritten":
                    if self.panel:
                        self.panel.refresh_if_visible()
                    self._notify_rewrite(event[1])
                elif kind == "rules_reloaded":
                    log.info("规则已热重载: revision=%s rules=%s", self._ruleset_revision, event[1])
                    if self.panel:
                        self.panel.refresh_if_visible()
                elif kind == "state_changed":
                    if self.icon is not None:
                        try:
                            self.icon.update_menu()
                        except Exception:
                            pass
                    if self.panel:
                        self.panel.refresh_if_visible()
                elif kind == "quit":
                    self.request_quit()
        except queue.Empty:
            pass
        except Exception as exc:
            log.warning("事件处理失败: %s", exc)
        if not self._stop.is_set():
            self.root.after(100, self.poll_events)

    def _handle_action(self, name: str) -> None:
        if name == "open_panel":
            if self.panel:
                self.panel.toggle()
        elif name == "toggle_auto":
            self.toggle_auto()
        elif name == "manual_clean":
            result = self.manual_clean()
            if self.panel and self.panel.visible:
                self.panel.flash(result.get("message", ""))
                self.panel.refresh_if_visible()
        elif name == "quit":
            self.request_quit()

    def toggle_auto(self) -> bool:
        self.auto_enabled = not self.auto_enabled
        self.config = update_config({"auto_enabled": self.auto_enabled})
        self.events.put(("state_changed",))
        log.info("自动修改已切换为 %s", self.auto_enabled)
        return self.auto_enabled

    def manual_clean(self) -> dict[str, Any]:
        with self._clip_lock:
            text = read_clipboard_text()
            if not text or not text.strip():
                return {"ok": True, "changed": False, "message": "剪贴板没有文本内容"}
            new_text, changes = clean_text(text, self._ruleset)
            if not changes or new_text == text:
                return {"ok": True, "changed": False, "message": "剪贴板没有可清理的链接"}
            self._last_written = new_text
            if not write_clipboard_text(new_text):
                self._last_written = None
                return {"ok": False, "changed": False, "message": "写回剪贴板失败"}
            self._last_text = new_text
            timestamp = time.time()
            for change in changes:
                self.history.appendleft(
                    {
                        "original": change["original"],
                        "cleaned": change["cleaned"],
                        "rule_id": change.get("rule_id"),
                        "ts": timestamp,
                    }
                )
            if self.config.get("notify_on_rewrite", True):
                self._notify_rewrite(changes)
            return {
                "ok": True,
                "changed": True,
                "message": f"已清理 {len(changes)} 个链接",
            }

    def copy_text(self, text: str) -> bool:
        with self._clip_lock:
            self._last_written = text
            if write_clipboard_text(text):
                self._last_text = text
                return True
            self._last_written = None
            return False

    def cleanup_now(self) -> dict[str, Any]:
        try:
            return run_cleanup(config=self.config, dry_run=False)
        except Exception as exc:
            log.warning("清理失败: %s", exc)
            return {"ok": False, "removed_count": 0, "freed_bytes": 0, "errors": [{"error": str(exc)}]}

    def api_info_text(self) -> str:
        if self.http_server:
            return f"API：{self.http_server.url}（Token 见 data/api_token.txt）"
        if self.http_error:
            return f"API 未启动：{self.http_error}"
        return "API 已关闭"

    def copy_api_info(self) -> None:
        token = get_or_create_token()
        url = self.http_server.url if self.http_server else f"http://127.0.0.1:{self.config.get('http_port', 17321)}"
        payload = json.dumps({"url": url, "token": token}, ensure_ascii=False)
        self.copy_text(payload)

    def open_data_dir(self) -> None:
        try:
            os.startfile(str(paths.data_dir()))
        except OSError as exc:
            log.warning("打开数据目录失败: %s", exc)

    def open_guide(self) -> None:
        try:
            self.service.sync_guide_copy()
            os.startfile(str(paths.guide_path()))
        except OSError as exc:
            log.warning("打开 AI 指南失败: %s", exc)

    def set_startup(self, enabled: bool) -> None:
        self.config = update_config({"start_with_windows": bool(enabled)})
        startup.set_enabled(bool(enabled))
        log.info("开机自启已设置为 %s", enabled)

    def set_notify(self, enabled: bool) -> None:
        self.config = update_config({"notify_on_rewrite": bool(enabled)})

    def request_quit(self) -> None:
        self._stop.set()
        self.shutdown()
        try:
            self.root.quit()
        except tk.TclError:
            pass

    def shutdown(self) -> None:
        if self._shutdown_done:
            return
        self._shutdown_done = True
        self._stop.set()
        try:
            self.monitor.stop()
        except Exception:
            pass
        try:
            self.scheduler.stop()
        except Exception:
            pass
        if self.http_server:
            try:
                self.http_server.stop()
            except Exception:
                pass
        if self.icon is not None:
            try:
                self.icon.stop()
            except Exception:
                pass
        log.info("ClipClean 已退出")


def main() -> int:
    mutex = _acquire_single_instance()
    if mutex is None:
        return 0
    setup_logging()
    log.info("ClipClean 启动 (app_dir=%s data_dir=%s)", paths.app_dir(), paths.data_dir())
    root = tk.Tk()
    root.withdraw()
    controller = AppController(root)
    panel = Panel(controller)
    icon = create_tray(controller)
    controller.attach_ui(panel, icon)

    def run_tray() -> None:
        try:
            icon.run()
        except Exception as exc:
            log.error("托盘线程异常: %s", exc)

    tray_thread = threading.Thread(target=run_tray, name="ClipCleanTray", daemon=True)
    tray_thread.start()
    controller.start_services()
    root.after(100, controller.poll_events)
    try:
        root.mainloop()
    finally:
        controller.shutdown()
        try:
            root.destroy()
        except tk.TclError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
