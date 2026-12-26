"""Offline tests for the shared operation layer and GUI controller."""

from __future__ import annotations

import hashlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from yafflasher.operations import (  # noqa: E402
    I2cService,
    OperationError,
    SpiProbeResult,
    SpiService,
    VerifyError,
    WriteResult,
)


class FakeSPI:
    def __init__(self, size: int = 4096) -> None:
        self.mem = bytearray(b"\xff" * size)
        self.wel = False
        self.closed = False
        self.corrupt_reads = False

    def close(self) -> None:
        self.closed = True

    def xfer(self, tx, delay: int = 0) -> bytes:
        tx = bytes(tx)
        op = tx[0]
        if op == 0x9F:
            return b"\x00\xef\x40\x14"
        if op == 0x05:
            return bytes([0, 0x02 if self.wel else 0])
        if op == 0x06:
            self.wel = True
            return b""
        if op == 0x02:
            addr = (tx[1] << 16) | (tx[2] << 8) | tx[3]
            data = tx[4:]
            self.wel = False
            self.mem[addr : addr + len(data)] = data
            return b""
        if op == 0x03:
            addr = (tx[1] << 16) | (tx[2] << 8) | tx[3]
            n = len(tx) - 4
            if self.corrupt_reads:
                return tx[:4] + b"\x00" * n
            return tx[:4] + bytes(self.mem[addr : addr + n])
        if op == 0x20:
            addr = (tx[1] << 16) | (tx[2] << 8) | tx[3]
            self.mem[addr : addr + 4096] = b"\xff" * 4096
            return b""
        raise AssertionError(f"unhandled opcode 0x{op:02x}")


class FakeI2C:
    def __init__(self, size: int = 256) -> None:
        self.mem = bytearray(b"\xff" * size)
        self.closed = False

    def close(self) -> None:
        self.closed = True

    def transfer(self, messages):
        first = messages[0]
        payload = first[2]
        if not first[1] and len(messages) > 1 and messages[1][1]:
            off = payload[0]
            n = messages[1][2]
            return bytes(self.mem[off : off + n])
        if first[1]:
            return b"\x00" * int(payload)
        off = payload[0]
        data = payload[1:]
        self.mem[off : off + len(data)] = data
        return b""

    def probe(self, addr: int) -> bool:
        return addr == 0x50

    def scan(self, first: int, last: int):
        return [0x50]

    def scan_grid(self, first: int = 0x03, last: int = 0x77, progress=None):
        grid = [None] * 128
        addresses = [
            a for a in range(max(first, 0), min(last, 127) + 1)
            if a not in (0x00, 0x01, 0x02, 0x07) and not 0x78 <= a <= 0x7F
        ]
        for done, addr in enumerate(addresses, 1):
            grid[addr] = addr == 0x50
            if progress:
                progress(done, len(addresses))
        return grid

    def set_speed(self, speed: int) -> None:
        self.speed = speed


