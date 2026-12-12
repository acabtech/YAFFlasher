"""Persistent GUI settings stored in a small JSON file.

The GUI works without any config file; missing or malformed files fall back
to defaults. Keeping this separate from the Slint view makes it testable
without a display or the Slint package.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

DEFAULTS: Dict[str, Any] = {"show_onboarding": True}


def config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / "yafflasher" / "gui.json"


def load_settings(path: Optional[Path] = None) -> Dict[str, Any]:
    p = path or config_path()
    try:
        data = json.loads(p.read_text())
    except (OSError, ValueError):
        return dict(DEFAULTS)
    if not isinstance(data, dict):
        return dict(DEFAULTS)
    merged = dict(DEFAULTS)
    merged.update(data)
    return merged


def save_settings(settings: Dict[str, Any], path: Optional[Path] = None) -> None:
    p = path or config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(settings, indent=2, sort_keys=True) + "\n")


def onboarding_enabled(path: Optional[Path] = None) -> bool:
    return bool(load_settings(path).get("show_onboarding", True))


def set_onboarding_enabled(enabled: bool, path: Optional[Path] = None) -> None:
    settings = load_settings(path)
    settings["show_onboarding"] = enabled
    save_settings(settings, path)
