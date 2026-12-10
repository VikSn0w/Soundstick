# Third-party notices and distribution review

This source archive contains Soundstick's original Swift/Python/shell sources and original icon, not WhatsApp executables or third-party media-tool binaries. The proposed MIT license applies only to original project files, subject to ownership review. The build uses Apple's system frameworks under Apple's applicable terms. The source expects separately installed tools or a locally supplied runtime. No exact binary dependency audit has been completed.

| Dependency | Upstream license information | Distribution consideration |
|---|---|---|
| CPython | https://docs.python.org/3/license.html | PSF and bundled component notices; audit exact runtime. |
| FFmpeg/FFprobe | https://www.ffmpeg.org/legal.html | LGPL/GPL depending on build configuration; libx264-enabled builds generally require GPL compliance. Nonfree configurations may not be redistributable. Provide all required notices, sources/build information and fulfill applicable conditions. |
| libwebp / cwebp / img2webp | https://github.com/webmproject/libwebp/blob/main/COPYING | Upstream BSD-style license and bundled dependencies; retain required notices. |
| libopus | https://opus-codec.org/ | Verify exact license and bundled FFmpeg configuration. |
| SQLite | https://www.sqlite.org/copyright.html | Verify distribution and linked-runtime components. |
| Apple SDK frameworks | https://developer.apple.com/ | System components; not bundled in source archive. |

Before shipping any self-contained runtime, inventory exact versions, configuration flags, architecture, dynamically linked libraries, transitive licenses, notices and corresponding source obligations. The optional local runtime staging script checks file presence and basic executability only. It does not certify licenses, relocation or signing. This is a preliminary dependency inventory, not legal clearance.
