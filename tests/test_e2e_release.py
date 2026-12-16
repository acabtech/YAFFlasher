"""Skippable on-hardware release test: flash a 1 MiB image and verify it.

This is destructive (it erases the chip), so it only runs when explicitly
enabled and the local test image is present. It exercises the same
operation layer as the CLI and the GUI:

1. probe the chip and require a 1 MiB SPI NOR test chip
2. erase the whole chip and check that it reads back blank (0xFF)
3. program the image and verify the read-back (SHA-256 report)

The image is intentionally not committed; place it at
``tests/assets/yafflasher-spi-20261213-125916.bin`` (see CONTRIBUTING.md).
Run it with ``sudo -E make e2e`` (or ``make e2e`` with USB udev rules).
"""

from __future__ import annotations

import hashlib
import os
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from yafflasher.ch341_usb import CH341Error  # noqa: E402
from yafflasher.operations import (  # noqa: E402
    SpiService,
    VerifyError,
)

DEFAULT_IMAGE = ROOT / "tests" / "assets" / "yafflasher-spi-20261213-125916.bin"
EXPECTED_CAPACITY = 1 << 20  # 1 MiB test chip
SECTOR_SIZE = 4096


def _enabled() -> bool:
    return os.environ.get("YAFFLASHER_E2E") == "1"


def _image_path() -> Path:
    return Path(os.environ.get("YAFFLASHER_E2E_IMAGE", DEFAULT_IMAGE))


# Full-speed CH341 SPI throughput measured on the test setup (~118 KiB/s).
_FULL_SPEED_BYTES_PER_S = 118 * 1024


def _target_bytes_per_s() -> float:
    """Effective hardware rate, or 0 for full speed.

    ``YAFFLASHER_E2E_RATE_KIB`` sets it directly (60 = ~60 KiB/s).
    ``YAFFLASHER_E2E_THROTTLE`` is the older factor form: 2 = half,
    4 = quarter of the measured full speed.
    """
    rate = os.environ.get("YAFFLASHER_E2E_RATE_KIB")
    if rate is not None:
        return max(0.0, float(rate)) * 1024
    factor = max(1.0, float(os.environ.get("YAFFLASHER_E2E_THROTTLE", "1")))
    return 0.0 if factor <= 1 else _FULL_SPEED_BYTES_PER_S / factor


class _Pacer:
    """Progress callback that rate-limits each phase to a byte rate.

    The CH341 SPI clock does not change with its speed code, so pacing is
    done between 4 KiB read/verify chunks and 256-byte write pages.  Each
    phase (read, write, verify) is timed separately and sleeps just enough
    to keep its average at or below the target.
    """

    def __init__(self, bytes_per_s: float) -> None:
        self.bytes_per_s = bytes_per_s
        self.label: str | None = None
        self.started = 0.0
        self.done_at_start = 0
        self.last_done = 0

    def __call__(self, label: str, done: int, total: int) -> None:
        if self.bytes_per_s <= 0:
            return
        now = time.monotonic()
        if label != self.label or done < self.last_done:
            # A new phase, or the same label restarted for another chip
            # operation: time it from here instead of inheriting the
            # previous phase's elapsed time.
            self.label = label
            self.started = now
            self.done_at_start = 0
        self.last_done = done
        expected = (done - self.done_at_start) / self.bytes_per_s
        elapsed = now - self.started
        if expected > elapsed:
            time.sleep(expected - elapsed)


_throttled_progress = _Pacer(_target_bytes_per_s())


