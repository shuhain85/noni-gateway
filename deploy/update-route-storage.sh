#!/usr/bin/env bash
# Update only the existing preview management service, not any traffic service.
set -euo pipefail
umask 077
[[ $EUID -eq 0 && $# -eq 0 ]] || { echo 'Usage: sudo bash deploy/update-route-storage.sh'; exit 2; }
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
app=/opt/noni-gateway-auth; unit=noni-gateway-auth.service
[[ -f $app/server.py && -f /etc/noni-gateway-auth/auth.env && -f /etc/noni-gateway-auth/password.hash ]]
getent passwd noni-gateway-auth >/dev/null
systemctl is-active --quiet "$unit"
tmp=$(mktemp -d); trap 'rm -rf -- "$tmp"' EXIT
files=(server.py route_store.py status.html login.css panel.html panel.js panel.css)
for f in "${files[@]}"; do if [[ -f $app/$f ]]; then cp -p -- "$app/$f" "$tmp/$f"; fi; done
cp -p -- "/etc/systemd/system/$unit" "$tmp/unit"
rollback(){ set +e; for f in "${files[@]}"; do if [[ -f $tmp/$f ]]; then cp -p -- "$tmp/$f" "$app/$f"; else rm -f -- "$app/$f"; fi; done; cp -p -- "$tmp/unit" "/etc/systemd/system/$unit"; systemctl daemon-reload; systemctl restart "$unit"; echo 'Management update rolled back. Saved data was not removed.' >&2; }
trap 'rollback' ERR
install -o root -g root -m 0644 "$repo/auth/server.py" "$repo/auth/route_store.py" "$repo/auth/status.html" "$repo/auth/login.css" "$app/"
install -o root -g root -m 0644 "$repo/web/index.html" "$app/panel.html"
install -o root -g root -m 0644 "$repo/web/panel.js" "$repo/web/panel.css" "$app/"
install -o root -g root -m 0644 "$repo/deploy/$unit" "/etc/systemd/system/$unit"
systemctl daemon-reload
systemctl restart "$unit"
host=$(sed -n 's/^NONI_PREVIEW_HOST=//p' /etc/noni-gateway-auth/auth.env)
ready=false
for _ in {1..15}; do
    if curl --noproxy '*' -fsS --max-time 2 -H "Host: $host" http://127.0.0.1:9081/ | grep -Fq 'Saved draft routes'; then ready=true; break; fi
    sleep 1
done
$ready
[[ $(curl --noproxy '*' -s --max-time 5 -o /dev/null -w '%{http_code}' -H "Host: $host" http://127.0.0.1:9081/api/routes) == 401 ]]
trap - ERR
echo 'Management panel updated. Saved drafts preserved. Public routing unchanged.'
