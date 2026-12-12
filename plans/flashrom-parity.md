# flashrom CLI parity analysis

Reference: `flashrom v1.8.0` as installed on the test machine, restricted to
the `ch341a_spi` programmer and 25-series SPI NOR (the scope YAFFlasher
targets today). The I2C EEPROM side has no flashrom equivalent over CH341,
so it is tracked separately at the bottom.

Legend: ✅ parity · ⚠️ partial · ❌ missing

## Operation matrix

| flashrom | YAFFlasher today | Status | Notes |
| --- | --- | --- | --- |
| `-p ch341a_spi` | `spi --backend usb` (default) | ✅ | CH341 direct-USB backend |
| `-p linux_spi:dev=...` | `spi --backend spidev` | ✅ | kernel spidev path |
| probe only (no operation) | `spi probe` | ✅ | also prints status register |
| `-r FILE` / `--read` | `spi read --output FILE` | ✅ | file output only |
| `-w FILE` / `--write` | `spi write --input FILE` | ✅ | |
| `-w -` (stdin) | ❌ | ❌ | no stdin/stdout support |
| `-v FILE` / `--verify` | `spi write --verify` only | ⚠️ | no standalone verify command |
| `-E` / `--erase` | `spi erase --chip` | ✅ | |
| sector erase | `spi erase --sector --offset` | ✅ | flashrom erases by blocks automatically |
| block erase 32K/64K | opcodes exist in `flash.py`, no CLI | ⚠️ | add `erase --block32/--block64` |
| `-n` / `--noverify` | default is no verify | ✅ | inverse default |
| `-N` / `--noverify-all` | ❌ | ❌ | region-aware verify |
| `-c CHIP` / `--chip` | ❌ | ❌ | force chip name |
| `-f` / `--force` | ❌ | ❌ | override safety checks |
| `-L` / `--list-supported` | ❌ | ❌ | chip/programmer list |
| `--flash-name` | `spi probe` (human output) | ⚠️ | not machine-readable |
| `--flash-size` | `spi probe` (human output) | ⚠️ | not machine-readable |
| `--progress` | ❌ | ❌ | operation layer now has progress hooks |
| `-V` / `--verbose` | ❌ | ❌ | |
| `-o LOGFILE` | ❌ | ❌ | |
| `--read-repeated[=N]` | ❌ | ❌ | majority-vote unstable reads (v1.8) |
| `--flash-contents FILE` | ❌ | ❌ | assume reference contents |
| `--sacrifice-ratio N` | ❌ | ❌ | erase-unmodified-blocks tradeoff |
| `-l LAYOUT` | ❌ | ❌ | ROM layout file |
| `-i REGION[:FILE]` / `--include` | ❌ | ❌ | region-scoped read/write |
| `-x` / `--extract` | ❌ | ❌ | extract regions |
| `--ifd` | ❌ | ❌ | Intel Firmware Descriptor |
| `--fmap` / `--fmap-file` / `--fmap-verify` | ❌ | ❌ | coreboot fmap |
| `--wp-status` | ❌ | ❌ | write-protection status |
| `--wp-list` | ❌ | ❌ | supported WP ranges |
| `--wp-enable` / `--wp-disable` | ❌ | ❌ | |
| `--wp-range` / `--wp-region` | ❌ | ❌ | |
| 4-byte addressing (>16 MiB) | ❌ | ❌ | `flash.py` is 24-bit only |
| RPMC commands | ❌ | ❌ | out of scope for CH341 |

## Priority order

### P0 — flasher correctness and everyday use

1. **Standalone `verify`** (`spi verify --input FILE [--offset]`) reusing
   `operations.verify_readback`.
2. **stdin/stdout** for read and write (`-` path, or `--output -`).
3. **4-byte address mode** for chips > 16 MiB (`0x18` enter/exit, `0x21`,
   `0x3C`, `0xDC` envelopes) plus the corresponding JEDEC capacity check.
4. **Block erase CLI**: `spi erase --block32/--block64 --offset`.
5. **Machine-readable probe**: `--flash-name`, `--flash-size`, and a
   `--json` output option.
6. **Progress reporting** on read/write/erase, wired to the existing
   `progress` callbacks in `operations.py`.

### P1 — safety, diagnostics, and parity for power users

7. **Chip override and force**: `-c/--chip`, `-f/--force`.
8. **Verbose logging and logfile**: `-V`, `-o FILE`.
9. **Supported-device listing**: `--list-supported` backed by the JEDEC
   database.
10. **Status-register write / block protection** with an explicit
    confirmation prompt.
11. **`--read-repeated`** majority voting for unreliable adapters.
12. **Distinct exit codes** for NACK, timeout, no device, verify mismatch.

### P2 — layout/region workflows

13. Layout file + regions (`-l`, `-i`, `-x`).
14. `--ifd` and `--fmap` / `--fmap-file` / `--fmap-verify`.
15. Write-protection commands (`--wp-*`).
16. `--flash-contents` and `--sacrifice-ratio`.

## I2C EEPROM side (no flashrom equivalent)

The CH341 I2C personality is not a flashrom programmer. Parity here means
matching the usual `i2c-tools` / `eeprom` workflows instead:

- `i2c detect` (i2cdetect-style table with known-address hints)
- `i2c reg read/write` (8- and 16-bit register addresses)
- EEPROM size/page-size autodetect with `--no-autodetect` opt-out
- write-protect detection
- `--speed` is already implemented

## What is already better than flashrom

- Zero Python dependencies (stdlib + system libusb only)
- Native I2C EEPROM support over the same CH341
- Post-write SHA-256 verify report
- Human-readable JEDEC decode with a manufacturer/part database
