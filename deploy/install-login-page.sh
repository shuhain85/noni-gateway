#!/usr/bin/env bash
# Upgrade only an existing password-protected preview. Keep original TLS and auth rollback.
set -euo pipefail
umask 077
[[ $EUID -eq 0 && $# -eq 0 ]] || { echo 'Usage: sudo bash deploy/install-login-page.sh'; exit 2; }
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
conf=/etc/noni-gateway-preview; cfg=$conf/lan.cfg; proxy=noni-gateway-preview-lan.service
app=/opt/noni-gateway-auth; authconf=/etc/noni-gateway-auth; unit=noni-gateway-auth.service
[[ -f $cfg && ! -L $cfg && -f $conf/lan-ca.crt && -f $conf/lan-server.pem ]]
systemctl is-active --quiet "$proxy"
/usr/bin/python3 -c 'import crypt, secrets' 2>/dev/null || { echo 'Requires Debian Python 3.11 with system crypt support.'; exit 2; }
for p in "$app" "$authconf" "/etc/systemd/system/$unit" "$conf/lan.cfg.before-login-page"; do [[ ! -e $p && ! -L $p ]] || { echo "Path already exists: $p"; exit 2; }; done
getent passwd noni-gateway-auth >/dev/null && { echo 'Auth account already exists.'; exit 2; }
[[ -z $(ss -H -ltn 'sport = :9081') ]] || { echo 'Loopback port 9081 is occupied.'; exit 2; }
tmp=$(mktemp -d); trap 'rm -rf -- "$tmp"' EXIT
# Extract only the existing password hash; keep it out of stdout, argv and repository.
/usr/bin/python3 - "$cfg" "$tmp" <<'PY'
import pathlib,re,sys,ipaddress
p=pathlib.Path(sys.argv[1]); out=pathlib.Path(sys.argv[2]); text=p.read_text()
match=re.findall(r'^    bind ([0-9.]+):9080 ssl crt /etc/noni-gateway-preview/lan-server\.pem ssl-min-ver TLSv1\.2$',text,re.M)
assert len(match)==1; ip=ipaddress.IPv4Address(match[0]); host=f'{ip}:9080'
m=re.findall(r'^userlist noni_preview_users\n    user admin password (\$6\$[./0-9A-Za-z$=]+)\n',text,re.M)
assert len(m)==1, 'Existing password auth stanza not found.'
(out/'password.hash').write_text(m[0]+'\n'); (out/'auth.env').write_text(f'NONI_PREVIEW_HOST={host}\n')
text=re.sub(r'^userlist noni_preview_users\n    user admin password \$6\$[./0-9A-Za-z$=]+\n','',text,flags=re.M)
for line in ['    http-request auth realm "NONI Gateway" unless { http_auth(noni_preview_users) }', f'    http-request set-header Origin http://127.0.0.1:9080 if {{ req.fhdr(origin) -m str https://{host} }}', '    http-request set-header Host 127.0.0.1:9080']:
    assert text.count(line+'\n')==1, 'Unexpected installed preview config.'
    text=text.replace(line+'\n','')
assert text.count('    server panel 127.0.0.1:9080\n')==1
text=text.replace('    server panel 127.0.0.1:9080\n','    server panel 127.0.0.1:9081\n')
(out/'lan.cfg').write_text(text); (out/'host').write_text(host)
PY
host=$(cat "$tmp/host")
/usr/sbin/haproxy -c -f "$tmp/lan.cfg"
useradd --system --user-group --no-create-home --shell /usr/sbin/nologin noni-gateway-auth
changed=false
rollback(){ set +e; if $changed; then install -o root -g noni-gateway-preview -m 0640 "$tmp/old.cfg" "$cfg"; systemctl restart "$proxy" || systemctl stop "$proxy"; fi; systemctl disable --now "$unit"; rm -f -- "/etc/systemd/system/$unit"; rm -rf -- "$app" "$authconf"; systemctl daemon-reload; userdel noni-gateway-auth; echo 'Login page upgrade failed; previous password-protected preview restored or stopped.' >&2; }
trap 'rollback' ERR
install -d -m 0755 "$app"; install -d -o root -g noni-gateway-auth -m 0750 "$authconf"
install -m 0644 "$repo/auth/server.py" "$repo/auth/route_store.py" "$repo/auth/login.html" "$repo/auth/login.css" "$repo/auth/login.js" "$repo/auth/status.html" "$repo/auth/favicon.png" "$app/"
install -m 0644 "$repo/web/index.html" "$app/panel.html"
install -m 0644 "$repo/web/panel.js" "$repo/web/panel.css" "$app/"
install -o root -g noni-gateway-auth -m 0640 "$tmp/password.hash" "$tmp/auth.env" "$authconf/"
install -m 0644 "$repo/deploy/$unit" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now "$unit"
ready=false
for attempt in {1..15}; do
    if curl --noproxy '*' -fsS --max-time 2 -H "Host: $host" http://127.0.0.1:9081/login | grep -Fq 'NONI Gateway'; then ready=true; break; fi
    sleep 1
done
$ready
install -m 0600 "$cfg" "$tmp/old.cfg"
install -m 0600 "$cfg" "$conf/lan.cfg.before-login-page"
changed=true
install -o root -g noni-gateway-preview -m 0640 "$tmp/lan.cfg" "$conf/lan.cfg.new"
mv -f -- "$conf/lan.cfg.new" "$cfg"
systemctl restart "$proxy"
url="https://$host"; status=000
for attempt in {1..15}; do
    status=$(curl --noproxy '*' --cacert "$conf/lan-ca.crt" -s --max-time 2 -o /dev/null -w '%{http_code}' "$url/" || true)
    [[ $status == 200 ]] && break; sleep 1
done
[[ $status == 200 ]]
curl --noproxy '*' --cacert "$conf/lan-ca.crt" -fsS --max-time 5 "$url/login" | grep -Fq 'NONI Gateway'
[[ $(curl --noproxy '*' --cacert "$conf/lan-ca.crt" -s --max-time 5 -o /dev/null -w '%{http_code}' -H "Origin: $url" -H 'Content-Type: application/json' --data '{"version":1,"routes":[]}' "$url/api/preview") == 401 ]]
trap - ERR
echo "Login page ready: $url — use the existing admin password."
echo 'Verified read-only overview, unlock page, and blocked anonymous API. Test unlock and lock editing in browser.'
