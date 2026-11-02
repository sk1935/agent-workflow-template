#!/bin/sh
# Build "Agent Studio.app" and pack it into an unsigned (ad-hoc signed) dmg under dist/.
# hdiutil only: no Finder scripting, so the build never asks to control Finder.
set -eu

HERE=$(cd "$(dirname "$0")/.." && pwd)
cd "$HERE"
[ -d node_modules ] || npm ci --no-audit --no-fund
npx tauri build --bundles app

VERSION=$(sed -n 's/^  "version": "\(.*\)",$/\1/p' src-tauri/tauri.conf.json | head -1)
ARCH=$(uname -m)
APP="src-tauri/target/release/bundle/macos/Agent Studio.app"
OUT="$HERE/dist/Agent-Studio-$VERSION-macos-$ARCH.dmg"
STAGE=$(mktemp -d)
trap 'rm -rf "$STAGE"' EXIT

ditto "$APP" "$STAGE/Agent Studio.app"
ln -s /Applications "$STAGE/Applications"
mkdir -p "$HERE/dist"
rm -f "$OUT"
hdiutil create -quiet -volname "Agent Studio" -srcfolder "$STAGE" -fs HFS+ -format UDZO -imagekey zlib-level=9 "$OUT"
hdiutil verify -quiet "$OUT"
shasum -a 256 "$OUT" | tee "$OUT.sha256"
du -h "$OUT"
