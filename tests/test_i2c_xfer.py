"""Offline tests for the general-purpose I2C xfer framing (no hardware)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from yafflasher.ch341_usb import (  # noqa: E402
    CMD_I2C_STM_END,
    CMD_I2C_STM_STA,
    CMD_I2C_STM_STO,
    SEG_SIZE,
)
from yafflasher.i2c import SPEEDS, build_stream  # noqa: E402


class CombinedXferTests(unittest.TestCase):
    def test_write_then_read_framing(self):
        stream, read_len = build_stream([
            (0x48, False, b"\x10\x20"),
            (0x48, True, 3),
        ])
        self.assertEqual(read_len, 3)
        # Starts with a stream segment; ends with STOP + END.
        self.assertEqual(stream[0], 0xAA)
        self.assertEqual(stream[-2:], bytes((CMD_I2C_STM_STO, CMD_I2C_STM_END)))
        # START appears twice: once for the write, once for the read restart.
        starts = [i for i, b in enumerate(stream) if b == CMD_I2C_STM_STA]
        self.assertEqual(len(starts), 2)

    def test_write_only(self):
        stream, read_len = build_stream([(0x27, False, b"\xAB")])
        self.assertEqual(read_len, 0)
        self.assertEqual(stream[-2:], bytes((CMD_I2C_STM_STO, CMD_I2C_STM_END)))
        # Address byte written is addr<<1 (write bit 0).
        self.assertIn(0x27 << 1, stream)

    def test_read_only(self):
        stream, read_len = build_stream([(0x5A, True, 1)])
        self.assertEqual(read_len, 1)
        # Read address byte has bit 0 set.
        self.assertIn((0x5A << 1) | 1, stream)


class SegmentationTests(unittest.TestCase):
    @staticmethod
    def _is_subsequence(payload: bytes, stream: bytes) -> bool:
        it = iter(stream)
        return all(b in it for b in payload)

    def test_large_write_segments_are_well_formed(self):
        # 200-byte write forces several 32-byte USB segments.
        payload = bytes(range(200))
        stream, read_len = build_stream([(0x50, False, payload)])
        self.assertEqual(read_len, 0)
        self.assertEqual(stream[0], 0xAA, "stream must start with stream cmd")
        self.assertEqual(stream[-2:], bytes((CMD_I2C_STM_STO, CMD_I2C_STM_END)))
        # Multiple segments: more than one 0xAA stream header.
        headers = [i for i, b in enumerate(stream) if b == 0xAA]
        self.assertGreaterEqual(len(headers), 2)
        # Every segment ends with END within SEG_SIZE bytes of its header.
        for h in headers:
            tail = stream[h:h + SEG_SIZE]
            self.assertIn(CMD_I2C_STM_END, tail,
                          f"segment at {h} must terminate within SEG_SIZE")
        # All payload bytes survive, in order, in the emitted stream.
        self.assertTrue(self._is_subsequence(payload, stream))

    def test_large_read_splits_into_32_byte_chunks(self):
        n = 100  # three chunks: 32, 32, 32, then final 4
        stream, read_len = build_stream([(0x50, True, n)])
        self.assertEqual(read_len, n)
        starts = [i for i, b in enumerate(stream) if b == CMD_I2C_STM_STA]
        # Each >32-byte read chunk restarts with a repeated START.
        self.assertGreaterEqual(len(starts), 4)

    def test_combined_large_xfer(self):
        stream, read_len = build_stream([
            (0x50, False, bytes(64)),
            (0x50, True, 64),
        ])
        self.assertEqual(read_len, 64)
        self.assertEqual(stream[-2:], bytes((CMD_I2C_STM_STO, CMD_I2C_STM_END)))
        # Segment boundaries: more than one 0xAA header proves segmentation.
        self.assertEqual(stream[0], 0xAA)
        headers = [i for i, b in enumerate(stream) if b == 0xAA]
        self.assertGreaterEqual(len(headers), 2)


class SpeedTableTests(unittest.TestCase):
    def test_speed_names_map_to_ch341_codes(self):
        self.assertEqual(SPEEDS["20k"], 0)
        self.assertEqual(SPEEDS["100k"], 1)
        self.assertEqual(SPEEDS["400k"], 2)
        self.assertEqual(SPEEDS["750k"], 3)


if __name__ == "__main__":
    unittest.main()
