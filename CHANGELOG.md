# Changelog

All notable changes to this project are documented here.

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
