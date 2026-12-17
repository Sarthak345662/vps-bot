#!/usr/bin/env bash
# ==============================================================================
#  ZENITH VPS BOT  -  one-command AUTOMATIC installer / updater
#
#  Install:   bash <(curl -fsSL https://raw.githubusercontent.com/Sarthak345662/vps-bot/main/install.sh)
#  Afterwards use the helper:  sarthak-vps-bot [install|update|restart|logs|status|uninstall]
#
#  Everything is automatic: apt packages, Python venv, Docker, Incus/LXC, animated emoji pack,
#  systemd service, firewall. You only type the things nobody else can know (bot token, owner id).
#  bot.py, make_emojis.py and setup-lxc.sh are embedded below - this one file is all you need.
#
#  Fully non-interactive:  export DISCORD_TOKEN=... [OWNER_IDS GUILD_ID BOT_NAME PUBLIC_IP VPS_ENGINE]
#                          bash install.sh install --yes
# ==============================================================================
set -Eeuo pipefail

INSTALL_DIR="${INSTALL_DIR:-/opt/sarthak-vps-bot}"
SERVICE="${SERVICE:-sarthak-vps-bot}"
SELF_CMD="/usr/local/bin/sarthak-vps-bot"
SCRIPT_URL="${SCRIPT_URL:-https://raw.githubusercontent.com/Sarthak345662/vps-bot/main/install.sh}"
TTY="${INSTALL_TTY:-/dev/tty}"
LOG="${INSTALL_LOG:-/var/log/zenith-vps-bot-install.log}"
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
  local art=(
' ███████╗███████╗███╗   ██╗██╗████████╗██╗  ██╗'
' ╚══███╔╝██╔════╝████╗  ██║██║╚══██╔══╝██║  ██║'
'   ███╔╝ █████╗  ██╔██╗ ██║██║   ██║   ███████║'
'  ███╔╝  ██╔══╝  ██║╚██╗██║██║   ██║   ██╔══██║'
' ███████╗███████╗██║ ╚████║██║   ██║   ██║  ██║'
' ╚══════╝╚══════╝╚═╝  ╚═══╝╚═╝   ╚═╝   ╚═╝  ╚═╝')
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
AA==
B64EOF
  base64 -d <<'B64EOF' | gzip -dc > "$INSTALL_DIR/make_emojis.py"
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
9d0H+OohlP//LodPfmWIAAA=
B64EOF
  base64 -d <<'B64EOF' | gzip -dc > "$INSTALL_DIR/setup-lxc.sh"
