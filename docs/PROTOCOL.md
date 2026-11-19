# CH341 command reference (as used by YAFFlasher)

Quick reference for the USB commands used by this project. Values come from
the WinChipHead/VinChip DLL headers and the upstream Linux `i2c-ch341` and
`spi-ch341` drivers.

## USB endpoints and vendor requests

| Name | Value |
| --- | --- |
| VID | `0x1A86` |
| PID (I2C / EPP / MEM mode) | `0x5512` |
| PID (UART mode) | `0x5523` |
| Bulk OUT endpoint | `0x02` |
| Bulk IN endpoint | `0x82` |
| Interrupt IN endpoint | `0x81` |
| Vendor write / read | `0x40` / `0xC0` |
| Interface | `0` |
| USB packet size | 32 bytes |

## I2C stream commands

I2C transactions are sent as a stream of 32-byte bulk-OUT segments. Each
segment starts with `0xAA` (`CMD_I2C_STREAM`) and ends with `0x00`
(`CMD_I2C_STM_END`). Commands inside a segment:

| Byte | Meaning |
| --- | --- |
| `0x74` | START |
| `0x75` | STOP |
| `0x80 \| n` | Write `n` bytes (address byte counts as the first) |
| `0xC0 \| k` | Read `k` bytes with ACK (`k > 0`) |
| `0xC0` | Read final byte with NACK |
| `0x60 \| speed` | Set I2C speed (0=20 kHz, 1=100 kHz, 2=400 kHz, 3=750 kHz) |
| `0x00` | End of stream |

Speed is set once at open time with:

```
AA 61 00        # 0x60 | 1 = 100 kHz, then END
```

Examples:

- Probe address `0x50`: `AA 74 81 A0 75 00`
- Write `0xAB` to EEPROM offset `0x00`: `AA 74 83 A0 00 AB 75 00`
- Read 2 bytes from offset `0x00`:
  `AA 74 82 A0 00 74 81 A1 C1 C0 75 00` (expect 2 bytes on bulk IN)

For a read, the number of bytes requested on bulk IN must equal the number
of bytes described by the `STM_IN` commands. `build_stream()` in
`yafflasher/i2c.py` tracks this automatically and splits long transfers into
segments.

## SPI flash commands (via spidev)

Standard 24-bit SPI NOR command set used by `yafflasher/flash.py`:

| Command | Opcode |
| --- | --- |
| Write enable / disable | `0x06` / `0x04` |
| Read status register 1 | `0x05` |
| Read data | `0x03` |
| Page program | `0x02` |
| Sector erase (4 KiB) | `0x20` |
| Block erase (32/64 KiB) | `0x52` / `0xD8` |
| Chip erase | `0xC7` |
| JEDEC ID | `0x9F` |

Chips above 16 MiB usually need a 4-byte address mode, which is not
implemented yet (planned for v0.1.0 — see
[plans/milestones.md](../plans/milestones.md)).

## CH34x family scope

YAFFlasher currently implements the CH341 (`1a86:5512`) protocol only. The
[roadmap](../plans/milestones.md) targets CH347 (`1a86:55DB`) SPI/I2C and
CH340/CH341 UART onboarding and validation in v0.2.0; their protocol
details will be documented here as those backends are brought up.

## References

- Linux `drivers/spi/spi-ch341.c`
- Linux `i2c-ch341` MFD cell driver patch (Frank Zago / Marco Gittler)
- `gmarco/i2c-ch341` out-of-tree driver
- `stefanct/ch341eepromtool` (vendor DLL protocol reference)
