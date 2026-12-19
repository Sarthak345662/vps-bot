import asyncio
import inspect
import json
import os
import re
import secrets
import shlex
import shutil
import sys
import time
import traceback
import types

import discord
from discord import app_commands


# ---------- .env loader (works on Pterodactyl / even without systemd) ----------
def load_env(name=".env"):
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), name)
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_env()

# =============== CONFIG ===============
TOKEN = os.getenv("DISCORD_TOKEN", "YOUR_BOT_TOKEN")
BOT_NAME = os.getenv("BOT_NAME", "SARTHAK OFFICIAL")
IMAGE = "ubuntu:22.04"
BASE_IMAGE = "sarthak-vps-base:latest"   # built once, then every deploy is instant from it
VPS_HOSTNAME = os.getenv("VPS_HOSTNAME", "sarthak")   # prompt / hostname inside the VPS
PIDS_LIMIT = "512"            # fork-bomb protection (Docker mode)
DOCKER_IN_VPS = os.getenv("DOCKER_IN_VPS", "").strip().lower() in ("1", "true", "yes", "on")   # docker inside the VPS (host needs sysbox)
# WINGS_IN_VPS: also install Pterodactyl Wings inside the Docker VPS (needs DOCKER_IN_VPS + sysbox).
WINGS_IN_VPS = os.getenv("WINGS_IN_VPS", "").strip().lower() in ("1", "true", "yes", "on")
# PTERO_SAFE: never touch containers/services that the bot did not create (protects an existing Pterodactyl node).
PTERO_SAFE = os.getenv("PTERO_SAFE", "1").strip().lower() in ("1", "true", "yes", "on")
SSH_ACCESS = True   # image keeps sshd; SSH IP/password only given via /admin_deploy with ssh_access=True
SSH_PORT_MIN = int(os.getenv("SSH_PORT_MIN", "20000"))
SSH_PORT_MAX = int(os.getenv("SSH_PORT_MAX", "29999"))
# Port forwarding (game servers: Minecraft, etc.). Host ports are picked from this range.
PORT_MIN = int(os.getenv("PORT_MIN", "30000"))
PORT_MAX = int(os.getenv("PORT_MAX", "39999"))
# How many forwarded ports a NORMAL member may have across all their VPS. Admins = unlimited.
MAX_PORTS_USER = int(os.getenv("MAX_PORTS_USER", "5"))
# Shared IPv4: the public IP users connect to (node IP for remote nodes, else bot's own IP).
SHARED_IPV4 = os.getenv("SHARED_IPV4", "").strip()
SYSTEMD = os.getenv("SYSTEMD", "").strip().lower()   # default ON: "1" = systemd, "priv" = privileged systemd, "0"/"off" = old sleep mode
if SYSTEMD in ("", "auto"):
    SYSTEMD = "1"
elif SYSTEMD in ("0", "off", "false", "no", "none"):
    SYSTEMD = ""
if SYSTEMD:
    BASE_IMAGE = "sarthak-vps-base-systemd:latest"
MAX_PER_USER = 1              # max VPS per normal user
RENEW_DAYS = int(os.getenv("RENEW_DAYS", "30"))              # days a claim / each /renew gives
RENEW_COST = int(os.getenv("RENEW_COST", "2"))               # invites needed for one /renew
RENEW_MAX_DAYS = int(os.getenv("RENEW_MAX_DAYS", "90"))      # a VPS can never be renewed beyond this many days ahead
EXPIRE_GRACE_DAYS = int(os.getenv("EXPIRE_GRACE_DAYS", "3")) # expired VPS is stopped, deleted after this many days
EXPIRE_WARN_DAYS = 3                                         # DM the owner this many days before expiry
_BOT_STARTED = time.time()
REQUIRE_VOUCH = True          # /vouch required before /start
DEDUCT_INVITES = True         # deduct invites on purchase
OWNER_IDS = {int(x) for x in os.getenv("OWNER_IDS", "").split(",") if x.strip()}
# GUILD_ID: slash commands load INSTANTLY in that server (global sync can take up to 1 hour).
# set GUILD_ID=123456789012345678 in .env. 0 = old global sync.
GUILD_ID = int(os.getenv("GUILD_ID", "0") or 0)
# PREFIX: text-command prefix(es), comma separated (e!,.,sarthak!). Unset = "e!", empty = off. Every slash command works with it.
def _parse_prefixes(raw):
    out = []
    for p in re.split(r"[,\s]+", raw or ""):
        p = p.strip().strip('"').strip("'")
        if p and p not in out:
            out.append(p)
    return sorted(out, key=len, reverse=True)


_PFX_RAW = os.getenv("PREFIX")
PREFIXES = _parse_prefixes("e!" if _PFX_RAW is None else _PFX_RAW)
# CLEAR_GLOBAL=1 -> after guild sync, remove global commands (avoid duplicates).
CLEAR_GLOBAL = os.getenv("CLEAR_GLOBAL", "").strip().lower() in ("1", "true", "yes", "on")
DB_FILE = "vps_db.json"
# VPS_ENGINE: "lxc" = every new VPS is an LXC/Incus system container (systemd + Docker inside).
#             Falls back to Docker automatically on a node that has no LXC. "docker" = never use LXC.
VPS_ENGINE = os.getenv("VPS_ENGINE", "lxc").strip().lower()
LXC_BIN_ENV = os.getenv("LXC_BIN", "").strip()            # force "lxc" or "incus" (default: auto-detect)
BOT_IMAGE_URL = os.getenv("BOT_IMAGE_URL", "").strip()    # side picture in every embed (default: the bot's avatar)
SNAP_MAX = int(os.getenv("SNAP_MAX", "3"))                # max snapshots per VPS

# Nodes now come from /add_node (no fake NODE1..5). These are just /add_node default specs.
NODE_DEFAULTS = {"ram": "4g", "cpus": "2", "disk": "20g", "invites": 12}

# Invite-based plans. Every node offers these tiers.
# Admins can change them per node with /edit_tier, add new ones with /add_plan, remove with /remove_plan.
PLAN_TIERS = [
    {"invites": 2,  "ram": "2g",  "cpus": "1", "disk": "30g"},
    {"invites": 4,  "ram": "5g",  "cpus": "2", "disk": "40g"},
    {"invites": 6,  "ram": "8g",  "cpus": "2", "disk": "50g"},
    {"invites": 8,  "ram": "16g", "cpus": "3", "disk": "70g"},
    {"invites": 10, "ram": "32g", "cpus": "4", "disk": "90g"},
    {"invites": 12, "ram": "64g", "cpus": "6", "disk": "120g"},
]
BLUE, GREEN, RED, PURPLE, GOLD = 0x3B82F6, 0x2ECC71, 0xE74C3C, 0x9B59B6, 0xF1C40F
LOCK_OK = "🔒 Re-established access credentials (sshx) sent directly to your DMs."
LOCK_FAIL = "⚠️ DMs are closed - enable DMs and run `/regen_sshx`."
# ======================================

intents = discord.Intents.default()
intents.message_content = True   # turn ON "Message Content Intent" in Developer Portal
intents.members = True    # turn ON "Server Members Intent" in Developer Portal
intents.invites = True


BOT_AVATAR = {"url": None}
_OrigEmbed = discord.Embed


