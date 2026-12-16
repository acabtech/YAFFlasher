# Changelog

All notable changes to this project are documented here.

## [0.1.4] - 2026-12-16

### Added
- `i2c scan` prints an i2cdetect-style 16×8 grid of 0x00–0x7F, marking
  reserved addresses as `uu` and free ones as `--`; `--plain` keeps the
  one-line address list. The sweep probes 0x03–0x77 like `i2cdetect`.
- `i2c detect` identifies an EEPROM's storage size from its address
  wrap-around period and suggests `--addr-bytes`, `--page-size` and
  `--length`. Uniform (blank) chips report “size unknown” instead of being
  guessed at.
- `i2c verify` reads a range back and compares it with a file, printing the
  SHA-256 and failing on mismatch; nothing is written.
- `i2c read --length 0` reads the whole detected chip.
- Writes use ACK polling with a datasheet-time fallback instead of fixed
  sleeps, so write cycles finish as soon as the EEPROM is ready.
- The GUI I2C tab now mirrors the SPI layout: Device card (connect / scan /
  detect + bus speed), a clickable scanner grid, a Target EEPROM card, and
  Read | Write+Verify columns. Detection fills in capacity, address width
  and page size automatically, and current operations report verify
  digests and detection results in the Activity log.

## [0.1.3] - 2026-12-16

### Added
- The GUI header shows the running version next to the YAFFlasher
  wordmark.
- SPI and EEPROM read dumps are checksummed automatically: the SHA-256 is
  logged in the Activity window (GUI) and printed to stderr (CLI) as soon
  as the dump is read, before it is saved anywhere.
- A completion chime plays when a hardware operation finishes, in the GUI
  and in an interactive CLI. The sound is synthesized with the standard
  library and played through the system player (PipeWire, PulseAudio,
  ALSA, ffmpeg, or macOS `afplay`), falling back to the terminal bell. Set
  `YAFFLASHER_SOUND=0` to silence it.

### Changed
- Environment variables now use the `YAFFLASHER_` prefix to match the
  product name (`YAFFLASHER_SOUND`, `YAFFLASHER_E2E`, …).

### Fixed
- The release-test rate pacer restarts its timing when a phase label
  repeats, and the chime synthesis clamps the final note to its buffer.
- The completion-sound helper tolerates a missing or closed stderr.

## [0.1.2] - 2026-12-13

Patch release adding the on-hardware release test.

### Added
- Skippable on-hardware release test (`make e2e`) that probes the 1 MiB
  SPI NOR test chip, erases it, checks the blank state, and flashes the
  release image with verify enabled. It skips when the local test image,
  the CH341, or the chip is absent.
- Optional pacing for the release test: `YAFFLASHER_E2E_RATE_KIB` sets an
  effective hardware rate (verified at ~60 KiB/s), and
  `YAFFLASHER_E2E_THROTTLE` keeps the half/quarter-speed form.

## [0.1.1] - 2026-12-13

First tagged release of the flasher and Slint GUI (see
[plans/milestones.md](plans/milestones.md) for the roadmap).

### Added
- Live GUI progress for SPI/I2C reads, writes and write verification:
  phase, bytes done/total, percent, kB/s, ETA, and 5-second milestones in
  the Activity log
- Save dump, Browse and Load dump controls for SPI and I2C images, with
  suggested filenames under `~/Downloads` and native file choosers
- Auto-sized SPI reads: probing a chip fills the read length from its JEDEC
  capacity without overwriting a manual length for the same chip
- Desktop launcher support: `scripts/install-desktop-entry.sh` installs a
  per-user `.desktop` entry (and an Omarchy Menu example) so the GUI appears
  under Apps
- Optional **Slint GUI** (`.[gui]` extra, `yafflasher-gui` entry point):
  tabbed SPI/I2C panels, first-run onboarding (persisted preference),
  progress bar, and SPI probe/read/write/erase plus I2C EEPROM
  probe/read/write, all built on the toolkit-neutral `FlasherController`
- Shared, UI-agnostic operation layer (`operations.py`) with `SpiService` /
  `I2cService`, `SpiProbeResult` / `WriteResult`, progress callbacks, and a
  reusable `verify_readback` helper
- Toolkit-neutral GUI controller (`gui/controller.py`) with an event model,
  ready for a Tkinter, GTK or Slint front end
- `docs/GUI.md` (toolkit comparison) and `plans/flashrom-parity.md` (CLI gap
  analysis against flashrom v1.8.0)
- Offline tests for the operation layer and GUI controller
- Initial repository scaffolding, MIT license and CI workflow
- `spi` backend via Linux `spidev` with kernel-correct ioctl encoding
- Direct CH341 SPI backend (`ch341_spi.py`) using the `0xA8` SPI stream
  command, with bit reversal and 31-byte packet chunking; `--backend
  usb|spidev` CLI option with direct USB as the default
- Queued asynchronous USB transfers (`CH341USB.bulk_transfer`) so large
  reads no longer time out
- SPI NOR support: JEDEC ID, status, read, page program, sector/chip erase
- `ch341_usb` libusb-1.0 backend for CH341 I2C mode
- I2C stream encoder and 24-series EEPROM read/write support
- CLI with `spi` and `i2c` subcommands
- Offline unit tests for stream encoding, probe handling, flash commands
  and SPI backend framing
- Hardware and protocol documentation

### Changed
- GUI hardware work runs on a worker thread, so the window stays responsive
  during long reads and writes
- The Slint layout is responsive and vertically scrollable; the Activity
  panel is flexible instead of fixed-height, with room for about three log
  lines at minimum
- On windows at least 12:9 wide, the SPI Read card and the combined
  Write/Erase card sit side by side in two balanced columns; narrower
  windows stack them vertically
- The I2C tab uses the same two-column arrangement (bus and EEPROM settings
  beside read/write) on wide windows
- Text fields share one consistent style, so the focused field no longer
  changes size or color
- The GUI header shows the YAFFlasher logo and wordmark instead of plain
  title and tagline text
- The GUI forces a dark palette, fixing white-on-white text
- Reads keep their dump in memory until it is explicitly saved

### Fixed
- I2C address probes now read the CH341 status byte and detect NACK correctly
- Duplicate completion lines when Read was clicked twice; only one hardware
  operation can run at a time
- A failed progress update no longer stops later GUI updates
- Native file choosers run off the UI thread, so opening or saving a dump no
  longer makes the window unresponsive
- SPI writes are checked against the detected chip capacity: an oversized
  image is refused by the CLI and asks for confirmation in the GUI, because
  addresses wrap around and read-back verification cannot detect that
- Progress text stays within bounds and clears for operations without byte
  progress

### Validated
- Winbond W25Q80DV (JEDEC `EF 40 14`) identified by both flashrom and
  YAFFlasher; erase/program/read-back SHA-256 verified and cross-checked
  with flashrom

### Not yet implemented
- General-purpose I2C CLI (`i2c xfer`, register helpers, `i2c detect`)
- CH34x transport abstraction (`Transport` + `ChipDriver`, PID detection)

### Planned for v0.2.0
- Onboarding and hardware validation of new CH34x family chips (CH347
  SPI/I2C, CH340/CH341 UART), UART terminal with logging
- Library API and GUI support for general-purpose I2C
