"""Native navigation and toolbar. Only the document is a WKWebView."""

import json
import secrets
import time

import AppKit as NS
import objc

if __package__:
    from .artwork import app_icon, symbol
    from .materials import STRETCH, action_group, material_mode, sidebar_ink, sidebar_selection, surface
else:
    from artwork import app_icon, symbol
    from materials import STRETCH, action_group, material_mode, sidebar_ink, sidebar_selection, surface


PAGES = {
    "plan": ("空间清理", "paintbrush"),
    "disk": ("磁盘分析", "chart.pie"),
    "apps": ("应用卸载", "app.dashed"),
    "sessions": ("会话中心", "bubble.left.and.bubble.right"),
    "history": ("操作记录", "clock.arrow.circlepath"),
}
APPEARANCES = {"light": NS.NSAppearanceNameAqua, "dark": NS.NSAppearanceNameDarkAqua}
CHANNEL = "agentDiskChrome"
RECT = NS.NSMakeRect
TOP = NS.NSViewMinYMargin
RAIL_INSET = 22
SYMBOL_SLOT = 24
TITLE_GAP = 7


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
        self.active_ink = NS.NSColor.colorWithName_dynamicProvider_(None, sidebar_ink)
        self.state = dict(page="plan", count=0, modal=False, quick="",
                          scanning=False, opaque=False, theme="auto")
        self.grant = None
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
        button = NS.NSButton.buttonWithTitle_target_action_("" if icon else text, self, "clicked:")
        button.setFrame_(frame)
        button.setIdentifier_(key)
        button.setToolTip_(text)
        button.setAccessibilityLabel_(text)
        button.setBordered_(False)
        button.setFont_(NS.NSFont.systemFontOfSize_weight_(14, NS.NSFontWeightMedium))
        button.setButtonType_(NS.NSButtonTypeMomentaryChange)
        button.setImage_(symbol(image, slot=SYMBOL_SLOT, gap=0 if icon else TITLE_GAP))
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
                             RECT(29 if compact else width - 47, height - (79 if compact else 49), 30, 30),
                             icon=True)
        rail.addSubview_(toggle)
        if not compact:
            mark = NS.NSImageView.alloc().initWithFrame_(RECT(13, height - 96, 42, 42))
            mark.setImage_(app_icon())
            mark.setImageScaling_(NS.NSImageScaleProportionallyUpOrDown)
            mark.setAccessibilityElement_(False)
            mark.setAutoresizingMask_(TOP)
            rail.addSubview_(mark)
            rail.addSubview_(label("AgentDisk", 19, RECT(59, height - 90, 139, 26)))

        selection_width = 38 if compact else width - 24
        self.selection = sidebar_selection(RECT((width - selection_width) / 2, 0, selection_width, 38), self.mode)
        self.selection.setAutoresizingMask_(TOP)
        rail.addSubview_(self.selection)

        def row(y):
            return RECT(RAIL_INSET, y, width - 2 * RAIL_INSET, 38)

        y = height - (132 if compact else 149)
        for key, (text, image) in PAGES.items():
            rail.addSubview_(self.button(key, text, image, row(y), icon=compact))
            y -= 43
        self.badge = label("", 12, RECT(width - 65, self.buttons["plan"].frame().origin.y + 9, 42, 18), True)
        self.badge.setAlignment_(NS.NSTextAlignmentRight)
        rail.addSubview_(self.badge)
        settings = self.button("settings", "设置", "gearshape", row(14), icon=compact)
        settings.setAutoresizingMask_(0)
        settings.setKeyEquivalent_(",")
        rail.addSubview_(settings)
        self.sidebar = surface(rail, self.mode, sidebar=True)
        self.sidebar.setAutoresizingMask_(NS.NSViewHeightSizable)
        self.root.addSubview_(self.sidebar)

    @objc.python_method
    def build_actions(self, width, height):
        # The document toolbar is 68 pt tall, with a shared 24 pt right inset.
        group = NS.NSView.alloc().initWithFrame_(RECT(width - 180, height - 53, 156, 38))
        search = self.button("search", "搜索会话", "magnifyingglass", RECT(0, 0, 38, 38), icon=True)
        search.setKeyEquivalent_("f")
        scan = self.button("scan", "快速扫描", "viewfinder", RECT(48, 0, 108, 38), center=True)
        scan.setContentTintColor_(NS.NSColor.controlAccentColor())
        for button in (search, scan):
            group.addSubview_(surface(button, self.mode))
        self.actions = action_group(group, self.mode)
        self.actions.setAutoresizingMask_(NS.NSViewMinXMargin | TOP)
        self.root.addSubview_(self.actions)

        # The primary action is a real AppKit control. Its slot in the sticky
        # overview is 24 pt from the right, centered 130 pt below the titlebar.
        button = self.button("quick", "一键清理", "sparkles", RECT(width - 166, height - 151, 142, 42), center=True)
        button.setAutoresizingMask_(NS.NSViewMinXMargin | TOP)
        button.setWantsLayer_(True)
        button.layer().setCornerRadius_(21)
        button.layer().setBackgroundColor_(NS.NSColor.colorWithSRGBRed_green_blue_alpha_(0, .41, .86, 1).CGColor())
        button.setContentTintColor_(NS.NSColor.whiteColor())
        button.setAttributedTitle_(NS.NSAttributedString.alloc().initWithString_attributes_("一键清理", {
            NS.NSForegroundColorAttributeName: NS.NSColor.whiteColor(),
            NS.NSFontAttributeName: NS.NSFont.systemFontOfSize_weight_(15, NS.NSFontWeightSemibold),
        }))
        button.setToolTip_("仅将当前来源下的可重建缓存移入废纸篓，跳过占用或已变化的文件")
        self.root.addSubview_(button)

    @objc.python_method
    def refresh(self, *, rebuild=False):
        state = self.state
        mode = material_mode(state["opaque"], self.workspace)
        changed = self.mode != mode
        if changed or rebuild:
            self.mode = mode
            for view in (self.sidebar, self.actions, getattr(self, "buttons", {}).get("quick")):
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
            if key in PAGES:
                button.setAccessibilitySelected_(selected)
                color = self.active_ink if selected else NS.NSColor.labelColor()
                button.setContentTintColor_(color)
        quick = self.buttons["quick"]
        visible = self.ready and state["page"] == "plan" and bool(state["quick"]) and not state["modal"]
        quick.setHidden_(not visible)
        quick.setEnabled_(visible)
        self.badge.setHidden_(self.compact or not state["count"] or state["page"] == "plan")
        self.badge.setStringValue_(str(state["count"]) if state["count"] < 1000 else "999+")
        self.badge.setToolTip_("可一键清理的文件数")
        scan = self.buttons["scan"]
        whole = state["page"] == "disk"
        text = "取消扫描" if state["scanning"] else ("扫描整盘" if whole else "快速扫描")
        scan.setTitle_(text)
        scan.setAccessibilityLabel_(text)
        hint = "只读扫描启动磁盘上的本机文件" if whole else "只读扫描常用应用缓存、Agent 数据和所选目录"
        scan.setToolTip_("取消扫描，保留上次结果" if state["scanning"] else hint)
        scan.setImage_(symbol("xmark" if state["scanning"] else "viewfinder", slot=SYMBOL_SLOT, gap=TITLE_GAP))
        if self.selected != state["page"]:
            y = self.buttons[state["page"]].frame().origin.y
            animate = self.selected is not None and not self.workspace.accessibilityDisplayShouldReduceMotion()
            target = self.selection.animator() if animate else self.selection
            target.setFrameOrigin_((self.selection.frame().origin.x, y))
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
        if key == "quick":
            if (sender != self.buttons[key] or not sender.isEnabled() or sender.isHidden()
                    or self.state["page"] != "plan" or not self.state["quick"]):
                return
            if self.grant and self.grant[0] == self.state["quick"] and time.monotonic() < self.grant[2]:
                return
            nonce = secrets.token_hex(16)
            self.grant = (self.state["quick"], nonce, time.monotonic() + 3)
            self.send(dict(quickGrant=nonce, ticket=self.state["quick"]))
            return
        if key == "toggle":
            self.compact = not self.compact
            self.refresh(rebuild=True)
        else:
            self.window.makeFirstResponder_(self.web)
            self.send(key)

    @objc.python_method
    def redeem(self, ticket, nonce):
        grant, self.grant = self.grant, None
        return bool(grant and grant[0] == ticket and grant[1] == nonce and time.monotonic() < grant[2])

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
        if not all(isinstance(state[key], str) for key in ("page", "theme")):
            return
        if state["page"] not in PAGES or state["theme"] not in (*APPEARANCES, "auto"):
            return
        ticket = state["quick"]
        if not isinstance(ticket, str) or (ticket and (len(ticket) != 32 or not ticket.isalnum())):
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
