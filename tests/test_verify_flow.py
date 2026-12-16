"""Offline tests for the write --verify flow (no hardware needed).

Exercises the CLI verify path through fake SPI/I2C objects, plus the
shared ``_verify_readback`` helper: success, mismatch, and digest output.
"""

from __future__ import annotations

import hashlib
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from yafflasher.__main__ import (  # noqa: E402
    _build_parser,
    _output,
    _verify_readback,
    main,
)
from yafflasher.flash import NorFlash
from yafflasher.i2c import Eeprom


class FakeSPI:
    """Minimal SPI NOR backed by a bytearray, driven by command bytes."""

    PAGE = 256

    def __init__(self, size: int = 4096, contents: bytes | None = None) -> None:
        self.mem = bytearray(contents or b"\xff" * size)
        self.wel = False

    # spidev-compatible constructor
    def __init__(self, path: str = "", mode: int = 0, bits: int = 8,
                 speed: int = 0, size: int = 4096, contents: bytes | None = None):
        self.mem = bytearray(contents or b"\xff" * size)
        self.wel = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def xfer(self, tx, delay: int = 0) -> bytes:
        tx = bytes(tx)
        op = tx[0]
        if op == 0x9F:  # JEDEC ID
            return b"\x00\xef\x40\x14"
        if op == 0x05:  # RDSR -> never busy, WEL mirrors state
            return bytes([0, 0x02 if self.wel else 0])
        if op == 0x06:  # WREN
            self.wel = True
            return b""
        if op == 0x04:  # WRDI
            self.wel = False
            return b""
        if op == 0x02:  # PAGE PROGRAM
            addr = (tx[1] << 16) | (tx[2] << 8) | tx[3]
            data = tx[4:]
            self.wel = False
            self.mem[addr : addr + len(data)] = data
            return b""
        if op in (0x03,):  # READ
            addr = (tx[1] << 16) | (tx[2] << 8) | tx[3]
            n = len(tx) - 4
            return tx[:4] + bytes(self.mem[addr : addr + n])
        raise AssertionError(f"unhandled opcode 0x{op:02x}")


class FakeI2C:
    """EEPROM-backed fake of CH341I2C.transfer()-level interface."""

    def __init__(self, size: int = 256) -> None:
        self.mem = bytearray(b"\xff" * size)
        self.writes = []  # (payload bytes) history for boundary assertions

    def transfer(self, messages):
        first = messages[0]
        payload = first[2]
        # Combined read: write-flag False with an address, then a read message.
        if not first[1] and len(messages) > 1 and messages[1][1]:
            off = payload[0]
            n = messages[1][2]  # read length is an int
            return bytes(self.mem[off : off + n])
        if first[1]:  # pure read (not used by Eeprom today)
            return b"\x00" * len(payload)
        # write: payload is word address byte + data
        off = payload[0]
        data = payload[1:]
        self.writes.append((off, bytes(data)))
        self.mem[off : off + len(data)] = data
        return b""

    def probe(self, addr: int) -> bool:
        return True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class TestVerifyReadback(unittest.TestCase):
    def test_success_returns_digest(self):
        spi = FakeSPI(contents=b"\xff" * 4096)
        flash = NorFlash(spi)
        data = b"hello flash"
        flash.program(0, data, )
        digest = _verify_readback(flash.read, 0, data)
        self.assertEqual(digest, hashlib.sha256(data).hexdigest())

    def test_mismatch_exits(self):
        data = b"hello flash"
        wrong = b"junk" + b"\xff" * (len(data) - 4)
        spi = FakeSPI(contents=wrong + b"\xff" * (4096 - len(wrong)))
        flash = NorFlash(spi)
        with self.assertRaises(SystemExit) as cm:
            _verify_readback(flash.read, 0, data)
        self.assertIn("verify FAILED", str(cm.exception))

    def test_parser_accepts_verify_flags(self):
        p = _build_parser()
        args = p.parse_args(
            ["spi", "--backend", "usb", "write", "--input", "x.bin", "--verify"]
        )
        self.assertTrue(args.verify)
        args = p.parse_args(
            ["i2c", "write", "--input", "x.bin", "--page-size", "8", "--verify"]
        )
        self.assertTrue(args.verify)
        args = p.parse_args(
            ["spi", "--backend", "usb", "erase", "--chip", "--erase-timeout", "600"]
        )
        self.assertEqual(args.erase_timeout, 600.0)


