#!/usr/bin/env bash
# Runs install.sh non-interactively in a clean Ubuntu/Debian container (CI) or a throwaway WSL distro, twice
# (the second run checks that it is idempotent), then checks the result and starts the bot once with a fake
# token: it must get as far as Telegram answering "Unauthorized".
#
#   bash .github/ci/test-installer.sh /path/to/repo [--mongo-check]
#
# Without --mongo-check the installer skips the MongoDB ping (FF_SKIP_MONGO_CHECK=1). © Nimesh Piyathissa
set -Eeuo pipefail

SRC=${1:?usage: test-installer.sh /path/to/repo [--mongo-check]}
MONGO_CHECK=${2:-}
DIR=/opt/fileforge
trap 'echo "✖ test failed at line $LINENO: $BASH_COMMAND" >&2; tail -n 60 /var/log/fileforge-install.log 2>/dev/null >&2 || true' ERR

fail() {
	echo "✖ $1" >&2
	exit 1
}
pass() { echo "✔ $1"; }

# the repo is mounted from the host and owned by another uid; git is not installed yet, so write the file directly
printf '[safe]\n\tdirectory = *\n' >>"${HOME:-/root}/.gitconfig"

cat >/tmp/fileforge-test.env <<'EOF'
BOT_TOKEN=123456789:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA
API_ID=12345
API_HASH=0123456789abcdef0123456789abcdef
OWNER_IDS=111111111
MONGO_URI=mongodb://127.0.0.1:27017
DEFAULT_UPLOAD=Telegram
EOF

export FF_SKIP_MONGO_CHECK=1
[[ $MONGO_CHECK == --mongo-check ]] && export FF_SKIP_MONGO_CHECK=0

rounds=(1 2)
[[ ${FF_TEST_SKIP_INSTALL:-0} == 1 ]] && rounds=() # only re-run the checks on an existing install
for round in "${rounds[@]}"; do
	echo "=== installer run $round"
	bash "$SRC/install.sh" --non-interactive --env-file /tmp/fileforge-test.env --skip-telegram-check \
		--repo "$SRC" --branch "${FF_TEST_BRANCH:-main}" --dir "$DIR" --swap no
	pass "installer run $round finished"
done

# --- checks -------------------------------------------------------------------
[[ -f $DIR/bot/__main__.py ]] || fail "code missing"
id -u fileforge >/dev/null || fail "service user missing"
[[ $(stat -c '%a %U' "$DIR/.env") == "600 fileforge" ]] || fail ".env must be 600 and owned by fileforge"
pass ".env is 600, owned by fileforge"
grep -q '^BOT_TOKEN=123456789:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA$' "$DIR/.env" || fail "BOT_TOKEN not written"
grep -q '^OWNER_IDS=111111111$' "$DIR/.env" || fail "OWNER_IDS not written"
grep -q '^USE_LOCAL_BOT_API=false$' "$DIR/.env" || fail "USE_LOCAL_BOT_API not false"
grep -q "^DEFAULT_UPLOAD=Telegram$" "$DIR/.env" || fail "DEFAULT_UPLOAD not written"
grep -qE '^ENCRYPTION_KEY=[A-Za-z0-9_-]{43}=$' "$DIR/.env" || fail "ENCRYPTION_KEY not generated"
[[ $(grep -c '^BOT_TOKEN=' "$DIR/.env") == 1 ]] || fail "BOT_TOKEN duplicated after the second run"
pass ".env values (token, owner, cloud Bot API, generated ENCRYPTION_KEY, no duplicates)"
for d in downloads temp sessions logs config font_cache; do
	[[ $(stat -c '%U' "$DIR/$d") == fileforge ]] || fail "$d is not owned by fileforge"
done
[[ $(stat -c '%U' "$DIR/bot") == root ]] || fail "code should stay owned by root"
pass "ownership: code root, runtime folders fileforge"

