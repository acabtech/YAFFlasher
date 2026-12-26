"""Toolkit-independent controller for the upcoming GUI.

This module contains no widget code and imports no GUI toolkit. A front end
subscribes to :class:`Event` objects and calls the controller's methods from
its event loop::

    controller = FlasherController(on_event=view.handle_event)
    controller.connect_spi()
    controller.spi_probe()

Keeping the controller toolkit-neutral is what makes a later switch between
Tkinter, GTK and Slint a view-only change.
"""

from __future__ import annotations

import hashlib
from contextlib import contextmanager
from dataclasses import dataclass
from enum import Enum
from typing import Callable, List, Optional

from ..operations import (
    I2cService,
    OperationError,
    SpiProbeResult,
    SpiService,
    WriteResult,
)
from ..i2c import EepromInfo, SCAN_FIRST, SCAN_LAST


class EventKind(str, Enum):
    LOG = "log"
    BUSY = "busy"
    IDLE = "idle"
    PROGRESS = "progress"
    SPI_PROBED = "spi_probed"
    I2C_SCANNED = "i2c_scanned"
    I2C_DETECTED = "i2c_detected"
    WRITE_DONE = "write_done"
    VERIFY_DONE = "verify_done"
    ERROR = "error"


@dataclass
class Event:
    """One message from the controller to the view."""

    kind: EventKind
    message: str = ""
    done: int = 0
    total: int = 0
    payload: object = None


EventHandler = Callable[[Event], None]


