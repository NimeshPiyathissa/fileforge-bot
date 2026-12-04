#!/usr/bin/env bash
# =============================================================================
#  FileForge Installer — one command, fresh VPS to running bot
#  © Nimesh Piyathissa · MIT License · https://github.com/NimeshPiyathissa/fileforge-bot
#
#  bash <(curl -fsSL https://raw.githubusercontent.com/NimeshPiyathissa/fileforge-bot/main/install.sh)
#  sudo bash install.sh [options]          (from a local clone)
#  sudo bash install.sh --help
# =============================================================================
set -Eeuo pipefail

FF_VERSION="1.0.1"
DEFAULT_REPO="https://github.com/NimeshPiyathissa/fileforge-bot.git"
RAW_URL="https://raw.githubusercontent.com/NimeshPiyathissa/fileforge-bot/main/install.sh"
DEFAULT_BRANCH="main"
DEFAULT_DIR="/opt/fileforge"
SVC_USER="fileforge"
SVC_HOME="/var/lib/fileforge"
CONF_DIR="/etc/fileforge"
CONF_FILE="$CONF_DIR/fileforge.conf"
BACKUP_DIR="/opt/fileforge-backups"
PY_DIR="/opt/fileforge-python"
BOTAPI_DATA="/var/lib/telegram-bot-api"
LOG_FILE="/var/log/fileforge-install.log"
TOTAL_STEPS=9

# ----------------------------------------------------------------- options --
NONINTERACTIVE=0
ENV_FILE_ARG=""
REPO_ARG=""
BRANCH_ARG=""
DIR_ARG=""
SKIP_TG=0
NO_START=0
EXISTING_ARG=""
BOTAPI_ARG=""
MONGO_ARG=""
SWAP_ARG=""
LOGOUT_ARG=0
RECONFIGURE=0
RECONF_KEY=""
UPGRADE_SYSTEM=0
ORIG_ARGS=("$@")

usage() {
	cat <<'EOF'
FileForge Installer

Usage: sudo bash install.sh [options]

  --non-interactive, -y     never ask; take values from the environment / --env-file
  --env-file PATH           read settings (BOT_TOKEN, API_ID, ...) from this .env-style file
  --repo URL                git repository (default: the official FileForge repo)
  --branch NAME             branch to install (default: main)
  --dir PATH                install directory (default: /opt/fileforge)
  --existing MODE           install directory already exists: update | reinstall | cancel
  --bot-api MODE            local Telegram Bot API server: none | docker | source (default: none)
  --mongo MODE              local MongoDB when MONGO_URI is not given: docker | apt
  --swap yes|no             create a 2 GB swap file when RAM is below 1 GB
  --logout                  call logOut on the cloud Bot API (needed once for --bot-api docker|source)
  --skip-telegram-check     don't contact Telegram (no token / channel checks, no health check)
  --no-start                install everything but don't start the service
  --reconfigure [KEY]       only edit the settings of an existing install (used by `fileforge config`)
  --upgrade-system          refresh the service files, cleanup timer and `fileforge` command of an existing
                            install (run automatically by `fileforge update`)
  -h, --help                show this help

Non-interactive example:
  sudo BOT_TOKEN=... API_ID=... API_HASH=... OWNER_IDS=... MONGO_URI=... bash install.sh -y
EOF
}

while (($#)); do
	case "$1" in
	-y | --non-interactive) NONINTERACTIVE=1 ;;
	--env-file) ENV_FILE_ARG="${2:?--env-file needs a path}"; shift ;;
	--repo) REPO_ARG="${2:?--repo needs a URL}"; shift ;;
	--branch) BRANCH_ARG="${2:?--branch needs a name}"; shift ;;
	--dir) DIR_ARG="${2:?--dir needs a path}"; shift ;;
	--existing) EXISTING_ARG="${2:?--existing needs update|reinstall|cancel}"; shift ;;
	--bot-api) BOTAPI_ARG="${2:?--bot-api needs none|docker|source}"; shift ;;
	--mongo) MONGO_ARG="${2:?--mongo needs docker|apt}"; shift ;;
	--swap) SWAP_ARG="${2:?--swap needs yes|no}"; shift ;;
	--logout) LOGOUT_ARG=1 ;;
	--skip-telegram-check) SKIP_TG=1 ;;
	--no-start) NO_START=1 ;;
	--reconfigure)
		RECONFIGURE=1
		if [[ ${2:-} =~ ^[A-Z][A-Z0-9_]*$ ]]; then RECONF_KEY="$2"; shift; fi
		;;
	--upgrade-system) UPGRADE_SYSTEM=1 ;;
	-h | --help) usage; exit 0 ;;
	*) echo "Unknown option: $1 (see --help)" >&2; exit 2 ;;
	esac
	shift
done

# ------------------------------------------------------------------ output --
if [[ -t 1 ]]; then IS_TTY=1; else IS_TTY=0; fi
if [[ $IS_TTY == 1 && -z ${NO_COLOR:-} ]]; then
	BOLD=$'\033[1m' DIM=$'\033[2m' RED=$'\033[31m' GREEN=$'\033[32m' YELLOW=$'\033[33m'
	BLUE=$'\033[34m' MAGENTA=$'\033[35m' CYAN=$'\033[36m' RESET=$'\033[0m'
else
	BOLD="" DIM="" RED="" GREEN="" YELLOW="" BLUE="" MAGENTA="" CYAN="" RESET=""
fi
SPIN=("⠋" "⠙" "⠹" "⠸" "⠼" "⠴" "⠦" "⠧" "⠇" "⠏")
STEP_NO=0

banner() {
	printf '%s' "$MAGENTA$BOLD"
	cat <<'EOF'

   ███████╗██╗██╗     ███████╗███████╗ ██████╗ ██████╗  ██████╗ ███████╗
   ██╔════╝██║██║     ██╔════╝██╔════╝██╔═══██╗██╔══██╗██╔════╝ ██╔════╝
   █████╗  ██║██║     █████╗  █████╗  ██║   ██║██████╔╝██║  ███╗█████╗
   ██╔══╝  ██║██║     ██╔══╝  ██╔══╝  ██║   ██║██╔══██╗██║   ██║██╔══╝
   ██║     ██║███████╗███████╗██║     ╚██████╔╝██║  ██║╚██████╔╝███████╗
   ╚═╝     ╚═╝╚══════╝╚══════╝╚═╝      ╚═════╝ ╚═╝  ╚═╝ ╚═════╝ ╚══════╝
EOF
	printf '%s' "$RESET"
	printf '   %sFileForge Installer v%s%s  %s·  Rename · Edit · Download — a free Telegram bot%s\n' \
		"$CYAN$BOLD" "$FF_VERSION" "$RESET" "$DIM" "$RESET"
	printf '   %s© Nimesh Piyathissa%s\n\n' "$DIM" "$RESET"
}

step() {
	STEP_NO=$((STEP_NO + 1))
	printf '\n%s[%d/%d]%s %s%s%s\n' "$BLUE$BOLD" "$STEP_NO" "$TOTAL_STEPS" "$RESET" "$BOLD" "$1" "$RESET"
	log "=== [$STEP_NO/$TOTAL_STEPS] $1"
}
ok() { printf '  %s✔%s %s\n' "$GREEN" "$RESET" "$1"; log "OK: $1"; }
info() { printf '  %s•%s %s\n' "$CYAN" "$RESET" "$1"; log "INFO: $1"; }
warn() { printf '  %s!%s %s\n' "$YELLOW" "$RESET" "$1"; log "WARN: $1"; }
hint() { printf '    %s%s%s\n' "$DIM" "$1" "$RESET"; }
log() { printf '%s %s\n' "$(date '+%F %T')" "$1" >>"$LOG_FILE" 2>/dev/null || true; }

show_log_tail() {
	local line
	if [[ -s $LOG_FILE ]]; then
		printf '\n  %sLast lines of %s:%s\n' "$DIM" "$LOG_FILE" "$RESET"
		while IFS= read -r line; do printf '    %s\n' "$line"; done < <(tail -n 20 "$LOG_FILE" 2>/dev/null || true)
	fi
	printf '\n  Full log: %s%s%s\n' "$BOLD" "$LOG_FILE" "$RESET"
	return 0
}

die() {
	printf '\n  %s✖ %s%s\n' "$RED$BOLD" "$1" "$RESET" >&2
	log "FATAL: $1"
	exit 1
}

on_err() {
	local code=$? line=$1 cmd=$2
	trap - ERR
	printf '\n  %s✖ Unexpected error (exit %s) at line %s:%s %s\n' "$RED$BOLD" "$code" "$line" "$RESET" "$cmd" >&2
	log "ERROR line $line (exit $code): $cmd"
	show_log_tail >&2
	exit "$code"
}
trap 'on_err "$LINENO" "$BASH_COMMAND"' ERR
trap 'printf "\n  %sCancelled.%s\n" "$YELLOW" "$RESET"; exit 130' INT TERM

# _run "message" command [args...]: output -> log, spinner on screen, ✔ / ✖; returns the status
_run() {
	local msg=$1 pid i=0 start
	shift
	log "--- $msg: $*"
	start=$SECONDS
	if [[ $IS_TTY == 1 ]]; then
		(
			trap - ERR INT TERM
			"$@"
		) >>"$LOG_FILE" 2>&1 </dev/null &
		pid=$!
		while kill -0 "$pid" 2>/dev/null; do
			printf '\r  %s%s%s %s %s(%ds)%s\033[K' "$CYAN" "${SPIN[i % ${#SPIN[@]}]}" "$RESET" "$msg" "$DIM" \
				$((SECONDS - start)) "$RESET"
			i=$((i + 1))
			sleep 0.1
		done
		if wait "$pid"; then
			printf '\r  %s✔%s %s %s(%ds)%s\033[K\n' "$GREEN" "$RESET" "$msg" "$DIM" $((SECONDS - start)) "$RESET"
			log "OK: $msg"
			return 0
		fi
		printf '\r  %s✖%s %s\033[K\n' "$RED" "$RESET" "$msg"
	else
		printf '  … %s\n' "$msg"
		if (
			trap - ERR INT TERM
			"$@"
		) >>"$LOG_FILE" 2>&1 </dev/null; then
			printf '  ✔ %s (%ds)\n' "$msg" $((SECONDS - start))
			log "OK: $msg"
			return 0
		fi
		printf '  ✖ %s\n' "$msg"
	fi
	log "FAILED: $msg"
	return 1
}

