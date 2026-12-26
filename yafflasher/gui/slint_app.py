"""Slint front end for YAFFlasher.

Run with ``yafflasher-gui`` or ``python -m yafflasher.gui.slint_app`` after
installing the optional extra::

    pip install -e '.[gui]'

The view is intentionally thin: all hardware work goes through
:class:`yafflasher.gui.controller.FlasherController`.
"""

from __future__ import annotations

import queue
import sys
import threading
import time
import traceback
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple

from .controller import Event, EventKind, FlasherController
from .dialogs import has_file_dialog, pick_open_file, pick_save_file
from .settings import onboarding_enabled, set_onboarding_enabled
from .. import __version__
from ..i2c import RESERVED_ADDRESSES, SCAN_SIZE, SPEEDS
from ..notify import play_completion_sound

UI_PATH = Path(__file__).resolve().parent / "ui" / "main.slint"

DEFAULT_DUMP_DIR = Path.home() / "Downloads"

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


def human_size(n: int) -> str:
    """Format a byte count the way the chip database does."""
    if n >= 1 << 20:
        return f"{n / (1 << 20):g} MiB"
    if n >= 1 << 10:
        return f"{n / (1 << 10):g} KiB"
    return f"{n} B"


def overflow_warning(capacity: Optional[int], offset: int,
                     length: int) -> Optional[str]:
    """Return the confirm-dialog text when a write would wrap, else None.

    ``capacity`` is the detected chip size in bytes, or None when unknown
    (the caller then writes without the overflow guard, as before).
    """
    end = offset + length
    if capacity is None or end <= capacity:
        return None
    return (
        f"The input file is {human_size(length)}, but the detected "
        f"flash is only {human_size(capacity)}. Data past the end of "
        "the chip wraps around and overwrites the start, and read-back "
        "verification cannot detect that. Write anyway?"
    )


def format_duration(seconds: float) -> str:
    """Format a duration compactly for the progress line."""
    if seconds < 1:
        return "<1 s"
    if seconds < 60:
        return f"{seconds:.0f} s"
    minutes, rest = divmod(int(round(seconds)), 60)
    if minutes < 60:
        return f"{minutes}m {rest:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes:02d}m"


def default_dump_path(kind: str, detail: str = "",
                      directory: Optional[Path] = None) -> Path:
    """Pick a friendly default filename for a freshly read dump."""
    base = directory or DEFAULT_DUMP_DIR
    if not base.is_dir():
        base = Path.home()
    pieces = ["yafflasher", kind]
    if detail:
        pieces.append(detail)
    pieces.append(datetime.now().strftime("%Y%m%d-%H%M%S"))
    return base / ("-".join(pieces) + ".bin")


def scan_cells(grid: Sequence[Optional[bool]]) -> Tuple[List[int], List[str]]:
    """Turn a probe map into per-cell codes and labels for the scan grid.

    Codes: ``2`` = device, ``1`` = reserved address, ``0`` = probed and
    silent, ``-1`` = not scanned. Labels follow i2cdetect conventions.
    """
    codes: List[int] = []
    labels: List[str] = []
    for addr in range(SCAN_SIZE):
        state = grid[addr] if addr < len(grid) else None
        if state is True:
            codes.append(2)
            labels.append(f"{addr:02x}")
        elif state is False:
            codes.append(0)
            labels.append("--")
        elif addr in RESERVED_ADDRESSES:
            codes.append(1)
            labels.append("uu")
        else:
            codes.append(-1)
            labels.append("")
    return codes, labels


def scan_summary(grid: Sequence[Optional[bool]]) -> str:
    """Human sentence for the addresses that acknowledged on the bus."""
    found = [addr for addr, state in enumerate(grid) if state]
    if not found:
        return "No devices acknowledged"
    addresses = ", ".join(f"0x{addr:02x}" for addr in found)
    noun = "device" if len(found) == 1 else "devices"
    return f"{len(found)} {noun} found: {addresses}"



