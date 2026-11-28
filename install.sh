#!/usr/bin/env bash
# ==============================================================================
#  Sarthak34 VPS DEPLOY BOT  -  installer / updater
#
#    1) Install the bot   -> asks for Discord token + .env values, sets up everything
#    2) Update the bot    -> pulls the latest code, keeps your .env + database
#
#  Run as root on Debian / Ubuntu:
#     bash <(curl -fsSL https://raw.githubusercontent.com/Sarthak34/VPS-Deploy-Bot/main/install.sh)
#  Later you can simply use:   sarthak-vps-bot            (menu)
#                              sarthak-vps-bot update | restart | logs | status
# ==============================================================================
set -Eeuo pipefail

REPO_URL="${REPO_URL:-https://github.com/Sarthak34/VPS-Deploy-Bot.git}"
BRANCH="${BRANCH:-main}"
INSTALL_DIR="${INSTALL_DIR:-/opt/sarthak-vps-bot}"
SERVICE="${SERVICE:-sarthak-vps-bot}"
SELF_CMD="/usr/local/bin/sarthak-vps-bot"
TTY="${INSTALL_TTY:-/dev/tty}"

# ---------- pretty output ----------
if [ -t 1 ]; then B=$'\e[1m'; R=$'\e[31m'; G=$'\e[32m'; Y=$'\e[33m'; C=$'\e[36m'; N=$'\e[0m'; else B=; R=; G=; Y=; C=; N=; fi
say()  { printf '%s\n' "${C}➜${N} $*"; }
ok()   { printf '%s\n' "${G}✔${N} $*"; }
warn() { printf '%s\n' "${Y}!${N} $*"; }
die()  { printf '%s\n' "${R}✘ $*${N}" >&2; exit 1; }
on_err() { die "Failed at line $1. Fix the error above and run the script again (it is safe to re-run)."; }
trap 'on_err $LINENO' ERR

# ---------- prompts (read from the terminal, so it also works with curl | bash) ----------
ask() {            # ask "Question" "default"
  local q="$1" d="${2-}" a=""
  if [ -n "$d" ]; then read -r -p "$q [$d]: " a <"$TTY" || true
  else read -r -p "$q: " a <"$TTY" || true; fi
  printf '%s' "${a:-$d}"
}
ask_secret() {     # ask_secret "Question"
  local a=""
  read -r -s -p "$1: " a <"$TTY" || true
  printf '\n' >&2
  printf '%s' "$a"
}
yesno() {          # yesno "Question" "y|n"  -> returns 0 for yes
  local a; a="$(ask "$1 (y/n)" "${2:-y}")"
  [[ "$a" =~ ^[Yy] ]]
}

need_root() { [ "$(id -u)" -eq 0 ] || die "Run as root:  sudo -i   and then run this again."; }
need_apt()  { command -v apt-get >/dev/null 2>&1 || die "This installer supports Debian / Ubuntu (apt) only."; }
[ -r "$TTY" ] || { [ "${BASH_SOURCE[0]}" != "$0" ] || die "No terminal found. Run this from an interactive SSH session."; }

APT="apt-get -o DPkg::Lock::Timeout=600 -y -qq"

# ---------- install steps ----------
install_deps() {
  say "Installing system packages (git, python3, venv, curl, iptables, dnsmasq-base)..."
  export DEBIAN_FRONTEND=noninteractive
  $APT update
  $APT install git curl ca-certificates python3 python3-venv python3-pip iptables dnsmasq-base >/dev/null
  ok "System packages ready"
}

setup_lxd() {
  if command -v lxc >/dev/null 2>&1 || [ -x /snap/bin/lxc ]; then
    ok "LXD already installed"; return 0
  fi
  warn "LXD was not found. The bot needs LXD to create VPS containers."
  yesno "Install LXD now (via snap)?" y || { warn "Skipped. Install LXD later; the bot repairs the profile/network itself."; return 0; }
  set +e; trap - ERR
  export DEBIAN_FRONTEND=noninteractive
  $APT install snapd >/dev/null 2>&1
  systemctl enable --now snapd.socket >/dev/null 2>&1
  snap wait system seed.loaded >/dev/null 2>&1
  snap install lxd >/dev/null 2>&1
  [ -x /snap/bin/lxc ] && ln -sf /snap/bin/lxc /usr/local/bin/lxc
  [ -x /snap/bin/lxd ] && ln -sf /snap/bin/lxd /usr/local/bin/lxd
  if command -v lxc >/dev/null 2>&1 || [ -x /snap/bin/lxc ]; then
    /snap/bin/lxd init --auto >/dev/null 2>&1 || lxd init --auto >/dev/null 2>&1
    ok "LXD installed"
  else
    warn "Could not install LXD automatically. Install it manually, then run:  sarthak-vps-bot restart"
  fi
  set -e; trap 'on_err $LINENO' ERR
}