# run: a failure stops the installer and shows the end of the log
run() {
	_run "$@" && return 0
	show_log_tail >&2
	exit 1
}

# try_run: a failure is only a warning
try_run() {
	_run "$@" && return 0
	warn "Continuing without it (details in $LOG_FILE)."
	return 1
}

# --------------------------------------------------------------- prompting --
TTY=/dev/tty
need_tty() {
	if [[ $NONINTERACTIVE == 0 ]] && ! { : <"$TTY"; } 2>/dev/null; then
		die "No terminal to ask questions on. Run it in a terminal, or use --non-interactive with --env-file."
	fi
}

# ask VAR "Question" [default]
ask() {
	local __var=$1 q=$2 def=${3-} ans=""
	printf '  %s?%s %s%s%s' "$CYAN" "$RESET" "$BOLD" "$q" "$RESET" >"$TTY"
	[[ -n $def ]] && printf ' %s[%s]%s' "$DIM" "$def" "$RESET" >"$TTY"
	printf ': ' >"$TTY"
	IFS= read -r ans <"$TTY" || ans=""
	ans=${ans#"${ans%%[![:space:]]*}"}
	ans=${ans%"${ans##*[![:space:]]}"}
	[[ -z $ans ]] && ans=$def
	printf -v "$__var" '%s' "$ans"
}

# ask_secret VAR "Question" [current value]: hidden input, Enter keeps the current value
ask_secret() {
	local __var=$1 q=$2 cur=${3-} ans=""
	printf '  %s?%s %s%s%s' "$CYAN" "$RESET" "$BOLD" "$q" "$RESET" >"$TTY"
	[[ -n $cur ]] && printf ' %s[Enter keeps %s]%s' "$DIM" "$(mask "$cur")" "$RESET" >"$TTY"
	printf ' %s(hidden)%s: ' "$DIM" "$RESET" >"$TTY"
	IFS= read -rs ans <"$TTY" || ans=""
	printf '\n' >"$TTY"
	ans=${ans//[[:space:]]/}
	[[ -z $ans ]] && ans=$cur
	printf -v "$__var" '%s' "$ans"
}

# ask_yn "Question" Y|N -> exit status 0 = yes
ask_yn() {
	local q=$1 def=${2:-Y} ans hintyn="Y/n"
	[[ $def == N ]] && hintyn="y/N"
	while true; do
		printf '  %s?%s %s%s%s %s(%s)%s: ' "$CYAN" "$RESET" "$BOLD" "$q" "$RESET" "$DIM" "$hintyn" "$RESET" >"$TTY"
		IFS= read -r ans <"$TTY" || ans=""
		ans=${ans:-$def}
		case "${ans,,}" in
		y | yes) return 0 ;;
		n | no) return 1 ;;
		esac
	done
}

# ask_choice VAR "Question" default option1 option2 ...  -> VAR = number of the chosen option
ask_choice() {
	local __var=$1 q=$2 def=$3 ans i
	shift 3
	printf '  %s?%s %s%s%s\n' "$CYAN" "$RESET" "$BOLD" "$q" "$RESET" >"$TTY"
	i=1
	for opt in "$@"; do
		printf '      %s%d)%s %s\n' "$BOLD" "$i" "$RESET" "$opt" >"$TTY"
		i=$((i + 1))
	done
	while true; do
		printf '    %sChoose [%s]:%s ' "$DIM" "$def" "$RESET" >"$TTY"
		IFS= read -r ans <"$TTY" || ans=""
		ans=${ans:-$def}
		if [[ $ans =~ ^[0-9]+$ ]] && ((ans >= 1 && ans <= $#)); then
			printf -v "$__var" '%s' "$ans"
			return 0
		fi
	done
}

mask() {
	local v=$1
	if ((${#v} <= 8)); then printf '••••'; else printf '%s••••%s' "${v:0:4}" "${v: -2}"; fi
}
mask_uri() { sed -E 's#(://[^:/@]+:)[^@]*@#\1••••@#' <<<"$1"; }

# ----------------------------------------------------------------- helpers --
OS_ID="" OS_VER="" OS_CODENAME="" ARCH="" HAS_SYSTEMD=0 APT_UPDATED=0
DIR="" REPO="" BRANCH="" BOT_USERNAME="" BOTAPI_MODE="none" MONGO_MODE="atlas"
VPY="" ENC_NOTE=""
declare -A CFG=()
declare -A CFG_SET=()

has() { command -v "$1" >/dev/null 2>&1; }

apt_get() {
	DEBIAN_FRONTEND=noninteractive apt-get -y -q -o DPkg::Lock::Timeout=600 \
		-o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold "$@"
}
apt_update() { apt_get update; }
apt_install() { apt_get install --no-install-recommends "$@"; }
ensure_apt_updated() {
	if [[ $APT_UPDATED == 0 ]]; then
		run "Refreshing package lists" apt_update
		APT_UPDATED=1
	fi
}

ffgit() {
	# root works on its own checkout; the global safe.directory entry covers clones owned by another user
	if ! git config --global --get-all safe.directory 2>/dev/null | grep -xF "$DIR" >/dev/null; then
		git config --global --add safe.directory "$DIR"
	fi
	git -C "$DIR" "$@"
}

cfg() { printf '%s' "${CFG[$1]-}"; }
setcfg() {
	CFG[$1]=$2
	CFG_SET[$1]=1
}

envfile_read() { # envfile_read FILE -> merges into CFG
	local k v py
	py=${VPY:-python3}
	while IFS= read -r -d '' k && IFS= read -r -d '' v; do
		CFG[$k]=$v
		CFG_SET[$k]=1
	done < <("$py" "$DIR/scripts/ff_envfile.py" read "$1")
}

# ================================================================= steps ===
preflight() {
	step "Checking the system"
	: >>"$LOG_FILE" 2>/dev/null || LOG_FILE="/tmp/fileforge-install.log"
	chmod 600 "$LOG_FILE" 2>/dev/null || true
	log "FileForge installer $FF_VERSION started: $*"

	[[ -r /etc/os-release ]] || die "Cannot detect the operating system (/etc/os-release is missing)."
	# shellcheck source=/dev/null
	OS_ID=$(. /etc/os-release && printf '%s' "${ID:-}")
	# shellcheck source=/dev/null
	OS_VER=$(. /etc/os-release && printf '%s' "${VERSION_ID:-}")
	# shellcheck source=/dev/null
	OS_CODENAME=$(. /etc/os-release && printf '%s' "${VERSION_CODENAME:-}")
	case "$OS_ID:$OS_VER" in
	ubuntu:20.04 | ubuntu:22.04 | ubuntu:24.04 | debian:12) ;;
	debian:11)
		die "Debian 11 reached end of life in August 2026 and its package mirrors are gone. Upgrade to Debian 12 (or use Ubuntu 24.04) and run the installer again."
		;;
	*)
		if [[ -n ${FF_ALLOW_UNSUPPORTED:-} ]]; then
			warn "Unsupported system $OS_ID $OS_VER — continuing because FF_ALLOW_UNSUPPORTED is set."
		else
			die "Unsupported system: ${OS_ID:-unknown} ${OS_VER:-}. FileForge supports Ubuntu 20.04/22.04/24.04 and Debian 12."
		fi
		;;
	esac
	case "$(uname -m)" in
	x86_64 | amd64) ARCH="amd64" ;;
	aarch64 | arm64) ARCH="arm64" ;;
	*) die "Unsupported CPU architecture: $(uname -m). FileForge supports x86_64 and arm64." ;;
	esac
	ok "System: ${OS_ID^} $OS_VER ($ARCH)"
	if [[ -d /run/systemd/system ]] && has systemctl; then HAS_SYSTEMD=1; fi
	[[ $HAS_SYSTEMD == 1 ]] || warn "systemd is not running here (container?) — the service will be installed but not started."

	if ! has curl; then
		run "Installing curl" bash -c 'DEBIAN_FRONTEND=noninteractive apt-get -y -q -o DPkg::Lock::Timeout=600 update && DEBIAN_FRONTEND=noninteractive apt-get -y -q -o DPkg::Lock::Timeout=600 install --no-install-recommends curl ca-certificates'
		APT_UPDATED=1
	fi

	local mem_mb disk_mb swap_mb target
	mem_mb=$(awk '/^MemTotal:/ {print int($2 / 1024)}' /proc/meminfo)
	swap_mb=$(awk '/^SwapTotal:/ {print int($2 / 1024)}' /proc/meminfo)
	if ((mem_mb < 1000)); then
		warn "Only ${mem_mb} MB RAM. Video editing and pip installs need about 1 GB."
		if ((swap_mb >= 1500)); then
			ok "Swap: ${swap_mb} MB"
		else
			local make_swap=0
			if [[ $NONINTERACTIVE == 1 ]]; then
				[[ $SWAP_ARG == yes ]] && make_swap=1
			elif ask_yn "Create a 2 GB swap file (/swapfile)?" Y; then
				make_swap=1
			fi
			if [[ $make_swap == 1 ]]; then
				try_run "Creating a 2 GB swap file" create_swap || true
			fi
		fi
	else
		ok "Memory: ${mem_mb} MB RAM, ${swap_mb} MB swap"
	fi

	target=${DIR_ARG:-$DEFAULT_DIR}
	target=$(dirname "$target")
	mkdir -p "$target"
	disk_mb=$(df -Pm "$target" | awk 'NR == 2 {print $4}')
	if ((disk_mb < 10240)); then
		warn "Only $((disk_mb / 1024)) GB free on $target. 4 GB files need at least 10 GB (download + output)."
	else
		ok "Disk: $((disk_mb / 1024)) GB free on $target"
	fi

	local host code bad=0
	for host in https://github.com https://pypi.org https://api.telegram.org; do
		if [[ $SKIP_TG == 1 && $host == *telegram* ]]; then continue; fi
		code=$(curl -sS -m 15 -o /dev/null -w '%{http_code}' "$host" 2>>"$LOG_FILE" || true)
		if [[ $code == 000 || -z $code ]]; then
			warn "Cannot reach $host"
			bad=1
		fi
	done
	[[ $bad == 0 ]] && ok "Internet: github.com, pypi.org$([[ $SKIP_TG == 1 ]] || printf ', api.telegram.org') reachable"
	[[ $bad == 0 ]] || die "No internet access to the hosts above. Check the VPS firewall / DNS and run the installer again."
}

