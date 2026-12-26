"""CLI tests for the I2C scanner, detect, and verify commands (fake bus)."""

from __future__ import annotations

import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import yafflasher.__main__ as cli  # noqa: E402
from tests.test_operations import FakeI2C  # noqa: E402


class CliI2cTests(unittest.TestCase):
    def setUp(self):
        self._orig_euid = os.geteuid
        os.geteuid = lambda: 0
        self._orig_cls = cli.CH341I2C
        self.bus = FakeI2C(256)
        cli.CH341I2C = lambda *a, **kw: self.bus

    def tearDown(self):
        os.geteuid = self._orig_euid
        cli.CH341I2C = self._orig_cls

    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cli.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_scan_grid_looks_like_i2cdetect(self):
        rc, out, _ = self.run_cli(["i2c", "scan"])
        self.assertEqual(rc, 0)
        self.assertIn("00: ", out)
        self.assertIn("50: ", out)
        self.assertIn("found: 0x50", out)
        self.assertIn("   0  1  2", out)

    def test_scan_plain_lists_addresses(self):
        rc, out, _ = self.run_cli(["i2c", "scan", "--plain"])
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), "0x50")

    def test_detect_prints_geometry_and_suggestions(self):
        self.bus.mem[0:256] = bytes(range(256))
        rc, out, _ = self.run_cli(["i2c", "detect", "--addr", "0x50"])
        self.assertEqual(rc, 0)
        self.assertIn("0x50", out)
        self.assertIn("256 B", out)
        self.assertIn("--addr-bytes 1", out)

    def test_detect_reports_absent_device(self):
        with self.assertRaises(SystemExit):
            self.run_cli(["i2c", "detect", "--addr", "0x51"])

    def test_verify_success_prints_digest(self):
        self.bus.mem[0:5] = b"hello"
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(b"hello")
            path = f.name
        try:
            rc, out, _ = self.run_cli(
                ["i2c", "verify", "--input", path, "--addr", "0x50"]
            )
        finally:
            os.unlink(path)
        self.assertEqual(rc, 0)
        self.assertIn("verify OK", out)
        self.assertIn("SHA-256", out)

    def test_verify_mismatch_fails(self):
        self.bus.mem[0:5] = b"other"
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(b"hello")
            path = f.name
        try:
            with self.assertRaises(SystemExit):
                self.run_cli(
                    ["i2c", "verify", "--input", path, "--addr", "0x50"]
                )
        finally:
            os.unlink(path)

    def test_read_refuses_out_of_range_offset_cleanly(self):
        with self.assertRaises(SystemExit) as caught:
            self.run_cli(["i2c", "read", "--addr", "0x50", "--offset", "-1"])
        self.assertIn("read refused", str(caught.exception))

    def test_verify_refuses_out_of_range_offset_cleanly(self):
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(b"hello")
            path = f.name
        try:
            with self.assertRaises(SystemExit) as caught:
                self.run_cli(
                    ["i2c", "verify", "--input", path, "--addr", "0x50",
                     "--offset", "0x100"]
                )
        finally:
            os.unlink(path)
        self.assertIn("verify refused", str(caught.exception))

    def test_write_refuses_out_of_range_offset_cleanly(self):
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(b"hello")
            path = f.name
        try:
            with self.assertRaises(SystemExit) as caught:
                self.run_cli(
                    ["i2c", "write", "--input", path, "--addr", "0x50",
                     "--offset", "0x100"]
                )
        finally:
            os.unlink(path)
        self.assertIn("write refused", str(caught.exception))

    def test_write_rejects_zero_page_size_cleanly(self):
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(b"hello")
            path = f.name
        try:
            with self.assertRaises(SystemExit) as caught:
                self.run_cli(
                    ["i2c", "write", "--input", path, "--addr", "0x50",
                     "--page-size", "0"]
                )
        finally:
            os.unlink(path)
        self.assertIn("write refused", str(caught.exception))
        self.assertIn("page size", str(caught.exception))

    def test_xfer_rejects_negative_read_length_cleanly(self):
        with self.assertRaises(SystemExit) as caught:
            self.run_cli(["i2c", "xfer", "--addr", "0x50", "--read", "-1"])
        self.assertIn("xfer refused", str(caught.exception))

    def test_read_length_zero_uses_detected_capacity(self):
        self.bus.mem[0:256] = bytes(range(256))
        rc, out, err = self.run_cli(
            ["i2c", "read", "--addr", "0x50", "--length", "0"]
        )
        self.assertEqual(rc, 0)
        self.assertIn("detected 256 bytes", err)
        self.assertIn("read 256 bytes", err)
        self.assertIn("00000000", out)


if __name__ == "__main__":
    unittest.main()
