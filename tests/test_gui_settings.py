"""Offline tests for persistent GUI settings."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from yafflasher.gui.settings import (  # noqa: E402
    DEFAULTS,
    load_settings,
    onboarding_enabled,
    save_settings,
    set_onboarding_enabled,
)


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "nested" / "gui.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_missing_file_uses_defaults(self):
        self.assertEqual(load_settings(self.path), DEFAULTS)
        self.assertTrue(onboarding_enabled(self.path))

    def test_malformed_file_uses_defaults(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{not json")
        self.assertEqual(load_settings(self.path), DEFAULTS)

    def test_roundtrip_and_parent_creation(self):
        save_settings({"show_onboarding": False, "other": 1}, self.path)
        self.assertTrue(self.path.exists())
        self.assertEqual(
            load_settings(self.path), {"show_onboarding": False, "other": 1}
        )

    def test_set_onboarding_keeps_other_keys(self):
        save_settings({"show_onboarding": True, "other": 1}, self.path)
        set_onboarding_enabled(False, self.path)
        self.assertEqual(
            load_settings(self.path), {"show_onboarding": False, "other": 1}
        )
        self.assertFalse(onboarding_enabled(self.path))


if __name__ == "__main__":
    unittest.main()
