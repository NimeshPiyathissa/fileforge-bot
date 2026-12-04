<div align="center">

<img src="assets/banner.png" alt="FileForge — Rename · Edit · Download — a free Telegram bot" width="100%">

# FileForge

**Rename · Edit · Download — a free Telegram bot**

Rename any file, edit videos with 20 one-tap tools, and download from direct links, m3u8, Facebook, TikTok,
Pinterest and Google Drive — up to **4 GB**, with correct Sinhala text.

[![CI](https://github.com/NimeshPiyathissa/fileforge-bot/actions/workflows/ci.yml/badge.svg)](https://github.com/NimeshPiyathissa/fileforge-bot/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/NimeshPiyathissa/fileforge-bot?color=7c5cff&label=release)](https://github.com/NimeshPiyathissa/fileforge-bot/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-22c55e)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776ab?logo=python&logoColor=white)](https://www.python.org/)
[![Platforms](https://img.shields.io/badge/platforms-Linux%20%7C%20Windows-0ea5e9)](#requirements)
[![100% free](https://img.shields.io/badge/100%25-free-3cc8f0)](#features)

[Features](#features) · [Quick install](#quick-install) · [Configuration](#configuration) ·
[Commands](#commands) · [Management CLI](#management-cli) · [FAQ](#faq)

</div>

---

## 🎬 See it in action

[![FileForge demo](assets/fileforge-preview.gif)](assets/fileforge-promo.mp4)

<!--
  INLINE VIDEO PLAYER: edit this README on github.com, drag assets/fileforge-promo.mp4 from your computer into
  the editor, wait for the upload, and GitHub inserts a link like
  https://github.com/user-attachments/assets/xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
  Put that link on its own line directly below this comment (with an empty line above and below it) and commit.
  GitHub then shows a playable video here. The GIF above can stay as a fallback or be removed.
-->

<sub>▶ Click the preview for the full 36-second video.</sub>

---

<a id="features"></a>

## ✨ Features

<table>
<tr>
<td width="50%" valign="top">

### ✏️ Rename
- Send or forward any file, type a new name — done
- Sinhala & every Unicode name kept intact
- AutoRename / Movie templates, remove & replace words
- Custom thumbnail and caption templates
- Upload to **Telegram**, **Google Drive** or any **rclone** remote
- PDF tools, `/mediainfo`, screenshots, sample video

</td>
<td width="50%" valign="top">

### 🎬 Video Editor — 20 tools
Trim / Cut · Split · Merge · Extract Audio · Text Watermark · Logo Watermark ·
Compress · Convert · Resolution · Crop 9:16 / Aspect · Rotate / Flip · Speed ·
Audio Tools · Subtitles · GIF & Sticker · Screenshots · Fade · Reverse ·
Remove Metadata · Intro / Outro

Stack edits, tap **Process Now** — one encode, no quality lost twice.

</td>
</tr>
<tr>
<td valign="top">

### 📥 Downloader
- **Direct links** — 8 connections, resume, custom headers
- **m3u8 / HLS** — quality picker with size estimates, AES-128
- **DASH** (`.mpd`) through yt-dlp
- Filenames from the source, no questions asked
- DRM-protected streams are refused, never bypassed

</td>
<td valign="top">

### 📱 Social media
- **Facebook**, **TikTok** (no watermark when offered), **Pinterest**
- The post's **original caption** — long captions continue in a reply
- The post's **original thumbnail**, plays inline like the original
- TikTok photo slideshows → album + audio

</td>
</tr>
<tr>
<td valign="top">

### ☁️ Google Drive & 📦 Bulk
- Drive files, folders (selection card) and Docs export
- Bulk: hundreds of links or a `.txt` — one by one, parallel or one zip
- Summary card with **🔁 Retry Failed**

</td>
<td valign="top">

### 🔤 Fonts & Sinhala text
- Correctly shaped Sinhala / Tamil watermarks and subtitles
- Bundled Noto Sans Sinhala, upload your own TTF/OTF
- Preview card before you pick a font

</td>
</tr>
<tr>
<td valign="top">

### 🎚️ Platform on/off
- Every user can switch Facebook / TikTok / Pinterest / Drive / Direct off
- The owner's `/platforms` switches turn one off for everyone

</td>
<td valign="top">

### 🚀 Up to 4 GB
- Pyrofork (MTProto) moves every file with a live progress card
- A Telegram Premium account (`PREMIUM_SESSION`) lifts uploads from 2 GB to **4 GB**
- **100% free** — the same limits for everyone, set in `.env`

</td>
</tr>
</table>

Every screen, button and tool is described in the **[User & Feature Guide](docs/USER_GUIDE.md)**.

---

<a id="quick-install"></a>

## ⚡ Quick install (VPS)

On a fresh **Ubuntu 20.04 / 22.04 / 24.04** or **Debian 12** server (x86_64 or arm64):

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/NimeshPiyathissa/fileforge-bot/main/install.sh)
```

The installer checks the server, installs everything (ffmpeg with libass, Python 3.12, rclone, fonts…), asks for
your settings, validates them live, creates a `systemd` service and waits until the bot answers. Re-running it is
safe: it offers **Update / Reinstall / Cancel**. From a clone: `sudo bash install.sh` (`--help` lists every option).

<details>
<summary><b>What the installer asks you</b></summary>

| Question | Where to get it | Checked |
|---|---|---|
| Repository, branch, install directory | Press Enter for this repo, `main`, `/opt/fileforge` | — |
| Local Telegram Bot API server? | Optional — **No** is recommended (Docker or build from source otherwise) | port 8081 free |
| `BOT_TOKEN` (hidden) | [@BotFather](https://t.me/BotFather) → `/newbot` | live `getMe`, shows **@username** to confirm |
| `API_ID` / `API_HASH` (hidden) | [my.telegram.org](https://my.telegram.org) → API development tools | numeric / 32 hex |
| `OWNER_ID` | Send `/start` to [@userinfobot](https://t.me/userinfobot) | numeric |
| Database | **Atlas URI** (hidden) or **local MongoDB** (Docker / official repo) | live ping, explains the IP access list |
| `DUMP_CHANNEL` (optional) | A channel id starting with `-100` | bot must be an admin (`getChatMember`) |
| `PREMIUM_SESSION` (optional) | Paste / **generate now** (log in on the spot) / skip | sets `MAX_FILE_SIZE` to 4GB or 2GB |
| `DEFAULT_UPLOAD` | Telegram (default), Gdrive API or Rclone | — |
| Customise limits? | Enter keeps the defaults | numbers |
| Optional extras | Drive credentials, `rclone.conf`, force-subscribe and log channels | file exists, id format |
| `ENCRYPTION_KEY` | Generated for you (or reuse your old one when moving a bot) | Fernet key |

Then it shows a **summary with secrets masked** and asks *Save and continue?* The `.env` is written with mode `600`
for the dedicated `fileforge` user.

</details>

<details>
<summary><b>Unattended install (automation)</b></summary>

```bash
sudo BOT_TOKEN=123456:ABC… API_ID=12345 API_HASH=0123…cdef OWNER_IDS=111111111 \
     MONGO_URI='mongodb+srv://user:pass@cluster0.xxxx.mongodb.net/' \
     bash install.sh --non-interactive
# or keep the values in a file:
sudo bash install.sh --non-interactive --env-file ./fileforge.env
```

Other flags: `--bot-api none|docker|source`, `--mongo docker|apt`, `--swap yes|no`, `--logout`,
`--skip-telegram-check`, `--no-start`, `--dir`, `--branch`, `--existing update|reinstall|cancel`.

</details>

> [!WARNING]
> **One token, one place.** Stop the bot everywhere else (for example `run.bat` on your PC) before starting it on
> the VPS — two copies of the same token make Telegram answer `Conflict: terminated by other getUpdates`.

---

<a id="requirements"></a>

## 📋 Requirements

| | Minimum | Recommended |
|---|---|---|
| OS | Ubuntu 20.04+, Debian 12 (x86_64 / arm64) · Windows 10/11 with `run.bat` | Ubuntu 24.04 |
| CPU | 1 vCPU | 2+ vCPU for video editing |
| RAM | 1 GB (the installer offers a 2 GB swap file) | 2 GB+ |
| Disk | 10 GB free | 20 GB+ for 4 GB files (download + output) |

**You need first:**

1. A **bot token** from [@BotFather](https://t.me/BotFather).
2. **API ID / API hash** from [my.telegram.org](https://my.telegram.org) → *API development tools*.
3. **MongoDB** — a free [MongoDB Atlas](https://www.mongodb.com/cloud/atlas/register) M0 cluster, or let the
   installer set up a local one.
4. *Optional:* a **Telegram Premium** account for 2–4 GB uploads, plus a channel where it and the bot are admins.

---

## 🛠️ Manual install

<details>
<summary><b>🐧 Linux (without the installer)</b></summary>

```bash
sudo apt install -y git python3 python3-venv ffmpeg mediainfo aria2 p7zip-full fonts-noto-core libraqm0
git clone https://github.com/NimeshPiyathissa/fileforge-bot.git && cd fileforge-bot
python3 -m venv .venv && . .venv/bin/activate      # Python 3.12+ (or a current 3.11; Debian 12's 3.11.2 is too old)
pip install -r requirements.txt
cp .env.example .env && nano .env                  # BOT_TOKEN, API_ID, API_HASH, OWNER_IDS, MONGO_URI
python -m bot
```

`MONGO_URI=memory:// python -m bot` runs with an in-memory database for a quick try (data is lost on exit).

</details>

<details>
<summary><b>🪟 Windows (<code>run.bat</code>)</b></summary>

1. Install **Python 3.12** (tick *Add python.exe to PATH*) and ffmpeg: `winget install --id Gyan.FFmpeg -e`.
2. Download or clone this repository, double-click **`run.bat`**. On the first run it creates `.env` and opens it
   in Notepad — fill in `BOT_TOKEN`, `API_ID`, `API_HASH`, `OWNER_IDS`, `MONGO_URI` and run it again.
3. `run.bat` creates the virtual environment, installs the requirements, checks your tools and starts the bot;
   the owner's `/restart` restarts it.

Full guide (rclone, aria2, MediaInfo, Sinhala shaping on Windows): **[docs/WINDOWS.md](docs/WINDOWS.md)**.

</details>

<details>
<summary><b>🐳 Docker Compose (with a local Bot API server)</b></summary>

```bash
git clone https://github.com/NimeshPiyathissa/fileforge-bot.git && cd fileforge-bot
cp .env.example .env                              # fill it in
mkdir -p data/downloads data/sessions data/logs data/font_cache config
sudo chown -R 1000:1000 data
docker compose up -d --build && docker compose logs -f bot
```

This starts the local Telegram Bot API server, MongoDB 7 and the bot. Details and the one-time `logOut`:
**[docs/DOCKER.md](docs/DOCKER.md)**.

</details>

---

<a id="configuration"></a>

## ⚙️ Configuration

All settings live in `.env` (template: [`.env.example`](.env.example)). After the installer, change them with
`fileforge config` (all) or `fileforge config BOT_TOKEN` (one).

<details open>
<summary><b>Telegram</b></summary>

| Variable | Required | Default | Description |
|---|:---:|---|---|
| `BOT_TOKEN` | ✅ | — | Token from @BotFather |
| `API_ID` | ✅ | — | From my.telegram.org |
| `API_HASH` | ✅ | — | From my.telegram.org |
| `OWNER_IDS` | ✅ | — | Owner user ids, comma or space separated |
| `USE_LOCAL_BOT_API` | | `false` | `true` = use a local Telegram Bot API server |
| `BOT_API_URL` | | — | Local server URL, e.g. `http://127.0.0.1:8081` |
| `BOT_API_STAT_URL` | | — | Local server stats page (for the *Engine* label) |
| `TDLIB_VERSION` | | auto | Version shown as `Engine: TDLib v…` |
| `PREMIUM_SESSION` | | — | Pyrofork session of a Telegram Premium account — 2–4 GB uploads |
| `DUMP_CHANNEL` | | — | `-100…` channel used for 4 GB uploads (bot + account are admins) |
| `LOG_CHANNEL` | | — | Errors are posted here |
| `FSUB_CHANNEL` | | — | Force-subscribe channel (`@name` or `-100…`) |
| `PRIVACY_CONTACT` | | — | Contact shown in `/privacy` |

</details>

<details>
<summary><b>Storage & security</b></summary>

| Variable | Required | Default | Description |
|---|:---:|---|---|
| `MONGO_URI` | ✅ | `mongodb://localhost:27017` | MongoDB / Atlas URI; `memory://` for a quick test |
| `MONGO_DB` | | `file_rename_bot` | Database name (kept for existing installs) |
| `REDIS_URL` | | — | Optional Redis for rate limiting |
| `ENCRYPTION_KEY` | recommended | derived from `BOT_TOKEN` | Fernet key for stored `rclone.conf`, Drive tokens, cookies |
| `DOWNLOAD_DIR` | | `downloads` | Working folder for tasks |
| `SESSION_DIR` | | `sessions` | Pyrofork session files |
| `LOG_FILE` | | `logs/bot.log` | Rotates itself at 5 MB |
| `TEMP_DIR` | | `temp` | Temporary files (fonts, cookies, previews); cleaned like `DOWNLOAD_DIR` |

</details>

<details>
<summary><b>Uploads</b></summary>

| Variable | Required | Default | Description |
|---|:---:|---|---|
| `DEFAULT_UPLOAD` | | `Telegram` | `Telegram`, `Gdrive API` or `Rclone` for new users |
| `GDRIVE_CREDENTIALS` | | — | Owner service-account `.json` or `token.pickle` / `token.json` |
| `GDRIVE_FOLDER_ID` | | — | Drive folder for uploads |
| `GDRIVE_INDEX_URL` | | — | Adds an "⚡ Index Link" button |
| `RCLONE_CONFIG` | | — | Owner `rclone.conf` path |
| `RCLONE_REMOTE` / `RCLONE_PATH` | | — | Remote name and folder |

</details>

<details>
<summary><b>Limits (the same for everyone)</b></summary>

| Variable | Required | Default | Description |
|---|:---:|---|---|
| `MAX_FILE_SIZE` | | 4GB with `PREMIUM_SESSION`, else 2GB | Largest file per task |
| `MAX_TASKS_PER_USER` | | `20` | Tasks per user in the queue |
| `MAX_BULK_LINKS` | | `200` | Links per bulk job |
| `MAX_PARALLEL_DOWNLOADS` | | `3` | Bulk "Parallel" mode |
| `MAX_ENCODES` | | `1` | Encodes at the same time on the server |
| `MAX_VIDEO_DURATION` | | `6h` | Longest video the editor accepts |
| `GLOBAL_CONCURRENCY` | | `4` | Tasks running at once for all users |
| `RESUME_TASKS` | | `true` | Re-queue unfinished tasks after a restart |
| `RATE_LIMIT_PER_MINUTE` | | `40` | Messages per user per minute |
| `PROGRESS_INTERVAL` | | `3` | Seconds between progress-card edits |
| `BOT_VERSION` | | `1.0.1` | Shown in `/status` |

</details>

<details open>
<summary><b>Disk housekeeping</b></summary>

| Variable | Required | Default | Description |
|---|:---:|---|---|
| `CLEANUP_MAX_AGE_HOURS` | | `6` | Every 30 minutes, files in `DOWNLOAD_DIR` / `TEMP_DIR` older than this that no queued or running task needs are deleted |
| `MIN_FREE_DISK_GB` | | `3` | Below this much free space new tasks are refused and the owners get a notice (`0` = off) |

Leftovers of crashed tasks are also deleted at every start-up (folders of tasks that resume are kept). With a local Bot API server, a `systemd` timer deletes the files it downloaded more than an hour ago.

</details>

<details>
<summary><b>Tools & fonts</b></summary>

| Variable | Required | Default | Description |
|---|:---:|---|---|
| `FFMPEG_BIN` / `FFPROBE_BIN` | | `ffmpeg` / `ffprobe` | Names on `PATH` or full paths |
| `MEDIAINFO_BIN` / `ARIA2C_BIN` / `RCLONE_BIN` | | `mediainfo` / `aria2c` / `rclone` | Optional tools |
| `FONT_PATH` | | DejaVu Sans Bold / Arial Bold | Fallback watermark font |
| `FONTS_DIR` | | `fonts` | Bot fonts (Noto Sans Sinhala Bold is bundled) |
| `FONT_CACHE_DIR` | | `font_cache` | Fonts uploaded by users |

</details>

---

<a id="commands"></a>

## 💬 Commands

| Command | Description |
|---|---|
| `/start` | Home screen with your stats and ten buttons |
| `/edit` | Video Editor (reply to a video) |
| `/dl [link]` | Download any direct link or m3u8 |
| `/social [link]` | Facebook, TikTok, Pinterest downloader |
| `/gdrive [link]` | Google Drive downloader (files, folders, Docs) |
| `/bulk [links]` | Bulk download many links (or send a `.txt`) |
| `/fonts` | Manage watermark fonts |
| `/settings` | User settings |
| `/list` | View and manage files in the queue |
| `/clearall` | Use if the bot is not accepting files — cancels your tasks and waiting prompts |
| `/status`, `/s` | Bot status and the limits |
| `/mediainfo` | Reply to a file for a media-info report |
| `/thumb` | Reply to a photo to save it as your thumbnail |
| `/features` | Bot features |
| `/help` | Short guide, one section per feature |
| `/privacy` | Privacy policy |

<details>
<summary><b>Owner-only commands</b></summary>

| Command | Description |
|---|---|
| `/broadcast` | Reply to a message to send it to every user |
| `/stats` | Users, banned, active tasks, tasks done today |
| `/ban id` · `/unban id` | Block or unblock a user |
| `/platforms` | Turn Facebook / TikTok / Pinterest / Google Drive / Direct-m3u8 off for everyone |
| `/cookies` | Upload a per-platform `cookies.txt` for yt-dlp (stored encrypted, deleted from the chat) |
| `/update_ytdlp` | Upgrade yt-dlp in place (then `/restart`) |
| `/restart` | Restart the bot |
| `/logs` | Send the log file |

</details>

---

<a id="management-cli"></a>

## 🖥️ Management CLI

The installer adds the `fileforge` command:

| Command | What it does |
|---|---|
| `fileforge start` · `stop` · `restart` · `status` | Control the service (start/restart wait for "Run polling") |
| `fileforge logs [-f]` | Last 200 lines, or follow live |
| `fileforge update` | Back up, `git pull`, `pip install -r`, migrations, restart — **rolls back** if anything fails |
| `fileforge config [KEY]` | Re-run the settings questions for all values or one key |
| `fileforge backup` | `.env`, sessions, tokens and fonts → `/opt/fileforge-backups/fileforge-<date>.tar.gz` |
| `fileforge restore <file>` | Restore a backup (makes a safety backup first) |
| `fileforge clean` | Deletes leftover downloads/temp files now (queued and running tasks are kept) and shows the space freed |
| `fileforge doctor` | Checks ffmpeg/libass, MongoDB, the token, disk usage, memory and the service |
| `fileforge version` | FileForge, Python, yt-dlp, aiogram and ffmpeg versions |
| `fileforge uninstall` | Removes everything after confirmation, optionally keeping a backup |

---

## 🔄 Updating, backup & uninstall

```bash
fileforge update          # also updates yt-dlp; on failure the previous version is restored automatically
fileforge clean           # delete leftover files now and show the space freed
fileforge backup          # before big changes; the archive holds secrets — keep it private
fileforge uninstall       # asks first; system packages (ffmpeg, Python, Docker) stay installed
```

The database is not part of `fileforge backup`: Atlas has its own backups; a local MongoDB keeps its data in
`/var/lib/fileforge-mongo` (Docker) or `/var/lib/mongodb`. Docker users update with
`git pull && docker compose up -d --build`; Windows users replace the files and run `run.bat`.

---

<a id="faq"></a>

## 🩺 Troubleshooting / FAQ

Start with **`fileforge doctor`** — it checks most of these for you.

<details>
<summary><b>"Conflict: terminated by other getUpdates request"</b></summary>

The same `BOT_TOKEN` is running twice — usually `run.bat` on your PC plus the VPS, or two VPS installs. Stop one
of them. If you can't find the other copy, revoke the token in @BotFather (`/revoke`) and set the new one with
`fileforge config BOT_TOKEN`.
</details>

<details>
<summary><b>MongoDB: <code>ServerSelectionTimeoutError</code> / SSL handshake failed</b></summary>

MongoDB Atlas only accepts connections from allowed IP addresses. In Atlas open **Security → Network Access → Add
IP Address** and add your VPS's public IP (`curl -4 ifconfig.me`). Also check the database user's password — special
characters must be URL-encoded in the URI (`@` → `%40`). Then `fileforge restart`.
</details>

<details>
<summary><b>Sinhala text shows boxes (tofu) or the vowel signs are in the wrong place</b></summary>

The font has no Sinhala letters, or ffmpeg lacks libass. Pick a Sinhala font in `/fonts` (Noto Sans Sinhala Bold is
bundled) and run `fileforge doctor` — it must show *ffmpeg … with libass*. The installer installs a static ffmpeg
build with libass + HarfBuzz when the distro's ffmpeg is too old. ffmpeg's own `drawtext` can't shape Sinhala; the
bot never uses it for that.
</details>

<details>
<summary><b>Local Bot API server: <code>logOut</code> and the 10-minute wait</b></summary>

A bot served by your own Bot API server must first be logged out of `api.telegram.org` (the installer does this
once, after asking). After a `logOut` Telegram refuses that bot on the cloud API for **10 minutes**. To go back to
the cloud API, call `logOut` on your local server or wait 10 minutes, then set `USE_LOCAL_BOT_API=false`.
</details>

<details>
<summary><b>Files over 2 GB fail, or the bot says the limit is 2 GB</b></summary>

Bots can upload at most 2 GB. For 2–4 GB set `PREMIUM_SESSION` (a **Telegram Premium** account) and a
`DUMP_CHANNEL` where both the account and the bot are admins: `fileforge config PREMIUM_SESSION`. `MAX_FILE_SIZE`
becomes `4GB`. Also make sure the disk has room for the download and the output (≈ 2× the file size).
</details>

<details>
<summary><b>Facebook / TikTok / Pinterest links suddenly fail</b></summary>

These sites change often and yt-dlp follows quickly. Run `fileforge update` (or the owner's `/update_ytdlp`, then
`/restart`). Posts that need a login only work after the owner uploads that platform's `cookies.txt` with `/cookies`.
</details>

<details>
<summary><b>"This stream is DRM protected and can't be downloaded"</b></summary>

Widevine / FairPlay / PlayReady / SAMPLE-AES streams are refused on purpose. FileForge does not circumvent DRM and
pull requests that add it are not accepted. Standard AES-128 HLS is supported.
</details>

<details>
<summary><b>The bot doesn't answer at all</b></summary>

`fileforge logs` shows why. `Unauthorized` means the token is wrong or revoked (`fileforge config BOT_TOKEN`). If
`USE_LOCAL_BOT_API=true`, check the local server (`systemctl status telegram-bot-api` or
`docker ps | grep fileforge-bot-api`). With force-subscribe on, the bot must be an admin of `FSUB_CHANNEL`.
</details>

<details>
<summary><b>"Pyrofork could not start" — files over 20 MB fail</b></summary>

In cloud mode Pyrofork (MTProto) moves the files, so `API_ID` and `API_HASH` must be right:
`fileforge config API_ID` / `API_HASH`. The cloud Bot API alone is limited to 20 MB downloads and 50 MB uploads.
</details>

<details>
<summary><b>Video editing is killed or the server freezes</b></summary>

Encoding needs memory. Add swap (`sudo bash install.sh --swap yes` on a small VPS, or create one by hand), keep
`MAX_ENCODES=1` on 1–2 vCPU servers and lower `MAX_VIDEO_DURATION` if needed.
</details>

<details>
<summary><b>The installer says "No terminal to ask questions on"</b></summary>

Use the `bash <(curl …)` form from [Quick install](#quick-install) in an SSH session — not `curl … | bash` from
a script. For automation use `--non-interactive` with environment variables or `--env-file`.
</details>

<details>
<summary><b>"The server is almost out of disk space" / the disk fills up</b></summary>

FileForge cleans up by itself: leftovers of crashed tasks at every start, files older than `CLEANUP_MAX_AGE_HOURS`
every 30 minutes, and the local Bot API server's files after an hour. When free space still drops below
`MIN_FREE_DISK_GB`, new tasks are refused and you get a Telegram notice. Run `fileforge clean` to free leftovers now,
`fileforge doctor` to see what uses the disk (downloads, temp, logs, Bot API files), and lower
`CLEANUP_MAX_AGE_HOURS` or `MAX_FILE_SIZE` on small disks.
</details>

<details>
<summary><b>Google Drive: "download quota exceeded"</b></summary>

Google limits downloads of popular public files for 24 hours. Upload your own `token.pickle` (Settings →
Import/Export) so the bot downloads with your account, or try again later.
</details>

---

<a id="project-structure"></a>

## 🗂️ Project structure

```
fileforge-bot/
├── bot/                  the bot (python -m bot)
│   ├── handlers/         /start home, settings, files, editor, downloader, fonts, owner…
│   ├── keyboards/        every inline keyboard
│   ├── texts/            every UI string + screen renderer (snapshot-tested)
│   ├── services/         uploader, Pyrofork clients, ffmpeg editor, downloaders, fonts, crypto
│   ├── queue/            task pipeline (download → process → upload), progress card
│   └── db/               MongoDB / in-memory storage, migrations
├── scripts/              fileforge CLI, gen_session.py, checks used by the installer
├── tests/                240+ unit, snapshot, handler and real-ffmpeg tests
├── docs/                 user guide, Windows, Docker
├── assets/               banner, promo video and GIF
├── fonts/                Noto Sans Sinhala Bold (SIL OFL)
├── install.sh            one-command VPS installer
├── run.bat               Windows launcher
└── docker-compose.yml    Docker setup with a local Bot API server
```

---

## 🔐 Security & legal

- **Only download content you have the rights to.** You are responsible for what your bot downloads and shares;
  respect copyright and each platform's terms of service.
- **No DRM circumvention.** Protected streams are refused.
- **Never commit `.env`** or share `BOT_TOKEN`, `API_HASH`, `PREMIUM_SESSION`, `MONGO_URI` or cookies. If one leaks,
  rotate it right away.
- Stored secrets are encrypted (Fernet), logs are redacted, downloads pass an SSRF guard, the service runs as an
  unprivileged `fileforge` user. Report vulnerabilities privately: [SECURITY.md](SECURITY.md).

---

## 🤝 Contributing

Issues and pull requests are welcome — read [CONTRIBUTING.md](CONTRIBUTING.md) and the
[Code of Conduct](CODE_OF_CONDUCT.md) first. Changes are listed in the [CHANGELOG](CHANGELOG.md).

## 📄 License

[MIT](LICENSE) © 2026 Nimesh Piyathissa. Noto Sans Sinhala is licensed under the
[SIL Open Font License](fonts/OFL-NotoSansSinhala.txt).

## 🙏 Credits

Built with [aiogram](https://github.com/aiogram/aiogram), [Pyrofork](https://github.com/Mayuri-Chan/pyrofork),
[yt-dlp](https://github.com/yt-dlp/yt-dlp), [FFmpeg](https://ffmpeg.org/), [PyMuPDF](https://github.com/pymupdf/PyMuPDF),
[rclone](https://rclone.org/) and [MongoDB](https://www.mongodb.com/).

<div align="center">

**Made with ❤️ by Nimesh Piyathissa**

</div>
