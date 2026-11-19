"""Direct CH341 SPI implementation (port of flashrom's ch341a_spi driver).

The in-kernel ``spi-ch341`` driver times out on some CH341B boards. This
backend talks to the CH341 over libusb using its native UIO/SPI stream
commands, exactly as flashrom does, and bit-reverses each byte because the
CH341 shifts data LSB-first.
"""

from __future__ import annotations

from typing import Optional

from .ch341_usb import CH341USB, CH341Error

CMD_UIO_STREAM = 0xAB
CMD_UIO_STM_OUT = 0x80
CMD_UIO_STM_DIR = 0x40
CMD_UIO_STM_END = 0x20
CMD_SPI_STREAM = 0xA8
CMD_I2C_STREAM = 0xAA
CMD_I2C_STM_SET = 0x60
CMD_I2C_STM_END = 0x00

PACKET_SIZE = 32
MAX_PAYLOAD = PACKET_SIZE - 1  # 31 data bytes per USB packet

_REVERSE = bytes(int(f"{i:08b}"[::-1], 2) for i in range(256))


class CH341SPI:
    """Drop-in replacement for :class:`yafflasher.spi.SPI` using libusb.

    ``xfer`` has the same semantics as spidev: send ``tx`` (including any
    dummy bytes) and return the bytes sampled simultaneously. Callers strip
    the command/address prefix themselves, just as with spidev.
    """

    def __init__(self, usb: Optional[CH341USB] = None, speed: int = 1) -> None:
        self.usb = usb or CH341USB()
        self.speed = speed
        # config_stream(): I2C stream command used to select bus speed/width.
        self.usb.bulk_out(bytes((CMD_I2C_STREAM, CMD_I2C_STM_SET | (speed & 0x07), CMD_I2C_STM_END)))
        # enable_pins(): CS high, SCK low, DOUT high; enable 6 output pins.
        self.usb.bulk_out(bytes((CMD_UIO_STREAM, CMD_UIO_STM_OUT | 0x37,
                                 CMD_UIO_STM_DIR | 0x3F, CMD_UIO_STM_END)))
        self.mode = 0
        self.bits = 8
        self.path = "ch341_usb"

    def __enter__(self) -> "CH341SPI":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @staticmethod
    def _chip_select_packet() -> bytes:
        # Deassert then assert CS in one 32-byte UIO packet.
        seq = bytes((CMD_UIO_STREAM,
                     CMD_UIO_STM_OUT | 0x37,
                     CMD_UIO_STM_OUT | 0x37,
                     CMD_UIO_STM_OUT | 0x37,
                     CMD_UIO_STM_OUT | 0x36,
                     CMD_UIO_STM_END))
        return seq + bytes(PACKET_SIZE - len(seq))

    def xfer(self, tx: bytes, delay: int = 0) -> bytes:
        tx = bytes(tx)
        n = len(tx)
        if n == 0:
            return b""

        packets = (n + MAX_PAYLOAD - 1) // MAX_PAYLOAD
        out = bytearray(self._chip_select_packet())
        pos = 0
        for _ in range(packets):
            take = min(MAX_PAYLOAD, n - pos)
            out.append(CMD_SPI_STREAM)
            out.extend(_REVERSE[b] for b in tx[pos : pos + take])
            pos += take

        rx = self.usb.bulk_transfer(out, n)
        return bytes(_REVERSE[b] for b in rx[:n])

    def close(self) -> None:
        # Disable output pins, mirroring flashrom's shutdown.
        try:
            self.usb.bulk_out(bytes((CMD_UIO_STREAM, CMD_UIO_STM_OUT | 0x37,
                                     CMD_UIO_STM_DIR | 0x00, CMD_UIO_STM_END)))
        finally:
            self.usb.close()

    def __repr__(self) -> str:
        return f"CH341SPI(speed_code={self.speed})"