create_swap() {
	if swapon --show=NAME --noheadings 2>/dev/null | grep -x /swapfile >/dev/null; then return 0; fi
	if [[ ! -f /swapfile ]]; then
		fallocate -l 2G /swapfile 2>/dev/null || dd if=/dev/zero of=/swapfile bs=1M count=2048 status=none
		chmod 600 /swapfile
		mkswap /swapfile
	fi
	swapon /swapfile
	grep -q '^/swapfile ' /etc/fstab || printf '/swapfile none swap sw 0 0\n' >>/etc/fstab
}

# ---------------------------------------------------------------------------
get_repo() {
	step "Getting FileForge"
	local def_repo=$DEFAULT_REPO def_branch=$DEFAULT_BRANCH script_dir
	script_dir=""
	if [[ -f ${BASH_SOURCE[0]} ]]; then script_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd); fi
	if [[ -n $script_dir && -f $script_dir/bot/__main__.py && -d $script_dir/.git ]]; then
		info "Running from a local clone: $script_dir"
		def_repo=$(git -c safe.directory="$script_dir" -C "$script_dir" remote get-url origin 2>/dev/null || printf '%s' "$script_dir")
		def_branch=$(git -c safe.directory="$script_dir" -C "$script_dir" rev-parse --abbrev-ref HEAD 2>/dev/null || printf '%s' "$DEFAULT_BRANCH")
		[[ $def_branch == HEAD ]] && def_branch=$DEFAULT_BRANCH
	fi
	REPO=${REPO_ARG:-$def_repo}
	BRANCH=${BRANCH_ARG:-$def_branch}
	DIR=${DIR_ARG:-$DEFAULT_DIR}
	if [[ $NONINTERACTIVE == 0 ]]; then
		hint "Press Enter to keep the value in [brackets]."
		ask REPO "GitHub repository URL" "$REPO"
		ask BRANCH "Branch" "$BRANCH"
		ask DIR "Install directory" "$DIR"
	fi
	[[ $DIR == /* ]] || die "The install directory must be an absolute path (got: $DIR)."
	DIR=${DIR%/}
	case "$DIR" in
	/?*/?*) ;;
	*) die "Choose a dedicated install directory such as /opt/fileforge (got: ${DIR:-/})." ;;
	esac
	[[ $BRANCH =~ ^[A-Za-z0-9._/-]+$ ]] || die "Invalid branch name: $BRANCH"

	if [[ -d $DIR/.git ]]; then
		local mode=${EXISTING_ARG:-}
		if [[ -z $mode && $NONINTERACTIVE == 1 ]]; then mode=update; fi
		if [[ -z $mode ]]; then
			local c
			ask_choice c "$DIR already has FileForge. What should I do?" 1 \
				"Update — git pull, keep settings and data" \
				"Reinstall — back up .env and data, fresh copy, restore them" \
				"Cancel"
			mode=$([[ $c == 1 ]] && echo update || ([[ $c == 2 ]] && echo reinstall) || echo cancel)
		fi
		case "$mode" in
		update)
			ffgit remote set-url origin "$REPO" 2>>"$LOG_FILE" || true
			run "Updating $DIR ($BRANCH)" ffgit_update
			;;
		reinstall)
			mkdir -p "$BACKUP_DIR"
			local stamp archive
			stamp=$(date +%Y%m%d-%H%M%S)
			archive="$BACKUP_DIR/fileforge-reinstall-$stamp.tar.gz"
			run "Backing up settings and data to $archive" backup_to "$archive"
			[[ $HAS_SYSTEMD == 1 ]] && systemctl stop fileforge 2>/dev/null || true
			run "Removing the old copy" rm -rf "$DIR"
			run "Downloading FileForge ($BRANCH)" git clone --branch "$BRANCH" "$REPO" "$DIR"
			run "Restoring settings and data" tar -xzf "$archive" -C "$DIR"
			;;
		*) die "Cancelled — nothing was changed." ;;
		esac
	elif [[ -d $DIR && -n "$(ls -A "$DIR" 2>/dev/null)" ]]; then
		die "$DIR exists and is not a FileForge checkout. Choose another directory with --dir or empty it."
	else
		run "Downloading FileForge ($BRANCH)" git_clone_fresh
	fi
	[[ -f $DIR/bot/__main__.py ]] || die "$DIR does not look like FileForge (bot/__main__.py is missing)."
	ok "FileForge $(cd "$DIR" && git -c safe.directory="$DIR" describe --tags --always 2>/dev/null || echo "$FF_VERSION") in $DIR"
}

git_clone_fresh() {
	if ! has git; then
		DEBIAN_FRONTEND=noninteractive apt-get -y -q -o DPkg::Lock::Timeout=600 update
		DEBIAN_FRONTEND=noninteractive apt-get -y -q -o DPkg::Lock::Timeout=600 install --no-install-recommends git ca-certificates
	fi
	mkdir -p "$(dirname "$DIR")"
	git clone --branch "$BRANCH" "$REPO" "$DIR"
}

ffgit_update() {
	ffgit fetch --tags origin "$BRANCH"
	ffgit checkout "$BRANCH"
	ffgit pull --ff-only origin "$BRANCH"
}

BACKUP_PATHS=(.env sessions config font_cache)
backup_to() {
	local archive=$1 p items=()
	for p in "${BACKUP_PATHS[@]}"; do [[ -e $DIR/$p ]] && items+=("$p"); done
	((${#items[@]})) || items=(--files-from=/dev/null)
	umask 077
	tar -czf "$archive" -C "$DIR" "${items[@]}"
	chmod 600 "$archive"
}

# ---------------------------------------------------------------------------
install_packages() {
	step "Installing system packages"
	ensure_apt_updated
	local pkgs=(git curl ca-certificates gnupg build-essential xz-utils unzip p7zip-full procps iproute2 logrotate
		python3 python3-venv python3-dev mediainfo aria2 fontconfig fonts-noto-core fonts-dejavu-core
		libraqm0 libfribidi0 libharfbuzz0b)
	run "Installing tools (git, build tools, mediainfo, aria2, 7-Zip, fonts, text shaping)" apt_install "${pkgs[@]}"
	install_ffmpeg
	if has rclone; then
		ok "rclone $(rclone version 2>/dev/null | head -n1 | awk '{print $2}') already installed"
	else
		run "Installing rclone" install_rclone
	fi
	install_python
}

ffmpeg_ok() { # ffmpeg_ok BIN -> 0 when it is >= 6 and has libass (ass, subtitles) and drawtext
	local bin=$1 major filters
	[[ -x $bin ]] || return 1
	major=$("$bin" -hide_banner -version 2>/dev/null | head -n1 | sed -nE 's/^ffmpeg version n?([0-9]+).*/\1/p')
	[[ -n $major ]] || major=99 # git builds report "N-12345-g..."
	((major >= 6)) || return 1
	filters=$("$bin" -hide_banner -filters 2>/dev/null | awk '{print $2}')
	grep -qx ass <<<"$filters" && grep -qx subtitles <<<"$filters" && grep -qx drawtext <<<"$filters"
}

install_ffmpeg() {
	local cur=""
	cur=$(command -v ffmpeg || true)
	if [[ -n $cur ]] && ffmpeg_ok "$cur"; then
		ok "ffmpeg $("$cur" -hide_banner -version | head -n1 | awk '{print $3}') with libass already installed"
		return 0
	fi
	local candidate major
	candidate=$(apt-cache policy ffmpeg 2>/dev/null | awk '/Candidate:/ {print $2}')
	major=$(sed -nE 's/^([0-9]+:)?([0-9]+).*/\2/p' <<<"$candidate")
	if [[ -n $major ]] && ((major >= 6)); then
		run "Installing ffmpeg $candidate from $OS_ID" apt_install ffmpeg
		if ffmpeg_ok "$(command -v ffmpeg)"; then
			ok "ffmpeg has libass + libharfbuzz (Sinhala text, subtitles)"
			return 0
		fi
		warn "The $OS_ID ffmpeg lacks libass/drawtext — installing a static build instead."
	else
		info "$OS_ID ships ffmpeg ${candidate:-?} (FileForge wants 6+ with libass) — using a static build"
	fi
	run "Installing static ffmpeg (BtbN build, libass + harfbuzz)" install_static_ffmpeg
	ffmpeg_ok /usr/local/bin/ffmpeg || die "The static ffmpeg build does not work on this system."
	ok "ffmpeg $(/usr/local/bin/ffmpeg -hide_banner -version | head -n1 | awk '{print $3}') with libass in /usr/local/bin"
}

install_static_ffmpeg() {
	local a url tmp
	a=$([[ $ARCH == arm64 ]] && echo linuxarm64 || echo linux64)
	url=$(curl -fsSL https://api.github.com/repos/BtbN/FFmpeg-Builds/releases/tags/latest |
		grep -oE "https://[^\"]+/ffmpeg-n[0-9.]+-latest-${a}-gpl-[0-9.]+\.tar\.xz" | sort -V | tail -n1 || true)
	[[ -n $url ]] || url="https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-${a}-gpl.tar.xz"
	echo "ffmpeg build: $url"
	tmp=$(mktemp -d)
	curl -fsSL --retry 3 -o "$tmp/ffmpeg.tar.xz" "$url"
	rm -rf /opt/ffmpeg-static
	mkdir -p /opt/ffmpeg-static
	tar -xJf "$tmp/ffmpeg.tar.xz" -C /opt/ffmpeg-static --strip-components=1
	rm -rf "$tmp"
	ln -sf /opt/ffmpeg-static/bin/ffmpeg /usr/local/bin/ffmpeg
	ln -sf /opt/ffmpeg-static/bin/ffprobe /usr/local/bin/ffprobe
	hash -r
}

install_rclone() {
	local rc=0
	curl -fsSL https://rclone.org/install.sh | bash || rc=$?
	# the rclone script exits with 3 when the newest version is already installed
	[[ $rc == 0 || $rc == 3 ]]
}

PY_BIN=""
# 3.12+: early 3.11 releases (Debian 12 ships 3.11.2) have a typing bug that breaks current pydantic/aiogram
python_ok() { "$1" -c 'import sys, ensurepip; sys.exit(0 if sys.version_info >= (3, 12) else 1)' >/dev/null 2>&1; }

install_python() {
	local c
	for c in python3.13 python3.12 python3; do
		if has "$c" && python_ok "$(command -v "$c")"; then
			PY_BIN=$(command -v "$c")
			ok "Python $("$PY_BIN" -c 'import platform; print(platform.python_version())') ($PY_BIN)"
			return 0
		fi
	done
	info "$OS_ID $OS_VER has Python $(python3 -c 'import platform; print(platform.python_version())' 2>/dev/null || echo '?'); FileForge uses 3.12+ here"
	run "Installing Python 3.12 (uv standalone build in $PY_DIR)" install_uv_python
	PY_BIN=$(cat "$PY_DIR/.python-path")
	python_ok "$PY_BIN" || die "Python 3.12 could not be installed."
	ok "Python $("$PY_BIN" -c 'import platform; print(platform.python_version())') ($PY_BIN)"
}

install_uv_python() {
	# Why uv: deadsnakes only covers Ubuntu, while uv's standalone CPython builds work the same way on every
	# supported Ubuntu/Debian release and on both x86_64 and arm64.
	if ! has uv; then
		curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin UV_NO_MODIFY_PATH=1 \
			INSTALLER_NO_MODIFY_PATH=1 sh
	fi
	export UV_PYTHON_INSTALL_DIR=$PY_DIR UV_PYTHON_PREFERENCE=only-managed
	uv python install 3.12
	uv python find 3.12 >"$PY_DIR/.python-path"
	chmod -R a+rX "$PY_DIR"
}

# ---------------------------------------------------------------------------
botapi_step() {
	step "Local Telegram Bot API server (optional)"
	BOTAPI_MODE=${BOTAPI_ARG:-}
	if [[ -z $BOTAPI_MODE && -f $CONF_FILE ]]; then
		# shellcheck source=/dev/null
		BOTAPI_MODE=$(. "$CONF_FILE" && printf '%s' "${FF_BOT_API:-}")
	fi
	if [[ $NONINTERACTIVE == 0 && -z $BOTAPI_ARG ]]; then
		hint "Not needed: without it the bot uses api.telegram.org and Pyrofork (MTProto) moves every file, up to 4 GB."
		hint "A local server only makes the menus a little faster on busy bots."
		local c def=1
		[[ $BOTAPI_MODE == docker ]] && def=2
		[[ $BOTAPI_MODE == source ]] && def=3
		ask_choice c "Run a local Telegram Bot API server?" "$def" \
			"No — use the cloud Bot API (recommended)" \
			"Yes, with Docker (aiogram/telegram-bot-api image, ~1 minute)" \
			"Yes, build from source (10–40 minutes, needs 2 GB+ RAM/swap)"
		BOTAPI_MODE=$([[ $c == 1 ]] && echo none || ([[ $c == 2 ]] && echo docker) || echo source)
	fi
	BOTAPI_MODE=${BOTAPI_MODE:-none}
	case "$BOTAPI_MODE" in
	none) ok "Using the cloud Bot API (USE_LOCAL_BOT_API=false)" ;;
	docker | source)
		if ss -ltnH 2>/dev/null | awk '{print $4}' | grep -E '[:.]8081$' >/dev/null && ! botapi_is_ours; then
			die "Port 8081 is already in use by another program. Free it, or choose the cloud Bot API."
		fi
		if [[ $BOTAPI_MODE == docker ]]; then
			install_docker
			if [[ $HAS_SYSTEMD == 1 ]]; then
				run "Pulling aiogram/telegram-bot-api" docker pull aiogram/telegram-bot-api:latest
			else
				warn "Docker can't run without systemd here — the Bot API container will not be started."
			fi
		else
			local mem_mb
			mem_mb=$(awk '/^(MemTotal|SwapTotal):/ {s += $2} END {print int(s / 1024)}' /proc/meminfo)
			((mem_mb < 2000)) && warn "RAM + swap is ${mem_mb} MB; the build may fail below 2 GB (add swap with --swap yes)."
			if [[ -x /usr/local/bin/telegram-bot-api ]]; then
				ok "telegram-bot-api already built ($(/usr/local/bin/telegram-bot-api --version 2>/dev/null | head -n1 || echo installed))"
			else
				info "Building telegram-bot-api from source — this usually takes 10–40 minutes."
				run "Installing build dependencies" apt_install make git zlib1g-dev libssl-dev gperf cmake g++
				run "Building telegram-bot-api (be patient)" build_botapi
			fi
		fi
		mkdir -p "$BOTAPI_DATA"
		;;
	*) die "--bot-api must be none, docker or source" ;;
	esac
}

