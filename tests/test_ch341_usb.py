"""Offline tests for the libusb bulk-transfer ring (fake libusb, no device).

The fake library drives real ctypes transfer structs, so the callback,
state-slot bookkeeping and the cleanup path in bulk_transfer() run
unmodified. The scenario targets issue: a cancel that reports
LIBUSB_ERROR_NOT_FOUND (transfer already completed, callback pending)
must still be followed by an event-loop drain, or the late completion
fires into the *next* call's state slot and buffer.
"""

from __future__ import annotations

import ctypes
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from yafflasher.ch341_usb import (  # noqa: E402
    CH341Error,
    CH341USB,
    IN_TRANSFERS,
    PACKET_PAYLOAD,
    _CALLBACK,
    _Transfer,
    _XFER_COMPLETED,
)

# libusb return codes the fake uses.
_LIBUSB_ERROR_NOT_FOUND = -5


def _fire_callback(transfer: int, status: int, actual_length: int) -> None:
    """Invoke a transfer's stored callback the way libusb would."""
    t = ctypes.cast(transfer, ctypes.POINTER(_Transfer)).contents
    t.status = status
    t.actual_length = actual_length
    _CALLBACK(t.callback)(transfer)


class FakeLib:
    """Just enough libusb surface for CH341USB.bulk_transfer()."""

    def __init__(self) -> None:
        self._allocs: list[_Transfer] = []  # keep structs alive
        self.script: list = []  # events dispatched, one per handle_events
        self.cancels: list[int] = []
        self.cancel_rc = _LIBUSB_ERROR_NOT_FOUND
        self.handle_events_calls = 0

    def libusb_alloc_transfer(self, iso_packets: int) -> int:
        t = _Transfer()
        self._allocs.append(t)
        return ctypes.addressof(t)

    @staticmethod
    def libusb_submit_transfer(transfer: int) -> int:
        return 0

    def libusb_cancel_transfer(self, transfer: int) -> int:
        self.cancels.append(transfer)
        return self.cancel_rc

    def libusb_handle_events_timeout(self, ctx, tv) -> int:
        self.handle_events_calls += 1
        if self.script:
            self.script.pop(0)()
        return 0

    @staticmethod
    def libusb_error_name(rc: int) -> bytes:
        return b"FAKE-ERROR"


def make_usb() -> tuple[CH341USB, FakeLib]:
    """Build a CH341USB with a fake lib, skipping device discovery."""
    lib = FakeLib()
    usb = CH341USB.__new__(CH341USB)
    usb.lib = lib
    usb.ctx = ctypes.c_void_p()
    usb.handle = ctypes.c_void_p(1)
    usb._init_transfers()
    return usb, lib


def _in_event(usb: CH341USB, slot: int, actual_length: int):
    """Dispatch a completion for IN slot, filling its buffer first."""
    def event() -> None:
        transfer = usb._in_transfers[slot]
        t = ctypes.cast(transfer, ctypes.POINTER(_Transfer)).contents
        todo = usb._in_expected[slot]
        ctypes.memmove(t.buffer, b"\xab" * todo, todo)
        _fire_callback(transfer, _XFER_COMPLETED, actual_length)
    return event


class BulkTransferTests(unittest.TestCase):
    def setUp(self):
        self.usb, self.lib = make_usb()
        self.out_transfer = self.usb._out_transfer
        self.in_transfers = self.usb._in_transfers

    def test_late_completion_is_reaped_when_cancel_fails(self):
        # 100 bytes -> 4 queued IN transfers (31+31+31+7). Slot 1 answers
        # short, which fails the call while slots 2 and 3 are still in
        # flight; the fake cancel returns NOT_FOUND as if those
        # transfers had just completed but not been dispatched.
        out1 = b"\x01" * 8
        self.lib.script = [
            lambda: _fire_callback(self.out_transfer, _XFER_COMPLETED, 8),
            _in_event(self.usb, 0, PACKET_PAYLOAD),
            _in_event(self.usb, 1, 1),  # short: 1 < 31 expected
            # Completions for slots 2 and 3 already "arrived" on the bus
            # but their callbacks have not been dispatched yet - they
            # must be reaped by the cleanup drain, not the next call.
            _in_event(self.usb, 2, PACKET_PAYLOAD),
            _in_event(self.usb, 3, 7),
        ]
        with self.assertRaises(CH341Error):
            self.usb.bulk_transfer(out1, 100)

        # Cleanup cancelled the two still-active IN transfers ...
        self.assertEqual(len(self.lib.cancels), 2)
        self.assertIn(self.in_transfers[2], self.lib.cancels)
        self.assertIn(self.in_transfers[3], self.lib.cancels)
        # ... and still drained their pending completions.
        self.assertEqual(self.lib.script, [])
        self.assertEqual(self.usb._in_states[2].value, PACKET_PAYLOAD + 1)
        self.assertEqual(self.usb._in_states[3].value, 7 + 1)

    def test_stale_completions_do_not_corrupt_the_next_call(self):
        self.test_late_completion_is_reaped_when_cancel_fails()
        events_before = self.lib.handle_events_calls

        out2 = b"\x02" * 8
        self.lib.cancels = []
        self.lib.script = [
            lambda: _fire_callback(self.out_transfer, _XFER_COMPLETED, 8),
            _in_event(self.usb, 0, PACKET_PAYLOAD),
            _in_event(self.usb, 1, PACKET_PAYLOAD),
            _in_event(self.usb, 2, PACKET_PAYLOAD),
            _in_event(self.usb, 3, 7),
        ]
        data = self.usb.bulk_transfer(out2, 100)
        self.assertEqual(data, b"\xab" * 100)
        # A settled ring needs no cancels and no extra event-loop cycles.
        self.assertEqual(self.lib.cancels, [])
        self.assertGreater(self.lib.handle_events_calls, events_before)


if __name__ == "__main__":
    unittest.main()
