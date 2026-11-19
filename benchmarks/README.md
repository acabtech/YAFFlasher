# End-to-end benchmark — 1 MiB SPI NOR flash

## Test image

`test-rom-1m.bin` is a tracked 1,048,576-byte (1 MiB) deterministic ROM used
for write / read / verify comparisons between flashrom and YAFFlasher.

| Property | Value |
|---|---|
| Size | 1,048,576 bytes (`0x100000`) |
| SHA-256 | `1c8178374182295af41a20b5de5e531e3a6a4c2c431b2d7338a676cc8943008a` |
| Header | `YAFFlasher-TESTROM-1MiB-v1\n`, NUL-padded to 32 bytes |
| Payload | xorshift32 PRNG, seed `0xA5A5A5A5`, little-endian words |

Regenerate it with:

```bash
python3 examples/make_test_rom.py --size 0x100000 --output benchmarks/test-rom-1m.bin
sha256sum benchmarks/test-rom-1m.bin
```

Multi-tool and multi-run comparisons are only meaningful if this checksum
matches.

## Method

Adapter: CH341B (`1a86:5512`), flash: Winbond W25Q80DV, JEDEC `EF 40 14`,
1 MiB. All runs as root, with `spi-ch341` unbound from interface `1.0` so
both tools drive the bus through libusb.

| Phase | flashrom command | YAFFlasher command |
|---|---|---|
| Erase | included in `-w` | `spi erase --chip` |
| Write + verify | `flashrom -p ch341a_spi -c W25Q80BV/W25Q80DV -w <rom>` | `spi write --offset 0 --input <rom>` (verifies internally) |
| Read | `flashrom ... -r <file>` | `spi read --offset 0 --length 0x100000 --output <file>` |

Throughput is `1,048,576 bytes / elapsed seconds`, reported in decimal kB/s.

## Results (2026-11-19, final)

Both tools read back the exact same image after programming. All three
SHA-256 values matched `1c817837…3008a`.

| Phase | flashrom | YAFFlasher | Notes |
|---|---|---|---|
| Chip erase | included in `-w` | 1.31 s | — |
| Write + verify | 25.43 s → **41.2 kB/s** | 62.62 s → **16.7 kB/s** | flashrom ~2.5× faster |
| Read | 8.92 s → **117.6 kB/s** | 9.13 s → **114.8 kB/s** | essentially equal |
| SHA-256 match | ✅ | ✅ | identical read-back images |

The erase throughput for YAFFlasher is not meaningful (800 kB/s) — it is a
single `CHIP_ERASE` command plus a busy-wait, not a data transfer.

### Root cause and fix

The original 900 s YAFFlasher timeout was caused by a fixed 100 ms penalty
applied to every USB call by `CH341USB.bulk_transfer()`: its `finally` block
always drained the libusb event loop for 100 ms, even when no transfer had
been cancelled. With 4096 page programs × 3 USB calls each, this dominated
the write. Limiting the drain to actual cancellations reduced latency:

| Operation | Before | After |
|---|---|---|
| Status register read (2 B) | 100.48 ms | 0.16 ms |
| Page program (256 B) | 303.57 ms | 2.74 ms |
| 4 KiB read | 135.89 ms | 35.36 ms |

The remaining write gap is from `NorFlash.wait_ready()`, which polls the
status register every 10 ms between page programs. flashrom uses a tighter
delay, so it programs ~2.5× faster. Read speed is now on par.

## Reproducing

```bash
# 1. Detach the kernel driver so libusb owns interface 0
echo -n "1-4:1.0" | sudo tee /sys/bus/usb/drivers/spi-ch341/unbind

# 2. Confirm the ROM checksum
sha256sum benchmarks/test-rom-1m.bin

# 3. Time each phase (example: flashrom read)
/usr/bin/time -f '%e' sudo flashrom -p ch341a_spi -c 'W25Q80BV/W25Q80DV' -r /tmp/flashrom.bin

# 4. Compare read-backs
sha256sum /tmp/flashrom.bin /tmp/yafflasher.bin
```
