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
import time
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


class _Transfer(ctypes.Structure):
    """Prefix of libusb_transfer (enough to read status/actual_length)."""

    _fields_ = [
        ("dev_handle", ctypes.c_void_p),
        ("flags", ctypes.c_uint8),
        ("endpoint", ctypes.c_uint8),
        ("type_", ctypes.c_uint8),
        ("_pad0", ctypes.c_uint8),
        ("timeout", ctypes.c_uint32),
        ("status", ctypes.c_int),
        ("length", ctypes.c_int),
        ("actual_length", ctypes.c_int),
        ("_pad1", ctypes.c_uint32),
        ("callback", ctypes.c_void_p),
        ("user_data", ctypes.c_void_p),
        ("buffer", ctypes.c_void_p),
        ("num_iso_packets", ctypes.c_int),
    ]


class _Timeval(ctypes.Structure):
    _fields_ = [("tv_sec", ctypes.c_long), ("tv_usec", ctypes.c_long)]


_CALLBACK = ctypes.CFUNCTYPE(None, ctypes.c_void_p)

# Number of reusable queued IN transfers (mirrors flashrom's USB_IN_TRANSFERS).
IN_TRANSFERS = 32
# libusb transfer statuses we care about.
_XFER_COMPLETED = 0
_XFER_CANCELLED = 3
# One packet payload; the CH341 returns 31 bytes per 32-byte USB packet.
PACKET_PAYLOAD = 31


