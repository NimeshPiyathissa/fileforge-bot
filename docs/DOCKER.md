# FileForge with Docker Compose

Back to the [README](../README.md).

---


```bash
git clone https://github.com/NimeshPiyathissa/fileforge-bot.git && cd fileforge-bot
cp .env.example .env          # fill in the values from "Setup"
mkdir -p data/downloads data/sessions data/logs data/font_cache config
sudo chown -R 1000:1000 data  # the bot container runs as uid 1000
# optional: copy config/rclone.conf and config/credentials.json
docker compose up -d --build
docker compose logs -f bot
```

This starts:

- `bot-api`: `aiogram/telegram-bot-api` in `--local` mode, with the stats page on port 8082
- `mongo`: MongoDB 7
- `bot`: this project, with ffmpeg (libass, libharfbuzz, x265, VP9), mediainfo, aria2, rclone, Noto fonts and libraqm installed. `./fonts` is mounted read-only (add bot fonts without rebuilding) and user fonts are kept in `./data/font_cache`.

To use Redis rate limiting, run `docker compose --profile redis up -d` and set `REDIS_URL=redis://redis:6379/0`.

**Engine label.** The progress card shows `Engine: TDLib v<version>`. The bot first reads `TDLIB_VERSION`, then tries to find a TDLib version on the Bot API stats page (`BOT_API_STAT_URL`). If neither gives a version, the label is just `TDLib`. If your server build doesn't publish its TDLib version, set `TDLIB_VERSION` to match the image you deploy.

**Updating:** `git pull && docker compose up -d --build`. Unfinished tasks are re-queued on start (`RESUME_TASKS=true`) or cleared (`false`).


## Moving the bot to the local Bot API server


A bot that has been used on `api.telegram.org` must log out there before a local server can serve it:

```bash
curl https://api.telegram.org/bot<BOT_TOKEN>/logOut
```

Skip this step in cloud mode (`USE_LOCAL_BOT_API=false`). If you already logged out and are switching back to the cloud API, call `logOut` on your local server, or wait 10 minutes: Telegram refuses the cloud API for 10 minutes after a cloud `logOut`.
