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
ASSUME_YES=0
ENGINE_CHOSEN=""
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
k7vEdAQA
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
# systemd inside VPS: empty = off, 1 = systemd, priv = privileged systemd
SYSTEMD=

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
    for k in BOT_NAME PRESENCE_CLOUD_TEXT PRESENCE_ROTATE VPS_HOSTNAME BOT_IMAGE_URL GUILD_ID VPS_ENGINE PUBLIC_IP; do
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
  step "Backup"
  mkdir -p "$INSTALL_DIR/backups"
  local stamp; stamp="$(date +%Y%m%d-%H%M%S)"
  [ -f "$INSTALL_DIR/vps_db.json" ] && cp -a "$INSTALL_DIR/vps_db.json" "$INSTALL_DIR/backups/vps_db.$stamp.json"
  [ -f "$INSTALL_DIR/.env" ]        && cp -a "$INSTALL_DIR/.env"        "$INSTALL_DIR/backups/env.$stamp"
  [ -f "$INSTALL_DIR/bot.py" ]      && cp -a "$INSTALL_DIR/bot.py"      "$INSTALL_DIR/backups/bot.$stamp.py"
  ok "Saved in $INSTALL_DIR/backups"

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
  echo "    ${C}1${N}  Install the bot   ${GR}(fully automatic)${N}"
  echo "    ${C}2${N}  Update the bot"
  echo "    ${C}3${N}  Restart the bot"
  echo "    ${C}4${N}  View logs"
  echo "    ${C}5${N}  Check status"
  echo "    ${C}6${N}  Uninstall"
  echo "    ${C}0${N}  Exit"
  echo
  case "$(ask "Choose" "1")" in
    1) do_install ;;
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
