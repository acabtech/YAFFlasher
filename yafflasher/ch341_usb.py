"""Dependency-free libusb-1.0 access to a CH341 in I2C/EPP mode.

The CH341 presents VID:PID 1a86:5512 for both its SPI and I2C personalities.
Which one is active is decided by the board's mode pins. This module talks to
the chip at the USB level, so it works even when no kernel I2C driver exists
(this machine's kernel ships spi-ch341 but no i2c-ch341).

Requires libusb-1.0 at runtime and root (or suitable udev rules) to detach the
kernel driver that may currently own the interface.
"""

from __future__ import annotations

import ctypes
import ctypes.util
from typing import Optional, Sequence

VID_CH341 = 0x1A86
PID_CH341_I2C = 0x5512

EP_OUT = 0x02
EP_IN = 0x82
INTERFACE = 0

TIMEOUT_MS = 1000

CMD_I2C_STREAM = 0xAA
CMD_I2C_STM_STA = 0x74
CMD_I2C_STM_STO = 0x75
CMD_I2C_STM_OUT = 0x80
CMD_I2C_STM_IN = 0xC0
CMD_I2C_STM_SET = 0x60
CMD_I2C_STM_END = 0x00
SEG_SIZE = 32

I2C_20KHZ = 0
I2C_100KHZ = 1
I2C_400KHZ = 2
I2C_750KHZ = 3


class CH341Error(RuntimeError):
    pass


class _DeviceDescriptor(ctypes.Structure):
    _fields_ = [
        ("bLength", ctypes.c_uint8),
        ("bDescriptorType", ctypes.c_uint8),
        ("bcdUSB", ctypes.c_uint16),
        ("bDeviceClass", ctypes.c_uint8),
        ("bDeviceSubClass", ctypes.c_uint8),
        ("bDeviceProtocol", ctypes.c_uint8),
        ("bMaxPacketSize0", ctypes.c_uint8),
        ("idVendor", ctypes.c_uint16),
        ("idProduct", ctypes.c_uint16),
        ("bcdDevice", ctypes.c_uint16),
        ("iManufacturer", ctypes.c_uint8),
        ("iProduct", ctypes.c_uint8),
        ("iSerialNumber", ctypes.c_uint8),
        ("bNumConfigurations", ctypes.c_uint8),
    ]


