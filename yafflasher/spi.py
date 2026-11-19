"""Thin, dependency-free wrapper around Linux spidev.

The kernel on the test machine (Omarchy, 7.2.x) defines ``SPI_IOC_MESSAGE``
as ``_IOW`` rather than ``_IOWR``, and ``struct spi_ioc_transfer`` contains a
``word_delay_usecs`` field, so this module encodes the ioctl and the struct
explicitly instead of relying on a third-party binding that may assume the
more common layout.
"""

from __future__ import annotations

import ctypes
import fcntl
import struct
from typing import Union

SPI_IOC_MAGIC = ord("k")
_IOC_WRITE = 1
_IOC_READ = 2


def _ioc(direction: int, nr: int, size: int) -> int:
    return (direction << 30) | (SPI_IOC_MAGIC << 8) | nr | (size << 16)


SPI_IOC_RD_MODE = _ioc(_IOC_READ, 1, 1)
SPI_IOC_WR_MODE = _ioc(_IOC_WRITE, 1, 1)
SPI_IOC_RD_BITS_PER_WORD = _ioc(_IOC_READ, 3, 1)
SPI_IOC_WR_BITS_PER_WORD = _ioc(_IOC_WRITE, 3, 1)
SPI_IOC_RD_MAX_SPEED_HZ = _ioc(_IOC_READ, 4, 4)
SPI_IOC_WR_MAX_SPEED_HZ = _ioc(_IOC_WRITE, 4, 4)
# sizeof(struct spi_ioc_transfer) == 32 on this kernel:
#   u64 tx_buf; u64 rx_buf; u32 len; u32 speed_hz; u16 delay_usecs;
#   u8 bits_per_word; u8 cs_change; u8 tx_nbits; u8 rx_nbits;
#   u8 word_delay_usecs; u8 pad;
SPI_IOC_MESSAGE = _ioc(_IOC_WRITE, 0, 32)
_XFER_FMT = "QQIIHBBBBBB"


class SPIError(OSError):
    """Raised when an spidev ioctl fails."""


class SPI:
    """A simple full-duplex spidev client.

    Args:
        path: spidev character device (usually ``/dev/spidev0.0``).
        mode: SPI mode (CPOL/CPHA). Most SPI NOR flash uses mode 0.
        bits: bits per word; NOR flash uses 8.
        speed: bus clock in Hz. The bit-banged CH341 driver is slow; start
            at or below 1 MHz when diagnosing.
    """

    def __init__(
        self,
        path: str = "/dev/spidev0.0",
        mode: int = 0,
        bits: int = 8,
        speed: int = 1_000_000,
    ) -> None:
        self.path = path
        self.fd = open(path, "r+b", buffering=0)
        try:
            fcntl.ioctl(self.fd, SPI_IOC_WR_MODE, struct.pack("B", mode))
            fcntl.ioctl(self.fd, SPI_IOC_WR_BITS_PER_WORD, struct.pack("B", bits))
            fcntl.ioctl(self.fd, SPI_IOC_WR_MAX_SPEED_HZ, struct.pack("I", speed))
            self.mode = fcntl.ioctl(self.fd, SPI_IOC_RD_MODE, b"\x00")[0]
            self.bits = fcntl.ioctl(
                self.fd, SPI_IOC_RD_BITS_PER_WORD, b"\x00"
            )[0]
            self.speed = struct.unpack(
                "I", fcntl.ioctl(self.fd, SPI_IOC_RD_MAX_SPEED_HZ, b"\x00" * 4)
            )[0]
        except Exception:
            self.fd.close()
            raise

    def __enter__(self) -> "SPI":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def xfer(self, tx: Union[bytes, bytearray], delay: int = 0) -> bytes:
        """Send ``tx`` and return the bytes sampled on MISO at the same time.

        A single spi_ioc_transfer keeps chip-select asserted for the whole
        command, which is required by SPI NOR flash command framing.
        """
        tx = bytes(tx)
        n = len(tx)
        if n == 0:
            return b""
        tx_arr = (ctypes.c_uint8 * n).from_buffer_copy(tx)
        rx_arr = (ctypes.c_uint8 * n)()
        packet = struct.pack(
            _XFER_FMT,
            ctypes.addressof(tx_arr),
            ctypes.addressof(rx_arr),
            n,
            self.speed,
            delay,
            self.bits,
            0,  # cs_change
            0,  # tx_nbits
            0,  # rx_nbits
            0,  # word_delay_usecs
            0,  # pad
        )
        fcntl.ioctl(self.fd, SPI_IOC_MESSAGE, packet)
        return bytes(rx_arr)

    def close(self) -> None:
        if not self.fd.closed:
            self.fd.close()

    def __repr__(self) -> str:
        return (
            f"SPI(path={self.path!r}, mode={self.mode}, "
            f"bits={self.bits}, speed={self.speed} Hz)"
        )
