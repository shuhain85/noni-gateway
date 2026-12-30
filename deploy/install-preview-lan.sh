#!/usr/bin/env bash
# First installation only. Never edit or restart the existing HAProxy service.
set -euo pipefail
[[ $EUID -eq 0 && $# -eq 3 ]] || { echo 'Usage: sudo bash deploy/install-preview-lan.sh PANEL_BINARY LAN_IP TRUSTED_CIDR'; exit 2; }
binary=$1; lan=$2; network=$3
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
[[ -f $binary && -x $binary ]] || { echo 'Build the panel first.'; exit 2; }
for cmd in python3 ip ss curl systemctl useradd getent; do command -v "$cmd" >/dev/null; done
[[ -x /usr/sbin/haproxy ]]
python3 - "$lan" "$network" <<'PY'
import ipaddress, sys
ip = ipaddress.IPv4Address(sys.argv[1]); net = ipaddress.IPv4Network(sys.argv[2], strict=True)
private = [ipaddress.IPv4Network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')]
assert net.prefixlen >= 24 and ip in net and ip not in (net.network_address, net.broadcast_address) and any(net.subnet_of(p) for p in private), 'Use a trusted private LAN /24 or narrower containing the LAN IP.'
PY
ip -o -4 addr show | awk '{print $4}' | cut -d/ -f1 | grep -Fxq "$lan" || { echo 'LAN IP is not assigned to this machine.'; exit 2; }
if [[ -n $(ss -H -ltn 'sport = :9080') ]]; then echo 'Port 9080 is in use. Stop the manual preview with Ctrl+C first.'; exit 2; fi
app=/opt/noni-gateway-preview; conf=/etc/noni-gateway-preview
unit=noni-gateway-preview.service; proxy=noni-gateway-preview-lan.service
for p in "$app" "$conf" "/etc/systemd/system/$unit" "/etc/systemd/system/$proxy"; do [[ ! -e $p && ! -L $p ]] || { echo "Already installed or path occupied: $p"; exit 2; }; done
getent passwd noni-gateway-preview >/dev/null && { echo 'Service account already exists; review previous installation.'; exit 2; }
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
cat > "$tmp/lan.cfg" <<CFG
global
    maxconn 32

defaults
    mode http
    timeout connect 3s
    timeout client 15s
    timeout server 15s

frontend noni_preview_lan
    bind $lan:9080
    acl trusted src $network
    http-request deny unless trusted
    http-request deny unless { req.fhdr_cnt(host) eq 1 }
    http-request deny unless { req.fhdr(host) -m str $lan:9080 }
    http-request deny if METH_POST !{ req.fhdr_cnt(origin) eq 1 }
    http-request deny if METH_POST !{ req.fhdr(origin) -m str http://$lan:9080 }
    http-request set-header Origin http://127.0.0.1:9080 if { req.fhdr(origin) -m str http://$lan:9080 }
    http-request set-header Host 127.0.0.1:9080
    default_backend noni_preview_loopback

backend noni_preview_loopback
    server panel 127.0.0.1:9080
CFG
/usr/sbin/haproxy -c -f "$tmp/lan.cfg"
rollback(){ set +e; systemctl disable --now "$proxy" "$unit" >/dev/null 2>&1; rm -f -- "/etc/systemd/system/$unit" "/etc/systemd/system/$proxy"; rm -rf -- "$app" "$conf"; systemctl daemon-reload; userdel noni-gateway-preview; echo 'Preview install rolled back; existing HAProxy untouched.' >&2; }
useradd --system --user-group --no-create-home --shell /usr/sbin/nologin noni-gateway-preview
trap 'rollback' ERR
install -d -m 0755 "$app/web" "$conf"
install -m 0755 "$binary" "$app/noni-gateway-panel"
install -m 0644 "$repo/web/index.html" "$repo/web/panel.css" "$repo/web/panel.js" "$app/web/"
install -m 0644 "$tmp/lan.cfg" "$conf/lan.cfg"
install -m 0644 "$repo/deploy/$unit" "$repo/deploy/$proxy" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now "$unit" "$proxy"
healthy=false
for attempt in {1..15}; do if curl --noproxy '*' -fsS --max-time 2 "http://$lan:9080/healthz" >/dev/null; then healthy=true; break; fi; sleep 1; done
[[ $healthy == true ]]
trap - ERR
echo "Preview ready at http://$lan:9080 — trusted LAN only; no live apply."
