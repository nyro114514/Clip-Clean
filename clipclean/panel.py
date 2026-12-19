from __future__ import annotations

import tkinter as tk
from typing import Any

from . import paths
from .maintenance import cache_usage_bytes, read_status

FONT = "Microsoft YaHei UI"
BG = "#ffffff"
BORDER = "#d0d7de"
TEXT = "#1f2328"
MUTED = "#656d76"
ACCENT = "#2563eb"
ACCENT_ACTIVE = "#1d4ed8"
SOFT = "#f3f4f6"


def _format_bytes(value: int) -> str:
    size = float(value)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{value} B"


def _shorten(text: str, limit: int = 46) -> str:
    if len(text) <= limit:
        return text
    half = max(4, (limit - 1) // 2)
    return text[:half] + "…" + text[-half:]


class Panel:
    def __init__(self, controller):
        self.controller = controller
        self.root = controller.root
        self.window: tk.Toplevel | None = None
        self._visible = False
        self._switch: tk.Canvas | None = None
        self._status_label: tk.Label | None = None
        self._flash_label: tk.Label | None = None
        self._history_box: tk.Frame | None = None
        self._settings_frame: tk.Frame | None = None
        self._history_toggle: tk.Label | None = None
        self._history_expanded = False
        self._history_canvas: tk.Canvas | None = None
        self._history_inner: tk.Frame | None = None
        self._stats_label: tk.Label | None = None
        self._usage_label: tk.Label | None = None
        self._data_label: tk.Label | None = None
        self._startup_var: tk.BooleanVar | None = None
        self._notify_var: tk.BooleanVar | None = None
        self._width = 420
        self._flash_after_id: str | None = None
        self._drag_offset: tuple[int, int] | None = None

    @property
    def visible(self) -> bool:
        return self._visible

    def toggle(self) -> None:
        if self._visible:
            self.hide()
        else:
            self.show()

    def _build(self) -> None:
        win = tk.Toplevel(self.root)
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=BORDER)
        self.window = win

        outer = tk.Frame(win, bg=BORDER, padx=1, pady=1)
        outer.pack(fill="both", expand=True)
        body = tk.Frame(outer, bg=BG, padx=14, pady=12)
        body.pack(fill="both", expand=True)

        header = tk.Frame(body, bg=BG)
        header.pack(fill="x")
        title_label = tk.Label(
            header, text="ClipClean", bg=BG, fg=TEXT, font=(FONT, 13, "bold")
        )
        title_label.pack(side="left")
        self._status_label = tk.Label(
            header, text="已开启", bg="#dcfce7", fg="#15803d", font=(FONT, 8), padx=8, pady=2
        )
        self._status_label.pack(side="left", padx=(8, 0))
        close_btn = tk.Label(header, text="×", bg=BG, fg=MUTED, font=(FONT, 14), cursor="hand2")
        close_btn.pack(side="right")
        close_btn.bind("<Button-1>", lambda _e: self.hide())
        for widget in (header, title_label, self._status_label):
            widget.bind("<ButtonPress-1>", self._start_drag)
            widget.bind("<B1-Motion>", self._on_drag)
            widget.bind("<ButtonRelease-1>", self._end_drag)

        toggle_row = tk.Frame(body, bg=BG)
        toggle_row.pack(fill="x", pady=(12, 4))
        tk.Label(
            toggle_row, text="自动清理剪贴板链接", bg=BG, fg=TEXT, font=(FONT, 10)
        ).pack(side="left")
        self._switch = tk.Canvas(
            toggle_row, width=46, height=24, bg=BG, highlightthickness=0, cursor="hand2"
        )
        self._switch.pack(side="right")
        self._switch.bind("<Button-1>", lambda _e: self._on_toggle())

        manual_btn = tk.Button(
            body,
            text="立即清理当前剪贴板",
            command=self._on_manual,
            bg=ACCENT,
            fg="#ffffff",
            activebackground=ACCENT_ACTIVE,
            activeforeground="#ffffff",
            relief="flat",
            bd=0,
            pady=7,
            cursor="hand2",
            font=(FONT, 10),
        )
        manual_btn.pack(fill="x", pady=(10, 4))

        self._flash_label = tk.Label(
            body, text="", bg=BG, fg=MUTED, font=(FONT, 8), anchor="w", height=1
        )
        self._flash_label.pack(fill="x")

        history_header = tk.Frame(body, bg=BG)
        history_header.pack(fill="x", pady=(8, 4))
        history_title = tk.Label(
            history_header, text="最近改写", bg=BG, fg=TEXT, font=(FONT, 9, "bold"), anchor="w", cursor="hand2"
        )
        history_title.pack(side="left")
        history_title.bind("<Button-1>", lambda _e: self._toggle_history())
        self._history_toggle = tk.Label(
            history_header, text="", bg=BG, fg=ACCENT, font=(FONT, 8), cursor="hand2"
        )
        self._history_toggle.pack(side="right")
        self._history_toggle.bind("<Button-1>", lambda _e: self._toggle_history())
        self._history_box = tk.Frame(body, bg=BG)
        self._history_box.pack(fill="x")

        settings = tk.Frame(body, bg=BG)
        settings.pack(fill="x", pady=(8, 0))
        self._settings_frame = settings
        self._startup_var = tk.BooleanVar(value=True)
        self._notify_var = tk.BooleanVar(value=True)
        tk.Checkbutton(
            settings,
            text="开机自启",
            variable=self._startup_var,
            command=self._on_startup,
            bg=BG,
            fg=TEXT,
            activebackground=BG,
            selectcolor=BG,
            highlightthickness=0,
            bd=0,
            font=(FONT, 9),
            cursor="hand2",
        ).pack(side="left")
        tk.Checkbutton(
            settings,
            text="改写后托盘提示",
            variable=self._notify_var,
            command=self._on_notify,
            bg=BG,
            fg=TEXT,
            activebackground=BG,
            selectcolor=BG,
            highlightthickness=0,
            bd=0,
            font=(FONT, 9),
            cursor="hand2",
        ).pack(side="left", padx=(12, 0))

        tk.Frame(body, bg="#e5e7eb", height=1).pack(fill="x", pady=(12, 10))

        tk.Label(
            body, text="数据与规则", bg=BG, fg=TEXT, font=(FONT, 9, "bold"), anchor="w"
        ).pack(fill="x")
        self._stats_label = tk.Label(
            body, text="", bg=BG, fg=MUTED, font=(FONT, 8), anchor="w"
        )
        self._stats_label.pack(fill="x", pady=(3, 0))
        self._usage_label = tk.Label(
            body, text="", bg=BG, fg=MUTED, font=(FONT, 8), anchor="w", justify="left"
        )
        self._usage_label.pack(fill="x", pady=(2, 0))
        self._data_label = tk.Label(
            body,
            text="",
            bg=BG,
            fg=MUTED,
            font=(FONT, 8),
            anchor="w",
            justify="left",
            wraplength=self._width - 32,
        )
        self._data_label.pack(fill="x", pady=(2, 6))

        btn_row1 = tk.Frame(body, bg=BG)
        btn_row1.pack(fill="x", pady=(2, 0))
        self._small_button(btn_row1, "打开数据目录", self.controller.open_data_dir)
        self._small_button(btn_row1, "清理缓存", self._on_cleanup)
        btn_row2 = tk.Frame(body, bg=BG)
        btn_row2.pack(fill="x", pady=(4, 0))
        self._small_button(btn_row2, "复制 API 信息", self._on_copy_api)
        self._small_button(btn_row2, "AI 指南", self.controller.open_guide)

        win.bind("<Escape>", lambda _e: self.hide())
        win.bind("<FocusOut>", self._on_focus_out)

    def _small_button(self, parent: tk.Frame, text: str, command) -> None:
        tk.Button(
            parent,
            text=text,
            command=command,
            bg=SOFT,
            fg=TEXT,
            activebackground="#e5e7eb",
            activeforeground=TEXT,
            relief="flat",
            bd=0,
            padx=8,
            pady=4,
            cursor="hand2",
            font=(FONT, 8),
        ).pack(side="left", padx=(0, 6))

    def _draw_switch(self) -> None:
        if not self._switch:
            return
        canvas = self._switch
        canvas.delete("all")
        enabled = bool(self.controller.auto_enabled)
        fill = ACCENT if enabled else "#cbd5e1"
        canvas.create_oval(1, 1, 23, 23, fill=fill, outline=fill)
        canvas.create_oval(23, 1, 45, 23, fill=fill, outline=fill)
        canvas.create_rectangle(12, 1, 34, 23, fill=fill, outline=fill)
        knob_x = 34 if enabled else 12
        canvas.create_oval(knob_x - 9, 3, knob_x + 9, 21, fill="#ffffff", outline="#d1d5db")

    def _toggle_history(self) -> None:
        if not self.controller.history:
            return
        self._history_expanded = not self._history_expanded
        self._refresh()

    def _rebuild_history(self) -> None:
        if not self._history_box:
            return
        parent = self._history_box.master
        self._history_box.destroy()
        box = tk.Frame(parent, bg=BG)
        box.pack(fill="x", before=self._settings_frame)
        self._history_box = box
        self._history_canvas = None
        self._history_inner = None
        history = list(self.controller.history)
        if not history:
            if self._history_toggle:
                self._history_toggle.configure(text="")
            tk.Label(
                box,
                text="暂无改写记录",
                bg=BG,
                fg=MUTED,
                font=(FONT, 8),
                anchor="w",
            ).pack(fill="x")
            return
        if self._history_toggle:
            if self._history_expanded:
                self._history_toggle.configure(text="收起 ▲")
            else:
                self._history_toggle.configure(text=f"展开 ({len(history)}) ▼")
        if not self._history_expanded:
            return

        canvas = tk.Canvas(box, bg=BG, highlightthickness=0, height=180)
        scrollbar = tk.Scrollbar(box, orient="vertical", command=canvas.yview)
        inner = tk.Frame(canvas, bg=BG)
        window_id = canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        self._history_canvas = canvas
        self._history_inner = inner

        def on_canvas_configure(event) -> None:
            canvas.itemconfigure(window_id, width=event.width)

        canvas.bind("<Configure>", on_canvas_configure)

        for entry in history:
            row = tk.Frame(inner, bg=BG, cursor="hand2")
            original = _shorten(entry["original"])
            cleaned = _shorten(entry["cleaned"])
            l1 = tk.Label(
                row, text=original, bg=BG, fg=MUTED, font=(FONT, 8), anchor="w"
            )
            l1.pack(fill="x")
            l2 = tk.Label(
                row, text="→ " + cleaned, bg=BG, fg=ACCENT, font=(FONT, 8), anchor="w"
            )
            l2.pack(fill="x")
            for widget in (row, l1, l2):
                widget.bind(
                    "<Button-1>",
                    lambda _e, text=entry["cleaned"]: self._copy_clean(text),
                )
                widget.bind("<MouseWheel>", self._on_history_wheel)
            row.pack(fill="x", padx=(0, 6), pady=(0, 4))

        inner.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        inner.bind("<MouseWheel>", self._on_history_wheel)
        canvas.bind("<MouseWheel>", self._on_history_wheel)
        inner.update_idletasks()
        content_height = inner.winfo_reqheight()
        canvas.configure(height=min(content_height, 180))
        if content_height > 180:
            scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)

    def _on_history_wheel(self, event) -> None:
        canvas = self._history_canvas
        if canvas is None:
            return
        canvas.yview_scroll(int(-event.delta / 120), "units")

    def _refresh(self) -> None:
        if not self.window:
            return
        self._draw_switch()
        if self._status_label:
            if self.controller.auto_enabled:
                self._status_label.configure(text="已开启", bg="#dcfce7", fg="#15803d")
            else:
                self._status_label.configure(text="已关闭", bg="#e5e7eb", fg="#4b5563")
        if self._startup_var:
            self._startup_var.set(bool(self.controller.config.get("start_with_windows", True)))
        if self._notify_var:
            self._notify_var.set(bool(self.controller.config.get("notify_on_rewrite", True)))
        self._rebuild_history()
        try:
            stats = self.controller.service.stats()
            if self._stats_label:
                self._stats_label.configure(
                    text=(
                        f"规则 {stats['effective_rules']}（启用 {stats['enabled_rules']}）"
                        f" · 站点索引 {stats['hosts']} · 跟踪参数 {stats['enabled_params']}"
                    )
                )
            status = read_status()
            usage = _format_bytes(cache_usage_bytes())
            last = status.get("last_cleanup") or "无"
            if self._usage_label:
                self._usage_label.configure(
                    text=f"缓存/日志/备份占用 {usage} · 上次清理 {last}"
                )
            if self._data_label:
                api = self.controller.api_info_text()
                self._data_label.configure(
                    text=f"数据目录：{paths.data_dir()}\n{api}"
                )
        except Exception as exc:
            if self._stats_label:
                self._stats_label.configure(text=f"读取状态失败: {exc}")
        self.window.update_idletasks()
        requested = self.window.winfo_reqheight() + 4
        screen_h = self.window.winfo_screenheight()
        height = max(200, min(requested, screen_h - 40, 760))
        self._height = height
        self.window.geometry(f"{self._width}x{height}")

    def show(self) -> None:
        if self.window is None:
            self._build()
        self._refresh()
        self.window.deiconify()
        self.window.update_idletasks()
        px, py = self.window.winfo_pointerxy()
        screen_w = self.window.winfo_screenwidth()
        screen_h = self.window.winfo_screenheight()
        x = min(max(10, px - self._width // 2), max(10, screen_w - self._width - 10))
        y = py + 14
        if y + self._height > screen_h - 10:
            y = max(10, py - self._height - 14)
        self.window.geometry(f"{self._width}x{self._height}+{x}+{y}")
        self.window.lift()
        self.window.attributes("-topmost", True)
        try:
            self.window.focus_force()
        except tk.TclError:
            pass
        self._visible = True

    def hide(self) -> None:
        if self.window is not None:
            self.window.withdraw()
        self._visible = False

    def _start_drag(self, event) -> None:
        if not self.window:
            return
        self._drag_offset = (
            event.x_root - self.window.winfo_rootx(),
            event.y_root - self.window.winfo_rooty(),
        )

    def _on_drag(self, event) -> None:
        if not self.window or self._drag_offset is None:
            return
        offset_x, offset_y = self._drag_offset
        x = event.x_root - offset_x
        y = event.y_root - offset_y
        screen_w = self.window.winfo_screenwidth()
        screen_h = self.window.winfo_screenheight()
        x = min(max(-(self._width - 80), x), screen_w - 80)
        y = min(max(0, y), screen_h - 40)
        self.window.geometry(f"+{x}+{y}")

    def _end_drag(self, _event) -> None:
        self._drag_offset = None

    def _on_focus_out(self, _event) -> None:
        if self.window:
            self.window.after(150, self._maybe_hide)

    def _maybe_hide(self) -> None:
        if not self._visible or not self.window:
            return
        try:
            wx = self.window.winfo_rootx()
            wy = self.window.winfo_rooty()
            ww = self.window.winfo_width()
            wh = self.window.winfo_height()
            px, py = self.window.winfo_pointerxy()
            inside = wx <= px <= wx + ww and wy <= py <= wy + wh
            focused = self.window.focus_get()
        except tk.TclError:
            return
        if not inside and focused is None:
            self.hide()

    def flash(self, message: str) -> None:
        if not self._flash_label:
            return
        self._flash_label.configure(text=message)
        if self._flash_after_id:
            try:
                self.window.after_cancel(self._flash_after_id)
            except Exception:
                pass
        if self.window:
            self._flash_after_id = self.window.after(4000, lambda: self._clear_flash())

    def _clear_flash(self) -> None:
        if self._flash_label:
            self._flash_label.configure(text="")
        self._flash_after_id = None

    def _on_toggle(self) -> None:
        self.controller.toggle_auto()
        self._refresh()

    def _on_manual(self) -> None:
        result = self.controller.manual_clean()
        self.flash(result.get("message", ""))
        self._refresh()

    def _on_cleanup(self) -> None:
        report = self.controller.cleanup_now()
        if report.get("ok"):
            self.flash(
                f"已清理 {report.get('removed_count', 0)} 个文件，"
                f"释放 {_format_bytes(report.get('freed_bytes', 0))}"
            )
        else:
            self.flash(f"清理完成（有 {len(report.get('errors', []))} 个错误）")
        self._refresh()

    def _on_copy_api(self) -> None:
        self.controller.copy_api_info()
        self.flash("已复制 API 地址与 Token")

    def _on_startup(self) -> None:
        if self._startup_var is not None:
            self.controller.set_startup(bool(self._startup_var.get()))

    def _on_notify(self) -> None:
        if self._notify_var is not None:
            self.controller.set_notify(bool(self._notify_var.get()))

    def _copy_clean(self, text: str) -> None:
        self.controller.copy_text(text)
        self.flash("已复制干净链接")

    def refresh_if_visible(self) -> None:
        if self._visible:
            self._refresh()
