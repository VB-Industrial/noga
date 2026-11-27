#!/usr/bin/env bash
# Run only for the confirmed Seeed CAN-FD HAT v2 / MCP251xfd 40 MHz.
# Configures CAN interfaces only; never enables a motor or flashes a controller.
set -euo pipefail
noga_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
noga_source="${1:-$noga_root/deploy/upstream/can_profile.py}"
noga_hash="a662bddb48a5e05bbfaf38171c1c45f773f2814ec16b0780b0d57543448ae6bb"
[[ "$EUID" -eq 0 ]] || { echo 'Run as root' >&2; exit 1; }
printf '%s  %s\n' "$noga_hash" "$noga_source" | sha256sum -c -
[[ -f /boot/firmware/current/overlays/seeed-can-fd-hat-v2.dtbo || -f /boot/firmware/overlays/seeed-can-fd-hat-v2.dtbo ]]
install -d -m 755 /opt/noga /var/backups/noga
cp -a /boot/firmware/config.txt "/var/backups/noga/config.txt.before-canhat.$(date +%Y%m%dT%H%M%S)"
if [[ -f /etc/systemd/system/canstarter.service ]]; then
  cp -a /etc/systemd/system/canstarter.service "/var/backups/noga/canstarter.service.$(date +%Y%m%dT%H%M%S)"
fi
install -m 644 "$noga_source" /opt/noga/can_profile.py
install -m 644 "$noga_root/deploy/systemd/canstarter.service" /etc/systemd/system/canstarter.service
if ! grep -Eq '^dtoverlay=seeed-can-fd-hat-v2([[:space:]]|$)' /boot/firmware/config.txt; then
  printf '\n[all]\n# Noga: same HAT as reference vrhand, 192.168.1.121\ndtoverlay=seeed-can-fd-hat-v2\n' >> /boot/firmware/config.txt
fi
systemctl daemon-reload
systemctl enable canstarter.service
printf 'CAN HAT overlay and 1M/4M service installed. Reboot after package operations finish.\n'
