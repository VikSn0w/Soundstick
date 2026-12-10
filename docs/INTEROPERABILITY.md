# How Soundstick works

## Scope and terminology

Soundstick is an independent macOS editor. Its experimental local integration was developed by observing sticker import, inspecting the local sticker schema, and testing original generated media against the installed client. This is an interoperability workaround, not a demonstrated remote security vulnerability. No claim is made about a CVE, security boundary bypass, or official support. The integration operates only on the user's own authorized local installation, with user approval and any necessary macOS permissions.

## Why a second import stage is needed

In the observed client, the third-party pack importer accepts sticker images and emoji metadata, but the tested extra audio fields did not produce sound stickers. Existing native sound stickers were playable. Soundstick therefore imports normal sticker images first, then associates a separately encoded audio asset using the observed local storage model. The installed client handles playback and message transmission; Soundstick does not implement the messaging protocol, access chat records, automatically send messages, patch the executable, or establish a separate web session.

## Architecture

```mermaid
flowchart TD
  A[SwiftUI editor and local pack library] --> B[Python media preparation]
  B --> C[WebP and optional Ogg/Opus]
  B <--> D[Content-addressed prepared-media cache]
  C --> E[Native sticker pack import]
  E --> F[User confirms import in WhatsApp]
  F --> G[Verify pack and sticker identity]
  G --> H{Audio present?}
  H -- No --> L[Complete selected pack]
  H -- Yes --> I[Controlled client shutdown and backup]
  I --> J[Transactional local audio association]
  J --> K[Integrity checks and reopen client]
  K --> L
  J -. recovery journal .-> M[Recovery Center]
```

### Media and pack preparation

The Python engine generates 512 × 512 static or animated WebP and optional Ogg/Opus audio. Its size and duration targets are conservative engineering choices, not a specification of official limits. Static and animated groups are prepared separately, and RC5 publishes only the selected group. Prepared media are cached using source-content hashes, editor settings and encoder identity; cached files are checked against recorded digests before reuse. A fresh pack identifier is generated independently of the cached media.

### Native import and matching

The Swift application uses the existing macOS sticker-pack clipboard integration and opens the installed client's sticker-pack import URL. The user must confirm the import. The engine requires a unique prepared pack name, publisher and identifier (including the observed importer-added suffix), verifies the count, then matches sticker images. It prefers exact bytes, with a decoded static-image comparison or animation-chunk comparison when appropriate. It refuses ambiguous or already-associated records. It never uses the fixed row IDs from the original experiment to locate a user's newly imported stickers.

### Observed local storage model

The following describes the schema relied on by the original engine, not a public API contract. `Sticker.sqlite` contains the sticker record and a separate sound-asset record, with reciprocal links. In the tested schema, these correspond to `ZWACDSTICKER` and `ZWACDSTICKERSOUNDASSET`. Audio metadata includes a digest, relative filename, MIME type, length, duration and an optional waveform. Audio is stored separately from WebP in a local sound-asset directory, with filenames derived from the SHA-256 digest. The observed sound state uses bit 10 (`0x400`) in the sticker flags; unrelated flags are preserved. In the observed schema the audio MIME type is `audio/ogg; codecs=opus` and the digest is stored as 32 binary bytes. These values are compatibility assumptions verified by the engine, not a guarantee of future client behavior. The engine checks required columns, Core Data entity identifiers and the format of existing linked sound assets before proceeding. The full implementation is in [Resources/engine.py](../Resources/engine.py).

No proprietary binaries, decompiled implementations, original databases, or third-party media are needed to understand or build the project. This document deliberately does not reproduce binary dumps or unrelated reverse-engineering material.

### Write and recovery boundaries

Before attaching audio, Soundstick requests normal termination of the local client and checks same-user processes identifiable within the application bundle. It may escalate to SIGTERM/SIGKILL only in the approved workflow. It stops when the process check is inconclusive. This does not guarantee that all external helpers are inactive or that the client cannot restart during the final commit interval.

The engine creates a consistent SQLite backup and a recovery journal before changing verified records. It validates prepared audio, creates the necessary file if absent, associates sound within a transaction, checks SQLite integrity and rechecks process state before commit. Recovery compares observed records and file hashes with journal entries, rather than blindly repeating a write after an interrupted operation. Targeted rollback refuses changed or ambiguous records and retains backup and audio files; it cannot retract sent messages. See [README](../README.md) and [SECURITY](../SECURITY.md).

## Evidence and limits

The original manually constructed static audio sticker was reported by the project tester to play in the native Mac client and on a receiving iPhone. The subsequent v0.1.1 application was reported working after the image-matching hotfix. Exact WhatsApp build numbers were not recorded for these observations. RC5's local library, selected-pack publication and complete UI workflow must still pass real-Mac acceptance testing. The synthetic tests do not establish that WhatsApp will accept every asset or that the integration is safe on future versions.

This is an undocumented integration. It may stop working, conflict with third-party terms, or cause local data loss. It does not establish a right to use any third-party service. See the [disclaimer](../DISCLAIMER.md), [compatibility matrix](COMPATIBILITY.md), and [release checklist](../RELEASE_CHECKLIST.md).
