# Security Policy

ASCII Video Studio opens video and image files you give it and decodes them with a bundled ffmpeg, so reports about
media handling, path handling, preset/JSON parsing, the build/CI supply chain or dependencies are welcome.

## Supported versions

Only the latest release receives security fixes.

| Version | Supported |
| ------- | --------- |
| latest release (see [Releases](https://github.com/t91a60/ascii-video-studio/releases)) | ✅ |
| older releases | ❌ |

## Reporting a vulnerability

**Please do not open a public issue for a security problem.**

Use GitHub's private vulnerability reporting:
**[Report a vulnerability](https://github.com/t91a60/ascii-video-studio/security/advisories/new)**
(repository → *Security* tab → *Report a vulnerability*).

Please include what you found, how to reproduce it (a minimal file or command line helps), the affected version and
platform, and the impact you expect. If a crafted media file is involved, describe it rather than attaching malware.

What to expect (best effort, this is a one-person project):

- an acknowledgement within about 7 days,
- a fix or a mitigation plan as soon as it is understood, coordinated with you before anything is published,
- credit in the advisory and the changelog if you want it.

## Scope and design notes

- The tool is local-only: no network code. ffmpeg is run with a forced demuxer, `-protocol_whitelist file`, an argument
  list and no shell.
- Dependencies are installed from hash-locked files (`pip --require-hashes`); GitHub Actions are pinned to commit SHAs.
- Out of scope: issues that need an already-compromised machine, and vulnerabilities in third-party packages that are
  already tracked upstream (Dependabot watches them) unless this project is uniquely affected.
