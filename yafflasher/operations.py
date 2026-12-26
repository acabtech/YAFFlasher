"""UI-agnostic operation layer shared by the CLI and the future GUI.

Nothing in this module parses command-line arguments or prints to a
terminal. Every long-running operation accepts an optional ``progress``
callback ``(label, done, total)`` so a CLI can print a percentage and a GUI
can move a progress bar without duplicating protocol logic.

The services are context managers and can also be opened explicitly::

    with SpiService(backend="usb") as spi:
        print(spi.probe())

    with I2cService(speed="100k") as i2c:
        print(i2c.scan())

Both accept an injected factory, which keeps them testable without hardware.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Callable, List, Optional, Sequence

from .chips.spi_nor_ids import SpiNorID
from .flash import NorFlash, STATUS_BUSY, STATUS_WEL
from .i2c import (
    CH341I2C,
    Eeprom,
    EepromInfo,
    SCAN_FIRST,
    SCAN_LAST,
    SPEEDS,
    detect_eeprom,
)
from .spi import SPI

ProgressCallback = Callable[[str, int, int], None]


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _human_bytes(n: int) -> str:
    if n >= 1 << 20:
        return f"{n / (1 << 20):g} MiB"
    if n >= 1 << 10:
        return f"{n / (1 << 10):g} KiB"
    return f"{n} bytes"


class OperationError(RuntimeError):
    """Base class for failures reported by the operation layer."""


class VerifyError(OperationError):
    """Read-back did not match the data that was programmed."""

    def __init__(self, expected: str, actual: str) -> None:
        super().__init__("read-back does not match programmed data")
        self.expected = expected
        self.actual = actual

    def __str__(self) -> str:
        return (
            f"{self.args[0]}\n"
            f"  programmed SHA-256: {self.expected}\n"
            f"  read-back  SHA-256: {self.actual}"
        )


@dataclass(frozen=True)
class SpiProbeResult:
    """What ``spi probe`` asks the chip for."""

    jedec: bytes
    status: int

    @property
    def chip(self) -> SpiNorID:
        return SpiNorID(self.jedec)

    @property
    def busy(self) -> bool:
        return bool(self.status & STATUS_BUSY)

    @property
    def write_enabled(self) -> bool:
        return bool(self.status & STATUS_WEL)

    @property
    def status_text(self) -> str:
        bits = []
        if self.busy:
            bits.append("WIP (busy)")
        if self.write_enabled:
            bits.append("WEL (write enabled)")
        return f"status: 0x{self.status:02x}" + (
            f" [{', '.join(bits)}]" if bits else " [ready]"
        )


@dataclass(frozen=True)
class WriteResult:
    """Outcome of a programming operation, suitable for a GUI summary."""

    offset: int
    length: int
    verified: bool
    sha256: Optional[str] = None


def verify_readback(read_fn: Callable[..., bytes], offset: int,
                    data: bytes,
                    progress: Optional[ProgressCallback] = None) -> str:
    """Read back ``len(data)`` bytes at ``offset`` and compare.

    Returns the SHA-256 hex digest of the read-back data. Raises
    :class:`VerifyError` (with both digests) on a mismatch. When
    ``progress`` is given it is forwarded to ``read_fn`` so a GUI can show
    the verification pass instead of sitting at 100%.
    """
    if progress is None:
        read_back = read_fn(offset, len(data))
    else:
        read_back = read_fn(offset, len(data), progress=progress)
    digest = _sha256(read_back)
    if read_back != bytes(data):
        raise VerifyError(_sha256(bytes(data)), digest)
    return digest


class SpiService:
    """SPI NOR operations over a selectable backend."""

    def __init__(self, backend: str = "usb",
                 spidev_path: str = "/dev/spidev0.0",
                 spi_factory: Optional[Callable[[], object]] = None) -> None:
        if spi_factory is None:
            if backend == "usb":
                from .ch341_spi import CH341SPI

                spi_factory = CH341SPI
            elif backend == "spidev":
                spi_factory = lambda: SPI(path=spidev_path)
            else:
                raise ValueError(f"unknown SPI backend: {backend!r}")
        self.backend = backend
        self._factory = spi_factory
        self._spi = None
        self._flash: Optional[NorFlash] = None

    # -- lifecycle -----------------------------------------------------
    def open(self) -> "SpiService":
        if self._spi is None:
            self._spi = self._factory()
            self._flash = NorFlash(self._spi)
        return self

    def close(self) -> None:
        spi, self._spi, self._flash = self._spi, None, None
        if spi is not None:
            close = getattr(spi, "close", None)
            if close is not None:
                close()

    def __enter__(self) -> "SpiService":
        return self.open()

    def __exit__(self, *exc: object) -> None:
        self.close()

    @property
    def spi(self) -> object:
        self.open()
        assert self._spi is not None
        return self._spi

    @property
    def flash(self) -> NorFlash:
        self.open()
        assert self._flash is not None
        return self._flash

    # -- operations ----------------------------------------------------
    def probe(self) -> SpiProbeResult:
        flash = self.flash
        info = flash.jedec_id()
        return SpiProbeResult(jedec=info.jedec, status=flash.status())

    def read(self, offset: int, length: int,
             progress: Optional[ProgressCallback] = None) -> bytes:
        if offset < 0 or length < 0:
            raise OperationError("read offset and length must not be negative")
        end = offset + length
        if end > 0x1000000:
            raise OperationError(
                f"read of {_human_bytes(length)} at 0x{offset:06x} "
                f"ends at 0x{end:06x}, past the 24-bit (16 MiB) address space"
            )
        cb = (lambda done, total: progress("read", done, total)) if progress else None
        return self.flash.read(offset, length, progress=cb)

    def erase_sector(self, offset: int) -> None:
        if not 0 <= offset <= 0xFFFFFF:
            raise OperationError(
                f"erase offset 0x{offset:x} is outside the 24-bit "
                "(16 MiB) address space"
            )
        self.flash.erase_sector(offset)

    def erase_chip(self, timeout: float = 300.0) -> None:
        self.flash.erase_chip(timeout=timeout)

    def write(self, offset: int, data: bytes, verify: bool = False,
              progress: Optional[ProgressCallback] = None,
              allow_overflow: bool = False) -> WriteResult:
        data = bytes(data)
        if offset < 0:
            raise OperationError("write offset must not be negative")
        end = offset + len(data)
        if end > 0x1000000:
            raise OperationError(
                f"write of {_human_bytes(len(data))} at 0x{offset:06x} "
                f"ends at 0x{end:06x}, past the 24-bit (16 MiB) address space"
            )
        capacity = SpiNorID(self.flash.jedec_id().jedec).capacity_bytes
        if not allow_overflow and capacity is not None and end > capacity:
            raise OperationError(
                f"write of {_human_bytes(len(data))} at 0x{offset:06x} "
                f"ends at 0x{end:06x}, past the chip's "
                f"{_human_bytes(capacity)}"
            )
        cb = (lambda done, total: progress("write", done, total)) if progress else None
        self.flash.program(offset, data, verify=False, progress=cb)
        digest = None
        if verify:
            vcb = (
                (lambda done, total: progress("verify", done, total))
                if progress else None
            )
            digest = verify_readback(
                self.flash.read, offset, data, progress=vcb
            )
        return WriteResult(offset, len(data), verify, digest)


class I2cService:
    """General-purpose I2C and 24-series EEPROM operations."""

    def __init__(self, speed: str = "100k",
                 i2c_factory: Optional[Callable[[], object]] = None) -> None:
        if speed not in SPEEDS:
            raise ValueError(
                f"unknown I2C speed {speed!r}; choose from {', '.join(SPEEDS)}"
            )
        self.speed = speed
        self._factory = i2c_factory or (lambda: CH341I2C(speed=SPEEDS[speed]))
        self._i2c = None

    # -- lifecycle -----------------------------------------------------
    def open(self) -> "I2cService":
        if self._i2c is None:
            self._i2c = self._factory()
        return self

    def close(self) -> None:
        i2c, self._i2c = self._i2c, None
        if i2c is not None:
            close = getattr(i2c, "close", None)
            if close is not None:
                close()

    def __enter__(self) -> "I2cService":
        return self.open()

    def __exit__(self, *exc: object) -> None:
        self.close()

    @property
    def bus(self) -> CH341I2C:
        self.open()
        assert self._i2c is not None
        return self._i2c  # type: ignore[return-value]

    # -- operations ----------------------------------------------------
    def scan(self, first: int = SCAN_FIRST, last: int = SCAN_LAST) -> List[int]:
        return self.bus.scan(first, last)

    def scan_grid(self, first: int = SCAN_FIRST, last: int = SCAN_LAST,
                  progress: Optional[ProgressCallback] = None
                  ) -> List[Optional[bool]]:
        """Return an i2cdetect-style 128-entry ACK map."""
        cb = None
        if progress is not None:
            def cb(done: int, total: int) -> None:
                progress("scan", done, total)
        return self.bus.scan_grid(first, last, progress=cb)

    def detect(self, addr: int, addr_bytes: int = 1) -> Optional[EepromInfo]:
        """Probe an address and infer the EEPROM's geometry."""
        if addr_bytes not in (1, 2):
            raise ValueError("address bytes must be 1 or 2")
        return detect_eeprom(self.bus, addr, addr_bytes=addr_bytes)

    def probe(self, addr: int) -> bool:
        return self.bus.probe(addr)

    def xfer(self, addr: int, write: Optional[bytes] = None,
             read: int = 0) -> bytes:
        messages: List[Sequence[object]] = []
        if write is not None:
            messages.append((addr, False, write))
        if read is None:
            read = 0
        if read < 0:
            raise ValueError(
                "read length must be a non-negative number of bytes"
            )
        if read:
            messages.append((addr, True, read))
        if not messages:
            raise ValueError("xfer needs write and/or read")
        return self.bus.transfer(messages)

    def _eeprom(self, addr: int, addr_bytes: int,
                page_size: int) -> Eeprom:
        if page_size < 1:
            raise OperationError(
                f"page size must be a positive number of bytes, got {page_size}"
            )
        return Eeprom(self.bus, addr, addr_bytes=addr_bytes, page_size=page_size)

    @staticmethod
    def _check_offset(offset: int, length: int, addr_bytes: int) -> None:
        limit = 1 << (8 * addr_bytes)
        if offset < 0 or length < 0:
            raise OperationError("offset and length must not be negative")
        if offset + length > limit:
            raise OperationError(
                f"0x{offset:x}+0x{length:x} does not fit in {addr_bytes} "
                f"address byte(s) (max {limit} bytes); use 2 address bytes "
                "for EEPROMs above 2 KiB"
            )

    def read(self, addr: int, offset: int, length: int,
             addr_bytes: int = 1, page_size: int = 8,
             progress: Optional[ProgressCallback] = None) -> bytes:
        self._check_offset(offset, length, addr_bytes)
        cb = (lambda done, total: progress("read", done, total)) if progress else None
        return self._eeprom(addr, addr_bytes, page_size).read(
            offset, length, progress=cb
        )

    def verify(self, addr: int, offset: int, data: bytes,
               addr_bytes: int = 1, page_size: int = 8,
               progress: Optional[ProgressCallback] = None) -> str:
        """Read the EEPROM back and compare it with ``data``.

        Returns the SHA-256 of the expected image; raises :class:`VerifyError`
        when the read-back differs.
        """
        self._check_offset(offset, len(data), addr_bytes)
        eeprom = self._eeprom(addr, addr_bytes, page_size)
        cb = (lambda done, total: progress("verify", done, total)) if progress else None
        return verify_readback(eeprom.read, offset, data, progress=cb)

    def write(self, addr: int, offset: int, data: bytes,
              addr_bytes: int = 1, page_size: int = 8,
              verify: bool = False,
              progress: Optional[ProgressCallback] = None) -> WriteResult:
        self._check_offset(offset, len(data), addr_bytes)
        cb = (lambda done, total: progress("write", done, total)) if progress else None
        eeprom = self._eeprom(addr, addr_bytes, page_size)
        eeprom.write(offset, data, verify=False, progress=cb)
        digest = None
        if verify:
            vcb = (
                (lambda done, total: progress("verify", done, total))
                if progress else None
            )
            digest = verify_readback(
                eeprom.read, offset, data, progress=vcb
            )
        return WriteResult(offset, len(data), verify, digest)
