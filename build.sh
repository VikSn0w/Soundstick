#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
[[ "$(uname -s)" == Darwin ]] || { echo 'Build on macOS 14+ with Xcode Command Line Tools.' >&2; exit 1; }
command -v xcrun >/dev/null
xcrun --find swiftc >/dev/null
if pgrep -x Soundstick >/dev/null; then echo 'Quit all Soundstick windows/apps before rebuilding.' >&2; exit 1; fi
mkdir -p build
STAGE=$(mktemp -d "$PWD/build/.staging.XXXXXX")
trap 'rm -rf "$STAGE"' EXIT
APP="$STAGE/Soundstick.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
ARCH="${SOUNDSTICK_ARCH:-$(uname -m)}"
case "$ARCH" in arm64|x86_64) ;; *) echo 'Unsupported architecture' >&2; exit 1;; esac
xcrun swiftc -swift-version 5 -parse-as-library -O -target "$ARCH-apple-macosx14.0" Sources/Soundstick.swift -o "$APP/Contents/MacOS/Soundstick" -framework SwiftUI -framework AppKit -framework AVFoundation -framework AVKit -framework UniformTypeIdentifiers
cp Resources/engine.py "$APP/Contents/Resources/engine.py"
cp Resources/Info.plist "$APP/Contents/Info.plist"
ICONSET="$STAGE/AppIcon.iconset"; mkdir "$ICONSET"
for size in 16 32 128 256 512; do
  sips -z "$size" "$size" Resources/AppIcon.png --out "$ICONSET/icon_${size}x${size}.png" >/dev/null
  double=$((size*2)); sips -z "$double" "$double" Resources/AppIcon.png --out "$ICONSET/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$APP/Contents/Resources/AppIcon.icns"
if [[ -n "${SOUNDSTICK_RUNTIME_DIR:-}" ]]; then
  # Opt-in, local-only until runtime licensing, relocation and signing are reviewed.
  [[ -z "${SOUNDSTICK_SIGN_IDENTITY:-}" ]] || { echo 'Bundled runtime distribution requires a separate nested-code signing and licensing review.' >&2; exit 1; }
  bash Scripts/check-runtime.sh "$SOUNDSTICK_RUNTIME_DIR"
  ditto "$SOUNDSTICK_RUNTIME_DIR" "$APP/Contents/Resources/Runtime"
fi
if [[ -n "${SOUNDSTICK_SIGN_IDENTITY:-}" ]]; then
  codesign --force --options runtime --timestamp --sign "$SOUNDSTICK_SIGN_IDENTITY" "$APP"
else
  codesign --force --deep --sign - "$APP"
fi
codesign --verify --deep --strict "$APP"
DEST="$PWD/build/Soundstick.app"
# Do not replace the previous build until compilation and signing succeeded.
if [[ -e "$DEST" ]]; then mv "$DEST" "$STAGE/Previous.app"; fi
if ! mv "$APP" "$DEST"; then
  if [[ -e "$STAGE/Previous.app" ]]; then mv "$STAGE/Previous.app" "$DEST"; fi
  exit 1
fi
echo "Built: $DEST"
if [[ "${1:-}" == --open ]]; then open "$DEST"; fi
