# YAFFlasher Roadmap — Milestones toward v0.1.0 and v0.2.0

Scope decisions (confirmed with the project owner):

- YAFFlasher is dual-purpose: a SPI NOR / I2C EEPROM **flasher**, and a
  **general-purpose USB-to-I2C interface** (raw transactions, register
  helpers, device-class hints, reusable library API).
- The project is **still at 0.1.0** — nothing is released yet.
  - **v0.1.0** = the full flasher toolset **plus a GUI**: CLI and an
    stdlib **Tkinter** front end (keeps the zero-dependency promise),
    flasher robustness (4-byte SPI addressing, status bits, EEPROM
    heuristic autodetect), CH341-only backend abstraction designed so
    other CH34x chips are drop-in later.
  - **v0.2.0** = **onboarding and testing of new CH34x family chips**
    (CH347 SPI/I2C, CH340/CH341 UART bring-up and validation), plus the
    general-purpose USB-to-I2C tooling on CH341.
- Chip detection: **static JEDEC-ID database for SPI NOR** (IDs are
  reliable); **heuristics for I2C 24-series EEPROMs** (no ID register
  exists).

Legend: `[ ]` open · `[~]` in progress · `[x]` done

---

## Milestone v0.1.0 — Flasher + GUI release

Goal: complete, hardware-validated flasher on CH341 — usable from both a
CLI and a Tkinter GUI — with a transport abstraction (`chips/` protocol
modules, detection by PID) so CH34x family chips can be added without
reworking callers.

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

- [x] Static JEDEC-ID database (`yafflasher/chips/spi_nor_ids.py`):
  manufacturer + capacity decode, human-readable `spi probe` output
- [ ] 4-byte address mode (opcode 0x18 / enter-exit 4-byte mode, envelope
  commands 0x21/0x3C/0xDC) for chips > 16 MiB
- [ ] Block erase 32 KiB / 64 KiB CLI options (`erase --block32 --block64`)
- [x] Status register 1 read + WIP/WEL bit interpretation in `spi probe`
- [ ] Optional status-register write-enable/clear (SRWD block-protection)
  with explicit confirmation prompt
- [x] Write/verify flow: `spi write --verify` (read-back + SHA-256 report;
  same flag and SHA-256 report on `i2c write`; offline tests with fake
  transports in tests/test_verify_flow.py)
- [ ] Progress reporting on long read/write/erase operations
- [x] Unit tests for JEDEC decode (`tests/test_spi_nor_ids.py`)
- [ ] Unit tests for 4-byte address framing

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

### D. Tkinter GUI (stdlib, zero extra dependencies)

- [ ] GUI entry point (`yafflasher-gui` / `python -m yafflasher.gui`)
  added to [pyproject.toml](../pyproject.toml) `[project.scripts]`
- [ ] Main window: chip-personality tabs (SPI NOR / I2C EEPROM)
- [ ] SPI panel: probe (JEDEC ID + status), read (offset/length/size
  preview), erase (sector/chip with confirmation), write with
  `--verify`-equivalent read-back and SHA-256 report, progress bars
- [ ] I2C panel: scan/probe table, read/write with address-bytes and
  page-size controls, hex preview
- [ ] Shared operation layer: GUI calls the same operation functions as
  the CLI (no duplicated protocol logic)
- [ ] Root-privilege handling: detect missing USB access and show a
  pkexec relaunch prompt instead of failing silently
- [ ] Error surfacing: actionable dialogs for NACK/timeout/no-device cases
- [ ] Offline UI tests (logic layer without display) where feasible;
  smoke-test script for manual GUI run

### E. General-purpose I2C groundwork (CLI-side)

- [x] `yafflasher i2c xfer --addr 0x --write HEX --read N`: arbitrary
  write/read/combined transactions via the CH341 stream protocol
- [x] `--speed` option (20/100/400/750 kHz) applied at open time
- [ ] Register helpers: `i2c reg read --addr --reg [--width]` and
  `i2c reg write --addr --reg --val` (8-bit and 16-bit register addresses)
