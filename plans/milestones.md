# YAFFlasher Roadmap — Milestones toward v0.3 and v0.4

Scope decisions (confirmed with the project owner):

- YAFFlasher is dual-purpose: a SPI NOR / I2C EEPROM **flasher**, and a
  **general-purpose USB-to-I2C interface** (raw transactions, register
  helpers, device-class hints, reusable library API).
- The next two milestones (v0.3.0 and v0.4.0) are developed **in parallel,
  with equal weight** — v0.1.0 and v0.2.0 are already released (see
  [CHANGELOG.md](../CHANGELOG.md)):
  - **v0.3.0** = flasher robustness (4-byte SPI addressing, status/bits,
    EEPROM heuristic autodetect) + CH341-only backend abstraction designed
    so other CH34x chips are drop-in later.
  - **v0.4.0** = the general-purpose USB-to-I2C tool on CH341, plus
    CH347/CH340 bring-up as stretch goals, and UART support as a basic
    interactive terminal with line editing and file logging.
- Chip detection: **static JEDEC-ID database for SPI NOR** (IDs are
  reliable); **heuristics for I2C 24-series EEPROMs** (no ID register
  exists).

Legend: `[ ]` open · `[~]` in progress · `[x]` done

---

## Milestone v0.3.0 — Flasher robustness + backend abstraction

Goal: complete, hardware-validated flasher on CH341, with a transport
abstraction (`chips/` protocol modules, detection by PID) so CH347/CH340
can be added without reworking callers.

### A. I2C EEPROM validation & autodetect

- [ ] Validate 24-series EEPROM end-to-end on real hardware
  (read/write/verify cycle, 1-byte and 2-byte addressing)
- [ ] Page-write boundary handling test (write crossing page boundaries)
- [ ] Heuristic EEPROM size detection (write-and-rollback address-wrap
  probing for 24C01–24C512, with timeout + `--no-autodetect` opt-out)
- [ ] Page-size heuristics and manual `--page-size` override retained
- [ ] Detect and report write-protected EEPROMs instead of silent no-op
- [ ] Offline unit tests for the detection heuristics (no hardware needed)

### B. SPI NOR robustness

- [ ] Static JEDEC-ID database (`yafflasher/chips/spi_nor_ids.py`):
  manufacturer + capacity decode, human-readable `spi probe` output
- [ ] 4-byte address mode (opcode 0x18 / enter-exit 4-byte mode, envelope
  commands 0x21/0x3C/0xDC) for chips > 16 MiB
- [ ] Block erase 32 KiB / 64 KiB CLI options (`erase --block32 --block64`)
- [ ] Status register 1 read + WIP/WEL bit interpretation in `spi probe`
- [ ] Optional status-register write-enable/clear (SRWD block-protection)
  with explicit confirmation prompt
- [ ] Write/verify flow: `spi write --verify` (read-back + SHA-256 report)
- [ ] Progress reporting on long read/write/erase operations
- [ ] Unit tests for 4-byte address framing and JEDEC decode

### C. Transport abstraction (CH34x drop-in architecture)

- [ ] Extract `Transport` interface (open/close, bulk OUT/IN, control
  transfer) from [`ch341_usb.py`](../yafflasher/ch341_usb.py)
- [ ] Move CH341 SPI/I2C stream encoding into `yafflasher/chips/ch341.py`
  behind a common `ChipDriver` interface (`spi_xfer`, `i2c_xfer`, `info`)
- [ ] Chip detection by USB PID table (`5512` → CH341, `55DB` → CH347,
  `5523`/`340` → UART-class), surfaced as `yafflasher detect`
- [ ] SPI backend selection (`usb`/`spidev`) and I2C backend selection ride
  the same abstraction; CLI unchanged
- [ ] Refactor tests to run encoder layers independently from transports

### D. Packaging, docs & release v0.3.0

- [ ] All existing tests pass; add CI job matrix for the offline tests
- [ ] Update [README.md](../README.md) current-status table with EEPROM
  hardware validation results
