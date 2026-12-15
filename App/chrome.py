"""Native navigation and toolbar. Only the document is a WKWebView."""

import json

import AppKit as NS
import objc

if __package__:
    from .materials import STRETCH, action_group, material_mode, surface
else:
    from materials import STRETCH, action_group, material_mode, surface


PAGES = {
    "overview": ("空间概览", "square.grid.2x2"),
    "disk": ("磁盘分析", "chart.pie"),
    "sessions": ("会话中心", "bubble.left.and.bubble.right"),
    "plan": ("清理计划", "paintbrush"),
    "history": ("操作记录", "clock.arrow.circlepath"),
}
SOURCES = {
    "codex": ("Codex", "terminal.fill"),
    "claude": ("Claude Code", "sun.max.fill"),
}
APPEARANCES = {"light": NS.NSAppearanceNameAqua, "dark": NS.NSAppearanceNameDarkAqua}
CHANNEL = "agentDiskChrome"
RECT = NS.NSMakeRect
TOP = NS.NSViewMinYMargin


def symbol(name, size=16):
    image = NS.NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None)
    config = NS.NSImageSymbolConfiguration.configurationWithPointSize_weight_(size, NS.NSFontWeightRegular)
    return image.imageWithSymbolConfiguration_(config)


def label(text, size, frame, secondary=False):
    field = NS.NSTextField.labelWithString_(text)
    field.setFrame_(frame)
    field.setAutoresizingMask_(TOP)
    field.setFont_(NS.NSFont.systemFontOfSize_weight_(size, NS.NSFontWeightSemibold))
    if secondary:
        field.setTextColor_(NS.NSColor.secondaryLabelColor())
    return field


