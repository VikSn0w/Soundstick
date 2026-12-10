#!/bin/bash
set -euo pipefail
DIR="${1:?Supply a vetted relocatable runtime directory}"
[[ -f "$DIR/THIRD_PARTY_NOTICES.md" && -d "$DIR/licenses" ]] || { echo 'Runtime notices and licenses directory required.' >&2; exit 1; }
for executable in python3 ffmpeg ffprobe cwebp img2webp; do
  [[ -x "$DIR/bin/$executable" ]] || { echo "Missing runtime executable: $executable" >&2; exit 1; }
done
# Resolve in the actual prefix; these checks do not certify legal compliance or relocatability.
"$DIR/bin/python3" -c 'import sqlite3, hashlib, fcntl; import sys; assert sys.version_info >= (3,9)'
"$DIR/bin/ffmpeg" -version >/dev/null
"$DIR/bin/ffprobe" -version >/dev/null
"$DIR/bin/cwebp" -version >/dev/null
"$DIR/bin/img2webp" -version >/dev/null
echo 'Runtime preflight passed. Test the relocated app on a clean Mac before distributing.'