fetch_code() {
  if [ -d "$INSTALL_DIR/.git" ]; then
    say "Code already in $INSTALL_DIR - updating..."
    git -C "$INSTALL_DIR" fetch --quiet origin "$BRANCH"
    git -C "$INSTALL_DIR" checkout -q "$BRANCH" 2>/dev/null || true
    git -C "$INSTALL_DIR" reset --hard -q "origin/$BRANCH"
  else
    [ ! -e "$INSTALL_DIR" ] || [ -z "$(ls -A "$INSTALL_DIR" 2>/dev/null)" ] \
      || die "$INSTALL_DIR exists but is not a git checkout. Move it away or set INSTALL_DIR=/other/path"
    say "Downloading the bot from GitHub..."
    mkdir -p "$(dirname "$INSTALL_DIR")"
    git clone --quiet --depth 1 -b "$BRANCH" "$REPO_URL" "$INSTALL_DIR" \
      || die "Could not clone $REPO_URL  (check the repo name / branch, or set REPO_URL=...)"
  fi
  ok "Code ready"
}

setup_venv() {
  say "Setting up Python environment..."
  [ -d "$INSTALL_DIR/venv" ] || python3 -m venv "$INSTALL_DIR/venv"
  "$INSTALL_DIR/venv/bin/pip" install --quiet --upgrade pip
  "$INSTALL_DIR/venv/bin/pip" install --quiet -r "$INSTALL_DIR/requirements.txt"
  ok "Python packages installed"
}

public_ip() {
  local ip=""
  ip="$(curl -4 -fsS --max-time 6 https://api.ipify.org 2>/dev/null || true)"
  [ -n "$ip" ] || ip="$(curl -4 -fsS --max-time 6 https://ifconfig.me 2>/dev/null || true)"
  printf '%s' "$ip"
}

check_token() {    # prints the bot name if the token is valid
  local out
  out="$(curl -fsS --max-time 10 -H "Authorization: Bot $1" https://discord.com/api/v10/users/@me 2>/dev/null || true)"
  [ -n "$out" ] || return 1
  printf '%s' "$out" | python3 -c 'import sys,json; d=json.load(sys.stdin); print(d["username"]) if "username" in d else sys.exit(1)' 2>/dev/null
}

write_env() {
  local envf="$INSTALL_DIR/.env"
  if [ -f "$envf" ]; then
    warn "An existing .env was found in $INSTALL_DIR"
    if yesno "Keep your existing .env (recommended)?" y; then ok "Keeping existing .env"; return 0; fi
    cp -a "$envf" "$envf.bak.$(date +%s)"
  fi

  echo
  echo "${B}━━━━━━━━━━  Bot configuration (.env)  ━━━━━━━━━━${N}"
  echo "Discord Developer Portal -> your application -> Bot:"
  echo "  • copy the ${B}Token${N}"
  echo "  • turn ON  ${B}Message Content Intent${N}  and  ${B}Server Members Intent${N}"
  echo

  local token name=""
  while true; do
    token="$(ask_secret "1) Discord BOT TOKEN")"
    [ -n "$token" ] || { warn "Token is required."; continue; }
    if name="$(check_token "$token")"; then ok "Token is valid - bot account: ${B}$name${N}"; break; fi
    warn "Discord rejected this token (or no internet)."
    yesno "Use it anyway?" n && break
  done

  local owners
  while true; do
    owners="$(ask "2) Owner/admin Discord USER ID(s), comma separated (empty = app owner)" "")"
    owners="${owners// /}"
    if [ -z "$owners" ] || [[ "$owners" =~ ^[0-9]+(,[0-9]+)*$ ]]; then break; fi
    warn "Only numbers separated by commas, e.g. 123456789012345678,987654321098765432"
  done

  local guild
  while true; do
    guild="$(ask "3) Your Discord SERVER (guild) ID - makes slash commands instant (0 = global)" "0")"
    [[ "$guild" =~ ^[0-9]+$ ]] && break
    warn "Numbers only."
  done

  local bname ip panel_on="1" panel_port="8080" panel_pw=""
  bname="$(ask "4) Bot / brand name" "SARTHAK OFFICIAL")"

  ip="$(public_ip)"
  ip="$(ask "5) This server's public IPv4 (users connect here)" "${ip:-}")"
  [ -n "$ip" ] || warn "No IP set - SSH/port info in Discord will show SERVER_IP. Edit PUBLIC_IP in .env later."

  if yesno "6) Enable the web panel?" y; then
    panel_port="$(ask "   Panel port" "8080")"
    panel_pw="$(ask_secret "   Panel admin password (empty = auto-generate)")"
    if [ -z "$panel_pw" ]; then panel_pw="$(head -c 18 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 16)"; GEN_PW=1; fi
  else
    panel_on="0"
  fi

  umask 077
  cat >"$envf" <<EOF
