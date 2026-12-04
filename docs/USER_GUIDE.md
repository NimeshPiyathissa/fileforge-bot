# FileForge — User & Feature Guide

Everything the bot does, screen by screen. Back to the [README](../README.md).

© Nimesh Piyathissa

---

## /start home screen

`/start` shows a home screen with the user's stats (tasks done today, tasks in the queue) and ten buttons: Video Editor, Downloader, Social Media, Google Drive, Bulk Download, Fonts, Settings, My Queue, Help and Bot Status. Each button opens its screen **in the same message**. **⬅️ Back** returns home. On a screen opened from home, Close also returns home instead of deleting the message, so the home screen stays.

## Limits

The same limits apply to everyone. Set them in `.env`:

| Variable | Default | |
|---|---|---|
| `MAX_TASKS_PER_USER` | 20 | tasks in the queue per user |
| `MAX_FILE_SIZE` | 4GB with `PREMIUM_SESSION`, otherwise 2GB | largest file per task |
| `MAX_BULK_LINKS` | 200 | links per bulk job |
| `MAX_PARALLEL_DOWNLOADS` | 3 | bulk "Parallel" mode |
| `MAX_ENCODES` | 1 | encodes running at the same time on the server |
| `MAX_VIDEO_DURATION` | 6h | longest video the editor accepts; Reverse and two-pass compression are allowed for everyone |

On start-up a one-time migration removes old plan / subscription data, the daily-quota counter and stored custom-bot tokens from every user. Running it again changes nothing.


---

## Disk housekeeping

- At every start-up, leftovers of crashed tasks in `DOWNLOAD_DIR` and `TEMP_DIR` are deleted; folders of tasks that
  resume are kept.
- Every 30 minutes, files older than `CLEANUP_MAX_AGE_HOURS` (default 6 hours) that don't belong to a queued or
  running task are deleted. A folder still being written to never counts as old.
- Below `MIN_FREE_DISK_GB` (default 3 GB) free, new tasks are refused with "The server is almost out of disk
  space…", and the owners get a notice at most once an hour. `/status` shows the free space and "new tasks paused".
- With a local Bot API server, the installer adds a `systemd` timer that deletes the files the server downloaded
  more than an hour ago. Its own database files are one folder higher and are never touched.
- On a VPS install, `fileforge clean` frees leftovers immediately and `fileforge doctor` shows what uses the disk.

## Video Editor

You can open the editor in three ways:
- Reply to a video with **/edit**.
- Tap **🎬 Video Editor** under /start.
- Set **File Mode** in /settings → Extra Tools:
  - **Rename** (default) keeps Manual Rename Mode unchanged.
  - **Editor** opens the editor for every video or audio file you send.
  - **Ask** shows a quick card: ✏️ Rename · 🎬 Video Editor · 🎵 Extract Audio · ✂️ Split.

The editor reads the first ~20 MB of the video to show its codec, size, fps, audio and subtitles, so even 4 GB files open straight away. Choose as many tools as you like; each one appears under **Pending edits**. Then tap **▶️ Process Now**. The job goes into the normal queue and progress card. During **Processing** the card shows real ffmpeg progress plus a `Encode: 24.0 fps · 2.15x` line.

**One encode per job.** Every edit that changes pixels or sound goes into one ffmpeg filter graph:
- trim (accurate mode)
- crop / aspect, rotate, resolution
- burned subtitles, text and logo watermarks
- speed, reverse, fades, intro/outro
- audio filters, background music
- compress / convert settings

When no edit needs re-encoding, the job is an instant stream copy (`-c copy`). That covers:
- trim on keyframes, and keep-multiple / remove-range trims (cut and joined as copies)
- metadata-only rotation (`-display_rotation`)
- remove metadata
- remux to another container
- removing tracks or choosing the default track
- adding soft subtitles
- merging videos whose streams match (concat demuxer)
- extracting audio in its original codec

Audio-only edits re-encode only the audio and copy the video. Split, extract audio, GIF/sticker, screenshots and SRT extraction run afterwards on the result.

