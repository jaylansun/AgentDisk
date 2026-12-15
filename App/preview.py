"""Offline AgentDisk interface preview. No scan or file-management bridge."""

import sys
from pathlib import Path

import AppKit
import webview

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
DOCUMENT = ROOT / "UI" / "dist" / "index.html"
WINDOW_BUTTONS = (
    AppKit.NSWindowCloseButton,
    AppKit.NSWindowMiniaturizeButton,
    AppKit.NSWindowZoomButton,
)


def configure_window(window):
    # Keep full-size content, but use the real AppKit controls for window actions.
    native = window.native
    native.setHasShadow_(True)
    native.setTitlebarSeparatorStyle_(AppKit.NSTitlebarSeparatorStyleNone)
    for kind in WINDOW_BUTTONS:
        native.standardWindowButton_(kind).setHidden_(False)


def create_preview(*, focus=True):
    if not DOCUMENT.is_file():
        raise SystemExit("请先在项目目录运行 npm --prefix UI run build")
    page = DOCUMENT.read_text(encoding="utf-8")
    host = '<div id="agentdisk-app"'
    if page.count(host) != 1:
        raise ValueError("无法识别 AgentDisk 页面入口")
    page = page.replace(host, host + " data-desktop", 1)
    webview.settings["DRAG_REGION_DIRECT_TARGET_ONLY"] = True
    window = webview.create_window(
        "AgentDisk · 界面预览", html=page, width=1060, height=720,
        min_size=(760, 580), transparent=True, vibrancy=True, frameless=True,
        easy_drag=False, focus=focus,
    )
    window.events.before_show += configure_window
    return window


if __name__ == "__main__":
    create_preview()
    webview.start(gui="cocoa")
