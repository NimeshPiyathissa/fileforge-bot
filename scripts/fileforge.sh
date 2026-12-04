#!/usr/bin/env bash
# =============================================================================
#  fileforge — manage a FileForge install (installed to /usr/local/bin/fileforge by install.sh)
#  © Nimesh Piyathissa · MIT License · https://github.com/NimeshPiyathissa/fileforge-bot
# =============================================================================
set -Eeuo pipefail

CONF_FILE="/etc/fileforge/fileforge.conf"
SERVICE="fileforge"
HEALTH_TIMEOUT=60

if [[ -t 1 && -z ${NO_COLOR:-} ]]; then
	BOLD=$'\033[1m' DIM=$'\033[2m' RED=$'\033[31m' GREEN=$'\033[32m' YELLOW=$'\033[33m' CYAN=$'\033[36m'
	RESET=$'\033[0m'
else
	BOLD="" DIM="" RED="" GREEN="" YELLOW="" CYAN="" RESET=""
fi
ok() { printf '  %s✔%s %s\n' "$GREEN" "$RESET" "$1"; }
bad() { printf '  %s✖%s %s\n' "$RED" "$RESET" "$1"; }
warn() { printf '  %s!%s %s\n' "$YELLOW" "$RESET" "$1"; }
info() { printf '  %s•%s %s\n' "$CYAN" "$RESET" "$1"; }
die() {
	printf '%s✖ %s%s\n' "$RED$BOLD" "$1" "$RESET" >&2
	exit 1
}
trap 'printf "%s✖ fileforge: error at line %s: %s%s\n" "$RED" "$LINENO" "$BASH_COMMAND" "$RESET" >&2' ERR

usage() {
	cat <<'EOF'
fileforge — manage your FileForge bot

  fileforge start | stop | restart | status
  fileforge logs [-f]           last 200 log lines (-f: follow live)
  fileforge update              git pull, pip install, migrations, restart — rolls back on failure
  fileforge config [KEY]        change settings (all of them, or one key such as BOT_TOKEN)
  fileforge backup              .env, sessions, tokens and fonts -> /opt/fileforge-backups/
  fileforge restore <file>      restore a backup made by `fileforge backup`
  fileforge clean               delete leftover downloads/temp files now and show the space freed
  fileforge doctor              check ffmpeg/libass, MongoDB, the token, disk and the service
  fileforge version             versions of FileForge and its tools
  fileforge uninstall           remove FileForge (asks first, can keep a backup)
EOF
}

need_root() {
	if [[ $EUID -ne 0 ]]; then
		command -v sudo >/dev/null 2>&1 || die "Run this as root."
		exec sudo -E "$0" "$@"
	fi
}

load_conf() {
	[[ -r $CONF_FILE ]] || die "FileForge is not installed here ($CONF_FILE is missing). Run install.sh first."
	# shellcheck source=/dev/null
	. "$CONF_FILE"
	DIR=${FF_DIR:?}
	SVC_USER=${FF_USER:-fileforge}
	BRANCH=${FF_BRANCH:-main}
	BACKUP_DIR=${FF_BACKUP_DIR:-/opt/fileforge-backups}
	VPY="$DIR/.venv/bin/python"
}

git_ff() {
	if ! git config --global --get-all safe.directory 2>/dev/null | grep -xF "$DIR" >/dev/null; then
		git config --global --add safe.directory "$DIR"
	fi
	git -C "$DIR" "$@"
}

env_get() { # env_get KEY -> value from .env (secrets stay in shell variables, never in argv)
	local k v
	while IFS= read -r -d '' k && IFS= read -r -d '' v; do
		if [[ $k == "$1" ]]; then
			printf '%s' "$v"
			return 0
		fi
	done < <("$VPY" "$DIR/scripts/ff_envfile.py" read "$DIR/.env" 2>/dev/null)
	return 0
}

ask_yn() {
	local q=$1 def=${2:-Y} ans hintyn="Y/n"
	[[ $def == N ]] && hintyn="y/N"
	while true; do
		printf '  %s?%s %s %s(%s)%s: ' "$CYAN" "$RESET" "$q" "$DIM" "$hintyn" "$RESET" >/dev/tty
		IFS= read -r ans </dev/tty || ans=""
		ans=${ans:-$def}
		case "${ans,,}" in
		y | yes) return 0 ;;
		n | no) return 1 ;;
		esac
	done
}

