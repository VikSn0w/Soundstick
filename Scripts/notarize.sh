#!/bin/bash
# Explicit opt-in; submits only the built app to Apple's notary service, never to GitHub.
set -euo pipefail
cd "$(dirname "$0")/.."
APP="$PWD/build/Soundstick.app"
: "${SOUNDSTICK_NOTARY_PROFILE:?Set a previously configured notarytool keychain profile}"
[[ "${1:-}" == --submit ]] || { echo 'Usage: SOUNDSTICK_NOTARY_PROFILE=profile bash Scripts/notarize.sh --submit'; exit 1; }
[[ -d "$APP" ]] || { echo 'Build and Developer ID-sign the app first.' >&2; exit 1; }
[[ ! -d "$APP/Contents/Resources/Runtime" ]] || { echo 'Bundled runtime must undergo separate signing and licensing audit.' >&2; exit 1; }
codesign --verify --deep --strict "$APP"
codesign -dv --verbose=4 "$APP" 2>&1 | grep -q 'Authority=Developer ID Application:' || { echo 'Developer ID Application signature required.' >&2; exit 1; }
ZIP="$PWD/build/Soundstick-notary-input.zip"; rm -f "$ZIP"
ditto -c -k --keepParent "$APP" "$ZIP"
xcrun notarytool submit "$ZIP" --keychain-profile "$SOUNDSTICK_NOTARY_PROFILE" --wait
xcrun stapler staple "$APP"
xcrun stapler validate "$APP"
spctl --assess --type execute --verbose=4 "$APP"
rm -f "$ZIP"
ditto -c -k --keepParent "$APP" "$PWD/build/Soundstick-notarized.zip"
echo 'Notarized archive created locally. Nothing published.'