botapi_is_ours() {
	{ [[ $HAS_SYSTEMD == 1 ]] && systemctl is-active --quiet telegram-bot-api 2>/dev/null; } ||
		{ has docker && docker ps --format '{{.Names}}' 2>/dev/null | grep -x fileforge-bot-api >/dev/null; }
}

build_botapi() {
	local src=/usr/local/src/telegram-bot-api jobs mem_gb
	if [[ -d $src/.git ]]; then
		git -C "$src" pull --ff-only
		git -C "$src" submodule update --init --recursive
	else
		git clone --recursive https://github.com/tdlib/telegram-bot-api.git "$src"
	fi
	mem_gb=$(awk '/^(MemTotal|SwapTotal):/ {s += $2} END {print int(s / 1024 / 1024)}' /proc/meminfo)
	jobs=$((mem_gb / 3))
	((jobs < 1)) && jobs=1
	((jobs > $(nproc))) && jobs=$(nproc)
	rm -rf "$src/build"
	mkdir -p "$src/build"
	cmake -S "$src" -B "$src/build" -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX:PATH=/usr/local
	cmake --build "$src/build" --target install -j "$jobs"
	strip /usr/local/bin/telegram-bot-api || true
}

install_docker() {
	if has docker; then
		ok "Docker $(docker --version | awk '{print $3}' | tr -d ,) already installed"
	else
		run "Installing Docker (get.docker.com)" bash -c 'curl -fsSL https://get.docker.com | sh'
	fi
	if [[ $HAS_SYSTEMD == 1 ]]; then systemctl enable --now docker >>"$LOG_FILE" 2>&1 || true; fi
}

# ---------------------------------------------------------------------------
python_env() {
	step "Python environment"
	VPY="$DIR/.venv/bin/python"
	if [[ -x $VPY ]] && ! python_ok "$VPY"; then
		info "Recreating the virtual environment (old Python)"
		rm -rf "$DIR/.venv"
	fi
	if [[ ! -x $VPY ]]; then
		run "Creating the virtual environment" "$PY_BIN" -m venv "$DIR/.venv"
	else
		ok "Virtual environment exists"
	fi
	run "Upgrading pip" "$VPY" -m pip install --upgrade pip wheel setuptools
	run "Installing Python packages (aiogram, pyrofork, yt-dlp, PyMuPDF, ...)" \
		"$VPY" -m pip install --upgrade -r "$DIR/requirements.txt"
	run "Checking the imports" "$VPY" "$DIR/scripts/ff_check.py" imports
	run "Pre-compiling" "$VPY" -m compileall -q "$DIR/bot" "$DIR/scripts"
	ok "yt-dlp $("$VPY" -c 'from yt_dlp.version import __version__ as v; print(v)' 2>/dev/null)"
}

# ================================================================ config ===
ENV_KEYS=(BOT_TOKEN API_ID API_HASH OWNER_IDS MONGO_URI MONGO_DB DUMP_CHANNEL PREMIUM_SESSION MAX_FILE_SIZE
	DEFAULT_UPLOAD MAX_TASKS_PER_USER MAX_BULK_LINKS MAX_PARALLEL_DOWNLOADS MAX_ENCODES MAX_VIDEO_DURATION
	GLOBAL_CONCURRENCY GDRIVE_CREDENTIALS RCLONE_CONFIG FSUB_CHANNEL LOG_CHANNEL ENCRYPTION_KEY USE_LOCAL_BOT_API
	BOT_API_URL BOT_API_STAT_URL PRIVACY_CONTACT RCLONE_REMOTE RCLONE_PATH GDRIVE_FOLDER_ID GDRIVE_INDEX_URL
	REDIS_URL FFMPEG_BIN FFPROBE_BIN BOT_VERSION)

valid() { # valid KEY VALUE
	local k=$1 v=$2
	case "$k" in
	BOT_TOKEN) [[ $v =~ ^[0-9]{6,12}:[A-Za-z0-9_-]{30,}$ ]] ;;
	API_ID) [[ $v =~ ^[0-9]{3,12}$ ]] ;;
	API_HASH) [[ $v =~ ^[0-9a-fA-F]{32}$ ]] ;;
	OWNER_IDS) [[ $v =~ ^[0-9]{3,15}([[:space:],]+[0-9]{3,15})*$ ]] ;;
	MONGO_URI) [[ $v =~ ^mongodb(\+srv)?://[^[:space:]]+$ ]] ;;
	DUMP_CHANNEL) [[ -z $v || $v =~ ^-100[0-9]{5,}$ ]] ;;
	FSUB_CHANNEL | LOG_CHANNEL) [[ -z $v || $v =~ ^-100[0-9]{5,}$ || $v =~ ^@?[A-Za-z][A-Za-z0-9_]{3,}$ ]] ;;
	PREMIUM_SESSION) [[ -z $v || $v =~ ^[A-Za-z0-9_-]{100,}=*$ ]] ;;
	MAX_FILE_SIZE) [[ -z $v || ${v^^} =~ ^[0-9]+(\.[0-9]+)?[[:space:]]*(MB|GB|M|G)$ ]] ;;
	MAX_VIDEO_DURATION) [[ $v =~ ^[0-9]+[smhSMH]?$ ]] ;;
	MAX_TASKS_PER_USER | MAX_BULK_LINKS | MAX_PARALLEL_DOWNLOADS | MAX_ENCODES | GLOBAL_CONCURRENCY) [[ $v =~ ^[1-9][0-9]{0,4}$ ]] ;;
	DEFAULT_UPLOAD) [[ $v == Telegram || $v == "Gdrive API" || $v == Rclone ]] ;;
	*) [[ $v != *"'"* && $v != *$'\n'* ]] ;;
	esac
}

# prompt_value KEY "Question" "how to get it" [secret]
prompt_value() {
	local k=$1 q=$2 how=$3 secret=${4:-} v
	while true; do
		hint "$how"
		if [[ -n $secret ]]; then ask_secret v "$q" "$(cfg "$k")"; else ask v "$q" "$(cfg "$k")"; fi
		if valid "$k" "$v"; then
			setcfg "$k" "$v"
			return 0
		fi
		warn "That doesn't look right — try again."
	done
}

