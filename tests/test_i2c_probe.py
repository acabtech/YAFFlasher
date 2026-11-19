"""Offline test for I2C address-probe ACK handling."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from yafflasher.i2c import CH341I2C  # noqa: E402


class FakeUSB:
    def __init__(self, status):
        self.status = status
        self.sent = []

    def set_speed(self, speed):
        self.speed = speed

    def bulk_out(self, data):
        self.sent.append(bytes(data))
        return len(data)

    def bulk_in(self, length):
        return bytes([self.status] * length)

    def close(self):
        pass


class ProbeTests(unittest.TestCase):
    def test_ack_detected(self):
        usb = FakeUSB(0x00)
        self.assertTrue(CH341I2C(usb).probe(0x50))
        self.assertEqual(usb.sent[0], bytes.fromhex("aa 74 80 a0 75 00"))

    def test_nack_detected(self):
        self.assertFalse(CH341I2C(FakeUSB(0x80)).probe(0x50))


if __name__ == "__main__":
    unittest.main()
