# GUI architecture and toolkit choice

Decision: **Slint** (`slint` on PyPI), behind `FlasherController`.

## Running

```bash
python3 -m pip install -e '.[gui]'   # Slint needs Python >= 3.12
yafflasher-gui
# or
python3 -m yafflasher.gui.slint_app
```

The CLI never imports Slint, so `pip install -e .` stays dependency-free.

## Wiring (already in the tree)

```
yafflasher/
├── operations.py        UI-agnostic SPI/I2C services + result dataclasses
└── gui/
    ├── controller.py    FlasherController: toolkit-neutral state + events
    ├── slint_app.py     Slint view adapter + entry point
    └── ui/main.slint    declarative window (SPI + I2C panels)
```

- `operations.SpiService` / `I2cService` own the hardware session and expose
  `probe`, `read`, `write`, `erase_*`, `scan_grid`, `detect`, `verify`, `xfer`,
  with an optional `progress(label, done, total)` callback.
- `gui.controller.FlasherController` wraps those services and emits
  `Event(kind, message, done, total, payload)` objects
  (`LOG`, `BUSY`, `IDLE`, `PROGRESS`, `SPI_PROBED`, `I2C_SCANNED`,
  `I2C_DETECTED`, `WRITE_DONE`, `VERIFY_DONE`, `ERROR`). A scan event carries
  the 128-entry address grid as its payload; the view maps it to the 16×8
  cells.
- A front end only has to (a) render events and (b) call controller methods.
  Swapping Tkinter for GTK or Slint is therefore a view-only change.
- The Slint GUI runs hardware work on one worker thread at a time
  (`TaskRunner`), so the window keeps painting during long reads and writes.
  Events from that thread are queued and applied on the UI thread by a
  100 ms Slint timer; only one operation can run at once, which also stops a
  double click from starting the same read twice.
- Progress text is refreshed at most every 5 seconds (and on completion):
  phase, bytes done / total, percent, speed in kB/s, ETA while running and
  total time when finished. Milestones are also written to the Activity log.
  Write verification is a separate `verify` phase, so the bar restarts for
  the read-back instead of sitting at 100%.

The CLI (`yafflasher/__main__.py`) already uses the same operation layer, so
there is no duplicated protocol logic to drift.

## Toolkit comparison

> The question mentioned "Slink"; this document assumes **Slint**
> (`slint` on PyPI). If a different project was meant, only the numbers in
> this table change.

| Toolkit | Python package(s) | Extra system deps | Size / weight | Fit for this tool |
| --- | --- | --- | --- | --- |
| **Tkinter** | none (stdlib) | Tk shared libs (`libtk8.6`) | smallest | zero-dep promise, but dated widgets; **broken on this machine** (`libtk8.6.so` missing) |
| **Slint** | `slint` (one wheel) | none on typical Linux wheels | one self-contained Rust runtime | modern declarative UI, `.slint` files, good fit for a small tool |
| **GTK 4** | `PyGObject` (`gi`) | GTK 4, GLib, GObject, Pango, GDK Pixbuf, … | heaviest system chain | best GNOME integration; `gi` is already present here |
| **Qt (PySide6)** | `PySide6` | bundled in wheel | very large (~hundreds of MB) | overkill |
| **wxPython** | `wxPython` | wxWidgets | large | not worth it |
| **Dear PyGui** | `dearpygui` | GPU driver | medium | game-like UI, not native |
| **Flet** | `flet` | Flutter runtime | large | web-like UI |
| **Textual** | `textual` | none | small | terminal UI only, not a GUI |
| **Local web UI** | none (stdlib `http.server`) | a browser | zero Python deps | good zero-dep fallback, but not a native window |

### Measured on this machine

```
tkinter : FAILS   (libtk8.6.so: cannot open shared object file)
gi      : OK      (PyGObject present)
slint   : OK      (1.19.1b1 in .venv)
PySide6 : not installed
textual : not installed
```

## Omarchy Menu / app launcher

`scripts/install-desktop-entry.sh` installs a per-user
`~/.local/share/applications/yafflasher.desktop` pointing at the project's
`.venv/bin/yafflasher-gui`, so the app shows up in the launcher and in the
Omarchy Menu under **Apps**.

To pin it explicitly in the Omarchy Menu, add this to
`~/.config/omarchy/extensions/omarchy-menu.jsonc`:

```jsonc
"apps.yafflasher": {
  "icon": "󰍛",
  "label": "YAFFlasher",
  "description": "SPI NOR / I2C EEPROM flasher (CH341)",
  "aliases": ["yafflasher", "flasher"],
  "action": "/home/sam/projects/YAFFlasher/.venv/bin/yafflasher-gui",
},
```

Then run `omarchy menu refresh`.

## Recommendation

**Least additional dependencies, ranked:**

1. **Tkinter** — truly zero new packages, matching the project's
   zero-dependency promise. It is the lightest choice *if* the Tk library is
   installed; on this machine it currently is not, so it needs
   `tk` from the distro first.
2. **Slint** — exactly one pip dependency (`slint`), no GTK system stack,
   declarative UI files, and a modern look. Best "one dependency" option.
3. **GTK** — `gi` is already available here, but shipping it means depending
   on the full GTK 4 stack and distro packages. Choose it only if deep GNOME
   integration (file choosers, libadwaita styling) matters more than
   dependency count.

If the goal is the smallest *installable* dependency set: **Tkinter**.
If the goal is the smallest *modern-UI* dependency set: **Slint**.
Avoid Qt/wx/Flet for this project.

**Chosen: Slint**, implemented in phases (see `plans/gui-slint.md`).

## Implemented so far

- Phase 0: optional `gui` extra and `.slint` package data
- Phase 1: Slint shell, connect/probe SPI, connect/scan I2C, log + progress
- Phase 2: SPI read to hex/file, armed sector/chip erase
- Phase 3: SPI write with optional verify and SHA-256 report
- Phase 4: I2C EEPROM panel (probe/read/write, address-bytes, page size)
- Phase 7: I2C panel mirrors the SPI layout — Device card with bus speed,
  an i2cdetect-style 128-cell scanner grid (click a green address to select
  it), Target EEPROM card, and wide Read | Write+Verify columns. Detecting
  the chip fills in capacity, address width and page size; auto-length reads
  use the detected capacity; verify reports the SHA-256 without writing.
- Phase 5 (partial): modern card/tab layout, live status header, progress
  bar, first-run onboarding with a persisted "don't show again" preference,
  and a Help button to reopen it
- Phase 6: SHA-256 checksum lines for SPI and EEPROM read dumps (logged as
  soon as they are read, before saving) and a completion chime for
  hardware operations

Still open: pkexec relaunch/permission handling, modal error dialogs,
cancellation of long operations, and a raw I2C transfer composer.

## Suggested next step

Implement one concrete front end against `FlasherController` (Tkinter first
if `tk` can be installed, otherwise Slint), then add a second only if the
first proves limiting. The controller contract is the stable part; the
toolkit is disposable.
