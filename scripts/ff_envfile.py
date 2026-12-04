"""Read and write FileForge .env files for install.sh / `fileforge config` (standard library only).

    python3 ff_envfile.py read <.env>                         -> KEY\\0VALUE\\0 pairs on stdout
    python3 ff_envfile.py write <.env.example> <out>          <- KEY\\0VALUE\\0 pairs on stdin

Values arrive on stdin, never in argv, so secrets don't show up in `ps`. `write` keeps the layout and comments of
.env.example, fills in the given values and appends keys the template doesn't have. Values are written so that both
python-dotenv and systemd's EnvironmentFile read them the same way: plain when they only contain safe characters,
otherwise in single quotes (no variable expansion in either reader).
© Nimesh Piyathissa
"""
from __future__ import annotations

import os
import re
import sys

KEY_RE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")
SAFE_RE = re.compile(r"^[A-Za-z0-9_@:/.,+=?&%~-]*$")
# settings of older versions; the bot ignores them, so they are not carried over
OBSOLETE = {"CHANNEL_URL", "GROUP_URL", "BOTS_URL", "STARS_PLANS", "OWNER_ID"}
OBSOLETE_PREFIXES = ("FREE_", "PREMIUM_PLAN", "PREMIUM_DAILY", "PREMIUM_MAX", "PREMIUM_PRICE")


def parse_value(raw: str) -> str:
    raw = raw.strip()
    if raw[:1] in {"'", '"'}:
        quote = raw[0]
        out, i = [], 1
        while i < len(raw):
            ch = raw[i]
            if quote == '"' and ch == "\\" and i + 1 < len(raw):
                nxt = raw[i + 1]
                out.append({"n": "\n", "t": "\t"}.get(nxt, nxt))
                i += 2
                continue
            if ch == quote:
                break
            out.append(ch)
            i += 1
        return "".join(out)
    # unquoted: an inline comment starts at " #"
    return re.split(r"\s+#", raw, maxsplit=1)[0].strip()


def read(path: str) -> dict[str, str]:
    values: dict[str, str] = {}
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            m = KEY_RE.match(line)
            if m and not line.lstrip().startswith("#"):
                values[m.group(1)] = parse_value(m.group(2))
    return values


def fmt(value: str) -> str:
    if "\n" in value or "\r" in value:
        raise ValueError("values can't contain line breaks")
    if SAFE_RE.match(value):
        return value
    if "'" in value:
        raise ValueError("values can't contain a single quote (')")
    return f"'{value}'"


def obsolete(key: str) -> bool:
    return key in OBSOLETE or key.startswith(OBSOLETE_PREFIXES)


def write(template: str, out: str, values: dict[str, str]) -> None:
    lines: list[str] = []
    seen: set[str] = set()
    with open(template, encoding="utf-8") as fh:
        for line in fh.read().splitlines():
            m = KEY_RE.match(line)
            if m and not line.lstrip().startswith("#") and m.group(1) in values:
                key = m.group(1)
                seen.add(key)
                lines.append(f"{key}={fmt(values[key])}")
            else:
                lines.append(line)
    extra = [k for k in values if k not in seen and not obsolete(k)]
    if extra:
        lines += ["", "# --- Other settings --------------------------------------------------"]
        lines += [f"{k}={fmt(values[k])}" for k in extra]
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")


def read_pairs(data: bytes) -> dict[str, str]:
    parts = data.decode("utf-8").split("\0")
    if parts and parts[-1] == "":
        parts.pop()
    if len(parts) % 2:
        raise ValueError("odd number of fields on stdin")
    return {parts[i]: parts[i + 1] for i in range(0, len(parts), 2)}


def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "read":
        for k, v in read(sys.argv[2]).items():
            sys.stdout.write(f"{k}\0{v}\0")
        return
    if len(sys.argv) == 4 and sys.argv[1] == "write":
        try:
            write(sys.argv[2], sys.argv[3], read_pairs(sys.stdin.buffer.read()))
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            sys.exit(1)
        return
    print(__doc__, file=sys.stderr)
    sys.exit(2)


if __name__ == "__main__":
    main()