# Generated by the Sarthak34 VPS DEPLOY BOT installer on $(date -u +%F)
DISCORD_TOKEN="$token"
OWNER_IDS=$owners
GUILD_ID=$guild
BOT_NAME="$bname"
PUBLIC_IP=$ip
SHARED_IPV4=$ip

PANEL_ENABLED=$panel_on
PANEL_HOST=0.0.0.0
PANEL_PORT=$panel_port
PANEL_URL=http://$ip:$panel_port
PANEL_ADMIN_PASSWORD="$panel_pw"

LXC_ENABLE=1
PTERO_SAFE=1
SSH_PORT_MIN=20000
SSH_PORT_MAX=29999
PORT_MIN=30000
PORT_MAX=39999
MAX_PORTS_USER=5
RENEW_DAYS=30
RENEW_COST=2
RENEW_MAX_DAYS=90
EOF
  chmod 600 "$envf"
  ok ".env written ($envf)"
  PANEL_PORT_CHOSEN="$panel_port"; PANEL_ON="$panel_on"; PANEL_PW_SHOWN="$panel_pw"; BOT_IP="$ip"
}

migrate_old() {
  # Old manual setup (mybot.service) -> keep its database / .env, avoid two bots on one token
  [ "$SERVICE" = "mybot" ] && return 0
  systemctl cat mybot.service >/dev/null 2>&1 || return 0
  local wd; wd="$(systemctl show mybot -p WorkingDirectory --value 2>/dev/null || true)"
  warn "An old service 'mybot.service' exists${wd:+ (folder: $wd)}."
  if [ -n "$wd" ] && [ -f "$wd/vps_db.json" ] && [ ! -f "$INSTALL_DIR/vps_db.json" ]; then
    yesno "Copy your existing VPS database ($wd/vps_db.json) into the new install?" y \
      && cp -a "$wd/vps_db.json" "$INSTALL_DIR/vps_db.json" && ok "Database copied"
  fi
  if yesno "Stop and disable the old mybot.service (two bots with one token conflict)?" y; then
    systemctl disable --now mybot >/dev/null 2>&1 || true
    ok "Old service stopped"
  fi
}

install_service() {
  cat >"/etc/systemd/system/$SERVICE.service" <<EOF
[Unit]
Description=Sarthak34 VPS DEPLOY BOT
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=$INSTALL_DIR
Environment=PATH=/usr/local/bin:/usr/bin:/bin:/snap/bin
ExecStart=$INSTALL_DIR/venv/bin/python bot.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable "$SERVICE" >/dev/null 2>&1
  ok "systemd service '$SERVICE' installed"
}

install_helper() {
  if [ -f "$INSTALL_DIR/install.sh" ]; then
    cp "$INSTALL_DIR/install.sh" "$SELF_CMD.new" && chmod +x "$SELF_CMD.new" && mv -f "$SELF_CMD.new" "$SELF_CMD"
  fi
}

open_firewall() {
  command -v ufw >/dev/null 2>&1 || return 0
  case "$(ufw status 2>/dev/null || true)" in *"Status: active"*) ;; *) return 0 ;; esac
  say "ufw is active - opening bot ports..."
  [ "${PANEL_ON:-0}" = "1" ] && ufw allow "${PANEL_PORT_CHOSEN:-8080}/tcp" >/dev/null 2>&1 || true
  ufw allow 20000:29999/tcp >/dev/null 2>&1 || true
  ufw allow 30000:39999/tcp >/dev/null 2>&1 || true
  ufw allow 30000:39999/udp >/dev/null 2>&1 || true
  ok "Firewall ports opened (VPS SSH + game ports)"
}

wait_online() {
  say "Starting the bot (waiting 10s to make sure it stays up)..."
  systemctl restart "$SERVICE"
  sleep 10
  if systemctl is-active --quiet "$SERVICE"; then
    ok "Bot is running"
  else
    warn "Bot did not stay up. Last log lines:"
    journalctl -u "$SERVICE" -n 25 --no-pager || true
    return 1
  fi
}