- [ ] `i2c detect`: i2cdetect-style listing with known-address hints
  (built-in table of common assignments)
- [ ] Graceful handling of bus errors (NACK, arbitration) with distinct
  exit codes
- [x] Unit tests for xfer stream framing (including >32-byte segmented
  transfers) (tests/test_i2c_xfer.py)

### F. Packaging, docs & release v0.1.0

- [ ] All existing tests pass; add CI job matrix for the offline tests
- [ ] Update [README.md](../README.md) with GUI screenshots/usage and
  refreshed current-status table (EEPROM hardware validation)
- [ ] GUI usage documented; both entry points (`yafflasher`,
  `yafflasher-gui`) verified
- [ ] Version 0.1.0 in [`__init__.py`](../yafflasher/__init__.py) and
  [pyproject.toml](../pyproject.toml); CHANGELOG consolidated
- [ ] Tag `v0.1.0`

---

## Milestone v0.2.0 — CH34x family onboarding + general-purpose I2C

Goal: onboard and hardware-test new CH34x family chips on the transport
abstraction, and complete the general-purpose USB-to-I2C tooling.

### A. CH34x family onboarding & testing

- [ ] CH347 (`1a86:55DB`) research: datasheet/protocol notes added to
  [docs/PROTOCOL.md](../docs/PROTOCOL.md)
- [ ] CH347 SPI driver on the `ChipDriver` interface — bring-up bar:
  probe (JEDEC ID) + full-chip read parity with CH341
- [ ] CH347 I2C driver — bring-up bar: bus scan + 1-byte register read
- [ ] CH340/CH341 UART driver skeleton — bring-up bar: open, set baud,
  echo test loop
- [ ] Hardware validation matrix in README (per chip, per personality:
  validated / partial / untested)
- [ ] PID-based `yafflasher detect` extended to the new chips
- [ ] On-hardware test scripts under `tests/` or `scripts/` gated on
  device presence (skip cleanly when the chip is absent)

### B. General-purpose I2C completion (library + GUI)

- [ ] Public library API: `yafflasher.i2c.open()` → context-managed bus
  with `xfer()`, `read_reg()`, `write_reg()`, `scan()`; documented in
  `docs/API.md`
- [ ] GUI wiring for the general-purpose I2C operations (xfer composer,
  register read/write panel)
- [ ] EEPROM heuristic autodetect surfaced in both GUI and library API

### C. UART terminal

- [ ] `yafflasher uart --baud N`: query/configure baud/data bits/parity/stop
- [ ] Interactive terminal with line editing (cursor, backspace, history)
  and safe raw-mode entry/exit
- [ ] Session logging to file (`--log FILE`): both directions timestamped
- [ ] Non-interactive pipe mode (`stdin→TX, RX→stdout`) kept alongside
- [ ] Unit tests for the terminal state machine and log format

### D. Release v0.2.0

- [ ] Docs: CH34x onboarding guide, general-purpose-I2C usage guide,
  examples (`examples/i2c-sensor.sh`, `examples/uart-log.sh`)
- [ ] CHANGELOG, version bump, tag `v0.2.0`

---

## Dependency map

```mermaid
graph LR
    C1[v0.1 C - Transport abstraction] --> A1[v0.2 A - CH34x onboarding]
    C2[v0.1 B - SPI robustness] --> F1[v0.1 F - release v0.1]
    A2[v0.1 A - EEPROM autodetect] --> F1
    C1 --> E1[v0.1 E - general I2C CLI]
    D1[v0.1 D - Tkinter GUI] --> F1
    E1 --> B1[v0.2 B - library + GUI I2C]
    A1 --> C1[v0.2 C - UART terminal]
    B1 --> D1[v0.2 D - release v0.2]
    A1 --> D1
    C1 --> D1
```

Work on v0.1 tracks A/B/C/D can proceed concurrently (E after C); all of
v0.2's CH34x and UART work depends on the v0.1 C abstraction landing first.
