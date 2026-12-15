import ctypes as ct
import unittest
from unittest.mock import patch

from App.gauges import GIB
from App.metrics import Reading, SystemMonitor, VMStatistics, cpu_percent, memory_used
from App.statusbar import formatted


class MetricsTests(unittest.TestCase):
    def test_memory_excludes_cache_purgeable_and_uncompressed_size(self):
        vm = VMStatistics(internal=100, wired=30, compressor=28, purgeable=10,
                          external=200, uncompressed=500)
        for page in (4096, 16384):
            self.assertEqual(memory_used(vm, page, GIB), 148 * page)
        self.assertEqual(memory_used(vm, 4096, 4096), 4096)
        vm.purgeable = 110
        self.assertEqual(memory_used(vm, 4096, GIB), 58 * 4096)

    def test_cpu_uses_deltas_including_nice_and_handles_tick_wrap(self):
        before = (2**32 - 4, 10, 900, 8)
        after = (1, 14, 930, 9)
        self.assertEqual(cpu_percent(before, after), 25)
        self.assertIsNone(cpu_percent(None, after))
        self.assertIsNone(cpu_percent(before, None))
        self.assertIsNone(cpu_percent(after, after))

    def test_missing_is_distinct_from_zero(self):
        titles, details = formatted(Reading(None, 8 * GIB, None, None))
        self.assertTrue(all(value == "—" for value in details.values()))
        self.assertNotIn("0%", titles["both"])
        titles, details = formatted(Reading(6 * GIB, 8 * GIB, 0.0, 0))
        self.assertEqual(titles["memory"], "内存 75%")
        self.assertEqual(details["used"], "6.0 / 8 GiB")
        self.assertEqual(details["disk"], "0.0 GiB")
        self.assertEqual(details["cpu"], "0%")
        self.assertIn("CPU", titles["both"])

    def test_native_counters_and_port_cleanup(self):
        self.assertEqual(ct.sizeof(VMStatistics), 152)
        monitor = SystemMonitor()
        self.addCleanup(monitor.close)
        reading = monitor.sample()
        self.assertTrue(0 < reading.used <= reading.total)
        self.assertTrue(reading.disk_free >= 0)
        self.assertTrue(0 <= reading.free_fraction <= 1)
        self.assertIsNone(reading.cpu)
        self.assertIsNotNone(monitor.previous)
        monitor.close()
        self.assertEqual(monitor.host, 0)

    def test_failed_queries_do_not_generate_fake_metrics(self):
        monitor = SystemMonitor()
        self.addCleanup(monitor.close)
        with patch("App.metrics.shutil.disk_usage", side_effect=OSError):
            reading = monitor.sample()
        self.assertIsNotNone(reading.used)
        self.assertIsNone(reading.disk_free)
        self.assertIsNone(reading.free_fraction)
        with patch.object(monitor, "_read", return_value=False):
            reading = monitor.sample()
        self.assertIsNone(reading.used)
        self.assertIsNone(reading.cpu)
        self.assertIsNotNone(reading.disk_free)
        self.assertIsNone(monitor.sample().cpu)