class SpiServiceTests(unittest.TestCase):
    def test_probe_decodes_chip(self):
        with SpiService(spi_factory=FakeSPI) as spi:
            result = spi.probe()
        self.assertIsInstance(result, SpiProbeResult)
        self.assertEqual(result.jedec, bytes.fromhex("ef4014"))
        self.assertEqual(result.chip.part_name, "W25Q80")
        self.assertFalse(result.busy)
        self.assertIn("ready", result.status_text)

    def test_write_verify_reports_digest(self):
        with SpiService(spi_factory=FakeSPI) as spi:
            result = spi.write(0, b"hello", verify=True)
        self.assertIsInstance(result, WriteResult)
        self.assertTrue(result.verified)
        self.assertEqual(result.sha256, hashlib.sha256(b"hello").hexdigest())

    def test_verify_mismatch_raises(self):
        fake = FakeSPI()
        fake.corrupt_reads = True
        with SpiService(spi_factory=lambda: fake) as spi:
            with self.assertRaises(VerifyError):
                spi.write(0, b"hello", verify=True)

    def test_read_rejects_negative_and_overflow(self):
        fake = FakeSPI()
        with SpiService(spi_factory=lambda: fake) as spi:
            with self.assertRaises(OperationError) as caught:
                spi.read(-1, 16)
            self.assertIn("must not be negative", str(caught.exception))
            with self.assertRaises(OperationError) as caught:
                spi.read(0, -1)
            with self.assertRaises(OperationError) as caught:
                spi.read(0xFFFFF0, 32)
            self.assertIn("16 MiB", str(caught.exception))
        self.assertEqual(fake.mem, b"\xff" * len(fake.mem))  # nothing read

    def test_read_at_the_16mib_boundary_is_allowed(self):
        with SpiService(spi_factory=lambda: FakeSPI(size=1 << 24)) as spi:
            self.assertEqual(spi.read(0xFFFFF0, 0x10), b"\xff" * 0x10)

    def test_erase_sector_rejects_out_of_range_offset(self):
        fake = FakeSPI()
        with SpiService(spi_factory=lambda: fake) as spi:
            for offset in (-1, 0x1000000):
                with self.assertRaises(OperationError):
                    spi.erase_sector(offset)
        self.assertEqual(fake.mem, b"\xff" * len(fake.mem))  # nothing erased

    def test_progress_is_reported(self):
        events = []
        with SpiService(spi_factory=FakeSPI) as spi:
            spi.read(0, 8192, progress=lambda label, done, total: events.append((label, done, total)))
        self.assertTrue(events)
        self.assertEqual(events[-1][0], "read")
        self.assertEqual(events[-1][1], events[-1][2])

    def test_verify_progress_is_reported_after_write(self):
        events = []
        with SpiService(spi_factory=FakeSPI) as spi:
            spi.write(
                0, b"hello", verify=True,
                progress=lambda label, done, total: events.append(
                    (label, done, total)
                ),
            )
        phases = [label for label, _, _ in events]
        self.assertIn("write", phases)
        self.assertIn("verify", phases)
        verify = [e for e in events if e[0] == "verify"]
        self.assertEqual(verify[-1][1], verify[-1][2])

    def test_close_releases_backend(self):
        fake = FakeSPI()
        spi = SpiService(spi_factory=lambda: fake).open()
        spi.close()
        self.assertTrue(fake.closed)

    def test_write_past_chip_capacity_is_refused(self):
        # JEDEC ef 40 14 is a 1 MiB W25Q80DV.
        fake = FakeSPI()
        with SpiService(spi_factory=lambda: fake) as spi:
            with self.assertRaises(OperationError) as caught:
                spi.write((1 << 20) - 8, b"0123456789abcdef")
        self.assertIn("1 MiB", str(caught.exception))
        self.assertEqual(len(fake.mem), 4096)  # nothing was programmed

    def test_write_past_0x12_chip_capacity_is_refused(self):
        # JEDEC ef 40 12 is a 256 KiB W25Q20; capacity_id 0x12 used to
        # decode as unknown, which silently disabled the overflow guard.
        class SmallChipSPI(FakeSPI):
            def xfer(self, tx, delay=0):
                if bytes(tx)[0] == 0x9F:
                    return b"\x00\xef\x40\x12"
                return super().xfer(tx, delay)

        fake = SmallChipSPI()
        with SpiService(spi_factory=lambda: fake) as spi:
            with self.assertRaises(OperationError) as caught:
                spi.write(0x40000, b"hello")
        self.assertIn("256 KiB", str(caught.exception))

    def test_write_within_capacity_is_allowed(self):
        fake = FakeSPI()
        with SpiService(spi_factory=lambda: fake) as spi:
            result = spi.write(16, b"hello", verify=True)
        self.assertEqual(result.length, 5)
        self.assertTrue(result.verified)

    def test_write_overflow_can_be_forced(self):
        fake = FakeSPI()
        with SpiService(spi_factory=lambda: fake) as spi:
            result = spi.write(
                (1 << 20) - 8, b"0123456789abcdef", allow_overflow=True
            )
        self.assertEqual(result.length, 16)


class I2cServiceTests(unittest.TestCase):
    def test_scan_and_probe(self):
        with I2cService(i2c_factory=FakeI2C) as i2c:
            self.assertEqual(i2c.scan(), [0x50])
            self.assertTrue(i2c.probe(0x50))
            self.assertFalse(i2c.probe(0x51))

    def test_xfer_writes_and_reads(self):
        with I2cService(i2c_factory=FakeI2C) as i2c:
            i2c.xfer(0x50, write=b"\x00\xab")
            self.assertEqual(i2c.xfer(0x50, write=b"\x00", read=2), b"\xab\xff")

    def test_eeprom_write_verify(self):
        with I2cService(i2c_factory=FakeI2C) as i2c:
            result = i2c.write(0x50, 0, b"abc", page_size=8, verify=True)
        self.assertTrue(result.verified)
        self.assertEqual(result.sha256, hashlib.sha256(b"abc").hexdigest())

    def test_non_positive_page_size_is_refused(self):
        with I2cService(i2c_factory=FakeI2C) as i2c:
            with self.assertRaises(OperationError) as caught:
                i2c.write(0x50, 0, b"abc", page_size=0)
            self.assertIn("page size", str(caught.exception))
            with self.assertRaises(OperationError):
                i2c.verify(0x50, 0, b"abc", page_size=-8)

    def test_xfer_rejects_negative_read_length(self):
        bus = FakeI2C(256)
        snapshot = bytes(bus.mem)
        with I2cService(i2c_factory=lambda: bus) as i2c:
            with self.assertRaises(ValueError) as caught:
                i2c.xfer(0x50, write=b"\x00", read=-1)
            self.assertIn("non-negative", str(caught.exception))
            with self.assertRaises(ValueError):
                i2c.xfer(0x50, read=-4)
        # nothing reached the bus
        self.assertEqual(bytes(bus.mem), snapshot)

if __name__ == "__main__":
    unittest.main()
