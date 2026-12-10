"""Command-line entry point: python3 -m yafflasher <spi|i2c> <command>."""

from __future__ import annotations

import argparse
import hashlib
import os
import sys

from . import __version__
from .chips.spi_nor_ids import SpiNorID
from .flash import NorFlash, STATUS_BUSY, STATUS_WEL
from .i2c import CH341I2C, Eeprom
from .spi import SPI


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


def _verify_readback(read_fn, offset: int, data: bytes) -> str:
    """Read back what was programmed, compare, and return the SHA-256 hex digest.

    Raises SystemExit with an actionable message on mismatch.
    """
    read_back = read_fn(offset, len(data))
    digest = hashlib.sha256(read_back).hexdigest()
    if read_back != bytes(data):
        sys.exit(
            f"verify FAILED: read-back does not match programmed data\n"
            f"  programmed SHA-256: {hashlib.sha256(bytes(data)).hexdigest()}\n"
            f"  read-back  SHA-256: {digest}"
        )
    return digest


def _output(data: bytes, path: str | None) -> None:
    if path:
        with open(path, "wb") as f:
            f.write(data)
        print(f"wrote {len(data)} bytes to {path}", file=sys.stderr)
    else:
        _dump(data)


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    _require_root()

    if args.transport == "spi":
        if args.backend == "usb":
            from .ch341_spi import CH341SPI

            spi_factory = CH341SPI
        else:
            spi_factory = lambda: SPI(path="/dev/spidev0.0")

        with spi_factory() as spi:
            flash = NorFlash(spi)
            print(f"interface: {spi!r}", file=sys.stderr)
            if args.command == "probe":
                print(SpiNorID(bytes(flash.jedec_id().jedec)))
                st = flash.status()
                bits = []
                if st & STATUS_BUSY:
                    bits.append("WIP (busy)")
                if st & STATUS_WEL:
                    bits.append("WEL (write enabled)")
                print(f"status: 0x{st:02x}" + (f" [{', '.join(bits)}]" if bits else " [ready]"))
            elif args.command == "read":
                _output(flash.read(args.offset, args.length), args.output)
            elif args.command == "erase":
                if args.chip:
                    flash.erase_chip(timeout=args.erase_timeout)
                    print("chip erased")
                else:
                    flash.erase_sector(args.offset)
                    print(f"sector at 0x{args.offset:06x} erased")
            elif args.command == "write":
                with open(args.input, "rb") as f:
                    data = f.read()
                flash.program(args.offset, data, verify=False)
                msg = f"programmed {len(data)} bytes at 0x{args.offset:06x}"
                if args.verify:
                    digest = _verify_readback(flash.read, args.offset, data)
                    msg += f", verify OK (SHA-256 {digest})"
                print(msg)

    elif args.transport == "i2c":
        from .i2c import SPEEDS

        with CH341I2C(speed=SPEEDS[args.speed]) as i2c:
            if args.command == "xfer":
                messages = []
                if args.write is not None:
                    try:
                        payload = bytes.fromhex(args.write)
                    except ValueError:
                        sys.exit(f"invalid hex payload for --write: {args.write!r}")
                    messages.append((args.addr, False, payload))
                if args.read:
                    messages.append((args.addr, True, args.read))
                if not messages:
                    sys.exit("xfer needs --write and/or --read")
                data = i2c.transfer(messages)
                if args.read:
                    _dump(data)
                else:
                    print(f"wrote {len(args.write or '') // 2} bytes to 0x{args.addr:02x}")
            elif args.command == "scan":
                found = i2c.scan(args.first, args.last)
                print(" ".join(f"0x{a:02x}" for a in found) or "(no devices)")
            elif args.command == "probe":
                print("ACK" if i2c.probe(args.addr) else "no device")
            else:
                eeprom = Eeprom(
                    i2c,
                    args.addr,
                    addr_bytes=args.addr_bytes,
                    page_size=getattr(args, "page_size", 8),
                )
                if args.command == "read":
                    _output(eeprom.read(args.offset, args.length), args.output)
                elif args.command == "write":
                    with open(args.input, "rb") as f:
                        data = f.read()
                    eeprom.write(args.offset, data, verify=False)
                    msg = f"programmed {len(data)} bytes at 0x{args.offset:06x}"
                    if args.verify:
                        digest = _verify_readback(eeprom.read, args.offset, data)
                        msg += f", verify OK (SHA-256 {digest})"
                    print(msg)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        sys.exit(130)
