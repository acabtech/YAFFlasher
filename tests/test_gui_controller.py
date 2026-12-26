"""Offline tests for the toolkit-neutral GUI controller."""

from __future__ import annotations

import hashlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from yafflasher.gui.controller import EventKind, FlasherController  # noqa: E402
from tests.test_operations import FakeI2C, FakeSPI  # noqa: E402


class ControllerTests(unittest.TestCase):
    def test_spi_probe_emits_events(self):
        events = []
        ctl = FlasherController(
            on_event=events.append, spi_factory=FakeSPI
        )
        self.assertTrue(ctl.connect_spi())
        result = ctl.spi_probe()
        self.assertIsNotNone(result)
        kinds = [e.kind for e in events]
        self.assertIn(EventKind.BUSY, kinds)
        self.assertIn(EventKind.SPI_PROBED, kinds)
        self.assertIn(EventKind.IDLE, kinds)
        ctl.close()

    def test_spi_write_emits_result(self):
        events = []
        ctl = FlasherController(on_event=events.append, spi_factory=FakeSPI)
        self.assertTrue(ctl.connect_spi())
        result = ctl.spi_write(0, b"abc", verify=True)
        self.assertIsNotNone(result)
        self.assertTrue(result.verified)
        self.assertIn(EventKind.WRITE_DONE, [e.kind for e in events])
        phases = [
            e.message for e in events if e.kind is EventKind.PROGRESS
        ]
        self.assertIn("write", phases)
        self.assertIn("verify", phases)
        ctl.close()

    def test_i2c_scan_emits_addresses(self):
        events = []
        ctl = FlasherController(on_event=events.append, i2c_factory=FakeI2C)
        self.assertTrue(ctl.connect_i2c())
        self.assertEqual(ctl.i2c_scan(), [0x50])
        self.assertEqual(events[-1].kind, EventKind.I2C_SCANNED)
        ctl.close()

    def test_operation_without_connection_reports_error(self):
        events = []
        ctl = FlasherController(on_event=events.append)
        self.assertIsNone(ctl.spi_probe())
        self.assertEqual(events[-1].kind, EventKind.ERROR)

    def test_nested_operation_emits_one_busy_idle_pair(self):
        events = []
        ctl = FlasherController(on_event=events.append, i2c_factory=FakeI2C)
        self.assertTrue(ctl.connect_i2c())
        with ctl.operation("read"):
            ctl.i2c_detect(0x50)  # intermediate step: stays silent
            ctl.i2c_read(0x50, 0, 16)
        busy = [e.message for e in events if e.kind is EventKind.BUSY]
        idle = [e.message for e in events if e.kind is EventKind.IDLE]
        self.assertEqual(busy, ["read"])
        self.assertEqual(idle, ["read"])
        ctl.close()

    def test_nested_operation_error_still_closes_the_pair(self):
        fake = FakeSPI()
        fake.corrupt_reads = True
        events = []
        ctl = FlasherController(
            on_event=events.append, spi_factory=lambda: fake
        )
        self.assertTrue(ctl.connect_spi())
        with ctl.operation("write"):
            ctl.spi_write(0, b"abc", verify=True)  # verify fails -> ERROR
        kinds = [e.kind for e in events]
        self.assertIn(EventKind.ERROR, kinds)
        self.assertEqual(kinds.count(EventKind.BUSY), 1)
        self.assertEqual(kinds.count(EventKind.IDLE), 1)
        ctl.close()

    def test_spi_read_logs_checksum(self):
        events = []
        ctl = FlasherController(on_event=events.append, spi_factory=FakeSPI)
        self.assertTrue(ctl.connect_spi())
        data = ctl.spi_read(0, 16)
        ctl.close()
        self.assertEqual(data, b"\xff" * 16)
        logs = [e.message for e in events if e.kind is EventKind.LOG]
        self.assertTrue(
            any(hashlib.sha256(data).hexdigest() in line for line in logs), logs
        )
        self.assertTrue(any("SPI read" in line for line in logs), logs)

    def test_i2c_read_logs_checksum(self):
        events = []
        ctl = FlasherController(on_event=events.append, i2c_factory=FakeI2C)
        self.assertTrue(ctl.connect_i2c())
        data = ctl.i2c_read(0x50, 0, 8)
        ctl.close()
        self.assertEqual(data, b"\xff" * 8)
        logs = [e.message for e in events if e.kind is EventKind.LOG]
        self.assertTrue(
            any(hashlib.sha256(data).hexdigest() in line for line in logs), logs
        )
        self.assertTrue(any("EEPROM read" in line for line in logs), logs)

    def test_i2c_detect_reports_geometry(self):
        events = []
        bus = FakeI2C()
        bus.mem[0:256] = bytes(range(256))
        ctl = FlasherController(on_event=events.append, i2c_factory=lambda: bus)
        self.assertTrue(ctl.connect_i2c())
        info = ctl.i2c_detect(0x50, addr_bytes=1)
        ctl.close()
        self.assertIsNotNone(info)
        self.assertEqual(info.capacity, 256)
        self.assertEqual(events[-1].kind, EventKind.I2C_DETECTED)
        self.assertIn("0x50", events[-1].message)

    def test_i2c_verify_emits_digest(self):
        events = []
        ctl = FlasherController(on_event=events.append, i2c_factory=FakeI2C)
        self.assertTrue(ctl.connect_i2c())
        ctl.i2c_write(0x50, 0, b"verify me", page_size=8)
        digest = ctl.i2c_verify(0x50, 0, b"verify me", page_size=8)
        ctl.close()
        self.assertEqual(digest, hashlib.sha256(b"verify me").hexdigest())
        self.assertIn(EventKind.VERIFY_DONE, [e.kind for e in events])


if __name__ == "__main__":
    unittest.main()
