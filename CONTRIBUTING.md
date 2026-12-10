# Contributing

This is an experimental pre-release. Work with synthetic fixtures and a disposable pack. Never upload real sticker databases, media from private chats, client executables, reverse-engineering dumps, recovery journals or credentials. Do not test against another person's account or installation.

Build on macOS 14 or newer with the dependencies in the README. Run:

```sh
python3 -m unittest discover -s Tests -v
bash Scripts/test-pack-library.sh
bash build.sh
```

Include regression tests for changes to media preparation, identity matching, process shutdown or recovery. Database changes must fail closed on uncertainty and preserve the original user's unrelated data. Do not turn synthetic test success into a client compatibility claim. Use small pull requests and explain any changes to persistent formats or cache invalidation.

Report security or data-loss issues privately as described in SECURITY.md. Do not submit a GitHub release or bundled third-party runtime until the release checklist and applicable licensing requirements are satisfied.
