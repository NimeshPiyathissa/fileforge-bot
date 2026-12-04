# Security Policy

## Supported versions

| Version | Supported |
|---|---|
| 1.0.x (latest) | ✅ |
| older | ❌ — update with `fileforge update` |

## Reporting a vulnerability

**Please do not open a public issue for security problems.**

Report it privately through GitHub: open the repository's **Security** tab →
**[Report a vulnerability](https://github.com/NimeshPiyathissa/fileforge-bot/security/advisories/new)**.

Please include:

- what an attacker can do and what they need (a Telegram account? owner rights? a crafted file or link?);
- steps or a proof of concept against **your own test bot** — never against someone else's deployment;
- the FileForge version (`fileforge version`) and how it is deployed (installer, Docker, Windows).

You can expect an acknowledgement within **7 days** and a fix or a plan within **30 days** for confirmed issues.
You will be credited in the release notes unless you prefer otherwise.

## Scope

In scope: the bot code, `install.sh`, the `fileforge` command, the Docker setup. Examples: SSRF past the
private-address guard, path traversal in archive or font handling, command injection into ffmpeg/rclone/aria2,
leaks of tokens/sessions/cookies into logs or chats, privilege problems in the systemd setup.

Out of scope: problems that need access to the server or the `.env` file, denial of service through very large
but allowed files (use the `MAX_*` limits), and vulnerabilities in Telegram, yt-dlp, ffmpeg or other upstream
projects (report those upstream).

## Hardening checklist for operators

- Keep `.env` private (`chmod 600`, never commit it). If a secret ever leaked, rotate it: `/revoke` the token in
  @BotFather, reset the API hash on my.telegram.org, change the MongoDB password, log out the Premium session in
  Telegram → Settings → Devices.
- Restrict MongoDB Atlas **Network Access** to your server's IP.
- Run `fileforge update` regularly — it also updates yt-dlp.
