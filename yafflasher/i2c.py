"""I2C EEPROM support over the CH341's native I2C stream commands.

The stream encoder follows the upstream Linux ``i2c-ch341`` cell driver:
every 32-byte USB segment begins with ``0xAA`` (I2C stream) and ends with
``0x00``; ``0x74`` is START, ``0x75`` STOP, ``0x80|n`` writes n bytes, and
``0xC0|k`` reads k bytes with ACK while a bare ``0xC0`` reads the final byte
with NACK.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, List, Optional, Sequence, Tuple

from .ch341_usb import (
    CMD_I2C_STM_END,
    CMD_I2C_STM_IN,
    CMD_I2C_STM_OUT,
    CMD_I2C_STM_STA,
    CMD_I2C_STM_STO,
    CMD_I2C_STREAM,
    I2C_100KHZ,
    I2C_20KHZ,
    I2C_400KHZ,
    I2C_750KHZ,
    SEG_SIZE,
    CH341USB,
)

#: CLI-friendly bus speed names mapped to CH341 speed codes.
SPEEDS = {
    "20k": I2C_20KHZ,
    "100k": I2C_100KHZ,
    "400k": I2C_400KHZ,
    "750k": I2C_750KHZ,
}

Message = Tuple[int, bool, object]  # (7-bit address, is_read, data-or-length)

#: Default address sweep, matching ``i2cdetect`` (7-bit range, no reserved IDs).
SCAN_FIRST = 0x03
SCAN_LAST = 0x77
SCAN_SIZE = 0x80

#: Addresses that are reserved by the I2C specification (or used for 10-bit
#: addressing) and are therefore not probed by the scanner.
RESERVED_ADDRESSES = frozenset(
    list(range(0x00, 0x03)) + [0x07] + list(range(0x78, 0x80))
)

#: EEPROM capacities we can infer from the wrap-around period, in bytes.
CAPACITY_CANDIDATES = (
    128, 256, 512, 1024, 2048, 4096, 8192, 16384, 32768, 65536, 131072, 262144,
)


class I2CError(RuntimeError):
    pass


@dataclass(frozen=True)
class EepromInfo:
    """What a heuristic EEPROM detection found on one address."""

    address: int
    capacity: Optional[int]
    addr_bytes: int
    page_size: int

    @property
    def summary(self) -> str:
        if self.capacity is None:
            size = "size unknown"
        else:
            size = human_size(self.capacity)
        return (
            f"0x{self.address:02x} · {size} · "
            f"{self.addr_bytes}-byte address · {self.page_size} B pages"
        )


def human_size(n: int) -> str:
    if n >= 1 << 20:
        return f"{n / (1 << 20):g} MiB"
    if n >= 1 << 10:
        return f"{n / (1 << 10):g} KiB"
    return f"{n} B"


def suggested_page_size(capacity: Optional[int]) -> int:
    """Typical 24-series page size for a capacity, used as a default."""
    if capacity is None:
        return 32
    if capacity <= 512:
        return 8
    if capacity <= 2048:
        return 16
    if capacity <= 32768:
        return 32
    return 64


def suggested_addr_bytes(capacity: Optional[int]) -> int:
    """One address byte reaches 256 bytes; anything larger needs two."""
    return 1 if capacity is not None and capacity <= 256 else 2


def format_scan_grid(results: Sequence[Optional[bool]]) -> str:
    """Render a 128-entry probe map the way ``i2cdetect`` does.

    ``True`` is an ACK, ``False`` was probed but silent, and ``None`` was not
    probed (reserved address or outside the requested range).
    """
    lines = ["    " + "".join(f"{col:>3x}" for col in range(16))]
    for row in range(0, SCAN_SIZE, 16):
        cells = []
        for col in range(16):
            addr = row + col
            state = results[addr] if addr < len(results) else None
            if state is True:
                cells.append(f"{addr:02x}")
            elif state is False:
                cells.append("--")
            else:
                cells.append("  ")
        lines.append(f"{row:02x}: " + "".join(f"{cell:>3}" for cell in cells))
    return "\n".join(lines)


def build_stream(messages: Sequence[Message]) -> Tuple[bytes, int]:
    """Encode I2C messages into CH341 stream bytes.

    Returns ``(stream, expected_read_length)``. ``messages`` is a sequence of
    ``(addr, is_read, payload)``; for writes ``payload`` is bytes (the first
    byte of the first message must already be the device address), for reads
    it is the number of bytes to read.
    """
    out = bytearray()
    read_len = 0
    seg_remaining = 0

    def new_segment() -> None:
        nonlocal seg_remaining
        if out and out[-1] != CMD_I2C_STM_END:
            out.append(CMD_I2C_STM_END)
        out.append(CMD_I2C_STREAM)
        seg_remaining = SEG_SIZE - 2  # room for payload, END is reserved

    def ensure(n: int) -> None:
        nonlocal seg_remaining
        if seg_remaining < n:
            new_segment()

    new_segment()
    for addr, is_read, payload in messages:
        if is_read:
            n = int(payload)  # type: ignore[arg-type]
            read_len += n
            ensure(4)
            out.append(CMD_I2C_STM_STA)
            out.append(CMD_I2C_STM_OUT | 1)
            out.append((addr << 1) | 1)
            seg_remaining -= 3
            left = n
            while left:
                chunk = min(left, 32)
                need = 2 if chunk > 1 else 1
                if seg_remaining < need:
                    new_segment()
                if chunk > 1:
                    out.append(CMD_I2C_STM_IN | (chunk - 1))
                    seg_remaining -= 1
                out.append(CMD_I2C_STM_IN)  # final byte, NACK
                seg_remaining -= 1
                left -= chunk
                if left:
                    new_segment()
                    ensure(3)
                    out.append(CMD_I2C_STM_STA)
                    out.append(CMD_I2C_STM_OUT | 1)
                    out.append((addr << 1) | 1)
                    seg_remaining -= 3
        else:
            data = bytes([addr << 1]) + bytes(payload)  # type: ignore[arg-type]
            first = True
            while data:
                if first:
                    ensure(4)
                    out.append(CMD_I2C_STM_STA)
                    seg_remaining -= 1
                    take = min(len(data), seg_remaining - 1)
                    out.append(CMD_I2C_STM_OUT | take)
                    seg_remaining -= 1
                    first = False
                else:
                    ensure(2)
                    take = min(len(data), seg_remaining - 1)
                    out.append(CMD_I2C_STM_OUT | take)
                    seg_remaining -= 1
                out.extend(data[:take])
                seg_remaining -= take
                data = data[take:]

    # STO and END each need a payload slot in the current 32-byte segment;
    # a write/read chunk may have consumed the segment down to its last byte.
    ensure(2)
    out.append(CMD_I2C_STM_STO)
    seg_remaining -= 1
    out.append(CMD_I2C_STM_END)
    return bytes(out), read_len


class CH341I2C:
    def __init__(self, usb: Optional[CH341USB] = None,
                 speed: int = I2C_100KHZ) -> None:
        self.usb = usb or CH341USB()
        self.speed = speed
        # CH341USB already opened with its default speed; re-apply the
        # requested one so callers sharing a fake USB get it too.
        self.usb.set_speed(speed)

    def close(self) -> None:
        self.usb.close()

    def __enter__(self) -> "CH341I2C":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def transfer(self, messages: Sequence[Message]) -> bytes:
        stream, read_len = build_stream(messages)
        self.usb.bulk_out(stream)
        if not read_len:
            return b""
        # The CH341 prepends a status byte to read responses (see the
        # vendor-derived ch341eepromtool / gmarco implementations). Read one
        # extra byte and strip it, tolerating adapters that omit it.
        data = self.usb.bulk_in(read_len + 1)
        payload = data[1:] if len(data) > read_len else data
        if len(payload) < read_len:
            raise I2CError(f"short I2C read: got {len(payload)}, expected {read_len}")
        return payload[:read_len]

    def probe(self, addr: int) -> bool:
        """Return True if a device ACKs its address.

        Uses the short vendor-style probe (`AA 74 80 <addr> 75 00`) and reads
        the CH341 status byte: bit 7 set means NACK.
        """
        stream = bytes((0xAA, 0x74, 0x80, addr << 1, 0x75, 0x00))
        try:
            self.usb.bulk_out(stream)
            status = self.usb.bulk_in(1)
        except Exception:
            return False
        return bool(status) and not (status[0] & 0x80)

    def scan(self, first: int = SCAN_FIRST, last: int = SCAN_LAST) -> List[int]:
        return [addr for addr in range(first, last + 1) if self.probe(addr)]

    def scan_grid(self, first: int = SCAN_FIRST, last: int = SCAN_LAST,
                  progress: Optional[Callable[[int, int], None]] = None
                  ) -> List[Optional[bool]]:
        """Probe a range and return a 128-entry map for an i2cdetect view.

        Entries are ``True`` (ACK), ``False`` (probed, silent) or ``None``
        (reserved or outside the range). ``progress`` receives
        ``(addresses_done, addresses_total)``.
        """
        first = max(first, 0)
        last = min(last, SCAN_SIZE - 1)
        results: List[Optional[bool]] = [None] * SCAN_SIZE
        addresses = [a for a in range(first, last + 1)
                     if a not in RESERVED_ADDRESSES]
        total = len(addresses)
        for done, addr in enumerate(addresses, 1):
            results[addr] = self.probe(addr)
            if progress is not None:
                progress(done, total)
        return results


class Eeprom:
    """Generic 24-series I2C EEPROM access."""

    def __init__(self, i2c: CH341I2C, addr: int, addr_bytes: int = 1,
                 page_size: int = 8, write_cycle_ms: float = 5.0) -> None:
        if page_size < 1:
            raise ValueError("page size must be a positive number of bytes")
        self.i2c = i2c
        self.addr = addr
        self.addr_bytes = addr_bytes
        self.page_size = page_size
        self.write_cycle_ms = write_cycle_ms

    def _address(self, offset: int) -> bytes:
        if offset < 0:
            raise ValueError("negative offset")
        return offset.to_bytes(self.addr_bytes, "big")

    def read(self, offset: int, length: int,
             progress: Optional[Callable[[int, int], None]] = None) -> bytes:
        total, done = length, 0
        chunks = []
        while length:
            chunk = min(length, 32)
            chunks.append(
                self.i2c.transfer([
                    (self.addr, False, self._address(offset)),
                    (self.addr, True, chunk),
                ])
            )
            offset += chunk
            length -= chunk
            done += chunk
            if progress is not None:
                progress(done, total)
        return b"".join(chunks)

    def write_page(self, offset: int, data: bytes) -> None:
        if not data or len(data) > self.page_size:
            raise ValueError("page write out of range")
        if (offset % self.page_size) + len(data) > self.page_size:
            raise ValueError("page write crosses page boundary")
        self.i2c.transfer([(self.addr, False, self._address(offset) + bytes(data))])
        self._wait_write_cycle()

    def _wait_write_cycle(self) -> None:
        """Wait for the internal write cycle, using ACK polling when possible.

        EEPROMs NACK while they are busy, so polling turns the worst-case
        fixed delay into the shortest safe one. If polling is inconclusive,
        fall back to the datasheet write-cycle time.
        """
        worst = max(0.05, self.write_cycle_ms / 1000.0 * 4)
        deadline = time.monotonic() + worst
        while time.monotonic() < deadline:
            if self.i2c.probe(self.addr):
                return
            time.sleep(0.001)
        time.sleep(self.write_cycle_ms / 1000.0)

    def detect_capacity(self, limit: int = 0) -> Optional[int]:
        """Infer capacity from where reads wrap around.

        Small blank EEPROMs are all ``0xFF`` and cannot be distinguished; in
        that case (and for genuinely uniform data) ``None`` is returned.
        One-byte addressing can only express 256 offsets, so capacities above
        that need ``addr_bytes=2``.
        """
        if limit <= 0:
            limit = min(4096, 1 << (8 * self.addr_bytes))
        sample = self.read(0, limit)
        if len(set(sample)) <= 1:
            # A blank or uniform EEPROM gives no wrap signal; guessing could
            # make a later write wrap into address 0, so stay honest.
            return None
        for capacity in CAPACITY_CANDIDATES:
            if capacity >= len(sample):
                break
            if all(sample[i] == sample[i % capacity]
                   for i in range(capacity, len(sample))):
                return capacity
        if self.addr_bytes == 1:
            return 256
        return None

    def write(self, offset: int, data: bytes, verify: bool = True,
              progress: Optional[Callable[[int, int], None]] = None) -> None:
        total, pos = len(data), 0
        while pos < len(data):
            page_off = offset + pos
            within = page_off % self.page_size
            chunk = data[pos : pos + min(self.page_size - within, len(data) - pos)]
            self.write_page(page_off, chunk)
            pos += len(chunk)
            if progress is not None:
                progress(pos, total)
        if verify and self.read(offset, len(data)) != bytes(data):
            raise I2CError("EEPROM verify failed")


def detect_eeprom(i2c: CH341I2C, addr: int, addr_bytes: int = 1) -> Optional[EepromInfo]:
    """Probe one address and infer EEPROM geometry.

    Returns ``None`` when nothing ACKs. The capacity is inferred from the
    read wrap-around; page size and address width are sensible defaults for
    that capacity, not chip IDs (24-series EEPROMs have no ID register).
    """
    if not i2c.probe(addr):
        return None
    eeprom = Eeprom(i2c, addr, addr_bytes=addr_bytes, page_size=8)
    capacity = eeprom.detect_capacity()
    return EepromInfo(
        address=addr,
        capacity=capacity,
        addr_bytes=suggested_addr_bytes(capacity) if capacity else addr_bytes,
        page_size=suggested_page_size(capacity),
    )
