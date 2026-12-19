#!/usr/bin/env bash
# ==============================================================================
#  SARTHAK VPS BOT  -  one-command AUTOMATIC installer / updater
#
#  Install:   bash <(curl -fsSL https://raw.githubusercontent.com/Sarthak345662/vps-bot/main/install.sh)
#  Afterwards use the helper:  sarthak-vps-bot [install|update|restart|logs|status|uninstall]
#
#  Everything is automatic: apt packages, Python venv, Docker, Incus/LXC, animated emoji pack,
#  systemd service, firewall. You only type the things nobody else can know (bot token, owner id).
#  bot.py, make_emojis.py and setup-lxc.sh are embedded below - this one file is all you need.
#
#  Fully non-interactive:  export DISCORD_TOKEN=... [OWNER_IDS GUILD_ID BOT_NAME PRESENCE_CLOUD_TEXT PRESENCE_ROTATE VPS_HOSTNAME BOT_IMAGE_URL PUBLIC_IP VPS_ENGINE]
#                          bash install.sh install --yes
# ==============================================================================
set -Eeuo pipefail

INSTALL_DIR="${INSTALL_DIR:-/opt/sarthak-vps-bot}"
SERVICE="${SERVICE:-sarthak-vps-bot}"
SELF_CMD="/usr/local/bin/sarthak-vps-bot"
SCRIPT_URL="${SCRIPT_URL:-https://raw.githubusercontent.com/Sarthak345662/vps-bot/main/install.sh}"
TTY="${INSTALL_TTY:-/dev/tty}"
LOG="${INSTALL_LOG:-/var/log/sarthak-vps-bot-install.log}"
# No /dev/tty (some consoles / containers)? read the answers from stdin when it is a real terminal.
if [ -z "${INSTALL_TTY:-}" ] && ! { : </dev/tty; } 2>/dev/null && [ -t 0 ]; then TTY=/dev/stdin; fi
ASSUME_YES=0
ENGINE_CHOSEN=""
PREFIX_CHOSEN=""
BOT_IP=""
T0=$SECONDS

# ------------------------------------------------------------------ pretty UI
if [ -t 1 ]; then
  UI=1
  B=$'\e[1m'; D=$'\e[2m'; N=$'\e[0m'
  R=$'\e[38;5;203m'; G=$'\e[38;5;78m'; Y=$'\e[38;5;221m'; C=$'\e[38;5;80m'; P=$'\e[38;5;141m'; GR=$'\e[38;5;245m'
else
  UI=0; B=; D=; N=; R=; G=; Y=; C=; P=; GR=
fi
W=62
hr()   { printf '%s' "$GR"; printf '━%.0s' $(seq 1 $W); printf '%s\n' "$N"; }
say()  { printf '  %s➜%s %s\n' "$C" "$N" "$*"; }
ok()   { printf '  %s✔%s %s\n' "$G" "$N" "$*"; }
warn() { printf '  %s▲%s %s\n' "$Y" "$N" "$*"; }
die()  { printf '\n  %s✘ %s%s\n' "$R" "$*" "$N" >&2; printf '  %sFull log: %s%s\n\n' "$GR" "$LOG" "$N" >&2; exit 1; }
on_err() { die "Failed at line $1. Fix the error above and run the script again."; }
trap 'on_err $LINENO' ERR

banner() {
  local cols=(51 45 39 33 27 21) i=0 line
  [ "$UI" = 1 ] && printf '\e[H\e[2J\e[3J'   # clear screen and scrollback
  local art=(
' ███████╗ █████╗ ██████╗ ████████╗██╗  ██╗ █████╗ ██╗  ██╗'
' ██╔════╝██╔══██╗██╔══██╗╚══██╔══╝██║  ██║██╔══██╗██║ ██╔╝'
' ███████╗███████║██████╔╝   ██║   ███████║███████║█████╔╝ '
' ╚════██║██╔══██║██╔══██╗   ██║   ██╔══██║██╔══██║██╔═██╗ '
' ███████║██║  ██║██║  ██║   ██║   ██║  ██║██║  ██║██║  ██╗'
' ╚══════╝╚═╝  ╚═╝╚═╝  ╚═╝   ╚═╝   ╚═╝  ╚═╝╚═╝  ╚═╝╚═╝  ╚═╝')
  echo
  for line in "${art[@]}"; do
    if [ "$UI" = 1 ]; then printf '\e[38;5;%sm%s%s\n' "${cols[$i]}" "$line" "$N"; sleep 0.04
    else printf '%s\n' "$line"; fi
    i=$((i+1))
  done
  printf '  %s%s%s\n' "$GR" "VPS DEPLOY BOT  •  automatic installer  •  v9.0" "$N"
  hr
}

TOTAL_STEPS=9; STEP_NO=0
progress() {   # progress <current> <total>
  local cur=$1 tot=$2 n=24 f bar="" rest=""
  f=$(( cur * n / tot ))
  [ "$f" -gt 0 ] && bar="$(printf '█%.0s' $(seq 1 "$f"))" || true
  [ $((n - f)) -gt 0 ] && rest="$(printf '░%.0s' $(seq 1 $((n - f))))" || true
  printf '%s%s%s%s%s %s%3d%%%s' "$C" "$bar" "$GR" "$rest" "$N" "$B" $(( cur * 100 / tot )) "$N"
}
step() {       # step "Title"
  STEP_NO=$((STEP_NO+1)); echo
  printf '  %s[%d/%d]%s %s%s%s\n        ' "$P$B" "$STEP_NO" "$TOTAL_STEPS" "$N" "$B" "$1" "$N"
  progress "$STEP_NO" "$TOTAL_STEPS"; echo
}

