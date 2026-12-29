"""Resolution-independent AppKit drawing for the menu bar and its open menu."""

from math import asin, ceil, degrees

import AppKit as NS
import objc

if __package__:
    from .artwork import app_icon
else:
    from artwork import app_icon


GIB = 1024 ** 3
SAMPLES = 16
SUMMARY_SIZE = (336, 172)
MENU_INSET = 14
CHECK_GUTTER = 10
DISK_METER_WIDTH = 36
RECT = NS.NSMakeRect
COLOR = NS.NSColor
PATH = NS.NSBezierPath


def percent(value):
    return "—" if value is None else f"{value:.0%}"


def capacity(value, total=None):
    if value is None:
        return "—"
    suffix = f" / {total / GIB:.1f}".removesuffix(".0") if total else ""
    return f"{value / GIB:.1f}{suffix} GiB"


def disk_detail(reading):
    """Exact amounts belong in the tooltip and open menu, outside the icon."""
    free, total = reading.disk_free, reading.disk_total
    if free is not None and 0 < free < GIB:
        mib = free // (1024 ** 2)
        amount = f"{mib} MiB" if mib else "<1 MiB"
        if total:
            amount += f" / {capacity(total)}"
    else:
        amount = capacity(free, total)
    fraction = reading.free_fraction
    if fraction is None:
        return amount
    share = f"{fraction:.1%}"
    if 0 < fraction < .001:
        share = "<0.1%"
    elif .999 < fraction < 1:
        share = ">99.9%"
    return f"{amount} · {share}"


def bar_parts(metric, reading, history, compact):
    """Only include data that affects the visible pixels in the redraw key."""
    parts = []
    if metric in ("memory", "used", "both"):
        ram = reading.memory_fraction
        label = capacity(reading.used) if metric == "used" else percent(ram)
        parts.append(("memory", None if ram is None else round(ram, 2), "" if compact else label))
    if metric in ("cpu", "both"):
        label = "—" if reading.cpu is None else f"{reading.cpu:.0f}%"
        parts.append(("cpu", tuple(history)[-8:], "" if compact else label))
    if metric == "disk":
        free = reading.free_fraction
        if free is not None and 0 < free < 1:
            # Preserve the distinction between a sliver of space and a full disk.
            free = max(.001, min(.999, round(free, 3)))
        parts.append(("disk", free, "" if compact else capacity(reading.disk_free)))
    return tuple(parts)


def _pill(x, y, width, height, color):
    color.setFill()
    radius = min(width, height) / 2
    PATH.bezierPathWithRoundedRect_xRadius_yRadius_(RECT(x, y, width, height), radius, radius).fill()


def _ring(x, y, radius, weight, fraction, color):
    track = PATH.bezierPathWithOvalInRect_(RECT(x - radius, y - radius, radius * 2, radius * 2))
    track.setLineWidth_(weight)
    color.colorWithAlphaComponent_(0.25).setStroke()
    track.stroke()
    if fraction is None:
        _pill(x - radius * .42, y - 1, radius * .84, 2, color)
    elif fraction >= 1:
        color.setStroke()
        track.stroke()
    elif fraction > 0:
        # The round end caps take up part of the arc, especially on a 16 pt ring.
        cap = degrees(asin(weight / (2 * radius)))
        start = 90 - cap
        active = PATH.bezierPath()
        active.appendBezierPathWithArcWithCenter_radius_startAngle_endAngle_clockwise_(
            (x, y), radius, start, start - max(.01, 360 * fraction - 2 * cap), True)
        active.setLineWidth_(weight)
        active.setLineCapStyle_(NS.NSLineCapStyleRound)
        color.setStroke()
        active.stroke()


def _bars(x, y, height, step, count, samples, color):
    # Grow from the right. A gap is an unavailable sample, never an invented load.
    offset = count - len(samples)
    for index in range(count):
        load = samples[index - offset] if index >= offset else None
        if load is None:
            h, alpha = 1.5, .25
        else:
            h = max(2, round(height * load / 100))
            alpha = .55 + .45 * index / (count - 1)
        _pill(x + index * step, y, step - 1, h, color.colorWithAlphaComponent_(alpha))


def _volume(x, y, width, height, fraction, color):
    _pill(x, y, width, height, color.colorWithAlphaComponent_(.2))
    if fraction:
        _pill(x, y, max(1, width * min(fraction, 1)), height, color)


def _disk_segments(x, fraction, ink):
    if fraction is None:
        # No reading: a slash instead of the ten empty cells of a full disk.
        slash = PATH.bezierPath()
        slash.moveToPoint_((x + 15, 4))
        slash.lineToPoint_((x + 21, 9))
        slash.setLineWidth_(1.8)
        slash.setLineCapStyle_(NS.NSLineCapStyleRound)
        ink.setStroke()
        slash.stroke()
        return

    faint = ink.colorWithAlphaComponent_(.22)
    for index in range(10):
        # Group by fives and fill the last cell proportionally, left to right.
        left = x + 3 + index * 3 + (1 if index >= 5 else 0)
        level = fraction * 10 - index
        if level >= 1:
            _pill(left, 3, 2, 6, ink)
        else:
            _pill(left, 3, 2, 6, faint)
            if level > 0:
                _pill(left, 3, max(.5, min(1.5, 2 * level)), 6, ink)