def _transfer_callback(ptr: ctypes.c_void_p) -> None:
    """Store the result in a plain ctypes int.

    Encoding: 0=idle, -1=active, -2=error, completed = actual_length + 1
    (so a zero-length completion, 1, is distinct from the idle sentinel).
    """
    transfer = ctypes.cast(ptr, ctypes.POINTER(_Transfer)).contents
    if not transfer.user_data:
        return
    state = ctypes.cast(transfer.user_data, ctypes.POINTER(ctypes.c_int)).contents
    if transfer.status == _XFER_CANCELLED:
        state.value = 0
    elif transfer.status != _XFER_COMPLETED:
        state.value = -2  # error
    else:
        state.value = transfer.actual_length + 1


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
            self._init_transfers()
        except Exception:
            self.close()
            raise

    def _init_transfers(self) -> None:
        """Allocate a fixed pool of async transfers, as flashrom does.

        A 4 KiB read needs ~133 queued IN transfers. Allocating and freeing
        those on every call dominated CPU time; a 32-slot ring buffer that
        writes straight into one reusable byte buffer removes that overhead.
        """
        lib = self.lib
        self._callback = _CALLBACK(_transfer_callback)
        self._out_state = ctypes.c_int(0)
        self._out_transfer = lib.libusb_alloc_transfer(0)
        if not self._out_transfer:
            raise CH341Error("libusb_alloc_transfer failed (OUT)")
        self._in_states = [ctypes.c_int(0) for _ in range(IN_TRANSFERS)]
        # Requested length per IN slot, used to detect short completions.
        self._in_expected = [0] * IN_TRANSFERS
        self._in_transfers = []
        for i in range(IN_TRANSFERS):
            transfer = lib.libusb_alloc_transfer(0)
            if not transfer:
                raise CH341Error(f"libusb_alloc_transfer failed (IN {i})")
            self._in_transfers.append(transfer)
        self._in_buf = (ctypes.c_uint8 * 8192)()
        self._fill_transfer(self._out_transfer, EP_OUT, None, 0,
                            self._out_state, self._callback)
        for i in range(IN_TRANSFERS):
            self._fill_transfer(self._in_transfers[i], EP_IN, None, 0,
                                self._in_states[i], self._callback)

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
        lib.libusb_alloc_transfer.argtypes = [ctypes.c_int]
        lib.libusb_alloc_transfer.restype = ctypes.c_void_p
        lib.libusb_submit_transfer.argtypes = [ctypes.c_void_p]
        lib.libusb_submit_transfer.restype = ctypes.c_int
        lib.libusb_handle_events_timeout.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(_Timeval)
        ]
        lib.libusb_handle_events_timeout.restype = ctypes.c_int
        lib.libusb_cancel_transfer.argtypes = [ctypes.c_void_p]
        lib.libusb_cancel_transfer.restype = ctypes.c_int
        lib.libusb_free_transfer.argtypes = [ctypes.c_void_p]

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

    def _fill_transfer(self, transfer: int, endpoint: int, buf: object,
                       length: int, state: "ctypes.c_int",
                       callback: object) -> None:
        """Set up a transfer manually (libusb_fill_bulk_transfer is inline)."""
        t = ctypes.cast(transfer, ctypes.POINTER(_Transfer)).contents
        t.dev_handle = self.handle
        t.flags = 0
        t.endpoint = endpoint
        t.type_ = 2  # LIBUSB_TRANSFER_TYPE_BULK
        t.timeout = TIMEOUT_MS
        t.status = 0
        t.length = length
        t.actual_length = 0
        t.callback = ctypes.cast(callback, ctypes.c_void_p).value
        t.user_data = ctypes.addressof(state)
        t.buffer = ctypes.cast(buf, ctypes.c_void_p).value
        t.num_iso_packets = 0

    def bulk_transfer(self, out_data: Sequence[int], read_len: int) -> bytes:
        """Send ``out_data`` and read ``read_len`` bytes using pooled transfers.

        Mirrors flashrom's ch341a_spi driver: one reusable OUT transfer, plus a
        ring of 32 IN transfers that write directly into one reusable buffer.
        IN transfers are resubmitted as soon as they complete, so a 4 KiB read
        needs no per-call allocation and only a handful of event-loop cycles.
        """
        lib = self.lib
        out_data = bytes(out_data)
        if read_len <= 0:
            return b""

        if read_len > len(self._in_buf):
            self._in_buf = (ctypes.c_uint8 * read_len)()
        buf = self._in_buf
        states = self._in_states
        in_transfers = self._in_transfers
        in_expected = self._in_expected
        for state in states:
            state.value = 0
        for i in range(IN_TRANSFERS):
            in_expected[i] = 0

        # --- submit the OUT transfer ---
        out_buf = (ctypes.c_uint8 * len(out_data)).from_buffer_copy(out_data)
        t = ctypes.cast(self._out_transfer, ctypes.POINTER(_Transfer)).contents
        t.buffer = ctypes.cast(out_buf, ctypes.c_void_p).value
        t.length = len(out_data)
        t.actual_length = 0
        t.status = 0
        t.user_data = ctypes.addressof(self._out_state)
        self._out_state.value = -1  # active
        rc = lib.libusb_submit_transfer(self._out_transfer)
        if rc != 0:
            self._out_state.value = -2
            raise CH341Error(f"submit OUT transfer failed: {self._err(rc)}")

        tv = _Timeval(1, 0)
        in_done = 0
        in_active = 0
        in_scheduled = 0
        free_idx = 0
        in_idx = 0
        try:
            while in_done < read_len or self._out_state.value == -1:
                # Keep the ring full of work.
                while (in_scheduled < read_len
                       and states[free_idx].value == 0):
                    todo = min(PACKET_PAYLOAD, read_len - in_scheduled)
                    transfer = in_transfers[free_idx]
                    t = ctypes.cast(transfer, ctypes.POINTER(_Transfer)).contents
                    t.buffer = ctypes.cast(
                        ctypes.byref(buf, in_scheduled), ctypes.c_void_p
                    ).value
                    t.length = todo
                    t.actual_length = 0
                    t.status = 0
                    t.user_data = ctypes.addressof(states[free_idx])
                    in_expected[free_idx] = todo
                    rc = lib.libusb_submit_transfer(transfer)
                    if rc != 0:
                        states[free_idx].value = -2
                        raise CH341Error(
                            f"submit IN transfer failed: {self._err(rc)}"
                        )
                    in_scheduled += todo
                    in_active += todo
                    states[free_idx].value = -1  # active
                    free_idx = (free_idx + 1) % IN_TRANSFERS

                rc = lib.libusb_handle_events_timeout(
                    self.ctx, ctypes.byref(tv)
                )
                if rc < 0:
                    raise CH341Error(f"handle_events failed: {self._err(rc)}")

                # Reap completed IN transfers and free their slots.
                while states[in_idx].value not in (0, -1):
                    count = states[in_idx].value
                    if count == -2:
                        raise CH341Error("IN transfer failed")
                    count -= 1  # completion encoding: actual_length + 1
                    if count < in_expected[in_idx]:
                        # A zero- or short-length completion can never
                        # satisfy the exit condition (the missing bytes
                        # will not arrive), so fail instead of spinning
                        # forever in the event loop.
                        raise CH341Error(
                            f"short IN transfer: "
                            f"{count}/{in_expected[in_idx]}"
                        )
                    in_done += count
                    in_active -= count
                    states[in_idx].value = 0
                    in_idx = (in_idx + 1) % IN_TRANSFERS

            if self._out_state.value < 0:
                raise CH341Error("OUT transfer failed")
            if in_done < read_len:
                raise CH341Error(f"short queued read: {in_done}/{read_len}")
            return bytes(buf[:read_len])
        finally:
            # Cancel every transfer still marked active, then reap the
            # event loop until they settle — regardless of the cancel
            # return code. libusb_cancel_transfer can fail with
            # LIBUSB_ERROR_NOT_FOUND for a transfer that already
            # completed but whose callback has not been dispatched yet;
            # that completion must still be reaped here, or it fires
            # after the next call resets its state slot (corrupting that
            # call's bookkeeping) or writes into a buffer this call no
            # longer owns (_in_buf is reallocated for larger reads).
            pending = []
            if self._out_state.value == -1:
                lib.libusb_cancel_transfer(self._out_transfer)
                pending.append(self._out_state)
            for transfer, state in zip(in_transfers, states):
                if state.value == -1:
                    lib.libusb_cancel_transfer(transfer)
                    pending.append(state)
            if pending:
                deadline = time.monotonic() + 1.0
                while (any(s.value == -1 for s in pending)
                       and time.monotonic() < deadline):
                    tv = _Timeval(0, 10000)
                    lib.libusb_handle_events_timeout(
                        self.ctx, ctypes.byref(tv)
                    )

    def close(self) -> None:
        for transfer in getattr(self, "_in_transfers", ()):
            self.lib.libusb_free_transfer(transfer)
        self._in_transfers = []
        out_transfer = getattr(self, "_out_transfer", None)
        if out_transfer:
            self.lib.libusb_free_transfer(out_transfer)
            self._out_transfer = None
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
