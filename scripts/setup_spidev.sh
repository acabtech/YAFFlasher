#!/usr/bin/env bash
# Bind or unbind the Linux spidev driver to the CH341 SPI master.
set -euo pipefail

DEV=${SPI_DEV:-spi0.0}
ACTION=${1:-bind}

case "$ACTION" in
  bind)
    modprobe spidev
    echo spidev > "/sys/bus/spi/devices/$DEV/driver_override"
    echo "$DEV" > /sys/bus/spi/drivers/spidev/bind
    echo "bound spidev to $DEV -> /dev/spidev0.0"
    ;;
  unbind)
    echo "$DEV" > /sys/bus/spi/drivers/spidev/unbind || true
    echo "" > "/sys/bus/spi/devices/$DEV/driver_override"
    echo "unbound spidev from $DEV"
    ;;
  *)
    echo "usage: $0 [bind|unbind]" >&2
    exit 2
    ;;
esac
