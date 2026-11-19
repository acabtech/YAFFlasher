#!/usr/bin/env bash
# Back up a whole SPI NOR flash to a timestamped file.
set -euo pipefail
OUT=${1:-flash-$(date +%Y%m%d-%H%M%S).bin}
sudo python3 -m yafflasher spi read --offset 0 --length 0x1000000 --output "$OUT"
sha256sum "$OUT" | tee "$OUT.sha256"