FF=$(command -v ffmpeg)
"$FF" -hide_banner -filters | awk '{print $2}' | grep -x ass >/dev/null || fail "ffmpeg without libass"
"$FF" -hide_banner -filters | awk '{print $2}' | grep -x drawtext >/dev/null || fail "ffmpeg without drawtext"
command -v ffprobe >/dev/null || fail "ffprobe missing"
pass "ffmpeg $("$FF" -hide_banner -version | head -n1 | awk '{print $3}') with libass + drawtext ($FF)"
for t in mediainfo aria2c rclone; do command -v "$t" >/dev/null || fail "$t missing"; done
pass "mediainfo, aria2c, rclone"
command -v 7z >/dev/null || command -v 7zz >/dev/null || echo "note: no 7z binary (p7zip-full is optional)"
fc-list | grep -i "Noto Sans Sinhala" >/dev/null || fail "Noto Sans Sinhala font missing"
pass "Sinhala system font"

"$DIR/.venv/bin/python" -c 'import sys; assert sys.version_info >= (3, 11), sys.version'
"$DIR/.venv/bin/python" "$DIR/scripts/ff_check.py" imports >/dev/null
pass "venv Python $("$DIR/.venv/bin/python" -c 'import platform; print(platform.python_version())') imports every package"

[[ -x /usr/local/bin/fileforge ]] || fail "fileforge command missing"
fileforge version
fileforge help >/dev/null
pass "fileforge command"
[[ -f /etc/systemd/system/fileforge.service ]] || fail "systemd unit missing"
grep -q '^Restart=always$' /etc/systemd/system/fileforge.service || fail "unit without Restart=always"
grep -q "^ExecStart=$DIR/.venv/bin/python -m bot$" /etc/systemd/system/fileforge.service || fail "bad ExecStart"
if command -v systemd-analyze >/dev/null 2>&1; then
	verify=$(systemd-analyze verify /etc/systemd/system/fileforge.service 2>&1 || true)
	echo "$verify"
	# containers without systemd print bus/connection noise; only real unit-file problems fail the test
	if grep -E 'Unknown (key|section)|Invalid|bad-setting|Failed to parse|Missing' <<<"$verify" >/dev/null; then
		fail "systemd unit has errors"
	fi
fi
[[ -f /etc/logrotate.d/fileforge ]] || fail "logrotate config missing"
logrotate -d /etc/logrotate.d/fileforge >/dev/null 2>&1 || fail "logrotate config is invalid"
pass "systemd unit + logrotate config"

# backup works without systemd
fileforge backup
ls /opt/fileforge-backups/fileforge-*.tar.gz >/dev/null
pass "fileforge backup"

# disk cleanup: a leftover folder of a crashed task disappears with `fileforge clean`
mkdir -p "$DIR/downloads/crashed-task/out"
head -c 2000000 /dev/zero >"$DIR/downloads/crashed-task/out/left.bin"
touch -d '7 hours ago' "$DIR/downloads/crashed-task/out/left.bin" "$DIR/downloads/crashed-task/out" \
	"$DIR/downloads/crashed-task"
fileforge clean
[[ ! -e $DIR/downloads/crashed-task ]] || fail "fileforge clean left the crashed task folder"
pass "fileforge clean"

# what `fileforge update` runs on existing installs (through the migrations, as root)
bash "$DIR/install.sh" --upgrade-system
grep -q '^FF_INSTALLER_VERSION=' /etc/fileforge/fileforge.conf || fail "conf not updated"
[[ ! -e /etc/systemd/system/fileforge-botapi-clean.timer ]] || fail "cloud mode must not install the Bot API cleanup timer"
pass "install.sh --upgrade-system"

# --- smoke start: fake token, in-memory DB -> migrations run, Telegram answers Unauthorized ------------------
out=$(cd "$DIR" && timeout 120 runuser -u fileforge -- env MONGO_URI=memory:// HOME=/var/lib/fileforge \
	"$DIR/.venv/bin/python" -m bot 2>&1 || true)
echo "$out" | tail -n 15
echo "$out" | grep -iE 'Unauthorized' >/dev/null || fail "the bot did not reach Telegram"
pass "the bot starts and reaches Telegram (Unauthorized with the fake token, as expected)"
echo "ALL INSTALLER CHECKS PASSED"