| Tool | Notes |
|---|---|
| Trim / Cut | `00:01:30-00:05:00` or `90-300`; keep / remove / keep multiple (`0:10-0:50, 2:00-3:00`); Fast (keyframe copy) or Accurate |
| Split | every N minutes (`10m`), at `05:00, 12:30, 40:00`, N equal parts, or ≤ size (`500MB`, uses `-fs`); parts named `Name - Part 01.mp4`, optional album |
| Merge Videos | collect videos (⬆ ⬇ ❌ to reorder), matching streams are concatenated without re-encoding, others are scaled/padded to the first video (fps, 48k stereo); also Video + Audio (replace/mix) and Video + Subtitle |
| Extract Audio | Original (copy) / MP3 / M4A / OPUS / WAV / FLAC, 64–320k, track and time range, title tag and video frame as cover art |
| Text Watermark | your font from /fonts, size % of height, colour, opacity, outline, shadow, box, 9-grid or `x:y`, margin, time window, Static / Moving / Scrolling ticker / Random spot. Saved as your preset; **Auto-apply to every video** in Watermark Tools burns it into every renamed video too |
| Logo Watermark | PNG with transparency, size %, opacity, 9-grid, margin, time window |
| Compress | CRF 20 / 24 / 28 or target size (two-pass), H.264 / H.265, **⚡ Hardware encoding** (NVENC / QSV / AMF, only offered when a test encode succeeds at startup) |
| Convert Format | MP4 / MKV / WEBM / MOV / AVI / MP3 (remux when the codecs fit) |
| Resolution | 2160 → 240 (short side), aspect kept, upscaling only after **Allow upscale** |
| Crop / Aspect | 16:9, 9:16 (Reels/Shorts/Status), 1:1, 4:5 by centre crop, blurred background or black bars; custom `w:h:x:y` |
| Rotate / Flip | 90/180/270°, H/V flip (metadata-only when possible) |
| Speed | 0.25×–4× with chained `atempo`, so the pitch stays the same |
| Audio Tools | mute, volume %, loudness normalize, voice boost, remove track, default track, background music (volume, loop), audio fade |
| Subtitles | add soft SRT/ASS/VTT, burn in (libass + your font, Sinhala shaped correctly), extract to SRT |
| GIF Maker | range, fps, width, palettegen/paletteuse; Video → Telegram sticker (VP9 WEBM, 512 px, ≤3 s) |
| Screenshots | N evenly spaced, at timestamps, every N s; album or one contact sheet |
| Fade In / Out | video and/or audio |
| Reverse | the whole clip is buffered in memory; limited by `MAX_VIDEO_DURATION` |
| Remove Metadata | global, stream and chapter metadata; optional title = filename |
| Intro / Outro | saved clips (per user) joined and scaled to each video |

**Limits.** `MAX_VIDEO_DURATION` caps the video length and `MAX_ENCODES` sets how many encodes run at once. Cancelling a task kills the whole ffmpeg process tree (`taskkill /T /F` on Windows, the process group on Linux). Every value the user types is validated before the command is built, and ffmpeg always gets an argument list, never a shell string.

### /fonts

- **Bot fonts:** the TTF/OTF files in `fonts/`. The repo includes **Noto Sans Sinhala Bold** (SIL Open Font License, `fonts/OFL-NotoSansSinhala.txt`); add your own files next to it.
- **Default font:** the first font in `fonts/` that has Sinhala letters. If there isn't one, Arial Bold (Windows) or DejaVu Sans Bold (Linux).
- **User fonts:** users upload `.ttf`/`.otf` files (max 10 MB, up to 20 each). Each file is checked with fontTools and kept in `FONT_CACHE_DIR/<user id>/`. If that folder is lost, the fonts are fetched again from Telegram.
- **Previews:** a preview card shows "සිංහල අකුරු · Sinhala · ABC abc 123" in the chosen font, with **✅ Use This Font**.

---

## Downloader

Open it with **📥 Downloader** under /start or with `/dl`. You can also just send a message with links: one link goes to the right downloader, several links open the bulk card. Magnet and `.torrent` links keep the original aria2 mirror flow.

- **Direct links:**
  - **Name:** from `Content-Disposition`, otherwise from the URL-decoded path, so `%E0%B7%83…` becomes proper Sinhala text.
  - **Download:** redirects are followed manually and each hop goes through the SSRF guard. Downloads use 8 Range connections and resume a partial file, even after a restart. aria2c is used when it's installed (**Use aria2c: Auto/On/Off**); a single stream is the fallback.
  - **Headers:** add them per link: `URL | Referer: https://… | Origin: https://…`.
