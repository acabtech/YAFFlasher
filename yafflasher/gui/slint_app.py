"""Slint front end for YAFFlasher.

Run with ``yafflasher-gui`` or ``python -m yafflasher.gui.slint_app`` after
installing the optional extra::

    pip install -e '.[gui]'

The view is intentionally thin: all hardware work goes through
:class:`yafflasher.gui.controller.FlasherController`.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import List, Optional

from .controller import Event, EventKind, FlasherController
from .settings import onboarding_enabled, set_onboarding_enabled

UI_PATH = Path(__file__).resolve().parent / "ui" / "main.slint"

_INSTALL_HINT = (
    "The Slint GUI extra is not installed.\n"
    "Install it with: pip install -e '.[gui]'\n"
    "Slint requires Python 3.12 or newer."
)


def _load_slint():
    try:
        import slint  # type: ignore[import-not-found]
    except ImportError as exc:  # pragma: no cover - depends on environment
        raise SystemExit(_INSTALL_HINT) from exc
    return slint


def parse_int(text: str, default: int = 0) -> int:
    """Parse a CLI-style integer (decimal or 0x-prefixed)."""
    text = text.strip()
    if not text:
        return default
    return int(text, 0)


def hex_dump(data: bytes, offset: int = 0) -> str:
    """Render bytes as a classic 16-byte-per-line hex dump."""
    lines = []
    for i in range(0, len(data), 16):
        chunk = data[i : i + 16]
        ascii_ = "".join(chr(c) if 32 <= c < 127 else "." for c in chunk)
        lines.append(f"{offset + i:08x}  {chunk.hex(' '):<47}  |{ascii_}|")
    return "\n".join(lines)


class SlintView:
    """Translate controller events into Slint window properties."""

    def __init__(self, window: object, max_log_lines: int = 200) -> None:
        self.window = window
        self.max_log_lines = max_log_lines
        self._lines: List[str] = []

    def log(self, message: str) -> None:
        self._lines.append(message)
        del self._lines[:-self.max_log_lines]
        self.window.log_text = "\n".join(self._lines)

    def handle(self, event: Event) -> None:
        if event.kind is EventKind.LOG:
            self.log(event.message)
        elif event.kind is EventKind.ERROR:
            self.window.error_text = event.message
            self.window.show_error = True
            self.log(f"ERROR: {event.message}")
        elif event.kind is EventKind.BUSY:
            self.window.busy = True
            self.window.status_text = event.message
        elif event.kind is EventKind.IDLE:
            self.window.busy = False
            self.window.status_text = "Ready"
        elif event.kind is EventKind.PROGRESS:
            self.window.progress_value = event.done
            self.window.progress_max = max(event.total, 1)
        elif event.kind is EventKind.SPI_PROBED:
            payload = event.payload
            status = getattr(payload, "status_text", "")
            self.window.device_text = (
                f"{event.message} · {status}" if status else event.message
            )
            self.log(event.message)
        elif event.kind is EventKind.I2C_SCANNED:
            self.log(f"I2C scan: {event.message}")
        elif event.kind is EventKind.WRITE_DONE:
            self.log(event.message)


def main(argv: Optional[List[str]] = None) -> int:
    slint = _load_slint()
    if not UI_PATH.exists():  # pragma: no cover - packaging error
        raise SystemExit(f"UI file not found: {UI_PATH}")

    components = slint.load_file(str(UI_PATH))
    window = components.MainWindow()
    view = SlintView(window)
    controller = FlasherController(on_event=view.handle)

    window.probe_spi = lambda: controller.spi_probe()
    window.scan_i2c = lambda: controller.i2c_scan()

    def connect_spi() -> None:
        window.spi_connected = controller.connect_spi()

    def connect_i2c() -> None:
        window.i2c_connected = controller.connect_i2c()

    def dismiss_onboarding() -> None:
        window.show_onboarding = False
        if window.onboarding_dont_show:
            set_onboarding_enabled(False)

    window.connect_spi = connect_spi
    window.connect_i2c = connect_i2c
    window.dismiss_onboarding = dismiss_onboarding
    window.open_onboarding = lambda: setattr(window, "show_onboarding", True)
    window.dismiss_error = lambda: setattr(window, "show_error", False)

    def read_spi() -> None:
        try:
            offset = parse_int(window.spi_offset)
            length = parse_int(window.spi_length, 256)
        except ValueError as exc:
            view.log(f"invalid number: {exc}")
            return
        data = controller.spi_read(offset, length)
        if data is None:
            return
        path = window.spi_output.strip()
        if path:
            try:
                Path(path).write_bytes(data)
            except OSError as exc:
                view.log(f"cannot write {path}: {exc}")
                return
            view.log(f"wrote {len(data)} bytes to {path}")
        else:
            view.log(hex_dump(data, offset))

    def erase_sector() -> None:
        if not window.erase_armed:
            view.log("erase is not armed")
            return
        try:
            offset = parse_int(window.spi_offset)
        except ValueError as exc:
            view.log(f"invalid offset: {exc}")
            return
        if controller.spi_erase_sector(offset):
            view.log(f"sector at 0x{offset:06x} erased")

    def erase_chip() -> None:
        if not window.erase_armed:
            view.log("erase is not armed")
            return
        if controller.spi_erase_chip():
            view.log("chip erased")

    def write_spi() -> None:
        if not window.write_armed:
            view.log("write is not armed")
            return
        try:
            offset = parse_int(window.spi_offset)
        except ValueError as exc:
            view.log(f"invalid offset: {exc}")
            return
        path = window.spi_input.strip()
        if not path:
            view.log("no input file selected")
            return
        try:
            data = Path(path).read_bytes()
        except OSError as exc:
            view.log(f"cannot read {path}: {exc}")
            return
        result = controller.spi_write(offset, data, verify=window.spi_verify)
        if result is not None:
            message = (
                f"programmed {result.length} bytes at 0x{result.offset:06x}"
            )
            if result.sha256:
                message += f", verify OK (SHA-256 {result.sha256})"
            view.log(message)

    window.read_spi = read_spi
    window.write_spi = write_spi
    window.erase_spi_sector = erase_sector
    window.erase_spi_chip = erase_chip

    def i2c_params():
        addr = parse_int(window.i2c_addr, 0x50)
        addr_bytes = parse_int(window.i2c_addr_bytes, 1)
        page_size = parse_int(window.i2c_page_size, 8)
        if addr_bytes not in (1, 2):
            raise ValueError("address bytes must be 1 or 2")
        if page_size <= 0:
            raise ValueError("page size must be positive")
        return addr, addr_bytes, page_size

    def probe_i2c() -> None:
        try:
            addr, _, _ = i2c_params()
        except ValueError as exc:
            view.log(f"invalid I2C parameter: {exc}")
            return
        view.log("ACK" if controller.i2c_probe(addr) else "no device")

    def read_i2c() -> None:
        try:
            addr, addr_bytes, page_size = i2c_params()
            offset = parse_int(window.i2c_offset)
            length = parse_int(window.i2c_length, 256)
        except ValueError as exc:
            view.log(f"invalid I2C parameter: {exc}")
            return
        data = controller.i2c_read(
            addr, offset, length, addr_bytes=addr_bytes, page_size=page_size
        )
        if data is None:
            return
        path = window.i2c_output.strip()
        if path:
            try:
                Path(path).write_bytes(data)
            except OSError as exc:
                view.log(f"cannot write {path}: {exc}")
                return
            view.log(f"wrote {len(data)} bytes to {path}")
        else:
            view.log(hex_dump(data, offset))

    def write_i2c() -> None:
        if not window.i2c_write_armed:
            view.log("I2C write is not armed")
            return
        try:
            addr, addr_bytes, page_size = i2c_params()
            offset = parse_int(window.i2c_offset)
        except ValueError as exc:
            view.log(f"invalid I2C parameter: {exc}")
            return
        path = window.i2c_input.strip()
        if not path:
            view.log("no I2C input file selected")
            return
        try:
            data = Path(path).read_bytes()
        except OSError as exc:
            view.log(f"cannot read {path}: {exc}")
            return
        result = controller.i2c_write(
            addr, offset, data,
            addr_bytes=addr_bytes,
            page_size=page_size,
            verify=window.i2c_verify,
        )
        if result is not None:
            message = f"programmed {result.length} bytes at 0x{result.offset:06x}"
            if result.sha256:
                message += f", verify OK (SHA-256 {result.sha256})"
            view.log(message)

    window.probe_i2c = probe_i2c
    window.read_i2c = read_i2c
    window.write_i2c = write_i2c

    view.log("YAFFlasher GUI ready")
    window.show_onboarding = onboarding_enabled()
    try:
        window.run()
    finally:
        controller.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
