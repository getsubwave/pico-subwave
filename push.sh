#!/bin/bash
# Deploy pico-subwave to Raspberry Pi Pico 2 W via mpremote
set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SRC_DIR="$SCRIPT_DIR/src"

echo "=== pico-subwave deploy ==="

if ! command -v mpremote &>/dev/null; then
    echo "ERROR: mpremote not found. Install with: pipx install mpremote"
    exit 1
fi

for required in wifi_config.py subwave_config.py; do
    if [ ! -f "$SRC_DIR/$required" ]; then
        echo "ERROR: src/$required missing."
        echo "       cp src/${required%.py}.template.py src/$required  and fill it in."
        exit 1
    fi
done

echo "Uploading files..."
for f in "$SRC_DIR"/*.py; do
    name=$(basename "$f")
    case "$name" in
        *.template.py) continue ;;
    esac
    echo "  $name"
    mpremote cp "$f" ":$name"
done

echo "Resetting device..."
mpremote reset

echo "Done. 'mpremote repl' to watch the log; hold A to skip."
