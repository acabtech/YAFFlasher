#!/usr/bin/env python3
"""Generate a deterministic test ROM for flash write/read/verify testing.

The first 32 bytes are an ASCII header identifying the image; the remainder
is a reproducible xorshift32 byte stream. Identical arguments always produce
an identical file, so checksums can be compared across runs and tools.

Example:
    python3 examples/make_test_rom.py --size 0x100000 --output test-rom-1m.bin
    sha256sum test-rom-1m.bin
"""

from __future__ import annotations

import argparse

HEADER = b"YAFFlasher-TESTROM-1MiB-v1\n"
HEADER_SIZE = 32
SEED = 0xA5A5A5A5


def xorshift32(seed: int):
    """Yield deterministic 32-bit pseudo-random words."""
    state = seed & 0xFFFFFFFF
    while True:
        state ^= (state << 13) & 0xFFFFFFFF
        state ^= state >> 17
        state ^= (state << 5) & 0xFFFFFFFF
        state &= 0xFFFFFFFF
        yield state


def make_rom(size: int) -> bytes:
    if size < HEADER_SIZE:
        raise ValueError(f"size must be at least {HEADER_SIZE} bytes")
    out = bytearray(HEADER.ljust(HEADER_SIZE, b"\x00"))
    words = xorshift32(SEED)
    while len(out) < size:
        word = next(words)
        out.extend(
            (word & 0xFF, (word >> 8) & 0xFF, (word >> 16) & 0xFF, (word >> 24) & 0xFF)
        )
    return bytes(out[:size])


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--size", type=lambda x: int(x, 0), default=0x100000,
                   help="ROM size in bytes (default: 1 MiB)")
    p.add_argument("--output", default="test-rom-1m.bin", help="output file")
    args = p.parse_args()

    data = make_rom(args.size)
    with open(args.output, "wb") as f:
        f.write(data)
    print(f"wrote {len(data)} bytes to {args.output}")


if __name__ == "__main__":
    main()
