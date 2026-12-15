"""Native AgentDisk menu bar. All AppKit work stays on the main run loop."""

from collections import deque
from time import strftime

import AppKit as NS
import objc

if __package__:
    from .chrome import symbol
    from .gauges import AgentDiskSummary, SAMPLES, SUMMARY_SIZE, bar_image, bar_parts, capacity, disk_detail, percent
    from .metrics import SystemMonitor
else:
    from chrome import symbol
    from gauges import AgentDiskSummary, SAMPLES, SUMMARY_SIZE, bar_image, bar_parts, capacity, disk_detail, percent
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


def formatted(reading):
    ram = percent(reading.memory_fraction)
    used = capacity(reading.used)
    cpu = f"{reading.cpu:.0f}%" if reading.cpu is not None else "—"
    disk = disk_detail(reading)
    titles = {
        "memory": f"内存 {ram}", "used": f"已用内存 {used}", "cpu": f"CPU {cpu}",
        "disk": f"磁盘可用 {disk}", "both": f"内存 {ram}，CPU {cpu}",
    }
    details = {"memory": ram, "used": capacity(reading.used, reading.total), "cpu": cpu, "disk": disk}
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
        self.compact = bool(defaults.boolForKey_("chartsOnly"))
        self.history = deque(maxlen=SAMPLES)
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
        button.setImagePosition_(NS.NSImageOnly)
        button.setImageScaling_(NS.NSImageScaleNone)
        self.parts = None
        self.tracking = False
        self.build_menu()
        self.tick_(None)
        self.schedule()

    @objc.python_method
    def build_menu(self):
        menu = NS.NSMenu.alloc().initWithTitle_("AgentDisk")
        menu.setAutoenablesItems_(False)
        menu.setDelegate_(self)
        header = menu.addItemWithTitle_action_keyEquivalent_("本机实时用量", None, "")
        self.summary = AgentDiskSummary.alloc().initWithFrame_(((0, 0), SUMMARY_SIZE))
        self.summary.setAutoresizingMask_(NS.NSViewWidthSizable)
        header.setView_(self.summary)
        menu.addItem_(NS.NSMenuItem.separatorItem())
        self.display = menu.addItemWithTitle_action_keyEquivalent_("显示内容", None, "")
        metrics = NS.NSMenu.alloc().initWithTitle_("显示内容")
        self.choices = {}
        for key, (title, image) in METRICS.items():
            item = action(metrics, title, self, "selectMetric:")
            item.setRepresentedObject_(key)
            item.setImage_(symbol(image, 14))
            item.setState_(key == self.metric)
            self.choices[key] = item
        self.display.setSubmenu_(metrics)
        self.speed = menu.addItemWithTitle_action_keyEquivalent_("刷新间隔", None, "")
        submenu = NS.NSMenu.alloc().initWithTitle_("刷新间隔")
        for seconds in INTERVALS:
            item = action(submenu, f"{seconds} 秒", self, "selectInterval:")
            item.setTag_(seconds)
        self.speed.setSubmenu_(submenu)
        self.compact_choice = action(menu, "仅显示图表", self, "toggleCompact:")
        self.compact_choice.setState_(self.compact)
        menu.addItem_(NS.NSMenuItem.separatorItem())
        action(menu, "打开 AgentDisk", self, "openWindow:", "o")
        action(menu, "退出 AgentDisk", NS.NSApplication.sharedApplication(), "terminate:", "q")
        self.item.setMenu_(menu)

        paragraph = NS.NSMutableParagraphStyle.alloc().init()
        tab = NS.NSTextTab.alloc().initWithTextAlignment_location_options_(NS.NSTextAlignmentRight, 276, {})
        paragraph.setTabStops_([tab])
        self.row_style = {NS.NSParagraphStyleAttributeName: paragraph,
                          NS.NSFontAttributeName: NS.NSFont.menuFontOfSize_(0)}
        self.update_labels()

    @objc.python_method
    def update_labels(self):
        label = "内存和 CPU" if self.metric == "both" else METRICS[self.metric][0]
        for item, name, value in ((self.display, "显示内容", label), (self.speed, "刷新间隔", f"{self.interval} 秒")):
            item.setAttributedTitle_(NS.NSAttributedString.alloc().initWithString_attributes_(
                f"{name}\t{value}", self.row_style))
            item.setAccessibilityLabel_(f"{name}，{value}")

    @objc.python_method
    def schedule(self):
        if self.timer is not None:
            self.timer.invalidate()
        for item in self.speed.submenu().itemArray():
            item.setState_(item.tag() == self.interval)
        self.timer = NS.NSTimer.timerWithTimeInterval_target_selector_userInfo_repeats_(
            self.interval, self, "tick:", None, True)
        self.timer.setTolerance_(self.interval / 10)
        NS.NSRunLoop.mainRunLoop().addTimer_forMode_(self.timer, NS.NSRunLoopCommonModes)

    def tick_(self, timer):
        self.reading = self.monitor.sample()
        self.timestamp = strftime("%H:%M:%S")
        self.history.append(None if self.reading.cpu is None else round(self.reading.cpu))
        self.render()

    @objc.python_method
    def render(self):
        titles, details = formatted(self.reading)
        button = self.item.button()
        parts = bar_parts(self.metric, self.reading, self.history, self.compact)
        if parts != self.parts:
            self.parts = parts
            button.setImage_(bar_image(parts))
        label = "AgentDisk，" + titles[self.metric]
        if button.accessibilityLabel() != label:
            button.setAccessibilityLabel_(label)
        tooltip = (f"AgentDisk　内存 {details['used']}（{details['memory']}）\n"
                   f"CPU {details['cpu']}　磁盘可用 {details['disk']}")
        if button.toolTip() != tooltip:
            button.setToolTip_(tooltip)
        if self.tracking:
            self.summary.update(self.reading, self.history, self.timestamp, tooltip)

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
        self.update_labels()
        self.render()

    def toggleCompact_(self, sender):
        self.compact = not self.compact
        self.defaults.setBool_forKey_(self.compact, "chartsOnly")
        sender.setState_(self.compact)
        self.render()

    def selectInterval_(self, sender):
        if self.interval == sender.tag():
            return
        self.interval = sender.tag()
        self.defaults.setInteger_forKey_(self.interval, "interval")
        self.update_labels()
        self.reset_samples()
        self.schedule()

    def openWindow_(self, sender):
        app = NS.NSApplication.sharedApplication()
        app.unhide_(self)
        if self.window.isMiniaturized():
            self.window.deminiaturize_(self)
        self.window.makeKeyAndOrderFront_(self)
        app.activateIgnoringOtherApps_(True)

    def wake_(self, notification):
        self.reset_samples()

    @objc.python_method
    def reset_samples(self):
        if self.monitor is not None:
            self.history.clear()
            self.monitor.previous = None
            self.tick_(None)

    @objc.python_method
    def stop(self):
        self.history.clear()
        self.reading = self.parts = self.summary = None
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
