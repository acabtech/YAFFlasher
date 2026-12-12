# Slint GUI implementation plan

Decision: build the GUI with **Slint** (`slint` on PyPI), behind
`FlasherController` in `yafflasher/gui/controller.py`. The controller and
operation layer stay toolkit-neutral, so the Slint view can be rolled back
without touching flashing logic.

Status: phases 0-4 implemented; phase 5 partially (onboarding shipped,
privilege relaunch and cancellation open).

Toolkit note: Slint requires Python >= 3.12. The project still supports
3.10+ for the CLI, so Slint must remain an **optional extra**, never a hard
dependency. Slint is licensed GPLv3 or under its royalty-free/commercial
terms; the project is MIT, so the GUI extra should be documented as an
optional GPLv3 component.

## Phases

Each phase is one commit (split further if a phase grows). Later phases only
add view code or controller methods, so `git revert` of one phase never
breaks the CLI.

### Phase 0 - scaffolding

- `[project.optional-dependencies] gui = ["slint>=1.12"]`
- package data for `yafflasher/gui/ui/*.slint`
- this plan

### Phase 1 - application shell

- `yafflasher-gui` entry point (fails with a clear message when the extra is
  missing)
- `yafflasher/gui/slint_app.py`: load the `.slint` file, create the window,
  translate controller `Event`s into properties
- `yafflasher/gui/ui/main.slint`: status line, log pane, progress readout,
  Connect SPI / Probe / Connect I2C / Scan I2C buttons
- busy-state locking while an operation runs

### Phase 2 - SPI read and erase

- offset/length fields, read-to-file, hex preview
- sector erase at offset and chip erase, both with confirmation
- progress bar wired to `PROGRESS` events

### Phase 3 - SPI write and verify

- file picker, write with optional verify
- show `WriteResult` (length, offset, SHA-256)
- guard against writing without a prior read/backup

### Phase 4 - I2C panel

- address, address-bytes, page-size fields
- scan table with known-address hints
- EEPROM read/write with verification
- raw `xfer` composer (hex write + read length) and hex dump

### Phase 5 - robustness and release

- detect missing USB permission and offer a pkexec relaunch
- actionable error dialogs for NACK/timeout/no-device/verify mismatch
- cancellation for long operations (if the Slint event loop allows it)
- headless tests for the controller-to-view adapter (no window)
- GUI usage docs, screenshot, changelog, version bump

## Testing strategy

- Controller and operation layer: existing offline unit tests.
- Slint view: compile the `.slint` file in CI (`slint.load_file`) without
  opening a window; keep widget logic thin so it needs no UI tests.
- Manual smoke test on hardware for each destructive operation.

## Rollback notes

- Phase commits touch only `yafflasher/gui/`, `pyproject.toml` and docs,
  except controller additions, which are additive.
- The CLI and `operations.py` are never modified by GUI phases.