class TestUnalignedPageWrites(unittest.TestCase):
    """Regression: an unaligned start offset must not skip bytes at the
    first page boundary (the loop must advance by the chunk actually
    consumed, not by a fixed page-size stride)."""

    def test_spi_nor_program_unaligned_offset(self):
        spi = FakeSPI(contents=b"\xff" * 4096)
        flash = NorFlash(spi)
        data = bytes(i % 256 for i in range(300))
        flash.program(10, data)
        self.assertEqual(bytes(spi.mem[10:10 + len(data)]), data)

    def test_i2c_eeprom_write_unaligned_offset(self):
        eeprom = Eeprom(FakeI2C(), addr=0x50, page_size=8)
        data = bytes(range(16))
        eeprom.write(1, data)
        self.assertEqual(bytes(eeprom.i2c.mem[1:1 + len(data)]), data)


class TestReadOutputChecksum(unittest.TestCase):
    def test_checksum_is_reported_before_the_dump(self):
        data = b"\x01\x02\x03\x04"
        with redirect_stdout(io.StringIO()) as out, \
                redirect_stderr(io.StringIO()) as err:
            _output(data, None)
        self.assertIn(hashlib.sha256(data).hexdigest(), err.getvalue())
        self.assertIn("read 4 bytes", err.getvalue())
        self.assertIn("00000000", out.getvalue())

    def test_checksum_is_reported_before_saving(self):
        data = b"saved bytes"
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "dump.bin")
            with redirect_stderr(io.StringIO()) as err:
                _output(data, path)
            with open(path, "rb") as f:
                self.assertEqual(f.read(), data)
        self.assertIn(hashlib.sha256(data).hexdigest(), err.getvalue())


class TestCliEndToEnd(unittest.TestCase):
    """Drive main() with fake transports patched in."""

    def setUp(self):
        # CLI main() refuses to run unprivileged; bypass for offline tests.
        self._orig_euid = os.geteuid
        os.geteuid = lambda: 0
        self.tmpdir = tempfile.mkdtemp()
        self.input_path = os.path.join(self.tmpdir, "payload.bin")
        self.data = b"verify-me-please"
        with open(self.input_path, "wb") as f:
            f.write(self.data)

    def tearDown(self):
        os.geteuid = self._orig_euid
        for name in os.listdir(self.tmpdir):
            os.unlink(os.path.join(self.tmpdir, name))
        os.rmdir(self.tmpdir)

    def test_spi_write_verify_roundtrip(self, ):
        import yafflasher.__main__ as m
        fake = FakeSPI()
        orig_open = open

        def fake_spi_factory():
            return fake

        # patch the lazy import
        import yafflasher.ch341_spi as cs
        orig_cls = cs.CH341SPI
        cs.CH341SPI = fake_spi_factory
        try:
            rc = main(["spi", "--backend", "usb", "write",
                       "--input", self.input_path, "--verify"])
        finally:
            cs.CH341SPI = orig_cls
        self.assertEqual(rc, 0)
        self.assertEqual(bytes(fake.mem[: len(self.data)]), self.data)

    def test_i2c_write_verify_roundtrip(self):
        import yafflasher.__main__ as m
        orig_cls = m.CH341I2C
        fake = FakeI2C()
        m.CH341I2C = lambda *a, **kw: fake
        try:
            rc = m.main(["i2c", "write", "--addr", "0x50", "--input",
                         self.input_path, "--page-size", "8", "--verify"])
        finally:
            m.CH341I2C = orig_cls
        self.assertEqual(rc, 0)
        self.assertEqual(bytes(fake.mem[: len(self.data)]), self.data)
        # page-boundary respected: no page write exceeds 8 bytes
        for off, data in fake.writes:
            self.assertLessEqual(len(data), 8)
            self.assertLessEqual((off % 8) + len(data), 8)


if __name__ == "__main__":
    unittest.main()
