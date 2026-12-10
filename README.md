# Soundstick Studio — 0.4.0 RC5

An independent, local macOS editor for static and animated stickers with optional sound. Soundstick uses the installed WhatsApp client to import and transmit stickers, and an experimental, undocumented local sticker-storage integration to associate sound. It does not patch the executable, implement a WhatsApp network client, link a web session or automatically send messages.

**Private release candidate. Not yet certified for public distribution.** Read [DISCLAIMER.md](DISCLAIMER.md) and [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md). Use a disposable test pack and keep your working build available. Compatibility is not guaranteed after WhatsApp updates.

## Documentation

- [How the local integration works](docs/INTEROPERABILITY.md) — architecture, observed storage model, limitations and recovery.
- [Compatibility and evidence](docs/COMPATIBILITY.md) — recorded results and outstanding checks.
- [Changelog](CHANGELOG.md) and [contributing guide](CONTRIBUTING.md).

## Build and first launch

Requirements: macOS 14+, Xcode Command Line Tools, Python 3.9+ with SQLite, FFmpeg/FFprobe with Opus and H.264/AAC encoders, and WebP tools (`cwebp`, `img2webp`; FFmpeg's WebP encoders are an alternative). Apple Silicon and Intel source builds are provided; neither architecture has yet passed RC5 end-to-end testing here.

On a development Mac with Homebrew:

```sh
xcode-select --install # only if the tools are missing
brew install python ffmpeg webp
bash build.sh --open
```

Quit any previous Soundstick instance before building. The build stages and validates the app before replacing `build/Soundstick.app`; it is ad-hoc signed unless an explicit Developer ID signing identity is supplied. The setup panel displays tool capabilities, local database access and the installed WhatsApp version. If access is denied, use System Settings → Privacy & Security → Full Disk Access for this app. Do not use sudo or disable system protections. If WhatsApp cannot be found, install and open it first, then select its shared folder if needed.

The automatic first-launch setup checks dependencies; it does not install software or grant permissions automatically. The source archive includes no third-party binaries. See [DISTRIBUTION.md](DISTRIBUTION.md) for a local opt-in runtime bundle and signing/notarization procedure. A fully self-contained redistributable runtime has not been produced or audited.

## Create stickers

- Drop images or videos from Finder, or choose media. Videos default to animated WebP and their original sound if present; a silent video produces a silent sticker. Choose a separate sound file, use the video sound, or record with the microphone.
- Drag to pan, pinch or slide to zoom, choose fit/fill, rotate in quarter turns, mirror, and reset. The composition canvas is 512 × 512. The preview is approximate; export is authoritative.
- Choose the frame or clip range and audio start/length. The 1–5 second range and 100 KiB static / 500,000-byte animated targets are conservative implementation choices, not a claim about official requirements. Complex videos may require shorter clips.
- Prepare to inspect the rendered frame, listen to decoded Opus, preview the transformed video, or export the generated files. The video preview is not a byte-for-byte representation of the compressed WebP. Timeline controls are not yet a full waveform editor.
- A draft may contain up to 30 stickers. Static and animated groups are separated automatically. New pack creates a separate saved project in My Packs. Rename, switch, duplicate or delete local projects without affecting previously imported packs or original media. Drafts are saved locally, referencing source paths rather than copying all source files.

## Publish (RC5)

1. Click **Publish to WhatsApp** or **Resume publishing**. Read and approve the warning: save unsent work before continuing. The app can force-stop WhatsApp if it does not exit normally.
2. For a mixed project, choose Static or Animated. Soundstick prepares the homogeneous pack(s) and invokes the native import dialog only for the selected pack. Confirm the selected pack in WhatsApp yourself. The app never simulates confirmation clicks.
3. Soundstick polls for the exact prepared pack for up to 90 seconds, with a pause control. It verifies all matched sticker images; duplicate/ambiguous imports stop the process. It does not attach sound to the wrong pack based on a guessed row ID.
4. After verification, the app requests normal quit, checks the actual current-user process list, escalates to SIGTERM and SIGKILL only as needed and requires repeated clean process snapshots. It stops rather than writes if process verification fails. It creates a consistent SQLite backup and a journal, then updates the matched records in one transaction. It rechecks process state before commit and verifies SQLite integrity. A missing audio subdirectory may be created within the observed storage structure after the pack and schema are verified.
5. The app reopens WhatsApp after successful attachment and stops. Other prepared packs can be selected and published independently. Silent packs require verification only. If any step fails or the app is interrupted, the selected prepared pack remains available; use Resume publishing to check the actual state before trying again. A timeout does not imply the import failed. **Retry import** is explicit and allowed only when the exact pack is absent. If the native dialog is still open, do not retry.
6. Send a test sticker to your own chat and verify sound and animation on both clients. Soundstick does not send anything automatically. On failure, WhatsApp may remain closed to avoid interfering with another operation; reopen manually after reviewing the error.

Manual Prepare, Import, Verify, Attach controls remain available for troubleshooting. Editing and pack switching are locked while the selected import is pending; resume it or discard preparation after dismissing the import dialog. Discarding preparation does not remove a pack already imported into WhatsApp.

### Recovery and diagnostics

Settings & recovery can scan local journals and classify their records as applied, not-applied or needs-review. The scan is read-only and verifies links, expected flags, metadata and audio hashes. A current prepared pack with a matching applied journal can be resumed without repeating the attachment, even if the session was not saved after commit. A mismatched or ambiguous record is not repaired automatically. Old RC1 journals can be inspected but do not have the new prepared-manifest identity needed for automatic resume.

Choose a matching applied journal for targeted rollback, or open a journal manually. Rollback closes WhatsApp after approval and stops if its affected records changed. It retains backups and audio files; it never replaces the live database, lowers the Core Data allocation counter or retracts already sent messages. A crash can leave unreferenced audio files; they are retained rather than removed automatically. Do not restore a full database while WhatsApp is running or after newer changes without expert review.

Backups, drafts and local diagnostic events are stored under `~/Library/Application Support/Soundstick/`. Backups contain a copy of the sticker database and must remain private. Export diagnostics generates a JSON report containing version/capability flags and at most 100 operation summaries (operation, success/failure, duration); it excludes raw errors, paths, hashes, sticker data and message contents. Review before sharing. There is no telemetry or upload function.

### Safety limits

The process check identifies the main app and recognized same-user executable paths within `WhatsApp.app/Contents/`. It cannot guarantee that every external helper is idle or prevent a process from starting in the narrow interval before commit. No sudo is used and unidentified processes are never signaled. Force-stop can lose unsent work. The schema check is necessary but not a certification of a specific WhatsApp release. The settings panel displays the installed version but has no verified-version allowlist until actual compatibility testing is recorded. Animated delivery and the automatic multi-pack GUI must be tested on a real Mac.

## Tests

```sh
python3 -m unittest discover -s Tests -v
bash Scripts/test-pack-library.sh
bash build.sh # macOS only
```

All tests use synthetic databases and generated media; no live WhatsApp data is used. Linux validation covers engine and process simulations; full SwiftUI/AppKit type-checking, macOS code signing and the real client are not available in that environment. A private-repo-compatible GitHub Actions workflow runs synthetic tests and builds on a macOS runner when the repository is eventually published or pushed; it performs no release upload or notarization. See [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md) for required real-Mac checks.

## Repository and legal

Soundstick is not affiliated with or endorsed by Meta or WhatsApp. It uses undocumented local storage; use is subject to applicable laws and third-party terms. See the [disclaimer](DISCLAIMER.md), [privacy notice](PRIVACY.md), [security policy](SECURITY.md), and [third-party notices](THIRD_PARTY_NOTICES.md). The MIT license is proposed for original project code; review ownership and dependency obligations before public release. No proprietary WhatsApp code or framework is included.

### RC3 preview hotfix
Video previews use the video-track time range and a wider AVFoundation seek tolerance, with an FFmpeg source-frame fallback. The fallback handles delayed video tracks and seeks near the end, does not touch the WhatsApp database, and reports decoding failures. Swift diagnostics syntax and macOS 14+ onChange calls are also corrected. No user media is included in the repository. AVFoundation and the full macOS build still require testing on macOS.

### RC4 — persistent prepared-sticker cache

Preparation reuses fully rendered media for unchanged stickers across packs and app restarts. The cache key includes source file contents, source type, editor settings and encoder identity. Pack name, order, draft ID and emoji are not part of the media key. New or edited stickers are rendered individually; changing any conversion setting on a sticker conservatively regenerates that sticker. Cache entries are copied, not linked, into a new project with fresh pack identifiers. All cached media files are checked against SHA-256 digests before reuse. Missing or damaged entries are regenerated. The preparation status reports reused and rendered counts.

Cache location: `~/Library/Application Support/Soundstick/Cache/PreparedStickers/`. The disposable media cache has a 512 MiB size target and evicts least-recently-used entries. It stores private media locally; quit Soundstick before deleting this folder in Finder. Clearing it does not delete drafts, existing prepared projects, backups or imported stickers. Existing RC3 exports are not migrated because their original input hashes were not recorded. The first preparation after upgrading is cold. Project copies and backups are not included in the cache limit.

### RC5 — local pack library and independent publishing

My Packs stores separate editable projects in `~/Library/Application Support/Soundstick/PackLibrary.json`. The old `Session.json` is imported once if the library does not exist and is left unchanged. Each project saves its editing state, prepared media paths and per-format publication state. Static and animated packs may be prepared together but publishing never automatically advances to the other format. Select the desired format and publish it when ready.

Deleting or duplicating a project is local only; it does not delete or modify WhatsApp packs. Edits invalidate the selected project's prepared revision, not other projects; unchanged media is reused by the RC4 cache. Previously imported versions stay in WhatsApp. If preparation is abandoned while an import dialog is open, dismiss the dialog first. Existing WhatsApp packs cannot be edited or deleted from this library.

The RC4 Python engine is intentionally byte-for-byte unchanged, including its release identifier, to preserve existing prepared-media cache keys. Diagnostic reports include a separate RC5 application release field.
