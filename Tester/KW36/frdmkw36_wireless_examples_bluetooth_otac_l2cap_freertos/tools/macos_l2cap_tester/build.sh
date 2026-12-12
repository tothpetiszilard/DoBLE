#!/bin/sh
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
APP="$SCRIPT_DIR/build/KW36L2CAPTester.app"

mkdir -p "$APP/Contents/MacOS"
cp "$SCRIPT_DIR/Info.plist" "$APP/Contents/Info.plist"

xcrun swiftc \
    -swift-version 5 \
    -parse-as-library \
    -framework CoreBluetooth \
    -framework SwiftUI \
    "$SCRIPT_DIR/Sources/L2CAPTesterApp.swift" \
    -o "$APP/Contents/MacOS/KW36L2CAPTester"

codesign --force --deep --sign - "$APP"
printf 'Built %s\n' "$APP"