# wait_healthy SINCE_EPOCH -> 0 when the bot logged "Run polling" / "Started @" after SINCE
wait_healthy() {
	local since=$1 i logs
	for ((i = 0; i < HEALTH_TIMEOUT; i++)); do
		logs=$(journalctl -u "$SERVICE" --since "@$since" -o cat --no-pager 2>/dev/null || true)
		if grep -qE 'Run polling for bot @|Started @' <<<"$logs"; then return 0; fi
		if ! systemctl is-active --quiet "$SERVICE" && ((i > 5)); then return 1; fi
		sleep 1
	done
	return 1
}

# --------------------------------------------------------------- commands --
cmd_service() {
	load_conf
	case "$1" in
	start | restart)
		local since
		since=$(date +%s)
		systemctl "$1" "$SERVICE"
		if wait_healthy "$since"; then
			ok "FileForge is running"
		else
			bad "FileForge did not report \"Run polling\" within ${HEALTH_TIMEOUT}s — see: fileforge logs"
			exit 1
		fi
		;;
	stop)
		systemctl stop "$SERVICE"
		ok "FileForge stopped"
		;;
	status)
		systemctl status "$SERVICE" --no-pager -l | head -n 15 || true
		;;
	esac
}

cmd_logs() {
	if [[ ${1:-} == -f ]]; then
		exec journalctl -u "$SERVICE" -n 50 -f -o cat
	fi
	journalctl -u "$SERVICE" -n 200 -o cat --no-pager
}

make_backup() { # make_backup ARCHIVE
	local archive=$1 p items=()
	for p in .env sessions config font_cache fonts; do [[ -e $DIR/$p ]] && items+=("$p"); done
	mkdir -p "$(dirname "$archive")"
	chmod 700 "$(dirname "$archive")"
	(
		umask 077
		tar -czf "$archive" -C "$DIR" "${items[@]}"
	)
	chmod 600 "$archive"
}

cmd_backup() {
	load_conf
	local archive
	archive="$BACKUP_DIR/fileforge-$(date +%Y%m%d-%H%M%S).tar.gz"
	make_backup "$archive"
	ok "Backup: $archive ($(du -h "$archive" | cut -f1))"
	info "It contains your secrets (.env, sessions) — keep it private."
	if [[ ${FF_MONGO:-atlas} != atlas ]]; then
		info "The database is not in this file. Local MongoDB data lives in /var/lib/fileforge-mongo (Docker) or /var/lib/mongodb."
	fi
}

