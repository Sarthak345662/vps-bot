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
need_apt()  { command -v apt-get >/dev/null 2>&1 || die "Only Debian/Ubuntu (apt) is supported."; }
export DEBIAN_FRONTEND=noninteractive
APT="apt-get -o DPkg::Lock::Timeout=600 -o Dpkg::Options::=--force-confold -y -qq"

# ==============================================================================
#  EMBEDDED FILES  (gzip + base64, written to disk at install/update time)
# ==============================================================================
write_embedded_files() {
  mkdir -p "$INSTALL_DIR"

  base64 -d <<'B64EOF' | gzip -dc > "$INSTALL_DIR/bot.py.new"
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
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
  local tmp; tmp="$(mktemp)"
  if curl -fsSL --max-time 30 "$SCRIPT_URL" -o "$tmp" 2>/dev/null && bash -n "$tmp" 2>/dev/null; then
    say "Fetched the latest installer from GitHub"
    SARTHAK_SELF_UPDATED=1 bash "$tmp" update "$@"; local rc=$?
    rm -f "$tmp"; exit $rc
  fi
  rm -f "$tmp"; warn "Could not reach GitHub - updating from the bundled version."
}

open_firewall() {
  command -v ufw >/dev/null 2>&1 || { ok "No ufw firewall - nothing to open"; return 0; }
  case "$(ufw status 2>/dev/null || true)" in *"Status: active"*) ;; *) ok "ufw is inactive - nothing to open"; return 0 ;; esac
  ufw allow 20000:29999/tcp >/dev/null 2>&1 || true
  ufw allow 30000:39999/tcp >/dev/null 2>&1 || true
  ufw allow 30000:39999/udp >/dev/null 2>&1 || true
  ok "Firewall ports opened (20000-39999)"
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
  step "Container engines (Incus + Docker)"
  case "${ENGINE_CHOSEN:-lxc}" in
    lxc)    setup_lxc; setup_docker ;;   # Docker stays as the fallback engine
    docker) setup_docker ;;
  esac
  step "Service, firewall and command";   migrate_old; install_service; install_helper; open_firewall
  step "Starting the bot";                wait_online || true
  summary "Installation complete!"
}

do_update() {
  need_root
  [ -d "$INSTALL_DIR" ] || die "Bot not installed in $INSTALL_DIR. Run the installer first."
  TOTAL_STEPS=5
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
