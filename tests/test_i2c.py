"""Offline tests for the CH341 I2C stream encoder (no hardware needed)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from yafflasher.ch341_usb import (  # noqa: E402
    CMD_I2C_STM_END,
    CMD_I2C_STM_STO,
    SEG_SIZE,
)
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

    def test_write_exactly_filling_segment_keeps_sto_end_in_bounds(self):
        # A payload that fills a segment exactly must not push the trailing
        # STOP + END bytes past the 32-byte CH341 segment limit.
        stream, read_len = build_stream([(0x50, False, bytes(range(27)))])
        self.assertEqual(read_len, 0)
        # First segment fills up on payload and is terminated with END;
        # STOP + END continue in a fresh segment (new 0xAA header).
        self.assertEqual(stream[-2:], bytes((CMD_I2C_STM_STO, CMD_I2C_STM_END)))
        # The header 0xAA is followed by a segment whose END lands within
        # SEG_SIZE bytes, and the very last bytes are a fresh 0xAA + STO + END.
        self.assertEqual(stream[0], 0xAA)
        self.assertIn(CMD_I2C_STM_END, stream[0:SEG_SIZE])
        self.assertEqual(len(stream), 35)  # 30-byte payload seg + END + AA + STO + END

    def test_combined_write_read_boundary_keeps_segments_in_bounds(self):
        # Write+read chunk sizes chosen so the final read chunk fills its
        # segment; the trailing STOP+END must overflow into a new segment.
        stream, read_len = build_stream([
            (0x50, False, bytes(range(26))),
            (0x50, True, 32),
        ])
        self.assertEqual(read_len, 32)
        self.assertEqual(stream[-2:], bytes((CMD_I2C_STM_STO, CMD_I2C_STM_END)))
        # No segment may overflow: every 0xAA header's segment must contain
        # an END within SEG_SIZE bytes of the header.
        for h in [i for i, b in enumerate(stream) if b == 0xAA]:
            self.assertIn(CMD_I2C_STM_END, stream[h:h + SEG_SIZE],
                          f"segment at {h} overflows SEG_SIZE")


if __name__ == "__main__":
    unittest.main()
