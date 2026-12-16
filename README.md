# YAFFlasher

**Yet Another Freaking Flasher** — a small, dependency-free Linux utility
that doubles as a **chip flasher** and a **general-purpose USB-to-I2C
interface** through CH341-based USB adapters. Today it covers:

- **SPI NOR flash** (25-series: W25Q, MX25, gd25, EN25, …) directly over USB
  using the CH341's native SPI stream commands (default), with an optional
  kernel `spidev` backend
- **I2C EEPROM** (24-series: 24C02 … 24C512) directly over USB with the
  CH341's native I2C stream commands
- planned: general-purpose I2C transactions (sensors, RTCs, PMICs), and
  CH34x family support — see [Roadmap](#roadmap)

No Python packages are required. Both paths need only the system
`libusb-1.0` shared library.

> ⚠️ **Experimental.** Always read and back up a chip before writing or
> erasing anything. See [Current status](#current-status) for validated
> hardware.

---

## Why another flasher?

Most CH341 tools are either Windows-only, closed-source, or tied to one
transfer mode. YAFFlasher keeps both personalities in one place, uses only
the Python standard library plus `libusb-1.0`, and does not need a kernel
I2C driver to talk to EEPROMs.

## Roadmap

YAFFlasher is evolving beyond a chip flasher into a general-purpose
USB-to-I2C interface, with multi-chip CH34x family support (CH347, CH340,
UART terminal). The plan lives in
[plans/milestones.md](plans/milestones.md):

- **v0.1.x** (released) — the flasher: CLI plus an
  optional **Slint GUI** (one pip extra, Python 3.12+), JEDEC-ID database,
  CH34x backend abstraction, general-purpose I2C CLI groundwork
- **v0.2.0** (next) — onboarding and hardware testing of new CH34x family
  chips (CH347 SPI/I2C, CH340/CH341 UART), UART terminal, library API and
  GUI support for general-purpose I2C, and 4-byte SPI addressing for
  flashes larger than 16 MiB

## Features

- SPI NOR: JEDEC ID detection, status register, 24-bit reads, page program,
  4 KiB sector erase, chip erase, read-back verify
- Direct-libusb SPI backend with queued transfers (works when the in-kernel
  `spi-ch341` driver times out); selectable `--backend spidev` fallback
- I2C EEPROM: bus scan, address probe, random reads, page-aware writes with
  write-cycle delay and optional verify, 1- or 2-byte addressing
- Clean CLI with hex dumps or raw binary output
- Read dumps are checksummed automatically (SHA-256, SPI and EEPROM) in the
  GUI Activity log and on the CLI, before the dump is saved
- A completion chime after hardware operations (GUI and interactive CLI),
  synthesized with the standard library and played through the system audio
  stack; `YAFFLASHER_SOUND=0` silences it
- Offline self-tests for both stream encoders and the flash command layer
- Helper scripts for binding `spidev` and dumping hardware diagnostics

## Requirements

- Linux with `libusb-1.0.so.0` (used by both the SPI and I2C backends)
- Optional: `spi-ch341` + `spidev` modules only for `--backend spidev`
- Python 3.10+
- Root privileges (or suitable udev/polkit rules) to access the USB device
  and `/dev/spidev*`

Tested on Omarchy (Arch Linux), kernel `7.2.15-1-omarchy`.

## Installation

```bash
cd ~/projects/YAFFlasher
python3 -m pip install -e .        # optional; or just run from the repo
```

Or use it directly without installing:

```bash
python3 -m yafflasher --help
./scripts/run.sh --help            # wraps the above in pkexec
```

### GUI (optional)

The GUI uses [Slint](https://slint.dev) and is an optional extra, so the CLI
keeps its zero-Python-dependency install:

```bash
python3 -m pip install -e '.[gui]'   # Slint requires Python 3.12+
yafflasher-gui
# or: python3 -m yafflasher.gui.slint_app
```

It currently covers SPI probe/read/write/erase and I2C EEPROM
probe/read/write, with a first-run onboarding guide (reopenable from Help)
and a persisted "don't show again" preference. See
[docs/GUI.md](docs/GUI.md) and [plans/gui-slint.md](plans/gui-slint.md).

To put it in the app launcher (and the Omarchy Menu under Apps):

```bash
./scripts/install-desktop-entry.sh
```

That writes `~/.local/share/applications/yafflasher.desktop`; no root is
needed.

## Hardware setup

The CH341 reports **VID:PID `1a86:5512`** for both its SPI and I2C
personalities. Which one is active is determined by the board's mode pins —
only one can be used at a time. Rebinding between modes usually requires
moving a jumper and replugging the adapter.

### SPI NOR flash

1. Plug in the programmer with a 25-series chip in the socket.
2. Probe the chip (the default USB backend needs no kernel driver):

   ```bash
   pkexec python3 -m yafflasher spi probe
   ```

   If the board's kernel driver is already bound, libusb detaches it
   automatically while YAFFlasher owns the interface.

3. Only if you specifically want the kernel path, bind `spidev` and pass
   `--backend spidev`:

   ```bash
   pkexec bash scripts/setup_spidev.sh bind
   pkexec python3 -m yafflasher spi --backend spidev probe
   ```

### I2C EEPROM

No kernel I2C driver is needed. The tool uses libusb directly and detaches
whatever kernel driver currently owns interface 0:

```bash
pkexec python3 -m yafflasher i2c scan
pkexec python3 -m yafflasher i2c probe --addr 0x50
```

If a kernel `i2c-ch341` driver is later available, the USB backend can be
swapped for an `i2c-dev` backend without changing the EEPROM layer.

## Usage

### SPI NOR

```bash
# Identify the chip and read its status register
yafflasher spi probe

# Hex dump the first 256 bytes
yafflasher spi read --offset 0 --length 0x100

# Dump the whole 8 MiB chip to a file
yafflasher spi read --length 0x800000 --output firmware.bin

# Erase a 4 KiB sector, then program a file at 0
yafflasher spi erase --sector --offset 0
yafflasher spi write --offset 0 --input firmware.bin

# Full chip erase
yafflasher spi erase --chip

# Use the kernel spidev backend instead of the default direct-USB backend
yafflasher spi --backend spidev probe
```

### I2C EEPROM

```bash
# Scan the bus and print an i2cdetect-style grid
yafflasher i2c scan

# Machine-readable list of the addresses that acknowledged
yafflasher i2c scan --plain

# Detect chip capacity and suggested address width / page size
yafflasher i2c detect --addr 0x50

# Read 256 bytes from a 24C256 (2-byte addresses, 64-byte pages)
yafflasher i2c read --addr 0x50 --addr-bytes 2 --length 256

# Read the whole chip (length 0 uses the detected capacity)
yafflasher i2c read --addr 0x50 --length 0 --output backup.bin

# Verify the chip against a file without writing anything
yafflasher i2c verify --addr 0x50 --addr-bytes 2 --input data.bin

# Program from offset 0
yafflasher i2c write --addr 0x50 --addr-bytes 2 --page-size 64 --input data.bin
```

`i2c scan` probes 0x03–0x77 (reserved addresses are shown as `uu` and are
never touched), and `i2c detect` infers the storage size from the address
wrap-around period. A blank chip that returns uniform data is reported as
“size unknown” rather than guessed, so a later write cannot silently wrap
into address 0.

Use `--addr-bytes 1` for parts up to 256 bytes and `--addr-bytes 2` for
larger ones. Page sizes are typically 8/16 bytes for small parts and 32/64/128
for larger ones — check the chip datasheet. The GUI's **I2C EEPROM** tab
offers the same scanner grid, one-click detection, and read / write+verify
cards laid out like the SPI tab.

## Project layout

```
YAFFlasher/
├── yafflasher/
│   ├── __main__.py      CLI (spi / i2c subcommands)
│   ├── operations.py    UI-agnostic operation layer (shared by CLI and GUI)
│   ├── notify.py        completion chime (standard-library WAV synthesis)
│   ├── gui/
│   │   └── controller.py toolkit-neutral GUI controller + event model
│   ├── ch341_spi.py     direct CH341 SPI backend (default, libusb)
│   ├── spi.py           optional spidev wrapper with kernel-correct ioctls
│   ├── flash.py         24-bit SPI NOR flash operations
│   ├── ch341_usb.py     dependency-free libusb-1.0 CH341 backend
│   └── i2c.py           CH341 I2C stream encoder + 24-series EEPROM layer
├── scripts/             setup, diagnostics and pkexec wrapper
├── tests/               offline protocol/command-framing tests
├── docs/                hardware notes, protocol reference, GUI notes
├── plans/               milestones and flashrom-parity analysis
├── Makefile
└── pyproject.toml
```

## Current status

Validated end-to-end on a **Winbond W25Q80DV** (1 MiB, JEDEC `EF 40 14`)
soldered to a CH341B board.

| Check | Result |
| --- | --- |
| USB enumeration | ✅ `1a86:5512`, product `USB UART-LPT`, bcdDevice 3.04 |
| `flashrom -p ch341a_spi` | ✅ detects `W25Q80BV/W25Q80DV`, 1024 kB |
| `yafflasher spi probe` (USB backend) | ✅ `EF 40 14`, status `0x00` |
| Read-back matches flashrom byte-for-byte | ✅ 256 B and full 1 MiB reads |
| Sector erase + page program + verify | ✅ SHA-256 match against source image |
| Kernel `spi-ch341` + `spidev` path | ❌ `ETIMEDOUT` on this board — use the default USB backend |
| I2C EEPROM on real hardware | ⏳ not yet validated (no EEPROM attached) |
| Unit tests / CI | ✅ all passing |

The write/read/verify cycle was cross-checked with flashrom: after YAFFlasher
programmed a 256-byte pattern at `0xff000`, both tools read back the identical
SHA-256 (`b19ba71f…f95cf9e`). The test sector was then erased to restore its
original blank state.

```bash
sudo flashrom -p ch341a_spi                     # W25Q80BV/W25Q80DV
sudo python3 -m yafflasher spi probe            # EF 40 14
sudo bash examples/backup.sh                    # read + checksum the chip
sudo bash examples/flash-firmware.sh firmware.bin
```

See [docs/HARDWARE.md](docs/HARDWARE.md) for raw diagnostics and
[docs/PROTOCOL.md](docs/PROTOCOL.md) for the command reference.

## Safety

- Reading is non-destructive; probing is safe.
- Erase and write commands permanently modify the chip.
- Verify the chip type, capacity and offset before programming.
- Keep a backup image created with `spi read` / `i2c read` before any write.

## License

MIT — see [LICENSE](LICENSE).