- **m3u8 / HLS:**
  - **Quality picker:** one button per variant, e.g. `1080p · 4.2 Mbps · ~650MB` (bandwidth × duration), plus 🎵 Audio only.
  - **Download:** segments download in parallel and are written in order, with per-segment retries. Standard AES-128 is decrypted; separate audio/subtitle renditions are merged; the result is remuxed to MP4 with `-c copy -bsf:a aac_adtstoasc`. The card shows `Segments: n/total`.
  - **DRM:** Widevine / FairPlay / PlayReady / SAMPLE-AES streams are refused with "🔒 This stream is DRM protected and can't be downloaded." Nothing tries to get around DRM.
  - **Fallback:** yt-dlp is used if the built-in downloader fails.
  - **Naming:** `master.m3u8`, `index.m3u8`, `playlist.m3u8`… take the URL-decoded parent folder name, with characters Windows forbids removed.
- **DASH (.mpd):** downloaded through yt-dlp, with a quality picker.
- **Social media** (`/social`):
  - **Engine:** yt-dlp.
  - **Facebook:** HD/SD and audio only.
  - **TikTok:** without the watermark when the source offers that format; photo slideshows are sent as an album with the caption on the first photo, then the post's audio.
  - **Pinterest:** video and image pins (original size); a board link opens a bulk job.
  - **Other:** YouTube, Instagram, X and anything else yt-dlp supports.
  - **Private posts:** content that needs a login gives a clear error unless the owner uploaded a `cookies.txt` for that platform with `/cookies`.
- **Google Drive** (`/gdrive`):
  - **Links:** file, folder, `open?id=`, `uc?id=`, `drive.usercontent` and Docs links all work.
  - **Account:** the Drive API is used with the user's own `token.pickle` (when "Using MY") or the owner's credentials; the bot tries the other account if one fails.
  - **Public files without the API:** downloaded with the large-file confirm step.
  - **Folders:** shown on a selection card (✅ per file, Select All/None, pages); each file keeps its folder path in the caption.
  - **Docs:** exported as PDF / XLSX / PPTX.
  - **Quota:** "download quota exceeded" is explained to the user.
- **Bulk** (`/bulk`, a message with several links, or a `.txt` file):
  - **Links:** duplicates are removed, at most `MAX_BULK_LINKS` per job, and each link becomes its own task. Links of platforms that are turned off are skipped.
  - **Options:** Quality (Best/1080p/720p/480p/Audio only) and Mode (One by one / Parallel up to `MAX_PARALLEL_DOWNLOADS` / Zip all, split if over the size limit).
  - **When it finishes:** a summary card shows `✅ n done · ❌ n failed`, the failed links, and **🔁 Retry Failed**.
- **No questions for links:** the filename comes from the source. That's `Content-Disposition` or the URL-decoded name for direct links, the original name for Drive, the decoded parent folder for m3u8, and the post title or description (first 60 characters, Sinhala kept, else `{platform}_{id}`) for Facebook / TikTok / Pinterest. The task starts straight away. Turn on **Ask Filename For Links** in Downloader Settings to get Manual Rename Mode back for links; it never applies to social posts. Telegram files you send keep Manual Rename Mode exactly as before. **Auto Rename** applies your AutoRename / Movie templates to the source name.
- **Original caption:** Facebook, TikTok and Pinterest posts arrive with the post's own caption (`description`, else `title`), hashtags and emojis kept, nothing added. Longer than 1024 characters, the caption is cut at a word boundary and the rest follows as a reply right under the media. Turn **Original Caption** off to get just the filename. A TG Tools caption template still applies, and `{original_caption}` is available in it. Facebook / TikTok / Pinterest don't ask for a quality either: **Default Quality** decides.
- **Plays like the original:** videos are sent with `send_video`, `supports_streaming`, the real duration, width and height, and a thumbnail, unless the user chose Send As Document. MP4s whose index (moov) is at the end are remuxed with `+faststart` (no re-encode). Social posts and streams always end up as MP4; codecs Telegram can't play inline (VP9, AV1…) are re-encoded to H.264/AAC, and only then. MKV/WEBM from direct links and Drive keep their container.
- **Thumbnail:** the user's `/thumb` first, then the source's own thumbnail (yt-dlp, the Drive `thumbnailLink` at 1280 px, an m3u8 poster), then a frame from 10% of the video (never second 0, near-black frames skipped). It is always JPEG, ≤ 320 px and ≤ 200 KB. Pinterest images are sent as photos.
- **Platforms on/off:** Downloader Settings has a switch per platform (Facebook, TikTok, Pinterest, Google Drive, Direct / m3u8). A platform that is off shows `🚫 {Platform} (Off)` on the menus, and its links get "❌ {Platform} downloads are turned off" with an **⚙️ Open Settings** button. The owner's `/platforms` switches turn a platform off for everyone ("turned off by the admin").

