"""Offline tests for the direct CH341 SPI backend framing."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from yafflasher.ch341_spi import CH341SPI, MAX_PAYLOAD, PACKET_SIZE  # noqa: E402


def rev(byte: int) -> int:
    """Reverse the bit order of one byte (CH341 shifts LSB-first)."""
    return int(f"{byte:08b}"[::-1], 2)


class FakeUSB:
    """Minimal stand-in for CH341USB that records outgoing packets."""

    def __init__(self, reply: bytes) -> None:
        self.reply = reply
        self.sent = []

    def bulk_out(self, data):
        self.sent.append(bytes(data))
        return len(data)

    def bulk_in(self, length):
        return b""

    def bulk_transfer(self, out_data, read_len):
        self.sent.append(bytes(out_data))
        return self.reply[:read_len]

    def close(self):
        pass


class CH341SPITests(unittest.TestCase):
    def test_chip_select_packet(self):
        packet = CH341SPI._chip_select_packet()
        self.assertEqual(len(packet), PACKET_SIZE)
        self.assertEqual(packet[:6], bytes.fromhex("ab b7 b7 b7 b6 20"))

    def test_xfer_framing_and_bit_reversal(self):
        payload = bytes.fromhex("9f 00 00 00")
        wire_reply = bytes(rev(b) for b in bytes.fromhex("ef 40 14 00"))
        usb = FakeUSB(wire_reply)
        spi = CH341SPI(usb=usb)

        self.assertEqual(spi.xfer(payload), bytes.fromhex("ef 40 14 00"))

        # Config stream, pin enable, then one combined CS + SPI-stream packet.
        self.assertEqual(len(usb.sent), 3)
        self.assertEqual(
            usb.sent[2],
            CH341SPI._chip_select_packet() + bytes([0xA8]) + bytes(rev(b) for b in payload),
        )

    def test_large_transfer_is_chunked(self):
        payload = bytes(256)
        usb = FakeUSB(bytes(256))
        spi = CH341SPI(usb=usb)
        spi.xfer(payload)
        out = usb.sent[2]
        self.assertEqual(out[:PACKET_SIZE], CH341SPI._chip_select_packet())

        stream = out[PACKET_SIZE:]
        packets = []
        pos = 0
        while pos < len(stream):
            take = min(MAX_PAYLOAD, len(stream) - pos - 1)
            packets.append(stream[pos : pos + 1 + take])
            pos += 1 + take

        self.assertEqual(len(packets), (256 + MAX_PAYLOAD - 1) // MAX_PAYLOAD)
        self.assertTrue(all(p[0] == 0xA8 for p in packets))
        self.assertTrue(all(len(p) == 1 + MAX_PAYLOAD for p in packets[:-1]))


if __name__ == "__main__":
    unittest.main()
