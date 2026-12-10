#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
{ printf 'import Foundation\n'; awk '/^struct StickerDraft:/{active=1} /^struct RecoveryEntry:/{active=0} active' Sources/Soundstick.swift; cat Tests/pack_library.swift; } > "$TMP/main.swift"
swiftc "$TMP/main.swift" -o "$TMP/test-library"
"$TMP/test-library"
