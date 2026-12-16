"""Command-line entry point: python3 -m yafflasher <spi|i2c> <command>."""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
from typing import Callable

from . import __version__
from .i2c import CH341I2C, SPEEDS
from .notify import play_completion_sound
from .operations import (
    I2cService,
    OperationError,
    SpiService,
    VerifyError,
    verify_readback,
)


def _require_root() -> None:
    if os.geteuid() != 0:
        sys.exit("Root required for direct USB/spidev access. Re-run with: pkexec python3 -m yafflasher ...")


def _dump(data: bytes, offset: int = 0) -> None:
    for i in range(0, len(data), 16):
        chunk = data[i : i + 16]
        ascii_ = "".join(chr(c) if 32 <= c < 127 else "." for c in chunk)
        print(f"{offset + i:08x}  {chunk.hex(' '):<47}  |{ascii_}|")


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="yafflasher",
        description="Yet Another Freaking Flasher - CH341 SPI NOR and I2C EEPROM utility",
    )
    p.add_argument("--version", action="version", version=f"YAFFlasher {__version__}")
    sub = p.add_subparsers(dest="transport", required=True)

    spi = sub.add_parser("spi", help="SPI NOR flash via the CH341")
    spi.add_argument(
        "--backend",
        choices=("usb", "spidev"),
        default="usb",
        help="transport: usb (direct libusb, default) or spidev (kernel driver)",
    )
    sp = spi.add_subparsers(dest="command", required=True)
    sp.add_parser("probe", help="read JEDEC ID and status register")
    r = sp.add_parser("read", help="read flash contents")
    r.add_argument("--offset", type=lambda x: int(x, 0), default=0)
    r.add_argument("--length", type=lambda x: int(x, 0), default=256)
    r.add_argument("--output")
    e = sp.add_parser("erase", help="erase flash")
    eg = e.add_mutually_exclusive_group(required=True)
    eg.add_argument("--sector", action="store_true", help="erase 4 KiB sector at --offset")
    eg.add_argument("--chip", action="store_true", help="whole-chip erase")
    e.add_argument("--erase-timeout", type=float, default=300.0,
                   help="busy-wait timeout in seconds for --chip erase "
                        "(large chips can take minutes)")
    e.add_argument("--offset", type=lambda x: int(x, 0), default=0)
    w = sp.add_parser("write", help="program flash from a binary file")
    w.add_argument("--offset", type=lambda x: int(x, 0), default=0)
    w.add_argument("--input", required=True)
    w.add_argument("--verify", action="store_true",
                   help="read back after programming and compare (reports SHA-256)")

    i2c = sub.add_parser("i2c", help="I2C EEPROM via the CH341 USB interface")
    i2c.add_argument("--speed", choices=("20k", "100k", "400k", "750k"),
                     default="100k", help="I2C bus speed (default: 100k)")
    ip = i2c.add_subparsers(dest="command", required=True)
    x = ip.add_parser("xfer", help="arbitrary I2C write/read/combined transaction")
    x.add_argument("--addr", type=lambda x: int(x, 0), required=True,
                   help="7-bit device address (e.g. 0x48)")
    x.add_argument("--write", help="hex payload to write, colon-free (e.g. 1a2b3c)")
    x.add_argument("--read", type=int, default=0,
                   help="number of bytes to read")
    s = ip.add_parser("scan", help="scan I2C addresses")
    s.add_argument("--first", type=lambda x: int(x, 0), default=0x03)
    s.add_argument("--last", type=lambda x: int(x, 0), default=0x77)
    pr = ip.add_parser("probe", help="check whether an EEPROM responds")
    pr.add_argument("--addr", type=lambda x: int(x, 0), default=0x50)
    ir = ip.add_parser("read", help="read EEPROM contents")
    ir.add_argument("--addr", type=lambda x: int(x, 0), default=0x50)
    ir.add_argument("--offset", type=lambda x: int(x, 0), default=0)
    ir.add_argument("--length", type=lambda x: int(x, 0), default=256)
    ir.add_argument("--addr-bytes", type=int, choices=(1, 2), default=1)
    ir.add_argument("--output")
    iw = ip.add_parser("write", help="program EEPROM from a binary file")
    iw.add_argument("--addr", type=lambda x: int(x, 0), default=0x50)
    iw.add_argument("--offset", type=lambda x: int(x, 0), default=0)
    iw.add_argument("--input", required=True)
    iw.add_argument("--addr-bytes", type=int, choices=(1, 2), default=1)
    iw.add_argument("--page-size", type=lambda x: int(x, 0), default=8)
    iw.add_argument("--verify", action="store_true",
                    help="read back after programming and compare (reports SHA-256)")
    return p


