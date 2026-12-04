"""The helpers install.sh and the `fileforge` command rely on: the .env reader/writer and the check script."""
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


envfile = load("ff_envfile")


def pairs(d: dict) -> bytes:
    return b"".join(f"{k}\0{v}\0".encode() for k, v in d.items())


def test_parse_values_like_dotenv():
    assert envfile.parse_value("plain") == "plain"
    assert envfile.parse_value("  spaced value  # comment") == "spaced value"
    assert envfile.parse_value("'a # b $X'") == "a # b $X"
    assert envfile.parse_value('"x\\"y"') == 'x"y'
    assert envfile.parse_value("") == ""


def test_format_is_safe_for_systemd_and_dotenv():
    assert envfile.fmt("123456:AA-bb_cc") == "123456:AA-bb_cc"
    assert envfile.fmt("mongodb+srv://u:p@c.x.net/?retryWrites=true&w=majority") == \
        "mongodb+srv://u:p@c.x.net/?retryWrites=true&w=majority"
    assert envfile.fmt("Gdrive API") == "'Gdrive API'"
    assert envfile.fmt("pa$$#word") == "'pa$$#word'"
    with pytest.raises(ValueError):
        envfile.fmt("it's")
    with pytest.raises(ValueError):
        envfile.fmt("a\nb")


def test_write_keeps_template_layout_and_round_trips(tmp_path):
    template = ROOT / ".env.example"
    out = tmp_path / ".env"
    values = {"BOT_TOKEN": "123456789:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA", "DEFAULT_UPLOAD": "Gdrive API",
              "MONGO_URI": "mongodb+srv://user:p%40ss@cluster0.abc.mongodb.net/?w=majority",
              "OWNER_IDS": "1,2", "CUSTOM_KEY": "kept", "CHANNEL_URL": "https://t.me/old", "FREE_DAILY": "5"}
    envfile.write(str(template), str(out), values)
    text = out.read_text(encoding="utf-8")
    # comments of the template survive, values are filled in place, unknown keys are appended, obsolete ones dropped
    assert "# (required) token from BotFather" in text
    assert "BOT_TOKEN=123456789:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA\n" in text
    assert "DEFAULT_UPLOAD='Gdrive API'\n" in text
    assert "CUSTOM_KEY=kept" in text
    assert "CHANNEL_URL" not in text and "FREE_DAILY" not in text
    assert text.count("BOT_TOKEN=") == 1
    back = envfile.read(str(out))
    for k in ("BOT_TOKEN", "DEFAULT_UPLOAD", "MONGO_URI", "OWNER_IDS", "CUSTOM_KEY"):
        assert back[k] == values[k]
    if os.name != "nt":
        assert (out.stat().st_mode & 0o777) == 0o600
    # writing again over the result changes nothing (idempotent)
    out2 = tmp_path / ".env2"
    envfile.write(str(template), str(out2), back)
    assert envfile.read(str(out2)) == back


def test_dotenv_reads_the_written_file_identically(tmp_path):
    dotenv = pytest.importorskip("dotenv")
    out = tmp_path / ".env"
    values = {"BOT_TOKEN": "1:x", "DEFAULT_UPLOAD": "Gdrive API", "PRIVACY_CONTACT": "@me #1 ${HOME}"}
    envfile.write(str(ROOT / ".env.example"), str(out), values)
    parsed = dotenv.dotenv_values(out, interpolate=False)  # how bot/config.py loads it
    for k, v in values.items():
        assert parsed[k] == v


def test_cli_read_write_over_stdin(tmp_path):
    out = tmp_path / ".env"
    data = pairs({"BOT_TOKEN": "9:abc", "API_ID": "42"})
    subprocess.run([sys.executable, str(SCRIPTS / "ff_envfile.py"), "write", str(ROOT / ".env.example"), str(out)],
                   input=data, check=True)
    res = subprocess.run([sys.executable, str(SCRIPTS / "ff_envfile.py"), "read", str(out)], capture_output=True,
                         check=True)
    got = envfile.read_pairs(res.stdout)
    assert got["BOT_TOKEN"] == "9:abc" and got["API_ID"] == "42"
    bad = subprocess.run([sys.executable, str(SCRIPTS / "ff_envfile.py"), "write", str(ROOT / ".env.example"),
                          str(out)], input=pairs({"X": "it's"}), capture_output=True)
    assert bad.returncode == 1 and b"single quote" in bad.stderr


def test_check_script_offline_commands():
    run = lambda *a, **kw: subprocess.run([sys.executable, str(SCRIPTS / "ff_check.py"), *a],  # noqa: E731
                                          capture_output=True, text=True, **kw)
    key = run("fernet")
    assert key.returncode == 0 and len(key.stdout.strip()) == 44
    missing = run("token", env={**os.environ, "FF_TOKEN": ""})
    assert missing.returncode == 1 and "FF_TOKEN is not set" in missing.stderr
    assert run("nope").returncode == 1


def test_example_env_has_only_placeholders():
    values = envfile.read(str(ROOT / ".env.example"))
    for k in ("BOT_TOKEN", "API_ID", "API_HASH", "OWNER_IDS", "PREMIUM_SESSION", "ENCRYPTION_KEY", "DUMP_CHANNEL"):
        assert values[k] == "", k
    assert values["MONGO_URI"] == "mongodb://localhost:27017"
