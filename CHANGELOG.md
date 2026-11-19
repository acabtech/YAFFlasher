# Changelog

All notable changes to this project are documented here.

## [0.2.0] - 2026-11-19

### Added
- Direct CH341 SPI backend (`ch341_spi.py`) using the `0xA8` SPI stream
  command, with bit reversal and 31-byte packet chunking
- Queued asynchronous USB transfers (`CH341USB.bulk_transfer`) so large
  reads no longer time out
- `--backend usb|spidev` CLI option; direct USB is now the default
- Offline tests for the SPI backend framing

### Fixed
- I2C address probes now read the CH341 status byte and detect NACK correctly

### Validated
- Winbond W25Q80DV (JEDEC `EF 40 14`) identified by both flashrom and
  YAFFlasher; erase/program/read-back SHA-256 verified and cross-checked
  with flashrom

## [0.1.0] - 2026-11-19

### Added

- Initial repository scaffolding, MIT license and CI workflow
- `spi` backend via Linux `spidev` with kernel-correct ioctl encoding
- SPI NOR support: JEDEC ID, status, read, page program, sector/chip erase
- `ch341_usb` libusb-1.0 backend for CH341 I2C mode
- I2C stream encoder and 24-series EEPROM read/write support
- CLI with `spi` and `i2c` subcommands
- Offline unit tests for stream encoding, probe handling and flash commands
- Hardware and protocol documentation