def _describe_mismatch(expected: bytes, actual: bytes,
                       error: Exception) -> str:
    """Summarize where a failed verify differs from the programmed image."""
    limit = min(len(expected), len(actual))
    bad = [i for i in range(limit) if expected[i] != actual[i]]
    if len(expected) != len(actual):
        bad.extend(range(limit, max(len(expected), len(actual))))
    sectors = sorted({i // SECTOR_SIZE for i in bad})
    lines = [
        str(error),
        f"  image {len(expected)} bytes, read-back {len(actual)} bytes, "
        f"{len(bad)} differing byte(s)",
    ]
    if bad:
        lines.append(f"  first mismatch at 0x{bad[0]:06x}")
        shown = ", ".join(f"0x{s * SECTOR_SIZE:06x}" for s in sectors[:8])
        more = "" if len(sectors) <= 8 else f", ... ({len(sectors)} total)"
        lines.append(f"  affected 4 KiB sectors: {shown}{more}")
    return "\n".join(lines)


class PacerTests(unittest.TestCase):
    """The rate pacer must time each phase, including repeated labels."""

    def test_repeated_label_is_paced_from_its_own_start(self):
        pacer = _Pacer(1000.0)
        clock = [0.0]
        sleeps = []

        def fake_sleep(seconds: float) -> None:
            sleeps.append(seconds)
            clock[0] += seconds

        with patch.object(time, "monotonic", side_effect=lambda: clock[0]), \
                patch.object(time, "sleep", side_effect=fake_sleep):
            pacer("read", 1000, 2000)  # 1 s expected; clock advances to 1.0
            pacer("read", 200, 2000)   # same label but restarted: 0.2 s
        self.assertEqual(sleeps, [1.0, 0.2])

    def test_full_speed_never_sleeps(self):
        pacer = _Pacer(0.0)
        with patch.object(time, "sleep") as sleep:
            pacer("read", 4096, 4096)
        sleep.assert_not_called()


@unittest.skipUnless(_enabled(), "set YAFFLASHER_E2E=1 to run the hardware test")
class TestReleaseFlashE2E(unittest.TestCase):
    """Detect, erase, and flash the 1 MiB release image with verify."""

    @classmethod
    def setUpClass(cls) -> None:
        image = _image_path()
        if not image.is_file():
            raise unittest.SkipTest(
                f"missing local test image {image} "
                "(see CONTRIBUTING.md; it is gitignored)"
            )
        if os.geteuid() != 0 and not os.environ.get(
            "YAFFLASHER_E2E_ALLOW_UNPRIVILEGED"
        ):
            raise unittest.SkipTest(
                "root is required for USB access; run sudo -E make e2e "
                "(or set YAFFLASHER_E2E_ALLOW_UNPRIVILEGED=1 with udev rules)"
            )
        cls.image = image.read_bytes()

    def setUp(self) -> None:
        self.spi = SpiService(backend="usb")
        try:
            self.spi.open()
        except CH341Error as exc:
            if "no CH341" in str(exc):
                self.skipTest(f"no CH341 programmer connected: {exc}")
            raise
        self.addCleanup(self.spi.close)

    def test_release_image_flash_and_verify(self) -> None:
        image = self.image
        self.assertGreater(len(image), 0, "test image is empty")

        # 1. Detect the chip and make sure it is the 1 MiB test chip.
        probe = self.spi.probe()
        chip = probe.chip
        self.assertEqual(
            chip.capacity_bytes, EXPECTED_CAPACITY,
            f"expected a 1 MiB test chip, got {chip} ({probe.status_text})",
        )
        self.assertLessEqual(
            len(image), EXPECTED_CAPACITY,
            f"image ({len(image)} bytes) does not fit the 1 MiB chip",
        )

        # 2. Erase the whole chip. Record (but do not abort on) a failed
        # blank check so the flash+verify step still runs and both results
        # are reported together -- a flaky read path can make either fail.
        self.spi.erase_chip(
            timeout=float(os.environ.get("YAFFLASHER_E2E_ERASE_TIMEOUT", "300"))
        )
        blank = self.spi.read(
            0, EXPECTED_CAPACITY, progress=_throttled_progress
        )
        blank_error = None
        if blank != b"\xff" * EXPECTED_CAPACITY:
            first = next(i for i, b in enumerate(blank) if b != 0xFF)
            blank_error = (
                "chip did not read back blank after chip erase: "
                f"first non-0xFF byte 0x{blank[first]:02x} at 0x{first:06x}"
            )

        # 3. Flash the image with verify enabled.
        expected_sha = hashlib.sha256(image).hexdigest()
        verify_error = None
        result = None
        try:
            result = self.spi.write(
                0, image, verify=True, progress=_throttled_progress
            )
        except VerifyError as exc:
            readback = self.spi.read(0, len(image))
            verify_error = _describe_mismatch(image, readback, exc)

        if blank_error or verify_error:
            self.fail("\n".join(
                part for part in (blank_error, verify_error) if part
            ))

        self.assertTrue(result.verified)
        self.assertEqual(result.offset, 0)
        self.assertEqual(result.length, len(image))
        self.assertEqual(result.sha256, expected_sha)


if __name__ == "__main__":
    unittest.main()
