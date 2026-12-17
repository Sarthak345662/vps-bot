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
#  Fully non-interactive:  export DISCORD_TOKEN=... [OWNER_IDS GUILD_ID BOT_NAME PUBLIC_IP VPS_ENGINE]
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
H4sIAAAAAAACA6VWbW/bNhD+rl9xdYom2UbLCfZhTeoAjq1sxjK7kN1u6zoElETbnCVSJSk37st/
30PJSRzUboHtiyTy7h4e7+U5HTwJK2vCRKpQqBUl3C6CAxoq63ieW3yklaWj6z/6x6QVcRqIRHIV
vkoq5SpaaOuIq4xKI0puhCXpaKYNuYWg1y8nlGjXpriCpSWjsQiscMREUBXcLqlzekpEB8RLR0ux
tjUWoDTNZA60ogJ+IrDFM57kgpK11w3+otbTI5kRq45b1KUO/U2fPtFHEulCU2v7vNY5iVs4dXJO
nwNxW2rjaBBdDnujm6t4PJpGo0FXaSWVE4anTq5EcDkcdVutINVF4d1hK5J1FC7CTKxCVeU5nV48
O6Fnz8ir1kJ4xD7AKWy04AxEW+b5bbrPGKJAzuiR9bmPngrI35TNEa6qzLgTxN6929qUTYqIrb2A
0srklHKWCuPkTKYwsDRXVTmn3CbMiFxwK0iWzsfRUuLMzLLS6LkFaJtC4dJQ2ztF7MGtJ/tO2xmQ
e7+JimUmDbGygQVIiOwaqerDqHGWzezkmhbOlfYsDMvl3LY/8CTJ122Ezuu3uU2J6S8xwo0e5A0c
d3TxoGZ1ZVJh27m0rp1tlFntMrP19dsbFXrxIhpPg0j5zeyM1sIG03Up7BllIglexUN87fOwBgwb
wGBSSefNnn58HcWT4Xh00x8PolHvt+hz0NdFqZVQDvKCSxX0TLqAeuoqU9scZcAmhmygDBnfkh4H
EzlXImOX67Ovx8Hfw8diZ83QV/MIhZnE46GYiezaOlGkLidRBwfeKf1+TyOg9ZypRACUA7SxUSKn
RDpLA51iidBbmQkGEiElRGaDQmeoPPS1XgmT8/VexHvFxNwo4UAKaNO92nX8ZnS4QX2rtq3eqsO7
IgFqhR5gueYZCsRy4xZ8ydCLSKyaBTWLHMKyLcvVj3jcgNLec5N1T+4xECBEB9bPn7MvABohsfe0
E2TvBQ6QCGMdc7JAqyrQ1pF12vC5oFLrnL5HHGQ2R1nUzen5gu4UfLUjSzikQDukdgXoh2M+0Ry0
ipxT+75Na97ZkE53k9oN+dBwNJx2W80ezwqpanc8meZgkUaa32Z3u3X99F53UcozYpc/wxFdubJy
Xb7iMqdwxU2YywR+OL9mJ/4LDJGldNhhzw+Pz2nyBuZHQKHv6KcOhXTS6dAxBN7JyZsWsbmj006n
0/Ar1P1iS5yD5R+EJx249NR7Cmd45TRem1ixhKMuwc01CW7tp5gzTqAudLkB3ZGpb2CC+JpGaIrf
T00/DOtJidln6Woc/96LBwTrQTx+SeyCcnSmV/Id0mQYS6Or+SLww/QypjoBSEZiOhgnGV7nlOkm
ibJE8tWS7AIdinzGrV3TZnuc3Q2B/QR+r8JGNBj3f41i9moSxXsr97FN/5ENkxuv2D/U6/ejl9Nd
MA/Ww29Yf/0wfade4MpKOUz1JdKUOhAfCDGaTHuX18PJL9Hghzi67k2jwX/06/8c1FBuhqkQ1E0s
1UzvSlrzP4OyuImj3uBPsKrqNg279bvjxVe94XU0ePSz8y+pbpD02gkAAA==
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
BOT_NAME=SARTHAK HOST
# Hostname shown inside every VPS
VPS_HOSTNAME=sarthak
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
  [ -n "$bname" ] || bname="$(ask "Bot / brand name" "SARTHAK HOST")"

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
