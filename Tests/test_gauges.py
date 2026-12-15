"""Exercise the real template renderer using synthetic samples at both Mac scales."""

import unittest

import AppKit as NS

from App.gauges import GIB, bar_image, bar_parts, capacity
from App.metrics import Reading


def pixels(icon, scale):
    width, height = (int(d * scale) for d in icon.size())
    bitmap = NS.NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, width, height, 8, 4, True, False, NS.NSDeviceRGBColorSpace, 0, 0)
    bitmap.setSize_(icon.size())
    NS.NSGraphicsContext.saveGraphicsState()
    try:
        NS.NSGraphicsContext.setCurrentContext_(NS.NSGraphicsContext.graphicsContextWithBitmapImageRep_(bitmap))
        icon.drawInRect_(((0, 0), icon.size()))
    finally:
        NS.NSGraphicsContext.restoreGraphicsState()
    return sum(bitmap.colorAtX_y_(x, y).alphaComponent() for x in range(width) for y in range(height))


class GaugeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        NS.NSApplication.sharedApplication()

    def test_graphs_respond_to_real_values_without_digits(self):
        for scale in (1, 2):
            for key in ("memory", "cpu", "disk"):
                coverage = []
                for n in (0, 25, 75, 100):
                    reading = Reading(n, 100, n, n, 100)
                    icon = bar_image(bar_parts(key, reading, [n] * 8, True))
                    self.assertTrue(icon.isTemplate())
                    self.assertEqual(icon.size().height, 18)
                    coverage.append(pixels(icon, scale))
                with self.subTest(key=key, scale=scale):
                    self.assertTrue(all(a < b for a, b in zip(coverage, coverage[1:])))

    def test_percentages_hold_their_width_and_do_not_shift_other_status_items(self):
        for key in ("memory", "cpu", "both"):
            sizes = set()
            for n in (None, 0, 9, 10, 99, 100):
                reading = Reading(n, 100, n, None)
                normal = bar_image(bar_parts(key, reading, [n], False))
                compact = bar_image(bar_parts(key, reading, [n], True))
                sizes.add(normal.size().width)
                self.assertLess(compact.size().width, normal.size().width)
            self.assertEqual(len(sizes), 1)

    def test_only_recent_samples_affect_the_menu_bar(self):
        data = Reading(6 * GIB, 8 * GIB, 15, 100 * GIB, 400 * GIB)
        history = list(range(16))
        parts = bar_parts("both", data, history, False)
        self.assertEqual(parts[0], ("memory", .75, "75%"))
        self.assertEqual(parts[1], ("cpu", tuple(range(8, 16)), "15%"))
        self.assertEqual(bar_parts("used", data, history, False)[0][2], "6.0 GiB")
        self.assertEqual(bar_parts("disk", data, [], True), (("disk", .25, ""),))
        self.assertEqual(capacity(data.disk_free, data.disk_total), "100.0 / 400 GiB")
        self.assertEqual(bar_parts("memory", data, [], False), bar_parts("memory", data, history, False))

    def test_missing_data_and_zero_are_distinct(self):
        missing = Reading(None, 0, None, None)
        self.assertIsNone(missing.free_fraction)
        self.assertIsNone(missing.memory_fraction)
        for key in ("memory", "disk", "cpu"):
            self.assertEqual(bar_parts(key, missing, [None], False)[0][2], "—")
        self.assertEqual(capacity(0, 8 * GIB), "0.0 / 8 GiB")
