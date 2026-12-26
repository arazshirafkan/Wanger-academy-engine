#!/bin/sh
# Create a finished project with an older version, then open, edit, and back it
# up with this one. Needs the full Git history, Playwright, FFmpeg, and eSpeak NG.
#   sh tests/e2e/upgrade_check.sh OLD_COMMIT EMPTY_FOLDER
set -eu
old="$1"; work="$2"; here="$(cd "$(dirname "$0")/../.." && pwd)"
mkdir -p "$work/data"
git -C "$here" worktree add --force --detach "$work/old" "$old"
export WANGER_SECRETS_KEY="$(python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"
export BASE=http://127.0.0.1:8766
server=
trap 'kill "$server" 2>/dev/null || true; git -C "$here" worktree remove --force "$work/old"' EXIT
wait_ready() { for _ in $(seq 120); do curl -sf "$BASE/api/auth/bootstrap/status" >/dev/null && return; sleep 0.5; done; exit 1; }
cd "$work"

cat > run_old.py <<'PY'
import sys
source = sys.argv.pop(1)
sys.path.insert(0, source)
import wanger_academy_engine
assert wanger_academy_engine.__file__.startswith(source), "the old version is not used"
from wanger_academy_engine.cli import main
sys.exit(main())
PY
python run_old.py "$work/old/src" --database data/w.db web --port 8766 & server=$!
wait_ready; node "$work/old/tests/e2e/studio_flow.js"
kill "$server"; wait "$server" 2>/dev/null || true

python -m wanger_academy_engine --database data/w.db web --port 8766 & server=$!
wait_ready; node "$here/tests/e2e/editor_flow.js"
python -m wanger_academy_engine --database data/w.db infra backup-full after-upgrade.zip
python -m wanger_academy_engine --database data/w.db infra backup-verify after-upgrade.zip
echo "upgrade from $old works"