SPIN=(⠋ ⠙ ⠹ ⠸ ⠼ ⠴ ⠦ ⠧ ⠇ ⠏)
run() {        # run "message" command args...   (spinner + output to the log file)
  local msg="$1"; shift
  local t=$SECONDS rc=0 i=0
  : >>"$LOG"; printf '\n[%s] %s\n' "$(date +%T)" "$msg" >>"$LOG"
  "$@" >>"$LOG" 2>&1 &
  local pid=$!
  if [ "$UI" = 1 ]; then
    while kill -0 "$pid" 2>/dev/null; do
      printf '\r  %s%s%s %s %s(%ss)%s\e[K' "$C" "${SPIN[$((i % 10))]}" "$N" "$msg" "$GR" "$((SECONDS - t))" "$N"
      i=$((i+1)); sleep 0.1
    done
    printf '\r\e[K'
  else
    echo "  ... $msg"
  fi
  wait "$pid" || rc=$?
  if [ "$rc" -eq 0 ]; then
    printf '  %s✔%s %s %s(%ss)%s\n' "$G" "$N" "$msg" "$GR" "$((SECONDS - t))" "$N"
  else
    printf '  %s✘%s %s\n' "$R" "$N" "$msg"
    echo "  ${GR}── last lines of the log ──${N}"; tail -n 15 "$LOG" | sed 's/^/  /'
    return "$rc"
  fi
}
soft() { run "$@" || { warn "Skipped (not critical)."; return 0; }; }   # same as run but never aborts

# ------------------------------------------------------------------ prompts (read from the terminal so curl|bash works)
have_tty() { [ "$ASSUME_YES" -eq 0 ] && { : <"$TTY"; } 2>/dev/null; }
ask() {
  local q="$1" d="${2-}" a=""
  if have_tty; then
    if [ -n "$d" ]; then read -r -p "  ${C}?${N} $q ${GR}[$d]${N}: " a <"$TTY" || true
    else read -r -p "  ${C}?${N} $q: " a <"$TTY" || true; fi
  fi
  printf '%s' "${a:-$d}"
}
ask_secret() {
  local a=""
  if have_tty; then read -r -s -p "  ${C}?${N} $1: " a <"$TTY" || true; printf '\n' >&2; fi
  printf '%s' "$a"
}
yesno() { local a; a="$(ask "$1 (y/n)" "${2:-y}")"; [[ "$a" =~ ^[Yy] ]]; }

need_root() { [ "$(id -u)" -eq 0 ] || die "Run as root:  sudo -i   then run again."; }
need_apt()  { command -v apt-get >/dev/null 2>&1 || die "Only Debian/Ubuntu (apt) is supported. Reinstall the server with Ubuntu 22.04/24.04 or Debian 12."; }
export DEBIAN_FRONTEND=noninteractive
APT="apt-get -o DPkg::Lock::Timeout=600 -o Dpkg::Options::=--force-confold -y -qq"

