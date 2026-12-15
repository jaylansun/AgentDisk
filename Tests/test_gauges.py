"""Exercise the real template renderer using synthetic samples at both Mac scales."""

import unittest
from unittest.mock import patch

import AppKit as NS

from App.gauges import GIB, bar_image, bar_parts, capacity, disk_detail
from App.metrics import Reading


def render(icon, scale):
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
    return bitmap


def pixels(icon, scale):
    bitmap = render(icon, scale)
    return sum(bitmap.colorAtX_y_(x, y).alphaComponent()
               for x in range(bitmap.pixelsWide()) for y in range(bitmap.pixelsHigh()))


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

    def test_percentage_digits_stay_centered_at_the_same_type_size(self):
        for scale in (1, 2):
            heights = []
            for n in (9, 99, 100):
                parts = bar_parts("memory", Reading(n, 100, n, None), [], False)
                image = render(bar_image(parts), scale)
                # The 18 pt ring is followed by a 3 pt gap and the number.
                start = 21 * scale
                cols, rows = zip(*((x, y) for x in range(start, image.pixelsWide())
                                   for y in range(image.pixelsHigh())
                                   if image.colorAtX_y_(x, y).alphaComponent() > .4))
                center = (min(cols) + max(cols) + 1) / 2
                self.assertAlmostEqual(center, (start + image.pixelsWide()) / 2, delta=scale)
                heights.append((min(rows), max(rows)))
            self.assertEqual(len(set(heights)), 1)

    def test_agent_eyes_are_transparent_in_both_disk_templates(self):
        for scale in (1, 2):
            for compact in (True, False):
                parts = bar_parts("disk", Reading(0, 1, None, 2, 10), [], compact)
                image = render(bar_image(parts), scale)
                center = 18 if compact else 12
                for offset in (-4, 3):
                    eye = image.colorAtX_y_((center + offset) * scale, 3 * scale)
                    self.assertLess(eye.alphaComponent(), .1)
                self.assertGreater(image.colorAtX_y_(center * scale, 3 * scale).alphaComponent(), .9)

    @patch("App.gauges._text")
    def test_disk_icon_has_ten_left_to_right_cells_and_no_text(self, draw_text):
        for scale in (1, 2):
            for n in range(11):
                parts = bar_parts("disk", Reading(0, 1, None, n, 10), [], True)
                self.assertEqual(parts[0][2], "")
                icon = bar_image(parts)
                self.assertEqual(tuple(icon.size()), (36, 18))
                image = render(icon, scale)
                for i in range(10):
                    x = 4 + 3 * i + (i >= 5)
                    alpha = image.colorAtX_y_(x * scale, 11 * scale).alphaComponent()
                    with self.subTest(scale=scale, free=n, cell=i):
                        self.assertEqual(alpha > .7, i < n)
        draw_text.assert_not_called()

    def test_disk_partial_cells_and_unavailable_readings_are_distinct(self):
        def meter(free):
            return bar_image(bar_parts("disk", Reading(0, 1, None, free, 10000), [], True))

        for scale in (1, 2):
            coverage = [pixels(meter(n), scale) for n in (0, 1, 500, 990, 1000, 9999, 10000)]
            self.assertTrue(all(a < b for a, b in zip(coverage, coverage[1:])))
            self.assertNotEqual(pixels(meter(None), scale), coverage[0])
        self.assertEqual(disk_detail(Reading(0, 1, None, 42 * GIB, 250 * GIB)), "42.0 / 250 GiB · 16.8%")
        self.assertIn("512 MiB", disk_detail(Reading(0, 1, None, GIB // 2, 100 * GIB)))
        self.assertEqual(disk_detail(Reading(None, 0, None, None)), "—")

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