class WindowChrome(NS.NSObject):
    @objc.python_method
    def install(self, window):
        self.window = window.native
        self.status = window.status
        self.root = self.window.contentView()
        # Attach the WKWebView before pywebview's navigation callback can
        # replace the whole NSWindow contentView with it.
        self.web = window.gui.BrowserView.instances[window.uid].webview
        self.web.setAutoresizingMask_(STRETCH)
        self.root.addSubview_(self.web)
        self.window.makeFirstResponder_(self.web)
        self.workspace = NS.NSWorkspace.sharedWorkspace()
        self.compact = False
        self.state = dict(page="overview", scope="all", count=0, modal=False,
                          scanning=False, opaque=False, theme="auto")
        self.sidebar = self.actions = self.mode = None
        self.ready = False
        self.refresh()
        self.web.configuration().userContentController().addScriptMessageHandler_name_(self, CHANNEL)
        self.workspace.notificationCenter().addObserver_selector_name_object_(
            self, "accessibilityChanged:", NS.NSWorkspaceAccessibilityDisplayOptionsDidChangeNotification, None)
        NS.NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            self, "windowClosing:", NS.NSWindowWillCloseNotification, self.window)

    def windowClosing_(self, notification):
        self.workspace.notificationCenter().removeObserver_(self)
        NS.NSNotificationCenter.defaultCenter().removeObserver_(self)
        self.web.configuration().userContentController().removeScriptMessageHandlerForName_(CHANNEL)

    def accessibilityChanged_(self, notification):
        self.refresh()

    @objc.python_method
    def button(self, key, text, image, frame, *, icon=False, center=False):
        button = NS.NSButton.buttonWithTitle_target_action_("" if icon else " " + text, self, "clicked:")
        button.setFrame_(frame)
        button.setIdentifier_(key)
        button.setToolTip_(text)
        button.setAccessibilityLabel_(text)
        button.setBordered_(False)
        button.setFont_(NS.NSFont.systemFontOfSize_weight_(14, NS.NSFontWeightMedium))
        button.setButtonType_(NS.NSButtonTypeMomentaryChange)
        button.setImage_(symbol(image))
        button.setImagePosition_(NS.NSImageOnly if icon else NS.NSImageLeading)
        button.setImageHugsTitle_(True)
        button.setAlignment_(NS.NSTextAlignmentCenter if center or icon else NS.NSTextAlignmentLeft)
        button.setAutoresizingMask_(TOP)
        self.buttons[key] = button
        return button

    @objc.python_method
    def build_sidebar(self, width, height):
        rail = NS.NSView.alloc().initWithFrame_(RECT(0, 0, width, height))
        compact = self.compact
        toggle = self.button("toggle", "展开侧栏" if compact else "收起侧栏", "sidebar.left",
                             RECT(29 if compact else width - 47, height - (79 if compact else 46), 30, 30),
                             icon=True)
        rail.addSubview_(toggle)
        if not compact:
            mark = NS.NSImageView.alloc().initWithFrame_(RECT(19, height - 92, 35, 35))
            mark.setImage_(symbol("square.3.layers.3d", 28))
            mark.setContentTintColor_(NS.NSColor.controlAccentColor())
            mark.setAutoresizingMask_(TOP)
            rail.addSubview_(mark)
            rail.addSubview_(label("AgentDisk", 19, RECT(59, height - 89, 139, 28)))

        self.selection = NS.NSBox.alloc().initWithFrame_(RECT(12, 0, width - 24, 38))
        self.selection.setBoxType_(NS.NSBoxCustom)
        self.selection.setBorderWidth_(0)
        self.selection.setCornerRadius_(14)
        self.selection.setFillColor_(NS.NSColor.quaternaryLabelColor())
        self.selection.setAutoresizingMask_(TOP)
        rail.addSubview_(self.selection)

        y = height - (132 if compact else 149)
        for key, (text, image) in PAGES.items():
            frame = RECT(23, y, width - 46, 38)
            rail.addSubview_(self.button(key, text, image, frame, icon=compact))
            y -= 43
        self.badge = label("", 12, RECT(width - 53, self.buttons["plan"].frame().origin.y + 10, 28, 18), True)
        self.badge.setAlignment_(NS.NSTextAlignmentRight)
        rail.addSubview_(self.badge)
        if not compact:
            rail.addSubview_(label("数据来源", 12, RECT(23, y - 4, 150, 18), True))
            y -= 47
        else:
            y -= 22
        for key, (text, image) in SOURCES.items():
            rail.addSubview_(self.button(key, text, image, RECT(23, y, width - 46, 38), icon=compact))
            y -= 43
        settings = self.button("settings", "外观设置", "gearshape", RECT(23, 14, width - 46, 38), icon=compact)
        settings.setAutoresizingMask_(0)
        settings.setKeyEquivalent_(",")
        rail.addSubview_(settings)
        self.sidebar = surface(rail, self.mode, sidebar=True)
        self.sidebar.setAutoresizingMask_(NS.NSViewHeightSizable)
        self.root.addSubview_(self.sidebar)

    @objc.python_method
    def build_actions(self, width, height):
        group = NS.NSView.alloc().initWithFrame_(RECT(width - 181, height - 55, 156, 38))
        search = self.button("search", "搜索会话", "magnifyingglass", RECT(0, 0, 38, 38), icon=True)
        search.setKeyEquivalent_("f")
        scan = self.button("scan", "快速扫描", "viewfinder", RECT(48, 0, 108, 38), center=True)
        scan.setContentTintColor_(NS.NSColor.controlAccentColor())
        for button in (search, scan):
            group.addSubview_(surface(button, self.mode))
        self.actions = action_group(group, self.mode)
        self.actions.setAutoresizingMask_(NS.NSViewMinXMargin | TOP)
        self.root.addSubview_(self.actions)

    @objc.python_method
    def refresh(self, *, rebuild=False):
        state = self.state
        mode = material_mode(state["opaque"], self.workspace)
        changed = self.mode != mode
        if changed or rebuild:
            self.mode = mode
            for view in (self.sidebar, self.actions):
                if view is not None:
                    view.removeFromSuperview()
            self.buttons = {}
            width, height = self.root.bounds().size
            rail = 88 if self.compact else 216
            self.web.setFrame_(RECT(rail, 0, width - rail, height))
            self.build_sidebar(rail, height)
            self.build_actions(width, height)
            self.selected = None

        self.actions.setHidden_(state["modal"])
        for key, button in self.buttons.items():
            button.setEnabled_(self.ready and not state["modal"])
            selected = key == state["page"]
            source = state["page"] == "sessions" and key == state["scope"] and key in SOURCES
            if key in PAGES or key in SOURCES:
                button.setAccessibilitySelected_(selected or source)
                color = NS.NSColor.controlAccentColor() if selected or source else NS.NSColor.labelColor()
                button.setContentTintColor_(color)
        self.badge.setHidden_(self.compact or not state["count"])
        self.badge.setStringValue_(str(state["count"]) if state["count"] < 1000 else "999+")
        scan = self.buttons["scan"]
        text = "取消扫描" if state["scanning"] else "快速扫描"
        scan.setTitle_(" " + text)
        scan.setAccessibilityLabel_(text)
        scan.setToolTip_("取消扫描，保留上次结果" if state["scanning"] else "只读扫描 Agent 数据和所选目录")
        scan.setImage_(symbol("xmark" if state["scanning"] else "viewfinder"))
        if self.selected != state["page"]:
            y = self.buttons[state["page"]].frame().origin.y
            animate = self.selected is not None and not self.workspace.accessibilityDisplayShouldReduceMotion()
            target = self.selection.animator() if animate else self.selection
            target.setFrameOrigin_((12, y))
            self.selected = state["page"]
        if changed and self.ready:
            self.send(mode)

    @objc.python_method
    def send(self, key):
        script = "window.dispatchEvent(new CustomEvent('agentdisk:chrome',{detail:" + json.dumps(key) + "}))"
        self.web.evaluateJavaScript_completionHandler_(script, None)

    def clicked_(self, sender):
        key = sender.identifier()
        if not self.ready or self.state["modal"] or key not in self.buttons:
            return
        if key == "toggle":
            self.compact = not self.compact
            self.refresh(rebuild=True)
        else:
            self.window.makeFirstResponder_(self.web)
            self.send(key)

    def userContentController_didReceiveScriptMessage_(self, controller, message):
        if message.name() != CHANNEL or not message.frameInfo().isMainFrame():
            return
        data = message.body()
        if not isinstance(data, NS.NSDictionary):
            return
        if "showMenuBar" in data:
            self.status.configure(dict(data))
            return
        if set(data) != self.state.keys():
            return
        state = dict(data)
        if not all(isinstance(state[key], str) for key in ("page", "scope", "theme")):
            return
        if state["page"] not in PAGES or state["theme"] not in (*APPEARANCES, "auto"):
            return
        if state["scope"] not in (*SOURCES, "all", "shared", "saved"):
            return
        # WKScriptMessage decodes JavaScript numbers as doubles on macOS.
        count = state["count"]
        if (isinstance(count, bool) or not isinstance(count, (int, float))
                or not 0 <= count < 10000 or count != int(count)):
            return
        state["count"] = int(count)
        if not all(isinstance(state[key], bool) for key in ("opaque", "modal", "scanning")):
            return
        theme_changed = state["theme"] != self.state["theme"]
        if theme_changed:
            appearance = APPEARANCES.get(state["theme"])
            self.window.setAppearance_(NS.NSAppearance.appearanceNamed_(appearance) if appearance else None)
        first = not self.ready
        self.ready = True
        self.state = state
        self.refresh(rebuild=theme_changed)
        if first:
            self.send(self.mode)
            self.send(self.status.options)