# ==============================================================================
#  EMBEDDED FILES  (gzip + base64, written to disk at install/update time)
# ==============================================================================
write_embedded_files() {
  mkdir -p "$INSTALL_DIR"

  base64 -d <<'B64EOF' | gzip -dc > "$INSTALL_DIR/bot.py.new"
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
f5keAj/t/w3HSJv5wrkEAA==
B64EOF
  base64 -d <<'B64EOF' | gzip -dc > "$INSTALL_DIR/make_emojis.py"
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
JWvUdx/gq4dQ/t8AzF6JfGaIAAA=
B64EOF
  base64 -d <<'B64EOF' | gzip -dc > "$INSTALL_DIR/setup-lxc.sh"
H4sIAO4JJWsC/6VXW3MaNxR+319xgj3BTiIWp31o7JAZbNYtUxc8QNIkdevR7gpQvUiblRabXP57
P+0uFzfgTJsXQDrnfDr6zk3sPfJzk/mhVL5Qcwq5mXp71FXG8iQx+BHlhg4u3p4dklbEqSNCyZX/
OsyVzWmqjSWuYkozkfJMGJKWxjojOxX05nJIobYNGuSwNJRpLDwjLDHh/UG1/QMZE8sPa9SiJv1J
nz/TJxLRVFNt06J2QuIOsEcn9MUTd6nOLHWC0267d30+6PdGQa/TUlpJZUXGIyvnwjvt9lq1mhfp
2cw5x+Yki3u88mMx91WeJPT81eMjevyYnGohhEfsI5zCRg3OQLRhntxFu4wh8uSY7lmfuPsrj4in
lk1w4TyNuRXEPnzY2JQlycQWTkBRniUUcRaJzMqxjGBgaKLydEKJCVkmEsGNIJlaHiYQhTYbG5Zm
emIA2iBf2MjXZqmIPbj1aNdpWwlZ+U00u4llRiwtYQHi34hFJlVxGJXOsrEZXtDU2tQc+356MzGN
jzwMk0UD1Dn9BjcRMf01hl/pQV7CcUuv1mpG51kkTCORxjbiSpkVLjNTXL9RqdDLl0F/5AXKbcbH
tBDGGy1SYY4pFqH3etDFr10eFoB+CegNc2md2f6nN8Fg2O33rs/6naDX/i344p3pWaqVUBbyGZfK
a2fRFOqRzbPC5iAGNjFEA2nI+Ib00BvKiRIxO10cP8yDu4fjYmvO0INxhMJY4mOdzERmYayYRTYh
UZAD75S+3VEIKD2b5cIDyh7diEyJhEJpDXV0hCWoNzIWDG2AlBCx8WY6RuaFgvRcZAlf7ERcKYbZ
tRJ2LBOU6U7tgr8x1SvUK7VpdaXqyyQBao4aYInmsUsQoaSdMpQi4qrGXtFE6jBsyHT+Iz6u0ZNu
eRa3jlYQ4AfkwPjFC/Zv+1JG7Ja2Yux0fw9hyIxlVs5QqMCkA2N1xieCUq0TegoWZDxBUhSl6boF
LRVcriNGOGSGYojMHNDrYz7TBB0WEafGqkiLrlO1nFYV2Kr1ULfXHbVq5R6PZ1IV7rhWmqCHlNLk
Ll7uFtnTftNCIo+Jnf4MR3Ru09y2+JzLhPw5z/xEhvDDujU7cr/QH+KI6k32on54QsP3MD8ACj2h
n5rk01GzSYcQOCeH72vEJpaeN5vNsrtC3S02xAl6/Fp41IRL+85TOMNzq/FVccVCjqxEZy5a4MZ+
lAmUDLJCpxXolkh9AxNtryyDASYaWiDHJEqAG7sGJK3kCJSIy8HoX7ztgG/Ea4pppXQxsIBgbnB9
pM6tzm5AcTENYzHmOa6IakA6u1w5iHiOYOjxMdXOwSpQUeAWfWGNc0y9JaqYy0hgKOUJLi4wZXMV
1zYzqUImM0WdL4/bmkQB1f+6Mk8d7vGVebJfX+XUZb9/gTD+p8ycgpwyI6IcivEzDIajw2WCFmPR
wa7mYnlI5eDJ/SooI7iycDNoR7FVSXvv5hVHPI5X919HJOV22vKLQmwt8R/og9/Bq8UAcrwqGa2Z
7QWjJbHLzPgWsfz2htj5M6rvP2+1amXrqLnysDpPU5Ed7P9wCMG7YFj7VHRO2j8qH0tf6vf5x+Fr
+r9uGg7T+Vcsw6zpeHBrdAisqhAtvV6FqAD9vugIO20SaFqCtypUxWeiVQgfnFTldHIPU1dhxWMU
z0tD5/3B7+0BSlNTZ9C/JPaKEoxOp+RGWMkklpnOJ1PPvVdPB1T0yOr+y4vHuqRRpgiWuilTAOwN
atueg5vvzeUrbfcLa6XCetTpn/0aDNjrYTDYeeP7Nmf3bJisvGJ/U/vsLLgcbYNZW3e/Yf3wYXqp
PsOVlbJ4diNRWWTxMkFmBMNR+/SiO/wl6DwbBBftUdD5n359z0HlmyjGs80rslCqsd4WtPIPB9Li
ehC0O+/w7FGtsjw2/o848Xm7exF07v0b+Qc1gul0PQ0AAA==
B64EOF
  chmod 755 "$INSTALL_DIR/setup-lxc.sh"

  printf 'discord.py>=2.5.0\naiohttp>=3.9\npillow>=10.0\n' > "$INSTALL_DIR/requirements.txt"

  cat > "$INSTALL_DIR/.env.example" <<'ENVEOF'
# ================== REQUIRED ==================
# Discord bot token (Developer Portal -> Bot -> Reset Token)
DISCORD_TOKEN=

# Owner Discord user IDs, comma separated (e.g. 123456789012345678,987654321098765432)
OWNER_IDS=

# ================== BOT LOOK ==================
# Bot name: shown in every embed title, footer and /help
BOT_NAME=SARTHAK HOST
# Hostname shown inside every VPS (root@<hostname>:~#)
VPS_HOSTNAME=sarthak
# Rotating status text (📦 N VPS created -> 🖥️ N VPS running -> ☁️ this text)
PRESENCE_CLOUD_TEXT=Sarthak Cloud
# Seconds between status changes (minimum 15)
PRESENCE_ROTATE=20

# ================== SERVER / COMMAND SYNC ==================
# Your Discord server ID: commands appear instantly. 0 = global (can take up to 1 hour)
GUILD_ID=0
# 1 = delete old global commands (use once if commands show twice)
CLEAR_GLOBAL=

# ================== VPS BACKEND ==================
# docker | local | (empty = auto: Docker if installed, else local)
VPS_BACKEND=
# Public IP users connect to (empty = auto-detect)
SHARED_IPV4=
PUBLIC_IP=

# ================== RENEW / EXPIRY ==================
# Days a claim or each /renew gives
RENEW_DAYS=30
# Invites needed for one /renew
RENEW_COST=2
# A VPS can never be renewed more than this many days ahead
RENEW_MAX_DAYS=90
# Expired VPS is stopped, then deleted after this many days
EXPIRE_GRACE_DAYS=3

# ================== TRIAL STAFF ==================
# Default trial length for /add_trial_staff
TRIAL_STAFF_DAYS=7

# ================== PORTS ==================
# SSH port range for VPS (admin_deploy with ssh_access)
SSH_PORT_MIN=20000
SSH_PORT_MAX=29999
# Port-forward range for game servers (Minecraft etc.)
PORT_MIN=30000
PORT_MAX=39999
# Max forwarded ports per normal member (admins unlimited)
MAX_PORTS_USER=5

# ================== ADVANCED (leave as is unless you know) ==================
# 1 = Docker inside VPS (host needs sysbox)
DOCKER_IN_VPS=
# 1 = also install Pterodactyl Wings inside the VPS (needs DOCKER_IN_VPS + sysbox)
WINGS_IN_VPS=
# 1 = never touch containers the bot did not create (protects Pterodactyl nodes)
PTERO_SAFE=1
# systemd inside the Docker VPS: ON by default (empty/1). priv = privileged systemd, 0 = old "sleep" mode (not recommended)
SYSTEMD=

# ================== TEXT COMMAND PREFIX ==================
# Every slash command also works with your own prefix(es), comma separated: e!claim  e!vps info  .list
# Empty = off. Mentioning the bot also works (@bot claim).
PREFIX=e!

# ================== VPS ENGINE (LXC) ==================
# lxc    = every new VPS is an LXC system container with systemd + Docker inside (falls back to Docker
#          automatically on a node that has no LXC). Install LXC with setup-lxc.sh or /sys lxc_setup.
# docker = never use LXC
VPS_ENGINE=lxc
# Force the client binary: lxc or incus (empty = auto-detect)
LXC_BIN=
# Max snapshots per VPS (/vps snapshot_create)
SNAP_MAX=3

# ================== BOT PICTURE ==================
# Picture shown on the side of every embed. Empty = the bot's own avatar.
BOT_IMAGE_URL=
ENVEOF
}

# ==============================================================================
#  INSTALL STEPS
# ==============================================================================
sys_info() {
  local os ram cpu disk
  os="$(. /etc/os-release 2>/dev/null && echo "${PRETTY_NAME:-Linux}")"
  ram="$(free -m | awk '/^Mem:/{printf "%.1f GB", $2/1024}')"
  cpu="$(nproc 2>/dev/null || echo ?) vCPU"
  disk="$(df -h / | awk 'NR==2{print $2" ("$4" free)"}')"
  echo
  printf '  %s┌─ This server %s┐%s\n' "$GR" "$(printf '─%.0s' $(seq 1 44))" "$N"
  printf '  %s│%s  %-8s %s%-46s%s %s│%s\n' "$GR" "$N" "OS"      "$B" "$os"   "$N" "$GR" "$N"
  printf '  %s│%s  %-8s %s%-46s%s %s│%s\n' "$GR" "$N" "RAM"     "$B" "$ram"  "$N" "$GR" "$N"
  printf '  %s│%s  %-8s %s%-46s%s %s│%s\n' "$GR" "$N" "CPU"     "$B" "$cpu"  "$N" "$GR" "$N"
  printf '  %s│%s  %-8s %s%-46s%s %s│%s\n' "$GR" "$N" "Disk"    "$B" "$disk" "$N" "$GR" "$N"
  printf '  %s└%s┘%s\n' "$GR" "$(printf '─%.0s' $(seq 1 58))" "$N"
}

