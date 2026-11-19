#!/usr/bin/env bash
# Erase, program, read back and verify a firmware image.
set -euo pipefail
FIRMWARE=${1:?usage: $0 firmware.bin}
OFFSET=${2:-0}
BACKUP=${3:-before-$(date +%Y%m%d-%H%M%S).bin}

echo "== backing up existing contents =="
sudo python3 -m yafflasher spi read --offset "$OFFSET" --length "$(stat -c %s "$FIRMWARE")" --output "$BACKUP"
sha256sum "$BACKUP"

echo "== erasing =="
sudo python3 -m yafflasher spi erase --sector --offset "$OFFSET"

echo "== programming =="
sudo python3 -m yafflasher spi write --offset "$OFFSET" --input "$FIRMWARE"

echo "== read-back checksum =="
sudo python3 -m yafflasher spi read --offset "$OFFSET" --length "$(stat -c %s "$FIRMWARE")" --output /tmp/yafflasher-readback.bin
sha256sum "$FIRMWARE" /tmp/yafflasher-readback.bin
