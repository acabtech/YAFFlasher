"""Offline tests for SPI NOR command framing (no hardware needed)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from yafflasher.flash import ChipInfo, NorFlash  # noqa: E402


class FakeSPI:
    def __init__(self):
        self.sent = []

    def xfer(self, tx, delay=0):
        self.sent.append(bytes(tx))
        # RDSR -> [dummy, status=0] (not busy); everything else -> 0xFF
        return b"\x00\x00" if tx[0] == 0x05 else b"\xff" * len(tx)


class FlashCommandTests(unittest.TestCase):
    def setUp(self):
        self.spi = FakeSPI()
        self.flash = NorFlash(self.spi)

    def test_jedec_id(self):
        info = self.flash.jedec_id()
        self.assertEqual(self.spi.sent[0], bytes.fromhex("9f 00 00 00"))
        self.assertEqual(info.jedec, b"\xff\xff\xff")

    def test_density_includes_0x12(self):
        # 0x12 is a real density (256 KiB, e.g. W25Q20), not "unknown".
        self.assertEqual(ChipInfo(0xEF, 0x40, 0x12).density_bytes, 256 * 1024)
        self.assertIsNone(ChipInfo(0xEF, 0x40, 0x11).density_bytes)

    def test_read(self):
        self.flash.read(0x123456, 3)
        self.assertEqual(self.spi.sent[0], bytes.fromhex("03 12 34 56 00 00 00"))

    def test_page_program_does_write_enable(self):
        self.flash.page_program(0x10, b"\xaa\xbb")
        self.assertEqual(self.spi.sent[0], bytes.fromhex("06"))
        self.assertEqual(self.spi.sent[1], bytes.fromhex("02 00 00 10 aa bb"))

    def test_page_program_rejects_page_boundary_crossing(self):
        with self.assertRaises(ValueError):
            self.flash.page_program(0xFE, b"\x01\x02\x03\x04")

    def test_page_program_allows_page_aligned_fill(self):
        self.flash.page_program(0x100, bytes(256))
        self.assertEqual(self.spi.sent[1][0], 0x02)

    def test_sector_erase_does_write_enable(self):
        self.flash.erase_sector(0x2000)
        self.assertEqual(self.spi.sent[0], bytes.fromhex("06"))
        self.assertEqual(self.spi.sent[1], bytes.fromhex("20 00 20 00"))

    def test_chip_erase(self):
        self.flash.erase_chip()
        self.assertEqual(self.spi.sent[0], bytes.fromhex("06"))
        self.assertEqual(self.spi.sent[1], bytes.fromhex("c7"))

    def test_chip_erase_uses_dedicated_timeout(self):
        # Full-chip erase needs far longer than the 10 s page-program
        # default (W25Q128 typical ~25 s, spec max ~200 s).
        timeouts = []
        orig_wait = self.flash.wait_ready
        self.flash.wait_ready = \
            lambda timeout=10.0, poll=0.0001: timeouts.append(timeout)
        try:
            self.flash.erase_chip()
        finally:
            self.flash.wait_ready = orig_wait
        self.assertEqual(timeouts, [300.0])


if __name__ == "__main__":
    unittest.main()