class SlintView:
    """Translate controller events into Slint window properties.

    Hardware work runs on a worker thread, so events can arrive from any
    thread. Slint properties may only be touched from the thread that runs
    the Slint event loop, so :meth:`handle` posts the update and
    :meth:`drain` (called by a UI timer) applies it on the main thread.
    """

    PROGRESS_INTERVAL = 5.0

    @property
    def spi_capacity(self) -> Optional[int]:
        """Capacity reported by the last SPI probe, if any."""
        return self._spi_capacity

    def __init__(self, window: object, max_log_lines: int = 200) -> None:
        self.window = window
        self.max_log_lines = max_log_lines
        self._lines: List[str] = []
        self._spi_capacity: Optional[int] = None
        self._i2c_capacity: Optional[int] = None
        self._main_thread = threading.get_ident()
        self._pending: "queue.Queue[Callable[[], None]]" = queue.Queue()
        self._progress_started: Optional[float] = None
        self._progress_last = 0.0
        self._progress_label = ""
        self._progress_last_done = 0
        self._operation_active = False
        self._models: List[object] = []

    # -- cross-thread plumbing -----------------------------------------
    def _model(self, values: List[object]) -> object:
        """Wrap a list as a Slint model for real windows, keep lists for fakes."""
        if not hasattr(self.window, "__instance__"):
            return values
        import slint

        model = slint.ListModel(values)
        self._models.append(model)  # keep the model alive with the view
        return model

    def post(self, action: Callable[[], None]) -> None:
        """Run ``action`` on the Slint thread, now or on the next drain."""
        if threading.get_ident() == self._main_thread:
            action()
        else:
            self._pending.put(action)

    def drain(self) -> None:
        """Apply queued updates; called by the UI timer."""
        while True:
            try:
                action = self._pending.get_nowait()
            except queue.Empty:
                return
            try:
                action()
            except Exception:  # keep the update pump alive
                traceback.print_exc()

    def log(self, message: str) -> None:
        self._lines.append(message)
        del self._lines[:-self.max_log_lines]
        self.window.log_text = "\n".join(self._lines)

    def handle(self, event: Event) -> None:
        self.post(lambda: self._apply(event))

    def _apply(self, event: Event) -> None:
        if event.kind is EventKind.LOG:
            self.log(event.message)
        elif event.kind is EventKind.ERROR:
            self.window.error_text = event.message
            self.window.show_error = True
            self.log(f"ERROR: {event.message}")
        elif event.kind is EventKind.BUSY:
            self.window.busy = True
            self._operation_active = True
            self.window.status_text = event.message
            self._progress_started = None
            self._progress_last = 0.0
            self._progress_label = event.message
            self._progress_last_done = 0
            self.window.progress_value = 0
            self.window.progress_max = 100
            self.window.progress_text = f"{event.message}…"
        elif event.kind is EventKind.IDLE:
            self.window.busy = False
            self.window.status_text = "Ready"
            if self._operation_active:
                self._operation_active = False
                play_completion_sound(bell=False)
            if self._progress_started is None:
                # probe/erase and other steps without byte progress
                self.window.progress_value = 0
                self.window.progress_text = ""
        elif event.kind is EventKind.PROGRESS:
            self._apply_progress(event)
        elif event.kind is EventKind.SPI_PROBED:
            payload = event.payload
            status = getattr(payload, "status_text", "")
            self.window.device_text = (
                f"{event.message} · {status}" if status else event.message
            )
            self.log(event.message)
            chip = getattr(payload, "chip", None)
            capacity = getattr(chip, "capacity_bytes", None)
            if capacity and capacity != self._spi_capacity:
                self._spi_capacity = capacity
                self.window.spi_length = str(capacity)
                self.log(
                    f"read length set to {human_size(capacity)} "
                    f"({capacity} bytes) from chip capacity"
                )
        elif event.kind is EventKind.I2C_SCANNED:
            grid = event.payload if isinstance(event.payload, list) else []
            codes, labels = scan_cells(grid)
            self.window.i2c_scan_codes = self._model(codes)
            self.window.i2c_scan_labels = self._model(labels)
            self.window.i2c_scan_text = scan_summary(grid)
            self.log(f"I2C scan: {event.message or 'no devices'}")
        elif event.kind is EventKind.I2C_DETECTED:
            info = event.payload
            self.window.i2c_device_text = event.message
            self.log(event.message)
            capacity = getattr(info, "capacity", None)
            if capacity and capacity != self._i2c_capacity:
                self._i2c_capacity = capacity
                self.window.i2c_length = str(capacity)
                self.log(
                    f"read length set to {human_size(capacity)} "
                    f"({capacity} bytes) from EEPROM capacity"
                )
                addr_bytes = getattr(info, "addr_bytes", None)
                page_size = getattr(info, "page_size", None)
                if addr_bytes:
                    self.window.i2c_addr_bytes = str(addr_bytes)
                if page_size:
                    self.window.i2c_page_size = str(page_size)
        elif event.kind is EventKind.VERIFY_DONE:
            self.log(event.message)
        elif event.kind is EventKind.WRITE_DONE:
            self.log(event.message)

    def _apply_progress(self, event: Event) -> None:
        total = max(event.total, 1)
        self.window.progress_value = event.done
        self.window.progress_max = max(event.total, event.done, 1)

        now = time.monotonic()
        pct = (
            min(100.0, 100.0 * event.done / total)
            if event.total > 0 else 0.0
        )
        label = event.message or "working"
        new_phase = (
            self._progress_started is None
            or label != self._progress_label
            or event.done < self._progress_last_done
        )
        finished = event.total > 0 and event.done >= event.total
        if new_phase:
            self._progress_label = label
            self._progress_started = now
            self._progress_last = now
            self._progress_last_done = event.done
            if not finished:
                self.window.progress_text = (
                    f"{label} · {human_size(event.done)} / "
                    f"{human_size(event.total)} · {pct:.0f}%"
                )
                return

        self._progress_last_done = event.done
        if not finished and now - self._progress_last < self.PROGRESS_INTERVAL:
            return

        elapsed = now - self._progress_started
        speed = event.done / elapsed if elapsed > 0 else 0.0
        self._progress_last = now
        parts = [
            f"{label} · {human_size(event.done)} / {human_size(event.total)}",
            f"{pct:.0f}%",
        ]
        if elapsed >= 0.05:
            parts.append(f"{speed / 1000.0:.1f} kB/s")
        if finished:
            parts.append(f"done in {format_duration(elapsed)}")
        else:
            remaining = max(event.total - event.done, 0)
            if speed > 0:
                parts.append(f"ETA {format_duration(remaining / speed)}")
        text = " · ".join(parts)
        self.window.progress_text = text
        if not finished:
            self.log(text)


