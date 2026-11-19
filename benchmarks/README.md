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

## Results (2026-11-19)

| Phase | flashrom | YAFFlasher | Notes |
|---|---|---|---|
| Write + verify | 30.62 s → **34.2 kB/s** | > 900 s → **< 1.2 kB/s** | YAFFlasher run hit the 900 s timeout |
| Read | 8.97 s → **116.9 kB/s** | 34.85 s → **30.1 kB/s** | flashrom ~3.9× faster |
| SHA-256 match | ✅ | ❌ | YAFFlasher write never completed |

### Root cause and fix

A fixed 100 ms penalty was applied to every USB call by
`CH341USB.bulk_transfer()`: its `finally` block always drained the libusb
event loop for 100 ms, even when no transfer had been cancelled. With 4096
page programs × 3 USB calls each, this dominated the write.

After limiting the drain to actual cancellations, per-operation latency on
the same hardware was:

| Operation | Before | After |
|---|---|---|
| Status register read (2 B) | 100.48 ms | 0.16 ms |
| Page program (256 B) | 303.57 ms | 2.74 ms |
| 4 KiB read | 135.89 ms | 35.36 ms |

The full re-run after the fix was invalidated when the flash chip stopped
responding to JEDEC reads with both flashrom and YAFFlasher. The adapter
itself remained healthy. The chip needs a physical power cycle before the
post-fix write/read numbers can be recorded here.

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
