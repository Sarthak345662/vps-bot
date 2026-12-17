# Sarthak34 VPS DEPLOY BOT

[![1. Install bot](https://img.shields.io/badge/1.-Install_Bot-blue?style=for-the-badge&logo=discord&logoColor=white)](#1-install-the-bot)
[![2. Update the bot](https://img.shields.io/badge/2.-Update_the_Bot-blue?style=for-the-badge&logo=github&logoColor=white)](#2-update-the-bot)

A Discord bot that deploys and manages VPS containers (LXD) for your members: `/admin_deploy`, `/manage`,
SSH access, sshx sessions, port forwarding for game servers (Minecraft etc.), renewals and a web panel.

---

## Requirements

- A Linux server with **root** access (Debian 12/13 or Ubuntu 22.04/24.04)
- A Discord bot application: <https://discord.com/developers/applications>
  - **Bot → Token** (you will paste it during install)
  - **Bot → Privileged Gateway Intents → turn ON** `Message Content Intent` and `Server Members Intent`
  - Invite it with the `bot` + `applications.commands` scopes

---

## 1. Install the bot

Run this one command as root. It asks for your Discord bot token and the important `.env` values, then sets up everything
(packages, Python environment, LXD, systemd service, firewall).

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/Sarthak34/VPS-Deploy-Bot/main/install.sh)
```

Choose **`1) Install the bot`** and answer the questions:

| Question | What to enter |
|---|---|
| Discord BOT TOKEN | Token from the Developer Portal (hidden while typing, validated with Discord) |
| Owner/admin Discord USER ID(s) | Your Discord user ID, several separated by commas (empty = the app owner) |
| Server (guild) ID | Your Discord server ID, so slash commands show up instantly (`0` = global, up to 1 hour) |
| Bot / brand name | Shown in embeds, default `SARTHAK OFFICIAL` |
| Public IPv4 | Auto-detected, press Enter to accept |
| Web panel | Enable, port (default `8080`), admin password (empty = auto-generated and shown once) |

When it finishes, the bot is already running as a systemd service. Open Discord and use `/admin_deploy`.

> Tip: re-running the installer is safe. It keeps your existing `.env` if you answer `y`.

---

## 2. Update the bot

```bash
sarthak-vps-bot update
```

or run the installer again and choose **`2) Update the bot`**:

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/Sarthak34/VPS-Deploy-Bot/main/install.sh)
```

The updater:

1. backs up `.env` and `vps_db.json` to `/opt/sarthak-vps-bot/backups/`
2. pulls the latest code from GitHub (your local edits are saved with `git stash`)
3. updates Python packages and checks the new `bot.py` for errors
4. restarts the bot, and **rolls back automatically** if the new version does not start

Your `.env` and VPS database are never overwritten.

---

## Handy commands

| Command | What it does |
|---|---|
| `sarthak-vps-bot` | Menu (1 Install, 2 Update) |
| `sarthak-vps-bot update` | Update to the latest version |
| `sarthak-vps-bot restart` | Restart the bot |
| `sarthak-vps-bot logs` | Live logs |
| `sarthak-vps-bot status` | systemd status |
| `nano /opt/sarthak-vps-bot/.env` | Edit settings (then `restart`) |

---

## Main `.env` settings

| Variable | Meaning | Default |
|---|---|---|
| `DISCORD_TOKEN` | Bot token | required |
| `OWNER_IDS` | Admin user IDs (comma separated) | app owner |
| `GUILD_ID` | Server ID for instant slash commands | `0` |
| `BOT_NAME` | Brand name | `SARTHAK OFFICIAL` |
| `PUBLIC_IP` / `SHARED_IPV4` | IP users connect to | auto-detected |
| `PANEL_ENABLED` / `PANEL_PORT` / `PANEL_URL` / `PANEL_ADMIN_PASSWORD` | Web panel | `1` / `8080` |
| `LXC_ENABLE` | Use LXD for VPS (`0` = off) | `1` |
| `PTERO_SAFE` | Never touch containers the bot did not create | `1` |
| `SSH_PORT_MIN` / `SSH_PORT_MAX` | Public SSH ports handed to VPS | `20000`-`29999` |
| `PORT_MIN` / `PORT_MAX` | Public ports for `/port_add` | `30000`-`39999` |
| `MAX_PORTS_USER` | Ports a normal member may open | `5` |
| `RENEW_DAYS` / `RENEW_COST` / `RENEW_MAX_DAYS` | Renewal rules | `30` / `2` / `90` |

See [`.env.example`](.env.example) for the full list.

---

## Troubleshooting

**VPS has no internet / `apt` fails inside the VPS**
The LXD bridge needs `dnsmasq`. The installer adds `dnsmasq-base`; the bot also repairs the default profile
(root disk, `lxdbr0` network, NAT, Docker firewall rules) before every deploy. Manual check on the host:

```bash
lxc list                  # your VPS should show a 10.x.x.x IPv4
lxc profile show default  # needs a root disk and an eth0 nic
lxc network list          # lxdbr0 must exist
```

**Termius / SSH says "permission denied"**
Make sure you use the public IP and the SSH port the bot gave you (not 22), user `root`, and the password from the bot.

**`apt` is locked on the host**
Another apt process is running. Wait for it (`ps aux | grep apt`) and run the installer again.

**Logs**
```bash
sarthak-vps-bot logs
```

---

## Files in this repo

| File | Purpose |
|---|---|
| `bot.py` | The bot |
| `install.sh` | Interactive installer / updater |
| `requirements.txt` | Python packages |
| `.env.example` | Example configuration |
| `.gitignore` | Keeps `.env` and the database out of GitHub |

> **Never commit your `.env` or `vps_db.json`.** They contain your token and member data (already in `.gitignore`).

---

## v9 - what's new

- **Animated emoji everywhere** - every emoji in embeds, messages, buttons and menus is now an *animated custom emoji*
  (not a GIF attachment). `make_emojis.py` draws 95 of them, and the bot uploads them by itself to your bot application
  on first start (about a minute). Until then normal emoji are shown. Nothing to configure.
- **Professional VPS panel** (`/manage`) - opening animation, sectioned layout (Allocated Resources / Expiration / Live
  Usage / Controls), colour-coded segmented usage bars (green / yellow / red), days-left counter, live auto-refresh.
- **Fully automatic installer** - `install.sh` installs everything itself (apt packages, Python venv, Docker, Incus/LXC,
  emoji pack, systemd service, firewall) with an animated terminal UI. You only enter the bot token and your IDs.

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/Sarthak345662/vps-bot/main/install.sh)
```

Needs `discord.py >= 2.5` (Application Emojis). `sarthak-vps-bot update` upgrades everything.