class TaskRunner:
    """Run one blocking hardware operation at a time off the UI thread."""

    def __init__(self, post: Callable[[Callable[[], None]], None]) -> None:
        self._post = post
        self._running = False

    @property
    def running(self) -> bool:
        return self._running

    def run(self, action: Callable[[], None]) -> bool:
        if self._running:
            return False
        self._running = True

        def worker() -> None:
            try:
                action()
            finally:
                self._post(self._finish)

        try:
            threading.Thread(
                target=worker, name="yafflasher-op", daemon=True
            ).start()
        except Exception:
            self._running = False
            raise
        return True

    def _finish(self) -> None:
        self._running = False


def main(argv: Optional[List[str]] = None) -> int:
    slint = _load_slint()
    if not UI_PATH.exists():  # pragma: no cover - packaging error
        raise SystemExit(f"UI file not found: {UI_PATH}")

    components = slint.load_file(str(UI_PATH))
    window = components.MainWindow()
    window.version = f"v{__version__}"
    view = SlintView(window)
    controller = FlasherController(on_event=view.handle)
    runner = TaskRunner(view.post)
    dialog_runner = TaskRunner(view.post)

    def run_task(action: Callable[[], None]) -> None:
        if not runner.run(action):
            view.log("an operation is already running")

    def choose_path(
        picker: Callable[[str, object], Optional[Path]],
        title: str,
        suggestion: object,
        on_done: Callable[[Optional[Path]], None],
    ) -> None:
        """Run a native file chooser without blocking the UI thread."""

        def work() -> None:
            picked = picker(title, suggestion)
            view.post(lambda: on_done(picked))

        if not dialog_runner.run(work):
            view.log("a file chooser is already open")

    window.probe_spi = lambda: run_task(controller.spi_probe)
    window.scan_i2c = lambda: run_task(controller.i2c_scan)

    def connect_spi() -> None:
        if runner.running:
            view.log("wait for the current operation to finish")
            return
        window.spi_connected = controller.connect_spi()

    def connect_i2c() -> None:
        if runner.running:
            view.log("wait for the current operation to finish")
            return
        speeds = list(SPEEDS)
        index = min(max(window.i2c_speed_index, 0), len(speeds) - 1)
        window.i2c_connected = controller.connect_i2c(speeds[index])

    def dismiss_onboarding() -> None:
        window.show_onboarding = False
        if window.onboarding_dont_show:
            set_onboarding_enabled(False)

    window.connect_spi = connect_spi
    window.connect_i2c = connect_i2c
    window.dismiss_onboarding = dismiss_onboarding
    window.open_onboarding = lambda: setattr(window, "show_onboarding", True)
    window.dismiss_error = lambda: setattr(window, "show_error", False)

    last_spi_read: Optional[Tuple[int, bytes]] = None
    last_i2c_read: Optional[Tuple[int, bytes]] = None

    def read_spi() -> None:
        try:
            offset = parse_int(window.spi_offset)
            length = parse_int(window.spi_length, 256)
        except ValueError as exc:
            view.log(f"invalid number: {exc}")
            return

        def work() -> None:
            data = controller.spi_read(offset, length)
            if data is None:
                return

            def done() -> None:
                nonlocal last_spi_read
                last_spi_read = (offset, data)
                window.spi_read_bytes = len(data)
                if not window.spi_output.strip():
                    window.spi_output = str(default_dump_path("spi"))
                view.log(
                    f"read {len(data)} bytes ({human_size(len(data))}) at "
                    f"0x{offset:06x}; save to {window.spi_output}"
                )
                if len(data) <= 4096:
                    view.log(hex_dump(data, offset))

            view.post(done)

        run_task(work)

    def save_spi_read() -> None:
        if last_spi_read is None:
            view.log("no SPI dump in memory; read the flash first")
            return
        offset, data = last_spi_read
        suggested = Path(window.spi_output) if window.spi_output.strip() else None
        fallback = suggested or default_dump_path("spi", f"0x{offset:06x}")

        def finish(picked: Optional[Path]) -> None:
            if picked is None:
                if has_file_dialog():
                    view.log("save cancelled")
                    return
                picked = fallback
            try:
                picked.write_bytes(data)
            except OSError as exc:
                view.log(f"cannot write {picked}: {exc}")
                return
            window.spi_output = str(picked)
            view.log(f"saved {len(data)} bytes to {picked}")

        choose_path(pick_save_file, "Save SPI dump", fallback, finish)

    def browse_spi_output() -> None:
        if not has_file_dialog():
            view.log("no file chooser available; type a path instead")
            return
        suggested = (
            Path(window.spi_output) if window.spi_output.strip()
            else default_dump_path("spi")
        )
        def finish(picked: Optional[Path]) -> None:
            if picked is not None:
                window.spi_output = str(picked)

        choose_path(
            pick_save_file, "Choose where to save the SPI dump", suggested, finish
        )

    def load_spi_dump() -> None:
        if not has_file_dialog():
            view.log("no file chooser available; type a path instead")
            return
        start = (
            Path(window.spi_input).parent if window.spi_input.strip()
            else DEFAULT_DUMP_DIR
        )

        def finish(picked: Optional[Path]) -> None:
            if picked is not None:
                window.spi_input = str(picked)
                view.log(f"loaded dump path {picked}")

        choose_path(pick_open_file, "Load SPI dump", start, finish)

    def erase_sector() -> None:
        if not window.erase_armed:
            view.log("erase is not armed")
            return
        try:
            offset = parse_int(window.spi_offset)
        except ValueError as exc:
            view.log(f"invalid offset: {exc}")
            return

        def work() -> None:
            if controller.spi_erase_sector(offset):
                view.post(lambda: view.log(f"sector at 0x{offset:06x} erased"))

        run_task(work)

    def erase_chip() -> None:
        if not window.erase_armed:
            view.log("erase is not armed")
            return

        def work() -> None:
            if controller.spi_erase_chip():
                view.post(lambda: view.log("chip erased"))

        run_task(work)

    pending_write: List[Tuple[int, bytes, bool]] = []

    def start_write(offset: int, data: bytes, verify: bool,
                    allow_overflow: bool = False) -> None:
        def work() -> None:
            result = controller.spi_write(
                offset, data, verify=verify, allow_overflow=allow_overflow
            )
            if result is None:
                return
            message = f"programmed {result.length} bytes at 0x{result.offset:06x}"
            if result.sha256:
                message += f", verify OK (SHA-256 {result.sha256})"
            view.post(lambda: view.log(message))

        run_task(work)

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
        verify = window.spi_verify

        def show_confirm(data: bytes, capacity: int) -> None:
            pending_write[:] = [(offset, data, verify)]
            window.confirm_text = overflow_warning(capacity, offset, len(data))
            window.show_confirm = True

        def work() -> None:
            try:
                data = Path(path).read_bytes()
            except OSError as exc:
                view.post(lambda: view.log(f"cannot read {path}: {exc}"))
                return
            result = None
            # One BUSY/IDLE pair for the whole preflight+write sequence.
            # The JEDEC preflight probe talks to hardware and can stall on
            # a slow or absent chip, so it runs here on the worker thread
            # and through the same runner as every other operation - never
            # on the Slint event loop, never beside an in-flight op.
            with controller.operation("write"):
                capacity = view.spi_capacity
                if capacity is None:
                    probe = controller.spi_probe()
                    if probe is not None:
                        capacity = probe.chip.capacity_bytes
                if overflow_warning(capacity, offset, len(data)) is not None:
                    view.post(lambda: show_confirm(data, capacity))
                    return
                result = controller.spi_write(offset, data, verify=verify)
            if result is None:
                return
            message = f"programmed {result.length} bytes at 0x{result.offset:06x}"
            if result.sha256:
                message += f", verify OK (SHA-256 {result.sha256})"
            view.post(lambda: view.log(message))

        if not runner.run(work):
            view.log("wait for the current operation to finish")

    def confirm_write() -> None:
        window.show_confirm = False
        if not pending_write:
            return
        offset, data, verify = pending_write.pop()
        view.log(
            "WARNING: writing past the detected chip size; verify cannot "
            "detect wrap-around"
        )
        start_write(offset, data, verify, allow_overflow=True)

    def cancel_write() -> None:
        window.show_confirm = False
        if pending_write:
            pending_write.clear()
            view.log("write cancelled")

    window.confirm_accept = confirm_write
    window.confirm_cancel = cancel_write
    window.read_spi = read_spi
    window.save_spi_read = save_spi_read
    window.browse_spi_output = browse_spi_output
    window.load_spi_dump = load_spi_dump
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

        def work() -> None:
            ack = controller.i2c_probe(addr)
            view.post(lambda: view.log("ACK" if ack else "no device"))

        run_task(work)

    def detect_i2c() -> None:
        try:
            addr, addr_bytes, _ = i2c_params()
        except ValueError as exc:
            view.log(f"invalid I2C parameter: {exc}")
            return

        def work() -> None:
            info = controller.i2c_detect(addr, addr_bytes=addr_bytes)
            if info is not None:
                view.post(lambda: view.log(f"detected {info.summary}"))

        run_task(work)

    def pick_i2c_address(addr: int) -> None:
        window.i2c_addr = f"0x{addr:02x}"
        view.log(f"target EEPROM set to 0x{addr:02x}")

    def read_i2c() -> None:
        try:
            addr, addr_bytes, page_size = i2c_params()
            offset = parse_int(window.i2c_offset)
            length = parse_int(window.i2c_length, 256)
        except ValueError as exc:
            view.log(f"invalid I2C parameter: {exc}")
            return

        def work() -> None:
            # One BUSY/IDLE pair for the whole detect+read sequence, so
            # the UI does not flip to Ready (and replay the completion
            # sound) between the two hardware steps.
            with controller.operation("read"):
                read_length = length
                if read_length == 0:
                    info = controller.i2c_detect(addr, addr_bytes=addr_bytes)
                    if info is None or not info.capacity:
                        view.post(
                            lambda: view.log(
                                "capacity not detected; enter a length explicitly"
                            )
                        )
                        return
                    read_length = info.capacity
                data = controller.i2c_read(
                    addr, offset, read_length,
                    addr_bytes=addr_bytes, page_size=page_size,
                )
                if data is None:
                    return

                def done() -> None:
                    nonlocal last_i2c_read
                    last_i2c_read = (offset, data)
                    window.i2c_read_bytes = len(data)
                    if not window.i2c_output.strip():
                        window.i2c_output = str(
                            default_dump_path("i2c", f"0x{addr:02x}")
                        )
                    view.log(
                        f"read {len(data)} bytes ({human_size(len(data))}) at "
                        f"0x{offset:06x}; save to {window.i2c_output}"
                    )
                    if len(data) <= 4096:
                        view.log(hex_dump(data, offset))

                view.post(done)

        run_task(work)

    def save_i2c_read() -> None:
        if last_i2c_read is None:
            view.log("no EEPROM dump in memory; read the EEPROM first")
            return
        offset, data = last_i2c_read
        suggested = Path(window.i2c_output) if window.i2c_output.strip() else None
        fallback = suggested or default_dump_path("i2c", f"0x{offset:06x}")

        def finish(picked: Optional[Path]) -> None:
            if picked is None:
                if has_file_dialog():
                    view.log("save cancelled")
                    return
                picked = fallback
            try:
                picked.write_bytes(data)
            except OSError as exc:
                view.log(f"cannot write {picked}: {exc}")
                return
            window.i2c_output = str(picked)
            view.log(f"saved {len(data)} bytes to {picked}")

        choose_path(pick_save_file, "Save EEPROM dump", fallback, finish)

    def browse_i2c_output() -> None:
        if not has_file_dialog():
            view.log("no file chooser available; type a path instead")
            return
        suggested = (
            Path(window.i2c_output) if window.i2c_output.strip()
            else default_dump_path("i2c")
        )

        def finish(picked: Optional[Path]) -> None:
            if picked is not None:
                window.i2c_output = str(picked)

        choose_path(
            pick_save_file,
            "Choose where to save the EEPROM dump",
            suggested,
            finish,
        )

    def load_i2c_dump() -> None:
        if not has_file_dialog():
            view.log("no file chooser available; type a path instead")
            return
        start = (
            Path(window.i2c_input).parent if window.i2c_input.strip()
            else DEFAULT_DUMP_DIR
        )

        def finish(picked: Optional[Path]) -> None:
            if picked is not None:
                window.i2c_input = str(picked)
                view.log(f"loaded dump path {picked}")

        choose_path(pick_open_file, "Load EEPROM dump", start, finish)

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
        verify = window.i2c_verify

        def work() -> None:
            try:
                data = Path(path).read_bytes()
            except OSError as exc:
                view.post(lambda: view.log(f"cannot read {path}: {exc}"))
                return
            result = controller.i2c_write(
                addr, offset, data,
                addr_bytes=addr_bytes,
                page_size=page_size,
                verify=verify,
            )
            if result is None:
                return
            message = f"programmed {result.length} bytes at 0x{result.offset:06x}"
            if result.sha256:
                message += f", verify OK (SHA-256 {result.sha256})"
            view.post(lambda: view.log(message))

        run_task(work)

    def verify_i2c() -> None:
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

        def work() -> None:
            try:
                data = Path(path).read_bytes()
            except OSError as exc:
                view.post(lambda: view.log(f"cannot read {path}: {exc}"))
                return
            controller.i2c_verify(
                addr, offset, data,
                addr_bytes=addr_bytes, page_size=page_size,
            )

        run_task(work)

    window.probe_i2c = probe_i2c
    window.detect_i2c = detect_i2c
    window.pick_i2c_address = pick_i2c_address
    window.read_i2c = read_i2c
    window.save_i2c_read = save_i2c_read
    window.browse_i2c_output = browse_i2c_output
    window.load_i2c_dump = load_i2c_dump
    window.write_i2c = write_i2c
    window.verify_i2c = verify_i2c

    drain_timer = slint.Timer()
    drain_timer.start(
        slint.TimerMode.Repeated, timedelta(milliseconds=100), view.drain
    )

    view.log("YAFFlasher GUI ready")
    window.show_onboarding = onboarding_enabled()
    try:
        window.run()
    finally:
        controller.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
