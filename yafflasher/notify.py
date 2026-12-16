"""Completion sound for the CLI and the GUI.

The project stays dependency free: the chime is synthesized with the
standard library :mod:`wave` module and played by whichever system player
is installed (PipeWire, PulseAudio, ALSA, ffmpeg, or macOS ``afplay``).
When no player or audio server is available it falls back to the terminal
bell. Set ``YAFFLASHER_SOUND=0`` to silence it.
"""

from __future__ import annotations

import io
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from typing import List, Optional, Tuple

SAMPLE_RATE = 44100

# (frequency Hz, start s, duration s, amplitude): a rising C major arpeggio.
_NOTES: Tuple[Tuple[float, float, float, float], ...] = (
    (1046.50, 0.00, 0.14, 0.30),  # C6
    (1318.51, 0.09, 0.16, 0.28),  # E6
    (1567.98, 0.18, 0.30, 0.26),  # G6
)

# Player commands in preference order; each gets the WAV path appended.
_PLAYERS: List[Tuple[str, List[str]]] = [
    ("pw-play", ["pw-play"]),
    ("paplay", ["paplay"]),
    ("aplay", ["aplay", "-q"]),
    ("ffplay", ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet"]),
    ("afplay", ["afplay"]),
]


def _chime_frames() -> bytes:
    """Synthesize the chime as 16-bit mono PCM."""
    duration = max(start + length for _, start, length, _ in _NOTES)
    samples = [0.0] * int(SAMPLE_RATE * duration)
    for freq, start, length, amplitude in _NOTES:
        begin = int(start * SAMPLE_RATE)
        count = int(length * SAMPLE_RATE)
        for i in range(min(count, len(samples) - begin)):
            t = i / SAMPLE_RATE
            envelope = math.exp(-6.0 * t / length)
            tone = math.sin(2 * math.pi * freq * t)
            tone += 0.25 * math.sin(2 * math.pi * freq * 2 * t)
            samples[begin + i] += amplitude * envelope * tone

    peak = max((abs(s) for s in samples), default=0.0)
    scale = 0.85 / peak if peak > 0.85 else 1.0
    frames = bytearray()
    for sample in samples:
        value = int(max(-1.0, min(1.0, sample * scale)) * 32767)
        frames += struct.pack("<h", value)
    return bytes(frames)


def wav_bytes() -> bytes:
    """Return the completion chime as a complete WAV file."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(_chime_frames())
    return buffer.getvalue()


def _cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME")
    root = Path(base) if base else Path.home() / ".cache"
    return root / "yafflasher"


def completion_sound_path() -> Path:
    """Write the chime to a cache file once and return its path.

    Falls back to the temporary directory when the cache is not writable.
    """
    data: Optional[bytes] = None
    for directory in (_cache_dir(), Path(tempfile.gettempdir()) / "yafflasher"):
        path = directory / "complete.wav"
        try:
            if not path.exists():
                if data is None:
                    data = wav_bytes()
                directory.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            return path
        except OSError:
            continue
    raise OSError("cannot write the completion sound to the cache or temp dir")


def sound_enabled() -> bool:
    """Whether sounds are allowed (``YAFFLASHER_SOUND=0`` disables them)."""
    return os.environ.get("YAFFLASHER_SOUND", "1").lower() not in (
        "0", "off", "no", "false"
    )


def _ring_bell() -> bool:
    try:
        if sys.stderr.isatty():
            sys.stderr.write("\a")
            sys.stderr.flush()
            return True
    except (AttributeError, OSError, ValueError):
        pass
    return False


def play_completion_sound(bell: bool = True) -> bool:
    """Play the completion chime, or ring the terminal bell as a fallback.

    Returns ``True`` when something was played. Never raises: a missing
    player or audio server must not break a flashing operation. Pass
    ``bell=False`` when there is no terminal to ring (for example in a GUI).
    """
    if not sound_enabled():
        return False
    try:
        path = completion_sound_path()
    except OSError:
        path = None
    if path is not None:
        for name, command in _PLAYERS:
            if shutil.which(name) is None:
                continue
            try:
                subprocess.Popen(
                    [*command, str(path)],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return True
            except OSError:
                continue
    if bell:
        return _ring_bell()
    return False


__all__ = [
    "completion_sound_path",
    "play_completion_sound",
    "sound_enabled",
    "wav_bytes",
]
