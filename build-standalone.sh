#!/bin/sh
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

if command -v python3.13 >/dev/null 2>&1; then
    PYTHON=$(command -v python3.13)
elif [ -x /opt/homebrew/bin/python3.13 ]; then
    PYTHON=/opt/homebrew/bin/python3.13
elif command -v uv >/dev/null 2>&1; then
    PYTHON=$(uv python find 3.13)
else
    for CANDIDATE in "$HOME"/.local/share/uv/python/cpython-3.13-*/bin/python3.13; do
        if [ -x "$CANDIDATE" ]; then
            PYTHON=$CANDIDATE
            break
        fi
    done
    if [ -z "${PYTHON:-}" ]; then
        echo "Python 3.13 is required. Install it, then run this script again." >&2
        exit 1
    fi
fi

exec "$PYTHON" "$SCRIPT_DIR/tools/build_standalone.py" "$@"