H4sIAE/MI2sC/6VWbXPiNhD+7l/xHMnkpa0w3PRDkxyZIeC0TFPIGJK21+tkZFuAipF8kkzCXe6/
d21DQlrIzbRfbEu7+2i1L896742fW+NHUvlCLRBxO/X20FPW8TS19BHnFkdXv3WOoRU4uiKSXPk3
Ua5cjqm2DlwlyIzIuBEW0mGsDdxU4PZ6iEi7OsKcLC2MpoVnhQMT3h+o7R/JBCw/rqGFBv7E4yM+
Q8RTjdqmRe0M4oFgm2f44omHTBuHbnDRa/fvLsNBfxT0uy2llVROGB47uRDeRa/fqtW8WM/nhXNs
AVne49xPxMJXeZri7flBEwcHKFRLIXnEPpFTtFEjZ0i0YZ4+xLuMSeTJMV5YnxX3Vx7AM8cmdOE8
S7gTYB8/bmzKKshgy0KAODcpYs5iYZwcy5gMLCYqzyZIbcSMSAW3AjJzPEpJFDkztiwzemIJtA5f
uNjXdq1Ie+TWm12nbQ3Ik9/AfJZIA5ZVsATiz8TSSFUehspZNrbDK0ydy+yp72ezia1/4lGULusU
ukK/zm0Mpv+N4a/0SF7BcYfzZzWrcxMLW0+ldfVkpcxKl5ktr19fqeDdu2Aw8gJVbCanWArrjZaZ
sKdIROTdhD362uVhCehXgN4wl64w2/98G4TD3qB/1xl0g377l+CL19HzTCuhHMnnXCqvbeIpqccu
N6XNUULYYJQNKkPGN6TH3lBOlEjYxfL09TgU9yhisbVm8GoeSWEs6fFczIBdWifmsUshyuCQd0rf
72gEaj1ncuERyh5mwiiRIpLOoqtjWlLorUwEIxqAEiKx3lwnVHmRgF4Ik/LlTsQnxcjcKeHGMqU2
3aldxm+MwxXqB7Vp9UEdrouEUHPqAZZqnhQFIpR0U0atSHlVY68kkUMyrMts8T097oiT7rlJWs0n
CIoPBYeMT07YP+0rGdg9tmLsdH+P0mCsY07OqVEJE0fWacMnApnWKb6lKMhkQkVRtmbBFlgrFLVO
OaJD5tQMsV0Q9PMxj5gQw1LGUX9q0pJ1VpTTWiV2RT3o9XujVq3a48lcqtKdgkpT4pBKmj4k692y
etq3LSrkMdjFj+SIzl2WuxZfcJnCX3DjpzIiP1yxZs3ii/ghiXHYYCeHx2cYvifzI0LBN/ihAR/N
RgPHJCicHL6vgU0c3jYajYpdSb1YbIhT4vhnYbNBLu0XnpIzPHeaXqtYsYhTVRIzlxS4sR8bQS1D
VaGzFeiWTH0Fk2ivaoOq9IupVwyzctLR7LK4HIS/tsMuyLobDq7BzpFSXxZKRX9UGaal0flk6hXD
8CJEmQBKRmQaNEwSep0h0VUSZUbJVzPYKfUn5TOsbZs1m8NsPQJ20/eTCuujO+j8HITsZhiEOyv3
pU3nhQ2TK6/YX2h3OsH1aBvMs3XvK9avH6bX6nO6slKOZvqM0hQ7oj2iw2A4al9c9YY/Bd3vwuCq
PQq6/9Gv/3NQRbgJzQSvbGKpxnpb0qq/GSqLuzBod38nTlWtqmE3fnYK8WW7dxV0X/zq/A2TtCWv
mgkAAA==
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
BOT_NAME=ZENITH HOST
# Hostname shown inside every VPS
VPS_HOSTNAME=zenith
# Rotating status text (📦 N VPS created -> 🖥️ N VPS running -> ☁️ this text)
PRESENCE_CLOUD_TEXT=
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

install_deps() {
  run "Refreshing package lists (apt update)" $APT update
  if [ "${UPGRADE_SYSTEM:-0}" = 1 ]; then run "Upgrading installed packages (apt upgrade)" $APT upgrade; fi
  run "Installing python3, venv, pip, git, curl, iptables, jq, unzip..." \
    $APT install git curl ca-certificates gnupg lsb-release python3 python3-venv python3-pip python3-dev \
         iptables jq unzip btrfs-progs
  soft "Installing lxcfs (each VPS sees its own RAM)" $APT install lxcfs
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

write_env() {
  local envf="$INSTALL_DIR/.env"
  if [ -f "$envf" ]; then
    warn "Existing .env found in $INSTALL_DIR"
    if [ "$ASSUME_YES" = 1 ] || yesno "Keep your existing .env (recommended)?" y; then
      ok "Keeping existing .env"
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

  local bname="${BOT_NAME:-}"
  [ -n "$bname" ] || bname="$(ask "Bot / brand name" "ZENITH HOST")"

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
# Generated by the ZENITH VPS DEPLOY BOT installer on $(date -u +%F)
DISCORD_TOKEN="$token"
OWNER_IDS=$owners
GUILD_ID=$guild
CLEAR_GLOBAL=0
BOT_NAME="$bname"
VPS_HOSTNAME=sarthak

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
Description=ZENITH VPS DEPLOY BOT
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
