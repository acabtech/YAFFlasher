"""High-level operations for 24-bit-address SPI NOR flash chips.

Only the standard command set is used. Chips larger than 16 MiB generally
require a 4-byte address mode and are not handled here.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Optional

from .spi import SPI

CMD = {
    "WREN": 0x06,
    "WRDI": 0x04,
    "RDSR": 0x05,
    "WRSR": 0x01,
    "READ": 0x03,
    "FAST_READ": 0x0B,
    "PAGE_PROGRAM": 0x02,
    "SECTOR_ERASE_4K": 0x20,
    "BLOCK_ERASE_32K": 0x52,
    "BLOCK_ERASE_64K": 0xD8,
    "CHIP_ERASE": 0xC7,
    "JEDEC_ID": 0x9F,
    "READ_SIGNATURE": 0xAB,
}

STATUS_BUSY = 0x01
STATUS_WEL = 0x02


@dataclass
class ChipInfo:
    manufacturer_id: int
    memory_type: int
    capacity_id: int

    @property
    def jedec(self) -> bytes:
        return bytes((self.manufacturer_id, self.memory_type, self.capacity_id))

    @property
    def density_bytes(self) -> Optional[int]:
        if self.capacity_id < 0x12 or self.capacity_id > 0x3F:
            return None
        return 1 << self.capacity_id

    def __str__(self) -> str:
        size = self.density_bytes
        human = f"{size // 1024 // 1024} MiB" if size else "unknown"
        return (
            f"JEDEC {self.jedec.hex(' ')} "
            f"(manufacturer=0x{self.manufacturer_id:02x}, "
            f"type=0x{self.memory_type:02x}, "
            f"capacity=0x{self.capacity_id:02x}, {human})"
        )


class NorFlash:
    def __init__(self, spi: SPI, page_size: int = 256) -> None:
        self.spi = spi
        self.page_size = page_size

    @staticmethod
    def _addr24(offset: int) -> bytes:
        if not 0 <= offset <= 0xFFFFFF:
            raise ValueError("24-bit address out of range")
        return offset.to_bytes(3, "big")

    def jedec_id(self) -> ChipInfo:
        raw = self.spi.xfer(bytes([CMD["JEDEC_ID"], 0, 0, 0]))[1:]
        return ChipInfo(*raw)

    def status(self) -> int:
        return self.spi.xfer(bytes([CMD["RDSR"], 0]))[1]

    def is_busy(self) -> bool:
        return bool(self.status() & STATUS_BUSY)

    def wait_ready(self, timeout: float = 10.0, poll: float = 0.0001) -> None:
        """Poll the status register until the busy bit clears.

        A 10 ms poll interval cost ~9 ms per page program on a W25Q80DV
        (4096 pages = ~37 s of pure sleeping). flashrom uses ~100 us, so we
        match that. Each status read is itself ~0.15 ms over USB, so the
        effective interval is ~0.25 ms — tight enough to catch the ~1 ms
        tail of a page program without hammering the bus.
        """
        deadline = time.monotonic() + timeout
        while self.is_busy():
            if time.monotonic() > deadline:
                raise TimeoutError("flash did not leave busy state")
            time.sleep(poll)

    def read(self, offset: int, length: int,
             progress: Optional[Callable[[int, int], None]] = None) -> bytes:
        total, done = length, 0
        chunks = []
        while length:
            chunk = min(length, 4096)
            chunks.append(
                self.spi.xfer(bytes([CMD["READ"]]) + self._addr24(offset) + b"\x00" * chunk)[4:]
            )
            offset += chunk
            length -= chunk
            done += chunk
            if progress is not None:
                progress(done, total)
        return b"".join(chunks)

    def write_enable(self) -> None:
        self.spi.xfer(bytes([CMD["WREN"]]))

    def write_disable(self) -> None:
        self.spi.xfer(bytes([CMD["WRDI"]]))

    def page_program(self, offset: int, data: bytes) -> None:
        if len(data) > self.page_size:
            raise ValueError("page program exceeds page size")
        if (offset % self.page_size) + len(data) > self.page_size:
            raise ValueError("page program crosses page boundary")
        if not data:
            return
        self.write_enable()
        self.spi.xfer(bytes([CMD["PAGE_PROGRAM"]]) + self._addr24(offset) + bytes(data))
        self.wait_ready()

    def program(self, offset: int, data: bytes, verify: bool = True,
                progress: Optional[Callable[[int, int], None]] = None) -> None:
        total, pos = len(data), 0
        while pos < len(data):
            page_offset = (offset + pos) // self.page_size * self.page_size
            within = (offset + pos) - page_offset
            chunk = data[pos : pos + min(self.page_size - within, len(data) - pos)]
            self.page_program(page_offset + within, chunk)
            pos += len(chunk)
            if progress is not None:
                progress(pos, total)
        if verify and self.read(offset, len(data)) != bytes(data):
            raise IOError("program verify failed")

    def erase_sector(self, offset: int) -> None:
        self.write_enable()
        self.spi.xfer(bytes([CMD["SECTOR_ERASE_4K"]]) + self._addr24(offset))
        self.wait_ready()

    def erase_chip(self, timeout: float = 300.0) -> None:
        """Erase the whole chip.

        Full-chip erase legitimately takes far longer than page programs
        (a W25Q128 typically needs ~25 s, spec max ~200 s), so the busy-wait
        timeout is much longer than wait_ready's 10 s page-program default.
        """
        self.write_enable()
        self.spi.xfer(bytes([CMD["CHIP_ERASE"]]))
        self.wait_ready(timeout=timeout)
