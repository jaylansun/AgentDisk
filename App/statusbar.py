"""Native AgentDisk menu bar. All AppKit work stays on the main run loop."""

import AppKit as NS
import objc

if __package__:
    from .chrome import symbol
    from .metrics import SystemMonitor
else:
    from chrome import symbol
    from metrics import SystemMonitor


METRICS = {
    "memory": ("内存占用率", "memorychip"),
    "used": ("已用内存", "chart.pie"),
    "cpu": ("CPU 使用率", "cpu"),
    "disk": ("磁盘可用空间", "internaldrive"),
    "both": ("同时显示内存和 CPU", "speedometer"),
}
INTERVALS = (1, 2, 5)
OPTIONS = ("showMenuBar", "keepRunning")
GIB = 1024 ** 3


def formatted(reading):
    ram = used = capacity = "—"
    if reading.used is not None and reading.total > 0:
        ram = f"{reading.used / reading.total:.0%}"
        used = f"{reading.used / GIB:.1f} GiB"
        capacity = f"{reading.used / GIB:.1f} / {reading.total / GIB:g} GiB"
    cpu = f"{reading.cpu:.0f}%" if reading.cpu is not None else "—"
    disk = f"{reading.disk_free / GIB:.1f} GiB" if reading.disk_free is not None else "—"
    # A figure space keeps single-digit CPU loads from pushing other items around.
    short_cpu = cpu.rjust(3, " ")
    titles = {
        "memory": f"内存 {ram}", "used": f"内存 {used}", "cpu": f"CPU {short_cpu}",
        "disk": f"剩余 {disk}", "both": f"内存 {ram}  CPU {short_cpu}",
    }
    details = {"memory": ram, "used": capacity, "cpu": cpu, "disk": disk}
    return titles, details


def action(menu, name, target, selector, key=""):
    item = menu.addItemWithTitle_action_keyEquivalent_(name, selector, key)
    item.setTarget_(target)
    return item


