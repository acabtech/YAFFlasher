"""Offline tests for the I2C scanner grid and EEPROM detection helpers."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from yafflasher.i2c import (  # noqa: E402
    RESERVED_ADDRESSES,
    format_scan_grid,
    human_size,
    suggested_addr_bytes,
    suggested_page_size,
)
from tests.test_operations import FakeI2C  # noqa: E402
from yafflasher.operations import I2cService  # noqa: E402


class ScanGridTests(unittest.TestCase):
    def test_reserved_addresses_are_not_probed(self):
        bus = FakeI2C()
        service = I2cService(i2c_factory=lambda: bus)
        with service:
            grid = service.scan_grid()
        for addr in RESERVED_ADDRESSES:
            self.assertIsNone(grid[addr], f"0x{addr:02x} must stay unprobed")
        self.assertTrue(grid[0x50])
        self.assertFalse(grid[0x4F])
        service.close()

    def test_progress_reports_every_address(self):
        service = I2cService(i2c_factory=FakeI2C)
        calls = []
        with service:
            service.scan_grid(0x00, 0x7F, progress=lambda phase, done, total:
                              calls.append((phase, done, total)))
        service.close()
        self.assertEqual(calls[-1][0], "scan")
        self.assertEqual(calls[-1][1], calls[-1][2])
        self.assertEqual(calls[-1][2], 116)  # 128 addresses minus 12 reserved

    def test_grid_rendering_marks_acks_and_reserved(self):
        results = [None] * 128
        for addr in range(0x03, 0x78):
            results[addr] = False
        results[0x50] = True
        text = format_scan_grid(results)
        lines = text.splitlines()
        row = lines[1 + 5]  # 0x50 row, after the header
        self.assertIn("50", row)
        self.assertIn("--", lines[1])
        # Reserved 0x00..0x02 and 0x07 never become "--".
        self.assertNotIn("--", lines[1][4:13])

    def test_human_size_and_suggestions(self):
        self.assertEqual(human_size(256), "256 B")
        self.assertEqual(human_size(32768), "32 KiB")
        self.assertEqual(suggested_addr_bytes(256), 1)
        self.assertEqual(suggested_addr_bytes(2048), 2)
        self.assertEqual(suggested_addr_bytes(4096), 2)
        self.assertEqual(suggested_page_size(256), 8)
        self.assertEqual(suggested_page_size(32768), 32)
        self.assertEqual(suggested_page_size(131072), 64)


class DetectTests(unittest.TestCase):
    def test_detect_blank_eeprom_is_honest(self):
        service = I2cService(i2c_factory=lambda: FakeI2C(256))
        with service:
            info = service.detect(0x50, addr_bytes=1)
        service.close()
        self.assertIsNotNone(info)
        self.assertIsNone(info.capacity)
        self.assertEqual(info.addr_bytes, 1)  # keep the requested width
        self.assertIn("size unknown", info.summary)

    def test_detect_reads_a_non_uniform_chip(self):
        bus = FakeI2C(256)
        bus.mem[0:256] = bytes(range(256))
        service = I2cService(i2c_factory=lambda: bus)
        with service:
            info = service.detect(0x50, addr_bytes=1)
        service.close()
        self.assertEqual(info.capacity, 256)

    def test_detect_absent_address(self):
        service = I2cService(i2c_factory=lambda: FakeI2C(256))
        with service:
            info = service.detect(0x51, addr_bytes=1)
        service.close()
        self.assertIsNone(info)

    def test_detect_finds_wrap_period(self):
        bus = FakeI2C(256)
        # A recognisable pattern makes the 128-byte wrap period visible.
        bus.mem[0:128] = bytes(range(128))
        bus.mem[128:256] = bytes(range(128))
        service = I2cService(i2c_factory=lambda: bus)
        with service:
            info = service.detect(0x50, addr_bytes=1)
        service.close()
        self.assertEqual(info.capacity, 128)


class VerifyTests(unittest.TestCase):
    def test_verify_reads_back_matching_bytes(self):
        bus = FakeI2C(256)
        service = I2cService(i2c_factory=lambda: bus)
        with service:
            service.write(0x50, 4, b"hello", page_size=8, verify=False)
            digest = service.verify(0x50, 4, b"hello", page_size=8)
        service.close()
        self.assertEqual(len(digest), 64)

    def test_verify_rejects_mismatch(self):
        from yafflasher.operations import VerifyError

        service = I2cService(i2c_factory=lambda: FakeI2C(256))
        with service:
            with self.assertRaises(VerifyError):
                service.verify(0x50, 0, b"expected")

    def test_offset_beyond_address_width_is_rejected(self):
        from yafflasher.operations import OperationError

        service = I2cService(i2c_factory=lambda: FakeI2C(256))
        with service:
            with self.assertRaises(OperationError) as cm:
                service.read(0x50, 0x100, 16, addr_bytes=1)
        service.close()
        self.assertIn("2 address bytes", str(cm.exception))

    def test_non_positive_page_size_is_rejected(self):
        from yafflasher.operations import OperationError

        service = I2cService(i2c_factory=lambda: FakeI2C(256))
        with service:
            with self.assertRaises(OperationError) as cm:
                service.write(0x50, 0, b"abc", page_size=0)
            with self.assertRaises(OperationError):
                service.verify(0x50, 0, b"abc", page_size=-8)
        service.close()
        self.assertIn("page size", str(cm.exception))


class EepromPageTests(unittest.TestCase):
    def test_eeprom_rejects_non_positive_page_size(self):
        from yafflasher.i2c import Eeprom

        with self.assertRaises(ValueError):
            Eeprom(FakeI2C(), 0x50, page_size=0)


if __name__ == "__main__":
    unittest.main()
