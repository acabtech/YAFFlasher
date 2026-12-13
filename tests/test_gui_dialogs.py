"""Offline tests for the zenity-backed file choosers."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from yafflasher.gui import dialogs  # noqa: E402


class DialogTests(unittest.TestCase):
    def test_open_file_returns_selected_path(self):
        completed = SimpleNamespace(returncode=0, stdout="/tmp/dump.bin\n")
        with patch.object(dialogs.shutil, "which", return_value="/usr/bin/zenity"), \
                patch.object(dialogs.subprocess, "run", return_value=completed) as run:
            self.assertEqual(dialogs.pick_open_file("Open"), Path("/tmp/dump.bin"))
        args = run.call_args.args[0]
        self.assertIn("--file-selection", args)
        self.assertIn("--title=Open", args)

    def test_save_file_uses_save_mode_and_suggestion(self):
        completed = SimpleNamespace(returncode=0, stdout="/tmp/out.bin\n")
        with patch.object(dialogs.shutil, "which", return_value="/usr/bin/zenity"), \
                patch.object(dialogs.subprocess, "run", return_value=completed) as run:
            dialogs.pick_save_file("Save", Path("/tmp/out.bin"))
        args = run.call_args.args[0]
        self.assertIn("--save", args)
        self.assertIn("--filename=/tmp/out.bin", args)

    def test_cancel_returns_none(self):
        completed = SimpleNamespace(returncode=1, stdout="")
        with patch.object(dialogs.shutil, "which", return_value="/usr/bin/zenity"), \
                patch.object(dialogs.subprocess, "run", return_value=completed):
            self.assertIsNone(dialogs.pick_open_file())

    def test_missing_chooser_returns_none(self):
        with patch.object(dialogs.shutil, "which", return_value=None):
            self.assertIsNone(dialogs.pick_open_file())
            self.assertFalse(dialogs.has_file_dialog())


if __name__ == "__main__":
    unittest.main()
