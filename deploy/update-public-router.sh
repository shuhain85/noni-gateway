#!/usr/bin/env bash
# Installs support only. Does not start or restart any routing listener.
set -euo pipefail
[[ $EUID -eq 0 && $# -eq 0 ]] || { echo 'Usage: sudo bash deploy/update-public-router.sh'; exit 2; }
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
app=/opt/noni-gateway-router
test -f "$app/apply.py"
systemctl is-active --quiet noni-gateway-router-apply.socket
systemctl is-active --quiet noni-gateway-test-router.service
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
cp -p "$app/apply.py" "$tmp/apply.py"
unit=/etc/systemd/system/noni-gateway-public-router.service
[[ ! -e $unit ]] || cp -p "$unit" "$tmp/public.service"
rollback(){ set +e; cp -p "$tmp/apply.py" "$app/apply.py"; if [[ -e $tmp/public.service ]]; then cp -p "$tmp/public.service" "$unit"; else rm -f "$unit"; fi; systemctl daemon-reload; echo 'Public router support update rolled back.' >&2; }
trap 'rollback' ERR
install -o root -g root -m 0644 "$repo/router/apply.py" "$app/apply.py"
install -o root -g root -m 0644 "$repo/deploy/noni-gateway-public-router.service" "$unit"
systemctl daemon-reload
trap - ERR
bash "$repo/deploy/update-route-storage.sh"
echo 'Public routing support installed. Open web panel to explicitly activate ports 80/443. No router forwarding changed.'
