"""Offline tests for the CH341 I2C stream encoder (no hardware needed)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from yafflasher.i2c import build_stream  # noqa: E402


class StreamEncodingTests(unittest.TestCase):
    def test_single_byte_write(self):
        stream, read_len = build_stream([(0x50, False, b"\x00\xAB")])
        self.assertEqual(stream, bytes.fromhex("aa 74 83 a0 00 ab 75 00"))
        self.assertEqual(read_len, 0)

    def test_random_read_two_bytes(self):
        stream, read_len = build_stream([
            (0x50, False, b"\x00"),
            (0x50, True, 2),
        ])
        self.assertEqual(stream, bytes.fromhex("aa 74 82 a0 00 74 81 a1 c1 c0 75 00"))
        self.assertEqual(read_len, 2)

    def test_probe_has_no_payload(self):
        stream, read_len = build_stream([(0x50, False, b"")])
        self.assertEqual(stream, bytes.fromhex("aa 74 81 a0 75 00"))
        self.assertEqual(read_len, 0)

    def test_long_write_is_segmented(self):
        data = bytes(range(60))
        stream, _ = build_stream([(0x50, False, data)])
        # Every 32-byte segment starts with 0xAA stream and ends with 0x00.
        self.assertEqual(stream[0], 0xAA)
        self.assertEqual(stream[-2:], bytes.fromhex("75 00"))
        self.assertGreaterEqual(len(stream), 32)
        streams = [i for i, b in enumerate(stream) if b == 0xAA and i % 32 == 0]
        self.assertGreaterEqual(len(streams), 2)


if __name__ == "__main__":
    unittest.main()
