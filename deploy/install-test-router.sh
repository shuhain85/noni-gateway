#!/usr/bin/env bash
# Installs an isolated LAN test router. Never changes production HAProxy or NAT.
set -euo pipefail
umask 077
[[ $EUID -eq 0 && $# -eq 1 && -f $1 ]] || { echo 'Usage: sudo bash deploy/install-test-router.sh BINARY'; exit 2; }
binary=$1
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
getent group noni-gateway-auth >/dev/null
systemctl is-active --quiet noni-gateway-auth.service
for p in /opt/noni-gateway-router /etc/noni-gateway-router /var/lib/noni-gateway-router /var/lib/noni-gateway-router-status; do
    [[ ! -e $p ]] || { echo "Already installed or partial install: $p"; exit 1; }
done
units=(noni-gateway-public-router.service noni-gateway-test-router.service noni-gateway-router-apply.socket noni-gateway-router-apply@.service)
for unit in "${units[@]}"; do [[ ! -e /etc/systemd/system/$unit ]] || exit 1; done
tmp=$(mktemp -d); trap 'rm -rf -- "$tmp"' EXIT
PYTHONDONTWRITEBYTECODE=1 python3 - "$repo/router" > "$tmp/settings.json" <<'PY'
import json,sys,subprocess
sys.path.insert(0,sys.argv[1])
from apply import detect_settings,interfaces
from pathlib import Path
env=Path('/etc/noni-gateway-auth/auth.env').read_text().splitlines()
hosts=[line.split('=',1)[1] for line in env if line.startswith('NONI_PREVIEW_HOST=')]
if len(hosts)!=1: raise SystemExit('Cannot identify existing management address.')
raw=detect_settings(hosts[0],interfaces())
if subprocess.check_output(['ss','-Hlt','( sport = :18080 or sport = :18443 )']).strip(): raise SystemExit('Test ports already occupied.')
print(json.dumps(raw))
PY
/usr/sbin/haproxy -v >/dev/null
if ! getent passwd noni-gateway-route >/dev/null; then useradd --system --user-group --no-create-home --shell /usr/sbin/nologin noni-gateway-route; fi
rollback(){ set +e; systemctl disable --now noni-gateway-router-apply.socket; for unit in "${units[@]}"; do rm -f "/etc/systemd/system/$unit"; done; systemctl daemon-reload; rm -rf /opt/noni-gateway-router /etc/noni-gateway-router /var/lib/noni-gateway-router /var/lib/noni-gateway-router-status; echo 'Test router installation rolled back.' >&2; }
trap 'rollback' ERR
install -d -o root -g root -m 0755 /opt/noni-gateway-router
install -d -o root -g noni-gateway-auth -m 0750 /etc/noni-gateway-router
install -d -o root -g noni-gateway-route -m 0750 /var/lib/noni-gateway-router
install -d -o root -g noni-gateway-auth -m 0750 /var/lib/noni-gateway-router-status
install -o root -g root -m 0755 "$binary" /opt/noni-gateway-router/noni-gateway
install -o root -g root -m 0644 "$repo/router/apply.py" /opt/noni-gateway-router/apply.py
install -o root -g noni-gateway-auth -m 0640 "$tmp/settings.json" /etc/noni-gateway-router/settings.json
for unit in "${units[@]}"; do install -o root -g root -m 0644 "$repo/deploy/$unit" "/etc/systemd/system/$unit"; done
systemctl daemon-reload
systemctl enable --now noni-gateway-router-apply.socket
systemctl is-active --quiet noni-gateway-router-apply.socket
trap - ERR
echo 'Detected network settings:'
cat /etc/noni-gateway-router/settings.json
echo 'LAN test apply socket ready. Test router is not started; public routing unchanged.'
