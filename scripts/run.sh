#!/usr/bin/env bash
# Convenience wrapper: run YAFFlasher with root privileges via polkit.
set -euo pipefail
exec pkexec python3 -m yafflasher "$@"
