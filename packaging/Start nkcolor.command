#!/bin/zsh

SCRIPT_DIR="${0:A:h}"
exec "$SCRIPT_DIR/nkcolor-server/nkcolor-server" "$@"
