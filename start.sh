#!/bin/sh
# Install on first run, then open Wanger Academy (macOS and Linux).
set -e
cd "$(dirname "$0")"
if [ ! -f .venv/wanger-ready ]; then
  echo "Preparing Wanger Academy. This happens once and needs the internet..."
  "${PYTHON:-python3}" -c 'import sys; sys.exit("Python 3.11 or newer is required." if sys.version_info < (3, 11) else 0)'
  "${PYTHON:-python3}" -m venv .venv
  .venv/bin/python -m pip install --quiet -e ".[web,security]"
  touch .venv/wanger-ready
fi
echo "Wanger Academy opens in your browser. Keep this window open while you work."
exec .venv/bin/wanger-academy web --open-browser "$@"
