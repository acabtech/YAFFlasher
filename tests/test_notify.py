"""Offline tests for the completion sound helper."""

from __future__ import annotations

import io
import os
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from yafflasher import notify  # noqa: E402


class FakeStderr(io.StringIO):
    def __init__(self, tty: bool) -> None:
        super().__init__()
        self._tty = tty

    def isatty(self) -> bool:
        return self._tty


class ChimeTests(unittest.TestCase):
    def test_wav_is_valid_mono_16_bit(self):
        with wave.open(io.BytesIO(notify.wav_bytes()), "rb") as wav:
            self.assertEqual(wav.getnchannels(), 1)
            self.assertEqual(wav.getsampwidth(), 2)
            self.assertEqual(wav.getframerate(), notify.SAMPLE_RATE)
            frames = wav.readframes(wav.getnframes())
        self.assertGreater(len(frames), 0)

    def test_wav_is_not_silent(self):
        with wave.open(io.BytesIO(notify.wav_bytes()), "rb") as wav:
            frames = wav.readframes(wav.getnframes())
        self.assertTrue(any(byte != 0 for byte in frames))

    def test_cache_file_is_written_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"XDG_CACHE_HOME": tmp}):
                first = notify.completion_sound_path()
                self.assertTrue(first.is_file())
                mtime = first.stat().st_mtime_ns
                second = notify.completion_sound_path()
                self.assertEqual(first, second)
                self.assertEqual(second.stat().st_mtime_ns, mtime)


class PlayTests(unittest.TestCase):
    def test_prefers_pipewire_player(self):
        calls = []

        def fake_which(name):
            return f"/usr/bin/{name}" if name in ("pw-play", "aplay") else None

        with patch.object(notify, "completion_sound_path",
                          return_value=Path("/tmp/complete.wav")), \
                patch.object(notify.shutil, "which", side_effect=fake_which), \
                patch.object(notify.subprocess, "Popen",
                             side_effect=lambda cmd, **kw: calls.append(cmd)):
            self.assertTrue(notify.play_completion_sound(bell=False))
        self.assertEqual(calls, [["pw-play", "/tmp/complete.wav"]])

    def test_skips_player_that_fails_to_start(self):
        calls = []

        def fake_popen(cmd, **kw):
            calls.append(cmd)
            if cmd[0] == "pw-play":
                raise OSError("no audio server")
            return object()

        with patch.object(notify, "completion_sound_path",
                          return_value=Path("/tmp/complete.wav")), \
                patch.object(notify.shutil, "which",
                             side_effect=lambda name: f"/usr/bin/{name}"), \
                patch.object(notify.subprocess, "Popen", side_effect=fake_popen):
            self.assertTrue(notify.play_completion_sound(bell=False))
        self.assertEqual([cmd[0] for cmd in calls], ["pw-play", "paplay"])

    def test_bell_fallback_when_no_player(self):
        stderr = FakeStderr(tty=True)
        with patch.object(notify, "completion_sound_path",
                          return_value=Path("/tmp/complete.wav")), \
                patch.object(notify.shutil, "which", return_value=None), \
                patch.object(sys, "stderr", stderr):
            self.assertTrue(notify.play_completion_sound())
        self.assertEqual(stderr.getvalue(), "\a")

    def test_no_bell_when_not_a_terminal(self):
        stderr = FakeStderr(tty=False)
        with patch.object(notify, "completion_sound_path",
                          return_value=Path("/tmp/complete.wav")), \
                patch.object(notify.shutil, "which", return_value=None), \
                patch.object(sys, "stderr", stderr):
            self.assertFalse(notify.play_completion_sound())
        self.assertEqual(stderr.getvalue(), "")

    def test_sound_can_be_disabled(self):
        with patch.dict(os.environ, {"YAFFLASHER_SOUND": "0"}):
            with patch.object(notify.subprocess, "Popen") as popen:
                self.assertFalse(notify.play_completion_sound())
        popen.assert_not_called()

    def test_unwritable_cache_falls_back_to_temp(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"XDG_CACHE_HOME": tmp}), \
                    patch.object(notify, "_cache_dir",
                                 return_value=Path("/proc/no-such-dir")), \
                    patch.object(notify.tempfile, "gettempdir",
                                 return_value=tmp):
                path = notify.completion_sound_path()
        self.assertTrue(path.name == "complete.wav")


if __name__ == "__main__":
    unittest.main()
