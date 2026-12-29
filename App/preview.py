"""DiskMori desktop application with a local WebKit document."""

import secrets
import sys
from pathlib import Path

if __name__ == "__main__" and sys.argv[1:] == ["--mcp"]:
    if __package__:
        from .mcp_server import serve
    else:
        from mcp_server import serve
    serve()
    raise SystemExit(0)

import AppKit
import webview
from objc import super
from webview.platforms.cocoa import BrowserView

if __package__:
    from .artwork import app_icon
    from .bridge import DataBridge
    from .chrome import WindowChrome
    from .statusbar import DiskMoriStatusBar
else:
    from artwork import app_icon
    from bridge import DataBridge
    from chrome import WindowChrome
    from statusbar import DiskMoriStatusBar

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
DOCUMENT = ROOT / "UI" / "dist" / "index.html"
WINDOW_BUTTONS = (
    AppKit.NSWindowCloseButton,
    AppKit.NSWindowMiniaturizeButton,
    AppKit.NSWindowZoomButton,
)


class DiskMoriWindowDelegate(BrowserView.WindowDelegate):
    def windowShouldClose_(self, window):
        # Intercept only the red button and Cmd-W. pywebview also consults
        # events.closing for Cmd-Q and system logout, which must still work.
        if self.status.stays_open():
            AppKit.NSApplication.sharedApplication().hide_(self)
            return False
        return super().windowShouldClose_(window)


def configure_window(window):
    AppKit.NSApplication.sharedApplication().setApplicationIconImage_(app_icon())
    native = window.native
    native.setStyleMask_(native.styleMask() & ~AppKit.NSWindowStyleMaskTexturedBackground)
    native.setOpaque_(False)
    native.setBackgroundColor_(AppKit.NSColor.clearColor())
    native.setHasShadow_(True)
    native.setTitlebarSeparatorStyle_(AppKit.NSTitlebarSeparatorStyleNone)
    for kind in WINDOW_BUTTONS:
        native.standardWindowButton_(kind).setHidden_(False)
    window.status = DiskMoriStatusBar.alloc().init()
    window.status.install(native, window.preferences)
    window.delegate = DiskMoriWindowDelegate.alloc().init()
    window.delegate.status = window.status
    native.setDelegate_(window.delegate)
    window.chrome = WindowChrome.alloc().init()
    window.chrome.install(window)
    window.data_bridge = DataBridge.alloc().init()
    window.data_bridge.install(window)


def create_preview(*, focus=True, preferences=None, data_home=None):
    if not DOCUMENT.is_file():
        raise SystemExit("请先在项目目录运行 npm --prefix UI run build")
    page = DOCUMENT.read_text(encoding="utf-8")
    host = '<div id="diskmori-app"'
    if page.count(host) != 1:
        raise ValueError("无法识别 DiskMori 页面入口")
    secret = secrets.token_hex(24)
    page = page.replace(host, host + f' data-desktop data-channel="{secret}"', 1)
    page = page.replace("<head>", """<head><meta http-equiv="Content-Security-Policy"
        content="default-src 'none'; img-src data:; script-src 'unsafe-inline'; style-src 'unsafe-inline';
                 base-uri 'none'; form-action 'none'; frame-src 'none'">""", 1)
    webview.settings["DRAG_REGION_DIRECT_TARGET_ONLY"] = True
    window = webview.create_window(
        "DiskMori", html=page, width=1060, height=720,
        min_size=(760, 580), frameless=True,
        easy_drag=False, focus=focus,
    )
    window.channel_secret = secret
    window.data_home = data_home
    # Reuse the original defaults suite so upgrades keep the user's menu and theme.
    window.preferences = preferences or AppKit.NSUserDefaults.alloc().initWithSuiteName_(
        "app.agentdisk.preview.menubar")
    window.events.before_show += configure_window
    return window


if __name__ == "__main__":
    preview = create_preview()
    try:
        webview.start(gui="cocoa")
    finally:
        if hasattr(preview, "data_bridge"):
            preview.data_bridge.closing_(None)
        # The WebKit responder can also stop the app run loop directly.
        if hasattr(preview, "status"):
            preview.status.ending_(None)
