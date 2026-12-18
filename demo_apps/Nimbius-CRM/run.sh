#!/usr/bin/env bash
# Creates a virtual environment on first use, installs the requirements and starts Nimbus CRM.
# Later starts need no internet connection.
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -x .venv/bin/python ]; then
  python=""
  for candidate in python3 python3.13 python3.12 python3.11 python; do
    if command -v "$candidate" >/dev/null 2>&1 &&
      "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
      python="$candidate"
      break
    fi
  done
  if [ -z "$python" ]; then
    echo "Python 3.11 or newer was not found. Install it from https://www.python.org/downloads/ and try again."
    exit 1
  fi
  echo "Creating virtual environment..."
  "$python" -m venv .venv
fi

if ! cmp -s requirements.txt .venv/requirements.installed; then
  echo "Installing requirements..."
  .venv/bin/python -m pip install --disable-pip-version-check -q -r requirements.txt
  cp requirements.txt .venv/requirements.installed
fi

exec .venv/bin/python server.py
