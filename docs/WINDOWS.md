# FileForge on Windows (no Docker)

Windows runs the bot with `run.bat`. For servers, use the [one-command VPS installer](../README.md#quick-install).
Back to the [README](../README.md).

© Nimesh Piyathissa

---


In this mode the bot talks to the **cloud Bot API** (`api.telegram.org`) for messages and buttons. **Pyrofork (MTProto) moves every file**, so nothing changes for users: the screens, the live progress card, 2 GB uploads, and 4 GB uploads with a premium session all work the same. The only difference is the card's engine line, which shows `Engine: Bot API` instead of `TDLib v…`.

Pyrofork is required here because the cloud Bot API on its own can only download 20 MB and upload 50 MB. The bot therefore refuses to start in this mode without `API_ID` and `API_HASH`. If Pyrofork fails to start, larger files fail with a clear message instead of hanging.

### 1. Install Python

1. Download **Python 3.12 (64-bit)** from https://www.python.org/downloads/windows/. 3.12 has prebuilt wheels for every dependency; 3.11 and 3.13 also work.
2. In the installer, tick **"Add python.exe to PATH"**, then click *Install Now*.
3. Open a new *Command Prompt* and check: `py -3.12 --version`

### 2. Install ffmpeg (required for video tools)

With winget (Windows 10/11):

```bat
winget install --id Gyan.FFmpeg -e
```

Or by hand:

1. Download `ffmpeg-release-essentials.zip` from https://www.gyan.dev/ffmpeg/builds/.
2. Extract it to `C:\ffmpeg`, so that `C:\ffmpeg\bin\ffmpeg.exe` exists.
3. Add `C:\ffmpeg\bin` to PATH: *Start → "Edit the system environment variables" → Environment Variables → Path → Edit → New*.

Open a **new** Command Prompt and check with `ffmpeg -version` and `ffprobe -version`. If you'd rather not touch PATH, set full paths in `.env` instead: `FFMPEG_BIN=C:\ffmpeg\bin\ffmpeg.exe` and `FFPROBE_BIN=C:\ffmpeg\bin\ffprobe.exe`.

### 3. Install rclone (only for Rclone uploads)

```bat
winget install --id Rclone.Rclone -e
```

Or download the Windows zip from https://rclone.org/downloads/, extract `rclone.exe` (for example to `C:\rclone`), and add that folder to PATH, or set `RCLONE_BIN=C:\rclone\rclone.exe`. Create a remote with `rclone config`, then copy the file printed by `rclone config file` to `config\rclone.conf`.

### Optional extras

| Tool | Needed for | Install |
|---|---|---|
| aria2 | Magnets and `.torrent` files (plain links work without it) | `winget install --id aria2.aria2 -e` |
| MediaInfo CLI | Fuller `/mediainfo` reports (otherwise ffprobe is used) | https://mediaarea.net/en/MediaInfo/Download/Windows: get the **CLI** zip and add the folder to PATH |
| MongoDB | Storage | The easiest option is a free MongoDB Atlas cluster: paste its `mongodb+srv://…` URI into `MONGO_URI`. `MONGO_URI=memory://` works for a quick try, but all data is lost when the bot stops |

The default watermark font on Windows is `C:\Windows\Fonts\arialbd.ttf`. You can change it with `FONT_PATH`.

**Sinhala / Tamil text (watermarks, burned subtitles).** These scripts need *text shaping*: vowel signs such as the kombuva in කෙ are drawn before the consonant, and conjuncts such as ශ්‍රී are joined. The bot checks what's available at startup and logs it as `text shaping: …`:

1. **Pillow with libraqm** is used when available. Pillow's Windows wheels include libraqm, but it needs `fribidi-0.dll` at runtime. To enable it, copy `fribidi-0.dll`, for example from the MSYS2 package `mingw-w64-x86_64-fribidi` (`C:\msys64\mingw64\bin`), next to `.venv\Scripts\python.exe`.
2. **libass through ffmpeg** (HarfBuzz) is used otherwise. It is included in the gyan.dev `full` and `essentials` builds, so with those builds you don't need to do anything. `run.bat` prints a notice when libraqm is missing and a warning when ffmpeg has no libass.

ffmpeg's `drawtext` is not used for this: its `text_shaping` option only handles right-to-left text and Arabic joining, so Sinhala vowel signs end up on the wrong side.

### 4. Configure and start

1. Copy `.env.example` to `.env`. `run.bat` does this for you on the first run and opens Notepad.
2. Set these values:
   ```ini
   USE_LOCAL_BOT_API=false
   BOT_TOKEN=...
   API_ID=...
   API_HASH=...
   OWNER_IDS=...
   MONGO_URI=mongodb+srv://...
   ```
   Leave `BOT_API_URL` empty.
3. Double-click **`run.bat`**, or run it from a Command Prompt in the project folder.

On each run, `run.bat`:

- finds Python 3.12, then 3.13, then 3.11;
- creates `.venv` on the first run;
- installs `requirements.txt`, and later only reinstalls when that file changes;
- warns about any missing ffmpeg, ffprobe, rclone, aria2c or mediainfo;
- starts `python -m bot`.

The owner's `/restart` exits with code 3, and `run.bat` starts the bot again. Press `Ctrl+C` to stop.

To keep the bot running after you log out of Windows, run `run.bat` as a Task Scheduler task (*Run whether user is logged on or not*), or with a service wrapper such as NSSM.

### Running without Docker on Linux/macOS

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
# install ffmpeg, mediainfo, aria2, rclone with your package manager
# either run telegram-bot-api --local --api-id=... --api-hash=... and set USE_LOCAL_BOT_API=true + BOT_API_URL,
# or set USE_LOCAL_BOT_API=false to use api.telegram.org (Pyrofork moves the files)
MONGO_URI=memory:// python -m bot   # in-memory DB for a quick try
```
