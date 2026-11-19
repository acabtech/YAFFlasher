# Hardware notes — CH341B programmer on Omarchy

Raw findings from bringing up the USB Flash/EEPROM programmer on the test
machine. Keep this around when a kernel update changes driver behaviour.

## Environment

```
Linux E14G4-Omarchy 7.2.15-1-omarchy #1 SMP PREEMPT_DYNAMIC x86_64
Omarchy (Arch-like), Python 3.14
```

## USB enumeration

`lsusb` shows:

```
Bus 001 Device 109: ID 1a86:5512 QinHeng Electronics CH341 in EPP/MEM/I2C mode, EPP/I2C adapter
```

sysfs:

```
/sys/bus/usb/devices/1-4
  idVendor   = 1a86
  idProduct  = 5512
  product    = USB UART-LPT
  bcdDevice  = 3.04
  driver     = /sys/bus/usb/drivers/spi-ch341   (interface 1.0)
```

The same VID:PID is used for the CH341's SPI and I2C personalities. The mode
is selected by the board hardware, so only one personality is reachable at a
time.

## Kernel modules available

```
/lib/modules/7.2.15-1-omarchy/kernel/drivers/spi/spi-ch341.ko.zst
/lib/modules/7.2.15-1-omarchy/kernel/drivers/usb/serial/ch341.ko.zst
/lib/modules/7.2.15-1-omarchy/kernel/drivers/spi/spidev.ko.zst
/lib/modules/7.2.15-1-omarchy/kernel/drivers/i2c/i2c-dev.ko.zst
```

There is **no** `i2c-ch341` module in this kernel, which is why YAFFlasher
implements the I2C side directly over libusb.

## SPI bus

```
/sys/class/spi_master/spi0
/sys/bus/spi/devices/spi0.0
  modalias = spi:spi-ch341a
  driver   = (none until spidev is bound)
```

Binding spidev:

```bash
pkexec modprobe spidev
echo spidev > /sys/bus/spi/devices/spi0.0/driver_override
echo spi0.0 > /sys/bus/spi/drivers/spidev/bind
# -> /dev/spidev0.0 (crw------- root root)
```

Unbinding:

```bash
echo spi0.0 > /sys/bus/spi/drivers/spidev/unbind
echo "" > /sys/bus/spi/devices/spi0.0/driver_override
```

## spidev ioctl details

This kernel's `include/uapi/linux/spi/spidev.h` defines:

```c
#define SPI_IOC_MESSAGE(N) _IOW(SPI_IOC_MAGIC, 0, char[SPI_MSGSIZE(N)])
```

Note `_IOW`, not the `_IOWR` found in older examples. Also,
`struct spi_ioc_transfer` here includes `word_delay_usecs`, making it
**32 bytes**:

```c
u64 tx_buf; u64 rx_buf; u32 len; u32 speed_hz; u16 delay_usecs;
u8 bits_per_word; u8 cs_change; u8 tx_nbits; u8 rx_nbits;
u8 word_delay_usecs; u8 pad;
```

`yafflasher/spi.py` encodes this explicitly. Using the wrong ioctl gave
`ENOTTY` ("Inappropriate ioctl for device") before being corrected.

## SPI probe result

**Important:** these observations were made with no flash chip installed in
the programmer's socket. MISO therefore floats high and every read returns
`0xFF`. Re-run the checks below after seating the Winbond chip and setting
the board's SPI/I2C jumper to SPI.

Mode 0, 8 bits, 1 MHz are accepted by the driver. A full-duplex JEDEC ID
transfer (`9F 00 00 00`) is submitted but never completes:

```
spidev spi0.0: SPI transfer failed: -110
spi_master spi0: failed to transfer one message from queue
spi_master spi0: noqueue transfer failed
```

Lower clocks (100/200/500 kHz) were also attempted; the process hung in the
driver and had to be terminated. This points at the in-kernel `spi-ch341`
implementation rather than userspace framing. Possible next steps:

1. Try `flashrom --programmer ch341a_spi`, which drives the chip over libusb
   directly and is widely used with these adapters.
2. Implement the CH341 SPI stream (`0xA8` command) in `ch341_usb.py` as an
   alternative backend.
3. Check whether the board actually has a 25-series chip seated and whether
   its mode jumpers are set for SPI.

## Privileges

The user is in `wheel`, `uucp` and `i2c` groups, but sudo needs a password.
`pkexec` grants root non-interactively here, so `./scripts/run.sh` and the
Makefile use it. The USB node is `crw-rw-r-- root root`, so libusb access
also needs root (or a udev rule).
