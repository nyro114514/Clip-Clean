from __future__ import annotations

import ctypes
import os
import threading
import time
from typing import Callable

import pywintypes
import win32api
import win32clipboard
import win32con
import win32gui

WM_CLIPBOARDUPDATE = 0x031D
_user32 = ctypes.windll.user32


def read_clipboard_text(retries: int = 5, delay: float = 0.05) -> str | None:
    for _ in range(retries):
        opened = False
        try:
            win32clipboard.OpenClipboard()
            opened = True
            if not win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                return None
            data = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
            return data if isinstance(data, str) else None
        except pywintypes.error:
            time.sleep(delay)
        finally:
            if opened:
                try:
                    win32clipboard.CloseClipboard()
                except pywintypes.error:
                    pass
    return None


def write_clipboard_text(text: str, retries: int = 5, delay: float = 0.05) -> bool:
    for _ in range(retries):
        opened = False
        try:
            win32clipboard.OpenClipboard()
            opened = True
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, text)
            return True
        except pywintypes.error:
            time.sleep(delay)
        finally:
            if opened:
                try:
                    win32clipboard.CloseClipboard()
                except pywintypes.error:
                    pass
    return False


class ClipboardMonitor:
    def __init__(self, on_change: Callable[[], None]):
        self.on_change = on_change
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._hwnd: int | None = None
        self._error: BaseException | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="ClipCleanClipboard", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=5)
        if self._error is not None:
            raise RuntimeError(f"剪贴板监听启动失败: {self._error}")

    def _run(self) -> None:
        try:
            class_name = f"ClipCleanClipboardListener_{os.getpid()}_{id(self)}_{time.time_ns()}"
            wc = win32gui.WNDCLASS()
            wc.lpszClassName = class_name
            wc.lpfnWndProc = self._wnd_proc
            atom = win32gui.RegisterClass(wc)
            hwnd = win32gui.CreateWindow(
                atom,
                "ClipClean",
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                win32api.GetModuleHandle(None),
                None,
            )
            self._hwnd = hwnd
            if not _user32.AddClipboardFormatListener(hwnd):
                raise ctypes.WinError()
            self._ready.set()
            win32gui.PumpMessages()
        except BaseException as exc:
            self._error = exc
            self._ready.set()
        finally:
            hwnd = self._hwnd
            if hwnd:
                try:
                    _user32.RemoveClipboardFormatListener(hwnd)
                except Exception:
                    pass
                try:
                    win32gui.DestroyWindow(hwnd)
                except Exception:
                    pass
                self._hwnd = None

    def _wnd_proc(self, hwnd: int, msg: int, wparam: int, lparam: int) -> int:
        if msg == WM_CLIPBOARDUPDATE:
            try:
                self.on_change()
            except Exception:
                pass
            return 0
        if msg == win32con.WM_CLOSE:
            win32gui.PostQuitMessage(0)
            return 0
        return win32gui.DefWindowProc(hwnd, msg, wparam, lparam)

    def stop(self) -> None:
        hwnd = self._hwnd
        if hwnd:
            try:
                win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
            except Exception:
                pass
        if self._thread:
            self._thread.join(timeout=3)
            self._thread = None
