#!/bin/sh
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$SCRIPT_DIR/browser-native"
cargo build --release --target wasm32-unknown-unknown -j 2
cp "$SCRIPT_DIR/browser-native/target/wasm32-unknown-unknown/release/nkcolor_browser_native.wasm" \
  "$SCRIPT_DIR/src/nkcolor_webui/static/nkcolor-native.wasm"
chmod 644 "$SCRIPT_DIR/src/nkcolor_webui/static/nkcolor-native.wasm"