check_token() {
	local name
	if [[ $SKIP_TG == 1 ]]; then
		BOT_USERNAME=""
		return 0
	fi
	if name=$(FF_TOKEN="$(cfg BOT_TOKEN)" "$VPY" "$DIR/scripts/ff_check.py" token 2>&1); then
		BOT_USERNAME=$name
		return 0
	fi
	warn "Telegram rejected the token: $name"
	return 1
}

ask_token() {
	while true; do
		prompt_value BOT_TOKEN "BOT_TOKEN" "From @BotFather → /newbot (or /token for an existing bot). Looks like 123456789:AA..." secret
		check_token || continue
		if [[ $SKIP_TG == 1 ]]; then return 0; fi
		ok "Token belongs to @$BOT_USERNAME"
		ask_yn "Is @$BOT_USERNAME the right bot?" Y && return 0
	done
}

ask_mongo() {
	local c def=1 cur
	cur=$(cfg MONGO_URI)
	[[ $cur == mongodb://127.0.0.1:27017* || $cur == mongodb://localhost:27017* ]] && def=2
	hint "MongoDB stores users, settings and the queue."
	ask_choice c "Database" "$def" \
		"MongoDB Atlas (free M0 cluster) or any other mongodb:// URI" \
		"Local MongoDB on this server"
	if [[ $c == 2 ]]; then
		install_local_mongo || return 1
		setcfg MONGO_URI "mongodb://127.0.0.1:27017"
	else
		[[ $cur == mongodb://127.0.0.1:27017* ]] && CFG[MONGO_URI]=""
		prompt_value MONGO_URI "MONGO_URI" "Atlas → Database → Connect → Drivers. mongodb+srv://USER:PASSWORD@cluster0.xxxx.mongodb.net/" secret
		MONGO_MODE=atlas
	fi
	check_mongo
}

check_mongo() {
	local out
	if out=$(FF_MONGO="$(cfg MONGO_URI)" "$VPY" "$DIR/scripts/ff_check.py" mongo 2>&1); then
		ok "MongoDB connection works"
		return 0
	fi
	warn "Could not connect to MongoDB: ${out:0:300}"
	if [[ $(cfg MONGO_URI) == mongodb+srv://* ]]; then
		hint "Atlas only accepts connections from allowed IPs: Atlas → Security → Network Access → Add IP Address"
		hint "and add this server's IP ($(curl -fsS -m 10 https://api.ipify.org 2>/dev/null || echo 'see your VPS panel')). Also check the user/password."
	fi
	return 1
}

install_local_mongo() {
	local method=${MONGO_ARG:-} c avx=1
	if [[ $ARCH == amd64 ]] && ! grep -qw avx /proc/cpuinfo; then avx=0; fi
	if [[ -z $method && $NONINTERACTIVE == 0 ]]; then
		ask_choice c "Install MongoDB with" 1 "Docker (mongo image, data in /var/lib/fileforge-mongo)" \
			"Official MongoDB apt repository (mongod service)"
		method=$([[ $c == 1 ]] && echo docker || echo apt)
	fi
	method=${method:-docker}
	if [[ $HAS_SYSTEMD == 0 ]]; then
		warn "A local MongoDB needs systemd — use Atlas in containers."
		return 1
	fi
	if [[ $method == apt ]]; then
		[[ $avx == 1 ]] || { warn "This CPU has no AVX, which MongoDB 5+ needs. Use Docker (MongoDB 4.4) or Atlas."; return 1; }
		[[ $ARCH == arm64 && $OS_ID == debian ]] && { warn "MongoDB has no arm64 packages for Debian. Use Docker or Atlas."; return 1; }
		if has mongod; then
			ok "MongoDB already installed"
		else
			run "Installing MongoDB from the official repository" install_mongo_apt
		fi
		systemctl enable --now mongod >>"$LOG_FILE" 2>&1
		MONGO_MODE=apt
	else
		install_docker
		local image="mongo:7"
		if [[ $avx == 0 ]]; then
			image="mongo:4.4"
			warn "No AVX on this CPU — using MongoDB 4.4 (the last version that runs without AVX)."
		fi
		run "Starting MongoDB ($image) in Docker" start_mongo_docker "$image"
		MONGO_MODE=docker
	fi
	run "Waiting for MongoDB" wait_for_port 27017 60
}

install_mongo_apt() {
	local ver=8.0 key list
	[[ $OS_ID == debian && $OS_VER == 11 ]] && ver=7.0
	key=/usr/share/keyrings/mongodb-server-$ver.gpg
	curl -fsSL "https://www.mongodb.org/static/pgp/server-$ver.asc" | gpg --batch --yes --dearmor -o "$key"
	if [[ $OS_ID == ubuntu ]]; then
		list="deb [ arch=amd64,arm64 signed-by=$key ] https://repo.mongodb.org/apt/ubuntu $OS_CODENAME/mongodb-org/$ver multiverse"
	else
		list="deb [ signed-by=$key ] https://repo.mongodb.org/apt/debian $OS_CODENAME/mongodb-org/$ver main"
	fi
	printf '%s\n' "$list" >/etc/apt/sources.list.d/mongodb-org-$ver.list
	apt_update
	apt_install mongodb-org
}

start_mongo_docker() {
	mkdir -p /var/lib/fileforge-mongo
	if docker ps -a --format '{{.Names}}' | grep -x fileforge-mongo >/dev/null; then
		docker start fileforge-mongo
	else
		docker run -d --name fileforge-mongo --restart unless-stopped -p 127.0.0.1:27017:27017 \
			-v /var/lib/fileforge-mongo:/data/db "$1"
	fi
}

wait_for_port() {
	local port=$1 limit=$2 i
	for ((i = 0; i < limit; i++)); do
		if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then return 0; fi
		sleep 1
	done
	return 1
}

ask_dump_channel() {
	while true; do
		hint "Optional. A channel where the bot and the 4 GB account are admins; needed for uploads over 2 GB."
		hint "Forward a channel post to @userinfobot to see its id (starts with -100). Enter '-' to leave it empty."
		local v
		ask v "DUMP_CHANNEL" "$(cfg DUMP_CHANNEL)"
		[[ $v == - ]] && v=""
		if ! valid DUMP_CHANNEL "$v"; then
			warn "Channel ids start with -100."
			continue
		fi
		setcfg DUMP_CHANNEL "$v"
		[[ -z $v || $SKIP_TG == 1 ]] && return 0
		local out
		if out=$(FF_TOKEN="$(cfg BOT_TOKEN)" FF_CHAT="$v" "$VPY" "$DIR/scripts/ff_check.py" admin 2>&1); then
			ok "The bot is an admin in $v"
			return 0
		fi
		warn "Channel check failed: $out"
		hint "Add the bot to the channel as an administrator, then try again."
		ask_yn "Keep $v anyway?" N && return 0
	done
}

ask_session() {
	local c def=3
	[[ -n $(cfg PREMIUM_SESSION) ]] && def=1
	hint "Optional. A Pyrofork session of a Telegram Premium account lets the bot upload files from 2 GB to 4 GB."
	ask_choice c "PREMIUM_SESSION (4 GB uploads)" "$def" \
		"Paste an existing session string$([[ -n $(cfg PREMIUM_SESSION) ]] && printf ' (Enter keeps the current one)')" \
		"Generate one now (log in with the account's phone number)" \
		"Skip — files up to 2 GB"
	case "$c" in
	1) prompt_value PREMIUM_SESSION "PREMIUM_SESSION" "From scripts/gen_session.py on any computer." secret ;;
	2)
		local tmp
		tmp=$(mktemp)
		info "Log in with the Premium account (Telegram sends the code to that account)."
		# /dev/tty is both the keyboard and the screen of the login prompt
		# shellcheck disable=SC2094
		if API_ID="$(cfg API_ID)" API_HASH="$(cfg API_HASH)" FF_SESSION_OUT="$tmp" \
			"$VPY" "$DIR/scripts/gen_session.py" <"$TTY" >"$TTY" 2>&1 && [[ -s $tmp ]]; then
			setcfg PREMIUM_SESSION "$(cat "$tmp")"
			ok "Session generated"
		else
			warn "The session was not created — continuing without it."
		fi
		rm -f "$tmp"
		;;
	*) setcfg PREMIUM_SESSION "" ;;
	esac
	if [[ -n $(cfg PREMIUM_SESSION) ]]; then
		setcfg MAX_FILE_SIZE 4GB
		if [[ -z $(cfg DUMP_CHANNEL) ]]; then
			warn "4 GB uploads also need DUMP_CHANNEL (the account and the bot as admins)."
		fi
	else
		setcfg MAX_FILE_SIZE 2GB
	fi
}

ask_encryption_key() {
	local cur c
	cur=$(cfg ENCRYPTION_KEY)
	if [[ -n $cur ]]; then
		ENC_NOTE="kept"
		return 0
	fi
	if [[ ${CFG_SET[ENCRYPTION_KEY]-} == 1 && ($NONINTERACTIVE == 1 || -f $DIR/.env) ]]; then
		ENC_NOTE="derived from BOT_TOKEN"
		return 0
	fi
	if [[ $NONINTERACTIVE == 1 ]]; then
		setcfg ENCRYPTION_KEY "$("$VPY" "$DIR/scripts/ff_check.py" fernet)"
		ENC_NOTE="generated"
		return 0
	fi
	hint "ENCRYPTION_KEY protects stored rclone.conf / Google Drive tokens in the database."
	hint "Moving an existing bot? Use the same key it had — or option 3 if its ENCRYPTION_KEY was empty."
	ask_choice c "ENCRYPTION_KEY" 1 "Generate a new key (new bot / new database)" "Paste the key of my existing install" \
		"Leave empty — derive it from BOT_TOKEN, like an install whose key was empty"
	case "$c" in
	1)
		setcfg ENCRYPTION_KEY "$("$VPY" "$DIR/scripts/ff_check.py" fernet)"
		ENC_NOTE="generated"
		;;
	2)
		local v
		while true; do
			ask_secret v "ENCRYPTION_KEY" ""
			[[ $v =~ ^[A-Za-z0-9_-]{43}=$ ]] && break
			warn "A Fernet key is 44 characters ending with '='."
		done
		setcfg ENCRYPTION_KEY "$v"
		ENC_NOTE="pasted"
		;;
	*)
		setcfg ENCRYPTION_KEY ""
		ENC_NOTE="derived from BOT_TOKEN"
		;;
	esac
}

