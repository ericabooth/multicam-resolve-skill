#!/usr/bin/env bash
# One-time setup (macOS). Creates a Python 3.12 venv and installs deps.
set -e
cd "$(dirname "$0")"
PYBIN="${PYBIN:-python3.12}"
if ! command -v "$PYBIN" >/dev/null 2>&1; then
  echo "Need Python 3.11 or 3.12 (NOT 3.14). Try:  brew install python@3.12"
  echo "Then re-run, or:  PYBIN=python3.11 ./setup.sh"
  exit 1
fi
"$PYBIN" -m venv .venv
./.venv/bin/pip install --upgrade pip
./.venv/bin/pip install -r requirements.txt
echo
echo "Done. Next:"
echo "  1) source env.sh                                   # point Python at Resolve"
echo "  2) cp config.example.toml config.toml && edit it   # your shoot"
echo "  3) ./.venv/bin/python step1_prep_audio.py config.toml   (then step2..step6)"