# ---------- actions ----------
do_install() {
  need_root; need_apt
  echo "${B}━━━━━━━━━━  Sarthak34 VPS DEPLOY BOT  -  INSTALL  ━━━━━━━━━━${N}"
  install_deps
  fetch_code
  setup_venv
  write_env
  setup_lxd
  migrate_old
  install_service
  install_helper
  open_firewall
  wait_online || true

  echo
  echo "${G}${B}✔ Installation finished${N}"
  echo "  Folder     : $INSTALL_DIR"
  echo "  Service    : systemctl status $SERVICE"
  echo "  Logs       : sarthak-vps-bot logs"
  echo "  Update     : sarthak-vps-bot update"
  echo "  Config     : nano $INSTALL_DIR/.env   (then: sarthak-vps-bot restart)"
  if [ "${PANEL_ON:-0}" = "1" ]; then
    echo "  Web panel  : http://${BOT_IP:-YOUR_IP}:${PANEL_PORT_CHOSEN}"
    [ -n "${GEN_PW:-}" ] && echo "  Panel pass : ${B}${PANEL_PW_SHOWN}${N}  (saved in .env)"
  fi
  echo
  echo "Invite the bot to your server, then use /admin_deploy in Discord."
}

do_update() {
  need_root; need_apt
  [ -d "$INSTALL_DIR/.git" ] || die "Bot is not installed in $INSTALL_DIR. Choose '1) Install the bot' first."
  echo "${B}━━━━━━━━━━  Sarthak34 VPS DEPLOY BOT  -  UPDATE  ━━━━━━━━━━${N}"

  mkdir -p "$INSTALL_DIR/backups"
  local stamp; stamp="$(date +%Y%m%d-%H%M%S)"
  [ -f "$INSTALL_DIR/vps_db.json" ] && cp -a "$INSTALL_DIR/vps_db.json" "$INSTALL_DIR/backups/vps_db.$stamp.json"
  [ -f "$INSTALL_DIR/.env" ]       && cp -a "$INSTALL_DIR/.env"       "$INSTALL_DIR/backups/env.$stamp"
  ok "Backup saved in $INSTALL_DIR/backups"

  local old new
  old="$(git -C "$INSTALL_DIR" rev-parse HEAD)"
  if [ -n "$(git -C "$INSTALL_DIR" status --porcelain --untracked-files=no)" ]; then
    warn "You edited bot files locally - saving your edits with 'git stash' (restore: git -C $INSTALL_DIR stash pop)."
    git -C "$INSTALL_DIR" stash push -q -m "local edits before update $stamp" || true
  fi
  say "Checking GitHub for updates..."
  git -C "$INSTALL_DIR" fetch --quiet origin "$BRANCH"
  new="$(git -C "$INSTALL_DIR" rev-parse "origin/$BRANCH")"
  if [ "$old" = "$new" ]; then
    ok "Already up to date ($(git -C "$INSTALL_DIR" rev-parse --short HEAD))"
    return 0
  fi
  git -C "$INSTALL_DIR" reset --hard -q "origin/$BRANCH"
  say "Updated: $(git -C "$INSTALL_DIR" rev-parse --short "$old") -> $(git -C "$INSTALL_DIR" rev-parse --short HEAD)"
  git -C "$INSTALL_DIR" --no-pager log --oneline "$old..HEAD" | head -10 || true

  setup_venv
  if ! "$INSTALL_DIR/venv/bin/python" -m py_compile "$INSTALL_DIR/bot.py"; then
    warn "The new bot.py has a syntax error - rolling back to the previous version."
    git -C "$INSTALL_DIR" reset --hard -q "$old"
    die "Update cancelled. Your bot was not changed."
  fi
  install_helper
  if ! wait_online; then
    warn "New version failed to start - rolling back."
    git -C "$INSTALL_DIR" reset --hard -q "$old"
    systemctl restart "$SERVICE" || true
    die "Rolled back to the previous version."
  fi
  echo
  echo "${G}${B}✔ Update finished${N}  (.env and database were kept)"
}

do_restart() { need_root; systemctl restart "$SERVICE" && ok "Restarted"; }
do_logs()    { journalctl -u "$SERVICE" -f -n 60; }
do_status()  { systemctl status "$SERVICE" --no-pager || true; }

menu() {
  echo
  echo "${B}  Sarthak34 VPS DEPLOY BOT${N}"
  echo "  ─────────────────────────"
  echo "  1) Install the bot"
  echo "  2) Update the bot"
  echo "  0) Exit"
  echo
  case "$(ask "Choose" "")" in
    1) do_install ;;
    2) do_update ;;
    *) exit 0 ;;
  esac
}

main() {
  case "${1:-menu}" in
    install) do_install ;;
    update)  do_update ;;
    restart) do_restart ;;
    logs)    do_logs ;;
    status)  do_status ;;
    menu|"") menu ;;
    *) die "Unknown command '$1'. Use: install | update | restart | logs | status" ;;
  esac
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then main "$@"; exit 0; fi
