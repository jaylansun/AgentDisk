"""Offline AgentDisk preview with a live, native system menu."""

import sys
from pathlib import Path

import AppKit
import webview
from objc import super
from webview.platforms.cocoa import BrowserView

if __package__:
    from .chrome import WindowChrome
    from .statusbar import AgentDiskStatusBar
else:
    from chrome import WindowChrome
    from statusbar import AgentDiskStatusBar

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
DOCUMENT = ROOT / "UI" / "dist" / "index.html"
WINDOW_BUTTONS = (
    AppKit.NSWindowCloseButton,
    AppKit.NSWindowMiniaturizeButton,
    AppKit.NSWindowZoomButton,
)


class AgentDiskWindowDelegate(BrowserView.WindowDelegate):
    def windowShouldClose_(self, window):
        # Intercept only the red button and Cmd-W. pywebview also consults
        # events.closing for Cmd-Q and system logout, which must still work.
        if self.status.stays_open():
            AppKit.NSApplication.sharedApplication().hide_(self)
            return False
        return super().windowShouldClose_(window)


def configure_window(window):
    native = window.native
    native.setStyleMask_(native.styleMask() & ~AppKit.NSWindowStyleMaskTexturedBackground)
    native.setOpaque_(False)
    native.setBackgroundColor_(AppKit.NSColor.clearColor())
    native.setHasShadow_(True)
    native.setTitlebarSeparatorStyle_(AppKit.NSTitlebarSeparatorStyleNone)
    for kind in WINDOW_BUTTONS:
        native.standardWindowButton_(kind).setHidden_(False)
    window.status = AgentDiskStatusBar.alloc().init()
    window.status.install(native, window.preferences)
    window.delegate = AgentDiskWindowDelegate.alloc().init()
    window.delegate.status = window.status
    native.setDelegate_(window.delegate)
    window.chrome = WindowChrome.alloc().init()
    window.chrome.install(window)


def create_preview(*, focus=True, preferences=None):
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
        min_size=(760, 580), frameless=True,
        easy_drag=False, focus=focus,
    )
    window.preferences = preferences or AppKit.NSUserDefaults.alloc().initWithSuiteName_(
        "app.agentdisk.preview.menubar")
    window.events.before_show += configure_window
    return window


if __name__ == "__main__":
    preview = create_preview()
    try:
        webview.start(gui="cocoa")
    finally:
        # The WebKit responder can also stop the app run loop directly.
        if hasattr(preview, "status"):
            preview.status.ending_(None)