class FlasherController:
    """Stateful facade over the operation layer for a GUI front end."""

    def __init__(
        self,
        on_event: Optional[EventHandler] = None,
        spi_factory: Optional[Callable[[], object]] = None,
        i2c_factory: Optional[Callable[[], object]] = None,
    ) -> None:
        self._on_event = on_event or (lambda event: None)
        self._spi_factory = spi_factory
        self._i2c_factory = i2c_factory
        self._spi: Optional[SpiService] = None
        self._i2c: Optional[I2cService] = None
        # Nesting depth of _run()/operation() scopes. The GUI serializes
        # hardware work through one operation runner, so scopes only
        # nest within a single worker thread.
        self._op_depth = 0

    # -- events --------------------------------------------------------
    def _emit(self, kind: EventKind, message: str = "", *, done: int = 0,
              total: int = 0, payload: object = None) -> None:
        self._on_event(Event(kind, message, done, total, payload))

    def _progress(self, label: str) -> Callable[[str, int, int], None]:
        def report(phase: str, done: int, total: int) -> None:
            self._emit(
                EventKind.PROGRESS, phase or label, done=done, total=total
            )

        return report

    def _log_checksum(self, label: str, data: bytes) -> None:
        """Report a dump's SHA-256 before it is saved anywhere."""
        digest = hashlib.sha256(data).hexdigest()
        self._emit(
            EventKind.LOG,
            f"{label} read SHA-256 {digest} ({len(data)} bytes)",
        )

    def _run(self, label: str, action: Callable[[], object]) -> object:
        with self.operation(label):
            try:
                return action()
            except Exception as exc:  # surfaced to the view, not swallowed
                self._emit(EventKind.ERROR, f"{label}: {exc}")
                return None

    @contextmanager
    def operation(self, label: str):
        """Group several hardware steps behind one BUSY/IDLE pair.

        The view treats IDLE as end-of-operation (status "Ready" plus the
        completion sound), so a multi-step action - auto-detect then
        read, preflight probe then write - holds the operation open
        across all of its controller calls; nested calls stay silent.
        """
        if self._op_depth == 0:
            self._emit(EventKind.BUSY, label)
        self._op_depth += 1
        try:
            yield
        finally:
            self._op_depth -= 1
            if self._op_depth == 0:
                self._emit(EventKind.IDLE, label)

    # -- connections ---------------------------------------------------
    @property
    def spi_connected(self) -> bool:
        return self._spi is not None

    @property
    def i2c_connected(self) -> bool:
        return self._i2c is not None

    def connect_spi(self, backend: str = "usb",
                    spidev_path: str = "/dev/spidev0.0") -> bool:
        self.disconnect_spi()
        try:
            self._spi = SpiService(
                backend=backend,
                spidev_path=spidev_path,
                spi_factory=self._spi_factory,
            ).open()
        except Exception as exc:
            self._spi = None
            self._emit(EventKind.ERROR, f"SPI connect: {exc}")
            return False
        self._emit(EventKind.LOG, f"SPI connected ({backend})")
        return True

    def disconnect_spi(self) -> None:
        if self._spi is not None:
            self._spi.close()
            self._spi = None

    def connect_i2c(self, speed: str = "100k") -> bool:
        self.disconnect_i2c()
        try:
            self._i2c = I2cService(
                speed=speed, i2c_factory=self._i2c_factory
            ).open()
        except Exception as exc:
            self._i2c = None
            self._emit(EventKind.ERROR, f"I2C connect: {exc}")
            return False
        self._emit(EventKind.LOG, f"I2C connected ({speed})")
        return True

    def disconnect_i2c(self) -> None:
        if self._i2c is not None:
            self._i2c.close()
            self._i2c = None

    def close(self) -> None:
        self.disconnect_spi()
        self.disconnect_i2c()

    # -- SPI operations ------------------------------------------------
    def spi_probe(self) -> Optional[SpiProbeResult]:
        if self._spi is None:
            self._emit(EventKind.ERROR, "SPI not connected")
            return None
        result = self._run("probe", self._spi.probe)
        if isinstance(result, SpiProbeResult):
            self._emit(EventKind.SPI_PROBED, str(result.chip), payload=result)
        return result  # type: ignore[return-value]

    def spi_read(self, offset: int, length: int) -> Optional[bytes]:
        if self._spi is None:
            self._emit(EventKind.ERROR, "SPI not connected")
            return None
        data = self._run(  # type: ignore[assignment]
            "read",
            lambda: self._spi.read(offset, length, progress=self._progress("read")),
        )
        if isinstance(data, bytes):
            self._log_checksum("SPI", data)
        return data

    def spi_erase_sector(self, offset: int) -> bool:
        if self._spi is None:
            self._emit(EventKind.ERROR, "SPI not connected")
            return False
        return bool(
            self._run("erase sector", lambda: self._spi.erase_sector(offset) or True)
        )

    def spi_erase_chip(self, timeout: float = 300.0) -> bool:
        if self._spi is None:
            self._emit(EventKind.ERROR, "SPI not connected")
            return False
        return bool(
            self._run(
                "erase chip",
                lambda: self._spi.erase_chip(timeout=timeout) or True,
            )
        )

    def spi_write(self, offset: int, data: bytes, verify: bool = True,
                  allow_overflow: bool = False) -> Optional[WriteResult]:
        if self._spi is None:
            self._emit(EventKind.ERROR, "SPI not connected")
            return None
        result = self._run(
            "write",
            lambda: self._spi.write(
                offset, data, verify=verify,
                progress=self._progress("write"),
                allow_overflow=allow_overflow,
            ),
        )
        if isinstance(result, WriteResult):
            self._emit(EventKind.WRITE_DONE, "SPI write complete", payload=result)
        return result  # type: ignore[return-value]

    # -- I2C operations ------------------------------------------------
    def i2c_scan(self, first: int = SCAN_FIRST, last: int = SCAN_LAST
                 ) -> List[int]:
        if self._i2c is None:
            self._emit(EventKind.ERROR, "I2C not connected")
            return []
        grid = self._run(
            "scan",
            lambda: self._i2c.scan_grid(
                first, last, progress=self._progress("scan")
            ),
        )
        if grid is None:
            return []
        addresses = [addr for addr, state in enumerate(grid) if state]
        self._emit(
            EventKind.I2C_SCANNED,
            " ".join(f"0x{a:02x}" for a in addresses),
            payload=grid,
        )
        return addresses

    def i2c_detect(self, addr: int, addr_bytes: int = 1
                   ) -> Optional[EepromInfo]:
        if self._i2c is None:
            self._emit(EventKind.ERROR, "I2C not connected")
            return None
        info = self._run(
            f"detect 0x{addr:02x}",
            lambda: self._i2c.detect(addr, addr_bytes=addr_bytes),
        )
        if isinstance(info, EepromInfo):
            self._emit(EventKind.I2C_DETECTED, info.summary, payload=info)
            return info
        self._emit(
            EventKind.LOG, f"no EEPROM acknowledged at 0x{addr:02x}"
        )
        return None

    def i2c_verify(self, addr: int, offset: int, data: bytes,
                   addr_bytes: int = 1, page_size: int = 8) -> Optional[str]:
        if self._i2c is None:
            self._emit(EventKind.ERROR, "I2C not connected")
            return None
        digest = self._run(
            "verify",
            lambda: self._i2c.verify(
                addr, offset, data,
                addr_bytes=addr_bytes, page_size=page_size,
                progress=self._progress("verify"),
            ),
        )
        if isinstance(digest, str):
            self._emit(
                EventKind.VERIFY_DONE,
                f"verify OK: {len(data)} bytes at 0x{offset:06x} "
                f"(SHA-256 {digest})",
                payload=digest,
            )
            return digest
        return None

    def i2c_probe(self, addr: int) -> bool:
        if self._i2c is None:
            self._emit(EventKind.ERROR, "I2C not connected")
            return False
        return bool(self._run(f"probe 0x{addr:02x}", lambda: self._i2c.probe(addr)))

    def i2c_xfer(self, addr: int, write: Optional[bytes] = None,
                 read: int = 0) -> Optional[bytes]:
        if self._i2c is None:
            self._emit(EventKind.ERROR, "I2C not connected")
            return None
        return self._run(  # type: ignore[return-value]
            f"xfer 0x{addr:02x}",
            lambda: self._i2c.xfer(addr, write=write, read=read),
        )

    def i2c_read(self, addr: int, offset: int, length: int,
                 addr_bytes: int = 1, page_size: int = 8) -> Optional[bytes]:
        if self._i2c is None:
            self._emit(EventKind.ERROR, "I2C not connected")
            return None
        data = self._run(  # type: ignore[assignment]
            "EEPROM read",
            lambda: self._i2c.read(
                addr, offset, length,
                addr_bytes=addr_bytes, page_size=page_size,
                progress=self._progress("read"),
            ),
        )
        if isinstance(data, bytes):
            self._log_checksum("EEPROM", data)
        return data

    def i2c_write(self, addr: int, offset: int, data: bytes,
                  addr_bytes: int = 1, page_size: int = 8,
                  verify: bool = True) -> Optional[WriteResult]:
        if self._i2c is None:
            self._emit(EventKind.ERROR, "I2C not connected")
            return None
        result = self._run(
            "EEPROM write",
            lambda: self._i2c.write(
                addr, offset, data,
                addr_bytes=addr_bytes, page_size=page_size,
                verify=verify, progress=self._progress("write"),
            ),
        )
        if isinstance(result, WriteResult):
            self._emit(EventKind.WRITE_DONE, "EEPROM write complete", payload=result)
        return result  # type: ignore[return-value]


__all__ = [
    "Event",
    "EventKind",
    "FlasherController",
    "OperationError",
]
