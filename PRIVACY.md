# Privacy

Soundstick processes selected image, video and audio files locally. It uses the microphone only for user-initiated recording. It has no telemetry, account system, advertising SDK or external media-processing service. It writes editing sessions, generated media, optional recordings, backup databases and rollback journals under the user's local Application Support folder. A database backup contains private sticker data; do not upload it or share it in bug reports. Source media remain referenced by file path. Full Disk Access, if required by macOS, is granted by the user; Soundstick does not change system security settings.

Publishing writes a temporary sticker-pack payload to the system clipboard and opens the installed WhatsApp application. WhatsApp handles import, message sending and any network transfer under its own policies. Soundstick does not automatically send a message. The app may stop/reopen WhatsApp only as part of a confirmed publish/rollback flow. Local diagnostic export includes app/system versions, tool availability, schema status, and bounded operation summaries, not raw errors, paths, hashes, media or chat contents. Review exported reports before sharing. No files are uploaded by the app. A separate opt-in developer notarization script uploads the built app to Apple, not user data.

Users can remove drafts or app data through Finder after quitting Soundstick; retaining private backups is recommended until recovery is no longer needed. Removing Soundstick files does not remove imported stickers from WhatsApp.

Prepared media are cached locally (WebP, PNG, Ogg, WAV and optional MP4 previews), keyed by source content and editing settings. The cache is separate from project and backup files; it may be deleted after quitting the app. No cached media are transmitted by Soundstick.

Local pack library: `PackLibrary.json` stores editable projects, source paths and preparation/publication state on this Mac. The prior `Session.json` is preserved on migration. Do not share either session file. Deleting a project does not remove original media, prepared media, backups or imported WhatsApp stickers.