class CH341USB:
    """Minimal libusb wrapper bound to one CH341 I2C device."""

    def __init__(self, speed: int = I2C_100KHZ) -> None:
        name = ctypes.util.find_library("usb-1.0") or "libusb-1.0.so.0"
        self.lib = ctypes.CDLL(name)
        self._bind_prototypes()

        self.ctx = ctypes.c_void_p()
        rc = self.lib.libusb_init(ctypes.byref(self.ctx))
        if rc != 0:
            raise CH341Error(f"libusb_init failed: {self._err(rc)}")

        self.handle = None
        self._list = None
        try:
            self._open()
            # Required when spi-ch341 or another driver currently owns iface 0.
            self.lib.libusb_set_auto_detach_kernel_driver(self.handle, 1)
            rc = self.lib.libusb_claim_interface(self.handle, INTERFACE)
            if rc != 0:
                raise CH341Error(f"claim interface failed: {self._err(rc)}")
            self.set_speed(speed)
        except Exception:
            self.close()
            raise

    def _bind_prototypes(self) -> None:
        lib = self.lib
        lib.libusb_init.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
        lib.libusb_init.restype = ctypes.c_int
        lib.libusb_exit.argtypes = [ctypes.c_void_p]
        lib.libusb_get_device_list.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
        ]
        lib.libusb_get_device_list.restype = ctypes.c_ssize_t
        lib.libusb_free_device_list.argtypes = [
            ctypes.POINTER(ctypes.c_void_p), ctypes.c_int
        ]
        lib.libusb_get_device_descriptor.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(_DeviceDescriptor)
        ]
        lib.libusb_get_device_descriptor.restype = ctypes.c_int
        lib.libusb_open.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
        ]
        lib.libusb_open.restype = ctypes.c_int
        lib.libusb_close.argtypes = [ctypes.c_void_p]
        lib.libusb_set_auto_detach_kernel_driver.argtypes = [
            ctypes.c_void_p, ctypes.c_int
        ]
        lib.libusb_set_auto_detach_kernel_driver.restype = ctypes.c_int
        lib.libusb_claim_interface.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.libusb_claim_interface.restype = ctypes.c_int
        lib.libusb_release_interface.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.libusb_release_interface.restype = ctypes.c_int
        lib.libusb_bulk_transfer.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint8,
            ctypes.POINTER(ctypes.c_uint8),
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_int),
            ctypes.c_uint,
        ]
        lib.libusb_bulk_transfer.restype = ctypes.c_int
        lib.libusb_error_name.argtypes = [ctypes.c_int]
        lib.libusb_error_name.restype = ctypes.c_char_p

    def _err(self, rc: int) -> str:
        try:
            return self.lib.libusb_error_name(rc).decode()
        except Exception:
            return str(rc)

    def _open(self) -> None:
        devices = ctypes.POINTER(ctypes.c_void_p)()
        count = self.lib.libusb_get_device_list(self.ctx, ctypes.byref(devices))
        if count < 0:
            raise CH341Error(f"libusb_get_device_list failed: {self._err(count)}")
        self._list = devices
        try:
            for i in range(count):
                dev = devices[i]
                desc = _DeviceDescriptor()
                if self.lib.libusb_get_device_descriptor(dev, ctypes.byref(desc)) != 0:
                    continue
                if desc.idVendor == VID_CH341 and desc.idProduct == PID_CH341_I2C:
                    handle = ctypes.c_void_p()
                    rc = self.lib.libusb_open(dev, ctypes.byref(handle))
                    if rc != 0:
                        raise CH341Error(
                            f"opening CH341 failed: {self._err(rc)} "
                            "(try running as root)"
                        )
                    self.handle = handle
                    return
            raise CH341Error("no CH341 (1a86:5512) device found")
        except Exception:
            self.lib.libusb_free_device_list(devices, 1)
            self._list = None
            raise

    def set_speed(self, speed: int) -> None:
        if speed not in (I2C_20KHZ, I2C_100KHZ, I2C_400KHZ, I2C_750KHZ):
            raise ValueError("invalid I2C speed")
        self.bulk_out(bytes((CMD_I2C_STREAM, CMD_I2C_STM_SET | speed, CMD_I2C_STM_END)))

    def bulk_out(self, data: Sequence[int]) -> int:
        buf = (ctypes.c_uint8 * len(data)).from_buffer_copy(bytes(data))
        transferred = ctypes.c_int()
        rc = self.lib.libusb_bulk_transfer(
            self.handle, EP_OUT, buf, len(data), ctypes.byref(transferred), TIMEOUT_MS
        )
        if rc != 0:
            raise CH341Error(f"bulk OUT failed: {self._err(rc)}")
        return transferred.value

    def bulk_in(self, length: int) -> bytes:
        if length <= 0:
            return b""
        buf = (ctypes.c_uint8 * length)()
        transferred = ctypes.c_int()
        rc = self.lib.libusb_bulk_transfer(
            self.handle, EP_IN, buf, length, ctypes.byref(transferred), TIMEOUT_MS
        )
        if rc != 0:
            raise CH341Error(f"bulk IN failed: {self._err(rc)}")
        return bytes(buf[: transferred.value])

    def close(self) -> None:
        if self.handle is not None:
            self.lib.libusb_release_interface(self.handle, INTERFACE)
            self.lib.libusb_close(self.handle)
            self.handle = None
        if self._list is not None:
            self.lib.libusb_free_device_list(self._list, 1)
            self._list = None
        if self.ctx is not None:
            self.lib.libusb_exit(self.ctx)
            self.ctx = None

    def __enter__(self) -> "CH341USB":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
