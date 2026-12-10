# Private release checklist — v0.4.0 RC5

Do not publish to GitHub or distribute a release until the required acceptance gates are complete. Keep the known-working v0.1.1 and v0.3.2 builds and private backups.

## RC2 implementation and isolated validation

- [x] One-button publishing orchestration with native user confirmation, automatic grouping, bounded wait, pause, explicit retry, verified attach and reopen.
- [x] RC1 process shutdown and transaction checks preserved; no sudo; unidentified processes block writes.
- [x] Read-only journal inspection and resume after confirmed commit; targeted rollback retained.
- [x] Setup/dependency checks, installed WhatsApp version display, privacy settings link, redacted diagnostic export.
- [x] Original application icon, local staged build, optional runtime staging and Developer ID/notarization scripts.
- [x] Private source archive with notices, disclaimer, privacy/security docs, proposed MIT license and CI configuration.
- [x] 43 automated engine and simulated lifecycle tests passed on Linux; Swift parser and shell syntax checks.
- [ ] Full macOS build/type-check and CI run. Parser success is not a full build.

## Real Mac — mandatory acceptance gates

- [ ] Quit the previous Soundstick, build RC5, record macOS and WhatsApp version/architecture. Verify app icon, initial setup, denied then granted folder permissions, missing dependency messages.
- [ ] Publish a disposable static sound sticker. Verify native confirmation, automatic quit, actual process absence, backup and successful reopen. Send to self and play on Mac and iPhone.
- [ ] Repeat for animated sticker with sound on both clients; verify time sync and visual quality.
- [ ] Publish a silent video and a mixed static/animated project, including a one-sticker pack. Publish only one selected format; check that the other is not imported. Switch to the other format and publish separately.
- [ ] Cancel native import, pause waiting, resume after confirmation, test timeout/retry and duplicate imports. Verify no wrong sticker gets sound.
- [ ] Exercise graceful termination and, only on a disposable setup without important unsent work, controlled forced termination. Confirm process checks, error on unknown process and no unsafe concurrent writes.
- [ ] Close Soundstick during the confirmation wait, relaunch and resume. Simulate journal finalization failure with isolated fixtures rather than deliberately interrupting the live database.
- [ ] Scan recovery center, select exact applied journal, roll back a disposable pack. Confirm that newer changes are not overwritten and already sent messages remain unaffected.
- [ ] Export diagnostics; inspect JSON for absence of private data. Confirm no secrets/media/DBs included in issue templates or build output.
- [ ] Validate on clean macOS 14+ installations on each architecture claimed; record supported versions in a compatibility matrix.

## Distribution / public repository gates

- [ ] Review legal implications of the local database integration and applicable third-party terms with appropriate counsel; confirm rights to license the original code and dependency obligations.
- [ ] Decide source-only versus binary release. For bundled runtime, obtain vetted redistributable builds with complete license notices and source obligations; test runtime relocation on a clean Mac and review nested code signing. Optional staging is not a complete runtime distribution.
- [ ] Developer ID certificate and notarization: sign hardened app, submit explicitly, staple, assess and test fresh download under default Gatekeeper. Never include secrets.
- [ ] Complete dependency audit for exact binary configurations; review FFmpeg GPL/nonfree flags and all transitive libraries.
- [ ] Record verified WhatsApp/macOS versions; do not mark untested versions as supported.
- [ ] Inspect archive and actual Git history for user paths, private media, logs, DBs, proprietary binaries, secrets. No release from a dirty repository.
- [ ] Produce screenshots using synthetic media, review issue templates and release notes; confirm accessibility and first-launch instructions.
- [ ] Obtain explicit release approval. No push, publication, notarization submission or release has been performed during this preparation.

- [ ] Prepare an unchanged pack twice, then change one sticker; verify the cache counts, media content, new pack ID and correct sound after import.

- [ ] Create two local packs, rename, duplicate and delete one; restart and verify the other remains intact.
- [ ] Migrate an RC4 session and check that Session.json is unchanged.
- [ ] Switch formats after one is published; verify the independent state survives restart.

## Repository preparation validation (RC5)

- [x] Re-ran 53 isolated Python tests and 13 Swift pack-library checks.
- [x] Swift parser and individual shell syntax checks.
- [x] Confirmed application source and Python engine are byte-identical to the RC5 archive.
- [ ] Investigate Python 3.13 ResourceWarning messages for unclosed SQLite connections in tests; fix or document their scope.
- [ ] Full macOS CI run, real-client acceptance tests, and review of third-party terms before changing visibility to public.
