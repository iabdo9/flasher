#!/usr/bin/env bash
# Run the Flasher GUI directly from the project root (no install needed)
cd "$(dirname "$0")"
python -m flasher.gui "$@"
