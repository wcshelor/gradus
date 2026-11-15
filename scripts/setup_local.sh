#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

PY=/Users/campshelor/miniconda3/bin/python3.13
if [[ ! -x "$PY" ]]; then
  PY=python3
fi

rm -rf .venv
"$PY" -m venv .venv
.venv/bin/python -m pip install -U pip setuptools wheel
.venv/bin/pip install -e ".[dev]"

echo "Setup complete. Activate with: source .venv/bin/activate"
echo "Offline test: .venv/bin/python scripts/assistant_demo.py --provider fake --text \"Look at measures 11-12\""
