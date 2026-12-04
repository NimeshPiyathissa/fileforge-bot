## What does this change?

<!-- A short description. Link the issue it fixes: "Fixes #123". -->

## How was it tested?

<!-- Commands you ran, screens you checked in Telegram, distros you ran install.sh on. -->

## Checklist

- [ ] `ruff check bot tests scripts --select F,E9,B` passes
- [ ] `pytest -q` passes
- [ ] `shellcheck` passes (if shell scripts changed)
- [ ] User-visible strings live in `bot/texts/` and snapshot tests are updated
- [ ] `CHANGELOG.md` has an entry under **Unreleased**
- [ ] No secrets (tokens, sessions, URIs, cookies) in code, tests or screenshots
- [ ] Nothing here circumvents DRM
