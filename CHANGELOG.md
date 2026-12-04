# Changelog

All notable changes to FileForge are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.0.0] - 2026-12-04

The first public release. FileForge is free for everyone: no plans, payments or subscriptions.

### Added

#### Rename
- Rename any file sent or forwarded to the bot, up to **4 GB** (2 GB without a Telegram Premium upload account).
- Manual Rename Mode with a 120-second prompt; Sinhala and other Unicode filenames are kept intact on every path.
- AutoRename and Movie templates (`{filename} {ext} {season} {episode} {quality} {year} {title}`), Remove/Replace
  words (plain and regex), prefix/suffix, extension filters.
- Custom thumbnail (`/thumb`), caption templates (`{filename} {size} {ext} {duration} {original_caption}`),
  Send as Video / Document, split size up to 4 GB.
- Uploads to Telegram, Google Drive (service account, OAuth `token.pickle` / `token.json`) or any rclone remote,
  per user.
- PDF tools (merge, split, watermark, remove pages), image tools, `/mediainfo` Telegraph reports, sample video,
  screenshots, intro subtitles/audio and metadata editing.
- Persistent queue with a live progress card (12-cell bar, speed, ETA, cancel deep link), `/list`, `/clearall`,
  resume after restart.

#### Video Editor — 20 tools, one encode per job
- Trim / Cut, Split, Merge Videos, Extract Audio, Text Watermark, Logo Watermark, Compress (CRF, two-pass target
  size, hardware encoders when a test encode succeeds), Convert Format, Resolution, Crop / Aspect (incl. 9:16 with
  blurred background), Rotate / Flip, Speed, Audio Tools (mute, volume, loudness normalize, voice boost, background
  music, track selection), Subtitles (soft, burned with libass, extract), GIF Maker and Telegram stickers,
  Screenshots, Fade In / Out, Reverse, Remove Metadata, Intro / Outro.
- Stack any number of edits and process once: every pixel/sound edit goes into a single ffmpeg filter graph;
  stream copy whenever nothing needs re-encoding.
- Real ffmpeg progress on the card (`Encode: fps · speed`), process-tree cancel on Linux and Windows.

#### Fonts & Sinhala text
- `/fonts`: bundled Noto Sans Sinhala Bold, user uploads (TTF/OTF, validated with fontTools), preview cards.
- Correctly shaped Sinhala/Tamil watermarks and burned subtitles (libass + HarfBuzz, or Pillow + libraqm),
  verified against a reference render in the test suite.

#### Downloader
- Direct links: 8-connection Range downloads with resume, optional aria2c, per-link `Referer` / `Origin` headers,
  filenames from `Content-Disposition` or the URL-decoded path.
- m3u8 / HLS: quality picker with size estimates, parallel segments, AES-128, separate audio/subtitle renditions,
  remux to MP4; DASH (`.mpd`) through yt-dlp. DRM-protected streams are refused, never circumvented.
- Facebook, TikTok (no watermark when offered, photo slideshows as albums + audio) and Pinterest (videos and
  original-size images) — with the post's **original caption** (long captions continue in a reply) and
  **original thumbnail**; no questions asked.
- Google Drive: files, folders (selection card), Docs export (PDF/XLSX/PPTX), public files without the API,
  Drive thumbnails.
- Bulk: up to `MAX_BULK_LINKS` links or a `.txt`, one by one / parallel / zip, summary card with Retry Failed.
- Videos arrive "as uploaded": `supports_streaming`, real duration/size, `+faststart` remux, re-encode only for
  codecs Telegram can't play, black-frame-free automatic thumbnails.
- Per-user platform switches and the owner's global `/platforms` switches; owner `cookies.txt` per platform
  (stored encrypted), `/update_ytdlp`.

#### Bot experience
- `/start` home screen with live stats and ten buttons; every screen opens in place with ⬅️ Back.
- Coloured inline buttons, expired-menu answers, double-tap protection, flood-wait handling.
- Same limits for everyone from `.env`: `MAX_TASKS_PER_USER`, `MAX_FILE_SIZE`, `MAX_BULK_LINKS`,
  `MAX_PARALLEL_DOWNLOADS`, `MAX_ENCODES`, `MAX_VIDEO_DURATION`.
- Owner tools: `/broadcast`, `/stats`, `/ban`, `/unban`, `/restart`, `/logs`, `/platforms`, `/cookies`,
  `/update_ytdlp`.

#### Install & operations
- **One-command VPS installer** (`install.sh`) for Ubuntu 20.04/22.04/24.04 and Debian 11/12 (x86_64, arm64):
  pre-flight checks, ffmpeg with libass, Python 3.11+, optional local Bot API server and MongoDB, interactive and
  validated configuration, systemd service, logrotate and a health check.
- `fileforge` management command: start/stop/restart/status, logs, update with automatic rollback, config,
  backup/restore, doctor, version, uninstall.
- Windows launcher (`run.bat`) using the cloud Bot API + Pyrofork; Docker Compose with a local Bot API server.
- Idempotent start-up migrations (`python -m bot.db.migrations`).
- CI: ruff, the full pytest suite on Python 3.11 and 3.12 with ffmpeg, shellcheck, and installer runs in clean
  Ubuntu/Debian containers.

### Security
- Fernet encryption for stored `rclone.conf`, Google tokens and cookies; log redaction of tokens and sessions.
- SSRF guard on every download redirect; restricted unpickler for user `token.pickle` uploads.
- `.env` written with mode 600 for a dedicated `fileforge` service user; code stays owned by root.

[Unreleased]: https://github.com/NimeshPiyathissa/fileforge-bot/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/NimeshPiyathissa/fileforge-bot/releases/tag/v1.0.0
