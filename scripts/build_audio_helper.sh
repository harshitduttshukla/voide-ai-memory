#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC_DIR="$ROOT_DIR/native/VoideAudioHelper"
OUT_DIR="$ROOT_DIR/native/bin"
OUT_BIN="$OUT_DIR/voide-audio-helper"

mkdir -p "$OUT_DIR" /tmp/swift-module-cache

swiftc \
  -O \
  -module-cache-path /tmp/swift-module-cache \
  -framework AppKit \
  -framework AVFoundation \
  -framework CoreAudio \
  -framework CoreGraphics \
  -framework CoreMedia \
  -framework Foundation \
  -framework ScreenCaptureKit \
  -Xlinker -sectcreate -Xlinker __TEXT -Xlinker __info_plist -Xlinker "$SRC_DIR/Info.plist" \
  "$SRC_DIR/main.swift" \
  -o "$OUT_BIN"

if command -v codesign >/dev/null 2>&1; then
  codesign --force --sign - "$OUT_BIN" >/dev/null 2>&1 || true
fi

echo "Built $OUT_BIN"