ask_limits() {
	if ask_yn "Customise limits? (defaults: 20 tasks/user, 200 bulk links, 3 parallel downloads, 1 encode, 6h videos)" N; then
		prompt_value MAX_TASKS_PER_USER "MAX_TASKS_PER_USER" "Tasks one user can have in the queue."
		prompt_value MAX_BULK_LINKS "MAX_BULK_LINKS" "Links per bulk job."
		prompt_value MAX_PARALLEL_DOWNLOADS "MAX_PARALLEL_DOWNLOADS" "Downloads running at once per user."
		prompt_value MAX_ENCODES "MAX_ENCODES" "Video encodes running at once on this server (1 per 2 CPU cores is safe)."
		prompt_value MAX_VIDEO_DURATION "MAX_VIDEO_DURATION" "Longest video the editor accepts, e.g. 6h or 90m."
		prompt_value GLOBAL_CONCURRENCY "GLOBAL_CONCURRENCY" "Tasks running at once for all users together."
		prompt_value MAX_FILE_SIZE "MAX_FILE_SIZE" "Largest file per task, e.g. 2GB or 4GB."
	fi
}

ask_optional() {
	if ! ask_yn "Configure optional extras (Google Drive, rclone, force-subscribe, log channel)?" N; then return 0; fi
	local p
	hint "Path of a Google Drive token.pickle or service-account .json on this server (Enter to skip)."
	ask p "Google Drive credentials file" ""
	if [[ -n $p ]]; then
		if [[ -f $p ]]; then
			local name
			name=$(basename "$p")
			install -D -m 600 -o "$SVC_USER" -g "$SVC_USER" "$p" "$DIR/config/$name"
			setcfg GDRIVE_CREDENTIALS "config/$name"
			ok "Copied to config/$name"
			ask p "GDRIVE_FOLDER_ID (folder uploads go to, optional)" "$(cfg GDRIVE_FOLDER_ID)"
			setcfg GDRIVE_FOLDER_ID "$p"
		else
			warn "$p does not exist — skipped."
		fi
	fi
	hint "Path of an rclone.conf on this server (Enter to skip)."
	ask p "rclone.conf" ""
	if [[ -n $p ]]; then
		if [[ -f $p ]]; then
			install -D -m 600 -o "$SVC_USER" -g "$SVC_USER" "$p" "$DIR/config/rclone.conf"
			setcfg RCLONE_CONFIG "config/rclone.conf"
			ok "Copied to config/rclone.conf"
			ask p "RCLONE_REMOTE (remote name in that file)" "$(cfg RCLONE_REMOTE)"
			setcfg RCLONE_REMOTE "$p"
		else
			warn "$p does not exist — skipped."
		fi
	fi
	local v
	while true; do
		hint "Users must join this channel first (@username or -100 id, the bot must be an admin). '-' = none."
		ask v "FSUB_CHANNEL" "$(cfg FSUB_CHANNEL)"
		[[ $v == - ]] && v=""
		valid FSUB_CHANNEL "$v" && break
		warn "Use @username or a -100 id."
	done
	setcfg FSUB_CHANNEL "$v"
	while true; do
		hint "Errors are posted to this channel (bot must be an admin). '-' = none."
		ask v "LOG_CHANNEL" "$(cfg LOG_CHANNEL)"
		[[ $v == - ]] && v=""
		valid LOG_CHANNEL "$v" && break
		warn "Use @username or a -100 id."
	done
	setcfg LOG_CHANNEL "$v"
}

summary() {
	local rows=(
		"Bot|$([[ -n $BOT_USERNAME ]] && printf '@%s' "$BOT_USERNAME" || printf '(not checked)')"
		"BOT_TOKEN|$(mask "$(cfg BOT_TOKEN)")"
		"API_ID|$(cfg API_ID)"
		"API_HASH|$(mask "$(cfg API_HASH)")"
		"OWNER_IDS|$(cfg OWNER_IDS)"
		"MONGO_URI|$(mask_uri "$(cfg MONGO_URI)")"
		"DUMP_CHANNEL|$(cfg DUMP_CHANNEL)"
		"PREMIUM_SESSION|$([[ -n $(cfg PREMIUM_SESSION) ]] && echo set || echo '—')"
		"MAX_FILE_SIZE|$(cfg MAX_FILE_SIZE)"
		"DEFAULT_UPLOAD|$(cfg DEFAULT_UPLOAD)"
		"Bot API|$([[ $BOTAPI_MODE == none ]] && echo 'cloud (api.telegram.org)' || echo "local server ($BOTAPI_MODE)")"
		"ENCRYPTION_KEY|${ENC_NOTE:-kept}"
	)
	printf '\n  %s┌─ Summary ─────────────────────────────────────────────────%s\n' "$DIM" "$RESET"
	local r
	for r in "${rows[@]}"; do
		printf '  %s│%s %-16s %s\n' "$DIM" "$RESET" "${r%%|*}" "${r#*|}"
	done
	printf '  %s└───────────────────────────────────────────────────────────%s\n\n' "$DIM" "$RESET"
}

load_known_env() { # values from the process environment (known keys only) and --env-file
	local k
	for k in "${ENV_KEYS[@]}" OWNER_ID; do
		if [[ -n ${!k+x} ]]; then
			CFG[$k]=${!k}
			CFG_SET[$k]=1
		fi
	done
	if [[ -n $ENV_FILE_ARG ]]; then
		[[ -r $ENV_FILE_ARG ]] || die "Cannot read --env-file $ENV_FILE_ARG"
		envfile_read "$ENV_FILE_ARG"
	fi
	if [[ -z $(cfg OWNER_IDS) && -n $(cfg OWNER_ID) ]]; then setcfg OWNER_IDS "$(cfg OWNER_ID)"; fi
	unset 'CFG[OWNER_ID]'
}

configure() {
	step "Configuration"
	if [[ -f $DIR/.env ]]; then envfile_read "$DIR/.env"; fi
	load_known_env
	[[ -n $(cfg DEFAULT_UPLOAD) ]] || setcfg DEFAULT_UPLOAD Telegram
	[[ -n $(cfg MAX_TASKS_PER_USER) ]] || setcfg MAX_TASKS_PER_USER 20

	if [[ $NONINTERACTIVE == 1 ]]; then
		configure_noninteractive
	elif [[ -n $RECONF_KEY ]]; then
		configure_one "$RECONF_KEY"
	else
		local keep=0
		if [[ -f $DIR/.env && -n $(cfg BOT_TOKEN) && $RECONFIGURE == 0 ]]; then
			info "Found an existing $DIR/.env"
			ask_yn "Keep the existing settings?" Y && keep=1
		fi
		if [[ $keep == 1 ]]; then
			check_token || warn "Could not verify the token of the existing .env."
			ENC_NOTE="kept"
		else
			while true; do
				configure_all
				summary
				ask_yn "Save and continue?" Y && break
				info "Let's go through it again (Enter keeps each answer)."
			done
		fi
	fi
	set_bot_api_env
	set_binaries_env
	setcfg BOT_VERSION "$FF_VERSION"
	write_env
	ok "Settings saved to $DIR/.env (mode 600, owner $SVC_USER)"
}

configure_all() {
	ask_token
	prompt_value API_ID "API_ID" "https://my.telegram.org → API development tools → App api_id (numbers)."
	prompt_value API_HASH "API_HASH" "Same page → App api_hash (32 characters)." secret
	prompt_value OWNER_IDS "OWNER_ID" "Your Telegram user id — send /start to @userinfobot. Several ids: separate with commas."
	setcfg OWNER_IDS "$(tr -s ' ,' ',' <<<"$(cfg OWNER_IDS)")"
	until ask_mongo; do ask_yn "Try the database again?" Y || break; done
	ask_dump_channel
	ask_session
	local c def=1
	[[ $(cfg DEFAULT_UPLOAD) == "Gdrive API" ]] && def=2
	[[ $(cfg DEFAULT_UPLOAD) == Rclone ]] && def=3
	ask_choice c "DEFAULT_UPLOAD (where new users' files go; each user can change it)" "$def" \
		"Telegram" "Gdrive API (needs Google Drive credentials)" "Rclone (needs rclone.conf)"
	setcfg DEFAULT_UPLOAD "$([[ $c == 1 ]] && echo Telegram || ([[ $c == 2 ]] && echo 'Gdrive API') || echo Rclone)"
	ask_limits
	ask_optional
	ask_encryption_key
}

configure_one() {
	local k=$1
	case "$k" in
	BOT_TOKEN) ask_token ;;
	API_ID) prompt_value API_ID "API_ID" "https://my.telegram.org → API development tools." ;;
	API_HASH) prompt_value API_HASH "API_HASH" "https://my.telegram.org → API development tools." secret ;;
	OWNER_IDS | OWNER_ID) prompt_value OWNER_IDS "OWNER_ID" "Your Telegram user id (@userinfobot). Several: separate with commas." ;;
	MONGO_URI) until ask_mongo; do ask_yn "Try again?" Y || break; done ;;
	DUMP_CHANNEL) ask_dump_channel ;;
	PREMIUM_SESSION) ask_session ;;
	ENCRYPTION_KEY)
		warn "Changing ENCRYPTION_KEY makes secrets already stored in the database unreadable."
		CFG[ENCRYPTION_KEY]=""
		ask_encryption_key
		;;
	*)
		local secret="" v
		[[ $k =~ (TOKEN|HASH|SESSION|KEY|URI|PASSWORD|SECRET) ]] && secret=1
		while true; do
			if [[ -n $secret ]]; then ask_secret v "$k" "$(cfg "$k")"; else ask v "$k (Enter keeps, '-' clears)" "$(cfg "$k")"; fi
			[[ $v == - ]] && v=""
			valid "$k" "$v" && break
			warn "Invalid value for $k."
		done
		setcfg "$k" "$v"
		;;
	esac
	ENC_NOTE=${ENC_NOTE:-kept}
}