- [ ] Bump version to 0.1.0 in [`__init__.py`](../yafflasher/__init__.py)
  and [pyproject.toml](../pyproject.toml); CHANGELOG entry
- [ ] Tag `v0.1.0`

---

## Milestone v0.4.0 — General-purpose USB-to-I2C + CH34x family

Goal: YAFFlasher usable as a general USB-I2C interface on CH341, first
steps toward the wider CH34x family (CH347/CH340 bring-up, UART terminal).

### A. General-purpose I2C on CH341

- [ ] `yafflasher i2c xfer --addr 0x --write HEX --read N`: arbitrary
  write/read/combined transactions via the CH341 stream protocol
- [ ] `--speed` option (20/100/400/750 kHz) applied at open time and
  per-session override in library API
- [ ] Register helpers: `i2c reg read --addr --reg [--width]` and
  `i2c reg write --addr --reg --val` (8-bit and 16-bit register addresses,
  configurable endianness)
- [ ] `i2c detect`: i2cdetect-style listing with known-address hints
  (built-in table of common assignments: 0x48 LM75/TMP102, 0x50 EEPROM,
  0x68 DS1307/MPU6050, 0x76/77 BMP280/BME280, …)
- [ ] Graceful handling of bus errors (NACK, arbitration) with distinct
  exit codes and actionable messages
- [ ] Unit tests for xfer stream framing (including >32-byte segmented
  reads/writes)

### B. Reusable library API

- [ ] Public API surface: `yafflasher.i2c.open()` returns a context-managed
  bus object with `xfer()`, `read_reg()`, `write_reg()`, `scan()`
- [ ] Same object exposes EEPROM and generic-device helpers without CLI
- [ ] Documented in `docs/API.md` with copy-paste examples
- [ ] Versioned API contract (keep `__init__` exports minimal and stable)

### C. CH34x family bring-up (stretch in v0.4, core in v0.5+)

- [ ] CH347 (`1a86:55DB`) research: datasheet/protocol notes added to
  [docs/PROTOCOL.md](../docs/PROTOCOL.md)
- [ ] CH347 SPI backend on the `ChipDriver` interface (bring-up behind
  `--chip ch347` flag; parity with CH341 SPI read/probe)
- [ ] CH347 I2C backend (same bring-up bar: probe + 1-byte read)
- [ ] CH340/CH341 UART backend skeleton on the abstraction

### D. UART terminal

- [ ] `yafflasher uart --baud N`: open CH341/CH340 UART, query and set
  baud/data bits/parity/stop
- [ ] Interactive terminal: line editing (cursor, backspace, history), raw
  mode entry/exit handled safely
- [ ] Session logging to file (`--log FILE`): both directions timestamped
- [ ] Non-interactive pipe mode (`stdin→TX, RX→stdout`) kept alongside
- [ ] Unit tests for terminal state machine and log format

### E. Release v0.4.0

- [ ] Docs: general-purpose-I2C usage guide in README + examples/ scripts
  (`examples/i2c-sensor.sh`, `examples/uart-log.sh`)
- [ ] CHANGELOG, version bump, tag `v0.2.0`

---

## Dependency map

```mermaid
graph LR
    C1[v0.3 C - Transport abstraction] --> C3[v0.4 C - CH34x bring-up]
    C2[v0.3 B - SPI robustness] --> C4[v0.3 D - release v0.3]
    A2[v0.3 A - EEPROM autodetect] --> C4
    C1 --> A4[v0.4 A - general I2C]
    A4 --> B4[v0.4 B - library API]
    C1 --> D4[v0.4 D - UART terminal]
    A4 --> E4[v0.4 E - release v0.4]
    B4 --> E4
    C3 --> E4
```

Work on v0.3 tracks A/B/C and v0.4 tracks A/B can proceed concurrently;
v0.4 C (CH34x) and D (UART) depend on the v0.3 C abstraction landing first.
