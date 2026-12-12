"""Offline tests for the Slint view adapter (no Slint install needed)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from yafflasher.gui.controller import Event, EventKind  # noqa: E402
from yafflasher.gui.slint_app import SlintView  # noqa: E402


def fake_window() -> SimpleNamespace:
    return SimpleNamespace(
        status_text="",
        log_text="",
        progress_value=0,
        progress_max=100,
        busy=False,
    )


class SlintViewTests(unittest.TestCase):
    def test_busy_and_idle_toggle_state(self):
        window = fake_window()
        view = SlintView(window)
        view.handle(Event(EventKind.BUSY, "reading"))
        self.assertTrue(window.busy)
        self.assertEqual(window.status_text, "reading")
        view.handle(Event(EventKind.IDLE, "reading"))
        self.assertFalse(window.busy)
        self.assertEqual(window.status_text, "Ready")

    def test_progress_updates_and_clamps_max(self):
        window = fake_window()
        view = SlintView(window)
        view.handle(Event(EventKind.PROGRESS, "read", done=10, total=0))
        self.assertEqual(window.progress_value, 10)
        self.assertEqual(window.progress_max, 1)

    def test_log_is_bounded(self):
        window = fake_window()
        view = SlintView(window, max_log_lines=3)
        for i in range(5):
            view.handle(Event(EventKind.LOG, f"line {i}"))
        self.assertEqual(window.log_text.splitlines(), ["line 2", "line 3", "line 4"])

    def test_error_is_prefixed(self):
        window = fake_window()
        view = SlintView(window)
        view.handle(Event(EventKind.ERROR, "no device"))
        self.assertIn("ERROR: no device", window.log_text)

    def test_scan_and_probe_results_are_logged(self):
        window = fake_window()
        view = SlintView(window)
        view.handle(Event(EventKind.SPI_PROBED, "chip: W25Q80"))
        view.handle(Event(EventKind.I2C_SCANNED, "0x50 0x51"))
        self.assertIn("chip: W25Q80", window.log_text)
        self.assertIn("I2C scan: 0x50 0x51", window.log_text)


if __name__ == "__main__":
    unittest.main()
