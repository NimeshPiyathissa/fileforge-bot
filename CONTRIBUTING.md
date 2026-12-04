# Contributing to FileForge

Thanks for helping! Bug reports, fixes, translations of the docs and new tools are all welcome.

## Ground rules

- Be kind — see the [Code of Conduct](CODE_OF_CONDUCT.md).
- Security problems go to the private channel in [SECURITY.md](SECURITY.md), **not** to a public issue.
- Never paste a real `BOT_TOKEN`, `API_HASH`, `PREMIUM_SESSION`, `MONGO_URI` or `cookies.txt` into an issue,
  a pull request or a test.
- FileForge does not and will not circumvent DRM. Pull requests that do are closed.

## Development setup

```bash
git clone https://github.com/NimeshPiyathissa/fileforge-bot.git
cd fileforge-bot
python3 -m venv .venv && . .venv/bin/activate      # Windows: py -3.12 -m venv .venv && .venv\Scripts\activate
pip install -r requirements-dev.txt ruff
cp .env.example .env                               # fill in a *test* bot token
MONGO_URI=memory:// python -m bot                  # in-memory database, nothing to install
```

You need `ffmpeg` with libass on your `PATH` for the media tests (they are skipped without it).

## Before you open a pull request

```bash
ruff check bot tests scripts --select F,E9,B
pytest -q
shellcheck install.sh scripts/fileforge.sh .github/ci/*.sh     # if you touched shell scripts
```

- Keep every user-visible string in `bot/texts/` — the screens are snapshot-tested.
- Callback data must stay within 64 bytes.
- Add or update tests for what you change; describe how you tested it in the PR.
- One topic per pull request; write commit messages in the imperative ("Add GIF loop option").
- Update `CHANGELOG.md` under **Unreleased**.

## Project structure

See the [Project structure](README.md#project-structure) section of the README and
[docs/USER_GUIDE.md](docs/USER_GUIDE.md) for how each feature behaves.

## Releasing (maintainers)

1. Move the **Unreleased** entries in `CHANGELOG.md` under a new version and date.
2. Set `FF_VERSION` in `install.sh` and `BOT_VERSION` in `.env.example`.
3. Tag `vX.Y.Z` (annotated) and publish a GitHub release with the changelog section.