class BotEmbed(_OrigEmbed):
    """Every embed the bot sends shows the bot's picture on the side (thumbnail)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        url = BOT_AVATAR["url"] or BOT_IMAGE_URL
        if url:
            try:
                self.set_thumbnail(url=url)
            except Exception:
                pass
        if self.timestamp is None:
            self.timestamp = discord.utils.utcnow()
        if not (self.footer and self.footer.text):
            self.set_footer(text=f"{BOT_NAME} • VPS Manager")

    def add_field(self, *, name, value, inline=True):
        if str(name).strip("\u200b ") and not str(name).startswith("▸"):
            name = f"▸ {name}"[:256]
        return super().add_field(name=name, value=value, inline=inline)

    def set_footer(self, *, text=None, icon_url=None):
        return super().set_footer(text=text, icon_url=icon_url or BOT_AVATAR["url"] or BOT_IMAGE_URL or None)


discord.Embed = BotEmbed


# =====================================================================================
#   ANIMATED EMOJI ENGINE
#   Every unicode emoji the bot sends (embeds, messages, buttons, menus) is swapped for an
#   ANIMATED custom emoji. The emoji are drawn by make_emojis.py and uploaded automatically
#   as Application Emojis of this bot on first start - nothing to do by hand.
#   Until the upload finishes (or if it fails) the normal unicode emoji are shown.
# =====================================================================================
_EMO = {"ready": False, "map": {}, "names": {}, "rx": None}
_EMO_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "emoji_pack")
_EMO_CODE_RX = re.compile(r"(```.*?```|`[^`\n]*`)", re.S)
_EMO_KEYCAP_RX = re.compile(r"([1-9])\uFE0F?\u20E3")
_EMO_ID_RX = re.compile(r"<a?:(\w+):(\d+)>")


def _emo_compile():
    keys = sorted((k.replace("\uFE0F", "") for k in _EMO["map"]), key=len, reverse=True)
    _EMO["rx"] = re.compile("(" + "|".join(re.escape(k) for k in keys) + ")\uFE0F?") if keys else None


def emo(text):
    """unicode emoji -> animated emoji (code blocks / inline code are left alone)."""
    if not _EMO["ready"] or not text or not isinstance(text, str):
        return text
    rx, m, names = _EMO["rx"], _EMO["map"], _EMO["names"]

    def conv(seg):
        seg = _EMO_KEYCAP_RX.sub(lambda x: names.get(f"zx_num{x.group(1)}", x.group(0)), seg)
        return rx.sub(lambda x: m.get(x.group(1), x.group(0)), seg) if rx else seg

    parts = _EMO_CODE_RX.split(text)
    return "".join(p if i % 2 else conv(p) for i, p in enumerate(parts))


def emo_name(icon, fallback=""):
    return _EMO["names"].get(f"zx_{icon}", fallback)


def _emo_fit(text, limit):
    new = emo(text)
    return new if len(new) <= limit else text


def _emo_lead(label):
    """('🗑️ Reinstall') -> (custom-emoji-dict, 'Reinstall') when the label starts with a known emoji."""
    if not label or not _EMO["rx"]:
        return None, label
    m = _EMO["rx"].match(label)
    if m and m.group(1) in _EMO["map"]:
        d = _EMO_ID_RX.match(_EMO["map"][m.group(1)])
        if d:
            return {"name": d.group(1), "id": d.group(2), "animated": True}, label[m.end():].lstrip()
    return None, label


def _emo_button_emoji(em):
    if not isinstance(em, dict) or em.get("id") or not em.get("name"):
        return em
    c = _EMO["map"].get(em["name"]) or _EMO["map"].get(em["name"].replace("\uFE0F", ""))
    d = _EMO_ID_RX.match(c) if c else None
    return {"name": d.group(1), "id": d.group(2), "animated": True} if d else em


def _emo_component(c):
    t = c.get("type")
    if t == 1:
        for x in c.get("components") or []:
            _emo_component(x)
    elif t == 2:                                   # button
        if c.get("emoji"):
            c["emoji"] = _emo_button_emoji(c["emoji"])
        elif c.get("label"):
            em, lab = _emo_lead(c["label"])
            if em and lab:
                c["emoji"], c["label"] = em, lab
    elif t == 3:                                   # select menu options
        for o in c.get("options") or []:
            if o.get("emoji"):
                o["emoji"] = _emo_button_emoji(o["emoji"])
            elif o.get("label"):
                em, lab = _emo_lead(o["label"])
                if em and lab:
                    o["emoji"], o["label"] = em, lab


def _emo_embed(e):
    import copy
    snap = copy.deepcopy(e)
    if e.get("title"):
        e["title"] = _emo_fit(e["title"], 256)
    if e.get("description"):
        e["description"] = _emo_fit(e["description"], 4096)
    for f in e.get("fields") or []:
        f["name"] = _emo_fit(f.get("name", ""), 256)
        f["value"] = _emo_fit(f.get("value", ""), 1024)
    total = len(e.get("title", "")) + len(e.get("description", "")) \
        + sum(len(f.get("name", "")) + len(f.get("value", "")) for f in e.get("fields") or []) \
        + len((e.get("footer") or {}).get("text", "")) + len((e.get("author") or {}).get("name", ""))
    if total > 5900:                               # Discord's 6000-char embed cap - keep the plain version
        e.clear()
        e.update(snap)


def _emo_message(p):
    if p.get("type") == 9:                         # modal
        return
    if isinstance(p.get("data"), dict):            # interaction callback wrapper
        _emo_message(p["data"])
    if isinstance(p.get("content"), str):
        p["content"] = _emo_fit(p["content"], 2000)
    for e in p.get("embeds") or []:
        if isinstance(e, dict):
            _emo_embed(e)
    for row in p.get("components") or []:
        if isinstance(row, dict):
            _emo_component(row)


def _emo_payload(p, path):
    if _EMO["ready"] and isinstance(p, dict) and any(x in path for x in ("/messages", "/callback", "/webhooks")):
        _emo_message(p)


def _emo_install_hooks():
    from discord.http import HTTPClient
    from discord.webhook.async_ import AsyncWebhookAdapter
    o_http, o_hook = HTTPClient.request, AsyncWebhookAdapter.request

    async def http_request(self, route, *, files=None, form=None, **kw):
        try:
            path = getattr(route, "path", "") or ""
            if isinstance(kw.get("json"), dict):
                _emo_payload(kw["json"], path)
            for part in form or []:
                if part.get("name") == "payload_json" and isinstance(part.get("value"), str):
                    d = json.loads(part["value"])
                    _emo_payload(d, path)
                    part["value"] = json.dumps(d)
        except Exception as ex:
            print("emoji hook:", ex)
        return await o_http(self, route, files=files, form=form, **kw)

    async def hook_request(self, route, session, **kw):
        try:
            path = getattr(route, "path", "") or ""
            _emo_payload(kw.get("payload"), path)
            for part in kw.get("multipart") or []:
                if part.get("name") == "payload_json" and isinstance(part.get("value"), str):
                    d = json.loads(part["value"])
                    _emo_payload(d, path)
                    part["value"] = json.dumps(d)
        except Exception as ex:
            print("emoji hook:", ex)
        return await o_hook(self, route, session, **kw)

    HTTPClient.request = http_request
    AsyncWebhookAdapter.request = hook_request


try:
    _emo_install_hooks()
except Exception as _ex:
    print("animated emoji hooks not installed:", _ex)


async def emoji_sync():
    """Create the emoji pack if needed, upload missing emoji to the bot application, switch emoji on."""
    try:
        mf = os.path.join(_EMO_DIR, "manifest.json")
        if not os.path.exists(mf):
            import importlib
            mod = importlib.import_module("make_emojis")
            await asyncio.to_thread(mod.build, _EMO_DIR)
        with open(mf, encoding="utf-8") as f:
            man = json.load(f)
        have = {e.name: e for e in await bot.fetch_application_emojis()}
        new = 0
        for name, fn in man["files"].items():
            if name in have:
                continue
            try:
                with open(os.path.join(_EMO_DIR, fn), "rb") as f:
                    have[name] = await bot.create_application_emoji(name=name, image=f.read())
                new += 1
                await asyncio.sleep(0.4)
            except Exception as ex:
                print(f"emoji upload failed ({name}): {ex}")
                if "30018" in str(ex) or "maximum" in str(ex).lower():
                    break
        _EMO["names"] = {n: str(e) for n, e in have.items() if n.startswith("zx_")}
        _EMO["map"] = {u: _EMO["names"][n] for u, n in man["map"].items() if n in _EMO["names"]}
        _emo_compile()
        _EMO["ready"] = bool(_EMO["map"])
        print(f"✨ animated emoji ready: {len(_EMO['names'])} loaded ({new} new uploaded)")
    except Exception as ex:
        print("animated emoji disabled (unicode emoji are used instead):", ex)


class VpsBot(discord.Client):
    async def setup_hook(self):
        # Commands sync only once (used to run repeatedly on on_ready reconnect)
        if not OWNER_IDS:
            try:
                info = await self.application_info()
                ids = [m.id for m in info.team.members] if info.team else [info.owner.id]
                OWNER_IDS.update(ids)
                print("👑 OWNER_IDS was not in .env - using Discord app owner:", ids)
            except Exception as ex:
                print("owner lookup fail:", ex)
        _pfx_snapshot()
        # ---- Slash command sync ----
        # If GUILD_ID is set, commands appear instantly in that server.
        # Otherwise global sync (Discord can take up to 1 hour).
        if GUILD_ID:
            try:
                g = discord.Object(id=GUILD_ID)
                tree.copy_global_to(guild=g)
                synced = await tree.sync(guild=g)
                print(f"✅ {len(synced)} slash commands synced to guild {GUILD_ID} (instant).")
                if CLEAR_GLOBAL:
                    tree.clear_commands(guild=None)
                    await tree.sync()
                    print("🧹 Global commands cleared (no duplicates).")
            except Exception as ex:
                print(f"⚠️ Guild sync failed ({GUILD_ID}): {ex} - trying global sync...")
                await tree.sync()
        else:
            synced = await tree.sync()
            print(f"✅ {len(synced)} slash commands synced globally "
                  f"(Discord can take up to 1 hour; set GUILD_ID for instant).")


bot = VpsBot(intents=intents, status=discord.Status.dnd,
             activity=discord.Activity(type=discord.ActivityType.watching, name=f"☁️ {BOT_NAME}"))
class _SilentCheck(app_commands.CheckFailure):
    """Check failed AND the user was already told why (no second message)."""


class ZenithTree(app_commands.CommandTree):
    async def interaction_check(self, interaction):
        try:
            db = load()
            if is_admin(interaction):
                return True
            if db.get("maintenance"):
                await interaction.response.send_message(
                    "🛠️ The bot is in **maintenance mode**. Please try again later.", ephemeral=True)
                raise _SilentCheck()
            b = (db.get("blocked") or {}).get(str(interaction.user.id))
            if b is not None:
                await interaction.response.send_message(
                    f"⛔ You are blocked from using this bot.{(' Reason: ' + b) if b else ''}", ephemeral=True)
                raise _SilentCheck()
        except _SilentCheck:
            raise
        except Exception as ex:
            print("interaction_check error:", ex)
        return True


tree = ZenithTree(bot)


# ---------------- DB ----------------
def _new_db():
    return {"nodes": {}, "node_seq": 0, "invites": {}, "invited": {}, "vps": {},
            "admins": [], "stats": {}, "seen": [], "meta": {}}


def _migrate(db):
    for k, d in _new_db().items():
        db.setdefault(k, d)
    if "plans" in db:   # old fake NODE1-5 plans: nodes now come from /add_node
        db["legacy_plans"] = db.pop("plans")
    # Nodes are stored as {id: node}. Normalise a legacy list and drop junk entries.
    nodes = db.get("nodes")
    if isinstance(nodes, list):
        db["nodes"] = {str(n.get("id", i)): n for i, n in enumerate(nodes, 1) if isinstance(n, dict)}
    elif not isinstance(nodes, dict):
        db["nodes"] = {}
    else:
        db["nodes"] = {str(k): v for k, v in nodes.items() if isinstance(v, dict)}
    # One-time: add the newer default plan tiers to nodes that already have tiers saved.
    meta = db.setdefault("meta", {})
    if int(meta.get("tiers_v", 1)) < 2:
        nodes = db.get("nodes") or {}
        if isinstance(nodes, dict):
            nodes = list(nodes.values())
        for n in nodes:
            if not isinstance(n, dict):
                continue
            tiers = _clean_tiers(n.get("tiers"))
            if not tiers:
                continue
            have = {t["invites"] for t in tiers}
            for t in PLAN_TIERS:
                if int(t["invites"]) not in have:
                    tiers.append(dict(t))
            n["tiers"] = _sort_tiers(tiers)
        meta["tiers_v"] = 2
    # One-time: nodes saved WITHOUT any tiers (old /add_node) get the default plan list,
    # otherwise /buy and /claim show only the single fallback plan (12 invites -> 4GB).
    if int(meta.get("tiers_v", 1)) < 3:
        for n in (db.get("nodes") or {}).values():
            if isinstance(n, dict) and not _clean_tiers(n.get("tiers")):
                n["tiers"] = _sort_tiers([dict(t) for t in PLAN_TIERS])
        meta["tiers_v"] = 3
        try:
            save(db)
        except Exception as ex:
            print(f"tier migration save failed: {ex}")
    return db


def load():
    if not os.path.exists(DB_FILE):
        db = _new_db()
        save(db)
        return db
    try:
        with open(DB_FILE, encoding="utf-8") as f:
            db = json.load(f)
    except json.JSONDecodeError:
        shutil.copy(DB_FILE, DB_FILE + ".corrupt")
        print(f"⚠️ {DB_FILE} was corrupt, backup saved to {DB_FILE}.corrupt.")
        db = _new_db()
    try:
        return _migrate(db)
    except Exception as ex:
        # Never let a migration bug take down every command.
        print(f"⚠️ DB migration failed ({ex}) - using DB as-is.")
        for k, d in _new_db().items():
            db.setdefault(k, d)
        return db


def save(db):
    tmp = DB_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(db, f, indent=2)
    try:
        os.chmod(tmp, 0o600)   # node SSH passwords are in this file
    except OSError:
        pass
    os.replace(tmp, DB_FILE)   # atomic: won't corrupt DB if crash mid-way


def is_owner(interaction):
    return interaction.user.id in OWNER_IDS


def is_admin(interaction):
    """Owner, admins added via /add_admin, or server Administrator."""
    if is_owner(interaction) or str(interaction.user.id) in load()["admins"]:
        return True
    return bool(interaction.guild and interaction.user.guild_permissions.administrator)


def admin_only():
    async def pred(interaction: discord.Interaction):
        return is_admin(interaction)
    return app_commands.check(pred)


def is_trial_staff(interaction):
    """Active (not expired) trial staff member."""
    t = (load().get("trial_staff") or {}).get(str(interaction.user.id))
    return bool(t) and time.time() < int(t.get("until", 0))


def staff_only():
    """Admins + active trial staff (safe, limited commands only)."""
    async def pred(interaction: discord.Interaction):
        return is_admin(interaction) or is_trial_staff(interaction)
    return app_commands.check(pred)


def owner_only():
    async def pred(interaction: discord.Interaction):
        return is_owner(interaction)
    return app_commands.check(pred)


# ---------------- node helpers ----------------
def node_label(n):
    return n.get("name") or f"NODE{n['id']}"


def sorted_nodes(db):
    """First added node first, second second - ordered by id."""
    def _key(n):
        try:
            return int(n.get("id", 0))
        except (TypeError, ValueError):
            return 0
    return sorted(db["nodes"].values(), key=_key)


def _clean_tiers(tiers):
    """Keep only well-formed tier dicts and fill in any missing keys."""
    out = []
    for t in tiers or []:
        if not isinstance(t, dict):
            continue
        try:
            out.append({"invites": int(t.get("invites", 0)),
                        "ram": str(t.get("ram", NODE_DEFAULTS["ram"])),
                        "cpus": str(t.get("cpus", NODE_DEFAULTS["cpus"])),
                        "disk": str(t.get("disk", NODE_DEFAULTS["disk"]))})
        except (TypeError, ValueError):
            continue
    return out


def _nice_size(v):
    """'2g' -> '2GB', '512m' -> '512MB', '1t' -> '1TB'."""
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([mgt])", str(v or "").strip().lower())
    return f"{m.group(1)}{m.group(2).upper()}B" if m else str(v)


def _tier_line(t, mark="🔒"):
    return f"{mark} {t['invites']} invites → {_nice_size(t['ram'])} RAM · {t['cpus']} CPU · {_nice_size(t['disk'])} disk"


def tiers_text(tiers):
    """One-line-per-tier summary like '🔒 2 invites → 2GB RAM · 1 CPU · 30GB disk'."""
    lines = [_tier_line(t) for t in _clean_tiers(tiers)]
    return "\n".join(lines) or "⚠️ No plans configured. Use `/add_plan`."


def tiers_status(tiers, have):
    """Same list, but ✅ for plans the user can already claim and 🔒 for locked ones."""
    lines = [_tier_line(t, "✅" if have >= t["invites"] else "🔒") for t in _clean_tiers(tiers)]
    return "\n".join(lines) or "⚠️ No plans configured. Use `/add_plan`."


def tiers_numbered(tiers):
    """Same as tiers_text but with tier numbers, so /edit_tier and /remove_plan are easy."""
    lines = []
    for i, t in enumerate(_clean_tiers(tiers), 1):
        lines.append(f"`{i}.` {_tier_line(t)}")
    return "\n".join(lines) or "⚠️ No plans configured. Use `/add_plan`."


def _size_num(value):
    """'2g' -> 2048, '512m' -> 512, '1t' -> 1048576 (for numeric sorting)."""
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([mgt])", str(value or "").strip().lower())
    if not m:
        return 0
    return int(float(m.group(1)) * {"m": 1, "g": 1024, "t": 1024 ** 2}[m.group(2)])


def _sort_tiers(tiers):
    """Keep tiers ordered by invites (then RAM) so /plans always looks clean."""
    return sorted(tiers, key=lambda x: (int(x.get("invites", 0) or 0), _size_num(x.get("ram"))))


async def _ptero_status(nid=None):
    """Detect whether this node/host is a Pterodactyl node (Wings).
    Returns dict: {present, wings_service, wings_dir, containers, note}."""
    st = {"present": False, "wings_service": False, "wings_dir": False, "containers": 0, "note": ""}
    if not _docker_on(nid):
        return st
    rc, out = await dsh(nid, "bash", "-c",
                        "test -d /etc/pterodactyl && echo DIR; "
                        "systemctl is-active wings 2>/dev/null || true; "
                        "docker ps -a --filter label=Service=Pterodactyl -q 2>/dev/null | wc -l")
    if rc != 0:
        return st
    lines = [x.strip() for x in out.splitlines() if x.strip()]
    st["wings_dir"] = "DIR" in lines
    st["wings_service"] = any(x == "active" for x in lines)
    nums = [int(x) for x in lines if x.isdigit()]
    st["containers"] = nums[-1] if nums else 0
    st["present"] = st["wings_dir"] or st["wings_service"] or st["containers"] > 0
    if st["present"]:
        st["note"] = ("Pterodactyl node detected - the bot only manages its own containers "
                      "(label sarthak.vps=1) and will not touch Wings or its servers.")
    return st


def node_tiers(n):
    """Return the list of invite tiers for a node (falls back to a single tier from its plan)."""
    t = _clean_tiers(n.get("tiers"))
    if t:
        return t
    s = n.get("plan") or {}
    if not isinstance(s, dict):
        s = {}
    return [{"invites": int(s.get("invites", NODE_DEFAULTS["invites"])),
             "ram": str(s.get("ram", NODE_DEFAULTS["ram"])),
             "cpus": str(s.get("cpus", NODE_DEFAULTS["cpus"])),
             "disk": str(s.get("disk", NODE_DEFAULTS["disk"]))}]


def node_plan(n):
    s = n.get("plan", {})
    tiers = node_tiers(n)
    top = max(tiers, key=lambda x: x["invites"]) if tiers else {}
    return {"name": node_label(n), "node": node_label(n), "node_id": n["id"],
            "ram": s.get("ram", NODE_DEFAULTS["ram"]), "cpus": s.get("cpus", NODE_DEFAULTS["cpus"]),
            "disk": s.get("disk", NODE_DEFAULTS["disk"]), "invites": s.get("invites", NODE_DEFAULTS["invites"]),
            "tiers": tiers, "max_invites": top.get("invites", 0)}


def plans_of(db):
    """Plans = every node x invite tier (in order). Keys are '<node_id>:<tier_index>'."""
    out = {}
    for n in sorted_nodes(db):
        for i, t in enumerate(node_tiers(n)):
            key = f"{n['id']}:{i}"
            out[key] = {"name": f"{node_label(n)} \u2022 {t['invites']} invites",
                        "node": node_label(n), "node_id": n["id"], "tier": i,
                        "ram": t["ram"], "cpus": t["cpus"], "disk": t["disk"],
                        "invites": t["invites"]}
    return out


def find_node(db, key):
    key = str(key).strip().lower()
    for n in db["nodes"].values():
        if key == str(n.get("id")) or key == node_label(n).lower():
            return n
    return None


# ---------------- shell helper ----------------
async def sh(*cmd, timeout=300):
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    except FileNotFoundError:
        return 127, f"{cmd[0]}: command not found"
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return 1, "timeout"
    return proc.returncode, out.decode(errors="ignore").strip()


# ===== BACKEND START =====
# If Docker is available use Docker mode, else LOCAL mode (for panels like Pterodactyl).
# To force set in .env:  VPS_BACKEND=local  or  VPS_BACKEND=docker
import io
import platform
import signal
import subprocess
import tarfile
import urllib.request

_be = os.getenv("VPS_BACKEND", "").lower()
USE_DOCKER = _be == "docker" or (_be != "local" and shutil.which("docker") is not None)

def _detect_lxc_local():
    if VPS_ENGINE == "docker":
        return None
    for b in ([LXC_BIN_ENV] if LXC_BIN_ENV else ["incus", "lxc"]):
        if not shutil.which(b):
            continue
        try:
            r = subprocess.run([b, "info"], capture_output=True, timeout=25, stdin=subprocess.DEVNULL)
            if r.returncode == 0:
                return b
        except Exception:
            pass
    return None


LXC_LOCAL_BIN = _detect_lxc_local()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
VPS_DIR = os.path.join(BASE_DIR, "vps_data")
BIN_DIR = os.path.join(BASE_DIR, "bin")
PROCS = {}
VM_NOTES = {}   # cid -> warning text (limits could not be enforced)
VM_SSH = {}         # cid -> {"ssh_port":..., "ssh_pass":...}
_UPTIME_TASKS = {}  # cid -> asyncio task that keeps /proc/uptime in sync with the running time
_SSH_RESERVED = set()
_PUB_IP = None


# ---------- NODES: remote VPS over SSH ----------
def _node(nid):
    if not nid:
        return None
    return load().get("nodes", {}).get(str(nid))


def _remote(nid):
    n = _node(nid)
    return bool(n and n.get("type") == "ssh")


def _docker_on(nid):
    """Remote nodes always Docker; local/old VPS use USE_DOCKER."""
    return _remote(nid) or USE_DOCKER


def _nid_of(cid):
    return load()["vps"].get(cid, {}).get("node_id")


_CONNS = {}
_CONN_LOCKS = {}
_BG = set()


def _bg(coro):
    t = asyncio.ensure_future(coro)
    _BG.add(t)
    t.add_done_callback(_BG.discard)
    return t


async def _ssh_connect(n):
    try:
        import asyncssh
    except ImportError:
        raise RuntimeError("asyncssh not installed - run `pip install asyncssh` and restart the bot.")
    kw = {"port": int(n.get("port", 22)), "username": n.get("user", "root"),
          "known_hosts": None, "keepalive_interval": 30, "agent_path": None}
    kw["client_keys"] = [asyncssh.import_private_key(n["key"])] if n.get("key") else None
    if n.get("password"):
        kw["password"] = n["password"]
    try:
        return await asyncio.wait_for(asyncssh.connect(n["host"], **kw), 25)
    except asyncio.TimeoutError:
        raise ConnectionError("SSH connect timeout - check host/port or firewall")
    except asyncssh.PermissionDenied:
        raise PermissionError("SSH login failed - wrong username/password or key")


NODE_KEY_FILE = os.path.join(BASE_DIR, "node_key")


def _bot_keypair():
    """Load (or create) the bot's own ed25519 keypair used to auto-connect nodes.
    Returns (private_key_text, public_key_text)."""
    priv_path = NODE_KEY_FILE
    pub_path = NODE_KEY_FILE + ".pub"
    if os.path.exists(priv_path) and os.path.exists(pub_path):
        with open(priv_path) as f:
            priv = f.read()
        with open(pub_path) as f:
            pub = f.read().strip()
        return priv, pub
    priv = pub = None
    try:
        import asyncssh
        key = asyncssh.generate_private_key("ssh-ed25519")
        priv = key.export_private_key().decode()
        pub = key.export_public_key().decode().strip()
    except Exception:
        subprocess.run(["ssh-keygen", "-t", "ed25519", "-N", "", "-f", priv_path],
                       check=True, capture_output=True)
        with open(priv_path) as f:
            priv = f.read()
        with open(pub_path) as f:
            pub = f.read().strip()
    if priv is None:
        raise RuntimeError("Could not create the bot SSH key (install asyncssh or ssh-keygen).")
    with open(priv_path, "w") as f:
        f.write(priv)
    with open(pub_path, "w") as f:
        f.write(pub + "\n")
    try:
        os.chmod(priv_path, 0o600)
    except OSError:
        pass
    return priv, pub


def _register_node(db, node, specs, label, conn, info, dockerv, interaction):
    """Save a verified node into the DB and prewarm it. Returns the saved node."""
    seq = int(db.get("node_seq", 0)) + 1
    db["node_seq"] = seq
    nid = str(seq)
    if not label and any(node_label(n).lower() == f"node{seq}" for n in db["nodes"].values()):
        label = f"NODE{seq}B"
    node = dict(node)
    node.pop("pending", None)
    node.update({"id": nid, "added_by": str(interaction.user.id), "added": int(time.time()),
                 "plan": specs, "info": {**info, "docker": dockerv}})
    if label:
        node["name"] = label
    if not _clean_tiers(node.get("tiers")):
        node["tiers"] = _sort_tiers([dict(t) for t in PLAN_TIERS])
    db["nodes"][nid] = node
    save(db)
    if conn is not None:
        _CONNS[nid] = conn
    if node.get("type") == "ssh" or USE_DOCKER or LXC_LOCAL_BIN:
        _bg(_prewarm(nid))
    return node


async def _get_conn(n, fresh=False):
    nid = n["id"]
    lock = _CONN_LOCKS.setdefault(nid, asyncio.Lock())
    async with lock:
        c = _CONNS.get(nid)
        if c is not None and not fresh:
            closed = getattr(c, "is_closed", None)
            if not (closed and closed()):
                return c
        if c is not None:
            try:
                c.close()
            except Exception:
                pass
        c = await _ssh_connect(n)
        _CONNS[nid] = c
        return c


def _close_conn(nid):
    c = _CONNS.pop(str(nid), None)
    if c is not None:
        try:
            c.close()
        except Exception:
            pass


def _wrap(n, cmd):
    s = shlex.join(str(x) for x in cmd)
    if n and n.get("sudo"):
        s = "sudo -n " + s
    return s


async def _run_on(conn, n, cmd, timeout, input):
    r = await asyncio.wait_for(conn.run(_wrap(n, cmd), input=input, check=False), timeout)
    out = f"{r.stdout or ''}{r.stderr or ''}"
    rc = r.exit_status if r.exit_status is not None else 1
    return rc, out.strip()


async def node_exec(n, cmd, timeout=300, input=None):
    """Run command on node dict: local node => subprocess, ssh node => SSH."""
    if not n or n.get("type") != "ssh":
        return await sh(*cmd, timeout=timeout)
    err = None
    for attempt in (0, 1):   # reconnect once if connection dropped
        try:
            conn = await _get_conn(n, fresh=bool(attempt))
            return await _run_on(conn, n, cmd, timeout, input)
        except asyncio.TimeoutError:
            return 1, "timeout"
        except Exception as e:
            err = e
    return 1, f"SSH error ({n['host']}): {err}"


async def dsh(nid, *cmd, timeout=300, input=None):
    """Run docker/shell command on the correct node (nid None => local)."""
    return await node_exec(_node(nid), cmd, timeout=timeout, input=input)


def _fake_dir(cid, nid=None):
    if _remote(nid):
        return f"/opt/sarthak/fakeproc/{cid}"
    return os.path.join(BASE_DIR, "fakeproc", cid)


# ---------- uptime: counts only while the VPS is running ----------
def _uptime_path(cid, nid=None):
    if _remote(nid):
        return f"{_fake_dir(cid, nid)}/uptime"
    if not _docker_on(nid):
        return os.path.join(_vdir(cid), ".uptime")
    return os.path.join(BASE_DIR, "fakeproc", cid, "uptime")


async def _write_uptime(cid, nid=None, seconds=0):
    """Write a fake /proc/uptime: '<uptime_seconds> <idle_seconds>'."""
    if _is_lxc(cid):
        return
    seconds = max(0, int(seconds))
    await put_file(nid, _uptime_path(cid, nid), f"{seconds}.00 {seconds * 0.9:.2f}\n")


async def _uptime_loop(cid, nid=None):
    """Keep the fake /proc/uptime growing while the VPS is running."""
    try:
        while True:
            v = load()["vps"].get(cid)
            if not v or not v.get("started_at"):
                return
            await _write_uptime(cid, nid, int(time.time()) - int(v["started_at"]))
            await asyncio.sleep(10)
    except asyncio.CancelledError:
        return
    except Exception as ex:
        print(f"uptime loop stopped for {cid}: {ex}")


def _start_uptime(cid, nid=None):
    _stop_uptime(cid)
    if _is_lxc(cid):
        return
    _UPTIME_TASKS[cid] = _bg(_uptime_loop(cid, nid))


def _stop_uptime(cid):
    t = _UPTIME_TASKS.pop(cid, None)
    if t is not None:
        t.cancel()


async def vm_uptime(cid):
    """Seconds this VPS has been running (0 if stopped)."""
    v = load()["vps"].get(cid) or {}
    if not v.get("started_at"):
        return 0
    return max(0, int(time.time()) - int(v["started_at"]))


def fmt_uptime(seconds):
    """Human readable uptime, e.g. '2d 3h 14m 5s'."""
    seconds = max(0, int(seconds))
    d, rem = divmod(seconds, 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    parts = []
    if d:
        parts.append(f"{d}d")
    if h or d:
        parts.append(f"{h}h")
    if m or h or d:
        parts.append(f"{m}m")
    parts.append(f"{s}s")
    return " ".join(parts)


async def put_file(nid, path, text):
    if _remote(nid):
        await dsh(nid, "mkdir", "-p", os.path.dirname(path))
        rc, out = await dsh(nid, "sh", "-c", f"cat > {shlex.quote(path)}", input=text)
        if rc != 0:
            raise RuntimeError(out)
    else:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)


async def _chmod(nid, path, mode=0o755):
    """Make the fake df script executable (on both local + remote)."""
    if _remote(nid):
        await dsh(nid, "chmod", oct(mode)[2:], path)
    else:
        try:
            os.chmod(path, mode)
        except OSError:
            pass


# Fake `df` script: inside the VPS `df -h` shows the plan disk (e.g. 10G),
# whether or not the host has storage quota. Real df runs for other filesystems.
_DF_TEMPLATE = r'''#!/bin/sh
# fake df - shows root filesystem size per the plan
SIZE_KB=__SIZE_KB__
USED_KB=__USED_KB__
AVAIL_KB=__AVAIL_KB__
PCT=__PCT__
REAL_DF=/usr/bin/df
[ -x "$REAL_DF" ] || REAL_DF=/bin/df
INODES=0; HUMAN=0; TYPE=0; PATHS=""
for a in "$@"; do
  case "$a" in
    --*) case "$a" in --inodes) INODES=1;; --human-readable|--si) HUMAN=1;; --print-type) TYPE=1;; esac ;;
    -*)
      f=${a#-}
      case "$f" in *i*) INODES=1;; esac
      case "$f" in *h*|*H*) HUMAN=1;; esac
      case "$f" in *T*) TYPE=1;; esac
      ;;
    *) PATHS="$PATHS $a";;
  esac
done
if [ "$INODES" = 1 ]; then exec "$REAL_DF" "$@"; fi
FAKE=1
for p in $PATHS; do
  case "$p" in
    /|/root|/root/*|/home|/home/*|/var|/var/*|/opt|/opt/*|/usr|/usr/*|/etc|/etc/*|/tmp|/tmp/*|/srv|/srv/*|/bin|/bin/*|/lib|/lib/*) ;;
    *) FAKE=0;;
  esac
done
if [ "$FAKE" = 0 ]; then exec "$REAL_DF" "$@"; fi
human() {
  awk -v k="$1" 'BEGIN{ if(k>=1048576) printf "%.1fG", k/1048576; else if(k>=1024) printf "%.1fM", k/1024; else printf "%dK", k }'
}
if [ "$HUMAN" = 1 ]; then
  S=$(human $SIZE_KB); U=$(human $USED_KB); A=$(human $AVAIL_KB)
  if [ "$TYPE" = 1 ]; then
    printf "Filesystem     Type  Size  Used Avail Use%% Mounted on\n"
    printf "/dev/vda1      ext4  %5s %5s %5s %3s%% /\n" "$S" "$U" "$A" "$PCT"
  else
    printf "Filesystem      Size  Used Avail Use%% Mounted on\n"
    printf "/dev/vda1        %5s %5s %5s %3s%% /\n" "$S" "$U" "$A" "$PCT"
  fi
else
  if [ "$TYPE" = 1 ]; then
    printf "Filesystem      Type   1K-blocks    Used Available Use%% Mounted on\n"
    printf "/dev/vda1       ext4   %d %d %d %d%% /\n" "$SIZE_KB" "$USED_KB" "$AVAIL_KB" "$PCT"
  else
    printf "Filesystem     1K-blocks    Used Available Use%% Mounted on\n"
    printf "/dev/vda1        %d %d %d %d%% /\n" "$SIZE_KB" "$USED_KB" "$AVAIL_KB" "$PCT"
  fi
fi
'''


def _fake_df_script(disk):
    """Build a fake df script from plan disk (e.g. '10g'). Bad format -> None."""
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([mgt])", str(disk or "").strip().lower())
    if not m:
        return None
    mult = {"m": 1024, "g": 1024 ** 2, "t": 1024 ** 3}
    size_kb = int(float(m.group(1)) * mult[m.group(2)])
    if size_kb <= 0:
        return None
    used_kb = min(max(size_kb // 6, 256 * 1024), 4 * 1024 * 1024)   # show ~17% used
    avail_kb = max(0, size_kb - used_kb)
    pct = int(used_kb * 100 / size_kb) if size_kb else 0
    return (_DF_TEMPLATE.replace("__SIZE_KB__", str(size_kb))
            .replace("__USED_KB__", str(used_kb))
            .replace("__AVAIL_KB__", str(avail_kb))
            .replace("__PCT__", str(pct)))


def _drop_ssh(cid, nid=None):
    s = VM_SSH.pop(cid, None)
    if s:
        _SSH_RESERVED.discard((str(nid or ""), int(s["ssh_port"])))


async def _ssh_args(cid, plan=None, nid=None):
    """Pick a free host port (on that node), make a random password, return docker -p flags."""
    plan = plan or {}
    ex = plan.get("ssh_existing")
    if ex:
        VM_SSH[cid] = dict(ex)
        return ["-p", f"{ex['ssh_port']}:22"]
    if not plan.get("ssh"):
        return []
    import socket
    nkey = str(nid or "")
    try:
        used = {int(x.get("ssh_port", 0) or 0) for x in load()["vps"].values()
                if str(x.get("node_id") or "") == nkey}
    except Exception:
        used = set()
    remote = _remote(nid)
    if remote:   # ports already in use on the remote node
        rc, out = await dsh(nid, "ss", "-ltnH")
        for line in out.splitlines():
            parts = line.split()
            m = re.search(r":(\d+)$", parts[3]) if len(parts) >= 4 else None
            if m:
                used.add(int(m.group(1)))
    for port in range(SSH_PORT_MIN, SSH_PORT_MAX + 1):
        if port in used or (nkey, port) in _SSH_RESERVED:
            continue
        if not remote:
            try:
                with socket.socket() as sk:
                    sk.bind(("0.0.0.0", port))
            except OSError:
                continue
        _SSH_RESERVED.add((nkey, port))
        VM_SSH[cid] = {"ssh_port": port, "ssh_pass": secrets.token_urlsafe(12)}
        return ["-p", f"{port}:22"]
    return []


async def _host_for(v):
    """Which IP to show the user for SSH: remote node host, else bot public IP."""
    n = _node(v.get("node_id"))
    if n and n.get("type") == "ssh":
        return n["host"]
    return await _public_ip()


async def _public_ip():
    global _PUB_IP
    if SHARED_IPV4:
        return SHARED_IPV4
    ip = os.getenv("PUBLIC_IP", "").strip()
    if ip:
        return ip
    if _PUB_IP:
        return _PUB_IP
    try:
        import aiohttp
        async with aiohttp.ClientSession() as sess:
            async with sess.get("https://api.ipify.org", timeout=aiohttp.ClientTimeout(total=8)) as r:
                _PUB_IP = (await r.text()).strip()
        return _PUB_IP
    except Exception:
        return "SERVER_IP"


async def dm_ssh(user, cid):
    v = load()["vps"].get(cid, {})
    if not v.get("ssh_port"):
        return False
    ip = await _host_for(v)
    e = discord.Embed(title="🖥️ SSH Access (Termius / PuTTY)", color=BLUE)
    e.add_field(name="🌍 Host / IP", value=f"`{ip}`", inline=True)
    e.add_field(name="🔌 Port", value=f"`{v['ssh_port']}`", inline=True)
    e.add_field(name="👤 Username", value="`root`", inline=True)
    e.add_field(name="🔑 Password", value=f"||{v['ssh_pass']}||", inline=False)
    e.add_field(name="⌨️ Command", value=f"```ssh root@{ip} -p {v['ssh_port']}```", inline=False)
    ps = ports_of(v)
    if ps:
        e.add_field(name=f"🔌 Game ports ({len(ps)})", value=ports_text(v), inline=False)
    e.add_field(name="\u200b", value="Do not share the password with anyone.", inline=False)
    e.set_footer(text=f"{BOT_NAME} • VPS Manager")
    try:
        await user.send(embed=e)
        return True
    except discord.Forbidden:
        return False


# =====================================================
#        PORT FORWARDING (Minecraft / game servers)
# =====================================================
# Rules live in dedicated iptables chains so we never touch Docker's own
# published ports and never disturb a Pterodactyl/Wings node.
PF_CHAIN = "SARTHAK-PF"
PF_FWD_CHAIN = "SARTHAK-PF-FWD"
GAME_PRESETS = {
    "minecraft_java": (25565, "tcp"),
    "minecraft_bedrock": (19132, "udp"),
    "terraria": (7777, "tcp"),
    "valheim": (2456, "udp"),
    "rust": (28015, "udp"),
    "fivem": (30120, "tcp"),
    "csgo": (27015, "udp"),
    "ark": (7777, "udp"),
    "web": (80, "tcp"),
    "custom": (0, "tcp"),
}


def ports_of(v):
    """Well-formed list of forwarded ports for one VPS record."""
    out = []
    for p in (v or {}).get("ports") or []:
        if not isinstance(p, dict):
            continue
        try:
            out.append({"host": int(p["host"]), "container": int(p["container"]),
                        "proto": str(p.get("proto") or "tcp").lower(),
                        "label": str(p.get("label") or "")})
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _protos(proto):
    proto = str(proto or "tcp").lower()
    if proto in ("both", "all", "tcp+udp"):
        return ["tcp", "udp"]
    return [proto] if proto in ("tcp", "udp") else ["tcp"]


async def _container_ip(nid, cid):
    """Private IP of a running container (needed for DNAT)."""
    if _is_lxc(cid):
        return await _lxc_ip(nid, cid)
    rc, out = await dsh(nid, "docker", "inspect", "-f",
                        "{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}",
                        cid, timeout=30)
    if rc != 0:
        return None
    ips = [x for x in out.split() if x and x != "<no value>"]
    return ips[0] if ips else None


async def _pf_run(nid, body):
    """Run an iptables script, auto-escalating to sudo when not root."""
    script = ("IPT='iptables -w'; $IPT -t nat -L -n >/dev/null 2>&1 || IPT='sudo -n iptables -w'; "
              + body)
    return await dsh(nid, "bash", "-c", script, timeout=90)


async def _pf_rebuild(nid):
    """Recreate ALL port-forward rules for one node from the DB.

    Rebuilding (instead of patching single rules) makes this idempotent and
    fixes container IP changes after a restart.
    """
    if not (_docker_on(nid) or _node_lxc(nid)):
        return False, "Port forwarding needs Docker or LXC mode (local sshx VPS has no container)."
    db = load()
    nkey = str(nid or "")
    entries = []
    for cid, v in db["vps"].items():
        if str(v.get("node_id") or "") != nkey:
            continue
        for p in ports_of(v):
            entries.append((cid, p))

    lines = [
        f"$IPT -t nat -N {PF_CHAIN} 2>/dev/null || true",
        f"$IPT -t nat -F {PF_CHAIN}",
        f"$IPT -t nat -C PREROUTING -j {PF_CHAIN} 2>/dev/null || "
        f"$IPT -t nat -I PREROUTING 1 -j {PF_CHAIN}",
        f"$IPT -N {PF_FWD_CHAIN} 2>/dev/null || true",
        f"$IPT -F {PF_FWD_CHAIN}",
        f"$IPT -C FORWARD -j {PF_FWD_CHAIN} 2>/dev/null || $IPT -I FORWARD 1 -j {PF_FWD_CHAIN}",
    ]
    skipped = []
    for cid, p in entries:
        ip = await _container_ip(nid, cid)
        if not ip:
            skipped.append(cid)
            continue
        for proto in _protos(p["proto"]):
            lines.append(
                f"$IPT -t nat -A {PF_CHAIN} -p {proto} --dport {p['host']} "
                f"-m comment --comment sarthak-{cid} "
                f"-j DNAT --to-destination {ip}:{p['container']}")
            lines.append(
                f"$IPT -A {PF_FWD_CHAIN} -p {proto} -d {ip} --dport {p['container']} -j ACCEPT")
    rc, out = await _pf_run(nid, "; ".join(lines))
    if rc != 0:
        return False, out[:800] or "iptables failed"
    if skipped:
        return True, "⚠️ Rules applied, but these VPS are not running: " + ", ".join(sorted(set(skipped)))
    return True, None


async def _pf_used_ports(nid):
    """Host ports already taken on this node (from DB + real listeners)."""
    nkey = str(nid or "")
    used = set()
    for v in load()["vps"].values():
        if str(v.get("node_id") or "") != nkey:
            continue
        for p in ports_of(v):
            used.add(p["host"])
        if v.get("ssh_port"):
            try:
                used.add(int(v["ssh_port"]))
            except (TypeError, ValueError):
                pass
    rc, out = await dsh(nid, "bash", "-c",
                        "ss -ltnH 2>/dev/null; ss -lunH 2>/dev/null", timeout=30)
    if rc == 0:
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 4:
                m = re.search(r":(\d+)$", parts[3])
                if m:
                    used.add(int(m.group(1)))
    return used


async def _alloc_host_port(nid):
    used = await _pf_used_ports(nid)
    for port in range(PORT_MIN, PORT_MAX + 1):
        if port in used:
            continue
        if not _remote(nid):
            import socket
            try:
                with socket.socket() as sk:
                    sk.bind(("0.0.0.0", port))
            except OSError:
                continue
        return port
    return None


def _user_port_count(db, uid):
    """Total forwarded ports owned by one user across all their VPS."""
    total = 0
    for v in db["vps"].values():
        if v.get("owner") == str(uid):
            total += len(ports_of(v))
    return total


def _port_share_ip(v):
    """IP string users should connect to for a VPS (shared IPv4)."""
    n = _node(v.get("node_id"))
    if n and n.get("type") == "ssh" and n.get("host"):
        return n["host"]
    return SHARED_IPV4 or os.getenv("PUBLIC_IP", "").strip() or "SERVER_IP"


def ports_text(v):
    ps = ports_of(v)
    if not ps:
        return "No forwarded ports yet. Use `/port_add`."
    ip = _port_share_ip(v)
    lines = []
    for p in ps:
        label = f" — {p['label']}" if p["label"] else ""
        lines.append(f"`{ip}:{p['host']}` → `{p['container']}/{p['proto']}`{label}")
    return "\n".join(lines)


# ---------- LOCAL backend (without Docker) ----------
def sshx_path():
    return shutil.which("sshx") or os.path.join(BIN_DIR, "sshx")


def _ensure_sshx():
    """Download sshx binary if missing. Returns error string or None."""
    if os.path.exists(sshx_path()):
        return None
    arch = {"x86_64": "x86_64", "amd64": "x86_64",
            "aarch64": "aarch64", "arm64": "aarch64"}.get(platform.machine().lower())
    if not arch:
        return f"CPU ({platform.machine()}) not supported. Put the sshx binary in bin/sshx manually."
    url = f"https://s3.amazonaws.com/sshx/sshx-{arch}-unknown-linux-musl.tar.gz"
    try:
        os.makedirs(BIN_DIR, exist_ok=True)
        data = urllib.request.urlopen(url, timeout=60).read()
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as t:
            for m in t.getmembers():
                if m.isfile() and os.path.basename(m.name) == "sshx":
                    with open(os.path.join(BIN_DIR, "sshx"), "wb") as f:
                        f.write(t.extractfile(m).read())
        os.chmod(os.path.join(BIN_DIR, "sshx"), 0o755)
    except Exception as e:
        return (f"sshx download failed: {e}. Manually download the 'sshx' binary and "
                f"put it in {BIN_DIR}/sshx (chmod +x).")
    return None


def _vdir(cid):
    return os.path.join(VPS_DIR, cid)


def _pidfile(cid):
    return os.path.join(_vdir(cid), ".sshx.pid")


def _logfile(cid):
    return os.path.join(_vdir(cid), ".sshx.log")


def _read_pid(cid):
    try:
        with open(_pidfile(cid)) as f:
            return int(f.read().strip())
    except Exception:
        return None


def _alive(pid):
    try:
        with open(f"/proc/{pid}/stat") as f:
            state = f.read().rsplit(")", 1)[1].split()[0]
        return state != "Z"
    except Exception:
        return False


def _kill(cid):
    pid = _read_pid(cid)
    if pid and _alive(pid):
        try:
            os.killpg(pid, signal.SIGTERM)
        except Exception:
            pass
        for _ in range(10):
            if not _alive(pid):
                break
            time.sleep(0.2)
        else:
            try:
                os.killpg(pid, signal.SIGKILL)
            except Exception:
                pass
    proc = PROCS.pop(cid, None)
    if proc:
        try:
            proc.wait(timeout=2)
        except Exception:
            pass
    try:
        os.remove(_pidfile(cid))
    except Exception:
        pass


def _local_start(cid):
    d = _vdir(cid)
    if not os.path.isdir(d):
        return "VPS folder not found."
    binary = sshx_path()
    if not os.path.exists(binary):
        return "sshx binary not found."
    _kill(cid)
    bashrc = os.path.join(d, ".bashrc")
    if not os.path.exists(bashrc):
        with open(bashrc, "w") as f:
            f.write(f'export HOSTNAME={VPS_HOSTNAME}\n'
                    f'PS1="root@{VPS_HOSTNAME}:\\w# "\n')
    shell = shutil.which("bash") or "/bin/sh"
    # Fake /proc/uptime so the VPS counts only its own running time (not host uptime).
    up_file = _uptime_path(cid)
    try:
        with open(up_file, "w") as f:
            f.write("0.00 0.00\n")
    except OSError:
        pass
    unshare = shutil.which("unshare")
    if unshare and hasattr(os, "geteuid") and os.geteuid() == 0:
        inner = (f"mount --bind {shlex.quote(up_file)} /proc/uptime 2>/dev/null || true; "
                 f"exec {shlex.quote(binary)} -q")
        cmd = [unshare, "-m", "--propagation", "private", "/bin/sh", "-c", inner]
    else:
        cmd = [binary, "-q"]
    # Bot env variables (token etc.) are not passed to the VPS shell.
    base_path = os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin")
    env = {"HOME": d, "PATH": f"{d}/.bin:" + base_path,
           "TERM": "xterm-256color", "SHELL": shell, "USER": "root",
           "HOSTNAME": VPS_HOSTNAME, "LANG": "C.UTF-8"}
    with open(_logfile(cid), "wb") as log:
        proc = subprocess.Popen(cmd, cwd=d, env=env, stdout=log,
                                stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                start_new_session=True)
    PROCS[cid] = proc
    with open(_pidfile(cid), "w") as f:
        f.write(str(proc.pid))
    return None


def _du(path):
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


# ---------- DOCKER backend ----------
_IMG_LOCKS = {}

SETUP_CMD = (
    "apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "
    "curl ca-certificates procps sudo nano htop git openssh-client && "
    "curl -sSf https://sshx.io/get | sh && "
    f"echo 'PS1=\"root@{VPS_HOSTNAME}:\\w# \"' >> /root/.bashrc && "
    f"echo 'export HOSTNAME={VPS_HOSTNAME}' >> /root/.bashrc"
)


if SYSTEMD:
    SETUP_CMD = SETUP_CMD.replace(
        "curl ca-certificates procps sudo nano htop git openssh-client",
        "curl ca-certificates procps sudo nano htop git openssh-client systemd systemd-sysv dbus iproute2 iputils-ping"
    ) + (" && systemctl mask systemd-udevd.service systemd-udev-trigger.service systemd-modules-load.service"
         " sys-kernel-config.mount sys-kernel-debug.mount sys-kernel-tracing.mount getty.target console-getty.service")


if SSH_ACCESS:
    BASE_IMAGE = BASE_IMAGE.replace(":latest", "-ssh:latest")
    SETUP_CMD = SETUP_CMD.replace("openssh-client", "openssh-client openssh-server", 1) + (
        " && mkdir -p /run/sshd /etc/ssh/sshd_config.d"
        " && echo 'PermitRootLogin yes' > /etc/ssh/sshd_config.d/99-root.conf"
        " && echo 'PasswordAuthentication yes' >> /etc/ssh/sshd_config.d/99-root.conf"
        " && echo 'PermitRootLogin yes' >> /etc/ssh/sshd_config"
        " && echo 'PasswordAuthentication yes' >> /etc/ssh/sshd_config")


if DOCKER_IN_VPS:
    BASE_IMAGE = BASE_IMAGE.replace(":latest", "-dind:latest")
    SETUP_CMD = SETUP_CMD.replace(
        "openssh-client", "openssh-client docker.io systemd systemd-sysv dbus iproute2 iptables", 1
    ) + (" && systemctl mask systemd-udevd.service systemd-udev-trigger.service systemd-modules-load.service"
         " sys-kernel-config.mount sys-kernel-debug.mount sys-kernel-tracing.mount getty.target console-getty.service"
         " && systemctl enable docker")

if WINGS_IN_VPS:
    if not DOCKER_IN_VPS:
        print("⚠️ WINGS_IN_VPS=1 needs DOCKER_IN_VPS=1 - Wings will NOT be installed.")
    else:
        BASE_IMAGE = BASE_IMAGE.replace(":latest", "-wings:latest")
        _wings_arch = "arm64" if platform.machine().lower() in ("aarch64", "arm64") else "amd64"
        SETUP_CMD += (
            " && mkdir -p /etc/pterodactyl /var/lib/pterodactyl/volumes /var/lib/pterodactyl/backups"
            " && curl -fsSL -o /usr/local/bin/wings "
            f"https://github.com/pterodactyl/wings/releases/latest/download/wings_linux_{_wings_arch}"
            " && chmod +x /usr/local/bin/wings"
            " && printf '%s\\n' 'Wings is installed inside this VPS.'"
            " 'Put your config at /etc/pterodactyl/config.yml (from the panel), then run:'"
            ' \"  wings --config /etc/pterodactyl/config.yml\" > /root/WINGS_README.txt')


OS_CHOICES = {
    "ubuntu24": ("Ubuntu 24.04", "ubuntu:24.04"),
    "ubuntu22": ("Ubuntu 22.04", "ubuntu:22.04"),
    "ubuntu20": ("Ubuntu 20.04", "ubuntu:20.04"),
    "debian12": ("Debian 12", "debian:12"),
    "debian11": ("Debian 11", "debian:11"),
}
DEFAULT_OS = "ubuntu22"
_READY_IMAGES = set()


def _os_tag(os_key):
    if not os_key or os_key == DEFAULT_OS or os_key not in OS_CHOICES:
        return BASE_IMAGE
    return BASE_IMAGE.replace(":latest", f"-{os_key}:latest")


async def _docker_ensure_base_image(os_key=None, nid=None):
    """Each OS base image is built once per node; after that deploy/rebuild takes seconds."""
    tag = _os_tag(os_key)
    src = OS_CHOICES[os_key][1] if (os_key in OS_CHOICES and tag != BASE_IMAGE) else IMAGE
    key = (str(nid or ""), tag)
    if key in _READY_IMAGES:
        return None
    lock = _IMG_LOCKS.setdefault(str(nid or ""), asyncio.Lock())
    async with lock:
        if key in _READY_IMAGES:
            return None
        rc, out = await dsh(nid, "docker", "image", "inspect", tag)
        if rc == 0:
            _READY_IMAGES.add(key)
            return None
        tmp = secrets.token_hex(4)
        rc, out = await dsh(nid, "docker", "run", "-d", "--name", tmp, src, "sleep", "infinity", timeout=900)
        if rc != 0:
            return out[:1500]
        rc, out = await dsh(nid, "docker", "exec", tmp, "bash", "-c", SETUP_CMD, timeout=900)
        if rc != 0:
            await dsh(nid, "docker", "rm", "-f", tmp)
            return out[-1500:]
        rc, out = await dsh(nid, "docker", "commit", tmp, tag)
        await dsh(nid, "docker", "rm", "-f", tmp)
        if rc != 0:
            return out[:1500]
        _READY_IMAGES.add(key)
        return None


async def _fake_proc_args(cid, plan, nid=None):
    # Inside the container, free/neofetch/htop show the plan RAM and CPU (not the host's)
    import math
    try:
        m = re.fullmatch(r"(\d+(?:\.\d+)?)([mgt])", str(plan["ram"]).strip().lower())
        mult = {"m": 1024, "g": 1024 ** 2, "t": 1024 ** 3}
        total = int(float(m.group(1)) * mult[m.group(2)])  # kB
        d = _fake_dir(cid, nid)
        used = min(150 * 1024, total // 4)
        free = total - used
        rows = [("MemTotal", total), ("MemFree", free), ("MemAvailable", free),
                ("Buffers", 0), ("Cached", 0), ("SwapCached", 0), ("Active", used),
                ("Inactive", 0), ("SwapTotal", 0), ("SwapFree", 0), ("Dirty", 0),
                ("Shmem", 0), ("SReclaimable", 0)]
        await put_file(nid, f"{d}/meminfo", "".join(f"{k + ':':<16}{v:>10} kB\n" for k, v in rows))
        args = ["-v", f"{d}/meminfo:/proc/meminfo:ro"]
        # lxcfs (if the node has it) gives LIVE usage inside the plan's RAM limit; else the static file above.
        lxcfs = "/var/lib/lxcfs/proc"
        rc, _ = await dsh(nid, "test", "-r", f"{lxcfs}/meminfo")
        if rc == 0:
            args = ["-v", f"{lxcfs}/meminfo:/proc/meminfo:ro", "-v", f"{lxcfs}/swaps:/proc/swaps:ro"]
        n = max(1, math.ceil(float(plan["cpus"])))
        try:
            if _remote(nid):
                rc, cpu_txt = await dsh(nid, "cat", "/proc/cpuinfo")
                if rc != 0:
                    cpu_txt = ""
            else:
                with open("/proc/cpuinfo") as f:
                    cpu_txt = f.read()
            blocks = [b for b in cpu_txt.split("\n\n") if b.strip()]
            out = [re.sub(r"(?m)^processor\s*:.*$", f"processor\t: {i}", b) for i, b in enumerate(blocks[:n])]
            if out:
                await put_file(nid, f"{d}/cpuinfo", "\n\n".join(out) + "\n\n")
                args += ["-v", f"{d}/cpuinfo:/proc/cpuinfo:ro"]
        except Exception:
            pass
        # Disk: `df -h` shows the plan size (10g => 10G). Whether or not host quota exists.
        df_script = _fake_df_script(plan.get("disk"))
        if df_script:
            df_path = f"{d}/df"
            await put_file(nid, df_path, df_script)
            await _chmod(nid, df_path, 0o755)
            args += ["-v", f"{df_path}:/usr/local/bin/df:ro"]
        # CPU: `nproc` shows only the plan's cores (nproc ignores /proc/cpuinfo, so wrap it).
        np_path = f"{d}/nproc"
        await put_file(nid, np_path, f"#!/bin/sh\n[ \"$1\" = \"--all\" ] && echo {n} || echo {n}\n")
        await _chmod(nid, np_path, 0o755)
        args += ["-v", f"{np_path}:/usr/local/bin/nproc:ro"]
        # Uptime: /proc/uptime shows time since this VPS was started (not host uptime).
        up_path = _uptime_path(cid, nid)
        await put_file(nid, up_path, "0.00 0.00\n")
        args += ["-v", f"{up_path}:/proc/uptime:ro"]
        return args
    except Exception:
        return []


def _init_cmd():
    if SYSTEMD:
        return ["/sbin/init"]
    if SSH_ACCESS:   # sshd starts automatically even after host reboot / docker restart
        return ["bash", "-c", "mkdir -p /run/sshd; /usr/sbin/sshd; exec sleep infinity"]
    return ["sleep", "infinity"]


def _systemd_args(mode=None):
    mode = mode or SYSTEMD
    if not mode:
        return []
    common = ["--stop-signal", "SIGRTMIN+3", "--tmpfs", "/run", "--tmpfs", "/run/lock", "--tmpfs", "/tmp"]
    if mode == "priv":
        return common + ["--privileged", "--cgroupns=host"]
    return common + ["--cgroupns=host", "-v", "/sys/fs/cgroup:/sys/fs/cgroup:rw"]


def _cpu_cap(c, nid=None):
    n = _node(nid)
    cap = (n.get("info", {}).get("cpu") if n and n.get("type") == "ssh" else None) or os.cpu_count() or 1
    try:
        return str(cap) if float(c) > cap else str(c)
    except Exception:
        return str(c)


def _dind_args():
    if not DOCKER_IN_VPS:
        return []
    return ["--runtime=sysbox-runc", "--stop-signal", "SIGRTMIN+3"]


def _dind_init(default):
    return ["/sbin/init"] if DOCKER_IN_VPS else default


async def _systemd_alive(nid, cid):
    """True once PID 1 inside the container is systemd (a plain `sleep` VPS gives systemctl / service errors)."""
    for _ in range(8):
        await asyncio.sleep(2)
        rc, out = await dsh(nid, "docker", "inspect", "-f", "{{.State.Running}}", cid)
        if rc != 0 or "true" not in (out or ""):
            return False
        rc, out = await dsh(nid, "docker", "exec", cid, "cat", "/proc/1/comm")
        if rc == 0 and "systemd" in (out or ""):
            return True
    return False


async def _docker_create(plan):
    nid = plan.get("node_id")
    err = await _docker_ensure_base_image(plan.get("os"), nid)
    if err:
        return None, f"Base image build fail:\n{err}"
    cid = plan.get("cid") or secrets.token_hex(6)
    ssh = await _ssh_args(cid, plan, nid)
    extra = [] if DOCKER_IN_VPS else (_systemd_args("priv" if plan.get("_sd_priv") else None) + await _fake_proc_args(cid, plan, nid))
    base = ["docker", "run", "-d", "--name", cid,
            "--label", "sarthak.vps=1",
            "--hostname", VPS_HOSTNAME, "-w", "/root", "-u", "0:0",
            "--memory", plan["ram"], "--memory-swap", plan["ram"], "--cpus", _cpu_cap(plan["cpus"], nid), "--pids-limit", PIDS_LIMIT,
            "--restart", "unless-stopped"] + _dind_args() + ssh + extra
    tag = _os_tag(plan.get("os"))
    disk = plan.get("disk")
    if disk:
        rc, out = await dsh(nid, *base, "--storage-opt", f"size={disk}", tag, *_dind_init(_init_cmd()))
        if rc != 0 and ("storage-opt" in out.lower() or "quota" in out.lower()):
            # Host has no disk quota (overlay2 + xfs pquota) -> create without disk limit
            await dsh(nid, "docker", "rm", "-f", cid)
            VM_NOTES[cid] = "Disk limit is only a label (this host does not support storage quota)."
            rc, out = await dsh(nid, *base, tag, *_dind_init(_init_cmd()))
    else:
        rc, out = await dsh(nid, *base, tag, *_dind_init(_init_cmd()))
    if rc != 0:
        _drop_ssh(cid, nid)   # release reserved port
        return None, out[:1500]
    if SYSTEMD and not DOCKER_IN_VPS and not await _systemd_alive(nid, cid):
        if SYSTEMD != "priv" and not plan.get("_sd_priv"):
            print(f"⚠️ {cid}: systemd did not boot in normal mode - recreating with privileged systemd")
            await dsh(nid, "docker", "rm", "-f", cid)
            _drop_ssh(cid, nid)
            plan["_sd_priv"] = True
            plan["cid"] = cid
            return await _docker_create(plan)
        print(f"⚠️ {cid}: systemd is not running inside the VPS (host/kernel may not allow it)")
    if SSH_ACCESS and cid in VM_SSH:
        pw = VM_SSH[cid]["ssh_pass"]
        await dsh(nid, "docker", "exec", cid, "bash", "-c",
                  f"mkdir -p /run/sshd; echo root:{pw} | chpasswd; pgrep -x sshd >/dev/null || /usr/sbin/sshd")
        await _install_menu(cid)   # SSH users may log in before any sshx link is made
    return cid, None


# =====================================================
#              LXC / INCUS ENGINE (default)
# =====================================================
VM_ENGINE = {}          # cid -> "lxc" while a VPS is being created
_LXC_READY = set()
_LXC_LOCKS = {}
LXC_IMAGES = {
    "ubuntu24": "images:ubuntu/24.04",
    "ubuntu22": "images:ubuntu/22.04",
    "ubuntu20": "images:ubuntu/20.04",
    "debian12": "images:debian/12",
    "debian11": "images:debian/11",
}
_SAFE_HOST = re.sub(r"[^A-Za-z0-9-]", "-", VPS_HOSTNAME).strip("-")[:63] or "vps"

# Built ONCE per node/OS, published as a local image; every new VPS is cloned from it in seconds.
LXC_SETUP = r"""
set -e
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq curl ca-certificates procps sudo nano vim htop git wget unzip zip tar openssh-server openssh-client iproute2 iputils-ping net-tools dnsutils cron gnupg lsb-release
(apt-get install -y -qq docker.io || curl -fsSL https://get.docker.com | sh)
command -v docker >/dev/null
curl -sSf https://sshx.io/get | sh
mkdir -p /run/sshd /etc/ssh/sshd_config.d
printf 'PermitRootLogin yes\nPasswordAuthentication yes\n' > /etc/ssh/sshd_config.d/99-root.conf
grep -q '^PermitRootLogin yes' /etc/ssh/sshd_config || echo 'PermitRootLogin yes' >> /etc/ssh/sshd_config
grep -q '^PasswordAuthentication yes' /etc/ssh/sshd_config || echo 'PasswordAuthentication yes' >> /etc/ssh/sshd_config
systemctl enable ssh >/dev/null 2>&1 || systemctl enable sshd >/dev/null 2>&1 || true
systemctl enable docker >/dev/null 2>&1 || true
echo 'PS1="root@__HOST__:\w# "' >> /root/.bashrc
echo 'export HOSTNAME=__HOST__' >> /root/.bashrc
apt-get clean
""".replace("__HOST__", _SAFE_HOST)


def _is_lxc(cid):
    if VM_ENGINE.get(cid) == "lxc":
        return True
    return (load()["vps"].get(cid) or {}).get("engine") == "lxc"


def _node_lxc(nid):
    """Does this node run VPS as LXC containers?"""
    if VPS_ENGINE == "docker":
        return False
    n = _node(nid)
    if n and n.get("type") == "ssh":
        return bool(n.get("lxc"))
    return bool(LXC_LOCAL_BIN)


def _lxc_bin(nid):
    n = _node(nid)
    if n and n.get("type") == "ssh":
        return n.get("lxc_bin") or "lxc"
    return LXC_LOCAL_BIN or "lxc"


def _engine_name(v):
    if (v or {}).get("engine") == "lxc":
        return "LXC (systemd + Docker inside)"
    if _docker_on((v or {}).get("node_id")):
        return "Docker"
    return "Local"


async def lx(nid, *args, timeout=300):
    """Run the lxc/incus client on the node that owns a VPS."""
    return await dsh(nid, _lxc_bin(nid), *args, timeout=timeout)


async def lxx(nid, cid, script, timeout=300):
    """Run a bash script INSIDE an LXC VPS."""
    return await lx(nid, "exec", cid, "--force-noninteractive", "--", "bash", "-c", script, timeout=timeout)


def _lx_size(v):
    """'2g' -> '2048MiB' (LXC wants binary units)."""
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([mgt])", str(v).strip().lower())
    if not m:
        return str(v)
    mib = int(float(m.group(1)) * {"m": 1, "g": 1024, "t": 1024 * 1024}[m.group(2)])
    return f"{max(mib, 64)}MiB"


def _lx_cpu_cfg(c, nid=None):
    """['-c', 'limits.cpu=N'] or a CPU-time allowance for fractional CPUs."""
    try:
        f = float(_cpu_cap(c, nid))
    except Exception:
        f = 1.0
    if f <= 0:
        f = 1.0
    if f < 1:
        return ["-c", f"limits.cpu.allowance={max(5, int(f * 100))}ms/100ms"]
    n = int(f) + (1 if f > int(f) else 0)
    return ["-c", f"limits.cpu={n}"]


def _lxc_alias(os_key):
    return f"zenith-base-{os_key if os_key in OS_CHOICES else DEFAULT_OS}"


async def _lxc_wait_ready(nid, cid, tries=30):
    for _ in range(tries):
        rc, _out = await lx(nid, "exec", cid, "--force-noninteractive", "--", "true", timeout=30)
        if rc == 0:
            return True
        await asyncio.sleep(1)
    return False


async def _lxc_wait_net(nid, cid, tries=45):
    for _ in range(tries):
        rc, _out = await lxx(nid, cid, "getent hosts github.com >/dev/null 2>&1", timeout=30)
        if rc == 0:
            return True
        await asyncio.sleep(2)
    return False


_LXC_STORAGE_OK = set()


async def _lxc_ensure_storage(nid=None):
    """Incus/LXD can be installed but never initialised. Then the default profile has no root disk
    ("Failed getting root disk: No root device could be found") or no network. Repair both.
    Returns an error string or None."""
    key = str(nid or "")
    if key in _LXC_STORAGE_OK:
        return None
    rc, prof = await lx(nid, "profile", "show", "default", timeout=60)
    if rc != 0:
        return f"Cannot read the LXC default profile:\n{prof[-500:]}"
    if not re.search(r"(?m)^\s+root:\s*$", prof):
        rc, out = await lx(nid, "storage", "list", "--format", "csv", timeout=60)
        pool = ""
        if rc == 0:
            for line in out.splitlines():
                if line.strip():
                    pool = line.split(",")[0].strip().strip('"')
                    break
        if not pool:
            pool = "default"
            rc, out = await lx(nid, "storage", "create", pool, "dir", timeout=180)
            if rc != 0 and "already exists" not in out.lower():
                return f"Could not create an LXC storage pool:\n{out[-600:]}"
        rc, out = await lx(nid, "profile", "device", "add", "default", "root", "disk", "path=/", f"pool={pool}", timeout=60)
        if rc != 0 and "already exists" not in out.lower():
            return f"Could not add the root disk to the LXC default profile:\n{out[-600:]}"
    if not re.search(r"(?m)^\s+type:\s*nic", prof):
        rc, out = await lx(nid, "network", "list", "--format", "csv", timeout=60)
        net = ""
        if rc == 0:
            for line in out.splitlines():
                c = [x.strip().strip('"') for x in line.split(",")]
                if len(c) > 2 and c[1] == "bridge" and c[2].upper() in ("YES", "TRUE"):
                    net = c[0]
                    break
        if not net:
            net = "incusbr0" if _lxc_bin(nid) == "incus" else "lxdbr0"
            rc, out = await lx(nid, "network", "create", net, timeout=120)
            if rc != 0 and "already exists" not in out.lower():
                return f"Could not create an LXC network:\n{out[-600:]}"
        rc, out = await lx(nid, "profile", "device", "add", "default", "eth0", "nic", f"network={net}", "name=eth0", timeout=60)
        if rc != 0 and "already exists" not in out.lower():
            return f"Could not add a network to the LXC default profile:\n{out[-600:]}"
    _LXC_STORAGE_OK.add(key)
    return None



async def _lxc_ensure_base_image(os_key=None, nid=None):
    """Build the base image once. Returns an error string or None."""
    os_key = os_key if os_key in OS_CHOICES else DEFAULT_OS
    alias = _lxc_alias(os_key)
    key = (str(nid or ""), alias)
    if key in _LXC_READY:
        return None
    lock = _LXC_LOCKS.setdefault(str(nid or ""), asyncio.Lock())
    async with lock:
        if key in _LXC_READY:
            return None
        rc, _out = await lx(nid, "image", "show", alias, timeout=60)
        if rc == 0:
            _LXC_READY.add(key)
            return None
        serr = await _lxc_ensure_storage(nid)
        if serr:
            return serr
        tmp = "zbuild-" + secrets.token_hex(3)
        rc, out = await lx(nid, "launch", LXC_IMAGES[os_key], tmp, "-c", "security.nesting=true", timeout=900)
        if rc != 0:
            await lx(nid, "delete", tmp, "--force")
            return out[-1500:]
        try:
            if not await _lxc_wait_ready(nid, tmp, 40) or not await _lxc_wait_net(nid, tmp):
                return "The new container has no network (check the host firewall / `docker` FORWARD rules)."
            rc, out = await lxx(nid, tmp, LXC_SETUP, timeout=1800)
            if rc != 0:
                return out[-1500:]
            rc, out = await lx(nid, "publish", tmp, "--alias", alias, "--force", timeout=900)
            if rc != 0:
                return out[-1500:]
        finally:
            await lx(nid, "delete", tmp, "--force")
        _LXC_READY.add(key)
        return None


async def _lxc_post_boot(nid, cid):
    pw = (VM_SSH.get(cid) or {}).get("ssh_pass")
    parts = [f"hostnamectl set-hostname {_SAFE_HOST} 2>/dev/null || hostname {_SAFE_HOST}",
             f"grep -q ' {_SAFE_HOST}$' /etc/hosts || echo '127.0.1.1 {_SAFE_HOST}' >> /etc/hosts",
             "mkdir -p /run/sshd"]
    if pw:
        parts.append(f"echo root:{pw} | chpasswd")
    parts.append("(systemctl restart ssh || systemctl restart sshd || service ssh restart) >/dev/null 2>&1 || true")
    await lxx(nid, cid, "; ".join(parts), timeout=90)
    rc, _out = await lxx(
        nid, cid, "systemctl enable --now docker >/dev/null 2>&1; "
                  "for i in 1 2 3 4 5 6 7 8 9 10; do docker info >/dev/null 2>&1 && exit 0; sleep 2; done; exit 1",
        timeout=120)
    if rc != 0:
        VM_NOTES[cid] = (VM_NOTES.get(cid, "") + " Docker could not start inside this VPS "
                         "(host kernel/AppArmor) - run `/install docker` later.").strip()


async def _lxc_create(plan):
    nid = plan.get("node_id")
    err = await _lxc_ensure_storage(nid) or await _lxc_ensure_base_image(plan.get("os"), nid)
    if err:
        return None, f"LXC base image build failed:\n{err}"
    cid = plan.get("cid") or secrets.token_hex(6)
    await _ssh_args(cid, plan, nid)      # only reserves an SSH port + password (VM_SSH)
    base = ["init", _lxc_alias(plan.get("os")), cid, "-c", "security.nesting=true", "-c", "boot.autostart=true",
            "-c", f"limits.memory={_lx_size(plan['ram'])}"] + _lx_cpu_cfg(plan["cpus"], nid)
    disk = plan.get("disk")
    if disk:
        rc, out = await lx(nid, *base, "-d", f"root,size={_lx_size(disk)}", timeout=300)
        if rc != 0:   # storage pool without quota support -> create without a disk limit
            await lx(nid, "delete", cid, "--force")
            VM_NOTES[cid] = "Disk limit is only a label (the LXC storage pool has no quota support)."
            rc, out = await lx(nid, *base, timeout=300)
    else:
        rc, out = await lx(nid, *base, timeout=300)
    if rc != 0:
        _drop_ssh(cid, nid)
        return None, out[:1500]
    for k, val in (("security.syscalls.intercept.mknod", "true"),
                   ("security.syscalls.intercept.setxattr", "true"),
                   ("limits.processes", "4096")):
        await lx(nid, "config", "set", cid, f"{k}={val}")        # best effort
    if cid in VM_SSH:
        rc, dout = await lx(nid, "config", "device", "add", cid, "sshport", "proxy",
                            f"listen=tcp:0.0.0.0:{VM_SSH[cid]['ssh_port']}", "connect=tcp:127.0.0.1:22")
        if rc != 0:
            print("sshport device add failed:", dout)
    await _lxc_apply_limits(nid, cid, plan["ram"], plan["cpus"], plan.get("disk"))   # host files + raw.lxc (VPS not running yet)
    rc, out = await lx(nid, "start", cid, timeout=180)
    if rc != 0:
        _, log = await lx(nid, "info", cid, "--show-log")
        await lx(nid, "delete", cid, "--force")
        _drop_ssh(cid, nid)
        return None, f"{out}\n{log}"[-1500:]
    if await _lxc_wait_ready(nid, cid, 40):
        await _lxc_post_boot(nid, cid)
        await _lxc_apply_limits(nid, cid, plan["ram"], plan["cpus"], plan.get("disk"))
        if cid in VM_SSH:
            serr = await _lxc_ensure_ssh(nid, cid)
            if serr:
                VM_NOTES[cid] = (VM_NOTES.get(cid, "") + " " + serr).strip()
    else:
        VM_NOTES[cid] = "VPS started but did not answer yet - give it a minute."
    return cid, None


async def _lxc_ensure_ssh(nid, cid):
    """Make sure the host SSH port is really forwarded into the LXC VPS (fixes 'connection refused').
    Re-adds the proxy device if missing/wrong, starts sshd inside, and returns an error string or None."""
    try:
        v = load()["vps"].get(cid) or {}
        port = int(v.get("ssh_port") or (VM_SSH.get(cid) or {}).get("ssh_port") or 0)
    except Exception:
        port = 0
    if not port:
        return None
    rc, out = await lx(nid, "config", "device", "show", cid, timeout=40)
    want = f"listen: tcp:0.0.0.0:{port}"
    if rc != 0 or "sshport" not in out or want not in out:
        await lx(nid, "config", "device", "remove", cid, "sshport", timeout=40)   # ok if it does not exist
        rc, out = await lx(nid, "config", "device", "add", cid, "sshport", "proxy",
                           f"listen=tcp:0.0.0.0:{port}", "connect=tcp:127.0.0.1:22", timeout=60)
        if rc != 0:
            return f"SSH port {port} could not be forwarded: {out[:300]}"
    # sshd inside the VPS (installs it if the image lacks it)
    await lxx(nid, cid,
              "mkdir -p /run/sshd; "
              "command -v sshd >/dev/null 2>&1 || [ -x /usr/sbin/sshd ] || "
              "(apt-get update -qq >/dev/null 2>&1; DEBIAN_FRONTEND=noninteractive apt-get install -y -qq openssh-server >/dev/null 2>&1); "
              "mkdir -p /etc/ssh/sshd_config.d; "
              "printf 'PermitRootLogin yes\\nPasswordAuthentication yes\\n' > /etc/ssh/sshd_config.d/99-root.conf; "
              "(systemctl enable --now ssh || systemctl enable --now sshd || service ssh start) >/dev/null 2>&1; "
              "pgrep -x sshd >/dev/null || /usr/sbin/sshd",
              timeout=120)
    pw = (load()["vps"].get(cid) or {}).get("ssh_pass") or (VM_SSH.get(cid) or {}).get("ssh_pass")
    if pw:
        await lxx(nid, cid, f"echo root:{pw} | chpasswd", timeout=30)
    # verify the host really listens now
    rc, out = await dsh(nid, "bash", "-c", f"ss -ltnH 2>/dev/null | grep -E ':{port}\\s' || true", timeout=30)
    if str(port) not in (out or ""):
        return f"SSH port {port} is still not listening on the host (firewall/port in use?)."
    return None


async def _lxc_apply_limits(nid, cid, ram, cpus, disk):
    """Inside an LXC VPS, free / neofetch / htop / nproc / df show the PLAN (RAM, CPU cores, disk), not the host.
    - /proc/meminfo + /proc/cpuinfo: bind-mounted from files on the node (lxc.mount.entry in raw.lxc -> every boot;
      live-mounted right now too if the VPS is running). Uses lxcfs for meminfo when the node has it (live usage).
    - df + nproc: small wrapper scripts in /usr/local/bin inside the VPS (take effect immediately)."""
    import math
    try:
        m = re.fullmatch(r"(\d+(?:\.\d+)?)([mgt])", str(ram).strip().lower())
        mult = {"m": 1024, "g": 1024 ** 2, "t": 1024 ** 3}
        total = int(float(m.group(1)) * mult[m.group(2)])   # kB
        n = max(1, math.ceil(float(cpus)))
    except Exception:
        return
    d = _fake_dir(cid, nid)
    used = min(150 * 1024, total // 4)
    free = total - used
    rows = [("MemTotal", total), ("MemFree", free), ("MemAvailable", free), ("Buffers", 0), ("Cached", 0),
            ("SwapCached", 0), ("Active", used), ("Inactive", 0), ("SwapTotal", 0), ("SwapFree", 0),
            ("Dirty", 0), ("Shmem", 0), ("SReclaimable", 0)]
    try:
        await put_file(nid, f"{d}/meminfo", "".join(f"{k + ':':<16}{v:>10} kB\n" for k, v in rows))
        rc, cpu_txt = await dsh(nid, "cat", "/proc/cpuinfo")
        blocks = [b for b in (cpu_txt or "").split("\n\n") if b.strip()]
        out = [re.sub(r"(?m)^processor\s*:.*$", f"processor\t: {i}", b) for i, b in enumerate(blocks[:n])]
        if out:
            await put_file(nid, f"{d}/cpuinfo", "\n\n".join(out) + "\n\n")
        # persistent: mount the files on every boot of the VPS
        mem_src = f"{d}/meminfo"
        for lx_dir in ("/var/lib/lxcfs/proc/meminfo", "/var/lib/incus-lxcfs/proc/meminfo"):
            rc2, _ = await dsh(nid, "test", "-r", lx_dir)
            if rc2 == 0:
                mem_src = lx_dir
                break
        entries = [f"lxc.mount.entry = {mem_src} proc/meminfo none bind,ro,create=file 0 0"]
        if out:
            entries.append(f"lxc.mount.entry = {d}/cpuinfo proc/cpuinfo none bind,ro,create=file 0 0")
        want = "\n".join(entries)
        rc3, cur = await lx(nid, "config", "get", cid, "raw.lxc")
        if rc3 != 0 or (cur or "").strip() != want.strip():
            await lx(nid, "config", "set", cid, f"raw.lxc={want}")
    except Exception as ex:
        print(f"lxc limits (host files) failed {cid}: {ex}")
        return
    if not await _lxc_state(nid, cid):
        return
    # running now: df / nproc wrappers + live mounts (no restart needed)
    try:
        df_script = _fake_df_script(disk)
        np_script = f"#!/bin/sh\necho {n}\n"
        sh = ["mkdir -p /run/sarthak /usr/local/bin"]
        for name, body in (("df", df_script), ("nproc", np_script)):
            if body:
                b64 = base64.b64encode(body.encode()).decode()
                sh.append(f"echo {b64} | base64 -d > /usr/local/bin/{name} && chmod 755 /usr/local/bin/{name}")
        await lxx(nid, cid, "; ".join(sh), timeout=60)
        await lx(nid, "file", "push", f"{d}/meminfo", f"{cid}/run/sarthak/meminfo", timeout=60)
        cmd = (f"[ \"$(awk '/MemTotal/{{print $2}}' /proc/meminfo)\" = \"{total}\" ] || "
               "{ umount /proc/meminfo 2>/dev/null; mount --bind /run/sarthak/meminfo /proc/meminfo 2>/dev/null; }")
        if out:
            await lx(nid, "file", "push", f"{d}/cpuinfo", f"{cid}/run/sarthak/cpuinfo", timeout=60)
            cmd += (f"; [ \"$(grep -c ^processor /proc/cpuinfo)\" = \"{len(out)}\" ] || "
                    "{ umount /proc/cpuinfo 2>/dev/null; mount --bind /run/sarthak/cpuinfo /proc/cpuinfo 2>/dev/null; }")
        await lxx(nid, cid, cmd + "; true", timeout=60)
    except Exception as ex:
        print(f"lxc limits (live) failed {cid}: {ex}")


async def _lxc_state(nid, cid):
    rc, out = await lx(nid, "list", f"^{cid}$", "-c", "s", "--format", "csv", timeout=40)
    return rc == 0 and "RUNNING" in out.upper()


async def _lxc_ip(nid, cid):
    rc, out = await lx(nid, "list", f"^{cid}$", "-c", "4", "--format", "csv", timeout=40)
    if rc != 0:
        return None
    ips = re.findall(r"(\d+\.\d+\.\d+\.\d+)\s*\((?:eth\d|en\w+)\)", out) or re.findall(r"(\d+\.\d+\.\d+\.\d+)", out)
    return ips[0] if ips else None


async def _lxc_resize(cid, v, tier):
    """Live RAM / CPU / disk change. Returns an error string or None."""
    nid = v.get("node_id")
    rc, out = await lx(nid, "config", "set", cid, f"limits.memory={_lx_size(tier['ram'])}")
    if rc != 0:
        return f"memory resize failed: {out[-300:]}"
    key, val = _lx_cpu_cfg(tier["cpus"], nid)[1].split("=", 1)
    await lx(nid, "config", "unset", cid, "limits.cpu.allowance" if key == "limits.cpu" else "limits.cpu")
    rc, out = await lx(nid, "config", "set", cid, f"{key}={val}")
    if rc != 0:
        return f"cpu resize failed: {out[-300:]}"
    sz = _lx_size(tier["disk"])
    rc, _out = await lx(nid, "config", "device", "set", cid, "root", f"size={sz}")
    if rc != 0:
        await lx(nid, "config", "device", "override", cid, "root", f"size={sz}")   # label-only pools may refuse
    await _lxc_apply_limits(nid, cid, tier["ram"], tier["cpus"], tier["disk"])
    return None


async def _lxc_vm_start(cid):
    nid = _nid_of(cid)
    await lx(nid, "start", cid, timeout=180)       # "already running" is fine
    _v = load()["vps"].get(cid) or {}
    if _v.get("ram") and await _lxc_wait_ready(nid, cid, 30):
        await _lxc_apply_limits(nid, cid, _v["ram"], _v.get("cpus") or 1, _v.get("disk"))
    if (load()["vps"].get(cid) or {}).get("ssh_port") and await _lxc_wait_ready(nid, cid, 30):
        await _lxc_ensure_ssh(nid, cid)
    if ports_of(load()["vps"].get(cid) or {}):
        await _pf_rebuild(nid)
    db = load()
    if cid in db["vps"]:
        db["vps"][cid]["started_at"] = int(time.time())
        save(db)
    _bg(_refresh_presence(force=True))


async def _lxc_vm_stop(cid):
    nid = _nid_of(cid)
    await lx(nid, "stop", cid, "--force", timeout=120)
    db = load()
    if cid in db["vps"]:
        db["vps"][cid].pop("started_at", None)
        save(db)
    _bg(_refresh_presence(force=True))


async def _lxc_vm_restart(cid):
    nid = _nid_of(cid)
    rc, _out = await lx(nid, "restart", cid, "--force", timeout=180)
    if rc != 0:
        await lx(nid, "start", cid, timeout=180)
    _v = load()["vps"].get(cid) or {}
    if _v.get("ram") and await _lxc_wait_ready(nid, cid, 30):
        await _lxc_apply_limits(nid, cid, _v["ram"], _v.get("cpus") or 1, _v.get("disk"))
    if (load()["vps"].get(cid) or {}).get("ssh_port") and await _lxc_wait_ready(nid, cid, 30):
        await _lxc_ensure_ssh(nid, cid)
    if ports_of(load()["vps"].get(cid) or {}):
        await _pf_rebuild(nid)
    db = load()
    if cid in db["vps"]:
        db["vps"][cid]["started_at"] = int(time.time())
        save(db)


async def _lxc_vm_rm(cid):
    nid = _nid_of(cid)
    await lx(nid, "delete", cid, "--force", timeout=180)


async def _lxc_sshx(cid):
    nid = _nid_of(cid)
    await lx(nid, "start", cid, timeout=180)
    await _lxc_wait_ready(nid, cid, 40)
    if load()["vps"].get(cid, {}).get("ssh_port"):
        await lxx(nid, cid, "mkdir -p /run/sshd; systemctl start ssh >/dev/null 2>&1 || service ssh start >/dev/null 2>&1 || true")
    await lxx(nid, cid, "pkill -x sshx || true; rm -f /tmp/sshx.log")
    await lxx(nid, cid, "setsid -f bash -c 'nohup sshx -q > /tmp/sshx.log 2>&1' < /dev/null > /dev/null 2>&1 || true")
    for _ in range(20):
        await asyncio.sleep(1.5)
        _, log = await lxx(nid, cid, "cat /tmp/sshx.log 2>/dev/null")
        m = re.search(r"https://sshx\.io/s/\S+", _ANSI.sub("", log))
        if m:
            return m.group(0)
    return None


async def vps_exec(cid, script, timeout=120):
    """Run a shell script inside a VPS (LXC or Docker). Returns (rc, output)."""
    v = load()["vps"].get(cid)
    if not v:
        return 1, "VPS not found."
    nid = v.get("node_id")
    if v.get("engine") == "lxc":
        return await lxx(nid, cid, script, timeout=timeout)
    if _docker_on(nid):
        return await dsh(nid, "docker", "exec", cid, "bash", "-c", script, timeout=timeout)
    return 1, "This tool is not available for local-mode VPS."


# ---- host installer (also used by /sys lxc_setup) ----
LXC_HOST_SCRIPT = r"""#!/usr/bin/env bash
# Installs Incus (LXC) on a Debian/Ubuntu host and prepares it for the VPS bot. Run as root.
set -e
[ "$(id -u)" = 0 ] || { echo "Run as root."; exit 1; }
export DEBIAN_FRONTEND=noninteractive
BIN=""
command -v incus >/dev/null 2>&1 && BIN=incus
[ -z "$BIN" ] && command -v lxc >/dev/null 2>&1 && BIN=lxc
if [ -z "$BIN" ]; then
  apt-get update -qq
  apt-get install -y -qq curl ca-certificates gnupg lsb-release iptables btrfs-progs
  . /etc/os-release
  if ! apt-get install -y -qq incus >/dev/null 2>&1; then
    mkdir -p /etc/apt/keyrings
    curl -fsSL https://pkgs.zabbly.com/key.asc -o /etc/apt/keyrings/zabbly.asc
    cat > /etc/apt/sources.list.d/zabbly-incus-stable.sources <<EOT
Enabled: yes
Types: deb
URIs: https://pkgs.zabbly.com/incus/stable
Suites: ${VERSION_CODENAME}
Components: main
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/zabbly.asc
EOT
    apt-get update -qq
    apt-get install -y -qq incus
  fi
  BIN=incus
  systemctl enable --now incus >/dev/null 2>&1 || true
fi
# kernel bits Docker-inside-LXC needs
modprobe overlay >/dev/null 2>&1 || true
modprobe br_netfilter >/dev/null 2>&1 || true
printf 'overlay\nbr_netfilter\n' > /etc/modules-load.d/zenith-lxc.conf
echo 'net.ipv4.ip_forward=1' > /etc/sysctl.d/99-zenith-lxc.conf
sysctl -w net.ipv4.ip_forward=1 >/dev/null 2>&1 || true
# first-time init (storage pool + bridge)
if ! $BIN storage list --format csv 2>/dev/null | grep -q .; then
  if [ "$BIN" = incus ]; then INIT="incus admin init"; else INIT="lxd init"; fi
  AV=$(df -BG --output=avail /var/lib | tail -1 | tr -dc '0-9'); SZ=$(( AV * 80 / 100 )); [ "$SZ" -gt 2000 ] && SZ=2000; [ "$SZ" -lt 10 ] && SZ=10
  $INIT --auto --storage-backend btrfs --storage-create-loop "$SZ" >/dev/null 2>&1 || $INIT --auto --storage-backend dir
fi
# Docker on the host sets FORWARD to DROP -> let the LXC bridge through
for BR in incusbr0 lxdbr0; do
  if ip link show "$BR" >/dev/null 2>&1 && command -v iptables >/dev/null 2>&1; then
    iptables -N DOCKER-USER >/dev/null 2>&1 || true
    iptables -C DOCKER-USER -i "$BR" -j ACCEPT >/dev/null 2>&1 || iptables -I DOCKER-USER -i "$BR" -j ACCEPT
    iptables -C DOCKER-USER -o "$BR" -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT >/dev/null 2>&1 || iptables -I DOCKER-USER -o "$BR" -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
  fi
done
$BIN info >/dev/null 2>&1 && echo "LXC_READY bin=$BIN" || { echo "LXC_FAILED"; exit 1; }
"""


async def _node_detect_lxc(n, conn=None):
    """Detect a working lxc/incus on a node dict. Returns the binary name or None.
    Pass `conn` while a node is being set up (id 'tmp') so no second SSH connection is opened."""
    for b in ([LXC_BIN_ENV] if LXC_BIN_ENV else ["incus", "lxc"]):
        cmd = ["bash", "-c", f"command -v {b} >/dev/null 2>&1 && {b} info >/dev/null 2>&1 && echo LXC_OK"]
        try:
            if conn is not None:
                rc, out = await _run_on(conn, n, cmd, 40, None)
            else:
                rc, out = await node_exec(n, cmd, timeout=40)
        except Exception:
            continue
        if rc == 0 and "LXC_OK" in out:
            return b
    return None


async def _lxc_redetect_all():
    """On start: tell every node whether it can run LXC (so old nodes switch automatically)."""
    global LXC_LOCAL_BIN
    if VPS_ENGINE == "docker":
        return
    try:
        db = load()
        changed = False
        for n in db["nodes"].values():
            if n.get("type") != "ssh":
                continue
            nn = dict(n)
            nn["id"] = n["id"]
            b = await _node_detect_lxc(nn)
            if bool(b) != bool(n.get("lxc")) or (b and n.get("lxc_bin") != b):
                n["lxc"], n["lxc_bin"] = bool(b), (b or "")
                changed = True
        if changed:
            save(db)
        if not LXC_LOCAL_BIN:
            LXC_LOCAL_BIN = _detect_lxc_local()
    except Exception as ex:
        print("lxc redetect failed:", ex)


# ---------- Unified API (rest of the bot only uses this) ----------
async def vm_create(plan):
    nid = plan.get("node_id")
    eng = plan.get("engine")
    if eng == "lxc" or (eng is None and _node_lxc(nid)):
        cid, err = await _lxc_create(plan)
        if cid:
            VM_ENGINE[cid] = "lxc"
            return cid, err
        if eng is None and _docker_on(nid):
            # LXC is broken on this host (no storage, no kernel support, nested container...) -> Docker VPS instead
            print(f"LXC create failed, falling back to Docker: {err}")
            cid, derr = await _docker_create(plan)
            if cid:
                VM_NOTES[cid] = (VM_NOTES.get(cid, "") + " LXC did not work on this host, so this VPS runs on Docker.").strip()
                return cid, None
            return None, f"LXC failed:\n{err}\n\nDocker fallback failed:\n{derr}"[:1500]
        return None, err
    if _docker_on(plan.get("node_id")):
        return await _docker_create(plan)
    err = await asyncio.to_thread(_ensure_sshx)
    if err:
        return None, err
    cid = secrets.token_hex(6)
    os.makedirs(_vdir(cid), exist_ok=True)
    # Local mode: put fake df in PATH so `df -h` shows the plan disk.
    df_script = _fake_df_script(plan.get("disk"))
    if df_script:
        b = os.path.join(_vdir(cid), ".bin")
        os.makedirs(b, exist_ok=True)
        with open(os.path.join(b, "df"), "w") as f:
            f.write(df_script)
        os.chmod(os.path.join(b, "df"), 0o755)
    VM_NOTES[cid] = "Local mode: RAM/CPU/Disk are only labels, not enforced."
    return cid, None


async def _ptero_container(nid, cid):
    """True if this container belongs to Pterodactyl (label Service=Pterodactyl).
    Used as a hard guard so the bot can never stop/delete a Wings server."""
    if not PTERO_SAFE:
        return False
    rc, out = await dsh(nid, "docker", "inspect", "-f",
                        '{{ index .Config.Labels "Service" }}', cid, timeout=30)
    return rc == 0 and out.strip().lower() == "pterodactyl"


async def _docker_ensure_ssh(nid, cid):
    """Docker VPS: make sure sshd runs inside AND the SSH port reaches it (fixes 'connection refused')."""
    v = load()["vps"].get(cid) or {}
    try:
        port = int(v.get("ssh_port") or 0)
    except Exception:
        port = 0
    if not port:
        return None
    pw = v.get("ssh_pass") or (VM_SSH.get(cid) or {}).get("ssh_pass")
    # 1) sshd inside the container
    script = (
        "mkdir -p /run/sshd /etc/ssh/sshd_config.d; "
        "command -v sshd >/dev/null 2>&1 || [ -x /usr/sbin/sshd ] || "
        "(apt-get update -qq >/dev/null 2>&1; DEBIAN_FRONTEND=noninteractive apt-get install -y -qq openssh-server >/dev/null 2>&1); "
        "printf 'PermitRootLogin yes\\nPasswordAuthentication yes\\n' > /etc/ssh/sshd_config.d/99-root.conf; "
        "grep -q '^PermitRootLogin yes' /etc/ssh/sshd_config || echo 'PermitRootLogin yes' >> /etc/ssh/sshd_config; "
        "grep -q '^PasswordAuthentication yes' /etc/ssh/sshd_config || echo 'PasswordAuthentication yes' >> /etc/ssh/sshd_config; "
        + (f"echo root:{pw} | chpasswd; " if pw else "")
        + "pgrep -x sshd >/dev/null || (systemctl start ssh >/dev/null 2>&1 || systemctl start sshd >/dev/null 2>&1 || /usr/sbin/sshd); "
        "sleep 1; pgrep -x sshd >/dev/null")
    rc, out = await dsh(nid, "docker", "exec", cid, "bash", "-c", script, timeout=150)
    if rc != 0:
        return "sshd could not be started inside this VPS: " + (out or "")[:200]
    # 2) is the host port published to this container?
    rc, out = await dsh(nid, "docker", "port", cid, "22/tcp", timeout=30)
    if rc != 0 or str(port) not in (out or ""):
        # container was created without -p: forward with iptables (same system as /port forwards)
        db = load()
        rec = db["vps"].get(cid)
        if rec is not None:
            pl = rec.setdefault("ports", [])
            if not any(isinstance(x, dict) and str(x.get("host")) == str(port) for x in pl):
                pl.append({"host": port, "container": 22, "proto": "tcp", "label": "ssh"})
                save(db)
        ok, err = await _pf_rebuild(nid)
        if not ok:
            return f"SSH port {port} is not published and the iptables forward failed: {err}"
    return None


async def _host_prep(nid):
    """Idempotent host setup, runs on every bot start (any host: Docker, LXC/Incus, KVM VPS...).
    IP forwarding, kernel modules, firewall (iptables / ufw / firewalld) for the SSH + game port ranges,
    and makes sure docker / incus daemons are running."""
    lo, hi = SSH_PORT_MIN, 39999
    script = f"""
sysctl -w net.ipv4.ip_forward=1 >/dev/null 2>&1; echo 'net.ipv4.ip_forward=1' > /etc/sysctl.d/99-sarthak.conf 2>/dev/null
modprobe overlay >/dev/null 2>&1; modprobe br_netfilter >/dev/null 2>&1
command -v docker >/dev/null 2>&1 && (systemctl is-active --quiet docker || systemctl start docker >/dev/null 2>&1)
(command -v incus >/dev/null 2>&1 && (systemctl is-active --quiet incus || systemctl start incus >/dev/null 2>&1)) || true
(command -v lxd >/dev/null 2>&1 && (systemctl is-active --quiet snap.lxd.daemon 2>/dev/null || snap start lxd >/dev/null 2>&1)) || true
if command -v iptables >/dev/null 2>&1; then
  IPT='iptables -w'; $IPT -L -n >/dev/null 2>&1 || IPT='sudo -n iptables -w'
  $IPT -N SARTHAK-IN 2>/dev/null || true
  $IPT -F SARTHAK-IN
  $IPT -A SARTHAK-IN -p tcp --dport {lo}:{hi} -j ACCEPT
  $IPT -A SARTHAK-IN -p udp --dport 30000:{hi} -j ACCEPT
  $IPT -C INPUT -j SARTHAK-IN 2>/dev/null || $IPT -I INPUT 1 -j SARTHAK-IN
  $IPT -N DOCKER-USER 2>/dev/null || true
  for BR in incusbr0 lxdbr0; do
    if ip link show "$BR" >/dev/null 2>&1; then
      $IPT -C DOCKER-USER -i "$BR" -j ACCEPT 2>/dev/null || $IPT -I DOCKER-USER -i "$BR" -j ACCEPT
      $IPT -C DOCKER-USER -o "$BR" -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT 2>/dev/null || $IPT -I DOCKER-USER -o "$BR" -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
    fi
  done
fi
if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q 'Status: active'; then
  ufw allow {lo}:{hi}/tcp >/dev/null 2>&1; ufw allow 30000:{hi}/udp >/dev/null 2>&1
fi
if command -v firewall-cmd >/dev/null 2>&1 && firewall-cmd --state >/dev/null 2>&1; then
  firewall-cmd --permanent --add-port={lo}-{hi}/tcp >/dev/null 2>&1; firewall-cmd --permanent --add-port=30000-{hi}/udp >/dev/null 2>&1; firewall-cmd --reload >/dev/null 2>&1
fi
true
"""
    try:
        await dsh(nid, "bash", "-c", script, timeout=90)
    except Exception as ex:
        print(f"host prep failed ({nid}): {ex}")


async def _heal_all_ssh():
    """Repair SSH access (sshd + port forward) of every running VPS, whatever engine it uses."""
    try:
        items = list(load()["vps"].items())
    except Exception:
        return
    for cid, v in items:
        try:
            nid = v.get("node_id")
            if not await vm_running(cid):
                continue
            if _is_lxc(cid) or (_docker_on(nid) and not await _ptero_container(nid, cid)):
                await _install_menu(cid)   # also removes the old login banner
            if _is_lxc(cid) and v.get("ram"):
                await _lxc_apply_limits(nid, cid, v["ram"], v.get("cpus") or 1, v.get("disk"))
            if not v.get("ssh_port"):
                continue
            if _is_lxc(cid):
                err = await _lxc_ensure_ssh(nid, cid)
            elif _docker_on(nid):
                if await _ptero_container(nid, cid):
                    continue
                err = await _docker_ensure_ssh(nid, cid)
            else:
                continue
            if err:
                print(f"ssh heal {cid}: {err}")
        except Exception as ex:
            print(f"ssh heal failed ({cid}): {ex}")


async def _startup_host_care():
    try:
        nids = [None] + [n["id"] for n in load()["nodes"].values() if n.get("type") == "ssh"]
        for nid in nids:
            await _host_prep(nid)
        await _heal_all_ssh()
    except Exception as ex:
        print("startup host care failed:", ex)


async def vm_start(cid):
    if _is_lxc(cid):
        return await _lxc_vm_start(cid)
    nid = _nid_of(cid)
    if _docker_on(nid):
        if await _ptero_container(nid, cid):
            return
        await dsh(nid, "docker", "start", cid)
        if (load()["vps"].get(cid) or {}).get("ssh_port"):
            await _docker_ensure_ssh(nid, cid)
    # Container IP may change on start -> re-apply port forwards.
    if ports_of(load()["vps"].get(cid) or {}):
        await _pf_rebuild(nid)
    # Uptime starts counting only now.
    db = load()
    if cid in db["vps"]:
        db["vps"][cid]["started_at"] = int(time.time())
        save(db)
        await _write_uptime(cid, nid, 0)
        _start_uptime(cid, nid)
    _bg(_refresh_presence(force=True))


async def vm_stop(cid):
    if _is_lxc(cid):
        return await _lxc_vm_stop(cid)
    nid = _nid_of(cid)
    if _docker_on(nid):
        if await _ptero_container(nid, cid):
            return
        await dsh(nid, "docker", "stop", cid)
    else:
        await asyncio.to_thread(_kill, cid)
    # Uptime stops counting; freeze the last value.
    _stop_uptime(cid)
    db = load()
    if cid in db["vps"]:
        db["vps"][cid].pop("started_at", None)
        save(db)
    _bg(_refresh_presence(force=True))


async def vm_restart(cid):
    if _is_lxc(cid):
        return await _lxc_vm_restart(cid)
    nid = _nid_of(cid)
    if _docker_on(nid):
        if await _ptero_container(nid, cid):
            return
        await dsh(nid, "docker", "restart", cid)
        if (load()["vps"].get(cid) or {}).get("ssh_port"):
            await _docker_ensure_ssh(nid, cid)
    else:
        await asyncio.to_thread(_kill, cid)
    # Container IP may change on restart -> re-apply port forwards.
    if ports_of(load()["vps"].get(cid) or {}):
        await _pf_rebuild(nid)
    # Restart resets the uptime counter to zero.
    db = load()
    if cid in db["vps"]:
        db["vps"][cid]["started_at"] = int(time.time())
        save(db)
        await _write_uptime(cid, nid, 0)
        _start_uptime(cid, nid)


async def vm_rm(cid):
    nid = _nid_of(cid)
    _stop_uptime(cid)
    if _is_lxc(cid):
        await _lxc_vm_rm(cid)
    elif _docker_on(nid):
        if await _ptero_container(nid, cid):
            print(f"🛡️ Refused to delete {cid}: it is a Pterodactyl server.")
            return
        await dsh(nid, "docker", "rm", "-f", cid)
        d = _fake_dir(cid, nid)
        if _remote(nid):
            await dsh(nid, "rm", "-rf", d)
        else:
            shutil.rmtree(d, ignore_errors=True)
    else:
        await asyncio.to_thread(_kill, cid)
        shutil.rmtree(_vdir(cid), ignore_errors=True)
    # Drop this VPS's port forwards and rebuild the node's rules.
    db = load()
    if cid in db["vps"] and db["vps"][cid].get("ports"):
        db["vps"][cid]["ports"] = []
        save(db)
        await _pf_rebuild(nid)
    _bg(_refresh_presence(force=True))


async def vm_running(cid):
    nid = _nid_of(cid)
    if _is_lxc(cid):
        return await _lxc_state(nid, cid)
    if _docker_on(nid):
        rc, out = await dsh(nid, "docker", "inspect", "-f", "{{.State.Running}}", cid)
        return rc == 0 and out.strip() == "true"
    pid = _read_pid(cid)
    return bool(pid and _alive(pid))


async def vm_stats(cid):
    nid = _nid_of(cid)
    if _is_lxc(cid):
        _, out = await lxx(nid, cid, r"free -m | awk 'NR==2{printf \"RAM: %s/%s MB\", $3, $2}'; "
                                      r"echo -n ' | Load: '; cut -d' ' -f1-3 /proc/loadavg", timeout=40)
        return out or "n/a"
    if _docker_on(nid):
        _, out = await dsh(nid, "docker", "stats", "--no-stream", "--format",
                           "CPU: {{.CPUPerc}} | RAM: {{.MemUsage}}", cid)
        return out or "n/a"
    mb = await asyncio.to_thread(_du, _vdir(cid))
    return f"Disk used: {mb / 1048576:.1f} MB (local mode)"


async def vm_running_count(ids):
    """Count only the bot's own VPS (used to count all host docker containers)."""
    groups = {}
    lxc_groups = {}
    for c in ids:
        (lxc_groups if _is_lxc(c) else groups).setdefault(_nid_of(c), []).append(c)
    total = 0
    for nid, cids in lxc_groups.items():
        rc, out = await lx(nid, "list", "-c", "ns", "--format", "csv", timeout=60)
        run = set()
        if rc == 0:
            for line in out.splitlines():
                parts = line.split(",")
                if len(parts) >= 2 and parts[1].strip().upper() == "RUNNING":
                    run.add(parts[0].strip())
        total += sum(1 for c in cids if c in run)
    for nid, cids in groups.items():
        if _docker_on(nid):
            rc, out = await dsh(nid, "docker", "ps", "--format", "{{.Names}}")
            names = set(out.split()) if rc == 0 else set()
            total += sum(1 for c in cids if c in names)
        else:
            for c in cids:
                if await vm_running(c):
                    total += 1
    return total


_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

# ---------- in-VPS terminal GUI: banner on login + `vps` menu ----------
VPS_MENU = r"""#!/bin/bash
B=__BRAND__
C=$'\e[1;36m'; G=$'\e[1;32m'; N=$'\e[0m'
banner() {
  echo "${C}==============================================${N}"
  echo "${C}   $B  -  VPS PANEL${N}"
  echo "${C}==============================================${N}"
  echo " ${G}RAM ${N} : $(free -m | awk '/^Mem:/{printf "%s / %s MB", $3, $2}')"
  echo " ${G}CPU ${N} : $(nproc) core(s)"
  echo " ${G}Disk${N} : $(df -h / | awk 'NR==2{printf "%s / %s", $3, $2}')"
  echo " ${G}Host${N} : $(hostname)"
  echo " Type ${C}vps${N} to open the menu"
}
[ "$1" = "banner" ] && { banner; exit 0; }
while true; do
  clear 2>/dev/null; banner
  echo
  echo " 1) Live processes (htop)"
  echo " 2) Disk usage"
  echo " 3) Open ports"
  echo " 4) Update packages"
  echo " 5) New web terminal link (sshx)"
  echo " 0) Exit"
  read -rp " Choose: " x || break
  case "$x" in
    1) htop ;;
    2) df -h ;;
    3) ss -tulpn 2>/dev/null || echo "ss not installed (apt install iproute2)" ;;
    4) apt-get update && apt-get upgrade ;;
    5) sshx ;;
    0) break ;;
    *) continue ;;
  esac
  read -rp " Press Enter..." _ || break
done
"""


async def _install_menu(cid):
    """Put the `vps` menu + login banner inside a VPS. Best effort, safe to run again."""
    nid = _nid_of(cid)
    script = VPS_MENU.replace("__BRAND__", shlex.quote(BOT_NAME))
    b64 = base64.b64encode(script.encode()).decode()
    # No login banner any more: only the plain root prompt. The `vps` command stays available (optional).
    cmd = (f"echo {b64} | base64 -d > /usr/local/bin/vps && chmod 755 /usr/local/bin/vps; "
           "sed -i '/vps banner/d' /root/.bashrc /etc/bash.bashrc /etc/profile 2>/dev/null; true")
    try:
        if _is_lxc(cid):
            await lxx(nid, cid, cmd)
        else:
            await dsh(nid, "docker", "exec", cid, "bash", "-c", cmd)
    except Exception as ex:
        print(f"menu install failed ({cid}): {ex}")


async def get_sshx_link(cid):
    """Start the VPS, (re)start sshx, return the new link."""
    if _is_lxc(cid):
        await _install_menu(cid)
        return await _lxc_sshx(cid)
    nid = _nid_of(cid)
    if _docker_on(nid):
        await dsh(nid, "docker", "start", cid)
        await _install_menu(cid)
        if load()["vps"].get(cid, {}).get("ssh_port"):
            await dsh(nid, "docker", "exec", cid, "bash", "-c",
                      "mkdir -p /run/sshd; pgrep -x sshd >/dev/null || /usr/sbin/sshd")
        await dsh(nid, "docker", "exec", cid, "bash", "-c", "pkill sshx || true; rm -f /tmp/sshx.log")
        await dsh(nid, "docker", "exec", "-d", cid, "bash", "-c", "nohup sshx -q > /tmp/sshx.log 2>&1 &")
        reader = lambda: dsh(nid, "docker", "exec", cid, "cat", "/tmp/sshx.log")
    else:
        if await asyncio.to_thread(_local_start, cid):
            return None

        async def reader():
            try:
                with open(_logfile(cid), errors="ignore") as f:
                    return 0, f.read()
            except Exception:
                return 1, ""
    for _ in range(20):
        await asyncio.sleep(1.5)
        _, log = await reader()
        m = re.search(r"https://sshx\.io/s/\S+", _ANSI.sub("", log))
        if m:
            return m.group(0)
    return None


async def is_running(cid):
    return await vm_running(cid)
# ===== BACKEND END =====


# ---------------- Resource parsing ----------------
def parse_size(value, label, units="mg"):
    v = value.strip().lower().replace("gb", "g").replace("mb", "m").replace("tb", "t")
    if not re.fullmatch(rf"\d+(\.\d+)?[{units}]", v):
        raise ValueError(f"{label} format is invalid. Example: 512m, 2g, 8g")
    return v


def parse_cpus(value):
    try:
        f = float(value)
    except ValueError:
        raise ValueError("CPU format is invalid. Example: 0.5, 1, 2")
    if not 0.1 <= f <= 64:
        raise ValueError("CPU must be between 0.1 and 64.")
    return str(int(f)) if f == int(f) else str(f)


def norm_plan(plan):
    p = dict(plan)
    p.setdefault("disk", "10g")
    p.setdefault("invites", 0)
    return p


def resolve_plan(db, ram, cpus, disk, node=None):
    """Build final plan dict from admin custom specs + node. Return (plan, error)."""
    nodes = sorted_nodes(db)
    if not nodes:
        return None, "❌ No node exists. First add a node via `/add_node`."
    n = find_node(db, node) if node else nodes[0]
    if n is None:
        return None, "❌ Node not found. See `/nodes`."
    try:
        plan = {"name": "Custom", "node": node_label(n), "node_id": n["id"], "invites": 0,
                "ram": parse_size(ram, "RAM"), "cpus": parse_cpus(cpus),
                "disk": parse_size(disk, "Disk", units="mgt")}
    except ValueError as e:
        return None, f"❌ {e}"
    return plan, None


def res_str(v):
    if not v.get("ram"):
        return None
    ram = str(v["ram"]).upper()
    cpus = str(v.get("cpus") or "?")
    disk = str(v.get("disk") or "?").upper()
    s = f"`{ram} RAM` • `{cpus} CPU` • `{disk} Disk`"
    if v.get("note"):
        s += f"\n⚠️ {v['note']}"
    return s


# ---------------- UI helpers ----------------
def bar(pct):
    filled = pct // 10
    return f"`[{'█' * filled}{'░' * (10 - filled)}]` {pct}%"


def vps_embed(title, text, pct, *, color=BLUE, v=None, cid=None, note=None):
    e = discord.Embed(title=title, color=color)
    e.description = text if pct is None else f"{text}\n{bar(pct)}"
    if v is not None and cid:
        e.add_field(name="👤 Owner Tag", value=f"<@{v['owner']}>")
        e.add_field(name="📦 Container ID", value=f"`{cid}`")
        e.add_field(name="🌐 Cluster Node", value=f"`{v['node']}`")
        r = res_str(v)
        if r:
            e.add_field(name="💾 Resources", value=r, inline=False)
        if v.get("expires_at"):
            e.add_field(name="⏳ Expires", value=f"<t:{int(v['expires_at'])}:R>")
    if note:
        e.add_field(name="\u200b", value=note, inline=False)
    e.set_footer(text=f"{BOT_NAME} • VPS Manager")
    return e


class Panel:
    """Keeps updating a single message with a progress bar."""

    def __init__(self, interaction, title, cid=None, v=None, ephemeral=False):
        self.i, self.title, self.cid, self.v = interaction, title, cid, v
        self.ephemeral = ephemeral
        self.msg = None

    async def show(self, pct, text, *, color=BLUE, done=False, note=None):
        e = vps_embed(self.title, text, pct, color=color, note=note,
                      v=self.v if done else None, cid=self.cid if done else None)
        try:
            if self.msg is None:
                self.msg = await self.i.followup.send(embed=e, wait=True, ephemeral=self.ephemeral)
            else:
                await self.msg.edit(embed=e)
        except discord.HTTPException as ex:
            print("panel update error:", ex)

    async def fail(self, text):
        await self.show(None, f"❌ {text}", color=RED)

    async def run(self, coro, start, text, cap=90, step=7):
        """The bar slowly increases while the coroutine runs."""
        task = asyncio.ensure_future(coro)
        pct = start
        await self.show(pct, text)
        while True:
            done, _ = await asyncio.wait({task}, timeout=3)
            if done:
                break
            pct = min(cap, pct + step)
            await self.show(pct, text)
        return task.result()


async def _dm_link_orig(user, link, cid, title="🔑 Your Fresh Remote Access Routes", node=None):
    e = discord.Embed(title=title, color=GREEN)
    e.add_field(name="📦 Container ID", value=f"`{cid}`", inline=True)
    e.add_field(name="🌐 Cluster Node", value=f"`{node or '-'}`", inline=True)
    e.add_field(name="🔗 sshx Web Link:", value=f"```{link}```", inline=False)
    e.add_field(name="\u200b", value=f"You get a root@{VPS_HOSTNAME} shell. Do not share the link.",
                inline=False)
    e.set_footer(text=f"{BOT_NAME} • VPS Manager")
    try:
        await user.send(embed=e)
        return True
    except discord.Forbidden:
        return False


async def dm_link(user, link, cid, title="🔑 Your Fresh Remote Access Routes", node=None):
    ok = await _dm_link_orig(user, link, cid, title, node)
    if SSH_ACCESS:
        await dm_ssh(user, cid)
    return ok


async def cid_autocomplete(interaction: discord.Interaction, current: str):
    db = load()
    out = []
    admin = is_admin(interaction) or is_trial_staff(interaction)
    for c, v in db["vps"].items():
        if (v["owner"] == str(interaction.user.id) or admin) and current.lower() in c:
            out.append(app_commands.Choice(name=f"{c} ({v['plan']})", value=c))
    return out[:25]


async def node_autocomplete(interaction: discord.Interaction, current: str):
    db = load()
    return [app_commands.Choice(name=node_label(n), value=node_label(n))
            for n in sorted_nodes(db) if current.lower() in node_label(n).lower()][:25]


async def check_owner(interaction, cid):
    """Owner/admin check. On failure sends an ephemeral error and returns None."""
    v = load()["vps"].get(cid)
    if not v or (v["owner"] != str(interaction.user.id) and not is_admin(interaction)):
        await interaction.response.send_message("❌ This container is not yours or does not exist.", ephemeral=True)
        return None
    return v


# ---------------- Invite tracking ----------------
invite_cache = {}


async def cache_guild(g):
    try:
        invite_cache[g.id] = {i.code: i.uses for i in await g.invites()}
    except discord.Forbidden:
        pass


def invites_embed(db, target):
    """Invite log + node list (first node first, second second) - which can be claimed."""
    uid = str(target.id)
    n = db["invites"].get(uid, 0)
    st = db.get("stats", {}).get(uid, {})
    e = discord.Embed(title="📨 Invite log", color=0x5DD6C0)
    e.description = (f"**\u00bb {target.display_name}** has **{n}** invites\n\n"
                     f"**Joins :** {st.get('joins', 0)}\n**Left :** {st.get('left', 0)}\n"
                     f"**Fake :** {st.get('fake', 0)}\n**Rejoins :** {st.get('rejoins', 0)}")
    e.set_thumbnail(url=target.display_avatar.url)
    nodes = sorted_nodes(db)
    for node in nodes[:15]:
        title = "VPS you can get (use /buy)"
        if len(nodes) > 1:
            title += f" — {node_label(node)}"
        e.add_field(name=title[:256], value=tiers_status(node_tiers(node), n)[:1024], inline=False)
    if not nodes:
        e.add_field(name="VPS you can get (use /buy)", value="No node added yet.", inline=False)
    e.set_footer(text=f"{BOT_NAME} • VPS Manager")
    e.timestamp = discord.utils.utcnow()
    return e


# =====================================================
#            PRESENCE (Do Not Disturb + live VPS count)
# =====================================================
PRESENCE_ROTATE = max(15, int(os.getenv("PRESENCE_ROTATE", "20")))   # seconds between status changes
PRESENCE_CLOUD_TEXT = os.getenv("PRESENCE_CLOUD_TEXT", "").strip()
if PRESENCE_CLOUD_TEXT.lower() in ("", "legacy cloud", "legacy cloud v1", "legacy cloud v2"):   # old default -> Sarthak Cloud
    PRESENCE_CLOUD_TEXT = "Sarthak Cloud"
_PRESENCE_TASK = None
_PRESENCE_LAST = None
_PRESENCE_IDX = 0
_PRESENCE_LOCK = None
_PRESENCE_PREV = {}
_PRESENCE_RUN = {"n": 0, "t": 0.0}   # cached real "running" count


def _vps_counts():
    """(total VPS created, running VPS per DB) straight from the DB."""
    vps = load().get("vps") or {}
    return len(vps), sum(1 for v in vps.values() if v.get("started_at"))


def _presence_texts(total, running):
    return [f"📦 {total} VPS created", f"🖥️ {running} VPS running", f"☁️ {PRESENCE_CLOUD_TEXT}"]


async def _refresh_presence(advance=False, force=False):
    """Do Not Disturb + live VPS count. advance=True rotates to the next text."""
    global _PRESENCE_LAST, _PRESENCE_IDX, _PRESENCE_LOCK
    if _PRESENCE_LOCK is None:
        _PRESENCE_LOCK = asyncio.Lock()
    async with _PRESENCE_LOCK:   # no overlapping refreshes -> no stale count
        try:
            ids = list((load().get("vps") or {}).keys())
            if ids:
                if force or time.time() - _PRESENCE_RUN["t"] > 30:
                    try:   # verify with the real container state (DB can be stale after a crash)
                        _PRESENCE_RUN["n"] = await vm_running_count(ids)
                    except Exception:
                        _PRESENCE_RUN["n"] = _vps_counts()[1]
                    _PRESENCE_RUN["t"] = time.time()
            else:
                _PRESENCE_RUN.update(n=0, t=0.0)
            total, _ = _vps_counts()   # read AFTER the await so create/delete is never stale
            running = min(_PRESENCE_RUN["n"], total)
            texts = _presence_texts(total, running)
            prev = _PRESENCE_PREV.get("v")
            _PRESENCE_PREV["v"] = (total, running)
            if advance:
                _PRESENCE_IDX = (_PRESENCE_IDX + 1) % len(texts)
            elif prev and force:
                # a command changed something -> show that number right away, rotation continues from there
                if prev[0] != total:
                    _PRESENCE_IDX = 0       # 📦 created count
                elif prev[1] != running:
                    _PRESENCE_IDX = 1       # 🖥️ running count
            text = texts[_PRESENCE_IDX % len(texts)]
            if text == _PRESENCE_LAST:
                return
            await bot.change_presence(
                status=discord.Status.dnd,
                activity=discord.Activity(type=discord.ActivityType.watching, name=text))
            _PRESENCE_LAST = text
        except Exception as ex:
            print(f"presence update failed: {ex}")


async def _presence_loop():
    while True:
        try:
            await asyncio.sleep(PRESENCE_ROTATE)
            await _refresh_presence(advance=True)
        except asyncio.CancelledError:
            return
        except Exception as ex:
            print(f"presence loop error: {ex}")


def _start_presence_loop():
    global _PRESENCE_TASK
    if _PRESENCE_TASK and not _PRESENCE_TASK.done():
        return
    _PRESENCE_TASK = _bg(_presence_loop())


@bot.event
async def on_ready():
    for g in bot.guilds:
        await cache_guild(g)
    print(f"Logged in as {bot.user}")
    global _PRESENCE_LAST
    _PRESENCE_LAST = None
    try:
        BOT_AVATAR["url"] = BOT_IMAGE_URL or str(bot.user.display_avatar.url)
    except Exception:
        pass
    _bg(emoji_sync())
    _bg(_lxc_redetect_all())
    _bg(_startup_host_care())
    await _refresh_presence(force=True)
    _start_presence_loop()
    _start_pending_watcher()
    _start_expiry_loop()
    # Resume uptime counters for VPSes that are actually running.
    try:
        db = load()
        for cid, v in list(db["vps"].items()):
            try:
                if not await vm_running(cid):
                    if v.get("started_at"):
                        v.pop("started_at", None)
                        save(db)
                    continue
                if not v.get("started_at"):
                    v["started_at"] = int(time.time())
                    save(db)
                _start_uptime(cid, v.get("node_id"))
            except Exception as ex:
                print(f"uptime resume skipped for {cid}: {ex}")
    except Exception as ex:
        print(f"uptime resume failed: {ex}")


# =====================================================
#   TEXT PREFIX COMMANDS  (e!claim, e!vps info, .list ...)
#   Every slash command also works with your own prefix(es): set PREFIX in .env
#   (comma separated, e.g. PREFIX=e!,.,sarthak!   -  empty = off).  Mentioning the bot works too.
# =====================================================
_PFX_CMDS = {}


class _PfxUsage(Exception):
    pass


def _pfx_build(items):
    out = {}
    for c in items:
        if isinstance(c, app_commands.Group):
            out[c.name.lower()] = _pfx_build(c.commands)
        elif isinstance(c, app_commands.Command):
            out[c.name.lower()] = c
    return out


def _pfx_snapshot():
    """Remember every slash command (taken before CLEAR_GLOBAL can empty the tree)."""
    try:
        _PFX_CMDS.clear()
        _PFX_CMDS.update(_pfx_build(tree.get_commands()))
        if PREFIXES:
            print(f"⌨️ Prefix commands ON: {', '.join(PREFIXES)}  ({len(_PFX_CMDS)} top-level commands, e.g. {PREFIXES[0]}help)")
        else:
            print("⌨️ Prefix commands are OFF (PREFIX is empty in .env).")
    except Exception as ex:
        print("prefix snapshot failed:", ex)


def _pfx_next(s):
    s = s.lstrip()
    if not s:
        return "", ""
    if s[0] in "\"“":
        end = s.find("”" if s[0] == "“" else '"', 1)
        if end > 0:
            return s[1:end], s[end + 1:]
    parts = s.split(None, 1)
    return parts[0], (parts[1] if len(parts) > 1 else "")


def _pfx_id(tok):
    m = re.search(r"\d{15,21}", tok or "")
    return int(m.group()) if m else None


class _PfxResponse:
    def __init__(self, ix):
        self._ix = ix
        self._done = False

    def is_done(self):
        return self._done

    async def defer(self, *a, **k):
        self._done = True
        try:
            ch = self._ix.channel
            await ch._state.http.send_typing(ch.id)
        except Exception:
            pass

    async def send_message(self, content=None, **kw):
        self._done = True
        self._ix._last = await self._ix._send(content, **kw)

    async def edit_message(self, **kw):
        self._done = True
        await self._ix.edit_original_response(**kw)

    async def send_modal(self, modal):
        self._done = True
        await self._ix._send("ℹ️ This needs a pop-up form - please use the **slash command** (`/`) for it.")


class _PfxFollowup:
    def __init__(self, ix):
        self._ix = ix

    async def send(self, content=None, **kw):
        m = await self._ix._send(content, **kw)
        if self._ix._last is None:
            self._ix._last = m
        return m


class _PfxInteraction:
    """Looks like a discord.Interaction to the slash-command code, but answers a normal chat message."""
    def __init__(self, message, command):
        self.message = message
        self.command = command
        self.user = message.author
        self.guild = message.guild
        self.guild_id = message.guild.id if message.guild else None
        self.channel = message.channel
        self.channel_id = message.channel.id
        self.client = bot
        self.created_at = message.created_at
        self.locale = None
        self.namespace = types.SimpleNamespace()
        self._last = None
        self.response = _PfxResponse(self)
        self.followup = _PfxFollowup(self)
        try:
            self.permissions = message.channel.permissions_for(message.author)
        except Exception:
            self.permissions = discord.Permissions.none()

    async def _send(self, content=None, **kw):
        eph = bool(kw.pop("ephemeral", False))
        ok = {"embed", "embeds", "view", "file", "files", "allowed_mentions", "delete_after", "silent",
              "suppress_embeds", "tts"}
        kw = {k: v for k, v in kw.items() if k in ok and v is not None}
        kw["mention_author"] = False
        if eph and "view" not in kw:
            kw.setdefault("delete_after", 60)   # no ephemeral replies for text commands -> tidy up after a minute
        if isinstance(content, str) and len(content) > 2000:
            content = content[:1990] + "…"
        try:
            return await self.message.reply(content, **kw)
        except discord.HTTPException:
            kw.pop("mention_author", None)
            return await self.message.channel.send(content, **kw)

    async def original_response(self):
        if self._last is None:
            raise discord.NotFound(types.SimpleNamespace(status=404, reason="no response"), "no original response")
        return self._last

    async def edit_original_response(self, **kw):
        kw = {k: v for k, v in kw.items() if k in ("content", "embed", "embeds", "view", "attachments", "allowed_mentions")}
        if self._last is None:
            self._last = await self._send(kw.pop("content", None), **kw)
            return self._last
        self._last = await self._last.edit(**kw)
        return self._last

    async def delete_original_response(self):
        if self._last is not None:
            await self._last.delete()


async def _pfx_convert(p, tok, message):
    t = p.type
    T = discord.AppCommandOptionType
    val = None
    if p.choices:
        for c in p.choices:
            if tok.lower() in (str(c.value).lower(), str(c.name).lower()):
                val = c.value
                break
        if val is None:
            raise _PfxUsage(f"`{p.display_name}` must be one of: " + ", ".join(f"`{c.value}`" for c in p.choices))
        return val
    if t == T.string:
        return tok
    if t == T.integer:
        try:
            return int(tok)
        except ValueError:
            raise _PfxUsage(f"`{p.display_name}` must be a whole number.")
    if t == T.number:
        try:
            return float(tok)
        except ValueError:
            raise _PfxUsage(f"`{p.display_name}` must be a number.")
    if t == T.boolean:
        if tok.lower() in ("true", "yes", "y", "on", "1", "enable"):
            return True
        if tok.lower() in ("false", "no", "n", "off", "0", "disable"):
            return False
        raise _PfxUsage(f"`{p.display_name}` must be yes or no.")
    uid = _pfx_id(tok)
    g = message.guild
    if t in (T.user, T.mentionable):
        if uid is None:
            raise _PfxUsage(f"`{p.display_name}` must be a @mention or a user ID.")
        m = g.get_member(uid)
        if m is None:
            try:
                m = await g.fetch_member(uid)
            except discord.HTTPException:
                try:
                    m = await bot.fetch_user(uid)
                except discord.HTTPException:
                    raise _PfxUsage(f"I can't find the user `{uid}`.")
        return m
    if t == T.channel:
        ch = g.get_channel(uid) if uid else None
        if ch is None:
            raise _PfxUsage(f"`{p.display_name}` must be a #channel mention or ID.")
        return ch
    if t == T.role:
        r = g.get_role(uid) if uid else None
        if r is None:
            raise _PfxUsage(f"`{p.display_name}` must be a @role mention or ID.")
        return r
    return tok


async def _pfx_args(cmd, rest, message):
    params = list(cmd.parameters)
    sig = None
    try:
        sig = inspect.signature(cmd.callback).parameters
    except Exception:
        pass
    kwargs = {}
    for idx, p in enumerate(params):
        if p.type == discord.AppCommandOptionType.attachment:
            if message.attachments:
                kwargs[p.name] = message.attachments[0]
            elif p.required:
                raise _PfxUsage(f"`{p.display_name}` needs a file attached to your message.")
            continue
        if not rest.strip():
            if p.required:
                raise _PfxUsage(f"Missing `{p.display_name}`.")
            continue
        last = idx == len(params) - 1
        if last and p.type == discord.AppCommandOptionType.string and not p.choices:
            tok, rest = rest.strip(), ""
            if len(tok) >= 2 and tok[0] == tok[-1] == '"':
                tok = tok[1:-1]
        else:
            tok, rest = _pfx_next(rest)
        val = await _pfx_convert(p, tok, message)
        ann = str(sig[p.name].annotation) if sig and p.name in sig else ""
        if p.choices and "Choice" in ann:
            ch = next((c for c in p.choices if c.value == val), None)
            if ch is not None:
                val = app_commands.Choice(name=ch.name, value=ch.value)
        kwargs[p.name] = val
    return kwargs


def _pfx_usage(cmd, prefix):
    bits = [f"<{p.display_name}>" if p.required else f"[{p.display_name}]" for p in cmd.parameters]
    return f"{prefix}{cmd.qualified_name} " + " ".join(bits)


async def _pfx_dispatch(message):
    """Run a text command. Returns True if the message was a command of ours."""
    if not _PFX_CMDS:
        return False
    content = message.content.strip()
    used = None
    for p in PREFIXES:
        if content.lower().startswith(p.lower()):
            used, rest = p, content[len(p):]
            break
    if used is None and bot.user:
        m = re.match(rf"<@!?{bot.user.id}>\s*", content)
        if m:
            used, rest = f"@{bot.user.name} ", content[m.end():]
    if used is None:
        return False
    name, rest = _pfx_next(rest)
    node = _PFX_CMDS.get(name.lower().replace("-", "_")) or _PFX_CMDS.get(name.lower())
    if node is None:
        return False
    path = name.lower()
    while isinstance(node, dict):
        sub, rest = _pfx_next(rest)
        nxt = node.get(sub.lower().replace("-", "_")) or node.get(sub.lower())
        if nxt is None:
            await message.reply(f"Usage: `{used}{path} <{' | '.join(sorted(node))}>`", mention_author=False)
            return True
        node, path = nxt, f"{path} {sub.lower()}"
    ix = _PfxInteraction(message, node)
    try:
        await tree.interaction_check(ix)
        chain = [node] + ([node.parent] if getattr(node, "parent", None) is not None else [])
        for c in chain:
            for chk in getattr(c, "checks", []):
                res = chk(ix)
                if inspect.isawaitable(res):
                    res = await res
                if not res:
                    raise app_commands.CheckFailure()
        try:
            kwargs = await _pfx_args(node, rest, message)
        except _PfxUsage as u:
            await message.reply(f"❌ {u}\nUsage: `{_pfx_usage(node, used)}`", mention_author=False)
            return True
        await node.callback(ix, **kwargs)
    except Exception as ex:
        err = ex if isinstance(ex, app_commands.AppCommandError) else app_commands.CommandInvokeError(node, ex)
        try:
            await tree.on_error(ix, err)
        except Exception as ex2:
            print("prefix on_error failed:", ex2)
    return True


@bot.event
async def on_message(message):
    if message.author.bot or message.guild is None:
        return
    try:
        if PREFIXES and await _pfx_dispatch(message):
            return
    except Exception as ex:
        print("prefix command error:", ex)
    # Prefix command: -i  (or -i @user) -> Invite log
    parts = message.content.strip().split()
    if not parts or parts[0].lower() != "-i":
        return
    target = message.mentions[0] if message.mentions else message.author
    e = invites_embed(load(), target)
    e.set_footer(text=f"Requested by {message.author.name}")
    await message.reply(embed=e, mention_author=False)


def _inv_stat(db, uid):
    return db.setdefault("stats", {}).setdefault(str(uid), {"joins": 0, "left": 0, "fake": 0, "rejoins": 0})


@bot.event
async def on_invite_create(inv):
    invite_cache.setdefault(inv.guild.id, {})[inv.code] = inv.uses


@bot.event
async def on_invite_delete(inv):
    invite_cache.get(inv.guild.id, {}).pop(inv.code, None)


@bot.event
async def on_member_join(member):
    if member.bot:
        return
    try:
        new = await member.guild.invites()
    except discord.Forbidden:
        return
    old = invite_cache.get(member.guild.id, {})
    inviter = None
    for i in new:
        if i.uses > old.get(i.code, 0):
            inviter = i.inviter
            break
    invite_cache[member.guild.id] = {i.code: i.uses for i in new}
    if inviter and inviter.id != member.id:
        db = load()
        db["invited"][str(member.id)] = str(inviter.id)
        db["invites"][str(inviter.id)] = db["invites"].get(str(inviter.id), 0) + 1
        st = _inv_stat(db, inviter.id)
        st["joins"] += 1
        if (discord.utils.utcnow() - member.created_at).days < 7:
            st["fake"] += 1
        seen = db.setdefault("seen", [])
        if str(member.id) in seen:
            st["rejoins"] += 1
        else:
            seen.append(str(member.id))
        save(db)


@bot.event
async def on_member_remove(member):
    db = load()
    inviter = db["invited"].pop(str(member.id), None)
    if inviter:
        db["invites"][inviter] = max(0, db["invites"].get(inviter, 0) - 1)
        _inv_stat(db, inviter)["left"] += 1
        save(db)


# =====================================================
#                    VPS FLOWS (UI)
# =====================================================
async def deploy_flow(interaction, user, plan, *, free, send_link, vouched):
    """Deploy + progress panel. interaction must be deferred first."""
    plan = norm_plan(plan)
    v = {"owner": str(user.id), "plan": plan["name"], "node": plan["node"], "node_id": plan.get("node_id"),
         "ram": plan["ram"], "cpus": plan["cpus"], "disk": plan["disk"],
         "vouched": vouched, "created": int(time.time()), "started_at": int(time.time()),
         "ports": []}
    if not free:   # admin-deployed VPS never expire; claimed/bought ones need /renew
        v["expires_at"] = int(time.time()) + RENEW_DAYS * 86400
        v["tier_invites"] = int(plan.get("invites", 0))   # what the owner "paid" (used by /upgrade)
    p = Panel(interaction, "🚀 Deploying VPS Instance", None, v)
    await p.show(5, f"⏳ Allocating resources for **{plan['name']}**...")
    cid, err = await p.run(vm_create(plan), 15, "📦 Allocating root shell (instant, no apt install)...", cap=85, step=6)
    if cid is None:
        return await p.fail(f"Deploy fail:\n```{err}```")
    p.cid = cid
    if VM_NOTES.get(cid):
        v["note"] = VM_NOTES.pop(cid)
    if cid in VM_SSH:
        v.update(VM_SSH.pop(cid))
    eng = VM_ENGINE.pop(cid, None)
    if eng:
        v["engine"] = eng

    db = load()
    if DEDUCT_INVITES and not free:
        uid = str(user.id)
        db["invites"][uid] = 0   # clear all invites after claim
    db["vps"][cid] = v
    save(db)
    await _write_uptime(cid, v.get("node_id"), 0)
    _start_uptime(cid, v.get("node_id"))
    _bg(_refresh_presence(force=True))
    if v.get("ssh_port"):   # now in DB, no need to reserve
        _SSH_RESERVED.discard((str(plan.get("node_id") or ""), int(v["ssh_port"])))

    if send_link:
        await p.show(90, "🔐 Generating sshx session...")
        link = await get_sshx_link(cid)
        if link:
            ok = await dm_link(user, link, cid, "🎁 Your VPS is ready!", node=v["node"])
            note = LOCK_OK if ok else LOCK_FAIL
        else:
            note = "⚠️ sshx link not found - use `/regen_sshx`."
            if SSH_ACCESS:
                await dm_ssh(user, cid)
    elif REQUIRE_VOUCH and not vouched:
        note = "👉 Now `/vouch`, then use `/start`."
    else:
        note = "👉 Now use `/start`."
    await p.show(100, "✅ VPS Deployed Successfully!", color=GREEN, done=True, note=note)


async def flow_start(interaction, cid, v):
    await interaction.response.defer()
    p = Panel(interaction, "▶️ Starting VPS Instance Engine", cid, v)
    await p.show(10, "⚙️ Booting container...")
    await vm_start(cid)
    link = await p.run(get_sshx_link(cid), 50, "🔌 Starting sshx session...", cap=95, step=8)
    if not link:
        return await p.fail("sshx link not found. Try `/regen_sshx` after a while.")
    ok = await dm_link(interaction.user, link, cid, node=v["node"])
    await p.show(100, "✅ VPS Boot Sequence Completed Successfully!", color=GREEN, done=True,
                 note=LOCK_OK if ok else LOCK_FAIL)


async def flow_stop(interaction, cid, v):
    await interaction.response.defer()
    p = Panel(interaction, "⏹️ Stopping VPS Instance Engine", cid, v)
    await p.show(20, "📡 Sending shutdown signal...")
    await p.run(vm_stop(cid), 50, "🛑 Halting container...", cap=90, step=10)
    await p.show(100, "🛑 VPS Shutdown Sequence Completed Successfully!", color=RED, done=True,
                 note="💤 VPS is offline. Use `/start` to run it again.")


async def flow_restart(interaction, cid, v):
    await interaction.response.defer()
    p = Panel(interaction, "🔄 Restarting VPS Instance Engine", cid, v)
    await p.show(15, "🛑 Stopping container...")
    await vm_restart(cid)
    link = await p.run(get_sshx_link(cid), 50, "🔌 Booting & starting sshx session...", cap=95, step=8)
    if not link:
        return await p.fail("Restarted but sshx link not found. Try `/regen_sshx`.")
    ok = await dm_link(interaction.user, link, cid, "♻️ VPS restarted", node=v["node"])
    await p.show(100, "✅ VPS Restart Sequence Completed Successfully!", color=GREEN, done=True,
                 note=LOCK_OK if ok else LOCK_FAIL)


async def flow_regen(interaction, cid, v):
    await interaction.response.defer()
    p = Panel(interaction, "🔁 Regenerating sshx Session", cid, v)
    await p.show(20, "🧹 Closing old sshx session...")
    link = await p.run(get_sshx_link(cid), 40, "🔑 Generating new sshx link...", cap=95, step=8)
    if not link:
        return await p.fail("sshx link not found.")
    ok = await dm_link(interaction.user, link, cid, "🔄 New sshx link", node=v["node"])
    await p.show(100, "✅ New sshx Session Generated Successfully!", color=GREEN, done=True,
                 note=("🔒 New link sent to your DM. Old link closed." if ok else LOCK_FAIL))


async def flow_delete(interaction, cid, v):
    await interaction.response.defer()
    p = Panel(interaction, "🗑️ Deleting VPS Instance", cid, v)
    await p.show(30, "🧹 Stopping & removing container...")
    await p.run(vm_rm(cid), 60, "🗑️ Wiping data...", cap=90, step=10)
    db = load()
    db["vps"].pop(cid, None)
    save(db)
    _bg(_refresh_presence(force=True))
    await p.show(100, "✅ VPS Deleted Successfully!", color=RED, done=True,
                 note="🗑️ All data permanently deleted.")


# =====================================================
#                    /buy PANEL
# =====================================================
class OsSelect(discord.ui.Select):
    def __init__(self, cid, owner_id):
        options = [discord.SelectOption(label=name, value=key, description=img)
                   for key, (name, img) in OS_CHOICES.items()]
        super().__init__(placeholder="Select a new OS", options=options)
        self.cid = cid
        self.owner_id = owner_id

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.owner_id:
            return await interaction.response.send_message("❌ This panel is not yours.", ephemeral=True)
        v = load()["vps"].get(self.cid)
        if not v:
            return await interaction.response.send_message("❌ VPS not found.", ephemeral=True)
        await interaction.response.defer()
        await flow_rebuild(interaction, self.cid, v, self.values[0])


class OsView(discord.ui.View):
    def __init__(self, cid, owner_id):
        super().__init__(timeout=120)
        self.add_item(OsSelect(cid, owner_id))


async def flow_rebuild(interaction, cid, v, os_key):
    name = OS_CHOICES[os_key][0]
    docker = _docker_on(v.get("node_id"))
    p = Panel(interaction, f"🔄 Rebuilding VPS ({name})", cid, v)
    if v.get("engine") == "lxc":
        await p.show(5, f"⏳ Preparing **{name}** LXC image (first time takes a few minutes)...")
        err = await p.run(_lxc_ensure_base_image(os_key, v.get("node_id")), 10, f"📥 Building {name} image...", cap=60, step=4)
        if err:
            return await p.fail(f"Image build fail:\n```{err}```")
    elif docker:
        await p.show(5, f"⏳ Preparing **{name}** image (first time takes a few minutes)...")
        err = await p.run(_docker_ensure_base_image(os_key, v.get("node_id")), 10, f"📥 Building {name} image...", cap=60, step=4)
        if err:
            return await p.fail(f"Image build fail:\n```{err}```")
    else:
        # Local mode: no OS image - just a fresh folder + new sshx session.
        await p.show(20, "🧹 Resetting local VPS (fresh workspace)...")
    await p.show(65, "🧹 Removing old container...")
    saved_ports = ports_of(v)   # keep forwarded ports across a rebuild
    await vm_rm(cid)
    plan = {"name": v.get("plan", "Rebuild"), "node": v["node"], "ram": v["ram"], "cpus": v["cpus"],
            "disk": v["disk"], "os": os_key, "cid": cid,
            "node_id": v.get("node_id"),
            "engine": v.get("engine") or ("docker" if _docker_on(v.get("node_id")) else "local")}
    if v.get("ssh_port"):
        plan["ssh_existing"] = {"ssh_port": v["ssh_port"], "ssh_pass": v["ssh_pass"]}
    new_cid, err = await p.run(vm_create(plan), 70, "📦 Creating new container...", cap=90, step=5)
    if new_cid is None:
        return await p.fail(f"Rebuild failed (VPS record kept, run `/rebuild` again):\n```{err}```")
    VM_SSH.pop(cid, None)
    vnote = VM_NOTES.pop(cid, None)
    new_eng = VM_ENGINE.pop(cid, None)
    db = load()
    if cid in db["vps"]:
        db["vps"][cid]["os"] = os_key
        if new_eng:
            db["vps"][cid]["engine"] = new_eng
        if vnote:
            db["vps"][cid]["note"] = vnote
        if saved_ports:
            db["vps"][cid]["ports"] = saved_ports
        db["vps"][cid]["started_at"] = int(time.time())
        save(db)
        v = db["vps"][cid]
        await _write_uptime(cid, v.get("node_id"), 0)
        _start_uptime(cid, v.get("node_id"))
        _bg(_refresh_presence(force=True))
    if saved_ports:
        await _pf_rebuild(v.get("node_id"))
    p.v = v
    await p.show(92, "🔐 Creating sshx session...")
    link = await get_sshx_link(cid)
    if link:
        ok = await dm_link(interaction.user, link, cid, f"🔄 VPS rebuilt ({name})", node=v["node"])
        note = LOCK_OK if ok else LOCK_FAIL
    else:
        note = "⚠️ sshx link not found - use `/regen_sshx`."
    await p.show(100, f"✅ Rebuild complete - OS is now **{name}**.", color=GREEN, done=True, note=note)


@tree.command(name="rebuild", description="Change the VPS OS (all data will be deleted)")
@app_commands.describe(container_id="Container ID")
@app_commands.autocomplete(container_id=cid_autocomplete)
async def rebuild(interaction: discord.Interaction, container_id: str):
    v = await check_owner(interaction, container_id)
    if v is None:
        return
    e = discord.Embed(title="🔄 Rebuild VPS", color=PURPLE,
                      description=f"Select a new OS for container `{container_id}`.\n"
                                  f"⚠️ **All data on this VPS will be deleted.** RAM/CPU/Disk stay the same.")
    e.set_footer(text=f"{BOT_NAME} • VPS Manager")
    await interaction.response.send_message(embed=e, view=OsView(container_id, interaction.user.id), ephemeral=True)


_DEPLOYING = set()


class PlanSelect(discord.ui.Select):
    def __init__(self, plans, owner_id, send_link=False):
        options = []
        for k, p in plans.items():
            p = norm_plan(p)
            options.append(discord.SelectOption(
                label=p["name"][:100], value=k,
                description=f"{p['node']} • {p['ram']} RAM • {p['cpus']} CPU • {p['disk']} • {p['invites']} invites"[:100]))
        super().__init__(placeholder="Choose a VPS plan", options=options[:25])
        self.owner_id = owner_id
        self.send_link = send_link

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.owner_id:
            return await interaction.response.send_message("❌ This panel is not yours.", ephemeral=True)
        db = load()
        plan = plans_of(db).get(self.values[0])
        uid = str(interaction.user.id)
        have = db["invites"].get(uid, 0)
        mine = [c for c, v in db["vps"].items() if v["owner"] == uid]
        admin = is_admin(interaction)

        if plan is None:
            return await interaction.response.send_message("❌ Plan not found.", ephemeral=True)
        plan = norm_plan(plan)
        if len(mine) >= MAX_PER_USER and not admin:
            return await interaction.response.send_message(
                f"❌ You already have {len(mine)} VPS. Delete one first.", ephemeral=True)
        if have < plan["invites"] and not admin:
            return await interaction.response.send_message(
                f"❌ You need at least {plan['invites']} invites to buy {plan['name']}. "
                f"You have {have}. Deployment was cancelled.", ephemeral=True)

        if uid in _DEPLOYING:   # prevent 2 VPS from a double-click
            return await interaction.response.send_message("⏳ Your deploy is already running.", ephemeral=True)
        _DEPLOYING.add(uid)
        try:
            await interaction.response.defer()
            await deploy_flow(interaction, interaction.user, plan, free=admin,
                              send_link=self.send_link, vouched=not REQUIRE_VOUCH)
        finally:
            _DEPLOYING.discard(uid)


class PlanView(discord.ui.View):
    def __init__(self, plans, owner_id, send_link=False):
        super().__init__(timeout=180)
        self.add_item(PlanSelect(plans, owner_id, send_link))


@tree.command(name="claim", description="Select a NODE with invites and claim a VPS")
async def claim(interaction: discord.Interaction):
    db = load()
    plans = plans_of(db)
    if not plans:
        return await interaction.response.send_message("❌ No node available.", ephemeral=True)
    have = db["invites"].get(str(interaction.user.id), 0)
    e = discord.Embed(
        title="🎁 Claim Your VPS",
        description=f"📨 Your invites: **{have}**\nPick a node + plan from the dropdown. Claiming uses up "
                    f"your invites (they reset to **0**) and the sshx link arrives in your DM.\n"
                    f"⏳ A VPS lasts **{RENEW_DAYS} days** - keep it alive with `/renew` ({RENEW_COST} invites) "
                    f"and grow it later with `/upgrade`.",
        color=BLUE)
    for idx, n in enumerate(sorted_nodes(db)[:10], 1):
        lines = []
        for t in node_tiers(n):
            mark = "✅" if have >= t["invites"] else "🔒"
            lines.append(f"{mark} {t['invites']} invites → {t['ram']} RAM · {t['cpus']} CPU · {t['disk']} disk")
        e.add_field(name=f"{idx}. {node_label(n)}", value="\n".join(lines), inline=False)
    e.set_footer(text=f"{BOT_NAME} • VPS Manager")
    await interaction.response.send_message(embed=e, view=PlanView(plans, interaction.user.id, send_link=True))


@tree.command(name="buy", description="Open the VPS Purchase Panel")
async def buy(interaction: discord.Interaction):
    db = load()
    plans = plans_of(db)
    if not plans:
        return await interaction.response.send_message("❌ No node available.", ephemeral=True)
    e = discord.Embed(
        title="🛒 VPS Purchase Panel",
        description=("Pick a node + plan below. Each plan checks your invite score before deployment.\n"
                     f"Invites reset to 0 after a claim • `/renew` every {RENEW_DAYS} days • `/upgrade` anytime."),
        color=BLUE)
    for idx, n in enumerate(sorted_nodes(db)[:10], 1):
        e.add_field(name=f"{idx}. {node_label(n)}", value=tiers_numbered(node_tiers(n)), inline=False)
    e.set_footer(text=f"{BOT_NAME} • VPS Manager")
    await interaction.response.send_message(embed=e, view=PlanView(plans, interaction.user.id))


# =====================================================
#                    USER COMMANDS
# =====================================================
@tree.command(name="vouch", description="Vouch for your VPS")
@app_commands.describe(container_id="Container ID", message="Vouch message")
@app_commands.autocomplete(container_id=cid_autocomplete)
async def vouch(interaction: discord.Interaction, container_id: str, message: str):
    v = await check_owner(interaction, container_id)
    if v is None:
        return
    if len(message) < 5:
        return await interaction.response.send_message("❌ Write a slightly longer vouch message.", ephemeral=True)
    db = load()
    db["vps"][container_id]["vouched"] = True
    save(db)
    e = discord.Embed(
        description=f"✅ {interaction.user.mention} vouch recorded for 1 VPS instance(s). "
                    f"You can now use `/start {container_id}`.", color=GREEN)
    e.set_footer(text=f"{BOT_NAME} • VPS Manager")
    await interaction.response.send_message(embed=e)


@tree.command(name="start", description="Start the VPS")
@app_commands.describe(container_id="Container ID")
@app_commands.autocomplete(container_id=cid_autocomplete)
async def start(interaction: discord.Interaction, container_id: str):
    v = await check_owner(interaction, container_id)
    if v is None:
        return
    if REQUIRE_VOUCH and not v.get("vouched"):
        return await interaction.response.send_message(f"❌ First run `/vouch {container_id}`.", ephemeral=True)
    if not await check_active(interaction, v, container_id):
        return
    await flow_start(interaction, container_id, v)


@tree.command(name="regen_sshx", description="Generate a new sshx link")
@app_commands.describe(container_id="Container ID")
@app_commands.autocomplete(container_id=cid_autocomplete)
async def regen_sshx(interaction: discord.Interaction, container_id: str):
    v = await check_owner(interaction, container_id)
    if v is not None and await check_active(interaction, v, container_id):
        await flow_regen(interaction, container_id, v)


@tree.command(name="ssh_info", description="Get SSH IP, port and password in DM")
@app_commands.describe(container_id="Container ID")
@app_commands.autocomplete(container_id=cid_autocomplete)
async def ssh_info(interaction: discord.Interaction, container_id: str):
    v = await check_owner(interaction, container_id)
    if v is None:
        return
    if not v.get("ssh_port"):
        return await interaction.response.send_message(
            "❌ This VPS has no SSH access (admin did not deploy with `ssh_access` ON).", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    serr = None
    try:
        if _is_lxc(container_id):   # repair the SSH port forward before handing out the details
            serr = await _lxc_ensure_ssh(_nid_of(container_id), container_id)
        elif _docker_on(_nid_of(container_id)):
            serr = await _docker_ensure_ssh(_nid_of(container_id), container_id)
    except Exception as ex:
        serr = str(ex)[:200]
    ok = await dm_ssh(interaction.user, container_id)
    msg = "🔒 SSH details sent to DM." if ok else LOCK_FAIL
    if serr:
        msg += f"\n⚠️ {serr}"
    await interaction.followup.send(msg, ephemeral=True)


@tree.command(name="stop", description="Stop the VPS")
@app_commands.autocomplete(container_id=cid_autocomplete)
async def stop(interaction: discord.Interaction, container_id: str):
    v = await check_owner(interaction, container_id)
    if v is not None:
        await flow_stop(interaction, container_id, v)


@tree.command(name="restart", description="Restart the VPS and get a new sshx link")
@app_commands.autocomplete(container_id=cid_autocomplete)
async def restart(interaction: discord.Interaction, container_id: str):
    v = await check_owner(interaction, container_id)
    if v is not None and await check_active(interaction, v, container_id):
        await flow_restart(interaction, container_id, v)


@tree.command(name="delete", description="Permanently delete the VPS")
@app_commands.autocomplete(container_id=cid_autocomplete)
async def delete(interaction: discord.Interaction, container_id: str):
    v = await check_owner(interaction, container_id)
    if v is not None:
        await flow_delete(interaction, container_id, v)


@tree.command(name="status", description="View VPS status")
@app_commands.autocomplete(container_id=cid_autocomplete)
async def status(interaction: discord.Interaction, container_id: str):
    v = await check_owner(interaction, container_id)
    if v is None:
        return
    await interaction.response.defer(ephemeral=True)
    running = await vm_running(container_id)
    e = discord.Embed(title="📊 VPS Status", color=GREEN if running else RED)
    e.add_field(name="📦 Container ID", value=f"`{container_id}`")
    e.add_field(name="🌐 Cluster Node", value=f"`{v['node']}`")
    e.add_field(name="🧩 Plan", value=v["plan"])
    e.add_field(name="🧱 Engine", value=_engine_name(v))
    e.add_field(name="⏳ Expiry", value=expiry_text(v))
    e.add_field(name="⚡ State", value="🟢 Running" if running else "🔴 Stopped")
    if running:
        e.add_field(name="⏱️ Uptime", value=fmt_uptime(await vm_uptime(container_id)))
    e.add_field(name="🌐 Shared IPv4", value=f"`{_port_share_ip(v)}`")
    r = res_str(v)
    if r:
        e.add_field(name="💾 Resources", value=r, inline=False)
    ps = ports_of(v)
    if ps:
        e.add_field(name=f"🔌 Ports ({len(ps)})", value=ports_text(v), inline=False)
    if running:
        e.add_field(name="📈 Usage", value=await vm_stats(container_id), inline=False)
    e.set_footer(text=f"{BOT_NAME} • VPS Manager")
    await interaction.followup.send(embed=e, ephemeral=True)


@tree.command(name="port_add", description="Open a port for your VPS (Minecraft / game server)")
@app_commands.describe(
    container_id="Your VPS container ID",
    port="Port INSIDE the VPS (Minecraft Java = 25565, Bedrock = 19132)",
    proto="tcp, udp, or both",
    label="Optional name, e.g. 'Minecraft Java'",
    host_port="Optional public port you want (leave empty = auto)")
@app_commands.choices(proto=[
    app_commands.Choice(name="tcp", value="tcp"),
    app_commands.Choice(name="udp", value="udp"),
    app_commands.Choice(name="both (tcp+udp)", value="both")])
@app_commands.autocomplete(container_id=cid_autocomplete)
async def port_add(interaction: discord.Interaction, container_id: str, port: int,
                   proto: str = "tcp", label: str = None, host_port: int = None):
    v = await check_owner(interaction, container_id)
    if v is None:
        return
    await interaction.response.defer(ephemeral=True)
    admin = is_admin(interaction)
    if not 1 <= int(port) <= 65535:
        return await interaction.followup.send("❌ Port must be between 1 and 65535.", ephemeral=True)

    db = load()
    rec = db["vps"].get(container_id) or {}
    mine = ports_of(rec)
    if not admin:
        total = _user_port_count(db, interaction.user.id)
        if total + 1 > MAX_PORTS_USER:
            return await interaction.followup.send(
                f"❌ Port limit reached. Normal members can open **{MAX_PORTS_USER}** ports "
                f"(you have {total}). Ask an admin for more.", ephemeral=True)
    if len(mine) >= 20:
        return await interaction.followup.send("❌ Max 20 ports per VPS.", ephemeral=True)
    if any(p["container"] == int(port) and p["proto"] == proto for p in mine):
        return await interaction.followup.send(
            f"❌ Port `{port}/{proto}` is already forwarded for this VPS.", ephemeral=True)

    nid = rec.get("node_id")
    if not (_docker_on(nid) or rec.get("engine") == "lxc"):
        return await interaction.followup.send(
            "❌ Port forwarding needs a Docker/LXC VPS (this VPS runs in local sshx mode).", ephemeral=True)

    if host_port:
        if not 1 <= int(host_port) <= 65535:
            return await interaction.followup.send("❌ host_port must be 1-65535.", ephemeral=True)
        used = await _pf_used_ports(nid)
        if int(host_port) in used:
            return await interaction.followup.send(
                f"❌ Public port `{host_port}` is already in use on this node.", ephemeral=True)
        chosen = int(host_port)
    else:
        chosen = await _alloc_host_port(nid)
        if not chosen:
            return await interaction.followup.send(
                f"❌ No free public port in range {PORT_MIN}-{PORT_MAX}.", ephemeral=True)

    mine.append({"host": chosen, "container": int(port), "proto": proto,
                 "label": (label or "").strip()[:60]})
    rec["ports"] = mine
    db["vps"][container_id] = rec
    save(db)

    ok, warn = await _pf_rebuild(nid)
    if not ok:
        # Roll back so DB never claims a rule that does not exist.
        rec["ports"] = [p for p in mine if p["host"] != chosen]
        save(db)
        return await interaction.followup.send(f"❌ Could not apply iptables rule:\n```{warn}```", ephemeral=True)

    ip = _port_share_ip(rec)
    e = discord.Embed(title="✅ Port opened", color=GREEN,
                      description=f"**{ip}:{chosen}** → `{port}/{proto}`")
    e.add_field(name="🌐 Shared IPv4", value=f"`{ip}`", inline=True)
    e.add_field(name="🔌 Public port", value=f"`{chosen}`", inline=True)
    e.add_field(name="🎯 Inside VPS", value=f"`{port}/{proto}`", inline=True)
    if label:
        e.add_field(name="🏷️ Label", value=label[:60], inline=False)
    if proto in ("tcp", "both"):
        e.add_field(name="🎮 Minecraft Java",
                    value=f"```{ip}:{chosen}```" if port == 25565 else "—", inline=False)
    if proto in ("udp", "both"):
        e.add_field(name="🎮 Minecraft Bedrock",
                    value=f"```{ip}:{chosen}```" if port == 19132 else "—", inline=False)
    e.add_field(name="ℹ️ Note",
                value="The server must listen on this port **inside** the VPS. "
                      "Open it in the panel/firewall too.", inline=False)
    if warn:
        e.add_field(name="⚠️ Warning", value=warn, inline=False)
    e.set_footer(text=f"{BOT_NAME} • VPS Manager")
    await interaction.followup.send(embed=e, ephemeral=True)


@tree.command(name="port_list", description="Show forwarded ports (yours, or any VPS if admin)")
@app_commands.describe(container_id="Leave empty to show all your VPS")
@app_commands.autocomplete(container_id=cid_autocomplete)
async def port_list(interaction: discord.Interaction, container_id: str = None):
    await interaction.response.defer(ephemeral=True)
    db = load()
    admin = is_admin(interaction)
    if container_id:
        v = await check_owner(interaction, container_id)
        if v is None:
            return
        targets = {container_id: v}
    else:
        targets = {c: v for c, v in db["vps"].items()
                   if admin or v.get("owner") == str(interaction.user.id)}

    e = discord.Embed(title="🔌 Forwarded Ports", color=BLUE)
    shown = 0
    for c, v in targets.items():
        ps = ports_of(v)
        if not ps and not container_id:
            continue
        e.add_field(name=f"`{c}` • {v.get('plan', '?')}", value=ports_text(v), inline=False)
        shown += 1
        if shown >= 20:
            break
    if not shown:
        e.description = "No forwarded ports yet. Use `/port_add`."
    if not admin:
        used = _user_port_count(db, interaction.user.id)
        e.set_footer(text=f"{BOT_NAME} • {used}/{MAX_PORTS_USER} ports used")
    else:
        e.set_footer(text=f"{BOT_NAME} • Admin (unlimited ports)")
    await interaction.followup.send(embed=e, ephemeral=True)


@tree.command(name="port_remove", description="Close a forwarded port")
@app_commands.describe(container_id="Your VPS container ID",
                       host_port="The PUBLIC port to close (see /port_list)")
@app_commands.autocomplete(container_id=cid_autocomplete)
async def port_remove(interaction: discord.Interaction, container_id: str, host_port: int):
    v = await check_owner(interaction, container_id)
    if v is None:
        return
    await interaction.response.defer(ephemeral=True)
    db = load()
    rec = db["vps"].get(container_id) or {}
    ps = ports_of(rec)
    keep = [p for p in ps if p["host"] != int(host_port)]
    if len(keep) == len(ps):
        return await interaction.followup.send(
            f"❌ No forwarded port `{host_port}` on this VPS. See `/port_list`.", ephemeral=True)
    rec["ports"] = keep
    db["vps"][container_id] = rec
    save(db)
    ok, warn = await _pf_rebuild(rec.get("node_id"))
    if not ok:
        rec["ports"] = ps
        save(db)
        return await interaction.followup.send(f"❌ Could not remove rule:\n```{warn}```", ephemeral=True)
    e = discord.Embed(title="🗑️ Port closed", color=RED,
                      description=f"Public port `{host_port}` is no longer forwarded.")
    e.add_field(name="Remaining", value=ports_text(rec), inline=False)
    if warn:
        e.add_field(name="⚠️ Warning", value=warn, inline=False)
    e.set_footer(text=f"{BOT_NAME} • VPS Manager")
    await interaction.followup.send(embed=e, ephemeral=True)


@tree.command(name="ip", description="Show the shared IPv4 and all your forwarded ports")
@app_commands.describe(container_id="Your VPS container ID")
@app_commands.autocomplete(container_id=cid_autocomplete)
async def ip_cmd(interaction: discord.Interaction, container_id: str = None):
    await interaction.response.defer(ephemeral=True)
    db = load()
    admin = is_admin(interaction)
    if container_id:
        v = await check_owner(interaction, container_id)
        if v is None:
            return
        targets = {container_id: v}
    else:
        targets = {c: v for c, v in db["vps"].items()
                   if admin or v.get("owner") == str(interaction.user.id)}
    e = discord.Embed(title="🌐 Shared IPv4", color=BLUE)
    if not targets:
        e.description = "You have no VPS yet. Use `/buy`."
    for c, v in list(targets.items())[:10]:
        e.add_field(name=f"`{c}` • {v.get('plan', '?')}",
                    value=f"**{_port_share_ip(v)}**\n{ports_text(v)}", inline=False)
    e.set_footer(text=f"{BOT_NAME} • One shared IPv4, many ports")
    await interaction.followup.send(embed=e, ephemeral=True)


@tree.command(name="list", description="List your VPS")
async def list_vps(interaction: discord.Interaction):
    db = load()
    mine = {c: v for c, v in db["vps"].items() if v["owner"] == str(interaction.user.id)}
    if not mine:
        return await interaction.response.send_message("No VPS exists. Use `/buy`.", ephemeral=True)
    e = discord.Embed(title="📋 Your VPS Instances", color=BLUE)
    for c, v in mine.items():
        running = await vm_running(c)
        up = f"\n⏱️ Uptime: {fmt_uptime(await vm_uptime(c))}" if running else ""
        e.add_field(name=f"{v['plan']} • {v['node']}",
                    value=f"`{c}`\n{res_str(v) or ''}{up}\n⏳ {expiry_text(v)}", inline=False)
    e.set_footer(text=f"{BOT_NAME} • VPS Manager")
    await interaction.response.send_message(embed=e, ephemeral=True)


@tree.command(name="invites", description="View your or someone's invites + node list")
async def invites(interaction: discord.Interaction, user: discord.Member = None):
    user = user or interaction.user
    await interaction.response.send_message(embed=invites_embed(load(), user), ephemeral=True)


@tree.command(name="i", description="View your invites")
async def i_cmd(interaction: discord.Interaction, user: discord.Member = None):
    user = user or interaction.user
    await interaction.response.send_message(embed=invites_embed(load(), user), ephemeral=True)


@tree.command(name="plans", description="View available nodes and their invite plans")
async def plans(interaction: discord.Interaction):
    db = load()
    e = discord.Embed(title="📦 Available Nodes & Plans", color=BLUE)
    nodes = sorted_nodes(db)
    for idx, n in enumerate(nodes[:10], 1):
        e.add_field(name=f"{idx}. {node_label(n)}", value=tiers_numbered(node_tiers(n)), inline=False)
    if not nodes:
        e.description = "No node added yet. Use `/add_node`."
    e.set_footer(text=f"{BOT_NAME} • VPS Manager")
    await interaction.response.send_message(embed=e, ephemeral=True)


# =====================================================
#                    ADMIN COMMANDS
# =====================================================
@tree.command(name="admin_deploy", description="[Admin] Deploy a VPS for a user with custom RAM/CPU/Disk")
@app_commands.describe(
    ram="RAM, e.g. 512m, 2g, 8g",
    cpu="CPU cores, e.g. 0.5, 1, 4",
    disk="Disk, e.g. 10g, 100g",
    user="The user to give the VPS to",
    node="Which node (NODE1, NODE2...). If omitted, first node",
    send_link="DM the sshx link to the user right after deploy",
    ssh_access="True = also DM SSH IP/port/password (Termius). False = sshx only")
@app_commands.autocomplete(node=node_autocomplete)
@admin_only()
async def admin_deploy(interaction: discord.Interaction, ram: str, cpu: str, disk: str,
                       user: discord.Member, node: str = None, send_link: bool = True,
                       ssh_access: bool = False):
    plan, err = resolve_plan(load(), ram, cpu, disk, node)
    if err:
        return await interaction.response.send_message(err, ephemeral=True)
    plan["ssh"] = bool(ssh_access)
    await interaction.response.defer()
    await deploy_flow(interaction, user, plan, free=True, send_link=send_link, vouched=True)


@tree.command(name="admin_start", description="[Admin] Start any VPS")
@app_commands.autocomplete(container_id=cid_autocomplete)
@admin_only()
async def admin_start(interaction: discord.Interaction, container_id: str):
    v = load()["vps"].get(container_id)
    if not v:
        return await interaction.response.send_message("❌ Container not found.", ephemeral=True)
    await flow_start(interaction, container_id, v)


@tree.command(name="admin_stop", description="[Admin/Trial Staff] Stop any VPS")
@app_commands.autocomplete(container_id=cid_autocomplete)
@staff_only()
async def admin_stop(interaction: discord.Interaction, container_id: str):
    v = load()["vps"].get(container_id)
    if not v:
        return await interaction.response.send_message("❌ Container not found.", ephemeral=True)
    await flow_stop(interaction, container_id, v)


@tree.command(name="admin_regen_sshx", description="[Admin] Get a new sshx link for any VPS (sent to you in DM)")
@app_commands.autocomplete(container_id=cid_autocomplete)
@admin_only()
async def admin_regen_sshx(interaction: discord.Interaction, container_id: str):
    v = load()["vps"].get(container_id)
    if not v:
        return await interaction.response.send_message("❌ Container not found.", ephemeral=True)
    await flow_regen(interaction, container_id, v)


@tree.command(name="admin_delete", description="[Admin] Delete anyone's VPS")
@app_commands.autocomplete(container_id=cid_autocomplete)
@admin_only()
async def admin_delete(interaction: discord.Interaction, container_id: str):
    v = load()["vps"].get(container_id)
    if not v:
        return await interaction.response.send_message("❌ Container not found.", ephemeral=True)
    await flow_delete(interaction, container_id, v)


@tree.command(name="admin_list", description="[Admin/Trial Staff] View all VPS")
@staff_only()
async def admin_list(interaction: discord.Interaction):
    db = load()
    if not db["vps"]:
        return await interaction.response.send_message("No VPS exists.", ephemeral=True)
    lines = [f"• `{c}` — <@{v['owner']}> — {v['plan']} ({v.get('ram', '?')}/{v.get('cpus', '?')}cpu/{v.get('disk', '?')})"
             for c, v in db["vps"].items()]
    await interaction.response.send_message("\n".join(lines)[:1900], ephemeral=True)


@tree.command(name="add_invites", description="[Admin] Give invites to a user")
@admin_only()
async def add_invites(interaction: discord.Interaction, user: discord.Member, amount: int):
    db = load()
    k = str(user.id)
    db["invites"][k] = max(0, db["invites"].get(k, 0) + amount)
    save(db)
    await interaction.response.send_message(f"✅ {user.mention} now has {db['invites'][k]} invites.", ephemeral=True)


@tree.command(name="remove_invites", description="[Admin] Reduce a user's invites")
@admin_only()
async def remove_invites(interaction: discord.Interaction, user: discord.Member, amount: int):
    db = load()
    k = str(user.id)
    db["invites"][k] = max(0, db["invites"].get(k, 0) - amount)
    save(db)
    await interaction.response.send_message(f"✅ {user.mention} now has {db['invites'][k]} invites.", ephemeral=True)


# =====================================================
#                    NODE COMMANDS
# =====================================================
_PROBE = ("echo $(nproc); free -m | awk '/Mem:/{print $2}'; df -BG --output=size / | tail -1 | tr -d ' G'; "
          ". /etc/os-release 2>/dev/null; echo ${PRETTY_NAME:-unknown}; uname -m; id -u")

_DOCKER_INSTALL = (
    "command -v docker >/dev/null 2>&1 || { "
    "if ! command -v curl >/dev/null 2>&1; then "
    "if command -v apt-get >/dev/null 2>&1; then apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq curl ca-certificates; "
    "elif command -v dnf >/dev/null 2>&1; then dnf install -y curl; "
    "elif command -v yum >/dev/null 2>&1; then yum install -y curl; fi; fi; "
    "curl -fsSL https://get.docker.com | sh; }; "
    "(systemctl enable --now docker || service docker start) >/dev/null 2>&1; sleep 2; docker version >/dev/null 2>&1"
)


class NodeSetupError(Exception):
    pass


def _num(x):
    try:
        return int(float(str(x).strip()))
    except ValueError:
        return 0


async def _setup_ssh_node(p, node):
    """SSH connect -> server probe -> Docker check/install. Returns (conn, info, docker_version)."""
    try:
        conn = await _ssh_connect(node)
    except Exception as e:
        raise NodeSetupError(f"SSH connect failed: {e or type(e).__name__}")
    try:
        await p.show(20, "🔍 Checking server details...")
        rc, out = await _run_on(conn, None, ["bash", "-c", _PROBE], 30, None)
        lines = out.splitlines()[-6:]
        if rc != 0 or len(lines) < 6:
            raise NodeSetupError(f"Server probe failed:\n```{out[-500:]}```")
        info = {"cpu": max(1, _num(lines[0])), "ram_mb": _num(lines[1]), "disk_gb": _num(lines[2]),
                "os": lines[3][:60], "arch": lines[4]}
        node["sudo"] = _num(lines[5]) != 0
        if node["sudo"]:
            rc, _ = await _run_on(conn, None, ["sudo", "-n", "true"], 15, None)
            if rc != 0:
                raise NodeSetupError("User is not root and has no passwordless sudo. Add with the `root` user.")
        if VPS_ENGINE != "docker":
            await p.show(30, "🧱 Checking LXC...")
            lb = await _node_detect_lxc(node, conn)
            if lb:
                node["lxc"], node["lxc_bin"] = True, lb
                return conn, info, f"LXC ({lb})"
        await p.show(35, "🐳 Checking Docker...")
        ver_cmd = ["docker", "version", "--format", "{{.Server.Version}}"]
        rc, out = await _run_on(conn, node, ver_cmd, 30, None)
        if rc != 0:
            rc, out = await p.run(_run_on(conn, node, ["bash", "-c", _DOCKER_INSTALL], 900, None),
                                  40, "🐳 Installing Docker (may take 2-5 min)...", cap=85, step=3)
            if rc != 0:
                raise NodeSetupError(f"Docker install failed:\n```{out[-700:]}```")
            rc, out = await _run_on(conn, node, ver_cmd, 30, None)
            if rc != 0:
                raise NodeSetupError("Docker installed but daemon is not running (VPS lacks Docker support? "
                                     f"does not work on OpenVZ/LXC).\n```{out[-300:]}```")
        return conn, info, out.strip().splitlines()[-1][:20]
    except BaseException:
        conn.close()
        raise


def _local_info():
    mem = 0
    try:
        with open("/proc/meminfo") as f:
            mem = int(f.readline().split()[1]) // 1024
    except Exception:
        pass
    try:
        disk = shutil.disk_usage(BASE_DIR).total // 2 ** 30
    except Exception:
        disk = 0
    return {"cpu": os.cpu_count() or 1, "ram_mb": mem, "disk_gb": disk, "os": platform.platform()[:60],
            "arch": platform.machine()}


async def _node_alive(n):
    if n.get("type") != "ssh":
        return True
    rc, out = await node_exec(n, ["echo", "ok"], timeout=20)
    return rc == 0 and "ok" in out


async def _prewarm(nid):
    try:
        if _node_lxc(nid):
            await _lxc_ensure_base_image(None, nid)
        else:
            await _docker_ensure_base_image(None, nid)
    except Exception as ex:
        print("base image prewarm fail:", ex)


def _authorize_cmd(pub):
    """ONE line to paste in the node's sshx terminal: authorizes the bot key + makes sure sshd runs.
    Works as root or as a sudo user, installs openssh-server if missing."""
    return (
        'S=""; [ "$(id -u)" = 0 ] || S=sudo; '
        '$S mkdir -p /root/.ssh /run/sshd && $S chmod 700 /root/.ssh && '
        f"($S grep -qsF '{pub}' /root/.ssh/authorized_keys || echo '{pub}' | $S tee -a /root/.ssh/authorized_keys >/dev/null) && "
        '$S chmod 600 /root/.ssh/authorized_keys; '
        '(command -v sshd >/dev/null 2>&1 || [ -x /usr/sbin/sshd ] || '
        '$S sh -c "apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq openssh-server" >/dev/null 2>&1); '
        "$S sed -i 's/^#\\?PermitRootLogin.*/PermitRootLogin yes/' /etc/ssh/sshd_config 2>/dev/null; "
        '($S systemctl enable ssh >/dev/null 2>&1; $S systemctl restart ssh >/dev/null 2>&1 || '
        '$S systemctl restart sshd >/dev/null 2>&1 || $S service ssh restart >/dev/null 2>&1 || '
        '(pgrep -x sshd >/dev/null || $S /usr/sbin/sshd)); '
        'echo "DONE user=$(whoami) ip=$(hostname -I 2>/dev/null | cut -d\\" \\" -f1)"'
    ).replace('\\"', '"')


async def _pending_node(interaction, p, node, specs, label, sshx_link, reason):
    """SSH failed but an sshx link was given: save as pending, show the ONE command.
    The background watcher finishes the node automatically as soon as SSH works."""
    try:
        pub = _bot_keypair()[1]
    except Exception as ex:
        return await p.fail(f"Could not create the bot SSH key: {ex}")
    node = dict(node)
    node.pop("id", None)
    node.update({"plan": specs, "sshx_link": sshx_link, "pending": True, "fails": 0,
                 "added_by": str(interaction.user.id), "added": int(time.time())})
    if label:
        node["name"] = label
    db = load()
    key = (label or node["host"]).lower()
    db.setdefault("pending_nodes", {})[key] = node
    save(db)
    await p.show(40, "⏳ Waiting for you to run the command in the sshx terminal...")
    e = discord.Embed(
        title="⏳ Node saved - one paste left",
        description=("1️⃣ Open the sshx link\n"
                     "2️⃣ Paste the command from the message below (once)\n"
                     "3️⃣ Done - the bot connects **automatically** and DMs you. No other command needed.\n\n"
                     f"🔗 {sshx_link}\n"
                     f"⚠️ The sshx terminal must be the machine `{node['host']}` "
                     "(the command prints its IP so you can check)."),
        color=BLUE)
    e.add_field(name="🔑 Still not connecting?",
                value=f"`/node_connect {label or node['host']} password:<root password>`", inline=False)
    e.add_field(name="ℹ️ Why", value=f"`{reason[:300]}`", inline=False)
    e.set_footer(text=f"{BOT_NAME} • VPS Manager")
    try:
        await interaction.followup.send(content=f"```{_authorize_cmd(pub)}```", embed=e, ephemeral=True)
    except discord.HTTPException as ex:
        print("pending node message failed:", ex)
    _start_pending_watcher()


class _NullPanel:
    async def show(self, *a, **k):
        pass

    async def fail(self, *a, **k):
        pass

    async def run(self, coro, *a, **k):
        return await coro


class _Who:
    def __init__(self, uid):
        self.user = type("U", (), {"id": int(uid or 0)})()


async def _dm_admin(uid, embed):
    try:
        u = await bot.fetch_user(int(uid))
        await u.send(embed=embed)
    except Exception as ex:
        print("pending node DM failed:", ex)


_PENDING_LOCK = None
_PENDING_TASK = None


async def _pending_watch_once():
    """Try every pending node; finish the ones whose SSH now works."""
    global _PENDING_LOCK
    if _PENDING_LOCK is None:
        _PENDING_LOCK = asyncio.Lock()
    async with _PENDING_LOCK:
        for key, pn in list((load().get("pending_nodes") or {}).items()):
            if int(pn.get("fails", 0)) >= 3:
                continue
            node = dict(pn)
            node["id"] = "tmp"
            if not node.get("key") and not node.get("password"):
                node["key"] = _bot_keypair()[0]
            try:
                probe = await _ssh_connect(node)
                probe.close()
            except Exception:
                continue   # command not pasted yet
            try:
                conn, info, dockerv = await _setup_ssh_node(_NullPanel(), node)
            except Exception as ex:
                db = load()
                cur = (db.get("pending_nodes") or {}).get(key)
                if cur is not None:
                    cur["fails"] = int(cur.get("fails", 0)) + 1
                    save(db)
                    e = discord.Embed(title="❌ Node setup failed", color=RED,
                                      description=f"`{node['host']}`\n```{str(ex)[:900]}```\n"
                                                  f"Fix it, then run `/node_connect {key}`.")
                    await _dm_admin(pn.get("added_by"), e)
                continue
            db = load()
            if key not in (db.get("pending_nodes") or {}):   # finished/removed meanwhile
                conn.close()
                continue
            db["pending_nodes"].pop(key, None)
            saved = _register_node(db, node, pn.get("plan") or dict(NODE_DEFAULTS), pn.get("name"),
                                   conn, info, dockerv, _Who(pn.get("added_by")))
            e = discord.Embed(title="✅ Node connected automatically", color=GREEN,
                              description=(f"🆔 **{node_label(saved)}** (node #{saved['id']})\n"
                                           f"🌐 `{node['host']}:{node.get('port', 22)}` • user `{node.get('user', 'root')}`\n"
                                           f"🖥️ {info['cpu']} CPU • {info['ram_mb'] // 1024}GB RAM • {info['disk_gb']}GB disk • {info['os']}\n"
                                           f"🐳 Docker: {dockerv}\n\n🎁 Plans:\n{tiers_text(saved['tiers'])}"))
            e.set_footer(text=f"{BOT_NAME} • VPS Manager")
            await _dm_admin(pn.get("added_by"), e)


async def _pending_watch_loop():
    while True:
        try:
            await asyncio.sleep(15)
            if load().get("pending_nodes"):
                await _pending_watch_once()
        except asyncio.CancelledError:
            return
        except Exception as ex:
            print(f"pending watcher error: {ex}")


def _start_pending_watcher():
    global _PENDING_TASK
    if _PENDING_TASK and not _PENDING_TASK.done():
        return
    _PENDING_TASK = _bg(_pending_watch_loop())


@tree.command(name="add_node", description="[Admin/Owner] Add a node - just give the VPS IP and its sshx link")
@app_commands.describe(
    ip="VPS IP address (or 'local' to make this bot machine a node)",
    sshx="VPS sshx web link (https://sshx.io/s/...) - used to auto-connect",
    password="SSH password (optional - not needed if you give the sshx link)",
    username="SSH user (default root)",
    port="SSH port (default 22)",
    key_file="Private key file instead of password (optional)",
    name="Node name (optional, default NODE1, NODE2... in order of addition)")
@admin_only()
async def add_node(interaction: discord.Interaction, ip: str, sshx: str = None,
                   password: str = None, username: str = "root", port: int = 22,
                   key_file: discord.Attachment = None, name: str = None):
    # Defer FIRST: the public-IP lookup below can take >3s and Discord would drop the command.
    await interaction.response.defer(ephemeral=True)

    async def err(msg):
        await interaction.followup.send(msg, ephemeral=True)

    host = (ip or "").strip()
    is_local = host.lower() == "local"
    sshx = (sshx or "").strip()
    if sshx and not re.match(r"^https://sshx\.io/s/\S+", sshx):
        return await err("❌ Invalid sshx link (expected `https://sshx.io/s/...`).")
    # If the given IP is this bot machine's own public IP, treat it as local (no SSH needed).
    if not is_local and re.fullmatch(r"[0-9.]+", host):
        own_ip = await _public_ip()
        if own_ip and host == own_ip:
            is_local = True
            host = "local"
    username = (username or "root").strip()
    if not is_local:
        if not re.fullmatch(r"[A-Za-z0-9._:-]{1,253}", host):
            return await err("❌ Invalid host (provide an IP or domain).")
        if not 1 <= port <= 65535:
            return await err("❌ Port must be between 1-65535.")
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,32}", username):
            return await err("❌ Invalid username.")
        if not (password or key_file or sshx):
            return await err("❌ Provide the `sshx` link (or a `password` / `key_file`).")
    specs = dict(NODE_DEFAULTS)
    label = name.strip().upper()[:20] if name and name.strip() else None
    db = load()
    if label and any(node_label(n).lower() == label.lower() for n in db["nodes"].values()):
        return await err(f"❌ A node named `{label}` already exists.")
    for n in db["nodes"].values():
        if is_local and n.get("type") == "local":
            return await err("❌ This bot machine is already a node.")
        if (not is_local and n.get("type") == "ssh" and n["host"].lower() == host.lower()
                and int(n["port"]) == port and n["user"] == username):
            return await err(f"❌ This VPS is already added as {node_label(n)}.")

    p = Panel(interaction, "🔗 Adding Node", ephemeral=True)
    await p.show(5, f"🔌 Connecting to `{host}`...")
    conn = None
    node = {"type": "ssh", "host": host, "port": port, "user": username, "id": "tmp"}
    try:
        if is_local:
            node = {"type": "local", "host": "local", "port": 0, "user": "bot"}
            info = _local_info()
            if LXC_LOCAL_BIN:
                dockerv = f"LXC ({LXC_LOCAL_BIN})"
            elif USE_DOCKER:
                rc, out = await sh("docker", "version", "--format", "{{.Server.Version}}")
                if rc != 0:
                    raise NodeSetupError(f"Docker daemon is not running:\n```{out[-300:]}```")
                dockerv = out.strip().splitlines()[-1][:20]
            else:
                dockerv = "local mode (no Docker)"
        else:
            if key_file:
                if key_file.size > 32768:
                    raise NodeSetupError("Key file is too large.")
                node["key"] = (await key_file.read()).decode("utf-8", "ignore")
            elif password:
                node["password"] = password
            else:
                node["key"] = _bot_keypair()[0]   # bot's own key (auto-connect)
            if sshx:
                node["sshx_link"] = sshx
            conn, info, dockerv = await _setup_ssh_node(p, node)
    except NodeSetupError as e:
        if sshx and not password and not key_file:
            return await _pending_node(interaction, p, node, specs, label, sshx, str(e))
        return await p.fail(str(e))
    except Exception as e:
        if sshx and not password and not key_file:
            return await _pending_node(interaction, p, node, specs, label, sshx,
                                       f"{e or type(e).__name__}")
        return await p.fail(f"Node add failed: {e or type(e).__name__}")

    await p.show(90, "💾 Saving node...")
    db = load()   # this was a long task, re-read the DB
    node = _register_node(db, node, specs, label, conn, info, dockerv, interaction)
    seq = node["id"]

    note = (f"🆔 **{node_label(node)}** (node #{seq})\n"
            f"🌍 `{host}{'' if is_local else f':{port}'}` • user `{node['user']}`\n"
            f"🖥️ {info['cpu']} CPU • {info['ram_mb'] // 1024}GB RAM • {info['disk_gb']}GB disk • {info['os']}\n"
            f"🐳 Docker: {dockerv}\n"
            f"🎁 Plans:\n{tiers_text(node['tiers'])}\n"
            f"This node will now appear in `/claim`, `/buy`, `/plans` and `/invites` in order.")
    await p.show(100, "✅ Node connected!", color=GREEN, note=note)


async def pending_autocomplete(interaction: discord.Interaction, current: str):
    pend = load().get("pending_nodes") or {}
    return [app_commands.Choice(name=f"{k} ({v.get('host', '?')})"[:100], value=k)
            for k, v in pend.items() if current.lower() in k.lower()][:25]


@tree.command(name="node_connect", description="[Admin] Finish connecting a pending node (optionally with a password)")
@app_commands.describe(name="Node name or IP you used in /add_node",
                       password="Root password (optional - use if the SSH key did not work)",
                       port="SSH port (default 22)")
@app_commands.autocomplete(name=pending_autocomplete)
@admin_only()
async def node_connect(interaction: discord.Interaction, name: str, password: str = None,
                       port: int = None):
    db = load()
    pend = db.get("pending_nodes", {})
    key = None
    for k, pn in pend.items():
        if name.strip().lower() in (k.lower(), pn.get("host", "").lower(), (pn.get("name") or "").lower()):
            key = k
            break
    if not key:
        return await interaction.response.send_message(
            "❌ No pending node found with that name/IP. Use `/add_node` first.", ephemeral=True)
    node = dict(pend[key])
    node["id"] = "tmp"
    node.pop("fails", None)
    if port:
        node["port"] = port
    if password:
        node.pop("key", None)
        node["password"] = password
    elif not node.get("key"):
        node["key"] = _bot_keypair()[0]
    await interaction.response.defer(ephemeral=True)
    p = Panel(interaction, "🔗 Connecting Pending Node", ephemeral=True)
    await p.show(10, f"🔌 Connecting to `{node['host']}`...")
    try:
        conn, info, dockerv = await _setup_ssh_node(p, node)
    except NodeSetupError as e:
        return await p.fail(str(e))
    except Exception as e:
        return await p.fail(f"Node connect failed: {e or type(e).__name__}")

    await p.show(90, "💾 Saving node...")
    db = load()
    db.get("pending_nodes", {}).pop(key, None)
    saved = _register_node(db, node, node["plan"], node.get("name"), conn, info, dockerv, interaction)
    specs = saved["plan"]
    note = (f"🆔 **{node_label(saved)}** (node #{saved['id']})\n"
            f"🌐 `{node['host']}:{node['port']}` • user `{node['user']}`\n"
            f"🖥️ {info['cpu']} CPU • {info['ram_mb'] // 1024}GB RAM • {info['disk_gb']}GB disk • {info['os']}\n"
            f"🐳 Docker: {dockerv}\n"
            f"🎁 Per VPS: `{specs['ram']} RAM` • `{specs['cpus']} CPU` • `{specs['disk']}` • {specs['invites']} invites\n"
            f"This node now appears in `/claim`, `/buy`, `/plans` and `/invites`.")
    await p.show(100, "✅ Node connected!", color=GREEN, note=note)


@tree.command(name="nodes", description="[Admin] All nodes and their status")
@admin_only()
async def nodes_cmd(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    db = load()
    ns = sorted_nodes(db)
    if not ns:
        return await interaction.followup.send("No node exists. Use `/add_node`.", ephemeral=True)
    alive = await asyncio.gather(*(_node_alive(n) for n in ns[:25]))
    pteros = await asyncio.gather(*(_ptero_status(n["id"]) for n in ns[:25]))
    e = discord.Embed(title="🌐 Nodes", color=BLUE)
    for idx, (n, ok, pt) in enumerate(zip(ns, alive, pteros), 1):
        p = node_plan(n)
        count = sum(1 for v in db["vps"].values() if str(v.get("node_id")) == n["id"])
        where = "this machine (local)" if n.get("type") == "local" else f"{n['host']}:{n['port']} • {n['user']}"
        if n.get("sshx_link"):
            where += f"\n🔗 {n['sshx_link']}"
        if pt["present"]:
            where += f"\n🛡️ Pterodactyl node (wings {'running' if pt['wings_service'] else 'installed'}, {pt['containers']} servers) - protected"
        eng = "LXC" if _node_lxc(n["id"]) else "Docker"
        e.add_field(name=f"{idx}. {p['node']} {'🟢' if ok else '🔴'}",
                    value=f"`{where}`\nVPS: **{count}** • {len(p['tiers'])} plans (2-{p['max_invites']} invites) • 🧱 {eng}",
                    inline=False)
    e.set_footer(text=f"{BOT_NAME} • VPS Manager")
    await interaction.followup.send(embed=e, ephemeral=True)


@tree.command(name="ptero", description="[Admin] Check if a node is a Pterodactyl node (Wings) and confirm it is protected")
@app_commands.describe(node="Node (NODE1, NODE2...) - blank = all nodes")
@app_commands.autocomplete(node=node_autocomplete)
@admin_only()
async def ptero(interaction: discord.Interaction, node: str = None):
    await interaction.response.defer(ephemeral=True)
    db = load()
    ns = [find_node(db, node)] if node else sorted_nodes(db)
    ns = [n for n in ns if n]
    if not ns:
        return await interaction.followup.send("❌ Node not found.", ephemeral=True)
    e = discord.Embed(title="🛡️ Pterodactyl / Wings Check", color=BLUE)
    for n in ns[:10]:
        pt = await _ptero_status(n["id"])
        if pt["present"]:
            val = (f"✅ Pterodactyl node detected\n"
                   f"Wings service: {'running' if pt['wings_service'] else 'installed (not running)'}\n"
                   f"Config dir: {'yes' if pt['wings_dir'] else 'no'}\n"
                   f"Servers (containers): {pt['containers']}\n"
                   f"🔒 Bot will NOT touch Wings or its servers.")
        else:
            val = "No Pterodactyl node found on this host."
        e.add_field(name=node_label(n), value=val, inline=False)
    e.add_field(name="ℹ️ How protection works",
                value=("The bot only ever starts/stops/deletes containers it created "
                       "(label `sarthak.vps=1`). It never runs `docker prune`, never edits "
                       "`/etc/docker/daemon.json`, and never restarts the Docker daemon."),
                inline=False)
    e.set_footer(text=f"{BOT_NAME} • VPS Manager")
    await interaction.followup.send(embed=e, ephemeral=True)


@tree.command(name="edit_node", description="[Admin] Change node VPS specs / invites / name")
@app_commands.describe(node="Node (NODE1, NODE2...)", ram="New RAM", cpus="New CPU", disk="New disk",
                       invites="New required invites", name="New name")
@app_commands.autocomplete(node=node_autocomplete)
@admin_only()
async def edit_node(interaction: discord.Interaction, node: str, ram: str = None, cpus: str = None,
                    disk: str = None, invites: int = None, name: str = None):
    db = load()
    n = find_node(db, node)
    if n is None:
        return await interaction.response.send_message("❌ Node not found.", ephemeral=True)
    try:
        plan = dict(n.get("plan", {}))
        if ram:
            plan["ram"] = parse_size(ram, "RAM")
        if cpus:
            plan["cpus"] = parse_cpus(cpus)
        if disk:
            plan["disk"] = parse_size(disk, "Disk", units="mgt")
        if invites is not None:
            plan["invites"] = max(0, invites)
    except ValueError as e:
        return await interaction.response.send_message(f"❌ {e}", ephemeral=True)
    if name and name.strip():
        new = name.strip().upper()[:20]
        if any(node_label(o).lower() == new.lower() and o["id"] != n["id"] for o in db["nodes"].values()):
            return await interaction.response.send_message(f"❌ The name `{new}` is already in use.", ephemeral=True)
        n["name"] = new
    n["plan"] = plan
    save(db)
    await interaction.response.send_message(f"✅ {node_label(n)} updated.", ephemeral=True)


@tree.command(name="edit_tier", description="[Admin] Edit a node's invite plan (RAM / CPU / disk / invites)")
@app_commands.describe(
    node="Node (NODE1, NODE2...)",
    tier="Tier number (1-5). See /plans for the list.",
    invites="New invites required for this tier",
    ram="New RAM (e.g. 8g)",
    cpus="New CPU count (e.g. 2)",
    disk="New disk (e.g. 50g)")
@app_commands.autocomplete(node=node_autocomplete)
@admin_only()
async def edit_tier(interaction: discord.Interaction, node: str, tier: int,
                    invites: int = None, ram: str = None, cpus: str = None, disk: str = None):
    db = load()
    n = find_node(db, node)
    if n is None:
        return await interaction.response.send_message("❌ Node not found.", ephemeral=True)
    tiers = node_tiers(n)
    if not 1 <= tier <= len(tiers):
        return await interaction.response.send_message(
            f"❌ Tier must be between 1 and {len(tiers)}. See `/plans`.", ephemeral=True)
    t = tiers[tier - 1]
    try:
        if ram:
            t["ram"] = parse_size(ram, "RAM")
        if cpus:
            t["cpus"] = parse_cpus(cpus)
        if disk:
            t["disk"] = parse_size(disk, "Disk", units="mgt")
        if invites is not None:
            t["invites"] = max(0, invites)
    except ValueError as e:
        return await interaction.response.send_message(f"❌ {e}", ephemeral=True)
    n["tiers"] = tiers
    save(db)
    e = discord.Embed(title=f"✅ {node_label(n)} — plan updated", color=GREEN,
                      description=tiers_numbered(tiers))
    e.set_footer(text=f"{BOT_NAME} • VPS Manager")
    await interaction.response.send_message(embed=e, ephemeral=True)


@tree.command(name="add_plan", description="[Admin] Add a new invite plan tier to a node (or ALL nodes)")
@app_commands.describe(
    node="Node (NODE1, NODE2...) or ALL to add the plan to every node",
    invites="Invites required to claim this plan (e.g. 12)",
    ram="RAM for this plan (e.g. 4g, 512m)",
    cpus="CPU cores for this plan (e.g. 2)",
    disk="Disk for this plan (e.g. 40g)",
    replace="If a tier with the same invite count exists, overwrite it")
@app_commands.autocomplete(node=node_autocomplete)
@admin_only()
async def add_plan(interaction: discord.Interaction, node: str, invites: int,
                   ram: str = "4g", cpus: str = "2", disk: str = "20g", replace: bool = True):
    db = load()
    if invites < 0:
        return await interaction.response.send_message("❌ Invites cannot be negative.", ephemeral=True)
    try:
        new = {"invites": int(invites), "ram": parse_size(ram, "RAM"),
               "cpus": parse_cpus(cpus), "disk": parse_size(disk, "Disk", units="mgt")}
    except ValueError as e:
        return await interaction.response.send_message(f"❌ {e}", ephemeral=True)

    if node.strip().upper() == "ALL":
        targets = sorted_nodes(db)
    else:
        n = find_node(db, node)
        targets = [n] if n else []
    if not targets:
        return await interaction.response.send_message("❌ Node not found. Use `/nodes` to see them.", ephemeral=True)

    added, replaced = [], []
    for n in targets:
        tiers = node_tiers(n)
        hit = next((t for t in tiers if int(t.get("invites", -1)) == new["invites"]), None)
        if hit is not None:
            if not replace:
                continue
            hit.update({"ram": new["ram"], "cpus": new["cpus"], "disk": new["disk"]})
            replaced.append(node_label(n))
        else:
            tiers.append(dict(new))
            added.append(node_label(n))
        n["tiers"] = _sort_tiers(tiers)
    save(db)

    e = discord.Embed(title="✅ Plan added", color=GREEN)
    e.add_field(name="New plan",
                value=f"🔓 {new['invites']} invites → {new['ram']} RAM · {new['cpus']} CPU · {new['disk']} disk",
                inline=False)
    if added:
        e.add_field(name="Added to", value=", ".join(added), inline=False)
    if replaced:
        e.add_field(name="Overwritten on", value=", ".join(replaced), inline=False)
    if not added and not replaced:
        e.description = "⚠️ A tier with that invite count already exists (use `replace:True`)."
        e.color = RED
    else:
        e.add_field(name="Tier numbers", value="Use `/plans` to see the new numbering.", inline=False)
    e.set_footer(text=f"{BOT_NAME} • VPS Manager")
    await interaction.response.send_message(embed=e, ephemeral=True)


@tree.command(name="remove_plan", description="[Admin] Remove an invite plan tier from a node")
@app_commands.describe(node="Node (NODE1, NODE2...)", tier="Tier number to remove (see /plans)")
@app_commands.autocomplete(node=node_autocomplete)
@admin_only()
async def remove_plan(interaction: discord.Interaction, node: str, tier: int):
    db = load()
    n = find_node(db, node)
    if n is None:
        return await interaction.response.send_message("❌ Node not found.", ephemeral=True)
    tiers = node_tiers(n)
    if len(tiers) <= 1:
        return await interaction.response.send_message(
            "❌ A node needs at least one plan. Use `/edit_tier` to change it instead.", ephemeral=True)
    if not 1 <= tier <= len(tiers):
        return await interaction.response.send_message(
            f"❌ Tier must be between 1 and {len(tiers)}.\n\n{tiers_numbered(tiers)}", ephemeral=True)
    removed = tiers.pop(tier - 1)
    n["tiers"] = tiers
    save(db)
    e = discord.Embed(title=f"🗑️ {node_label(n)} — plan removed", color=RED,
                      description=f"Removed: 🔓 {removed['invites']} invites → {removed['ram']} RAM · "
                                  f"{removed['cpus']} CPU · {removed['disk']} disk\n\n**Remaining:**\n"
                                  + tiers_numbered(tiers))
    e.set_footer(text=f"{BOT_NAME} • VPS Manager")
    await interaction.response.send_message(embed=e, ephemeral=True)


@tree.command(name="remove_node", description="[Admin] Remove a node")
@app_commands.describe(node="Node (NODE1, NODE2...)", force="Also remove this node's VPS records from DB (containers stay on server)")
@app_commands.autocomplete(node=node_autocomplete)
@admin_only()
async def remove_node(interaction: discord.Interaction, node: str, force: bool = False):
    db = load()
    n = find_node(db, node)
    if n is None:
        return await interaction.response.send_message("❌ Node not found.", ephemeral=True)
    on_it = [c for c, v in db["vps"].items() if str(v.get("node_id")) == n["id"]]
    if on_it and not force:
        return await interaction.response.send_message(
            f"❌ {node_label(n)} has {len(on_it)} VPS. Delete them first or pass `force: True`.", ephemeral=True)
    for c in on_it:
        db["vps"].pop(c, None)
    db["nodes"].pop(n["id"], None)
    save(db)
    _close_conn(n["id"])
    _bg(_refresh_presence(force=True))
    await interaction.response.send_message(f"🗑️ {node_label(n)} removed.", ephemeral=True)


# =====================================================
#                    OWNER COMMANDS
# =====================================================
@tree.command(name="add_admin", description="[Owner] Make someone a bot admin")
@owner_only()
async def add_admin(interaction: discord.Interaction, user: discord.Member):
    db = load()
    if str(user.id) in db["admins"]:
        return await interaction.response.send_message("This user is already an admin.", ephemeral=True)
    db["admins"].append(str(user.id))
    save(db)
    await interaction.response.send_message(f"✅ {user.mention} is now a bot admin.", ephemeral=True)


@tree.command(name="remove_admin", description="[Owner] Remove a bot admin")
@owner_only()
async def remove_admin(interaction: discord.Interaction, user: discord.Member):
    db = load()
    if str(user.id) not in db["admins"]:
        return await interaction.response.send_message("This user is not an admin.", ephemeral=True)
    db["admins"].remove(str(user.id))
    save(db)
    await interaction.response.send_message(f"✅ {user.mention} is no longer an admin.", ephemeral=True)


@tree.command(name="list_admins", description="[Owner] View all bot admins")
@owner_only()
async def list_admins(interaction: discord.Interaction):
    db = load()
    owners = "\n".join(f"👑 <@{i}>" for i in OWNER_IDS) or "—"
    admins = "\n".join(f"🛡️ <@{i}>" for i in db["admins"]) or "No extra admins."
    await interaction.response.send_message(f"**Owners**\n{owners}\n\n**Admins**\n{admins}", ephemeral=True)


@tree.command(name="owner_stats", description="[Owner] Overall bot stats")
@owner_only()
async def owner_stats(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    db = load()
    running_n = await vm_running_count(list(db["vps"].keys()))
    users = len({v["owner"] for v in db["vps"].values()})
    e = discord.Embed(title="📈 Owner Stats", color=PURPLE)
    e.add_field(name="Total VPS", value=str(len(db["vps"])))
    e.add_field(name="Running", value=str(running_n))
    e.add_field(name="Users with VPS", value=str(users))
    e.add_field(name="Nodes", value=str(len(db["nodes"])))
    e.add_field(name="Admins", value=str(len(db["admins"])))
    e.add_field(name="Backend", value="Docker" if USE_DOCKER else "Local")
    e.set_footer(text=f"{BOT_NAME} • VPS Manager")
    await interaction.followup.send(embed=e, ephemeral=True)


@tree.command(name="delete_user_vps", description="[Owner] Delete all of a user's VPS")
@owner_only()
async def delete_user_vps(interaction: discord.Interaction, user: discord.Member):
    await interaction.response.defer(ephemeral=True)
    db = load()
    ids = [c for c, v in db["vps"].items() if v["owner"] == str(user.id)]
    for c in ids:
        await vm_rm(c)
        db["vps"].pop(c, None)
    save(db)
    _bg(_refresh_presence(force=True))
    await interaction.followup.send(f"🗑️ Deleted {len(ids)} VPS for {user.mention}.", ephemeral=True)


@tree.command(name="stop_all", description="[Owner] Stop all VPS")
@owner_only()
async def stop_all(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    ids = list(load()["vps"].keys())
    for c in ids:
        await vm_stop(c)
    await interaction.followup.send(f"🛑 Stopped {len(ids)} VPS.", ephemeral=True)


@tree.command(name="reset_invites", description="[Owner] Reset a user's invites to 0")
@owner_only()
async def reset_invites(interaction: discord.Interaction, user: discord.Member):
    db = load()
    db["invites"][str(user.id)] = 0
    save(db)
    await interaction.response.send_message(f"✅ {user.mention}'s invites reset.", ephemeral=True)


# =====================================================
#                       HELP
# =====================================================
# =====================================================
#        EXPIRY  /  RENEW  /  UPGRADE  /  EXTRAS
# =====================================================
def is_expired(v):
    e = v.get("expires_at")
    return bool(e) and time.time() > int(e)


def expiry_text(v):
    e = v.get("expires_at")
    if not e:
        return "♾️ Never expires"
    e = int(e)
    if time.time() > e:
        return f"⛔ Expired <t:{e}:R> - `/renew` before <t:{e + EXPIRE_GRACE_DAYS * 86400}:R> or it is deleted"
    return f"<t:{e}:R> (<t:{e}:f>)"


async def check_active(interaction, v, cid):
    """False (and an ephemeral error) if the VPS is expired."""
    if is_expired(v):
        gone = int(v["expires_at"]) + EXPIRE_GRACE_DAYS * 86400
        await interaction.response.send_message(
            f"⛔ This VPS has expired. Use `/renew {cid}` before <t:{gone}:R>, otherwise it will be deleted.",
            ephemeral=True)
        return False
    return True


def _vps_node(db, v):
    return find_node(db, v.get("node_id")) or find_node(db, v.get("node"))


def _tier_invites_of(db, v):
    """Invites 'paid' for this VPS. Old records without the field are matched by their specs."""
    if v.get("tier_invites") is not None:
        return int(v["tier_invites"])
    n = _vps_node(db, v)
    if n:
        for t in node_tiers(n):
            if (str(t["ram"]).lower(), str(t["cpus"]), str(t["disk"]).lower()) == \
               (str(v.get("ram")).lower(), str(v.get("cpus")), str(v.get("disk")).lower()):
                return int(t["invites"])
    return 0


@tree.command(name="renew", description="Renew your VPS using your invites")
@app_commands.describe(container_id="Container ID")
@app_commands.autocomplete(container_id=cid_autocomplete)
async def renew(interaction: discord.Interaction, container_id: str):
    v = await check_owner(interaction, container_id)
    if v is None:
        return
    db = load()                      # everything below is sync -> no double-click race
    v = db["vps"][container_id]
    if not v.get("expires_at"):
        return await interaction.response.send_message("♾️ This VPS never expires - no renew needed.", ephemeral=True)
    uid = str(interaction.user.id)
    free = is_admin(interaction) and v["owner"] != uid     # an admin renewing someone else's VPS is free
    have = db["invites"].get(uid, 0)
    if not free and have < RENEW_COST:
        return await interaction.response.send_message(
            f"❌ `/renew` costs **{RENEW_COST} invites**, you have **{have}**. Invite {RENEW_COST - have} more member(s) "
            f"and try again.", ephemeral=True)
    now = int(time.time())
    cap = now + RENEW_MAX_DAYS * 86400
    cur = int(v["expires_at"])
    if cur >= cap:
        return await interaction.response.send_message(
            f"✅ Already renewed to the maximum ({RENEW_MAX_DAYS} days ahead). Come back later.", ephemeral=True)
    was_expired = now > cur
    new = min(max(now, cur) + RENEW_DAYS * 86400, cap)
    if not free:
        db["invites"][uid] = have - RENEW_COST
    v["expires_at"] = new
    v.pop("warned", None)
    v.pop("expired_notified", None)
    save(db)
    e = discord.Embed(title="🔁 VPS Renewed", color=GREEN,
                      description=f"📦 `{container_id}` • {v['plan']}\n⏳ New expiry: <t:{new}:R> (<t:{new}:f>)")
    e.add_field(name="📨 Invites used", value="0 (admin)" if free else str(RENEW_COST))
    e.add_field(name="📨 Invites left", value=str(have if free else have - RENEW_COST))
    if was_expired:
        e.add_field(name="▶️ Next", value=f"Your VPS was stopped. Use `/start {container_id}`.", inline=False)
    e.set_footer(text=f"{BOT_NAME} • VPS Manager")
    await interaction.response.send_message(embed=e)


_UPGRADING = set()


async def _apply_upgrade(cid, v, tier):
    """Live-resize RAM/CPU of the container. Returns an error string or None."""
    nid = v.get("node_id")
    if v.get("engine") == "lxc":
        return await _lxc_resize(cid, v, tier)
    if not _docker_on(nid):
        return None                      # local mode: RAM/CPU/disk are only labels
    if await _ptero_container(nid, cid):
        return "This container is Pterodactyl-protected."
    rc, out = await dsh(nid, "docker", "update", "--memory", tier["ram"], "--memory-swap", tier["ram"],
                        "--cpus", _cpu_cap(tier["cpus"], nid), cid)
    if rc != 0:
        return f"docker update failed: {out[-300:]}"
    new = dict(v)
    new.update(ram=tier["ram"], cpus=tier["cpus"], disk=tier["disk"])
    await _fake_proc_args(cid, new, nid)   # rewrite fake free/nproc/df files (they are bind-mounted live)
    if v.get("started_at"):
        await _write_uptime(cid, nid, int(time.time()) - int(v["started_at"]))
    return None


class UpgradeSelect(discord.ui.Select):
    def __init__(self, cid, owner_id, options_data, cur):
        self.cid, self.owner_id, self.cur = cid, owner_id, cur
        opts = [discord.SelectOption(
            label=f"{t['invites']} invites • {_nice_size(t['ram'])} RAM • {t['cpus']} CPU • {_nice_size(t['disk'])}"[:100],
            value=str(i), description=f"Costs {t['invites'] - cur} invites"[:100]) for i, t in options_data]
        super().__init__(placeholder="Choose your new plan", options=opts[:25])

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.owner_id:
            return await interaction.response.send_message("❌ This panel is not yours.", ephemeral=True)
        cid = self.cid
        if cid in _UPGRADING:
            return await interaction.response.send_message("⏳ This upgrade is already running.", ephemeral=True)
        db = load()
        v = db["vps"].get(cid)
        if not v:
            return await interaction.response.send_message("❌ VPS not found.", ephemeral=True)
        if is_expired(v):
            return await interaction.response.send_message("⛔ Renew the VPS first (`/renew`).", ephemeral=True)
        node = _vps_node(db, v)
        tiers = node_tiers(node) if node else []
        idx = int(self.values[0])
        if idx >= len(tiers):
            return await interaction.response.send_message("❌ That plan no longer exists. Run `/upgrade` again.", ephemeral=True)
        tier = tiers[idx]
        cur = _tier_invites_of(db, v)
        cost = int(tier["invites"]) - cur
        uid = str(interaction.user.id)
        free = is_admin(interaction) and v["owner"] != uid
        have = db["invites"].get(uid, 0)
        if cost <= 0:
            return await interaction.response.send_message("❌ That is not an upgrade.", ephemeral=True)
        if not free and have < cost:
            return await interaction.response.send_message(
                f"❌ This upgrade costs **{cost} invites**, you have **{have}**.", ephemeral=True)
        _UPGRADING.add(cid)
        try:
            await interaction.response.defer()
            p = Panel(interaction, "⬆️ Upgrading VPS", cid, v)
            await p.show(20, f"⚙️ Applying **{_nice_size(tier['ram'])} RAM • {tier['cpus']} CPU**...")
            err = await p.run(_apply_upgrade(cid, v, tier), 30, "🔧 Resizing container (no restart needed)...", cap=85, step=10)
            if err:
                return await p.fail(f"Upgrade failed - nothing was charged:\n```{err}```")
            db = load()                                   # re-read after the await
            v = db["vps"].get(cid)
            if not v:
                return await p.fail("VPS was deleted during the upgrade.")
            if not free:
                db["invites"][uid] = max(0, db["invites"].get(uid, 0) - cost)
            node_name = node_label(node) if node else v.get("node", "")
            v.update(ram=tier["ram"], cpus=tier["cpus"], disk=tier["disk"], tier_invites=int(tier["invites"]),
                     plan=f"{node_name} \u2022 {tier['invites']} invites")
            save(db)
            p.v = v
            note = f"📨 Invites used: **{0 if free else cost}** • left: **{db['invites'].get(uid, 0)}**"
            if v.get("engine") != "lxc" and _docker_on(v.get("node_id")) and "label" not in str(v.get("note", "")).lower():
                note += "\n💽 RAM/CPU are live now. The real disk quota changes at the next `/rebuild` (df already shows the new size)."
            await p.show(100, "✅ VPS Upgraded Successfully!", color=GREEN, done=True, note=note)
        finally:
            _UPGRADING.discard(cid)


class UpgradeView(discord.ui.View):
    def __init__(self, cid, owner_id, options_data, cur):
        super().__init__(timeout=180)
        self.add_item(UpgradeSelect(cid, owner_id, options_data, cur))


@tree.command(name="upgrade", description="Upgrade your VPS to a bigger plan using invites")
@app_commands.describe(container_id="Container ID")
@app_commands.autocomplete(container_id=cid_autocomplete)
async def upgrade(interaction: discord.Interaction, container_id: str):
    v = await check_owner(interaction, container_id)
    if v is None:
        return
    if not await check_active(interaction, v, container_id):
        return
    db = load()
    node = _vps_node(db, v)
    if node is None:
        return await interaction.response.send_message("❌ This VPS's node no longer exists.", ephemeral=True)
    cur = _tier_invites_of(db, v)
    opts = [(i, t) for i, t in enumerate(node_tiers(node)) if int(t["invites"]) > cur]
    have = db["invites"].get(str(interaction.user.id), 0)
    if not opts:
        return await interaction.response.send_message("🏆 This VPS is already on the top plan.", ephemeral=True)
    lines = []
    for _, t in opts:
        cost = int(t["invites"]) - cur
        lines.append(f"{'✅' if have >= cost else '🔒'} **+{cost} invites** → {_nice_size(t['ram'])} RAM · "
                     f"{t['cpus']} CPU · {_nice_size(t['disk'])} disk")
    e = discord.Embed(title="⬆️ Upgrade VPS", color=PURPLE,
                      description=f"📦 `{container_id}` • now: {res_str(v) or v['plan']}\n"
                                  f"📨 Your invites: **{have}**\n"
                                  f"You only pay the **difference** to the new plan. RAM/CPU change instantly, "
                                  f"data is kept, no restart.")
    e.add_field(name="Available upgrades", value="\n".join(lines)[:1024], inline=False)
    e.set_footer(text=f"{BOT_NAME} • VPS Manager")
    await interaction.response.send_message(embed=e, view=UpgradeView(container_id, interaction.user.id, opts, cur),
                                            ephemeral=True)


@tree.command(name="extend", description="[Admin] Add days to a VPS (also gives an expiry to old VPS)")
@app_commands.describe(container_id="Container ID", days="Days to add (1-365)")
@app_commands.autocomplete(container_id=cid_autocomplete)
@admin_only()
async def extend(interaction: discord.Interaction, container_id: str,
                 days: app_commands.Range[int, 1, 365] = 30):
    db = load()
    v = db["vps"].get(container_id)
    if not v:
        return await interaction.response.send_message("❌ VPS not found.", ephemeral=True)
    base = max(int(time.time()), int(v.get("expires_at") or 0))
    v["expires_at"] = base + days * 86400
    v.pop("warned", None)
    v.pop("expired_notified", None)
    save(db)
    await interaction.response.send_message(
        f"✅ `{container_id}` extended by **{days} days** → expires <t:{v['expires_at']}:R>.", ephemeral=True)


@tree.command(name="leaderboard", description="Top inviters (current invites)")
async def leaderboard(interaction: discord.Interaction):
    db = load()
    top = sorted(((int(c), u) for u, c in db["invites"].items() if int(c) > 0), reverse=True)[:10]
    if not top:
        return await interaction.response.send_message("📭 Nobody has invites yet.", ephemeral=True)
    medals = ["🥇", "🥈", "🥉"]
    lines = [f"{medals[i] if i < 3 else f'`{i + 1}.`'} <@{u}> — **{c}** invites" for i, (c, u) in enumerate(top)]
    e = discord.Embed(title="🏆 Invite Leaderboard", description="\n".join(lines), color=GOLD)
    e.set_footer(text=f"{BOT_NAME} • VPS Manager")
    await interaction.response.send_message(embed=e)


@tree.command(name="botinfo", description="Bot status: ping, uptime, VPS and node counts")
async def botinfo(interaction: discord.Interaction):
    db = load()
    total, running = _vps_counts()
    e = discord.Embed(title=f"🤖 {BOT_NAME}", color=BLUE)
    e.add_field(name="🏓 Ping", value=f"{round(bot.latency * 1000)} ms")
    e.add_field(name="⏱️ Bot uptime", value=fmt_uptime(time.time() - _BOT_STARTED))
    e.add_field(name="📦 VPS", value=f"{total} created • {running} running")
    e.add_field(name="🌐 Nodes", value=str(len(db["nodes"])))
    e.add_field(name="🧱 Backend", value=f"LXC ({LXC_LOCAL_BIN})" if LXC_LOCAL_BIN else ("Docker" if USE_DOCKER else "Local"))
    e.add_field(name="⏳ Rules", value=f"{RENEW_DAYS}d per claim/renew • renew = {RENEW_COST} invites", inline=False)
    e.set_footer(text=f"{BOT_NAME} • VPS Manager")
    await interaction.response.send_message(embed=e, ephemeral=True)


# ---------- expiry sweeper ----------
async def _expiry_sweep():
    now = int(time.time())
    for cid, v in list((load().get("vps") or {}).items()):
        exp = v.get("expires_at")
        if not exp:
            continue
        exp = int(exp)
        gone = exp + EXPIRE_GRACE_DAYS * 86400
        owner = v.get("owner")
        if now > gone:
            try:
                await vm_rm(cid)
            except Exception as ex:
                print(f"expiry delete failed for {cid}: {ex}")
                continue
            db = load()
            db["vps"].pop(cid, None)
            save(db)
            _bg(_refresh_presence(force=True))
            await _dm_admin(owner, discord.Embed(
                title="🗑️ VPS deleted", color=RED,
                description=f"`{cid}` expired and was not renewed within {EXPIRE_GRACE_DAYS} days, so it was deleted."))
        elif now > exp:
            if not v.get("expired_notified"):
                try:
                    await vm_stop(cid)
                except Exception as ex:
                    print(f"expiry stop failed for {cid}: {ex}")
                db = load()
                if cid in db["vps"]:
                    db["vps"][cid]["expired_notified"] = True
                    save(db)
                await _dm_admin(owner, discord.Embed(
                    title="⛔ VPS expired", color=RED,
                    description=f"`{cid}` was stopped. Use `/renew {cid}` before <t:{gone}:R> or it will be deleted "
                                f"(renew costs {RENEW_COST} invites)."))
        elif exp - now < EXPIRE_WARN_DAYS * 86400 and not v.get("warned"):
            db = load()
            if cid in db["vps"]:
                db["vps"][cid]["warned"] = True
                save(db)
            await _dm_admin(owner, discord.Embed(
                title="⏳ VPS expires soon", color=GOLD,
                description=f"`{cid}` expires <t:{exp}:R>. Use `/renew {cid}` ({RENEW_COST} invites) to extend it."))


_EXPIRY_TASK = None


async def _expiry_loop():
    await asyncio.sleep(30)
    while True:
        try:
            await _expiry_sweep()
            await _trial_sweep()
            await asyncio.sleep(600)
        except asyncio.CancelledError:
            return
        except Exception as ex:
            print(f"expiry loop error: {ex}")
            await asyncio.sleep(600)


def _start_expiry_loop():
    global _EXPIRY_TASK
    if _EXPIRY_TASK and not _EXPIRY_TASK.done():
        return
    _EXPIRY_TASK = _bg(_expiry_loop())


# =====================================================
#                  TRIAL STAFF
# =====================================================
TRIAL_DEFAULT_DAYS = int(os.getenv("TRIAL_STAFF_DAYS", "7"))
TRIAL_CAN = ("`/admin_list` — see every VPS\n"
             "`/admin_stop` — stop a VPS (abuse / rule break)\n"
             "`/trial_status` — see when your trial ends")
TRIAL_CANNOT = "Deleting VPS, deploying, invites, nodes, or opening anyone's sshx/SSH."


async def _dm_user(uid, embed):
    """DM a user; True if delivered."""
    try:
        u = await bot.fetch_user(int(uid))
        await u.send(embed=embed)
        return True
    except Exception as ex:
        print(f"DM to {uid} failed: {ex}")
        return False


@tree.command(name="add_trial_staff", description="[Admin] Give someone Trial Staff (limited, temporary) - they get a DM")
@app_commands.describe(user="Member to put on trial", days="Trial length in days (1-30)")
@admin_only()
async def add_trial_staff(interaction: discord.Interaction, user: discord.Member,
                          days: app_commands.Range[int, 1, 30] = TRIAL_DEFAULT_DAYS):
    if user.bot:
        return await interaction.response.send_message("❌ You cannot add a bot.", ephemeral=True)
    db = load()
    uid = str(user.id)
    if user.id in OWNER_IDS or uid in db["admins"]:
        return await interaction.response.send_message("❌ This user already has full admin/owner access.", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    until = int(time.time()) + days * 86400
    again = uid in (db.get("trial_staff") or {})
    db.setdefault("trial_staff", {})[uid] = {"until": until, "added_by": str(interaction.user.id),
                                             "added": int(time.time())}
    save(db)
    e = discord.Embed(title="🎉 You are now Trial Staff!", color=GREEN,
                      description=(f"{interaction.user.mention} added you as **Trial Staff** in **{BOT_NAME}**.\n"
                                   f"⏳ Trial ends <t:{until}:R> (<t:{until}:f>)."))
    e.add_field(name="✅ You can use", value=TRIAL_CAN, inline=False)
    e.add_field(name="🚫 You cannot", value=TRIAL_CANNOT, inline=False)
    e.add_field(name="📜 Rules", value="Be fair, never abuse your access. Do a good job and you may be promoted "
                                       "to full admin before the trial ends.", inline=False)
    e.set_footer(text=f"{BOT_NAME} • Trial Staff")
    ok = await _dm_user(uid, e)
    await interaction.followup.send(
        f"✅ {user.mention} is Trial Staff for **{days} days** (until <t:{until}:R>)"
        f"{' (trial was reset)' if again else ''}.\n"
        + ("📩 DM sent." if ok else "⚠️ Could not DM them (DMs closed) - tell them manually."), ephemeral=True)


@tree.command(name="remove_trial_staff", description="[Admin] End someone's Trial Staff - they get a DM")
@app_commands.describe(user="Trial staff member", reason="Optional reason shown in the DM")
@admin_only()
async def remove_trial_staff(interaction: discord.Interaction, user: discord.Member, reason: str = None):
    db = load()
    if str(user.id) not in (db.get("trial_staff") or {}):
        return await interaction.response.send_message("❌ This user is not Trial Staff.", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    db["trial_staff"].pop(str(user.id), None)
    save(db)
    e = discord.Embed(title="🔚 Trial Staff ended", color=RED,
                      description="Your Trial Staff access was removed." + (f"\n📝 Reason: {reason[:500]}" if reason else ""))
    e.set_footer(text=f"{BOT_NAME} • Trial Staff")
    ok = await _dm_user(user.id, e)
    await interaction.followup.send(f"✅ {user.mention} removed from Trial Staff. "
                                    + ("📩 DM sent." if ok else "⚠️ Could not DM them."), ephemeral=True)


@tree.command(name="promote_staff", description="[Owner] Promote a Trial Staff member to full bot admin - they get a DM")
@owner_only()
async def promote_staff(interaction: discord.Interaction, user: discord.Member):
    db = load()
    uid = str(user.id)
    if uid not in (db.get("trial_staff") or {}):
        return await interaction.response.send_message("❌ This user is not Trial Staff. (Use `/add_admin` instead.)", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    db["trial_staff"].pop(uid, None)
    if uid not in db["admins"]:
        db["admins"].append(uid)
    save(db)
    e = discord.Embed(title="🛡️ You are now a full Admin!", color=GREEN,
                      description="Your trial is over - you passed! You now have full admin commands. See `/help`.")
    e.set_footer(text=f"{BOT_NAME} • Staff")
    ok = await _dm_user(uid, e)
    await interaction.followup.send(f"✅ {user.mention} is now a bot admin. " + ("📩 DM sent." if ok else "⚠️ Could not DM them."),
                                    ephemeral=True)


@tree.command(name="list_trial_staff", description="[Admin] View all Trial Staff and when their trial ends")
@admin_only()
async def list_trial_staff(interaction: discord.Interaction):
    ts = load().get("trial_staff") or {}
    if not ts:
        return await interaction.response.send_message("📭 No Trial Staff right now.", ephemeral=True)
    lines = [f"🧪 <@{u}> — ends <t:{int(t['until'])}:R> • added by <@{t.get('added_by', '?')}>" for u, t in ts.items()]
    await interaction.response.send_message("\n".join(lines)[:1900], ephemeral=True)


@tree.command(name="trial_status", description="Trial Staff: see when your trial ends")
@staff_only()
async def trial_status(interaction: discord.Interaction):
    t = (load().get("trial_staff") or {}).get(str(interaction.user.id))
    if not t:
        return await interaction.response.send_message("🛡️ You are a full admin - no trial.", ephemeral=True)
    await interaction.response.send_message(f"🧪 Your Trial Staff ends <t:{int(t['until'])}:R> (<t:{int(t['until'])}:f>).",
                                            ephemeral=True)


async def _trial_sweep():
    """End expired trials (DM staff + the admin who added them); warn 1 day before."""
    now = int(time.time())
    for uid, t in list((load().get("trial_staff") or {}).items()):
        until = int(t.get("until", 0))
        if now >= until:
            db = load()
            (db.get("trial_staff") or {}).pop(uid, None)
            save(db)
            await _dm_user(uid, discord.Embed(
                title="⌛ Trial Staff ended", color=RED,
                description="Your trial period is over. Thanks for helping! Ask an admin if you want to continue."))
            if t.get("added_by"):
                await _dm_user(t["added_by"], discord.Embed(
                    title="⌛ Trial ended", color=BLUE,
                    description=f"<@{uid}>'s Trial Staff period ended. Use `/add_trial_staff` to extend or "
                                f"`/promote_staff` (owner) to make them admin."))
        elif until - now < 86400 and not t.get("warned"):
            db = load()
            if uid in (db.get("trial_staff") or {}):
                db["trial_staff"][uid]["warned"] = True
                save(db)
            await _dm_user(uid, discord.Embed(
                title="⏳ Trial ends soon", color=GOLD,
                description=f"Your Trial Staff ends <t:{until}:R>."))


# =====================================================
#     NEW FEATURES: /manage, tools, installers, docker,
#     info, fun, sys  (grouped: Discord allows only 100
#     top-level slash commands, groups hold 25 each)
# =====================================================
import ast
import base64
import hashlib
import operator
import random
import uuid
from datetime import datetime, timedelta, timezone

ERRORS = []          # last errors (shown by /sys errors)


def _codeblock(text, limit=3800):
    text = _ANSI.sub("", (text or "").strip()) or "(no output)"
    if len(text) > limit:
        text = "…" + text[-limit:]
    return f"```\n{text}\n```"


async def _need_vps(interaction, cid, running=True, ephemeral=True):
    """Owner/expiry/running checks, then defer. Returns the VPS record or None (user already told)."""
    v = await check_owner(interaction, cid)
    if v is None:
        return None
    if not await check_active(interaction, v, cid):
        return None
    await interaction.response.defer(ephemeral=ephemeral)
    if running and not await vm_running(cid):
        await interaction.followup.send(f"💤 This VPS is stopped. Use `/start {cid}` first.", ephemeral=True)
        return None
    return v


# ---------------------------------------------------------------
#  table of ready-made tools: (group, command, title, description, timeout, script)
# ---------------------------------------------------------------
_TOOL_ROWS = [
    ("tool", "cpu", "🧠 CPU", "CPU cores, model and load of your VPS", 40,
     r"""echo "Cores: $(nproc)"; lscpu 2>/dev/null | grep -E 'Model name|Architecture|MHz' | head -4; echo; echo "Load: $(cut -d' ' -f1-3 /proc/loadavg)" """),
    ("tool", "ram", "🧮 RAM", "RAM and swap usage of your VPS", 40,
     r"""free -h; echo; echo "Swap:"; swapon --show 2>/dev/null || echo none"""),
    ("tool", "disk", "💽 Disk", "Disk usage of your VPS", 40,
     r"""df -h /; echo; du -sh /root 2>/dev/null"""),
    ("tool", "uptime", "⏱️ Uptime", "How long your VPS has been up", 40,
     r"""uptime -p; uptime"""),
    ("tool", "os", "🐧 OS", "OS, kernel and virtualization of your VPS", 40,
     r"""grep -E '^(PRETTY_NAME|VERSION)=' /etc/os-release; echo "Kernel: $(uname -r)"; echo "Hostname: $(hostname)"; echo "Virt: $(systemd-detect-virt 2>/dev/null || echo unknown)" """),
    ("tool", "network", "🌐 Network", "IP addresses and public IP of your VPS", 60,
     r"""ip -br a; echo; echo "Public IP: $(curl -s -m 6 https://api.ipify.org || echo unknown)" """),
    ("tool", "listening", "👂 Listening ports", "Which ports are open inside your VPS", 40,
     r"""ss -tulpn 2>/dev/null | head -30"""),
    ("tool", "processes", "📋 Processes", "Top processes by memory", 40,
     r"""ps aux --sort=-%mem | head -12 | cut -c1-150"""),
    ("tool", "services", "🧩 Services", "Running systemd services", 40,
     r"""systemctl list-units --type=service --state=running --no-pager 2>/dev/null | head -25"""),
    ("tool", "failed", "🚨 Failed services", "Show failed systemd services", 40,
     r"""systemctl --failed --no-pager 2>/dev/null | head -20"""),
    ("tool", "logs", "📜 Logs", "Last 30 system log lines", 40,
     r"""journalctl -n 30 --no-pager 2>&1 | tail -30"""),
    ("tool", "speedtest", "🚀 Speedtest", "Download speed test from your VPS", 70,
     r"""curl -s -m 40 -o /dev/null -w '%{speed_download}' 'https://speed.cloudflare.com/__down?bytes=25000000' | awk '{printf "Download: %.1f Mbit/s\n", $1*8/1000000}'"""),
    ("tool", "ping", "🏓 Ping test", "Ping the internet from your VPS", 60,
     r"""ping -c 4 -W 3 1.1.1.1; echo; ping -c 2 -W 3 google.com"""),
    ("tool", "dns", "🔎 DNS", "Check DNS inside your VPS", 40,
     r"""getent hosts google.com || echo 'DNS lookup failed'; echo; cat /etc/resolv.conf"""),
    ("tool", "update", "⬆️ Update packages", "apt update + upgrade inside your VPS", 900,
     r"""export DEBIAN_FRONTEND=noninteractive; apt-get update 2>&1 | tail -3; apt-get -y upgrade 2>&1 | tail -6"""),
    ("tool", "cleanup", "🧹 Cleanup", "Free disk space (apt cache + old logs)", 300,
     r"""export DEBIAN_FRONTEND=noninteractive; apt-get -y autoremove 2>&1 | tail -2; apt-get clean; journalctl --vacuum-size=50M 2>&1 | tail -1; echo; df -h / | tail -1"""),
    ("install", "docker", "🐳 Install Docker", "Install / repair Docker inside your VPS", 900,
     r"""export DEBIAN_FRONTEND=noninteractive; if command -v docker >/dev/null 2>&1; then echo "Docker already installed"; else apt-get update -qq; apt-get install -y -qq docker.io || curl -fsSL https://get.docker.com | sh; fi; systemctl enable --now docker 2>&1 | tail -1; docker --version; docker info >/dev/null 2>&1 && echo "Docker daemon: RUNNING" || echo "Docker daemon: NOT running" """),
    ("install", "nodejs", "🟩 Install Node.js", "Install Node.js + npm", 900,
     r"""export DEBIAN_FRONTEND=noninteractive; apt-get update -qq; apt-get install -y -qq nodejs npm; node -v; npm -v"""),
    ("install", "python", "🐍 Install Python", "Install Python 3 + pip + venv", 900,
     r"""export DEBIAN_FRONTEND=noninteractive; apt-get update -qq; apt-get install -y -qq python3 python3-pip python3-venv; python3 --version; pip3 --version"""),
    ("install", "java", "☕ Install Java", "Install Java (for Minecraft servers)", 900,
     r"""export DEBIAN_FRONTEND=noninteractive; apt-get update -qq; apt-get install -y -qq default-jre-headless || apt-get install -y -qq openjdk-17-jre-headless; java -version 2>&1 | head -2"""),
    ("install", "nginx", "🌍 Install Nginx", "Install and start the Nginx web server", 900,
     r"""export DEBIAN_FRONTEND=noninteractive; apt-get update -qq; apt-get install -y -qq nginx; systemctl enable --now nginx 2>&1 | tail -1; nginx -v 2>&1"""),
    ("install", "mariadb", "🗄️ Install MariaDB", "Install and start MariaDB (MySQL)", 900,
     r"""export DEBIAN_FRONTEND=noninteractive; apt-get update -qq; apt-get install -y -qq mariadb-server; systemctl enable --now mariadb 2>&1 | tail -1; mariadb --version"""),
    ("install", "redis", "🧰 Install Redis", "Install and start Redis", 900,
     r"""export DEBIAN_FRONTEND=noninteractive; apt-get update -qq; apt-get install -y -qq redis-server; systemctl enable --now redis-server 2>&1 | tail -1; redis-cli ping"""),
    ("install", "golang", "🐹 Install Go", "Install the Go language", 900,
     r"""export DEBIAN_FRONTEND=noninteractive; apt-get update -qq; apt-get install -y -qq golang-go; go version"""),
    ("install", "tmux", "🖥️ Install tmux/screen", "Install tmux + screen (keep programs running)", 600,
     r"""export DEBIAN_FRONTEND=noninteractive; apt-get update -qq; apt-get install -y -qq tmux screen; tmux -V"""),
    ("docker", "status", "🐳 Docker status", "Is Docker running inside your VPS?", 60,
     r"""systemctl is-active docker; docker --version; docker info 2>&1 | head -14"""),
    ("docker", "ps", "📦 Docker containers", "List Docker containers inside your VPS", 60,
     r"""docker ps -a --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}' 2>&1 | head -25"""),
    ("docker", "images", "🖼️ Docker images", "List Docker images inside your VPS", 60,
     r"""docker images 2>&1 | head -25"""),
    ("docker", "cleanup", "🧹 Docker cleanup", "Remove unused Docker data (prune)", 300,
     r"""docker system prune -af 2>&1 | tail -4"""),
    ("docker", "restart", "🔄 Docker restart", "Restart the Docker service inside your VPS", 120,
     r"""systemctl restart docker 2>&1; sleep 3; systemctl is-active docker; docker ps 2>&1 | head -5"""),
]
TOOLS = {f"{g}.{c}": (t, d, tm, sc) for g, c, t, d, tm, sc in _TOOL_ROWS}


async def run_tool(interaction, cid, key):
    title, _desc, timeout, script = TOOLS[key]
    v = await _need_vps(interaction, cid)
    if v is None:
        return
    rc, out = await vps_exec(cid, script, timeout)
    e = discord.Embed(title=title, description=_codeblock(out), color=GREEN if rc == 0 else RED)
    e.set_footer(text=f"{BOT_NAME} • {cid}")
    await interaction.followup.send(embed=e, ephemeral=True)


tool_g = app_commands.Group(name="tool", description="System tools for your VPS (CPU, RAM, disk, network, logs...)")
install_g = app_commands.Group(name="install", description="One-click installers inside your VPS")
docker_g = app_commands.Group(name="docker", description="Docker tools inside your VPS")
_TOOL_GROUPS = {"tool": tool_g, "install": install_g, "docker": docker_g}


def _mk_tool(group, key, cmd, desc):
    @group.command(name=cmd, description=desc[:100])
    @app_commands.describe(container_id="Your VPS container ID")
    @app_commands.autocomplete(container_id=cid_autocomplete)
    async def _tool_cmd(interaction: discord.Interaction, container_id: str):
        await run_tool(interaction, container_id, key)
    return _tool_cmd


for _g, _c, _t, _d, _tm, _sc in _TOOL_ROWS:
    _mk_tool(_TOOL_GROUPS[_g], f"{_g}.{_c}", _c, _d)
for _grp in _TOOL_GROUPS.values():
    tree.add_command(_grp)


# =====================================================
#                    /vps  (extra VPS tools)
# =====================================================
vps_g = app_commands.Group(name="vps", description="More tools for your VPS: info, run command, files, snapshots")


@vps_g.command(name="info", description="Full details of your VPS")
@app_commands.describe(container_id="Your VPS container ID")
@app_commands.autocomplete(container_id=cid_autocomplete)
async def vps_info_cmd(interaction: discord.Interaction, container_id: str):
    v = await check_owner(interaction, container_id)
    if v is None:
        return
    await interaction.response.defer(ephemeral=True)
    running = await vm_running(container_id)
    e = discord.Embed(title=f"🖥️ {v.get('nick') or container_id}", color=GREEN if running else RED)
    e.add_field(name="⚡ State", value="🟢 Running" if running else "🔴 Stopped")
    e.add_field(name="📦 Container ID", value=f"`{container_id}`")
    e.add_field(name="🧱 Engine", value=_engine_name(v))
    e.add_field(name="🧩 Plan", value=v.get("plan", "-"))
    e.add_field(name="🌐 Node", value=f"`{v.get('node', '-')}`")
    e.add_field(name="🐧 OS", value=OS_CHOICES.get(v.get("os") or DEFAULT_OS, ("?",))[0])
    if res_str(v):
        e.add_field(name="💾 Resources", value=res_str(v), inline=False)
    if running:
        e.add_field(name="⏱️ Uptime", value=fmt_uptime(await vm_uptime(container_id)))
    e.add_field(name="⏳ Expiry", value=expiry_text(v))
    e.add_field(name="📅 Created", value=f"<t:{int(v.get('created', 0))}:R>")
    e.add_field(name="🔌 Forwarded ports", value=str(len(ports_of(v))))
    e.add_field(name="🔑 SSH", value="enabled" if v.get("ssh_port") else "sshx only")
    if v.get("note"):
        e.add_field(name="ℹ️ Note", value=str(v["note"])[:500], inline=False)
    await interaction.followup.send(embed=e, ephemeral=True)


@vps_g.command(name="exec", description="Run one shell command inside your VPS")
@app_commands.describe(container_id="Your VPS container ID", command="Command to run (max 60 seconds)")
@app_commands.autocomplete(container_id=cid_autocomplete)
async def vps_exec_cmd(interaction: discord.Interaction, container_id: str, command: app_commands.Range[str, 1, 400]):
    v = await _need_vps(interaction, container_id)
    if v is None:
        return
    rc, out = await vps_exec(container_id, command, 60)
    e = discord.Embed(title=f"⌨️ `{command[:200]}`", description=_codeblock(out), color=GREEN if rc == 0 else RED)
    e.set_footer(text=f"{BOT_NAME} • exit code {rc}")
    await interaction.followup.send(embed=e, ephemeral=True)


@vps_g.command(name="files", description="List files in a folder of your VPS")
@app_commands.describe(container_id="Your VPS container ID", path="Folder path (default /root)")
@app_commands.autocomplete(container_id=cid_autocomplete)
async def vps_files_cmd(interaction: discord.Interaction, container_id: str, path: app_commands.Range[str, 1, 200] = "/root"):
    v = await _need_vps(interaction, container_id)
    if v is None:
        return
    rc, out = await vps_exec(container_id, f"ls -lah -- {shlex.quote(path)} | head -40", 40)
    e = discord.Embed(title=f"📁 {path}", description=_codeblock(out), color=GREEN if rc == 0 else RED)
    await interaction.followup.send(embed=e, ephemeral=True)


@vps_g.command(name="nick", description="Give your VPS a nickname")
@app_commands.describe(container_id="Your VPS container ID", name="Nickname (max 20 characters)")
@app_commands.autocomplete(container_id=cid_autocomplete)
async def vps_nick_cmd(interaction: discord.Interaction, container_id: str, name: app_commands.Range[str, 1, 20]):
    v = await check_owner(interaction, container_id)
    if v is None:
        return
    if not re.fullmatch(r"[\w .-]{1,20}", name):
        return await interaction.response.send_message("❌ Use letters, numbers, space, `.`, `-`, `_` only.", ephemeral=True)
    db = load()
    db["vps"][container_id]["nick"] = name
    save(db)
    await interaction.response.send_message(f"✅ `{container_id}` is now called **{name}**.", ephemeral=True)


@vps_g.command(name="password", description="Set a new root password (sent to your DM)")
@app_commands.describe(container_id="Your VPS container ID")
@app_commands.autocomplete(container_id=cid_autocomplete)
async def vps_password_cmd(interaction: discord.Interaction, container_id: str):
    v = await _need_vps(interaction, container_id)
    if v is None:
        return
    pw = secrets.token_urlsafe(12)
    rc, out = await vps_exec(container_id, f"echo root:{pw} | chpasswd", 40)
    if rc != 0:
        return await interaction.followup.send(f"❌ Could not set the password:\n{_codeblock(out, 500)}", ephemeral=True)
    if v.get("ssh_port"):
        db = load()
        if container_id in db["vps"]:
            db["vps"][container_id]["ssh_pass"] = pw
            save(db)
    e = discord.Embed(title="🔑 New root password", color=GREEN,
                      description=f"VPS `{container_id}`\nPassword: ||{pw}||\n"
                                  + ("Use `/ssh_info` for the SSH address." if v.get("ssh_port") else
                                     "SSH access is not enabled on this VPS; the password works for `su`/console."))
    ok = await _dm_user(interaction.user.id, e)
    await interaction.followup.send("✅ Password changed - sent to your DM." if ok else
                                    "✅ Password changed, but your DMs are closed. Enable DMs and run this again.", ephemeral=True)


_SNAP_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,29}$")


async def _snap_guard(interaction, cid):
    v = await check_owner(interaction, cid)
    if v is None:
        return None
    if v.get("engine") != "lxc":
        await interaction.response.send_message("📸 Snapshots only work on LXC VPS.", ephemeral=True)
        return None
    if not await check_active(interaction, v, cid):
        return None
    await interaction.response.defer(ephemeral=True)
    return v


async def _snap_list(nid, cid):
    rc, out = await lx(nid, "query", f"/1.0/instances/{cid}/snapshots", timeout=60)
    if rc != 0:
        return None
    try:
        return [x.rsplit("/", 1)[-1] for x in json.loads(out)]
    except Exception:
        return None


@vps_g.command(name="snapshot_create", description="Save a snapshot (backup point) of your VPS")
@app_commands.describe(container_id="Your VPS container ID", name="Snapshot name")
@app_commands.autocomplete(container_id=cid_autocomplete)
async def snap_create(interaction: discord.Interaction, container_id: str, name: str):
    v = await _snap_guard(interaction, container_id)
    if v is None:
        return
    if not _SNAP_RE.match(name):
        return await interaction.followup.send("❌ Name: letters, numbers, `.`, `-`, `_` (max 30).", ephemeral=True)
    nid = v.get("node_id")
    cur = await _snap_list(nid, container_id)
    if cur is None:
        return await interaction.followup.send("❌ Could not read snapshots from the node.", ephemeral=True)
    if name in cur:
        return await interaction.followup.send("❌ A snapshot with that name already exists.", ephemeral=True)
    if len(cur) >= SNAP_MAX:
        return await interaction.followup.send(f"❌ Limit reached ({SNAP_MAX}). Delete one with `/vps snapshot_delete`.", ephemeral=True)
    rc, out = await lx(nid, "snapshot", "create", container_id, name, timeout=600)
    if rc != 0:
        rc, out = await lx(nid, "snapshot", container_id, name, timeout=600)
    await interaction.followup.send(f"✅ Snapshot **{name}** saved." if rc == 0 else f"❌ Snapshot failed:\n{_codeblock(out, 800)}",
                                    ephemeral=True)


@vps_g.command(name="snapshot_list", description="List the snapshots of your VPS")
@app_commands.describe(container_id="Your VPS container ID")
@app_commands.autocomplete(container_id=cid_autocomplete)
async def snap_list(interaction: discord.Interaction, container_id: str):
    v = await _snap_guard(interaction, container_id)
    if v is None:
        return
    cur = await _snap_list(v.get("node_id"), container_id)
    if cur is None:
        return await interaction.followup.send("❌ Could not read snapshots from the node.", ephemeral=True)
    await interaction.followup.send(("📸 Snapshots: " + ", ".join(f"`{x}`" for x in cur) + f"\n({len(cur)}/{SNAP_MAX})")
                                    if cur else "📭 No snapshots yet. Use `/vps snapshot_create`.", ephemeral=True)


@vps_g.command(name="snapshot_restore", description="Restore your VPS to a snapshot (current data is lost)")
@app_commands.describe(container_id="Your VPS container ID", name="Snapshot name")
@app_commands.autocomplete(container_id=cid_autocomplete)
async def snap_restore(interaction: discord.Interaction, container_id: str, name: str):
    v = await _snap_guard(interaction, container_id)
    if v is None:
        return
    nid = v.get("node_id")
    if name not in (await _snap_list(nid, container_id) or []):
        return await interaction.followup.send("❌ Snapshot not found. See `/vps snapshot_list`.", ephemeral=True)
    rc, out = await lx(nid, "restore", container_id, name, timeout=600)
    if rc != 0:
        rc, out = await lx(nid, "snapshot", "restore", container_id, name, timeout=600)
    if rc != 0:
        return await interaction.followup.send(f"❌ Restore failed:\n{_codeblock(out, 800)}", ephemeral=True)
    await vm_start(container_id)
    await interaction.followup.send(f"✅ Restored to **{name}**. Use `/regen_sshx` for a fresh shell link.", ephemeral=True)


@vps_g.command(name="snapshot_delete", description="Delete a snapshot of your VPS")
@app_commands.describe(container_id="Your VPS container ID", name="Snapshot name")
@app_commands.autocomplete(container_id=cid_autocomplete)
async def snap_delete(interaction: discord.Interaction, container_id: str, name: str):
    v = await _snap_guard(interaction, container_id)
    if v is None:
        return
    nid = v.get("node_id")
    if name not in (await _snap_list(nid, container_id) or []):
        return await interaction.followup.send("❌ Snapshot not found.", ephemeral=True)
    rc, out = await lx(nid, "delete", f"{container_id}/{name}", timeout=300)
    if rc != 0:
        rc, out = await lx(nid, "snapshot", "delete", container_id, name, timeout=300)
    await interaction.followup.send(f"🗑️ Snapshot **{name}** deleted." if rc == 0 else f"❌ Failed:\n{_codeblock(out, 800)}",
                                    ephemeral=True)


tree.add_command(vps_g)


# =====================================================
#                       /manage
# =====================================================
_MANAGE_TOOLS = ["tool.cpu", "tool.ram", "tool.disk", "tool.network", "tool.processes", "tool.listening",
                 "tool.uptime", "tool.logs", "tool.speedtest", "docker.status", "docker.ps", "tool.update",
                 "tool.cleanup", "install.docker", "install.nodejs", "install.python", "install.java"]


_USAGE_SH = r"""
c(){ awk '/^cpu /{t=0; for(i=2;i<=9;i++) t+=$i; print t, $5+$6}' /proc/stat; }
read t1 i1 < <(c); sleep 1; read t2 i2 < <(c)
awk -v t=$((t2-t1)) -v i=$((i2-i1)) 'BEGIN{printf "CPU %.1f\n", t>0?(t-i)*100/t:0}'
free -m | awk '/^Mem:/{print "MEM", $3, $2}'
df -h / | tail -1 | awk '{print "DISK", $(NF-3), $(NF-4), $(NF-1)}'
"""


def _meter(pct):
    """10-segment coloured progress bar (green < 60%, yellow < 85%, red above)."""
    pct = max(0.0, min(100.0, float(pct)))
    n = int(round(pct / 10))
    kind = "g" if pct < 60 else ("y" if pct < 85 else "r")
    full, empty = _EMO["names"].get(f"zx_bar_full_{kind}"), _EMO["names"].get("zx_bar_empty")
    if _EMO["ready"] and full and empty:
        return f"{full * n}{empty * (10 - n)} `{pct:>3.0f}%`"
    n = int(round(pct / 100 * 12))
    return f"{'█' * n}{'░' * (12 - n)} `{pct:.0f}%`"


async def _live_usage(cid, v):
    rc, out = await vps_exec(cid, _USAGE_SH, 30)
    d = {p[0]: p[1:] for p in (l.split() for l in out.splitlines()) if p}
    try:
        cpu = float(d["CPU"][0])
        if v.get("engine") != "lxc":   # /proc/stat in Docker shows the HOST cpu
            rc, o = await dsh(v.get("node_id"), "docker", "stats", "--no-stream", "--format", "{{.CPUPerc}}", cid)
            cpu = float(o.strip().rstrip("%")) / max(float(v.get("cpus") or 1), 0.01)
        used, total = int(d["MEM"][0]), int(d["MEM"][1])
        mp = used * 100 / total if total else 0
        du, dt, dp = d["DISK"][:3]
        return (f"🟦 **CPU Usage** ┃ `{cpu:.1f}%`\n{_meter(cpu)}\n"
                f"🟪 **Memory** ┃ `{used} / {total} MB`\n{_meter(mp)}\n"
                f"💿 **Disk** ┃ `{du} / {dt}`\n{_meter(float(dp.rstrip('%')))}")
    except (KeyError, IndexError, ValueError):
        return "Usage is not available right now."


_BOOT_STEPS = ("Connecting to node...", "Reading container state...", "Loading live usage...")


def _boot_embed(step):
    """Little loading animation shown while the panel opens."""
    e = discord.Embed(title="⏳ Opening VPS panel", color=BLUE,
                      description=f"**{_BOOT_STEPS[min(step, 3) - 1]}**\n{_meter(step * 100 / 3)}")
    return e


async def _manage_embed(cid, v, live=True):
    running = await vm_running(cid)
    mine = [c for c, x in load()["vps"].items() if x["owner"] == v["owner"]]
    num = mine.index(cid) + 1 if cid in mine else 1
    up = fmt_uptime(await vm_uptime(cid)) if running else "-"
    os_name = OS_CHOICES.get(v.get("os") or DEFAULT_OS, ("?",))[0]
    ram = _nice_size(v["ram"]) if v.get("ram") else "-"
    disk = _nice_size(v["disk"]) if v.get("disk") else "-"
    exp = int(v.get("expires_at") or 0)
    now = int(time.time())
    days = max(0, (exp - now + 86399) // 86400) if exp else None
    expired = is_expired(v)
    bar = "━" * 24
    lines = [
        f"{'🟢 **ONLINE**' if running else '🔴 **OFFLINE**'} ┃ `{cid}` ┃ 🌐 Node **{v.get('node', 'Local')}**",
        bar, "",
        "**▸ 📋 Allocated Resources**",
        f"> 🧠 **RAM** `{ram}` ┃ ⚙️ **CPU** `{v.get('cpus', '-')} vCPU` ┃ 💾 **Disk** `{disk}`",
        f"> 🐧 **OS** `{os_name}` ┃ 🧱 **Engine** `{_engine_name(v)}`",
        f"> 🌐 **IP** `{_port_share_ip(v)}` ┃ ⏱️ **Uptime** `{up}`", "",
        "**▸ ⏳ Expiration**",
        f"> {'⛔ **EXPIRED**' if expired else '✅ **ACTIVE**'} ┃ " +
        (f"Expires <t:{exp}:f> (<t:{exp}:R>) ┃ **{days}** days left" if exp else "Never expires"), ""]
    if running:
        lines += [f"**▸ 📊 Live Usage** {'🟢 `LIVE` auto-refresh 6s' if live else '⏸️ Paused - press Refresh'}",
                  await _live_usage(cid, v), ""]
    lines += ["**▸ 🎮 Controls**", "Use the buttons below to manage your VPS."]
    e = discord.Embed(title=f"⭐ VPS Management ┃ {v.get('nick') or f'VPS {num}'}",
                      description="\n".join(lines)[:4096], color=GREEN if running else RED)
    e.set_footer(text=f"{BOT_NAME} • VPS Manager • updated {time.strftime('%H:%M:%S')}")
    return e


class ToolSelect(discord.ui.Select):
    def __init__(self, mv, vps_ids):
        self.mv = mv
        opts = [discord.SelectOption(label=TOOLS[k][0][:100], value=k, description=TOOLS[k][1][:100]) for k in _MANAGE_TOOLS]
        if len(vps_ids) > 1:
            db = load()
            opts += [discord.SelectOption(label=f"🔀 Switch: {db['vps'][c].get('nick') or c}"[:100], value=f"vps:{c}")
                     for c in vps_ids if c in db["vps"]]
        super().__init__(placeholder="🧰 Tools / Switch VPS", options=opts[:25], row=4)

    async def callback(self, interaction: discord.Interaction):
        if await self.mv._guard(interaction) is None:
            return
        val = self.values[0]
        if val.startswith("vps:"):
            self.mv.cid = val[4:]
            return await self.mv.redraw(interaction)
        await run_tool(interaction, self.mv.cid, val)


class ConfirmDelete(discord.ui.View):
    def __init__(self, owner_id, cid):
        super().__init__(timeout=60)
        self.owner_id, self.cid = owner_id, cid

    @discord.ui.button(label="Yes, delete forever", emoji="🗑️", style=discord.ButtonStyle.danger)
    async def yes(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.owner_id:
            return await interaction.response.send_message("❌ Not yours.", ephemeral=True)
        v = load()["vps"].get(self.cid)
        if not v:
            return await interaction.response.send_message("❌ VPS not found.", ephemeral=True)
        self.stop()
        await flow_delete(interaction, self.cid, v)

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def no(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        await interaction.response.edit_message(content="✅ Cancelled - your VPS is safe.", embed=None, view=None)


class AskModal(discord.ui.Modal):
    """One text box; runs `action(interaction, value)` on submit."""

    def __init__(self, title, label, action, placeholder="", max_length=200):
        super().__init__(title=title[:45])
        self.action = action
        self.box = discord.ui.TextInput(label=label[:45], placeholder=placeholder[:100], max_length=max_length)
        self.add_item(self.box)

    async def on_submit(self, interaction: discord.Interaction):
        await self.action(interaction, self.box.value.strip())


def _port_of(text):
    return int(text) if text.isdigit() and 1 <= int(text) <= 65535 else None


async def _tunnel(interaction, cid, kind, text):
    port = _port_of(text)
    if port is None:
        return await interaction.response.send_message("❌ Port must be between 1 and 65535.", ephemeral=True)
    if await _need_vps(interaction, cid) is None:
        return
    log = f"/tmp/{kind}-{port}.log"
    if kind == "cloudflared":
        setup = ("command -v cloudflared >/dev/null || { a=$(dpkg --print-architecture); curl -fsSL -o /usr/local/bin/cloudflared "
                 "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-$a && chmod +x /usr/local/bin/cloudflared; }")
        run = f"cloudflared tunnel --no-autoupdate --url http://localhost:{port}"
        pat = r"https://[\w-]+\.trycloudflare\.com"
    else:
        setup = "command -v ssh >/dev/null || { apt-get update -qq && apt-get install -y -qq openssh-client; }"
        run = f"ssh -T -p 443 -o StrictHostKeyChecking=no -o ServerAliveInterval=30 -R0:localhost:{port} a.pinggy.io"
        pat = r"https://[\w.-]+pinggy[\w.-]*\.(?:link|online)"
    script = (f"{setup}\npkill -f 'localhost:{port}' ; rm -f {log}\n"
              f"nohup {run} > {log} 2>&1 < /dev/null &\nsleep 12; cat {log}")
    rc, out = await vps_exec(cid, script, 150)
    m = re.search(pat, out)
    msg = (f"🌍 **{kind.title()}** tunnel (port {port}): {m.group(0)}\n⚠️ This link is public - anyone who has it can open it."
           if m else f"❌ Tunnel link not found:\n{_codeblock(out, 800)}")
    await interaction.followup.send(msg, ephemeral=True)


class ManageView(discord.ui.View):
    def __init__(self, owner_id, cid, vps_ids):
        super().__init__(timeout=900)
        self.owner_id, self.cid, self.message, self.task = owner_id, cid, None, None
        self.add_item(ToolSelect(self, vps_ids))

    async def _guard(self, interaction):
        if interaction.user.id != self.owner_id and not is_admin(interaction):
            await interaction.response.send_message("❌ This panel is not yours. Use `/manage`.", ephemeral=True)
            return None
        v = load()["vps"].get(self.cid)
        if not v:
            await interaction.response.send_message("❌ This VPS no longer exists.", ephemeral=True)
            return None
        return v

    def start_live(self):
        if self.task:
            self.task.cancel()
        self.task = _bg(self._live())

    async def _live(self):
        end = time.time() + 600   # ephemeral messages can only be edited for 15 minutes
        while self.message and not self.is_finished():
            await asyncio.sleep(6)
            v = load()["vps"].get(self.cid)
            if not v:
                return
            live = time.time() < end
            try:
                await self.message.edit(embed=await _manage_embed(self.cid, v, live), view=self)
            except Exception as ex:
                print(f"live panel stopped: {ex}")
                return
            if not live:
                return

    async def redraw(self, interaction):
        await interaction.response.defer()
        v = load()["vps"].get(self.cid)
        if v:
            await interaction.edit_original_response(embed=await _manage_embed(self.cid, v), view=self)
            self.start_live()

    async def on_timeout(self):
        if self.task:
            self.task.cancel()
        try:
            if self.message:
                await self.message.edit(view=None)
        except Exception:
            pass

    async def _run(self, interaction, fn, active=True):
        v = await self._guard(interaction)
        if v is None or (active and not await check_active(interaction, v, self.cid)):
            return
        await fn(interaction, self.cid, v)

    async def _cmd(self, interaction, command, *args):
        if await self._guard(interaction) is not None:
            await command.callback(interaction, self.cid, *args)

    async def _ask(self, interaction, title, label, action, **kw):
        if await self._guard(interaction) is not None:
            await interaction.response.send_modal(AskModal(title, label, action, **kw))

    # row 0
    @discord.ui.button(label="Reinstall", emoji="🗑️", style=discord.ButtonStyle.danger, row=0)
    async def b_reinstall(self, i, b):
        await self._cmd(i, rebuild)

    @discord.ui.button(label="Start", emoji="🟢", style=discord.ButtonStyle.success, row=0)
    async def b_start(self, i, b):
        v = await self._guard(i)
        if v is None:
            return
        if REQUIRE_VOUCH and not v.get("vouched"):
            return await i.response.send_message(f"❌ First run `/vouch {self.cid}`.", ephemeral=True)
        if await check_active(i, v, self.cid):
            await flow_start(i, self.cid, v)

    @discord.ui.button(label="Stop", emoji="🔴", style=discord.ButtonStyle.secondary, row=0)
    async def b_stop(self, i, b):
        await self._run(i, flow_stop, active=False)

    @discord.ui.button(label="Restart", emoji="⚡", style=discord.ButtonStyle.primary, row=0)
    async def b_restart(self, i, b):
        await self._run(i, flow_restart)

    @discord.ui.button(label="Stats", emoji="📊", style=discord.ButtonStyle.secondary, row=0)
    async def b_stats(self, i, b):
        await self._cmd(i, status)

    # row 1
    @discord.ui.button(label="Network", emoji="🛜", style=discord.ButtonStyle.primary, row=1)
    async def b_net(self, i, b):
        v = await self._guard(i)
        if v is None or await _need_vps(i, self.cid) is None:
            return
        rc, out = await vps_exec(self.cid, "ip -brief addr 2>/dev/null || hostname -I", 30)
        await i.followup.send(f"🌐 Shared IPv4: `{_port_share_ip(v)}`\n{_codeblock(out, 800)}"
                              f"{ports_text(v)[:800] if ports_of(v) else 'No ports are forwarded.'}", ephemeral=True)

    @discord.ui.button(label="Backup", emoji="🗄️", style=discord.ButtonStyle.success, row=1)
    async def b_backup(self, i, b):
        await self._cmd(i, snap_create, time.strftime("bk-%Y%m%d-%H%M%S"))

    @discord.ui.button(label="Password", emoji="🔐", style=discord.ButtonStyle.primary, row=1)
    async def b_pass(self, i, b):
        v = await self._guard(i)
        if v is None:
            return
        pw = v.get("ssh_pass")
        await i.response.send_message(f"🔑 root password: ||{pw}||" if pw else
                                      "No saved password. Set a new one with **Change Password**.", ephemeral=True)

    @discord.ui.button(label="Change Password", emoji="🔏", style=discord.ButtonStyle.primary, row=1)
    async def b_chpass(self, i, b):
        cid = self.cid

        async def done(x, pw):
            if not re.fullmatch(r"[\w@#%+=.-]{8,64}", pw):
                return await x.response.send_message("❌ 8-64 characters: letters, numbers, @#%+=._-", ephemeral=True)
            if await _need_vps(x, cid) is None:
                return
            rc, out = await vps_exec(cid, f"printf '%s\\n' {shlex.quote('root:' + pw)} | chpasswd", 40)
            if rc == 0:
                db = load()
                if cid in db["vps"]:
                    db["vps"][cid]["ssh_pass"] = pw
                    save(db)
            await x.followup.send("✅ Password changed." if rc == 0 else _codeblock(out, 500), ephemeral=True)

        await self._ask(i, "Change Password", "New root password", done, max_length=64)

    @discord.ui.button(label="File Manager", emoji="📒", style=discord.ButtonStyle.primary, row=1)
    async def b_files(self, i, b):
        cid = self.cid

        async def done(x, path):
            await vps_files_cmd.callback(x, cid, path)

        await self._ask(i, "File Manager", "Folder path", done, placeholder="/root")

    # row 2
    @discord.ui.button(label="SSH", emoji="➕", style=discord.ButtonStyle.primary, row=2)
    async def b_ssh(self, i, b):
        await self._cmd(i, ssh_info)

    @discord.ui.button(label="SSHX", emoji="🖥️", style=discord.ButtonStyle.primary, row=2)
    async def b_sshx(self, i, b):
        await self._run(i, flow_regen)

    @discord.ui.button(label="Cloudflared", emoji="🟠", style=discord.ButtonStyle.primary, row=2)
    async def b_cf(self, i, b):
        cid = self.cid
        await self._ask(i, "Cloudflared tunnel", "Web port",
                        lambda x, t: _tunnel(x, cid, "cloudflared", t), placeholder="80", max_length=5)

    @discord.ui.button(label="Pinggy", emoji="📡", style=discord.ButtonStyle.primary, row=2)
    async def b_pinggy(self, i, b):
        cid = self.cid
        await self._ask(i, "Pinggy tunnel", "Web port",
                        lambda x, t: _tunnel(x, cid, "pinggy", t), placeholder="80", max_length=5)

    @discord.ui.button(label="Ports", emoji="🛜", style=discord.ButtonStyle.primary, row=2)
    async def b_ports(self, i, b):
        cid = self.cid

        async def done(x, t):
            if _port_of(t) is None:
                return await x.response.send_message("❌ Port must be between 1 and 65535.", ephemeral=True)
            await port_add.callback(x, cid, int(t))

        await self._ask(i, "Add port", "Port inside the VPS", done, placeholder="25565", max_length=5)

    # row 3
    @discord.ui.button(label="Health", emoji="🩺", style=discord.ButtonStyle.success, row=3)
    async def b_health(self, i, b):
        v = await self._guard(i)
        if v is None or await _need_vps(i, self.cid) is None:
            return
        rc, out = await vps_exec(self.cid, "free | awk '/^Mem:/{print \"RAM used:\", int($3*100/$2)\"%\"}'; "
                                 "df -h / | tail -1 | awk '{print \"Disk used:\", $(NF-1)}'; "
                                 "echo \"Load: $(cut -d' ' -f1-3 /proc/loadavg)\"; "
                                 "echo 'Failed services:'; systemctl --failed --no-legend 2>/dev/null | head -5", 40)
        await i.followup.send(f"🩺 **Health check**\n{_codeblock(out, 1200)}", ephemeral=True)

    @discord.ui.button(label="Delete VPS", emoji="🗑️", style=discord.ButtonStyle.danger, row=3)
    async def b_delete(self, i, b):
        if await self._guard(i) is not None:
            await i.response.send_message(f"⚠️ Delete `{self.cid}` and **all its data** permanently?",
                                          view=ConfirmDelete(i.user.id, self.cid), ephemeral=True)

    @discord.ui.button(label="Refresh", emoji="↪️", style=discord.ButtonStyle.secondary, row=3)
    async def b_refresh(self, i, b):
        if await self._guard(i) is not None:
            await self.redraw(i)

    @discord.ui.button(label="Renew", emoji="🔁", style=discord.ButtonStyle.secondary, row=3)
    async def b_renew(self, i, b):
        await self._cmd(i, renew)

    @discord.ui.button(label="Upgrade", emoji="⬆️", style=discord.ButtonStyle.secondary, row=3)
    async def b_upgrade(self, i, b):
        await self._cmd(i, upgrade)


async def _open_manage(interaction, container_id):
    db = load()
    uid = str(interaction.user.id)
    mine = [c for c, v in db["vps"].items() if v["owner"] == uid]
    if container_id:
        if await check_owner(interaction, container_id) is None:
            return
        cid = container_id
    elif mine:
        cid = mine[0]
    else:
        return await interaction.response.send_message("📭 You have no VPS yet. Use `/claim` or `/buy`.", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    view = ManageView(interaction.user.id, cid, mine if len(mine) > 1 else [cid])
    msg = await interaction.followup.send(embed=_boot_embed(1), ephemeral=True, wait=True)
    for step in (2, 3):                      # opening animation
        await asyncio.sleep(0.45)
        try:
            await msg.edit(embed=_boot_embed(step))
        except Exception:
            break
    await msg.edit(embed=await _manage_embed(cid, load()["vps"][cid]), view=view)
    view.message = msg
    view.start_live()


@tree.command(name="manage", description="Open your VPS control panel (start, stop, tools, upgrade, renew...)")
@app_commands.describe(container_id="VPS to manage (optional)")
@app_commands.autocomplete(container_id=cid_autocomplete)
async def manage(interaction: discord.Interaction, container_id: str = None):
    await _open_manage(interaction, container_id)


@tree.command(name="panel", description="Same as /manage - your VPS control panel")
@app_commands.describe(container_id="VPS to manage (optional)")
@app_commands.autocomplete(container_id=cid_autocomplete)
async def panel_cmd(interaction: discord.Interaction, container_id: str = None):
    await _open_manage(interaction, container_id)


# =====================================================
#                       /info
# =====================================================
info_g = app_commands.Group(name="info", description="Bot and server information")
_RULES = ("1️⃣ One VPS per member - no sharing of accounts.\n"
          "2️⃣ No mining, DDoS, scanning, spam or any illegal use.\n"
          "3️⃣ No fake invites - invites must be real members.\n"
          f"4️⃣ Renew every {RENEW_DAYS} days with `/renew`, or the VPS is deleted.\n"
          "5️⃣ Admins may stop or delete a VPS that breaks the rules.")


@info_g.command(name="ping", description="Bot latency")
async def info_ping(interaction: discord.Interaction):
    await interaction.response.send_message(f"🏓 Pong! **{round(bot.latency * 1000)} ms**", ephemeral=True)


@info_g.command(name="about", description="About this bot")
async def info_about(interaction: discord.Interaction):
    e = discord.Embed(title=f"🤖 {BOT_NAME}", color=BLUE,
                      description="Free VPS hosting bot. Earn invites, claim a Linux VPS (LXC with Docker inside), "
                                  "and manage it from Discord with `/manage`.")
    e.add_field(name="🧱 Engine", value=f"LXC ({LXC_LOCAL_BIN})" if LXC_LOCAL_BIN else "Docker / LXC per node")
    e.add_field(name="⏱️ Uptime", value=fmt_uptime(time.time() - _BOT_STARTED))
    e.add_field(name="📚 Help", value="`/help`")
    await interaction.response.send_message(embed=e, ephemeral=True)


@info_g.command(name="stats", description="Bot statistics")
async def info_stats(interaction: discord.Interaction):
    total, running = _vps_counts()
    db = load()
    e = discord.Embed(title="📈 Statistics", color=BLUE)
    e.add_field(name="📦 VPS created", value=str(total))
    e.add_field(name="🖥️ VPS running", value=str(running))
    e.add_field(name="🌐 Nodes", value=str(len(db["nodes"])))
    e.add_field(name="👥 Users with a VPS", value=str(len({v["owner"] for v in db["vps"].values()})))
    e.add_field(name="🏠 Servers", value=str(len(bot.guilds)))
    e.add_field(name="🏓 Ping", value=f"{round(bot.latency * 1000)} ms")
    await interaction.response.send_message(embed=e, ephemeral=True)


@info_g.command(name="serverinfo", description="Information about this Discord server")
async def info_server(interaction: discord.Interaction):
    g = interaction.guild
    if not g:
        return await interaction.response.send_message("❌ Use this inside a server.", ephemeral=True)
    e = discord.Embed(title=f"🏠 {g.name}", color=BLUE)
    e.add_field(name="👥 Members", value=str(g.member_count))
    e.add_field(name="💬 Channels", value=str(len(g.channels)))
    e.add_field(name="🎭 Roles", value=str(len(g.roles)))
    e.add_field(name="👑 Owner", value=f"<@{g.owner_id}>")
    e.add_field(name="📅 Created", value=f"<t:{int(g.created_at.timestamp())}:R>")
    if g.icon:
        e.set_image(url=g.icon.url)
    await interaction.response.send_message(embed=e, ephemeral=True)


@info_g.command(name="userinfo", description="Information about a member")
@app_commands.describe(user="Member (default: you)")
async def info_user(interaction: discord.Interaction, user: discord.Member = None):
    m = user or interaction.user
    db = load()
    e = discord.Embed(title=f"👤 {m.display_name}", color=BLUE)
    e.set_thumbnail(url=m.display_avatar.url)
    e.add_field(name="🆔 ID", value=f"`{m.id}`")
    e.add_field(name="📅 Account created", value=f"<t:{int(m.created_at.timestamp())}:R>")
    if getattr(m, "joined_at", None):
        e.add_field(name="📥 Joined server", value=f"<t:{int(m.joined_at.timestamp())}:R>")
    e.add_field(name="📨 Invites", value=str(db["invites"].get(str(m.id), 0)))
    e.add_field(name="📦 VPS", value=str(sum(1 for v in db["vps"].values() if v["owner"] == str(m.id))))
    await interaction.response.send_message(embed=e, ephemeral=True)


@info_g.command(name="avatar", description="Show someone's avatar")
@app_commands.describe(user="Member (default: you)")
async def info_avatar(interaction: discord.Interaction, user: discord.Member = None):
    m = user or interaction.user
    e = discord.Embed(title=f"🖼️ {m.display_name}", color=BLUE)
    e.set_image(url=m.display_avatar.url)
    await interaction.response.send_message(embed=e, ephemeral=True)


@info_g.command(name="membercount", description="How many members this server has")
async def info_members(interaction: discord.Interaction):
    g = interaction.guild
    await interaction.response.send_message(f"👥 **{g.member_count if g else '?'}** members", ephemeral=True)


@info_g.command(name="time", description="Current time (UTC and IST)")
async def info_time(interaction: discord.Interaction):
    now = datetime.now(timezone.utc)
    ist = now.astimezone(timezone(timedelta(hours=5, minutes=30)))
    await interaction.response.send_message(
        f"🕒 UTC: **{now:%Y-%m-%d %H:%M:%S}**\n🇮🇳 IST: **{ist:%Y-%m-%d %H:%M:%S}**", ephemeral=True)


@info_g.command(name="botinvite", description="Link to add this bot to another server")
async def info_botinvite(interaction: discord.Interaction):
    url = discord.utils.oauth_url(
        bot.user.id, scopes=("bot", "applications.commands"),
        permissions=discord.Permissions(view_channel=True, send_messages=True, embed_links=True, manage_guild=True))
    await interaction.response.send_message(f"🔗 {url}", ephemeral=True)


@info_g.command(name="rules", description="Server and VPS rules")
async def info_rules(interaction: discord.Interaction):
    await interaction.response.send_message(embed=discord.Embed(title="📜 Rules", description=_RULES, color=GOLD), ephemeral=True)


@info_g.command(name="faq", description="Frequently asked questions")
async def info_faq(interaction: discord.Interaction):
    e = discord.Embed(title="❓ FAQ", color=BLUE)
    e.add_field(name="How do I get a VPS?", value="Invite real members, then use `/claim` or `/buy`.", inline=False)
    e.add_field(name="Why do my invites become 0?", value="Claiming a VPS uses all your invites. Earn new ones for `/renew` and `/upgrade`.", inline=False)
    e.add_field(name="Can I run Docker?", value="Yes - every LXC VPS has Docker installed (`/docker status`).", inline=False)
    e.add_field(name="How do I open my server's port?", value="`/port_add` (Minecraft, game servers...).", inline=False)
    e.add_field(name="My VPS is stopped?", value=f"It may have expired. `/renew` within {EXPIRE_GRACE_DAYS} days.", inline=False)
    await interaction.response.send_message(embed=e, ephemeral=True)


@info_g.command(name="howto", description="Step by step: get and use your VPS")
async def info_howto(interaction: discord.Interaction):
    e = discord.Embed(title="🚀 How to get your VPS", color=GREEN, description=(
        "1️⃣ Invite real members - `/invites` shows your score\n"
        "2️⃣ `/plans` to see plans, then `/claim` or `/buy`\n"
        "3️⃣ `/vouch` once, then `/start` - the shell link arrives in your DM\n"
        "4️⃣ `/manage` is your control panel (start, stop, tools, upgrade)\n"
        f"5️⃣ `/renew` every {RENEW_DAYS} days, `/upgrade` for a bigger plan"))
    await interaction.response.send_message(embed=e, ephemeral=True)


@info_g.command(name="nodes", description="Which nodes are online and how many VPS they host")
async def info_nodes(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    db = load()
    ns = sorted_nodes(db)
    if not ns:
        return await interaction.followup.send("No nodes yet.", ephemeral=True)
    alive = await asyncio.gather(*(_node_alive(n) for n in ns[:25]))
    lines = []
    for n, ok in zip(ns, alive):
        cnt = sum(1 for v in db["vps"].values() if str(v.get("node_id")) == n["id"])
        lines.append(f"{'🟢' if ok else '🔴'} **{node_label(n)}** • {cnt} VPS • {'LXC' if _node_lxc(n['id']) else 'Docker'}")
    await interaction.followup.send(embed=discord.Embed(title="🌐 Nodes", description="\n".join(lines), color=BLUE), ephemeral=True)


tree.add_command(info_g)


# =====================================================
#                       /fun
# =====================================================
fun_g = app_commands.Group(name="fun", description="Games and small utilities")
_JOKES = ["Why do programmers prefer dark mode? Because light attracts bugs.",
          "There are 10 kinds of people: those who understand binary and those who don't.",
          "A SQL query walks into a bar, sees two tables and asks: 'Can I join you?'",
          "It works on my machine! - every developer ever.",
          "!false - it's funny because it's true."]
_QUOTES = ["Talk is cheap. Show me the code. - Linus Torvalds",
           "First, solve the problem. Then, write the code. - John Johnson",
           "Simplicity is the soul of efficiency. - Austin Freeman",
           "Make it work, make it right, make it fast. - Kent Beck"]
_FACTS = ["The first computer bug was a real moth found in a relay in 1947.",
          "Linux powers the vast majority of web servers and all of the top supercomputers.",
          "The first domain name ever registered was symbolics.com (1985).",
          "The '@' sign in email addresses was chosen by Ray Tomlinson in 1971."]
_BALL = ["Yes.", "No.", "Maybe.", "Definitely!", "Ask again later.", "I doubt it.", "Absolutely.", "Not a chance."]


@fun_g.command(name="coinflip", description="Flip a coin")
async def fun_coin(interaction: discord.Interaction):
    await interaction.response.send_message(random.choice(["🪙 **Heads**", "🪙 **Tails**"]))


@fun_g.command(name="dice", description="Roll a dice")
@app_commands.describe(sides="Number of sides (default 6)")
async def fun_dice(interaction: discord.Interaction, sides: app_commands.Range[int, 2, 1000] = 6):
    await interaction.response.send_message(f"🎲 You rolled **{random.randint(1, sides)}** (d{sides})")


@fun_g.command(name="eightball", description="Ask the magic 8-ball")
@app_commands.describe(question="Your question")
async def fun_ball(interaction: discord.Interaction, question: app_commands.Range[str, 1, 200]):
    await interaction.response.send_message(f"🎱 **{question}**\n{random.choice(_BALL)}")


@fun_g.command(name="choose", description="Pick one option for you")
@app_commands.describe(options="Options separated by commas, e.g. pizza, burger, pasta")
async def fun_choose(interaction: discord.Interaction, options: app_commands.Range[str, 1, 300]):
    opts = [o.strip() for o in options.split(",") if o.strip()]
    if len(opts) < 2:
        return await interaction.response.send_message("❌ Give at least 2 options separated by commas.", ephemeral=True)
    await interaction.response.send_message(f"🤔 I choose: **{random.choice(opts)}**")


@fun_g.command(name="rps", description="Play rock paper scissors")
@app_commands.describe(choice="Your move")
@app_commands.choices(choice=[app_commands.Choice(name="Rock", value="rock"),
                              app_commands.Choice(name="Paper", value="paper"),
                              app_commands.Choice(name="Scissors", value="scissors")])
async def fun_rps(interaction: discord.Interaction, choice: str):
    bot_move = random.choice(["rock", "paper", "scissors"])
    wins = {("rock", "scissors"), ("paper", "rock"), ("scissors", "paper")}
    res = "🤝 Draw!" if choice == bot_move else ("🏆 You win!" if (choice, bot_move) in wins else "😈 I win!")
    await interaction.response.send_message(f"You: **{choice}** • Me: **{bot_move}**\n{res}")


@fun_g.command(name="random", description="Random number between two values")
@app_commands.describe(low="Lowest number", high="Highest number")
async def fun_random(interaction: discord.Interaction, low: int = 1, high: int = 100):
    if low > high:
        low, high = high, low
    await interaction.response.send_message(f"🔢 **{random.randint(low, high)}** (between {low} and {high})")


@fun_g.command(name="joke", description="A programmer joke")
async def fun_joke(interaction: discord.Interaction):
    await interaction.response.send_message("😄 " + random.choice(_JOKES))


@fun_g.command(name="quote", description="A coding quote")
async def fun_quote(interaction: discord.Interaction):
    await interaction.response.send_message("💬 " + random.choice(_QUOTES))


@fun_g.command(name="fact", description="A tech fact")
async def fun_fact(interaction: discord.Interaction):
    await interaction.response.send_message("📚 " + random.choice(_FACTS))


@fun_g.command(name="password", description="Generate a strong random password (only you see it)")
@app_commands.describe(length="Length 8-64 (default 16)")
async def fun_password(interaction: discord.Interaction, length: app_commands.Range[int, 8, 64] = 16):
    alphabet = "abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789!@#$%^&*-_"
    pw = "".join(secrets.choice(alphabet) for _ in range(length))
    await interaction.response.send_message(f"🔐 ||`{pw}`||", ephemeral=True)


@fun_g.command(name="uuid", description="Generate a random UUID")
async def fun_uuid(interaction: discord.Interaction):
    await interaction.response.send_message(f"🆔 `{uuid.uuid4()}`", ephemeral=True)


@fun_g.command(name="hash", description="Hash a text (md5, sha1, sha256, sha512)")
@app_commands.describe(text="Text to hash", algo="Algorithm")
@app_commands.choices(algo=[app_commands.Choice(name=a, value=a) for a in ("md5", "sha1", "sha256", "sha512")])
async def fun_hash(interaction: discord.Interaction, text: app_commands.Range[str, 1, 500], algo: str = "sha256"):
    digest = hashlib.new(algo, text.encode()).hexdigest()
    await interaction.response.send_message(f"#️⃣ **{algo}**\n```{digest}```", ephemeral=True)


@fun_g.command(name="base64", description="Encode or decode base64")
@app_commands.describe(mode="encode or decode", text="Text")
@app_commands.choices(mode=[app_commands.Choice(name="encode", value="encode"), app_commands.Choice(name="decode", value="decode")])
async def fun_b64(interaction: discord.Interaction, mode: str, text: app_commands.Range[str, 1, 800]):
    try:
        out = (base64.b64encode(text.encode()).decode() if mode == "encode"
               else base64.b64decode(text.encode(), validate=True).decode("utf-8", "replace"))
    except Exception:
        return await interaction.response.send_message("❌ That is not valid base64.", ephemeral=True)
    await interaction.response.send_message(f"```{out[:1800]}```", ephemeral=True)


_CALC_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
             ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow,
             ast.USub: operator.neg, ast.UAdd: operator.pos}


def _calc_eval(node):
    if isinstance(node, ast.Expression):
        return _calc_eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _CALC_OPS:
        a, b = _calc_eval(node.left), _calc_eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(b) > 100:
            raise ValueError("exponent too large")
        res = _CALC_OPS[type(node.op)](a, b)
    elif isinstance(node, ast.UnaryOp) and type(node.op) in _CALC_OPS:
        res = _CALC_OPS[type(node.op)](_calc_eval(node.operand))
    else:
        raise ValueError("unsupported expression")
    if abs(res) > 10 ** 200:
        raise ValueError("number too large")
    return res


@fun_g.command(name="calc", description="Calculator, e.g. (5+3)*2")
@app_commands.describe(expression="Math expression")
async def fun_calc(interaction: discord.Interaction, expression: app_commands.Range[str, 1, 100]):
    try:
        res = _calc_eval(ast.parse(expression.strip(), mode="eval"))
    except ZeroDivisionError:
        return await interaction.response.send_message("❌ Division by zero.", ephemeral=True)
    except Exception as ex:
        return await interaction.response.send_message(f"❌ {ex}", ephemeral=True)
    await interaction.response.send_message(f"🧮 `{expression}` = **{res}**")


@fun_g.command(name="poll", description="Create a quick yes/no poll")
@app_commands.describe(question="Poll question")
async def fun_poll(interaction: discord.Interaction, question: app_commands.Range[str, 1, 250]):
    await interaction.response.send_message(embed=discord.Embed(title="📊 Poll", description=question, color=PURPLE))
    try:
        msg = await interaction.original_response()
        await msg.add_reaction("👍")
        await msg.add_reaction("👎")
    except discord.HTTPException:
        pass


async def _remind_later(user_id, minutes, text):
    await asyncio.sleep(minutes * 60)
    await _dm_user(user_id, discord.Embed(title="⏰ Reminder", description=text, color=GOLD))


@fun_g.command(name="remind", description="Get a DM reminder later (lost if the bot restarts)")
@app_commands.describe(minutes="In how many minutes (1-1440)", text="Reminder text")
async def fun_remind(interaction: discord.Interaction, minutes: app_commands.Range[int, 1, 1440],
                     text: app_commands.Range[str, 1, 300]):
    _bg(_remind_later(interaction.user.id, minutes, text))
    await interaction.response.send_message(f"⏰ OK, I will DM you in **{minutes} min**.", ephemeral=True)


@fun_g.command(name="reverse", description="Reverse a text")
@app_commands.describe(text="Text")
async def fun_reverse(interaction: discord.Interaction, text: app_commands.Range[str, 1, 300]):
    await interaction.response.send_message(text[::-1])


tree.add_command(fun_g)


# =====================================================
#                  /sys  (admins only)
# =====================================================
class _AdminGroup(app_commands.Group):
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return is_admin(interaction)


sys_g = _AdminGroup(name="sys", description="[Admin] Broadcast, search, block, maintenance, LXC tools")


@sys_g.command(name="broadcast", description="DM a message to every VPS owner")
@app_commands.describe(message="Message")
async def sys_broadcast(interaction: discord.Interaction, message: app_commands.Range[str, 1, 1500]):
    await interaction.response.defer(ephemeral=True)
    owners = sorted({v["owner"] for v in load()["vps"].values()})
    e = discord.Embed(title="📢 Announcement", description=message, color=GOLD)
    e.set_footer(text=f"{BOT_NAME} • from the staff")
    sent = 0
    for uid in owners:
        if await _dm_user(uid, e):
            sent += 1
        await asyncio.sleep(0.6)
    await interaction.followup.send(f"✅ Sent to **{sent}/{len(owners)}** VPS owners.", ephemeral=True)


@sys_g.command(name="announce", description="Post an announcement embed in a channel")
@app_commands.describe(title="Title", message="Message", channel="Channel (default: here)")
async def sys_announce(interaction: discord.Interaction, title: app_commands.Range[str, 1, 200],
                       message: app_commands.Range[str, 1, 3000], channel: discord.TextChannel = None):
    ch = channel or interaction.channel
    try:
        await ch.send(embed=discord.Embed(title=title, description=message, color=BLUE))
    except discord.HTTPException as ex:
        return await interaction.response.send_message(f"❌ Could not post: {ex}", ephemeral=True)
    await interaction.response.send_message("✅ Posted.", ephemeral=True)


def _vps_line(c, v):
    return (f"`{c}` • <@{v['owner']}> • {v.get('nick') or v.get('plan', '-')} • "
            f"{'LXC' if v.get('engine') == 'lxc' else 'Docker/local'}")


@sys_g.command(name="vps_search", description="Find a VPS by ID, owner ID or nickname")
@app_commands.describe(query="Part of the VPS ID, owner ID or nickname")
async def sys_search(interaction: discord.Interaction, query: app_commands.Range[str, 1, 60]):
    q = query.lower().strip("<@!>")
    hits = [(c, v) for c, v in load()["vps"].items()
            if q in c.lower() or q == v["owner"] or q in str(v.get("nick", "")).lower()]
    await interaction.response.send_message("\n".join(_vps_line(c, v) for c, v in hits[:20]) or "📭 Nothing found.", ephemeral=True)


@sys_g.command(name="vps_info", description="Full details of any VPS")
@app_commands.describe(container_id="Container ID")
@app_commands.autocomplete(container_id=cid_autocomplete)
async def sys_vps_info(interaction: discord.Interaction, container_id: str):
    v = load()["vps"].get(container_id)
    if not v:
        return await interaction.response.send_message("❌ VPS not found.", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    running = await vm_running(container_id)
    e = discord.Embed(title=f"🖥️ {container_id}", color=GREEN if running else RED)
    e.add_field(name="👤 Owner", value=f"<@{v['owner']}>")
    e.add_field(name="⚡ State", value="🟢 Running" if running else "🔴 Stopped")
    e.add_field(name="🧱 Engine", value=_engine_name(v))
    e.add_field(name="🌐 Node", value=f"`{v.get('node', '-')}`")
    e.add_field(name="🧩 Plan", value=v.get("plan", "-"))
    e.add_field(name="⏳ Expiry", value=expiry_text(v))
    e.add_field(name="💾 Resources", value=res_str(v) or "-", inline=False)
    await interaction.followup.send(embed=e, ephemeral=True)


@sys_g.command(name="user_vps", description="List all VPS of a user")
@app_commands.describe(user="User")
async def sys_user_vps(interaction: discord.Interaction, user: discord.User):
    mine = [(c, v) for c, v in load()["vps"].items() if v["owner"] == str(user.id)]
    await interaction.response.send_message("\n".join(_vps_line(c, v) for c, v in mine) or "📭 No VPS.", ephemeral=True)


@sys_g.command(name="transfer", description="Give a VPS to another user")
@app_commands.describe(container_id="Container ID", user="New owner")
@app_commands.autocomplete(container_id=cid_autocomplete)
async def sys_transfer(interaction: discord.Interaction, container_id: str, user: discord.Member):
    db = load()
    v = db["vps"].get(container_id)
    if not v:
        return await interaction.response.send_message("❌ VPS not found.", ephemeral=True)
    old = v["owner"]
    v["owner"] = str(user.id)
    save(db)
    await _dm_user(user.id, discord.Embed(title="🎁 A VPS was transferred to you", color=GREEN,
                                          description=f"VPS `{container_id}` is now yours. Open `/manage`."))
    await interaction.response.send_message(f"✅ `{container_id}` moved from <@{old}> to {user.mention}.", ephemeral=True)


@sys_g.command(name="block", description="Block a user from using the bot")
@app_commands.describe(user="User", reason="Reason (optional)")
async def sys_block(interaction: discord.Interaction, user: discord.User, reason: app_commands.Range[str, 0, 200] = ""):
    if user.id in OWNER_IDS:
        return await interaction.response.send_message("❌ You cannot block an owner.", ephemeral=True)
    db = load()
    db.setdefault("blocked", {})[str(user.id)] = reason
    save(db)
    await interaction.response.send_message(f"⛔ {user.mention} is blocked.", ephemeral=True)


@sys_g.command(name="unblock", description="Unblock a user")
@app_commands.describe(user="User")
async def sys_unblock(interaction: discord.Interaction, user: discord.User):
    db = load()
    ok = (db.get("blocked") or {}).pop(str(user.id), None) is not None
    save(db)
    await interaction.response.send_message("✅ Unblocked." if ok else "ℹ️ That user was not blocked.", ephemeral=True)


@sys_g.command(name="blocked", description="List blocked users")
async def sys_blocked(interaction: discord.Interaction):
    b = load().get("blocked") or {}
    await interaction.response.send_message("\n".join(f"<@{u}> {r}" for u, r in b.items()) or "📭 Nobody is blocked.", ephemeral=True)


@sys_g.command(name="maintenance", description="Turn maintenance mode on/off (only admins can use the bot)")
@app_commands.describe(mode="on or off")
@app_commands.choices(mode=[app_commands.Choice(name="on", value="on"), app_commands.Choice(name="off", value="off")])
async def sys_maintenance(interaction: discord.Interaction, mode: str):
    db = load()
    db["maintenance"] = mode == "on"
    save(db)
    await interaction.response.send_message(f"🛠️ Maintenance mode **{mode.upper()}**.", ephemeral=True)


async def _node_arg(interaction, node):
    n = find_node(load(), node)
    if n is None:
        await interaction.followup.send("❌ Node not found. See `/nodes`.", ephemeral=True)
    return n


@sys_g.command(name="node_stats", description="CPU, RAM, disk and load of a node")
@app_commands.describe(node="Node name")
@app_commands.autocomplete(node=node_autocomplete)
async def sys_node_stats(interaction: discord.Interaction, node: str):
    await interaction.response.defer(ephemeral=True)
    n = await _node_arg(interaction, node)
    if n is None:
        return
    rc, out = await node_exec(n, ["bash", "-c", 'echo "CPU cores: $(nproc)"; free -h | head -2; df -h / | tail -1; uptime'], timeout=60)
    await interaction.followup.send(embed=discord.Embed(title=f"📡 {node_label(n)}", description=_codeblock(out), color=BLUE), ephemeral=True)


@sys_g.command(name="lxc_list", description="List the LXC containers on a node")
@app_commands.describe(node="Node name")
@app_commands.autocomplete(node=node_autocomplete)
async def sys_lxc_list(interaction: discord.Interaction, node: str):
    await interaction.response.defer(ephemeral=True)
    n = await _node_arg(interaction, node)
    if n is None:
        return
    if not _node_lxc(n["id"]):
        return await interaction.followup.send("ℹ️ This node does not run LXC. Use `/sys lxc_setup`.", ephemeral=True)
    rc, out = await lx(n["id"], "list", "-c", "ns4", timeout=60)
    await interaction.followup.send(embed=discord.Embed(title=f"🧱 LXC on {node_label(n)}", description=_codeblock(out), color=BLUE), ephemeral=True)


@sys_g.command(name="lxc_setup", description="[Owner] Install LXC (Incus) on a node so it hosts LXC VPS")
@app_commands.describe(node="Node name")
@app_commands.autocomplete(node=node_autocomplete)
async def sys_lxc_setup(interaction: discord.Interaction, node: str):
    global LXC_LOCAL_BIN
    if not is_owner(interaction):
        return await interaction.response.send_message("❌ Only owners can install software on a node.", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    n = await _node_arg(interaction, node)
    if n is None:
        return
    p = Panel(interaction, f"🧱 Installing LXC on {node_label(n)}", ephemeral=True)
    await p.show(5, "📥 Installing Incus + preparing storage/network (5-15 min)...")
    rc, out = await p.run(node_exec(n, ["bash", "-c", LXC_HOST_SCRIPT], timeout=2400), 10, "⚙️ Installing...", cap=90, step=2)
    if rc != 0 or "LXC_READY" not in out:
        return await p.fail(f"LXC setup failed:\n{_codeblock(out[-1500:], 1500)}")
    b = await _node_detect_lxc(n)
    db = load()
    if n.get("type") == "ssh":
        if b and n["id"] in db["nodes"]:
            db["nodes"][n["id"]]["lxc"], db["nodes"][n["id"]]["lxc_bin"] = True, b
            save(db)
    elif b:
        LXC_LOCAL_BIN = b
    await p.show(100, f"✅ LXC ready ({b or 'check logs'}). New VPS on this node are LXC with Docker inside.", color=GREEN)


@sys_g.command(name="lxc_detect", description="Re-check which nodes can run LXC")
async def sys_lxc_detect(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    await _lxc_redetect_all()
    db = load()
    lines = [f"{'🧱 LXC' if _node_lxc(n['id']) else '🐳 Docker'} — {node_label(n)}" for n in sorted_nodes(db)]
    await interaction.followup.send("\n".join(lines) or "No nodes.", ephemeral=True)


@sys_g.command(name="errors", description="Show the last bot errors")
async def sys_errors(interaction: discord.Interaction):
    await interaction.response.send_message(_codeblock("\n".join(ERRORS[-8:]) or "No errors recorded."), ephemeral=True)


@sys_g.command(name="sweep", description="Run the expiry + trial checks right now")
async def sys_sweep(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    await _expiry_sweep()
    await _trial_sweep()
    await interaction.followup.send("✅ Done.", ephemeral=True)


@sys_g.command(name="db_backup", description="[Owner] Send the database file to your DM")
async def sys_db_backup(interaction: discord.Interaction):
    if not is_owner(interaction):
        return await interaction.response.send_message("❌ Only owners can export the database (it holds secrets).", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    try:
        await interaction.user.send(file=discord.File(DB_FILE, filename="vps_db_backup.json"))
    except (discord.Forbidden, discord.HTTPException, FileNotFoundError) as ex:
        return await interaction.followup.send(f"❌ Could not send: {ex}", ephemeral=True)
    await interaction.followup.send("✅ Sent to your DM. Keep it private!", ephemeral=True)


@sys_g.command(name="rename_node", description="Rename a node")
@app_commands.describe(node="Node name", new_name="New name")
@app_commands.autocomplete(node=node_autocomplete)
async def sys_rename_node(interaction: discord.Interaction, node: str, new_name: app_commands.Range[str, 1, 20]):
    db = load()
    n = find_node(db, node)
    if n is None:
        return await interaction.response.send_message("❌ Node not found.", ephemeral=True)
    new = new_name.strip().upper()
    if any(node_label(x).lower() == new.lower() and x["id"] != n["id"] for x in db["nodes"].values()):
        return await interaction.response.send_message("❌ That name is already used.", ephemeral=True)
    db["nodes"][n["id"]]["name"] = new
    save(db)
    await interaction.response.send_message(f"✅ Node renamed to **{new}**.", ephemeral=True)


tree.add_command(sys_g)


# =====================================================
#                  /help (interactive menu)
# =====================================================
def _cmd_index():
    """{'vps info': 'description', ...} read live from the registered slash commands, so /help is never out of date."""
    idx = {}
    try:
        for c in tree.walk_commands():
            idx[c.qualified_name] = re.sub(r"^\[[^\]]*\]\s*", "", (c.description or "").strip())
    except Exception:
        pass
    return idx


def _cmd_fields(idx, title, names, note=""):
    """Turn command names into 1+ embed fields: one line per command with its description."""
    lines = []
    for n in names:
        if idx and n not in idx:
            continue
        d = idx.get(n, "")
        lines.append(f"`/{n}` — {d}"[:160] if d else f"`/{n}`")
    if not lines:
        return []
    out, cur = [], note + ("\n" if note else "")
    for ln in lines:
        if len(cur) + len(ln) + 1 > 1000:
            out.append(cur.rstrip())
            cur = ""
        cur += ln + "\n"
    out.append(cur.rstrip())
    return [(title if k == 0 else f"{title} (cont.)", v) for k, v in enumerate(out)]


def _help_pages(admin, owner, trial):
    idx = _cmd_index()

    def page(title, desc, sections, color=BLUE):
        e = discord.Embed(title=title, description=desc, color=color)
        for sec in sections:
            if isinstance(sec[1], str):          # plain (name, text) field
                e.add_field(name=sec[0], value=sec[1][:1024], inline=False)
            else:                                # (name, [commands])
                for n, v in _cmd_fields(idx, sec[0], sec[1]):
                    e.add_field(name=n, value=v, inline=False)
        return e

    total, running = _vps_counts()
    P = {}
    P["home"] = ("Home", "🏠", "Overview and quick start", page(
        f"✨ {BOT_NAME} — Help Center",
        "Get a **Linux VPS** (LXC / Docker, with root) and manage it fully from Discord.\n"
        f"> 📦 **{total}** VPS created   •   🖥️ **{running}** running\n\n"
        "Pick a category from the menu below, or use ◀ ▶ to flip through the pages.",
        [("⚡ Quick start",
          "**1.** `/claim` or `/buy` — get your VPS\n"
          "**2.** `/manage` — control panel with buttons (start, stop, SSH, rebuild)\n"
          "**3.** `/tool cpu` `/tool ram` — check what your VPS can do"),
         ("📂 Categories",
          "🖥️ **VPS** • 🧰 **Tools** • 📦 **Install** • 🐳 **Docker**\n"
          "💎 **Plans & Invites** • ℹ️ **Info** • 🎮 **Fun**" + (" • 🧪 **Staff**" if (admin or trial) else "")
          + (" • 🛠️ **Admin**" if admin else "") + (" • 👑 **Owner**" if owner else "")),
         ("💡 Tip", "Type `/` in the chat to see every command with its description.")]))
    P["vps"] = ("VPS", "🖥️", "Start, stop, SSH, ports, rebuild, snapshots", page(
        "🖥️ Your VPS", "Everything about your VPS. Easiest way: **`/manage`** (buttons).", [
            ("🎛️ Control", ["manage", "panel", "list", "status", "start", "stop", "restart", "rebuild", "delete", "regen_sshx", "ssh_info", "vouch"]),
            ("🌐 Network & ports", ["ip", "port_add", "port_list", "port_remove"]),
            ("🧩 More (`/vps ...`)", ["vps info", "vps exec", "vps files", "vps nick", "vps password",
                                     "vps snapshot_create", "vps snapshot_list", "vps snapshot_restore", "vps snapshot_delete"])], BLUE))
    P["tools"] = ("Tools", "🧰", "CPU, RAM, disk, network, logs...", page(
        "🧰 System tools", "Run inside your VPS (it must be running).", [
            ("📊 Info", ["tool cpu", "tool ram", "tool disk", "tool uptime", "tool os", "tool network", "tool listening",
                         "tool processes", "tool services", "tool failed", "tool logs"]),
            ("🧪 Tests", ["tool speedtest", "tool ping", "tool dns"]),
            ("🧹 Maintenance", ["tool update", "tool cleanup"])], 0x06B6D4))
    P["install"] = ("Install", "📦", "One-click software installers", page(
        "📦 One-click installers", "Installs inside your VPS with apt.", [
            ("Available", ["install docker", "install nodejs", "install python", "install java", "install nginx",
                           "install mariadb", "install redis", "install golang", "install tmux"])], 0x10B981))
    P["docker"] = ("Docker", "🐳", "Docker inside your VPS", page(
        "🐳 Docker", "LXC VPS come with Docker. If it is broken run `/install docker`.", [
            ("Commands", ["docker status", "docker ps", "docker images", "docker cleanup", "docker restart"])], 0x2496ED))
    P["plans"] = ("Plans & Invites", "💎", "Invites, plans, renew, upgrade", page(
        "💎 Plans & Invites", "Invite friends, collect invites, claim or upgrade your VPS.", [
            ("🎟️ Invites", ["invites", "i", "plans", "leaderboard"]),
            ("🛒 Get / keep", ["claim", "buy", "renew", "upgrade"]),
            ("ℹ️ How it works", f"• Claiming resets your invites to 0\n• `/renew` gives **+{RENEW_DAYS} days** for **{RENEW_COST} invites**\n• `/upgrade` — you only pay the difference")], GOLD))
    P["info"] = ("Info", "ℹ️", "Bot and server info", page(
        "ℹ️ Information", "", [
            ("Commands", ["info ping", "info about", "info stats", "info serverinfo", "info userinfo", "info avatar",
                          "info membercount", "info time", "info botinvite", "info rules", "info faq", "info howto", "info nodes", "botinfo"])], 0x64748B))
    P["fun"] = ("Fun", "🎮", "Games and utilities", page(
        "🎮 Fun & utilities", "", [
            ("🎲 Games", ["fun coinflip", "fun dice", "fun eightball", "fun choose", "fun rps", "fun random", "fun joke", "fun quote", "fun fact", "fun poll"]),
            ("🔧 Utilities", ["fun password", "fun uuid", "fun hash", "fun base64", "fun calc", "fun remind", "fun reverse"])], PURPLE))
    if trial and not admin:
        P["trial"] = ("Trial Staff", "🧪", "What you can do", page("🧪 Trial Staff", "", [("✅ Allowed", TRIAL_CAN), ("⛔ Not allowed", TRIAL_CANNOT)], GOLD))
    if admin:
        P["admin"] = ("Admin", "🛠️", "Deploy, nodes, plans, system", page("🛠️ Admin", "Staff-only commands.", [
            ("🚀 VPS", ["admin_deploy", "admin_start", "admin_stop", "admin_regen_sshx", "admin_delete", "admin_list", "extend"]),
            ("🎟️ Invites", ["add_invites", "remove_invites"]),
            ("🖧 Nodes & plans", ["add_node", "node_connect", "edit_node", "remove_node", "nodes", "ptero", "edit_tier", "add_plan", "remove_plan"]),
            ("👥 Staff", ["add_trial_staff", "remove_trial_staff", "list_trial_staff"]),
            ("⚙️ System (`/sys ...`)", ["sys broadcast", "sys announce", "sys vps_search", "sys vps_info", "sys user_vps", "sys transfer",
                                        "sys block", "sys unblock", "sys blocked", "sys maintenance", "sys node_stats", "sys lxc_list",
                                        "sys lxc_setup", "sys lxc_detect", "sys errors", "sys sweep", "sys db_backup", "sys rename_node"])], RED))
    if owner:
        P["owner"] = ("Owner", "👑", "Owner-only commands", page("👑 Owner", "", [
            ("Commands", ["add_admin", "remove_admin", "list_admins", "promote_staff", "owner_stats", "delete_user_vps", "stop_all", "reset_invites"])], GOLD))
    return P


class HelpSelect(discord.ui.Select):
    def __init__(self, pages, owner_id, current="home"):
        self.pages, self.owner_id = pages, owner_id
        opts = [discord.SelectOption(label=lbl, value=k, emoji=emo, description=desc[:100], default=(k == current))
                for k, (lbl, emo, desc, _e) in pages.items()]
        super().__init__(placeholder="📚 Choose a help category", options=opts[:25], row=0)

    async def callback(self, interaction: discord.Interaction):
        await self.view.show(interaction, self.values[0])


class HelpView(discord.ui.View):
    def __init__(self, pages, owner_id):
        super().__init__(timeout=300)
        self.pages, self.owner_id, self.keys, self.cur, self.message = pages, owner_id, list(pages), "home", None
        self._build()

    def _build(self):
        self.clear_items()
        self.add_item(HelpSelect(self.pages, self.owner_id, self.cur))
        i = self.keys.index(self.cur)
        for label, key, style, dis, row in (
                ("◀ Back", self.keys[(i - 1) % len(self.keys)], discord.ButtonStyle.secondary, False, 1),
                ("🏠 Home", "home", discord.ButtonStyle.primary, self.cur == "home", 1),
                ("Next ▶", self.keys[(i + 1) % len(self.keys)], discord.ButtonStyle.secondary, False, 1)):
            b = discord.ui.Button(label=label, style=style, disabled=dis, row=row)
            async def cb(interaction, _k=key):
                await self.show(interaction, _k)
            b.callback = cb
            self.add_item(b)
        close = discord.ui.Button(label="✖ Close", style=discord.ButtonStyle.danger, row=1)
        async def close_cb(interaction):
            self.stop()
            await interaction.response.edit_message(view=None)
        close.callback = close_cb
        self.add_item(close)

    async def show(self, interaction, key):
        if interaction.user.id != self.owner_id:
            return await interaction.response.send_message("Run `/help` yourself to browse.", ephemeral=True)
        self.cur = key
        self._build()
        e = self.pages[key][3].copy()
        e.set_footer(text=f"{BOT_NAME} • Page {self.keys.index(key) + 1}/{len(self.keys)} • {self.pages[key][0]}")
        await interaction.response.edit_message(embed=e, view=self)

    async def on_timeout(self):
        try:
            if self.message:
                await self.message.edit(view=None)
        except Exception:
            pass


@tree.command(name="help", description="Interactive help menu with every command")
async def help_cmd(interaction: discord.Interaction):
    pages = _help_pages(is_admin(interaction), is_owner(interaction), is_trial_staff(interaction))
    view = HelpView(pages, interaction.user.id)
    e = pages["home"][3].copy()
    e.set_footer(text=f"{BOT_NAME} • Page 1/{len(pages)} • Home")
    await interaction.response.send_message(embed=e, view=view, ephemeral=True)
    try:
        view.message = await interaction.original_response()
    except Exception:
        pass


@tree.error
async def on_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, _SilentCheck):
        return
    if isinstance(error, app_commands.CheckFailure):
        msg = "❌ This command is not for you."
    else:
        err = getattr(error, "original", error)
        traceback.print_exception(type(err), err, err.__traceback__)
        try:
            ERRORS.append(f"{time.strftime('%H:%M:%S')} /{getattr(interaction.command, 'qualified_name', '?')}: {type(err).__name__}: {err}"[:300])
            del ERRORS[:-20]
        except Exception:
            pass
        msg = f"❌ Error: {err}"
    try:
        if interaction.response.is_done():
            await interaction.followup.send(msg[:1900], ephemeral=True)
        else:
            await interaction.response.send_message(msg[:1900], ephemeral=True)
    except discord.HTTPException:
        pass


if not TOKEN or TOKEN == "YOUR_BOT_TOKEN":
    sys.exit("❌ DISCORD_TOKEN is not set. Create a '.env' file in the bot folder: DISCORD_TOKEN=your_token")
if not OWNER_IDS:
    print("⚠️ OWNER_IDS is empty - the Discord app owner will be treated as owner automatically.")
if LXC_LOCAL_BIN:
    print(f"🧱 Backend: LXC ({LXC_LOCAL_BIN}) - every new VPS on this machine is an LXC system container with Docker inside")
elif USE_DOCKER:
    print("🐳 Backend: Docker (LXC not found - run setup-lxc.sh to get LXC VPS)")
else:
    print("🖥️ Backend: LOCAL (Docker not found). Each VPS is a separate folder + sshx session, no isolation or limits.")

bot.run(TOKEN.strip())