## Settings reference

- **Remove/Replace Words** (simple and regex): one rule per line. `old => new` replaces; `old` on its own removes.
- **AutoRename / Movie Template** variables: `{filename} {ext} {season} {episode} {quality} {year} {title}`. The Movie Template is used when the name contains a year and no episode.
- **Caption** variables: `{filename} {size} {ext} {duration}` (HTML allowed).
- **PDF watermark:** `text | opacity% | center|top|bottom`. Remove Pages: `1,3,5-7`. Split PDF makes 10-page parts.
- **Video tools:** Kept Audio and Kept Subtitles take language codes (`eng, hin`) or track numbers (`0, 2`). Tracks are re-mapped with `-map … -c copy`, so there is no re-encode. Video Speed and Watermark re-encode with libx264.

## Security notes

- `rclone.conf` and `token.pickle` are encrypted with Fernet. Uploads always go through the main bot (and the 2–4 GB account); there is no custom uploader bot, and the migration deletes any stored bot tokens.
- Logs pass through a redaction filter that removes bot tokens, session strings and other secrets.
- Links that resolve to private, loopback or link-local addresses are refused, so the bot can't be used to reach Mongo or the Bot API server.
- Callback data is at most 64 bytes, and settings imports are type-checked against the schema.
- Buttons from old or expired menus answer "This menu has expired, send /start" instead of failing. Buttons that start work ignore a second tap, and two quick replies to one prompt are handled one at a time, so nothing starts twice. Flood waits are slept through on both the Bot API and Pyrofork paths. Temp folders are deleted on success, failure and cancel, retrying while Windows still locks a file.
- **Downloader:** every redirect is checked against the private/loopback guard. Size limits are enforced from `Content-Length` and from the running byte count. Only `Referer`, `Origin` and `User-Agent` headers can be added to a link.
- **Cookies:** `cookies.txt` files are deleted from the chat at once, stored encrypted, written to a temporary file only while yt-dlp runs, and never logged.
- **Editor:** every value is validated and ffmpeg gets an argument list, never a shell string. Watermark text is escaped before it goes into the ASS script, so it can't inject override tags.

---

## Tests

The suite covers:

- the progress formatter
- filename validation and rename rules
- exact-string snapshots of every screen, plus keyboard layouts and colours
- handler flows through a fake Telegram session (`/settings` navigation, value prompts, Flow A → B → task)
- the queue and progress-card lifecycle (split, failure, cancel)
- cloud mode (`USE_LOCAL_BOT_API=false`): mode selection, engine label, and Bot API size limits when Pyrofork is unavailable
- real ffmpeg / PyMuPDF / Pillow processing (skipped if ffmpeg is missing)
- Video Editor:
  - exact ffmpeg argument lists for every tool and for combined jobs (one encode, copy when possible)
  - input parsers
  - menus and callbacks staying within 64 bytes
  - handler flows: `/edit`, stacking edits, value prompts, Process Now, File Mode Rename/Editor/Ask
  - real ffmpeg runs: trim, split, merge, extract audio, Sinhala text and logo watermark, compress, GIF, grid
  - full queue tasks
- Sinhala rendering compared with a known-good reference image, plus a check that rendering with a font that has no Sinhala letters (empty boxes) doesn't match, and that shaping reorders vowel signs
- Downloader:
  - link detection and headers
  - bulk parsing and deduplication
  - Drive link parsing and the public-download confirm page
  - percent-encoded Sinhala folder names
  - m3u8 master/media parsing, the quality picker, DRM detection and AES-128
  - yt-dlp quality choices
  - a real HLS (AES-128) download and a 4-connection Range download from a local server
  - the SSRF guard