# Fresh VPS servers often run their own apt in the background: wait for it (max 10 min).
apt_run() {
  local out i
  for i in $(seq 1 120); do
    if out="$("$@" 2>&1)"; then printf '%s\n' "$out"; return 0; fi
    printf '%s\n' "$out"
    grep -qE 'Could not get lock|Unable to (acquire|lock)' <<<"$out" || return 1
    echo "apt is busy, retrying in 5s ($i/120)"; sleep 5
  done
  return 1
}

# An earlier version saved the Incus repo key as root-only, which breaks "apt update".
fix_apt_perms() {
  [ -d /etc/apt/keyrings ] && chmod 755 /etc/apt/keyrings
  local f
  for f in /etc/apt/keyrings/zabbly.asc /etc/apt/sources.list.d/zabbly-incus-stable.sources; do
    [ -f "$f" ] && chmod 644 "$f"
  done
  return 0
}

install_deps() {
  fix_apt_perms
  run "Refreshing package lists (apt update)" apt_run $APT update
  if [ "${UPGRADE_SYSTEM:-0}" = 1 ]; then run "Upgrading installed packages (apt upgrade)" apt_run $APT upgrade; fi
  run "Installing python3, venv, pip, git, curl, iptables, jq, unzip..." \
    apt_run $APT install git curl ca-certificates gnupg lsb-release python3 python3-venv python3-pip python3-dev \
         iptables jq unzip btrfs-progs
  soft "Installing lxcfs (each VPS sees its own RAM)" apt_run $APT install lxcfs
  systemctl enable --now lxcfs >/dev/null 2>&1 || true
}

setup_venv() {
  [ -d "$INSTALL_DIR/venv" ] || run "Creating Python environment" python3 -m venv "$INSTALL_DIR/venv"
  run "Installing discord.py, aiohttp, pillow" bash -c "'$INSTALL_DIR/venv/bin/pip' install --quiet --upgrade pip && '$INSTALL_DIR/venv/bin/pip' install --quiet --upgrade -r '$INSTALL_DIR/requirements.txt'"
}

make_emoji_pack() {
  rm -rf "$INSTALL_DIR/emoji_pack"
  soft "Drawing 95 animated emoji (GIF)" bash -c "cd '$INSTALL_DIR' && '$INSTALL_DIR/venv/bin/python' make_emojis.py '$INSTALL_DIR/emoji_pack'"
}

setup_lxc() {
  if command -v incus >/dev/null 2>&1 || command -v lxc >/dev/null 2>&1; then
    ok "LXC / Incus already installed"
  else
    soft "Installing Incus (LXC system containers) - this can take a few minutes" bash "$INSTALL_DIR/setup-lxc.sh"
    return 0
  fi
  soft "Preparing Incus (storage, bridge, kernel modules)" bash "$INSTALL_DIR/setup-lxc.sh"
}

setup_docker() {
  if command -v docker >/dev/null 2>&1; then ok "Docker already installed"; return 0; fi
  soft "Installing Docker" bash -c "curl -fsSL https://get.docker.com | sh"
  systemctl enable --now docker >/dev/null 2>&1 || true
}

public_ip() {
  local ip=""
  ip="$(curl -4 -fsS --max-time 6 https://api.ipify.org 2>/dev/null || true)"
  [ -n "$ip" ] || ip="$(curl -4 -fsS --max-time 6 https://ifconfig.me 2>/dev/null || true)"
  printf '%s' "$ip"
}

