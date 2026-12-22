"""Offline tests for the Slint view adapter (no Slint install needed)."""

from __future__ import annotations

import io
import sys
import threading
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from yafflasher.gui.controller import Event, EventKind  # noqa: E402
from yafflasher.gui.slint_app import (  # noqa: E402
    SlintView,
    TaskRunner,
    default_dump_path,
    format_duration,
    hex_dump,
    human_size,
    overflow_warning,
    parse_int,
)


def fake_window() -> SimpleNamespace:
    return SimpleNamespace(
        status_text="",
        device_text="",
        log_text="",
        progress_value=0,
        progress_max=100,
        progress_text="",
        busy=False,
        error_text="",
        show_error=False,
        spi_length="256",
        i2c_length="256",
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

    def test_human_size(self):
        self.assertEqual(human_size(512), "512 B")
        self.assertEqual(human_size(1024), "1 KiB")
        self.assertEqual(human_size(1024 * 1024), "1 MiB")
        self.assertEqual(human_size(2 * 1024 * 1024), "2 MiB")

    def test_default_dump_path_uses_kind_and_extension(self):
        path = default_dump_path("spi", "0x0", directory=Path("/tmp"))
        self.assertEqual(path.parent, Path("/tmp"))
        self.assertTrue(path.name.startswith("yafflasher-spi-0x0-"))
        self.assertTrue(path.name.endswith(".bin"))

    def test_overflow_warning_fires_only_past_the_chip(self):
        self.assertIsNone(overflow_warning(None, 0, 1 << 20))
        self.assertIsNone(overflow_warning(4096, 0, 8))
        self.assertIsNone(overflow_warning(4096, 4088, 8))
        warning = overflow_warning(4096, 4095, 8)
        self.assertIn("8 B", warning)
        self.assertIn("4 KiB", warning)
        self.assertIn("Write anyway?", warning)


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
        self.assertEqual(window.progress_max, 10)
        self.assertIn("0%", window.progress_text)
        self.assertNotIn("done", window.progress_text)

    def test_single_chunk_completion_still_reports_done(self):
        window = fake_window()
        view = SlintView(window)
        with patch("yafflasher.gui.slint_app.time.monotonic", return_value=100.0):
            view.handle(Event(EventKind.BUSY, "read"))
            view.handle(Event(EventKind.PROGRESS, "read", done=4096, total=4096))
        self.assertIn("100%", window.progress_text)
        self.assertIn("done in", window.progress_text)

    def test_idle_clears_progress_text_without_progress(self):
        window = fake_window()
        view = SlintView(window)
        view.handle(Event(EventKind.BUSY, "probe"))
        self.assertIn("probe", window.progress_text)
        view.handle(Event(EventKind.IDLE, "probe"))
        self.assertEqual(window.progress_text, "")
        self.assertEqual(window.progress_value, 0)

    def test_idle_keeps_final_progress_text(self):
        window = fake_window()
        view = SlintView(window)
        with patch("yafflasher.gui.slint_app.time.monotonic", return_value=100.0):
            view.handle(Event(EventKind.BUSY, "read"))
            view.handle(Event(EventKind.PROGRESS, "read", done=4096, total=4096))
        final = window.progress_text
        view.handle(Event(EventKind.IDLE, "read"))
        self.assertEqual(window.progress_text, final)

    def test_completion_sound_plays_once_per_operation(self):
        window = fake_window()
        view = SlintView(window)
        with patch("yafflasher.gui.slint_app.play_completion_sound") as sound:
            view.handle(Event(EventKind.BUSY, "read"))
            view.handle(Event(EventKind.IDLE, "read"))
            sound.assert_called_once_with(bell=False)
            view.handle(Event(EventKind.IDLE, "read"))
            sound.assert_called_once()

    def test_error_still_ends_with_completion_sound(self):
        window = fake_window()
        view = SlintView(window)
        with patch("yafflasher.gui.slint_app.play_completion_sound") as sound:
            view.handle(Event(EventKind.BUSY, "write"))
            view.handle(Event(EventKind.ERROR, "write: boom"))
            view.handle(Event(EventKind.IDLE, "write"))
            sound.assert_called_once_with(bell=False)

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

    def test_scan_grid_is_mapped_for_the_gui(self):
        window = fake_window()
        view = SlintView(window)
        grid = [None] * 128
        for addr in range(0x03, 0x78):
            grid[addr] = False
        grid[0x50] = True
        view.handle(Event(EventKind.I2C_SCANNED, "0x50", payload=grid))
        self.assertEqual(window.i2c_scan_codes[0x50], 2)
        self.assertEqual(window.i2c_scan_labels[0x50], "50")
        self.assertEqual(window.i2c_scan_codes[0x00], 1)  # reserved
        self.assertIn("1 device", window.i2c_scan_text)
        self.assertIn("0x50", window.i2c_scan_text)

    def test_detection_sets_size_and_layout_fields(self):
        window = fake_window()
        view = SlintView(window)
        info = SimpleNamespace(
            address=0x50, capacity=32768, addr_bytes=2, page_size=32
        )
        view.handle(Event(EventKind.I2C_DETECTED, "0x50 · 32 KiB", payload=info))
        self.assertEqual(window.i2c_length, "32768")
        self.assertEqual(window.i2c_addr_bytes, "2")
        self.assertEqual(window.i2c_page_size, "32")
        self.assertIn("32 KiB", window.log_text)

    def test_verify_done_is_logged(self):
        window = fake_window()
        view = SlintView(window)
        view.handle(Event(EventKind.VERIFY_DONE, "verify OK: 8 bytes"))
        self.assertIn("verify OK", window.log_text)

    def test_probe_sets_read_length_from_chip_capacity(self):
        window = fake_window()
        view = SlintView(window)
        payload = SimpleNamespace(
            status_text="status: 0x00 [ready]",
            chip=SimpleNamespace(capacity_bytes=1024 * 1024),
        )
        view.handle(Event(EventKind.SPI_PROBED, "chip: W25Q80", payload=payload))
        self.assertEqual(window.spi_length, str(1024 * 1024))
        self.assertIn("read length set to 1 MiB", window.log_text)

    def test_progress_text_is_throttled_to_five_seconds(self):
        window = fake_window()
        view = SlintView(window)
        with patch("yafflasher.gui.slint_app.time.monotonic", return_value=100.0):
            view.handle(Event(EventKind.BUSY, "read"))
            view.handle(Event(EventKind.PROGRESS, "read", done=1024, total=4096))
        first = window.progress_text
        self.assertIn("25%", first)

        with patch("yafflasher.gui.slint_app.time.monotonic", return_value=102.0):
            view.handle(Event(EventKind.PROGRESS, "read", done=2048, total=4096))
        self.assertEqual(window.progress_text, first)
        self.assertEqual(window.progress_value, 2048)

        with patch("yafflasher.gui.slint_app.time.monotonic", return_value=106.0):
            view.handle(Event(EventKind.PROGRESS, "read", done=4096, total=4096))
        self.assertIn("100%", window.progress_text)
        self.assertIn("kB/s", window.progress_text)
        self.assertIn("done", window.progress_text)

    def test_progress_restarts_for_verify_phase(self):
        window = fake_window()
        view = SlintView(window)
        with patch("yafflasher.gui.slint_app.time.monotonic", return_value=100.0):
            view.handle(Event(EventKind.BUSY, "write"))
            view.handle(Event(EventKind.PROGRESS, "write", done=4096, total=8192))
        with patch("yafflasher.gui.slint_app.time.monotonic", return_value=106.0):
            view.handle(Event(EventKind.PROGRESS, "write", done=8192, total=8192))
        self.assertIn("100%", window.progress_text)
        with patch("yafflasher.gui.slint_app.time.monotonic", return_value=107.0):
            view.handle(Event(EventKind.PROGRESS, "verify", done=1024, total=8192))
        self.assertIn("verify", window.progress_text)
        self.assertIn("1 KiB / 8 KiB", window.progress_text)
        self.assertEqual(window.progress_value, 1024)

    def test_progress_milestone_is_logged_with_eta(self):
        window = fake_window()
        view = SlintView(window)
        with patch("yafflasher.gui.slint_app.time.monotonic", return_value=100.0):
            view.handle(Event(EventKind.BUSY, "read"))
            view.handle(Event(EventKind.PROGRESS, "read", done=1024, total=8192))
        self.assertNotIn("ETA", window.log_text)
        with patch("yafflasher.gui.slint_app.time.monotonic", return_value=106.0):
            view.handle(Event(EventKind.PROGRESS, "read", done=2048, total=8192))
        self.assertIn("ETA", window.log_text)
        self.assertIn("kB/s", window.log_text)

    def test_format_duration(self):
        self.assertEqual(format_duration(0.4), "<1 s")
        self.assertEqual(format_duration(9.2), "9 s")
        self.assertEqual(format_duration(65), "1m 05s")
        self.assertEqual(format_duration(3700), "1h 01m")

    def test_events_from_worker_thread_wait_for_drain(self):
        window = fake_window()
        view = SlintView(window)
        worker = threading.Thread(
            target=view.handle, args=(Event(EventKind.LOG, "from worker"),)
        )
        worker.start()
        worker.join()
        self.assertEqual(window.log_text, "")
        view.drain()
        self.assertIn("from worker", window.log_text)

    def test_drain_keeps_going_after_an_error(self):
        window = fake_window()
        view = SlintView(window)
        ran = []

        def boom() -> None:
            raise RuntimeError("boom")

        view._pending.put(boom)
        view._pending.put(lambda: ran.append(1))
        with redirect_stderr(io.StringIO()) as err:
            view.drain()
        self.assertEqual(ran, [1])
        self.assertIn("RuntimeError", err.getvalue())

    def test_task_runner_resets_when_thread_cannot_start(self):
        runner = TaskRunner(lambda action: None)
        with patch(
            "yafflasher.gui.slint_app.threading.Thread",
            side_effect=RuntimeError("no threads"),
        ):
            with self.assertRaises(RuntimeError):
                runner.run(lambda: None)
        self.assertFalse(runner.running)

    def test_task_runner_rejects_second_operation(self):
        posted = []
        runner = TaskRunner(posted.append)
        started = threading.Event()
        release = threading.Event()

        def first() -> None:
            started.set()
            release.wait(timeout=2)

        self.assertTrue(runner.run(first))
        started.wait(timeout=2)
        self.assertFalse(runner.run(lambda: None))
        release.set()
        for _ in range(100):
            if posted:
                break
            threading.Event().wait(0.01)
        for action in posted:
            action()
        self.assertFalse(runner.running)

    def test_probe_does_not_override_length_for_same_chip(self):
        window = fake_window()
        view = SlintView(window)
        payload = SimpleNamespace(
            status_text="", chip=SimpleNamespace(capacity_bytes=1024 * 1024)
        )
        view.handle(Event(EventKind.SPI_PROBED, "chip", payload=payload))
        window.spi_length = "4096"
        view.handle(Event(EventKind.SPI_PROBED, "chip", payload=payload))
        self.assertEqual(window.spi_length, "4096")


if __name__ == "__main__":
    unittest.main()
