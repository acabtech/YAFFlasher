#!/usr/bin/env bash
# Dump the sysfs state of the CH341 programmer.
set -euo pipefail

echo "=== USB device ==="
lsusb | grep -i -E '1a86|QinHeng' || true
DEV=$(grep -rl '1a86' /sys/bus/usb/devices/*/uevent 2>/dev/null | head -1 | cut -d/ -f5)
echo "sysfs device: $DEV"
if [[ -n "$DEV" ]]; then
  for f in idVendor idProduct product manufacturer bcdDevice; do
    printf '%-14s %s\n' "$f:" "$(cat "/sys/bus/usb/devices/$DEV/$f" 2>/dev/null || echo '?')"
  done
  echo "driver: $(readlink -f "/sys/bus/usb/devices/$DEV:1.0/driver" 2>/dev/null || echo none)"
fi

echo
echo "=== SPI ==="
lsmod | grep -E '^spi_ch341|^spidev' || true
ls -l /dev/spidev* 2>/dev/null || echo "no spidev nodes"
for d in /sys/bus/spi/devices/*; do
  echo "$(basename "$d"): modalias=$(cat "$d/modalias" 2>/dev/null) driver=$(readlink -f "$d/driver" 2>/dev/null || echo none)"
done

echo
echo "=== I2C ==="
lsmod | grep -E '^i2c_ch341|^i2c_dev' || true
i2cdetect -l 2>/dev/null || true
