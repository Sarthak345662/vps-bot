#!/usr/bin/env bash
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
# Repair an already-initialised Incus/LXD that has no root disk / network in the default profile
# (cause of: "Failed getting root disk: No root device could be found")
if ! $BIN profile show default 2>/dev/null | grep -qE '^\s+root:\s*$'; then
  POOL=$($BIN storage list --format csv 2>/dev/null | head -1 | cut -d, -f1)
  if [ -z "$POOL" ]; then POOL=default; $BIN storage create "$POOL" dir >/dev/null 2>&1 || true; fi
  $BIN profile device add default root disk path=/ pool="$POOL" >/dev/null 2>&1 || true
fi
if ! $BIN profile show default 2>/dev/null | grep -qE '^\s+type:\s*nic'; then
  NET=$($BIN network list --format csv 2>/dev/null | awk -F, '$2=="bridge" && toupper($3)=="YES"{print $1; exit}')
  if [ -z "$NET" ]; then [ "$BIN" = incus ] && NET=incusbr0 || NET=lxdbr0; $BIN network create "$NET" >/dev/null 2>&1 || true; fi
  $BIN profile device add default eth0 nic network="$NET" name=eth0 >/dev/null 2>&1 || true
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
