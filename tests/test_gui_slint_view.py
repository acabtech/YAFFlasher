"""Offline tests for the Slint view adapter (no Slint install needed)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from yafflasher.gui.controller import Event, EventKind  # noqa: E402
from yafflasher.gui.slint_app import SlintView, hex_dump, parse_int  # noqa: E402


def fake_window() -> SimpleNamespace:
    return SimpleNamespace(
        status_text="",
        device_text="",
        log_text="",
        progress_value=0,
        progress_max=100,
        busy=False,
        error_text="",
        show_error=False,
    )


class HelperTests(unittest.TestCase):
    def test_parse_int_accepts_decimal_and_hex(self):
        self.assertEqual(parse_int("4096"), 4096)
        self.assertEqual(parse_int("0x1000"), 4096)
        self.assertEqual(parse_int(""), 0)
        self.assertEqual(parse_int(" ", 256), 256)

    def test_parse_int_rejects_garbage(self):
        with self.assertRaises(ValueError):
            parse_int("not-a-number")

    def test_hex_dump_formats_offsets_and_ascii(self):
        text = hex_dump(b"AB\x00", offset=0x10)
        self.assertTrue(text.startswith("00000010"))
        self.assertIn("41 42 00", text)
        self.assertIn("|AB.|", text)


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

    def test_error_is_prefixed_and_shown_as_banner(self):
        window = fake_window()
        view = SlintView(window)
        view.handle(Event(EventKind.ERROR, "no device"))
        self.assertIn("ERROR: no device", window.log_text)
        self.assertTrue(window.show_error)
        self.assertEqual(window.error_text, "no device")

    def test_scan_and_probe_results_are_logged(self):
        window = fake_window()
        view = SlintView(window)
        payload = SimpleNamespace(status_text="status: 0x00 [ready]")
        view.handle(Event(EventKind.SPI_PROBED, "chip: W25Q80", payload=payload))
        view.handle(Event(EventKind.I2C_SCANNED, "0x50 0x51"))
        self.assertIn("chip: W25Q80", window.log_text)
        self.assertIn("status: 0x00 [ready]", window.device_text)
        self.assertIn("I2C scan: 0x50 0x51", window.log_text)


if __name__ == "__main__":
    unittest.main()
