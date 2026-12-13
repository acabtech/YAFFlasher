# Contributing

Contributions are welcome — this is a small project and there is plenty to do.

## Development setup

```bash
git clone https://github.com/acabtech/YAFFlasher.git
cd YAFFlasher
python3 -m pip install -e .
python3 -m unittest discover -s tests -v
```

No hardware is needed to run the test suite; the encoder and command-framing
tests use fake transports.

## On-hardware release test

Before tagging a release, run the destructive end-to-end test on a seated
1 MiB SPI NOR test chip and a CH341 programmer:

```bash
sudo -E make e2e
```

It probes the chip (must report 1 MiB), erases the whole chip, checks that
it reads back blank, then flashes the release image with verify enabled. The
test image is not committed; put it at
`tests/assets/yafflasher-spi-20261213-125916.bin` (gitignored) or point
`YAFFLASER_E2E_IMAGE` at another 1 MiB dump. To pace the hardware work,
set `YAFFLASER_E2E_RATE_KIB=60` (about 60 KiB/s) or
`YAFFLASER_E2E_THROTTLE=2` / `4` for half / quarter speed. Without the
image, the hardware, or `YAFFLASER_E2E=1`, the test skips instead of
failing.

## Areas that need work

- Validate the I2C EEPROM backend against a real 24-series chip
- Validate SPI NOR read/write/erase against a seated Winbond chip
- Add a direct libusb SPI backend as an alternative to `spidev`
- Support 4-byte addressing for NOR flash larger than 16 MiB
- Add SFDP parsing and automatic page-size / topology detection
- Add an udev rule so non-root users can access the programmer

## Guidelines

- Keep the core dependency-free (standard library + system `libusb-1.0` only)
- Add offline unit tests for protocol/encoding changes
- Update `docs/PROTOCOL.md` when adding new commands
- Never make a write/erase the default action; always require an explicit flag

## Safety

Hardware tests erase and program real chips. Always read and save a backup
before writing, and confirm the chip type and offset.
