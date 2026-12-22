"""Static JEDEC-ID database for SPI NOR flash chips.

IDs are reliable for SPI NOR, so a static table gives a human-readable
``spi probe`` output. The table covers the families most commonly paired
with a CH341 (Winbond, GigaDevice, Macronix, Micron, and a few others).
Unknown IDs still decode generically: manufacturer byte lookup when the
(manufacturer, type) pair is not in the table, and the standard capacity
encoding (``1 << capacity_id`` for 0x12..0x3F).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple


@dataclass(frozen=True)
class ChipID:
    jedec: bytes  # 3 bytes: manufacturer, memory type, capacity
    name: str
    capacity_bytes: int


@dataclass(frozen=True)
class Manufacturer:
    id: int
    name: str


MANUFACTURERS: dict[int, str] = {
    0xEF: "Winbond",
    0xC8: "GigaDevice",
    0xC2: "Macronix",
    0x20: "Micron/Numonyx/ST",
    0x1F: "Atmel/Adesto",
    0xBF: "SST",
    0x37: "AMIC",
    0x85: "Puya",
    0x9D: "ISSI",
    0xD5: "ISSI (alt)",
    0x62: "SANYO",
    0xE0: "XMC",
    0xA1: "Fudan Micro",
    0x5E: "Zempro",
    0x51: "SPANSION (alt)",
    0x01: "Spansion/Cypress",
    0x34: "Nor Memory (Fudan alt)",
    0x8C: "Excel Semiconductor",
    0xD8: "XTX",
    0xB0: "XTX (alt)",
    0xCD: "Fudan (alt)",
}

# (manufacturer, memory_type, capacity_id) -> chip description, keyed under
# manufacturer.
# Many families use the same memory type across capacities, so the key is
# the (type, capacity) pair to stay unambiguous.
_PARTS: dict[Tuple[int, int, int], str] = {}

# Per-part densities for chips whose capacity_id does not follow the
# standard log2 encoding (0x12..0x3F).
_PART_SIZES: dict[Tuple[int, int, int], int] = {}


def _add(manu: int, mtype: int, cap: int, name: str,
         size: Optional[int] = None) -> None:
    _PARTS[(manu, mtype, cap)] = name
    if size is not None:
        _PART_SIZES[(manu, mtype, cap)] = size


# --- Winbond (0xEF) ---------------------------------------------------------
_wb = (
    # W25X / W25Q families. capacity_id = log2(bytes in KiB steps):
    # 0x12=256KiB(2Mbit), 0x13=512KiB, 0x14=1MiB, ..., 0x1B=128MiB.
    (0x30, 0x12, "W25X20"),
    (0x30, 0x13, "W25X40"),
    (0x30, 0x14, "W25X80"),
    (0x30, 0x15, "W25X16"),
    (0x30, 0x16, "W25X32"),
    (0x30, 0x17, "W25X64"),
    (0x40, 0x12, "W25Q20"),
    (0x40, 0x13, "W25Q40"),
    (0x40, 0x14, "W25Q80"),
    (0x40, 0x15, "W25Q16"),
    (0x40, 0x16, "W25Q32"),
    (0x40, 0x17, "W25Q64"),
    (0x40, 0x18, "W25Q128"),
    (0x40, 0x19, "W25Q256"),
    (0x40, 0x1A, "W25Q512"),
    (0x40, 0x1B, "W25Q010"),
    (0x50, 0x12, "W25Q20 (1V8)"),
    (0x50, 0x13, "W25Q40 (1V8)"),
    (0x50, 0x14, "W25Q80 (1V8)"),
    (0x50, 0x15, "W25Q16 (1V8)"),
    (0x60, 0x12, "W25Q20 (W)"),
    (0x60, 0x13, "W25Q40 (W)"),
    (0x60, 0x14, "W25Q80 (W)"),
    (0x60, 0x15, "W25Q16 (W)"),
    (0x60, 0x16, "W25Q32 (W)"),
    (0x60, 0x17, "W25Q64 (W)"),
    (0x60, 0x18, "W25Q128 (W)"),
    (0x70, 0x17, "W25Q64 (Q)"),
    (0x70, 0x18, "W25Q128 (Q)"),
)
for mtype, cap, name in _wb:
    _add(0xEF, mtype, cap, name)

# --- GigaDevice (0xC8) ------------------------------------------------------
for cap, name in (
    (0x13, "GD25LQ40"),
    (0x14, "GD25LQ80"),
    (0x15, "GD25LQ16"),
    (0x16, "GD25Q32"),
    (0x17, "GD25Q64"),
    (0x18, "GD25Q128"),
    (0x19, "GD25Q256"),
):
    _add(0xC8, 0x40, cap, name)

# --- Macronix (0xC2) --------------------------------------------------------
for cap, name in (
    (0x14, "MX25L8005"),
    (0x15, "MX25L1605"),
    (0x16, "MX25L3205"),
    (0x17, "MX25L6405"),
    (0x18, "MX25L128"),
    (0x19, "MX25L256"),
    (0x1A, "MX25L512"),
):
    _add(0xC2, 0x20, cap, name)

# --- Micron/ST (0x20) -------------------------------------------------------
for mtype, cap, name in (
    (0x20, 0x14, "M25P80"),
    (0x20, 0x15, "M25P16"),
    (0x20, 0x16, "M25P32"),
    (0x20, 0x17, "M25P64"),
    (0x20, 0x18, "M25P128"),
    (0xBA, 0x17, "N25Q064"),
    (0xBA, 0x18, "N25Q128"),
    (0xBA, 0x19, "N25Q256"),
    (0xBB, 0x17, "N25Q064 (3V)"),
    (0xBB, 0x18, "N25Q128 (3V)"),
):
    _add(0x20, mtype, cap, name)

# --- SST (0xBF) -------------------------------------------------------------
# SST capacity IDs do not follow the standard log2 encoding (0x13..0x3F),
# so each part is registered with its real JEDEC capacity ID and density.
for mtype, cap, name, size in (
    (0x25, 0x8D, "SST25VF040B", 512 * 1024),
    (0x25, 0x8E, "SST25VF080B", 1024 * 1024),
    (0x25, 0x41, "SST25VF016B", 2 * 1024 * 1024),
    (0x25, 0x4A, "SST25VF032B", 4 * 1024 * 1024),
    (0x25, 0x4B, "SST25VF064C", 8 * 1024 * 1024),
):
    _add(0xBF, mtype, cap, name, size)

# --- AMIC (0x37) ------------------------------------------------------------
for cap, name in (
    (0x14, "A25L080"),
    (0x15, "A25L016"),
    (0x16, "A25L032"),
):
    _add(0x37, 0x30, cap, name)

# --- Puya (0x85) ------------------------------------------------------------
for cap, name in (
    (0x13, "P25Q40"),
    (0x14, "P25Q80"),
    (0x15, "P25Q16"),
    (0x16, "P25Q32"),
):
    _add(0x85, 0x60, cap, name)

# --- XMC (0xE0) -------------------------------------------------------------
for cap, name in (
    (0x14, "XM25QH80"),
    (0x15, "XM25QH16"),
    (0x16, "XM25QH32"),
    (0x17, "XM25QH64"),
    (0x18, "XM25QH128"),
):
    _add(0xE0, 0x40, cap, name)


class SpiNorID:
    """Decoded JEDEC identity for an SPI NOR chip."""

    def __init__(self, jedec: bytes) -> None:
        if len(jedec) != 3:
            raise ValueError("JEDEC ID must be 3 bytes")
        self.manufacturer_id = jedec[0]
        self.memory_type = jedec[1]
        self.capacity_id = jedec[2]

    @property
    def manufacturer_name(self) -> str:
        return MANUFACTURERS.get(self.manufacturer_id, f"unknown (0x{self.manufacturer_id:02x})")

    @property
    def part_name(self) -> Optional[str]:
        return _PARTS.get(
            (self.manufacturer_id, self.memory_type, self.capacity_id)
        )

    @property
    def capacity_bytes(self) -> Optional[int]:
        size = _PART_SIZES.get(
            (self.manufacturer_id, self.memory_type, self.capacity_id)
        )
        if size is not None:
            return size
        if 0x12 <= self.capacity_id <= 0x3F:
            return 1 << self.capacity_id
        return None

    @property
    def capacity_human(self) -> str:
        n = self.capacity_bytes
        if n is None:
            return "unknown capacity"
        if n >= (1 << 20):
            v = n / (1 << 20)
            return f"{v:g} MiB" if v != int(v) else f"{int(v)} MiB"
        return f"{n // 1024} KiB"

    def __str__(self) -> str:
        part = self.part_name
        part_s = f"{part} ({self.manufacturer_name})" if part else self.manufacturer_name
        return (
            f"chip: {part_s} "
            f"[JEDEC {self.jedec.hex(' ')} "
            f"(manufacturer=0x{self.manufacturer_id:02x}, "
            f"type=0x{self.memory_type:02x}, "
            f"capacity=0x{self.capacity_id:02x}), "
            f"{self.capacity_human}]"
        )

    @property
    def jedec(self) -> bytes:
        return bytes((self.manufacturer_id, self.memory_type, self.capacity_id))
