# Distribution and signing (private candidate)

## Source-first build

Use `bash build.sh --open` on macOS 14+ with dependencies installed. No third-party binaries ship in this ZIP. Ad-hoc signing is for local development, not a notarized public release.

## Optional local self-contained runtime staging

The engine searches `Contents/Resources/Runtime/bin` before system paths. Supply your own vetted, relocatable runtime directory with `bin/python3`, `bin/ffmpeg`, `bin/ffprobe`, `bin/cwebp`, `bin/img2webp`, their required libraries and standard library, `licenses/`, and `THIRD_PARTY_NOTICES.md`. Use absolute or relocatable dynamic library paths appropriately; copying Homebrew executables alone is not sufficient. Then:

```sh
SOUNDSTICK_RUNTIME_DIR=/path/to/vetted/runtime bash build.sh --open
```

This is a local staging route, not a tested or approved public binary bundle. A clean-Mac test with no Homebrew and no system dependency fallback, dependency license audit and nested-code signing design remain mandatory. The script refuses Developer ID signing/notarization when this optional runtime is included until those reviews are completed.

## Developer ID signing and notarization (source-built app, external tools)

You need a valid Developer ID Application certificate/private key installed in your keychain, Xcode tools, and a configured `notarytool` keychain profile. Review Apple documentation: https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution . Never paste credentials into source or commit them. Quit Soundstick, then run:

```sh
SOUNDSTICK_SIGN_IDENTITY='Developer ID Application: YOUR NAME (TEAMID)' bash build.sh
# explicit external submission; not required for local testing
SOUNDSTICK_NOTARY_PROFILE=YOUR_PROFILE bash Scripts/notarize.sh --submit
```

The signing build uses the hardened runtime and secure timestamp. The optional notarization script packages the app, submits it to Apple, staples/validates the ticket, checks Gatekeeper and creates a local ZIP. It does not publish to GitHub. Notarization requires Apple services and has not been executed in this environment. Verify the app on a fresh machine; a notarized app is not a guarantee of WhatsApp compatibility or legal compliance.

The CI workflow runs tests and compiles locally on GitHub runners if installed in a repository; it never uploads release binaries, signs with private credentials, notarizes or creates a release. Keep all release operations explicit.