cmd_restore() {
	load_conf
	local archive=${1:-}
	[[ -n $archive && -f $archive ]] || die "Usage: fileforge restore <backup.tar.gz>"
	local entry
	while IFS= read -r entry; do
		case "$entry" in
		.env | sessions | sessions/* | config | config/* | font_cache | font_cache/* | fonts | fonts/* | ./*) ;;
		*) die "Refusing to restore: unexpected path in the archive: $entry" ;;
		esac
		[[ $entry == *..* ]] && die "Refusing to restore: unsafe path in the archive: $entry"
	done < <(tar -tzf "$archive")
	ask_yn "Restore $archive into $DIR? Current settings are overwritten (a backup is made first)." N || exit 0
	make_backup "$BACKUP_DIR/fileforge-before-restore-$(date +%Y%m%d-%H%M%S).tar.gz"
	systemctl stop "$SERVICE" || true
	tar -xzf "$archive" -C "$DIR" --no-same-owner
	local d
	for d in sessions config font_cache; do [[ -d $DIR/$d ]] && chown -R "$SVC_USER:$SVC_USER" "$DIR/$d"; done
	chown "$SVC_USER:$SVC_USER" "$DIR/.env"
	chmod 600 "$DIR/.env"
	ok "Restored"
	cmd_service start
}

rollback() {
	local old=$1
	warn "Rolling back to ${old:0:7}…"
	git_ff reset --hard "$old" >/dev/null
	"$VPY" -m pip install -q -r "$DIR/requirements.txt" >/dev/null 2>&1 || true
	local since
	since=$(date +%s)
	systemctl restart "$SERVICE"
	if wait_healthy "$since"; then
		ok "Rolled back — the previous version is running again"
	else
		bad "The previous version did not start either — check: fileforge logs, fileforge doctor"
	fi
	exit 1
}

cmd_update() {
	load_conf
	local old new log since
	log=/var/log/fileforge-update.log
	: >"$log"
	chmod 600 "$log"
	old=$(git_ff rev-parse HEAD)
	info "Current version: $(git_ff describe --tags --always 2>/dev/null)"
	make_backup "$BACKUP_DIR/fileforge-before-update-$(date +%Y%m%d-%H%M%S).tar.gz"
	ok "Settings backed up"
	if ! git_ff fetch --tags origin "$BRANCH" >>"$log" 2>&1 || ! git_ff pull --ff-only origin "$BRANCH" >>"$log" 2>&1; then
		bad "git pull failed (local changes in $DIR?) — nothing was changed. Details: $log"
		tail -n 10 "$log" | sed 's/^/    /'
		exit 1
	fi
	new=$(git_ff rev-parse HEAD)
	if [[ $old == "$new" ]]; then ok "Code is up to date"; else ok "Updated ${old:0:7} → ${new:0:7}"; fi
	info "Installing Python packages (also updates yt-dlp)…"
	if ! "$VPY" -m pip install --upgrade -r "$DIR/requirements.txt" >>"$log" 2>&1; then
		bad "pip install failed — details: $log"
		rollback "$old"
	fi
	ok "Python packages"
	if ! "$VPY" "$DIR/scripts/ff_check.py" imports >>"$log" 2>&1; then
		bad "The new version's packages don't import — details: $log"
		rollback "$old"
	fi
	if ! (cd "$DIR" && "$VPY" -m bot.db.migrations) >>"$log" 2>&1; then
		bad "Migrations failed — details: $log"
		rollback "$old"
	fi
	ok "Database migrations"
	"$VPY" -m compileall -q "$DIR/bot" >>"$log" 2>&1 || true
	install -m 755 "$DIR/scripts/fileforge.sh" /usr/local/bin/fileforge
	since=$(date +%s)
	systemctl restart "$SERVICE"
	if wait_healthy "$since"; then
		ok "FileForge restarted and running ($(git_ff describe --tags --always 2>/dev/null))"
	else
		bad "The new version did not start within ${HEALTH_TIMEOUT}s"
		journalctl -u "$SERVICE" -n 15 -o cat --no-pager | sed 's/^/    /' || true
		rollback "$old"
	fi
}

cmd_config() {
	load_conf
	exec bash "$DIR/install.sh" --reconfigure "$@"
}

cmd_doctor() {
	load_conf
	local problems=0 v ffbin out
	printf '%sFileForge doctor%s\n\n' "$BOLD" "$RESET"
	# service
	if systemctl is-active --quiet "$SERVICE"; then ok "Service is running"; else bad "Service is not running (fileforge start)"; problems=$((problems + 1)); fi
	if systemctl is-enabled --quiet "$SERVICE" 2>/dev/null; then
		ok "Starts on boot"
	else
		warn "Not enabled at boot (systemctl enable fileforge)"
	fi
	# files
	if [[ -f $DIR/.env ]]; then
		v=$(stat -c '%a %U' "$DIR/.env")
		if [[ $v == "600 $SVC_USER" ]]; then
			ok ".env permissions (600, $SVC_USER)"
		else
			warn ".env is $v — fix: chmod 600 $DIR/.env; chown $SVC_USER $DIR/.env"
		fi
	else
		bad ".env is missing (fileforge config)"
		problems=$((problems + 1))
	fi
	# python
	if [[ -x $VPY ]]; then
		ok "Python $("$VPY" -c 'import platform; print(platform.python_version())')"
		if "$VPY" "$DIR/scripts/ff_check.py" imports >/dev/null 2>&1; then ok "Python packages import"; else bad "Python packages are broken (fileforge update)"; problems=$((problems + 1)); fi
		ok "yt-dlp $("$VPY" -c 'from yt_dlp.version import __version__ as v; print(v)' 2>/dev/null) (fileforge update keeps it current)"
	else
		bad "Virtual environment missing — run install.sh again"
		problems=$((problems + 1))
	fi
	# ffmpeg
	ffbin=$(env_get FFMPEG_BIN)
	ffbin=${ffbin:-ffmpeg}
	if out=$(FFMPEG_BIN="$ffbin" "$VPY" "$DIR/scripts/ff_check.py" ffmpeg 2>&1); then
		ok "ffmpeg $("$ffbin" -hide_banner -version | head -n1 | awk '{print $3}') with libass (Sinhala text, subtitles)"
	else
		bad "ffmpeg: $out"
		problems=$((problems + 1))
	fi
	local t
	for t in ffprobe mediainfo aria2c rclone; do
		if command -v "$t" >/dev/null 2>&1; then ok "$t"; else warn "$t not found"; fi
	done
	# database
	if out=$(FF_MONGO="$(env_get MONGO_URI)" "$VPY" "$DIR/scripts/ff_check.py" mongo 2>&1); then
		ok "MongoDB connection"
	else
		bad "MongoDB: ${out:0:200}"
		if [[ $(env_get MONGO_URI) == mongodb+srv://* ]]; then info "Atlas: allow this server's IP in Network Access."; fi
		problems=$((problems + 1))
	fi
	# telegram
	local api="https://api.telegram.org"
	if [[ $(env_get USE_LOCAL_BOT_API) == true && -n $(env_get BOT_API_URL) ]]; then
		api=$(env_get BOT_API_URL)
		if [[ $(curl -sS -m 5 -o /dev/null -w '%{http_code}' "$api" 2>/dev/null || true) != 000 ]]; then
			ok "Local Bot API server answers ($api)"
		else
			bad "Local Bot API server is not reachable at $api"
			problems=$((problems + 1))
		fi
	fi
	if out=$(FF_BOT_API="$api" FF_TOKEN="$(env_get BOT_TOKEN)" "$VPY" "$DIR/scripts/ff_check.py" token 2>&1); then
		ok "Bot token works: @$out (https://t.me/$out)"
	else
		bad "Bot token: $out"
		problems=$((problems + 1))
	fi
	if journalctl -u "$SERVICE" --since "-1h" -o cat --no-pager 2>/dev/null | grep 'Conflict: terminated by other getUpdates' >/dev/null; then
		bad "Conflict in the last hour: the same BOT_TOKEN is running somewhere else (your PC?)"
		problems=$((problems + 1))
	fi
	# resources
	local free_gb mem swap min_gb
	free_gb=$(df -Pk "$DIR" | awk 'NR == 2 {print int($4 / 1024 / 1024)}')
	min_gb=$(env_get MIN_FREE_DISK_GB)
	min_gb=${min_gb:-3}
	if awk -v f="$free_gb" -v m="$min_gb" 'BEGIN {exit !(f < m)}'; then
		bad "Only ${free_gb} GB free — below MIN_FREE_DISK_GB (${min_gb}), new tasks are refused. Run: fileforge clean"
		problems=$((problems + 1))
	elif ((free_gb < 10)); then
		warn "Only ${free_gb} GB free disk (4 GB files need ~10 GB)"
	else
		ok "Disk: ${free_gb} GB free (new tasks pause below ${min_gb} GB)"
	fi
	disk_report
	mem=$(awk '/^MemTotal:/ {print int($2 / 1024)}' /proc/meminfo)
	swap=$(awk '/^SwapTotal:/ {print int($2 / 1024)}' /proc/meminfo)
	if ((mem < 1000 && swap < 1000)); then warn "RAM ${mem} MB, swap ${swap} MB — add swap for video editing"; else ok "Memory: ${mem} MB RAM, ${swap} MB swap"; fi
	printf '\n'
	if ((problems == 0)); then
		printf '%s✔ Everything looks good.%s\n' "$GREEN$BOLD" "$RESET"
	else
		printf '%s✖ %d problem(s) found.%s See the README → Troubleshooting.\n' "$RED$BOLD" "$problems" "$RESET"
		exit 1
	fi
}

bot_api_dir() { # the local Bot API server's files directory, when one is used
	if [[ ${FF_BOT_API:-none} != none && -d /var/lib/telegram-bot-api ]]; then printf '/var/lib/telegram-bot-api'; fi
}

disk_report() {
	local d size
	for d in downloads temp logs; do
		if [[ -d $DIR/$d ]]; then
			size=$(du -sh "$DIR/$d" 2>/dev/null | cut -f1)
			info "$d/: ${size:-0}"
		fi
	done
	d=$(bot_api_dir)
	if [[ -n $d ]]; then
		info "Bot API server files: $(du -sh "$d" 2>/dev/null | cut -f1)"
		if systemctl is-active --quiet fileforge-botapi-clean.timer 2>/dev/null; then
			ok "Bot API cleanup timer is active"
		else
			warn "Bot API cleanup timer is not active (fileforge update installs it)"
		fi
	fi
}

cmd_clean() {
	load_conf
	local before after api
	before=$(df -Pk "$DIR" | awk 'NR == 2 {print $4}')
	printf '%sCleaning leftover files%s (tasks that are queued or running are kept)\n' "$BOLD" "$RESET"
	api=$(bot_api_dir)
	(cd "$DIR" && "$VPY" -m bot.services.disk clean ${api:+--bot-api-dir "$api"}) | sed 's/^/  /'
	after=$(df -Pk "$DIR" | awk 'NR == 2 {print $4}')
	ok "Freed $((after > before ? (after - before) / 1024 : 0)) MB on the disk — now $((after / 1024 / 1024)) GB free"
	disk_report
}

cmd_version() {
	load_conf
	printf '%sFileForge%s %s\n' "$BOLD" "$RESET" "$(git_ff describe --tags --always 2>/dev/null || echo '?')"
	printf '  commit     %s (%s)\n' "$(git_ff rev-parse --short HEAD 2>/dev/null || echo '?')" "$BRANCH"
	printf '  installer  %s\n' "${FF_INSTALLER_VERSION:-?}"
	printf '  python     %s\n' "$("$VPY" -c 'import platform; print(platform.python_version())' 2>/dev/null || echo '?')"
	printf '  yt-dlp     %s\n' "$("$VPY" -c 'from yt_dlp.version import __version__ as v; print(v)' 2>/dev/null || echo '?')"
	printf '  aiogram    %s\n' "$("$VPY" -c 'import aiogram; print(aiogram.__version__)' 2>/dev/null || echo '?')"
	printf '  ffmpeg     %s\n' "$(ffmpeg -hide_banner -version 2>/dev/null | head -n1 | awk '{print $3}' || echo '?')"
	printf '  directory  %s\n' "$DIR"
}

cmd_uninstall() {
	load_conf
	printf '%sThis removes FileForge from this server:%s the service, %s, the fileforge user and command.\n' "$BOLD" "$RESET" "$DIR"
	printf 'System packages (ffmpeg, Python, rclone, Docker) stay installed.\n\n'
	local answer
	printf '  Type %suninstall%s to continue: ' "$BOLD" "$RESET" >/dev/tty
	IFS= read -r answer </dev/tty || answer=""
	[[ $answer == uninstall ]] || die "Cancelled."
	if ask_yn "Keep a backup of .env, sessions and fonts in $BACKUP_DIR?" Y; then
		local archive
		archive="$BACKUP_DIR/fileforge-uninstall-$(date +%Y%m%d-%H%M%S).tar.gz"
		make_backup "$archive"
		ok "Backup: $archive"
	fi
	systemctl disable --now "$SERVICE" >/dev/null 2>&1 || true
	if [[ -f /etc/systemd/system/telegram-bot-api.service ]]; then
		systemctl disable --now telegram-bot-api >/dev/null 2>&1 || true
		rm -f /etc/systemd/system/telegram-bot-api.service
		ok "Removed the telegram-bot-api service (the binary stays in /usr/local/bin)"
	fi
	if command -v docker >/dev/null 2>&1 && docker ps -a --format '{{.Names}}' | grep -x fileforge-bot-api >/dev/null; then
		docker rm -f fileforge-bot-api >/dev/null && ok "Removed the Bot API container"
	fi
	if command -v docker >/dev/null 2>&1 && docker ps -a --format '{{.Names}}' | grep -x fileforge-mongo >/dev/null; then
		if ask_yn "Also remove the local MongoDB container and ALL its data (/var/lib/fileforge-mongo)?" N; then
			docker rm -f fileforge-mongo >/dev/null
			rm -rf /var/lib/fileforge-mongo
			ok "Removed MongoDB and its data"
		else
			info "Kept the fileforge-mongo container and its data"
		fi
	fi
	rm -f /etc/systemd/system/fileforge.service /etc/logrotate.d/fileforge
	systemctl daemon-reload || true
	if [[ $DIR == /?*/?* && -f $DIR/bot/__main__.py ]]; then
		rm -rf "$DIR"
	else
		warn "Not deleting $DIR (it does not look like a FileForge install) — remove it by hand if needed."
	fi
	rm -rf /etc/fileforge /var/lib/fileforge /opt/fileforge-python
	if id -u "$SVC_USER" >/dev/null 2>&1; then userdel "$SVC_USER" 2>/dev/null || true; fi
	rm -f /usr/local/bin/fileforge
	ok "FileForge was removed. Thanks for using it!"
}

main() {
	local cmd=${1:-help}
	case "$cmd" in
	help | -h | --help | version | --version | -v) ;;
	*) need_root "$@" ;;
	esac
	shift || true
	case "$cmd" in
	start | stop | restart | status) cmd_service "$cmd" ;;
	logs) cmd_logs "$@" ;;
	update) cmd_update ;;
	config) cmd_config "$@" ;;
	backup) cmd_backup ;;
	clean) cmd_clean ;;
	restore) cmd_restore "$@" ;;
	doctor) cmd_doctor ;;
	version | --version | -v) cmd_version ;;
	uninstall) cmd_uninstall ;;
	help | -h | --help) usage ;;
	*)
		usage
		exit 2
		;;
	esac
}

main "$@"
