"""Native file choosers for the Slint GUI.

Slint has no built-in file dialog, so the GUI shells out to ``zenity`` when
it is available (it is on Omarchy). Everything returns ``None`` when no
chooser is installed or the user cancels, which lets the caller fall back to
the path typed into the window.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Optional, Sequence


def _zenity() -> Optional[str]:
    return shutil.which("zenity")


def has_file_dialog() -> bool:
    """True when a native file chooser is available."""
    return _zenity() is not None


def _run(args: Sequence[str]) -> Optional[str]:
    try:
        result = subprocess.run(
            list(args),
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None
    if result.returncode != 0:
        return None
    path = result.stdout.strip()
    return path or None


def pick_open_file(
    title: str = "Open file",
    directory: Optional[Path] = None,
) -> Optional[Path]:
    """Ask the user for an existing file, or return ``None``."""
    zenity = _zenity()
    if zenity is None:
        return None
    args = [zenity, "--file-selection", f"--title={title}"]
    if directory is not None:
        args.append(f"--filename={directory}/")
    path = _run(args)
    return Path(path) if path else None


def pick_save_file(
    title: str = "Save file",
    suggested: Optional[Path] = None,
) -> Optional[Path]:
    """Ask the user where to save a file, or return ``None``."""
    zenity = _zenity()
    if zenity is None:
        return None
    args = [
        zenity,
        "--file-selection",
        "--save",
        "--confirm-overwrite",
        f"--title={title}",
    ]
    if suggested is not None:
        args.append(f"--filename={suggested}")
    path = _run(args)
    return Path(path) if path else None


__all__ = ["has_file_dialog", "pick_open_file", "pick_save_file"]
