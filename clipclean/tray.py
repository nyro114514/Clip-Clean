from __future__ import annotations

import pystray
from PIL import Image, ImageDraw


def make_icon_image(size: int = 64) -> Image.Image:
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    scale = size / 64.0
    draw.rounded_rectangle(
        (4 * scale, 6 * scale, 60 * scale, 58 * scale),
        radius=14 * scale,
        fill=(37, 99, 235, 255),
    )
    width = max(3, int(4 * scale))
    draw.rounded_rectangle(
        (13 * scale, 24 * scale, 36 * scale, 40 * scale),
        radius=8 * scale,
        outline=(255, 255, 255, 255),
        width=width,
    )
    draw.rounded_rectangle(
        (28 * scale, 24 * scale, 51 * scale, 40 * scale),
        radius=8 * scale,
        outline=(255, 255, 255, 255),
        width=width,
    )
    draw.line(
        (30 * scale, 32 * scale, 34 * scale, 32 * scale),
        fill=(37, 99, 235, 255),
        width=max(2, int(3 * scale)),
    )
    return image


def create_tray(controller) -> pystray.Icon:
    def action(name: str):
        def handler(icon, item):
            controller.post_action(name)

        return handler

    menu = pystray.Menu(
        pystray.MenuItem("打开面板", action("open_panel"), default=True),
        pystray.MenuItem(
            "自动修改",
            action("toggle_auto"),
            checked=lambda item: bool(controller.auto_enabled),
        ),
        pystray.MenuItem("立即清理当前剪贴板", action("manual_clean")),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("退出", action("quit")),
    )
    return pystray.Icon("ClipClean", make_icon_image(), "ClipClean 链接清理", menu)