def _verify_readback(read_fn: Callable[[int, int], bytes], offset: int,
                     data: bytes) -> str:
    """Read back what was programmed, compare, and return the SHA-256 digest.

    Raises SystemExit with an actionable message on mismatch.
    """
    try:
        return verify_readback(read_fn, offset, data)
    except VerifyError as exc:
        sys.exit(f"verify FAILED: {exc}")


def _output(data: bytes, path: str | None) -> None:
    print(
        f"read {len(data)} bytes, SHA-256 {hashlib.sha256(data).hexdigest()}",
        file=sys.stderr,
    )
    if path:
        with open(path, "wb") as f:
            f.write(data)
        print(f"wrote {len(data)} bytes to {path}", file=sys.stderr)
    else:
        _dump(data)


def _sound_enabled() -> bool:
    """Play the completion sound only for an interactive terminal."""
    try:
        if not sys.stderr.isatty():
            return False
    except (AttributeError, ValueError):
        return False
    return os.environ.get("YAFFLASHER_SOUND", "1").lower() not in (
        "0", "off", "no", "false"
    )


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    _require_root()
    try:
        return _dispatch(args)
    finally:
        if _sound_enabled():
            play_completion_sound(bell=False)


def _dispatch(args: argparse.Namespace) -> int:
    if args.transport == "spi":
        with SpiService(backend=args.backend) as spi:
            print(f"interface: {spi.spi!r}", file=sys.stderr)
            if args.command == "probe":
                result = spi.probe()
                print(result.chip)
                print(result.status_text)
            elif args.command == "read":
                _output(spi.read(args.offset, args.length), args.output)
            elif args.command == "erase":
                if args.chip:
                    spi.erase_chip(timeout=args.erase_timeout)
                    print("chip erased")
                else:
                    spi.erase_sector(args.offset)
                    print(f"sector at 0x{args.offset:06x} erased")
            elif args.command == "write":
                with open(args.input, "rb") as f:
                    data = f.read()
                try:
                    result = spi.write(args.offset, data, verify=args.verify)
                except OperationError as exc:
                    sys.exit(f"write refused: {exc}")
                msg = f"programmed {result.length} bytes at 0x{result.offset:06x}"
                if result.sha256:
                    msg += f", verify OK (SHA-256 {result.sha256})"
                print(msg)

    elif args.transport == "i2c":
        with I2cService(
            speed=args.speed,
            i2c_factory=lambda: CH341I2C(speed=SPEEDS[args.speed]),
        ) as i2c:
            if args.command == "xfer":
                payload = None
                if args.write is not None:
                    try:
                        payload = bytes.fromhex(args.write)
                    except ValueError:
                        sys.exit(f"invalid hex payload for --write: {args.write!r}")
                if payload is None and not args.read:
                    sys.exit("xfer needs --write and/or --read")
                data = i2c.xfer(args.addr, write=payload, read=args.read)
                if args.read:
                    _dump(data)
                else:
                    print(f"wrote {len(payload or b'')} bytes to 0x{args.addr:02x}")
            elif args.command == "scan":
                found = i2c.scan(args.first, args.last)
                print(" ".join(f"0x{a:02x}" for a in found) or "(no devices)")
            elif args.command == "probe":
                print("ACK" if i2c.probe(args.addr) else "no device")
            elif args.command == "read":
                _output(
                    i2c.read(args.addr, args.offset, args.length,
                             addr_bytes=args.addr_bytes),
                    args.output,
                )
            elif args.command == "write":
                with open(args.input, "rb") as f:
                    data = f.read()
                result = i2c.write(
                    args.addr, args.offset, data,
                    addr_bytes=args.addr_bytes,
                    page_size=args.page_size,
                    verify=args.verify,
                )
                msg = f"programmed {result.length} bytes at 0x{result.offset:06x}"
                if result.sha256:
                    msg += f", verify OK (SHA-256 {result.sha256})"
                print(msg)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        sys.exit(130)
