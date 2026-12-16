#!/bin/sh
set -eu

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
output="$here/../build/doble-ble-bridge"
mkdir -p "$here/../build"
xcrun swiftc -swift-version 5 -O -framework CoreBluetooth \
    -Xlinker -sectcreate -Xlinker __TEXT -Xlinker __info_plist -Xlinker "$here/Info.plist" \
    "$here/BLEBridge.swift" -o "$output"
codesign --force --sign - "$output"
printf 'Built %s\n' "$output"
