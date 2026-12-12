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

    window.connect_spi = lambda: controller.connect_spi()
    window.probe_spi = lambda: controller.spi_probe()
    window.connect_i2c = lambda: controller.connect_i2c()
    window.scan_i2c = lambda: controller.i2c_scan()

    view.log("YAFFlasher GUI ready")
    try:
        window.run()
    finally:
        controller.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