def _drive(x, fraction, ink, width):
    graph_only = width == DISK_METER_WIDTH
    # A monochrome version of the agent's visor. Punch the eyes through the
    # template so the system controls both light and dark menu bar contrast.
    visor = PATH.bezierPathWithRoundedRect_xRadius_yRadius_(RECT(x + 3, 11.75, width - 6, 5.75), 2.75, 2.75)
    visor.setWindingRule_(NS.NSEvenOddWindingRule)
    for center in (x + width / 2 - 3.5, x + width / 2 + 3.5):
        visor.appendBezierPath_(PATH.bezierPathWithRoundedRect_xRadius_yRadius_(
            RECT(center - 1, 13, 2, 3.25), 1, 1))
    ink.setFill()
    visor.fill()
    case = PATH.bezierPathWithRoundedRect_xRadius_yRadius_(
        RECT(x + 1, 1.25, width - 2, 9.25), 3, 3)
    ink.setStroke()
    case.setLineWidth_(1.5)
    case.setLineJoinStyle_(NS.NSLineJoinStyleRound)
    case.stroke()
    if graph_only:
        _disk_segments(x, fraction, ink)
    else:
        _volume(x + 3.5, 4.5, 13, 3, fraction, ink)
        _pill(x + 18.5, 5, 2, 2, ink)


def _font(size, weight=NS.NSFontWeightMedium):
    return NS.NSFont.monospacedDigitSystemFontOfSize_weight_(size, weight)


def _text(text, x, cy, font, color, *, right=False):
    attrs = {NS.NSFontAttributeName: font, NS.NSForegroundColorAttributeName: color}
    string = NS.NSString.stringWithString_(text)
    size = string.sizeWithAttributes_(attrs)
    origin = x - size.width if right else x
    string.drawAtPoint_withAttributes_((origin, round(cy - size.height / 2)), attrs)


def _text_width(text, font):
    return ceil(NS.NSString.stringWithString_(text).sizeWithAttributes_({NS.NSFontAttributeName: font}).width)


def bar_image(parts):
    """Draw one template image so the menu bar controls its tint, even on selection."""
    font = _font(12)
    ink = COLOR.blackColor()
    cells = []
    width = 0
    for kind, value, text in parts:
        if cells:
            width += 6
        icon_width = {"memory": 18, "cpu": 23, "disk": 24 if text else DISK_METER_WIDTH}[kind]
        x = width
        width += icon_width
        if text:
            # One font run, including the percent suffix. Reserve the widest
            # reading so changes from 9% to 100% never shift the next graph.
            actual = _text_width(text, font)
            slot = _text_width("100%", font) if text.endswith("%") or text == "—" else actual
            label_x = width + 3 + round((slot - actual) / 2)
            width += 3 + slot
        else:
            label_x = None
        cells.append((x, kind, value, text, icon_width, label_x))

    def draw(rect):
        for x, kind, value, text, icon_width, label_x in cells:
            if kind == "memory":
                _ring(x + 9, 9, 6.5, 3, value, ink)
            elif kind == "cpu":
                _bars(x, 2, 14, 3, 8, value, ink)
            else:
                _drive(x, value, ink, icon_width)
            if label_x is not None:
                _text(text, label_x, 9, font, ink)
        return True

    image = NS.NSImage.imageWithSize_flipped_drawingHandler_((width, 18), False, draw)
    image.setTemplate_(True)
    return image


class AgentDiskSummary(NS.NSView):
    """Non-interactive header. Leave the menu material and all actions to AppKit."""

    @objc.python_method
    def update(self, reading, history, timestamp, description, *, checked=False):
        self.reading = reading
        self.history = tuple(history)
        self.timestamp = timestamp
        self.checked = checked
        self.setAccessibilityElement_(True)
        self.setAccessibilityRole_(NS.NSAccessibilityStaticTextRole)
        self.setAccessibilityLabel_(description)
        self.setNeedsDisplay_(True)

    def drawRect_(self, dirty):
        if not hasattr(self, "reading"):
            return
        reading = self.reading
        width = self.bounds().size.width
        left = MENU_INSET + (CHECK_GUTTER if self.checked else 0)
        right = width - MENU_INSET
        mid = round((left + right) / 2)
        ink, secondary = COLOR.labelColor(), COLOR.secondaryLabelColor()
        small, label = _font(11, NS.NSFontWeightRegular), _font(12)
        metric = _font(23, NS.NSFontWeightSemibold)
        blue, teal = COLOR.systemBlueColor(), COLOR.systemTealColor()
        app_icon(menu=True).drawInRect_(RECT(left - 3, 134, 30, 30))
        _text("AgentDisk", left + 30, 149, _font(14, NS.NSFontWeightSemibold), ink)
        _text(f"{self.timestamp} 更新", right, 149, small, secondary, right=True)

        _text("内存", left, 114, label, secondary)
        _text(percent(reading.memory_fraction), left, 91, metric, ink)
        _text(capacity(reading.used, reading.total), left, 69, small, secondary)
        _ring(mid - 37, 91, 19, 5, reading.memory_fraction, blue)
        _pill(mid, 64, 1, 55, COLOR.separatorColor())
        _text("CPU", mid + MENU_INSET, 114, label, secondary)
        cpu = "—" if reading.cpu is None else f"{reading.cpu:.0f}%"
        _text(cpu, mid + MENU_INSET, 91, metric, ink)
        count = sum(v is not None for v in self.history)
        _text(f"最近 {count} 次" if count else "等待采样", mid + MENU_INSET, 69, small, secondary)
        _bars(right - (SAMPLES * 4 - 1), 73, 42, 4, SAMPLES, self.history, teal)

        _text("磁盘可用空间", left, 36, label, ink)
        _text(disk_detail(reading), right, 36, label, secondary, right=True)
        _volume(left, 13, right - left, 6, reading.free_fraction, COLOR.systemIndigoColor())
