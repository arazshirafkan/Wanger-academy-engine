#!/bin/sh
# Install when needed, then open Wanger Academy (macOS and Linux).
# "./start.sh --check" only installs and reports what works on this computer.
cd "$(dirname "$0")" || exit 1
for candidate in "$PYTHON" python3 python3.14 python3.13 python3.12 python3.11 python; do
  [ -n "$candidate" ] || continue
  if "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
    exec "$candidate" -I start.py "$@"
  fi
done
echo "Wanger Academy needs Python 3.11 or newer, and it was not found."
echo "Install it from python.org (macOS) or with your package manager (Linux)."
exit 1