configure_noninteractive() {
	local missing=() k
	for k in BOT_TOKEN API_ID API_HASH OWNER_IDS; do
		[[ -n $(cfg "$k") ]] || missing+=("$k")
	done
	if [[ -z $(cfg MONGO_URI) ]]; then
		if [[ -n $MONGO_ARG ]]; then
			install_local_mongo || die "Local MongoDB could not be installed."
			setcfg MONGO_URI "mongodb://127.0.0.1:27017"
		else
			missing+=("MONGO_URI (or --mongo docker|apt)")
		fi
	fi
	((${#missing[@]} == 0)) || die "Missing settings for --non-interactive: ${missing[*]}"
	for k in "${ENV_KEYS[@]}"; do
		if [[ -n $(cfg "$k") ]] && ! valid "$k" "$(cfg "$k")"; then die "Invalid value for $k"; fi
	done
	setcfg OWNER_IDS "$(tr -s ' ,' ',' <<<"$(cfg OWNER_IDS)")"
	if [[ $SKIP_TG == 0 ]]; then
		check_token || die "BOT_TOKEN was rejected by Telegram."
		ok "Token belongs to @$BOT_USERNAME"
	else
		info "Skipping the Telegram checks (--skip-telegram-check)"
	fi
	if [[ ${FF_SKIP_MONGO_CHECK:-0} != 1 ]]; then check_mongo || die "MongoDB is not reachable."; fi
	if [[ -z $(cfg MAX_FILE_SIZE) ]]; then
		setcfg MAX_FILE_SIZE "$([[ -n $(cfg PREMIUM_SESSION) ]] && echo 4GB || echo 2GB)"
	fi
	ask_encryption_key
}

set_bot_api_env() {
	if [[ $BOTAPI_MODE == none ]]; then
		setcfg USE_LOCAL_BOT_API false
		setcfg BOT_API_URL ""
		setcfg BOT_API_STAT_URL ""
	else
		setcfg USE_LOCAL_BOT_API true
		setcfg BOT_API_URL "http://127.0.0.1:8081"
		setcfg BOT_API_STAT_URL "http://127.0.0.1:8082"
	fi
}

set_binaries_env() {
	local f
	f=$(command -v ffmpeg || true)
	[[ -n $f ]] && setcfg FFMPEG_BIN "$f"
	f=$(command -v ffprobe || true)
	[[ -n $f ]] && setcfg FFPROBE_BIN "$f"
	return 0
}

write_env() {
	local tmp k
	tmp=$(mktemp)
	for k in "${!CFG[@]}"; do printf '%s\0%s\0' "$k" "${CFG[$k]}"; done |
		"$VPY" "$DIR/scripts/ff_envfile.py" write "$DIR/.env.example" "$tmp" ||
		{ rm -f "$tmp"; die "Could not write .env"; }
	install -m 600 -o "$SVC_USER" -g "$SVC_USER" "$tmp" "$DIR/.env"
	rm -f "$tmp"
}

# ---------------------------------------------------------------------------
telegram_mode() {
	step "Telegram mode"
	if [[ $BOTAPI_MODE == none ]]; then
		ok "Cloud Bot API — nothing to do (USE_LOCAL_BOT_API=false)"
		return 0
	fi
	info "A bot can only be served by one Bot API server. Moving it to your local server needs a one-time logOut"
	info "from api.telegram.org. After logOut the bot can't log back in to the cloud API for 10 minutes."
	if [[ $SKIP_TG == 1 ]]; then
		warn "Skipped (--skip-telegram-check). Run later: fileforge config  — or call logOut yourself."
		return 0
	fi
	local do_it=0
	if [[ $NONINTERACTIVE == 1 ]]; then
		do_it=$LOGOUT_ARG
	elif ask_yn "Log the bot out of the cloud Bot API now?" Y; then
		do_it=1
	fi
	if [[ $do_it == 0 ]]; then
		warn "Not logged out. If the local server can't receive updates, call logOut (wait 10 minutes after)."
		return 0
	fi
	local out
	if out=$(FF_TOKEN="$(cfg BOT_TOKEN)" "$VPY" "$DIR/scripts/ff_check.py" logout 2>&1); then
		ok "Logged out of api.telegram.org — the local server takes over"
	elif [[ $out == *"Logged out"* ]]; then
		ok "Already logged out of the cloud Bot API"
	else
		warn "logOut failed: $out"
	fi
}

# ---------------------------------------------------------------------------
service_step() {
	step "Background service"
	write_conf
	write_units
	write_cleanup_timer
	write_logrotate
	install -m 755 "$DIR/scripts/fileforge.sh" /usr/local/bin/fileforge
	ok "Management command installed: fileforge"
	if [[ $HAS_SYSTEMD == 0 ]]; then
		warn "systemd is not running — start the bot by hand: cd $DIR && sudo -u $SVC_USER .venv/bin/python -m bot"
		return 0
	fi
	run "Reloading systemd" systemctl daemon-reload
	enable_cleanup_timer
	if [[ $BOTAPI_MODE == source ]]; then
		run "Starting telegram-bot-api" systemctl enable --now telegram-bot-api
		systemctl restart telegram-bot-api >>"$LOG_FILE" 2>&1
		run "Waiting for the Bot API server" wait_for_port 8081 60
	elif [[ $BOTAPI_MODE == docker ]]; then
		run "Starting the Bot API container" start_botapi_docker
		run "Waiting for the Bot API server" wait_for_port 8081 60
	else
		if systemctl list-unit-files telegram-bot-api.service >/dev/null 2>&1; then
			systemctl disable --now telegram-bot-api >>"$LOG_FILE" 2>&1 || true
		fi
	fi
	if [[ $NO_START == 1 ]]; then
		systemctl enable fileforge >>"$LOG_FILE" 2>&1
		warn "Not started (--no-start). Start it with: fileforge start"
		return 0
	fi
	run "Enabling fileforge.service" systemctl enable fileforge
	HEALTH_SINCE=$(date +%s)
	run "Starting FileForge" systemctl restart fileforge
}

ensure_user() {
	if ! id -u "$SVC_USER" >/dev/null 2>&1; then
		useradd --system --home-dir "$SVC_HOME" --create-home --shell /usr/sbin/nologin "$SVC_USER"
		ok "Created system user $SVC_USER"
	fi
	mkdir -p "$SVC_HOME"
	chown "$SVC_USER:$SVC_USER" "$SVC_HOME"
	chmod 750 "$SVC_HOME"
	local d
	for d in downloads temp sessions logs config font_cache; do
		mkdir -p "$DIR/$d"
		chown -R "$SVC_USER:$SVC_USER" "$DIR/$d"
	done
	chmod 700 "$DIR/sessions" "$DIR/config"
	[[ -f $DIR/.env ]] && chown "$SVC_USER:$SVC_USER" "$DIR/.env" && chmod 600 "$DIR/.env"
	if [[ $BOTAPI_MODE == source ]]; then
		mkdir -p "$BOTAPI_DATA"
		chown -R "$SVC_USER:$SVC_USER" "$BOTAPI_DATA"
	fi
	return 0
}

write_conf() {
	mkdir -p "$CONF_DIR"
	cat >"$CONF_FILE" <<EOF
# FileForge install settings (written by install.sh — no secrets in here)
FF_DIR="$DIR"
FF_USER="$SVC_USER"
FF_REPO="$REPO"
FF_BRANCH="$BRANCH"
FF_BOT_API="$BOTAPI_MODE"
FF_MONGO="$MONGO_MODE"
FF_BACKUP_DIR="$BACKUP_DIR"
FF_INSTALLED="$(date -u +%FT%TZ)"
FF_INSTALLER_VERSION="$FF_VERSION"
EOF
	chmod 644 "$CONF_FILE"
	if [[ $BOTAPI_MODE != none ]]; then
		local f="$CONF_DIR/telegram-bot-api.env"
		umask 077
		printf 'TELEGRAM_API_ID=%s\nTELEGRAM_API_HASH=%s\n' "$(cfg API_ID)" "$(cfg API_HASH)" >"$f"
		umask 022
		chmod 600 "$f"
	fi
}

write_units() {
	local after="network-online.target"
	[[ $BOTAPI_MODE == source ]] && after+=" telegram-bot-api.service"
	[[ $BOTAPI_MODE == docker || $MONGO_MODE == docker ]] && after+=" docker.service"
	[[ $MONGO_MODE == apt ]] && after+=" mongod.service"
	cat >/etc/systemd/system/fileforge.service <<EOF
# FileForge — © Nimesh Piyathissa (written by install.sh)
[Unit]
Description=FileForge Telegram bot (rename, video editor, downloader)
Documentation=https://github.com/NimeshPiyathissa/fileforge-bot
After=$after
Wants=network-online.target

[Service]
Type=simple
User=$SVC_USER
Group=$SVC_USER
WorkingDirectory=$DIR
EnvironmentFile=$DIR/.env
Environment=PYTHONUNBUFFERED=1 HOME=$SVC_HOME
ExecStart=$DIR/.venv/bin/python -m bot
Restart=always
RestartSec=5
TimeoutStopSec=30
LimitNOFILE=65535
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full
ProtectHome=true

[Install]
WantedBy=multi-user.target
EOF
	if [[ $BOTAPI_MODE == source ]]; then
		cat >/etc/systemd/system/telegram-bot-api.service <<EOF
# Local Telegram Bot API server for FileForge (written by install.sh)
[Unit]
Description=Telegram Bot API server (local mode)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$SVC_USER
Group=$SVC_USER
EnvironmentFile=$CONF_DIR/telegram-bot-api.env
ExecStart=/usr/local/bin/telegram-bot-api --local --dir=$BOTAPI_DATA --temp-dir=/tmp/telegram-bot-api --http-ip-address=127.0.0.1 --http-port=8081 --http-stat-ip-address=127.0.0.1 --http-stat-port=8082
Restart=always
RestartSec=5
LimitNOFILE=65535
PrivateTmp=true

[Install]
WantedBy=multi-user.target
EOF
	fi
	ok "systemd unit: /etc/systemd/system/fileforge.service"
}

BOTAPI_CLEAN_UNIT=/etc/systemd/system/fileforge-botapi-clean
write_cleanup_timer() {
	if [[ $BOTAPI_MODE == none ]]; then
		rm -f "$BOTAPI_CLEAN_UNIT.service" "$BOTAPI_CLEAN_UNIT.timer"
		return 0
	fi
	# the server keeps every file it downloaded for the bot in <dir>/<bot>/<type>/; its own database (td.binlog,
	# db.sqlite) is one level higher, so -mindepth 3 never touches it
	cat >"$BOTAPI_CLEAN_UNIT.service" <<EOF
# FileForge: delete files the local Bot API server downloaded more than an hour ago (written by install.sh)
[Unit]
Description=FileForge - clean old files of the local Telegram Bot API server

[Service]
Type=oneshot
Nice=10
IOSchedulingClass=idle
ExecStart=/usr/bin/find $BOTAPI_DATA -mindepth 3 -type f -mmin +60 -delete
ExecStartPost=/usr/bin/find $BOTAPI_DATA -mindepth 3 -type d -empty -delete
EOF
	cat >"$BOTAPI_CLEAN_UNIT.timer" <<EOF
# FileForge (written by install.sh)
[Unit]
Description=FileForge - clean the local Bot API server files every 30 minutes

[Timer]
OnBootSec=10min
OnUnitActiveSec=30min

[Install]
WantedBy=timers.target
EOF
	ok "Cleanup timer for the Bot API server files (older than 1 hour, every 30 minutes)"
}

enable_cleanup_timer() {
	[[ $HAS_SYSTEMD == 1 ]] || return 0
	if [[ -f $BOTAPI_CLEAN_UNIT.timer ]]; then
		systemctl enable --now fileforge-botapi-clean.timer >>"$LOG_FILE" 2>&1 || warn "Could not enable the cleanup timer."
	else
		systemctl disable --now fileforge-botapi-clean.timer >>"$LOG_FILE" 2>&1 || true
	fi
	return 0
}

start_botapi_docker() {
	docker rm -f fileforge-bot-api >/dev/null 2>&1 || true
	docker run -d --name fileforge-bot-api --restart unless-stopped \
		--env-file "$CONF_DIR/telegram-bot-api.env" -e TELEGRAM_LOCAL=1 -e TELEGRAM_STAT=1 \
		-p 127.0.0.1:8081:8081 -p 127.0.0.1:8082:8082 \
		-v "$BOTAPI_DATA:$BOTAPI_DATA" -v "$DIR/downloads:$DIR/downloads:ro" \
		aiogram/telegram-bot-api:latest
}

write_logrotate() {
	cat >/etc/logrotate.d/fileforge <<EOF
# FileForge (written by install.sh). The bot also rotates logs/bot.log itself at 5 MB.
$DIR/logs/*.log {
    su $SVC_USER $SVC_USER
    weekly
    maxsize 20M
    rotate 4
    compress
    delaycompress
    missingok
    notifempty
    copytruncate
}

/var/log/fileforge-*.log {
    monthly
    rotate 3
    compress
    missingok
    notifempty
}
EOF
	ok "logrotate: /etc/logrotate.d/fileforge"
}

# ---------------------------------------------------------------------------
HEALTH_SINCE=""
health_check() {
	step "Health check"
	if [[ $HAS_SYSTEMD == 0 || $NO_START == 1 ]]; then
		warn "Skipped — the service was not started."
		return 0
	fi
	if [[ $SKIP_TG == 1 ]]; then
		warn "Skipped (--skip-telegram-check)."
		return 0
	fi
	local i logs=""
	for ((i = 0; i < 60; i++)); do
		logs=$(journalctl -u fileforge --since "@${HEALTH_SINCE:-0}" -o cat --no-pager 2>/dev/null || true)
		if grep -qE 'Run polling for bot @|Started @' <<<"$logs"; then
			local u
			u=$(grep -oE 'Started @[A-Za-z0-9_]+' <<<"$logs" | head -n1 | cut -d@ -f2)
			BOT_USERNAME=${u:-$BOT_USERNAME}
			ok "FileForge is running as @${BOT_USERNAME}"
			return 0
		fi
		if grep -qE 'Conflict: terminated by other getUpdates|Unauthorized|ServerSelectionTimeoutError|Traceback' <<<"$logs" && ((i > 10)); then
			break
		fi
		printf '\r  %s%s%s Waiting for "Run polling" %s(%ds)%s\033[K' "$CYAN" "${SPIN[i % ${#SPIN[@]}]}" "$RESET" "$DIM" "$i" "$RESET"
		sleep 1
	done
	printf '\r\033[K'
	warn "The bot did not report \"Run polling\" within 60 seconds. Last log lines:"
	journalctl -u fileforge -n 20 -o cat --no-pager 2>/dev/null | sed 's/^/    /' || true
	printf '\n'
	grep -q 'Conflict: terminated by other getUpdates' <<<"$logs" &&
		hint "Conflict: the same BOT_TOKEN is running somewhere else (your PC?). Stop the other copy."
	grep -q 'Unauthorized' <<<"$logs" && hint "Unauthorized: BOT_TOKEN is wrong or was revoked — fileforge config BOT_TOKEN"
	grep -q 'ServerSelectionTimeoutError' <<<"$logs" &&
		hint "MongoDB unreachable: add this server's IP in Atlas → Network Access, or fileforge config MONGO_URI"
	hint "More checks: fileforge doctor   ·   live logs: fileforge logs -f"
}

final_screen() {
	local link="https://t.me/${BOT_USERNAME:-your_bot}"
	[[ -n $BOT_USERNAME ]] || link="(open your bot in Telegram)"
	printf '\n%s' "$GREEN$BOLD"
	printf '  ╭──────────────────────────────────────────────────────────────╮\n'
	printf '  │  FileForge is installed                                      │\n'
	printf '  ╰──────────────────────────────────────────────────────────────╯%s\n' "$RESET"
	printf '    %-14s %s%s%s\n' "Bot" "$BOLD$CYAN" "$link" "$RESET"
	printf '    %-14s %s\n' "Installed in" "$DIR"
	printf '    %-14s %s\n' "Settings" "$DIR/.env  (fileforge config)"
	printf '    %-14s %s\n' "Install log" "$LOG_FILE"
	printf '\n    %sManage it:%s\n' "$BOLD" "$RESET"
	printf '      fileforge status | logs -f | restart | update | doctor | backup\n'
	printf '\n  %s⚠  Run each BOT_TOKEN in one place only.%s Stop the bot on your PC (run.bat) or any other\n' "$YELLOW$BOLD" "$RESET"
	printf '     server, otherwise Telegram answers "Conflict: terminated by other getUpdates".\n\n'
	printf '  %sThanks for using FileForge · © Nimesh Piyathissa%s\n\n' "$DIM" "$RESET"
}

# ================================================================== main ===
reexec_as_root() {
	if [[ $EUID -eq 0 ]]; then return 0; fi
	has sudo || die "Please run as root (sudo is not installed)."
	printf 'Root is required — re-running with sudo…\n'
	if [[ -f ${BASH_SOURCE[0]} ]]; then
		exec sudo -E bash "${BASH_SOURCE[0]}" "$@"
	fi
	# started with bash <(curl ...): the script is a pipe sudo can't reopen, so fetch it to a file first
	local tmp
	tmp=$(mktemp /tmp/fileforge-install.XXXXXX.sh)
	curl -fsSL "$RAW_URL" -o "$tmp"
	exec sudo -E bash "$tmp" "$@"
}

reconfigure_main() {
	[[ -f $CONF_FILE ]] || die "FileForge is not installed (no $CONF_FILE)."
	# shellcheck source=/dev/null
	. "$CONF_FILE"
	DIR=${DIR_ARG:-$FF_DIR}
	BOTAPI_MODE=${FF_BOT_API:-none}
	MONGO_MODE=${FF_MONGO:-atlas}
	REPO=${FF_REPO:-$DEFAULT_REPO}
	BRANCH=${FF_BRANCH:-$DEFAULT_BRANCH}
	VPY="$DIR/.venv/bin/python"
	# shellcheck source=/dev/null
	OS_ID=$(. /etc/os-release && printf '%s' "${ID:-}")
	# shellcheck source=/dev/null
	OS_VER=$(. /etc/os-release && printf '%s' "${VERSION_ID:-}")
	# shellcheck source=/dev/null
	OS_CODENAME=$(. /etc/os-release && printf '%s' "${VERSION_CODENAME:-}")
	ARCH=$([[ $(uname -m) == aarch64 || $(uname -m) == arm64 ]] && echo arm64 || echo amd64)
	[[ -d /run/systemd/system ]] && HAS_SYSTEMD=1
	TOTAL_STEPS=1
	need_tty
	configure
	write_conf
	if [[ $HAS_SYSTEMD == 1 ]] && systemctl is-active --quiet fileforge; then
		if ask_yn "Restart FileForge now to apply the changes?" Y; then
			systemctl restart fileforge
			ok "Restarted"
		fi
	fi
	return 0
}

upgrade_system_main() {
	[[ -f $CONF_FILE ]] || die "FileForge is not installed (no $CONF_FILE)."
	# shellcheck source=/dev/null
	. "$CONF_FILE"
	DIR=${DIR_ARG:-$FF_DIR}
	BOTAPI_MODE=${FF_BOT_API:-none}
	MONGO_MODE=${FF_MONGO:-atlas}
	[[ -d /run/systemd/system ]] && HAS_SYSTEMD=1
	[[ -f $DIR/bot/__main__.py ]] || die "$DIR does not look like FileForge."
	ensure_user >/dev/null
	write_units >/dev/null
	write_cleanup_timer >/dev/null
	write_logrotate >/dev/null
	install -m 755 "$DIR/scripts/fileforge.sh" /usr/local/bin/fileforge
	sed -i "s/^FF_INSTALLER_VERSION=.*/FF_INSTALLER_VERSION=\"$FF_VERSION\"/" "$CONF_FILE"
	# /status shows BOT_VERSION, which the installer wrote into .env
	if [[ -f $DIR/.env ]]; then sed -i "s/^BOT_VERSION=.*/BOT_VERSION=$FF_VERSION/" "$DIR/.env"; fi
	if [[ $HAS_SYSTEMD == 1 ]]; then
		systemctl daemon-reload
		enable_cleanup_timer
	fi
	printf 'System files are up to date (installer %s)\n' "$FF_VERSION"
}

main() {
	reexec_as_root "$@"
	if [[ $UPGRADE_SYSTEM == 1 ]]; then
		: >>"$LOG_FILE" 2>/dev/null || LOG_FILE="/tmp/fileforge-install.log"
		upgrade_system_main
		return 0
	fi
	if [[ $RECONFIGURE == 1 ]]; then
		reconfigure_main
		return 0
	fi
	need_tty
	[[ $IS_TTY == 1 ]] && clear 2>/dev/null || true
	banner
	preflight "$@"
	get_repo
	install_packages
	ensure_user
	botapi_step
	python_env
	ensure_user
	configure
	telegram_mode
	service_step
	health_check
	final_screen
	log "Installer finished"
}

main "${ORIG_ARGS[@]}"
