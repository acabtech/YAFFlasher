#!/usr/bin/env bash
# Install a per-user desktop entry so YAFFlasher shows up in the Omarchy
# Menu / app launcher under Apps. No root required.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
exe="$root/.venv/bin/yafflasher-gui"
icon="$root/assets/yafflasher.svg"
template="$root/packaging/yafflasher.desktop.in"

if [[ ! -x "$exe" ]]; then
    echo "missing $exe" >&2
    echo "create it first: python3 -m venv .venv && .venv/bin/pip install -e '.[gui]'" >&2
    exit 1
fi
if [[ ! -f "$icon" || ! -f "$template" ]]; then
    echo "missing icon or desktop template under $root" >&2
    exit 1
fi

data="${XDG_DATA_HOME:-$HOME/.local/share}"
apps="$data/applications"
mkdir -p "$apps"
target="$apps/yafflasher.desktop"

sed -e "s|@EXEC@|$exe|g" \
    -e "s|@ICON@|$icon|g" \
    -e "s|@PATH@|$root|g" \
    "$template" > "$target"
chmod 755 "$target"

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$apps" >/dev/null 2>&1 || true
fi

echo "installed $target"