check_token() {   # pure shell (python may not be installed yet)
  local out name
  out="$(curl -fsS --max-time 10 -H "Authorization: Bot $1" https://discord.com/api/v10/users/@me 2>/dev/null || true)"
  name="$(printf '%s' "$out" | sed -n 's/.*"username": *"\([^"]*\)".*/\1/p' | head -1)"
  [ -n "$name" ] || return 1
  printf '%s' "$name"
}

env_get() { sed -n "s/^$2=//p" "$1" 2>/dev/null | tr -d '"' | head -1; }
env_set() {   # env_set <file> KEY VALUE  (replace or append, value always quoted)
  local f="$1" k="$2" v="$3"
  if grep -q "^$k=" "$f" 2>/dev/null; then
    K="$k" V="$v" awk 'BEGIN{FS=OFS="="} $1==ENVIRON["K"]{print ENVIRON["K"] "=\"" ENVIRON["V"] "\""; next} {print}' "$f" >"$f.tmp" \
      && cat "$f.tmp" >"$f" && rm -f "$f.tmp"
  else
    printf '%s="%s"\n' "$k" "$v" >>"$f"
  fi
}
clean() { printf '%s' "$1" | tr -d '"\\`$' | sed 's/^ *//;s/ *$//'; }

# ---- text-command prefix (works next to the / slash commands: e!claim, e!vps info, .list ...) ----
current_prefix() {   # current_prefix <env file>  -> value in .env, "none" if switched off, e! if the key does not exist yet
  local f="$1"
  if grep -q '^PREFIX=' "$f" 2>/dev/null; then local v; v="$(env_get "$f" PREFIX)"; printf '%s' "${v:-none}"; else printf 'e!'; fi
}
ask_prefix() {       # ask_prefix <current>   -> PREFIX_CHOSEN ("" = off)
  local cur="${1:-e!}" a=""
  if [ -n "${BOT_PREFIX+x}" ]; then a="$BOT_PREFIX"      # non-interactive: BOT_PREFIX=e!,. bash install.sh ...
  elif [ "$ASSUME_YES" = 1 ] || ! have_tty; then a="$cur"
  else
    echo
    echo "  ${B}Text-command prefix${N}  ${GR}(every / command also works with your own prefix: e!claim  e!vps info  .list)${N}"
    echo "  ${GR}Type one or more, comma separated, e.g.  e!   or   e!,.,sarthak!    (type ${N}none${GR} to switch it off)${N}"
    a="$(ask "Prefix(es)" "$cur")"
  fi
  a="$(printf '%s' "$a" | tr -d '"\\`$ ')"
  case "$a" in none|None|NONE|off|OFF) a="" ;; esac
  PREFIX_CHOSEN="$a"
}

# Asks the "bot look" settings. Every question says WHERE the value shows up in Discord and WHICH .env key holds it.
# Results go to: LOOK_BOT_NAME LOOK_STATUS LOOK_ROTATE LOOK_HOSTNAME LOOK_IMAGE  (defaults = current values)
ask_look() {
  local cur_name="$1" cur_status="$2" cur_rot="$3" cur_host="$4" cur_img="$5" v
  echo
  echo "  ${B}Bot look - what people see in Discord${N}   ${GR}(all saved in .env, change later with: nano $INSTALL_DIR/.env)${N}"
  echo

  echo "  ${P}1/5${N} ${B}Bot name${N} ${GR}→ .env: BOT_NAME${N}"
  echo "      ${GR}Shown in every embed title, footer and /help.   e.g. SARTHAK OFFICIAL${N}"
  v="${BOT_NAME:-}"; [ -n "$v" ] || v="$(ask "Bot name" "$cur_name")"
  LOOK_BOT_NAME="$(clean "$v")"; : "${LOOK_BOT_NAME:=$cur_name}"

  echo
  echo "  ${P}2/5${N} ${B}Status text${N} ${GR}→ .env: PRESENCE_CLOUD_TEXT${N}"
  echo "      ${GR}Bot status rotates:  📦 N VPS created  →  🖥️ N VPS running  →  ☁️ <this text>${N}"
  echo "      ${GR}e.g. Sarthak Cloud${N}"
  v="${PRESENCE_CLOUD_TEXT:-}"; [ -n "$v" ] || v="$(ask "Status text" "$cur_status")"
  LOOK_STATUS="$(clean "$v")"; : "${LOOK_STATUS:=$cur_status}"

  echo
  echo "  ${P}3/5${N} ${B}Status rotation speed${N} ${GR}→ .env: PRESENCE_ROTATE${N}"
  echo "      ${GR}Seconds between the 3 status texts (minimum 15).${N}"
  v="${PRESENCE_ROTATE:-}"
  while true; do
    [ -n "$v" ] || v="$(ask "Seconds" "$cur_rot")"
    [[ "$v" =~ ^[0-9]+$ ]] && [ "$v" -ge 15 ] && break
    warn "Enter a number, 15 or more."; v=""
    have_tty || { v="$cur_rot"; break; }
  done
  LOOK_ROTATE="$v"

  echo
  echo "  ${P}4/5${N} ${B}Hostname inside every VPS${N} ${GR}→ .env: VPS_HOSTNAME${N}"
  echo "      ${GR}What the shell prompt shows:  root@<hostname>:~#   (letters, numbers, - only)${N}"
  v="${VPS_HOSTNAME:-}"
  while true; do
    [ -n "$v" ] || v="$(ask "Hostname" "$cur_host")"
    [[ "$v" =~ ^[A-Za-z0-9-]{1,40}$ ]] && break
    warn "Only letters, numbers and - (max 40)."; v=""
    have_tty || { v="$cur_host"; break; }
  done
  LOOK_HOSTNAME="$v"

  echo
  echo "  ${P}5/5${N} ${B}Bot picture (optional)${N} ${GR}→ .env: BOT_IMAGE_URL${N}"
  echo "      ${GR}Direct image link (https://...png) shown on the side of every embed. Empty = bot avatar.${N}"
  v="${BOT_IMAGE_URL:-}"; [ -n "$v" ] || v="$(ask "Image URL" "$cur_img")"
  LOOK_IMAGE="$(clean "$v")"
  case "$LOOK_IMAGE" in ""|http://*|https://*) ;; *) warn "Not a link - ignored."; LOOK_IMAGE="" ;; esac
}

write_env() {
  local envf="$INSTALL_DIR/.env"
  if [ -f "$envf" ]; then
    warn "Existing .env found in $INSTALL_DIR"
    if [ "$ASSUME_YES" = 1 ] || yesno "Keep your existing .env (recommended)?" y; then
      ok "Keeping existing .env"
      # add the look settings older installs do not have yet, and replace the old "Legacy Cloud" text
      local cs; cs="$(env_get "$envf" PRESENCE_CLOUD_TEXT)"
      case "$cs" in ""|"Legacy Cloud"|"Legacy Cloud V1") env_set "$envf" PRESENCE_CLOUD_TEXT "Sarthak Cloud" ;; esac
      grep -q '^PRESENCE_ROTATE=' "$envf" || env_set "$envf" PRESENCE_ROTATE "20"
      grep -q '^VPS_HOSTNAME=' "$envf" || env_set "$envf" VPS_HOSTNAME "sarthak"
      grep -q '^BOT_IMAGE_URL=' "$envf" || env_set "$envf" BOT_IMAGE_URL ""
      if [ "$ASSUME_YES" != 1 ] && have_tty && yesno "Change bot name / status text / look now?" n; then
        ask_look "$(env_get "$envf" BOT_NAME)" "$(env_get "$envf" PRESENCE_CLOUD_TEXT)" "$(env_get "$envf" PRESENCE_ROTATE)" \
                 "$(env_get "$envf" VPS_HOSTNAME)" "$(env_get "$envf" BOT_IMAGE_URL)"
        env_set "$envf" BOT_NAME "$LOOK_BOT_NAME"; env_set "$envf" PRESENCE_CLOUD_TEXT "$LOOK_STATUS"
        env_set "$envf" PRESENCE_ROTATE "$LOOK_ROTATE"; env_set "$envf" VPS_HOSTNAME "$LOOK_HOSTNAME"
        env_set "$envf" BOT_IMAGE_URL "$LOOK_IMAGE"
        ok "Look settings saved"
      fi
      ask_prefix "$(current_prefix "$envf")"; env_set "$envf" PREFIX "$PREFIX_CHOSEN"
      ENGINE_CHOSEN="$(sed -n 's/^VPS_ENGINE=//p' "$envf" | tr -d '"' | head -1)"; ENGINE_CHOSEN="${ENGINE_CHOSEN:-lxc}"
      return 0
    fi
    cp -a "$envf" "$envf.bak.$(date +%s)"
  fi

  echo
  echo "  ${B}Discord Developer Portal → your application → Bot:${N}"
  echo "    ${GR}•${N} copy the ${B}Token${N}"
  echo "    ${GR}•${N} turn ON ${B}Message Content Intent${N} and ${B}Server Members Intent${N}"
  echo

  local token="${DISCORD_TOKEN:-}" name=""
  if [ -n "$token" ]; then
    name="$(check_token "$token")" && ok "Token valid - bot: ${B}$name${N}" || warn "Could not validate DISCORD_TOKEN (using it anyway)."
  else
    have_tty || die "No terminal and DISCORD_TOKEN is not set."
    while true; do
      token="$(ask_secret "Discord BOT TOKEN")"
      [ -n "$token" ] || { warn "Token is required."; continue; }
      if name="$(check_token "$token")"; then ok "Token valid - bot: ${B}$name${N}"; break; fi
      warn "Discord rejected this token (or no internet)."
      yesno "Use it anyway?" n && break
    done
  fi

  local owners="${OWNER_IDS:-}"
  if [ -z "$owners" ]; then
    while true; do
      owners="$(ask "Owner Discord USER ID(s), comma separated (empty = app owner)" "")"
      owners="${owners// /}"
      if [ -z "$owners" ] || [[ "$owners" =~ ^[0-9]+(,[0-9]+)*$ ]]; then break; fi
      warn "Numbers only, e.g. 123456789012345678"
    done
  fi
  [ -n "$owners" ] || warn "No owner ID set - the bot will use the Discord app owner."

  local guild="${GUILD_ID:-}"
  if [ -z "$guild" ]; then
    while true; do
      guild="$(ask "Discord SERVER (guild) ID  (0 = global, up to 1h to appear)" "0")"
      [[ "$guild" =~ ^[0-9]+$ ]] && break
      warn "Numbers only."
    done
  fi

  ask_look "SARTHAK HOST" "Sarthak Cloud" "20" "sarthak" ""
  ask_prefix "e!"
  local prefix="$PREFIX_CHOSEN"
  local bname="$LOOK_BOT_NAME"

  local ip="${PUBLIC_IP:-}"
  if [ -z "$ip" ]; then
    ip="$(public_ip)"
    ip="$(ask "Server public IPv4 (users connect to this)" "${ip:-}")"
  fi
  [ -n "$ip" ] || warn "No IP set - edit PUBLIC_IP / SHARED_IPV4 in .env later."

  local engine="${VPS_ENGINE:-lxc}"
  case "$engine" in lxc|docker) ;; *) warn "Unknown engine '$engine', using lxc."; engine="lxc" ;; esac

  mkdir -p "$INSTALL_DIR"
  umask 077
  cat >"$envf" <<EOF
# Generated by the SARTHAK VPS DEPLOY BOT installer on $(date -u +%F)
DISCORD_TOKEN="$token"
OWNER_IDS=$owners
GUILD_ID=$guild
CLEAR_GLOBAL=0
BOT_NAME="$bname"
PRESENCE_CLOUD_TEXT="$LOOK_STATUS"
PRESENCE_ROTATE=$LOOK_ROTATE
VPS_HOSTNAME=$LOOK_HOSTNAME
BOT_IMAGE_URL="$LOOK_IMAGE"

PUBLIC_IP=$ip
SHARED_IPV4=$ip

PREFIX="$prefix"

VPS_ENGINE=$engine
PTERO_SAFE=1
DOCKER_IN_VPS=0
WINGS_IN_VPS=0

SSH_PORT_MIN=20000
SSH_PORT_MAX=29999
PORT_MIN=30000
PORT_MAX=39999
MAX_PORTS_USER=5

RENEW_DAYS=30
RENEW_COST=2
RENEW_MAX_DAYS=90
EXPIRE_GRACE_DAYS=3
SNAP_MAX=3
EOF
  chmod 600 "$envf"
  umask 022   # only .env is private
  ok ".env written ($envf)"
  ENGINE_CHOSEN="$engine"; BOT_IP="$ip"
}

migrate_old() {
  [ "$SERVICE" = "mybot" ] && return 0
  systemctl cat mybot.service >/dev/null 2>&1 || return 0
  local wd; wd="$(systemctl show mybot -p WorkingDirectory --value 2>/dev/null || true)"
  warn "Old service 'mybot.service' found${wd:+ (folder: $wd)} - migrating automatically."
  if [ -n "$wd" ] && [ -f "$wd/vps_db.json" ] && [ ! -f "$INSTALL_DIR/vps_db.json" ]; then
    cp -a "$wd/vps_db.json" "$INSTALL_DIR/vps_db.json" && ok "VPS database copied"
  fi
  systemctl disable --now mybot >/dev/null 2>&1 || true
  ok "Old service stopped (two bots with one token would conflict)"
}

install_service() {
  cat >"/etc/systemd/system/$SERVICE.service" <<EOF
[Unit]
Description=SARTHAK VPS DEPLOY BOT
After=network-online.target docker.service incus.service
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=$INSTALL_DIR
Environment=PATH=/usr/local/bin:/usr/bin:/bin:/snap/bin
ExecStart=$INSTALL_DIR/venv/bin/python -u bot.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable "$SERVICE" >/dev/null 2>&1
  ok "systemd service '$SERVICE' installed (auto-start on boot)"
}

install_helper() {
  local src; src="$(readlink -f "${BASH_SOURCE[0]}" 2>/dev/null || true)"
  if [ -n "$src" ] && [ -f "$src" ]; then
    [ "$src" = "$(readlink -f "$SELF_CMD" 2>/dev/null || true)" ] || install -m 755 "$src" "$SELF_CMD"
  elif curl -fsSL --max-time 30 "$SCRIPT_URL" -o "$SELF_CMD.new" 2>/dev/null && bash -n "$SELF_CMD.new" 2>/dev/null; then
    chmod 755 "$SELF_CMD.new"; mv -f "$SELF_CMD.new" "$SELF_CMD"
  else
    rm -f "$SELF_CMD.new"; warn "Could not install the 'sarthak-vps-bot' command."; return 0
  fi
  ok "Helper command installed: ${B}sarthak-vps-bot${N}"
}

# `update` first fetches the newest installer from GitHub, then runs it.
fetch_latest_and_rerun() {
  [ -z "${SARTHAK_SELF_UPDATED:-}" ] || return 0
  [ "${SARTHAK_FETCH:-0}" = 1 ] || return 0   # default: update from THIS installer (set SARTHAK_FETCH=1 to pull from GitHub)
  local tmp; tmp="$(mktemp)"
  if curl -fsSL --max-time 30 "$SCRIPT_URL" -o "$tmp" 2>/dev/null && bash -n "$tmp" 2>/dev/null; then
    say "Fetched the latest installer from GitHub"
    SARTHAK_SELF_UPDATED=1 bash "$tmp" update "$@"; local rc=$?
    rm -f "$tmp"; exit $rc
  fi
  rm -f "$tmp"; warn "Could not reach GitHub - updating from the bundled version."
}

open_firewall() {
  if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q "Status: active"; then
    ufw allow 22/tcp >/dev/null 2>&1 || true
    ufw allow 20000:39999/tcp >/dev/null 2>&1 || true
    ufw allow 30000:39999/udp >/dev/null 2>&1 || true
  fi
  if command -v firewall-cmd >/dev/null 2>&1 && firewall-cmd --state >/dev/null 2>&1; then
    firewall-cmd --permanent --add-port=20000-39999/tcp >/dev/null 2>&1 || true
    firewall-cmd --permanent --add-port=30000-39999/udp >/dev/null 2>&1 || true
    firewall-cmd --reload >/dev/null 2>&1 || true
  fi
  if command -v iptables >/dev/null 2>&1; then
    iptables -w -N SARTHAK-IN 2>/dev/null || true
    iptables -w -F SARTHAK-IN 2>/dev/null || true
    iptables -w -A SARTHAK-IN -p tcp --dport 20000:39999 -j ACCEPT 2>/dev/null || true
    iptables -w -A SARTHAK-IN -p udp --dport 30000:39999 -j ACCEPT 2>/dev/null || true
    iptables -w -C INPUT -j SARTHAK-IN 2>/dev/null || iptables -w -I INPUT 1 -j SARTHAK-IN 2>/dev/null || true
  fi
  ok "Firewall ports opened (20000-39999)"
}

# Everything the bot needs on ANY Debian/Ubuntu host (Docker, Incus/LXC, KVM VPS...): runs on install AND update.
host_setup() {
  local eng; eng="$(env_get "$INSTALL_DIR/.env" VPS_ENGINE)"; eng="${eng:-${ENGINE_CHOSEN:-lxc}}"
  soft "Installing OpenSSH, iptables, conntrack, curl..." apt_run $APT install openssh-server iptables conntrack curl ca-certificates
  systemctl enable --now ssh >/dev/null 2>&1 || systemctl enable --now sshd >/dev/null 2>&1 || true
  sysctl -w net.ipv4.ip_forward=1 >/dev/null 2>&1 || true
  echo 'net.ipv4.ip_forward=1' > /etc/sysctl.d/99-sarthak.conf
  modprobe overlay >/dev/null 2>&1 || true; modprobe br_netfilter >/dev/null 2>&1 || true
  printf 'overlay\nbr_netfilter\n' > /etc/modules-load.d/sarthak.conf
  command -v docker >/dev/null 2>&1 || setup_docker
  systemctl enable --now docker >/dev/null 2>&1 || true
  if [ "$eng" != "docker" ]; then
    if command -v incus >/dev/null 2>&1 || command -v lxc >/dev/null 2>&1; then
      soft "Preparing Incus/LXC (storage, bridge, forwarding)" bash "$INSTALL_DIR/setup-lxc.sh"
    else
      setup_lxc
    fi
    systemctl enable --now incus >/dev/null 2>&1 || true
  fi
  open_firewall
  ok "Host ready: SSH, port forwarding, firewall, Docker/LXC"
}

wait_online() {
  run "Starting the bot" systemctl restart "$SERVICE"
  local i=0
  [ "$UI" = 1 ] && for i in $(seq 1 12); do
    printf '\r  %s%s%s waiting for the bot to log in... %s(%ss)%s\e[K' "$C" "${SPIN[$((i % 10))]}" "$N" "$GR" "$i" "$N"; sleep 1
  done || sleep 10
  [ "$UI" = 1 ] && printf '\r\e[K'
  if systemctl is-active --quiet "$SERVICE"; then
    ok "Bot is ${G}${B}ONLINE${N}"
    local l; l="$(journalctl -u "$SERVICE" -n 40 --no-pager 2>/dev/null | grep -E "Logged in|synced|animated emoji" | tail -3 || true)"
    [ -n "$l" ] && printf '%s\n' "$l" | sed "s/^/    ${GR}/;s/\$/${N}/"
  else
    warn "Bot did not stay up. Last log lines:"
    journalctl -u "$SERVICE" -n 25 --no-pager || true
    return 1
  fi
}

summary() {  # summary "Installation complete"
  echo; hr
  printf '  %s%s✔ %s%s  %s(took %ss)%s\n' "$G" "$B" "$1" "$N" "$GR" "$((SECONDS - T0))" "$N"
  hr
  printf '  %-10s %s\n' "Folder"  "$INSTALL_DIR"
  printf '  %-10s %s\n' "Status"  "sarthak-vps-bot status"
  printf '  %-10s %s\n' "Logs"    "sarthak-vps-bot logs"
  printf '  %-10s %s\n' "Update"  "sarthak-vps-bot update"
  printf '  %-10s %s\n' "Config"  "nano $INSTALL_DIR/.env   (then: sarthak-vps-bot restart)"
  hr
  if [ -f "$INSTALL_DIR/.env" ]; then
    echo "  ${B}Main .env settings${N}  ${GR}(edit, then: sarthak-vps-bot restart)${N}"
    local k
    for k in PREFIX BOT_NAME PRESENCE_CLOUD_TEXT PRESENCE_ROTATE VPS_HOSTNAME BOT_IMAGE_URL GUILD_ID VPS_ENGINE PUBLIC_IP; do
      printf '  %s%-20s%s %s\n' "$C" "$k" "$N" "$(env_get "$INSTALL_DIR/.env" "$k")"
    done
    hr
  fi
  echo "  Invite the bot with scopes ${B}bot + applications.commands${N}, then use ${B}/admin_deploy${N} in Discord."
  echo "  Animated emoji upload by themselves on first start (about a minute)."
  echo
}

# ==============================================================================
#  ACTIONS
# ==============================================================================
do_install() {
  need_root; need_apt
  TOTAL_STEPS=9
  banner
  step "Checking this server";            sys_info
  step "Configuration";                   write_env
  step "System packages (apt)";           install_deps
  step "Writing bot files";               write_embedded_files
  python3 -I -m py_compile "$INSTALL_DIR/bot.py.new" || die "Embedded bot.py failed to compile."
  mv -f "$INSTALL_DIR/bot.py.new" "$INSTALL_DIR/bot.py"; ok "bot.py + installer files in place"
  step "Python environment";              setup_venv
  step "Animated emoji pack";             make_emoji_pack
  step "Host setup (SSH, firewall, Docker, Incus)"
  host_setup
  step "Service, firewall and command";   migrate_old; install_service; install_helper; open_firewall
  step "Starting the bot";                wait_online || true
  summary "Installation complete!"
}

do_update() {
  need_root; need_apt
  [ -d "$INSTALL_DIR" ] || die "Bot not installed in $INSTALL_DIR. Run the installer first."
  TOTAL_STEPS=6
  banner
  local envf="$INSTALL_DIR/.env"
  if [ -f "$envf" ]; then ask_prefix "$(current_prefix "$envf")"; fi
  step "Backup"
  mkdir -p "$INSTALL_DIR/backups"
  local stamp; stamp="$(date +%Y%m%d-%H%M%S)"
  [ -f "$INSTALL_DIR/vps_db.json" ] && cp -a "$INSTALL_DIR/vps_db.json" "$INSTALL_DIR/backups/vps_db.$stamp.json"
  [ -f "$INSTALL_DIR/.env" ]        && cp -a "$INSTALL_DIR/.env"        "$INSTALL_DIR/backups/env.$stamp"
  [ -f "$INSTALL_DIR/bot.py" ]      && cp -a "$INSTALL_DIR/bot.py"      "$INSTALL_DIR/backups/bot.$stamp.py"
  ok "Saved in $INSTALL_DIR/backups"
  if [ -f "$envf" ]; then
    env_set "$envf" PREFIX "$PREFIX_CHOSEN"
    ok "Prefix saved: ${PREFIX_CHOSEN:-none (text commands off)}"
  fi

  step "Writing updated bot files"
  write_embedded_files
  python3 -I -m py_compile "$INSTALL_DIR/bot.py.new" || { rm -f "$INSTALL_DIR/bot.py.new"; die "New bot.py has a syntax error - update cancelled."; }
  mv -f "$INSTALL_DIR/bot.py.new" "$INSTALL_DIR/bot.py"; ok "bot.py updated"
  step "Python environment";   setup_venv
  step "Animated emoji pack";  make_emoji_pack
  step "Host setup (SSH, firewall, Docker, Incus)"; host_setup
  step "Restarting"
  install_helper
  if ! wait_online; then
    if [ -f "$INSTALL_DIR/backups/bot.$stamp.py" ]; then
      warn "Rolling back to the previous bot.py..."
      cp -a "$INSTALL_DIR/backups/bot.$stamp.py" "$INSTALL_DIR/bot.py"
      systemctl restart "$SERVICE" || true
    fi
    die "Bot failed to start after the update (rolled back)."
  fi
  summary "Update complete!  (.env and database kept)"
}

do_uninstall() {
  need_root
  yesno "Stop and remove the bot service and helper command?" n || exit 0
  systemctl disable --now "$SERVICE" >/dev/null 2>&1 || true
  rm -f "/etc/systemd/system/$SERVICE.service" "$SELF_CMD"
  systemctl daemon-reload
  ok "Service removed. Your VPS containers are NOT touched."
  if yesno "Also delete $INSTALL_DIR (.env and vps_db.json included)?" n; then
    rm -rf "$INSTALL_DIR"; ok "Deleted $INSTALL_DIR"
  else
    ok "Kept $INSTALL_DIR"
  fi
}

do_restart() { need_root; systemctl restart "$SERVICE" && ok "Restarted"; }
do_logs()    { journalctl -u "$SERVICE" -f -n 60; }
do_status()  { systemctl status "$SERVICE" --no-pager || true; }

menu() {
  banner
  echo "    ${C}1${N}  Install the bot"
  echo "    ${C}2${N}  Update the bot   ${GR}(asks for the command prefix)${N}"
  echo "    ${C}3${N}  Restart the bot"
  echo "    ${C}4${N}  View logs"
  echo "    ${C}5${N}  Check status"
  echo "    ${C}6${N}  Uninstall"
  echo "    ${C}0${N}  Exit"
  echo
  if ! have_tty; then
    warn "No interactive terminal found - nothing was started."
    echo "  Run it with an action instead:  ${B}bash install.sh install${N}  |  update  |  restart  |  logs  |  status  |  uninstall"
    exit 0
  fi
  local c=""
  while true; do
    read -r -p "  ${C}?${N} Choose ${GR}[0-6]${N}: " c <"$TTY" || exit 0
    case "$c" in [0-6]) break ;; *) warn "Type a number from 0 to 6 and press Enter." ;; esac
  done
  case "$c" in
    1) if [ -f "$INSTALL_DIR/bot.py" ] && ! yesno "The bot is already installed in $INSTALL_DIR. Install again from scratch?" n; then
         echo "  Use option 2 to update. Nothing changed."; exit 0
       fi
       do_install ;;
    2) need_root; fetch_latest_and_rerun; do_update ;;
    3) do_restart ;;
    4) do_logs ;;
    5) do_status ;;
    6) do_uninstall ;;
    *) exit 0 ;;
  esac
}

main() {
  local cmd="${1:-menu}"; shift || true
  for a in "$@"; do case "$a" in -y|--yes) ASSUME_YES=1 ;; esac; done
  case "$cmd" in
    install)   do_install ;;
    update)    need_root; fetch_latest_and_rerun "$@"; do_update ;;
    restart)   do_restart ;;
    logs)      do_logs ;;
    status)    do_status ;;
    uninstall) do_uninstall ;;
    menu|"")   menu ;;
    *) die "Unknown: '$cmd'. Use: install|update|restart|logs|status|uninstall" ;;
  esac
}

main "$@"
exit 0
