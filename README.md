# YAFFlasher

**Yet Another Freaking Flasher** — a small, dependency-free Linux utility for
reading, erasing and programming chips through CH341-based USB adapters:

- **SPI NOR flash** (25-series: W25Q, MX25, gd25, EN25, …) via the kernel
  `spi-ch341` driver and `/dev/spidev`
- **I2C EEPROM** (24-series: 24C02 … 24C512) directly over USB with the
  CH341's native I2C stream commands

No Python packages are required. The I2C path only needs the system
`libusb-1.0` shared library.

> ⚠️ **Experimental.** Hardware validation is in progress — see
> [Current status](#current-status). Always read and back up a chip before
> writing or erasing anything.

---

## Why another flasher?

Most CH341 tools are either Windows-only, closed-source, or tied to one
transfer mode. YAFFlasher keeps both personalities in one place, uses only
the Python standard library plus `libusb-1.0`, and does not need a kernel
I2C driver to talk to EEPROMs.

## Features

- SPI NOR: JEDEC ID detection, status register, 24-bit reads, page program,
  4 KiB sector erase, chip erase, optional read-back verify
- I2C EEPROM: bus scan, address probe, random reads, page-aware writes with
  write-cycle delay and optional verify, 1- or 2-byte addressing
- Clean CLI with hex dumps or raw binary output
- Offline self-tests for the I2C stream encoder
- Helper scripts for binding `spidev` and dumping hardware diagnostics

## Requirements

- Linux with:
  - `spi-ch341` module (in mainline since ~6.x) for SPI NOR
  - `spidev` module for userspace SPI
  - `libusb-1.0.so.0` for I2C EEPROMs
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

## Hardware setup

The CH341 reports **VID:PID `1a86:5512`** for both its SPI and I2C
personalities. Which one is active is determined by the board's mode pins —
only one can be used at a time. Rebinding between modes usually requires
moving a jumper and replugging the adapter.

### SPI NOR flash

1. Plug in the programmer with a 25-series chip in the socket.
2. Bind `spidev` to the CH341 SPI device:

   ```bash
   pkexec bash scripts/setup_spidev.sh bind
   ls -l /dev/spidev0.0
   ```

3. Probe the chip:

   ```bash
   pkexec python3 -m yafflasher spi probe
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
```

### I2C EEPROM

```bash
# Find devices
yafflasher i2c scan

# Read 256 bytes from a 24C256 (2-byte addresses, 64-byte pages)
yafflasher i2c read --addr 0x50 --addr-bytes 2 --length 256

# Program from offset 0
yafflasher i2c write --addr 0x50 --addr-bytes 2 --page-size 64 --input data.bin
```

Use `--addr-bytes 1` for 24C01–24C16 and `--addr-bytes 2` for 24C32 and
larger. Page sizes are typically 8/16 bytes for small parts and 32/64/128
for larger ones — check the chip datasheet.

## Project layout

```
YAFFlasher/
├── yafflasher/
│   ├── __main__.py      CLI (spi / i2c subcommands)
│   ├── spi.py           spidev wrapper with kernel-correct ioctl encoding
│   ├── flash.py         24-bit SPI NOR flash operations
│   ├── ch341_usb.py     dependency-free libusb-1.0 CH341 backend
│   └── i2c.py           CH341 I2C stream encoder + 24-series EEPROM layer
├── scripts/             setup, diagnostics and pkexec wrapper
├── tests/               offline stream-encoder tests
├── docs/                hardware notes and protocol reference
├── Makefile
└── pyproject.toml
```

## Current status

The programmer/adapter itself works; **no flash chip was seated in the socket
during initial diagnostics**, which explains the `0xFF` MISO reads below.

| Check | Result |
| --- | --- |
| USB enumeration | ✅ `1a86:5512`, product `USB UART-LPT`, bcdDevice 3.04 |
| `spi-ch341` driver bound | ✅ `spi0` master, `spi0.0` (modalias `spi:spi-ch341a`) |
| Binding `spidev` to `spi0.0` | ✅ `/dev/spidev0.0` appears |
| SPI mode/speed ioctls | ✅ mode 0, 100 kHz – 1 MHz accepted |
| `flashrom -p ch341a_spi` | ✅ programmer initialises, revision 3.0.4 |
| JEDEC read with no chip seated | ⚠️ `0xFF` (expected with MISO floating) |
| Kernel `spidev` transfer | ⚠️ `ETIMEDOUT` with no chip seated |
| Unit tests / CI | ✅ all passing |

Once a Winbond 25-series chip is installed with the board's SPI/I2C jumper in
the **SPI** position, the expected workflow is:

```bash
sudo flashrom -p ch341a_spi                     # should report e.g. W25Q64.W
sudo python3 -m yafflasher spi probe            # JEDEC ID + status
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
