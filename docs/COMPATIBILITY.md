# Compatibility and evidence

No WhatsApp build is currently certified for RC5. Record exact client builds and OS versions before marking a combination as tested.

| Configuration | Evidence | Status |
|---|---|---|
| Original static sound sticker, macOS sender and iPhone playback | Project tester reported success | Historical proof of concept; build numbers not recorded |
| Soundstick v0.1.1 static publishing | Project tester reported success after matcher fix | Historical test; not RC5 certification |
| RC5 Python engine | Synthetic fixtures and generated media | Isolated tests only |
| RC5 pack library Swift model | Extracted model tests | Not full SwiftUI integration |
| RC5, macOS 14+ Apple Silicon | Source build target | Full build and live test pending |
| RC5, macOS 14+ Intel | Source build target | Full build and live test pending |
| RC5 animated sound and selective mixed-pack publishing | Implementation present | Live delivery pending |
| Other clients and future WhatsApp builds | No recorded test | Unknown |

## Record a test

Record Soundstick version/commit, Mac architecture, macOS version, WhatsApp version/build, dependency versions, the individual acceptance checks in [RELEASE_CHECKLIST.md](../RELEASE_CHECKLIST.md), and pass/fail results. Use generated test media, not private files. Do not mark an untested build as supported. Report only redacted diagnostics.