class AgentDiskStatusBar(NS.NSObject):
    @objc.python_method
    def install(self, window, defaults):
        self.window = window
        self.defaults = defaults
        defaults.registerDefaults_({"showMenuBar": True, "keepRunning": True})
        self.options = {key: bool(defaults.boolForKey_(key)) for key in OPTIONS}
        metric = defaults.stringForKey_("metric")
        self.metric = metric if metric in METRICS else "memory"
        seconds = defaults.integerForKey_("interval")
        self.interval = seconds if seconds in INTERVALS else 2
        self.item = self.timer = self.monitor = None
        center = NS.NSNotificationCenter.defaultCenter()
        center.addObserver_selector_name_object_(self, "ending:", NS.NSWindowWillCloseNotification, window)
        center.addObserver_selector_name_object_(self, "ending:", NS.NSApplicationWillTerminateNotification, None)
        NS.NSWorkspace.sharedWorkspace().notificationCenter().addObserver_selector_name_object_(
            self, "wake:", NS.NSWorkspaceDidWakeNotification, None)
        if self.options["showMenuBar"]:
            self.start()

    @objc.python_method
    def configure(self, options):
        if set(options) != set(OPTIONS) or not all(isinstance(v, bool) for v in options.values()):
            return
        for key, value in options.items():
            if self.options[key] != value:
                self.defaults.setBool_forKey_(value, key)
                self.options[key] = value
        if self.options["showMenuBar"] and self.item is None:
            self.start()
        elif not self.options["showMenuBar"]:
            self.stop()

    @objc.python_method
    def stays_open(self):
        return self.item is not None and self.item.isVisible() and self.options["keepRunning"]

    @objc.python_method
    def start(self):
        self.monitor = SystemMonitor()
        self.item = NS.NSStatusBar.systemStatusBar().statusItemWithLength_(NS.NSVariableStatusItemLength)
        button = self.item.button()
        size = NS.NSFont.menuBarFontOfSize_(0).pointSize()
        button.setFont_(NS.NSFont.monospacedDigitSystemFontOfSize_weight_(size, NS.NSFontWeightMedium))
        self.tracking = False
        self.build_menu()
        self.tick_(None)
        self.schedule()

    @objc.python_method
    def build_menu(self):
        menu = NS.NSMenu.alloc().initWithTitle_("AgentDisk")
        menu.setAutoenablesItems_(False)
        menu.setDelegate_(self)
        menu.addItem_(NS.NSMenuItem.sectionHeaderWithTitle_("AgentDisk · 选择菜单栏显示内容"))
        self.choices = {}
        for key, (title, image) in METRICS.items():
            item = action(menu, title, self, "selectMetric:")
            item.setRepresentedObject_(key)
            item.setImage_(symbol(image, 14))
            item.setState_(key == self.metric)
            self.choices[key] = item
        menu.addItem_(NS.NSMenuItem.separatorItem())
        self.speed = menu.addItemWithTitle_action_keyEquivalent_("", None, "")
        submenu = NS.NSMenu.alloc().initWithTitle_("刷新间隔")
        for seconds in INTERVALS:
            item = action(submenu, f"{seconds} 秒", self, "selectInterval:")
            item.setTag_(seconds)
        self.speed.setSubmenu_(submenu)
        action(menu, "打开 AgentDisk", self, "openWindow:", "o")
        menu.addItem_(NS.NSMenuItem.separatorItem())
        action(menu, "退出 AgentDisk", NS.NSApplication.sharedApplication(), "terminate:", "q")
        self.item.setMenu_(menu)

        paragraph = NS.NSMutableParagraphStyle.alloc().init()
        tab = NS.NSTextTab.alloc().initWithTextAlignment_location_options_(NS.NSTextAlignmentRight, 208, {})
        paragraph.setTabStops_([tab])
        self.row_style = {NS.NSParagraphStyleAttributeName: paragraph,
                          NS.NSFontAttributeName: NS.NSFont.menuFontOfSize_(0)}

    @objc.python_method
    def schedule(self):
        if self.timer is not None:
            self.timer.invalidate()
        self.speed.setTitle_(f"刷新间隔　{self.interval} 秒")
        for item in self.speed.submenu().itemArray():
            item.setState_(item.tag() == self.interval)
        self.timer = NS.NSTimer.timerWithTimeInterval_target_selector_userInfo_repeats_(
            self.interval, self, "tick:", None, True)
        self.timer.setTolerance_(self.interval / 10)
        NS.NSRunLoop.mainRunLoop().addTimer_forMode_(self.timer, NS.NSRunLoopCommonModes)

    def tick_(self, timer):
        self.reading = self.monitor.sample()
        self.render()

    @objc.python_method
    def render(self):
        titles, details = formatted(self.reading)
        button = self.item.button()
        title = titles[self.metric]
        if button.title() != title:
            button.setTitle_(title)
            button.setAccessibilityLabel_("AgentDisk，" + title)
        tooltip = (f"AgentDisk　内存 {details['used']}（{details['memory']}）\n"
                   f"CPU {details['cpu']}　磁盘可用 {details['disk']}")
        if button.toolTip() != tooltip:
            button.setToolTip_(tooltip)
        if self.tracking:
            for key, value in details.items():
                row = self.choices[key]
                label = METRICS[key][0]
                text = f"{label}\t{value}"
                previous = row.attributedTitle()
                if previous is None or previous.string() != text:
                    row.setAttributedTitle_(NS.NSAttributedString.alloc().initWithString_attributes_(
                        text, self.row_style))
                    row.setAccessibilityLabel_(f"{label} {value}")

    def menuWillOpen_(self, menu):
        self.tracking = True
        self.render()

    def menuDidClose_(self, menu):
        self.tracking = False

    def selectMetric_(self, sender):
        self.metric = sender.representedObject()
        self.defaults.setObject_forKey_(self.metric, "metric")
        for key, item in self.choices.items():
            item.setState_(key == self.metric)
        self.render()

    def selectInterval_(self, sender):
        self.interval = sender.tag()
        self.defaults.setInteger_forKey_(self.interval, "interval")
        self.schedule()

    def openWindow_(self, sender):
        app = NS.NSApplication.sharedApplication()
        app.unhide_(self)
        if self.window.isMiniaturized():
            self.window.deminiaturize_(self)
        self.window.makeKeyAndOrderFront_(self)
        app.activateIgnoringOtherApps_(True)

    def wake_(self, notification):
        if self.monitor is not None:
            self.monitor.previous = None
            self.tick_(None)

    @objc.python_method
    def stop(self):
        if self.timer is not None:
            self.timer.invalidate()
            self.timer = None
        if self.item is not None:
            NS.NSStatusBar.systemStatusBar().removeStatusItem_(self.item)
            self.item = None
        if self.monitor is not None:
            self.monitor.close()
            self.monitor = None

    def ending_(self, notification):
        self.stop()
        NS.NSNotificationCenter.defaultCenter().removeObserver_(self)
        NS.NSWorkspace.sharedWorkspace().notificationCenter().removeObserver_(self)
