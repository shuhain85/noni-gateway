#!/usr/bin/env bash
# Upgrade the installed LAN preview only. Never alter the primary HAProxy service.
set -euo pipefail
umask 077
[[ $EUID -eq 0 && $# -eq 0 && -t 0 ]] || { echo 'Run interactively: sudo bash deploy/secure-preview-lan.sh'; exit 2; }
conf=/etc/noni-gateway-preview
cfg=$conf/lan.cfg
svc=noni-gateway-preview-lan.service
[[ -f $cfg && ! -L $cfg ]] || { echo 'Install the LAN preview first.'; exit 2; }
for c in openssl python3 curl systemctl sha256sum base64; do command -v "$c" >/dev/null; done
systemctl is-active --quiet "$svc" || { echo 'LAN preview is not running; review its status first.'; exit 2; }
for path in "$conf/lan-ca.crt" "$conf/lan-server.pem" "$conf/lan.cfg.before-password"; do
    [[ ! -e $path && ! -L $path ]] || { echo 'Existing security files found; refusing to overwrite.'; exit 2; }
done
# Read and validate the existing installer-generated private IP and subnet, not arbitrary HAProxy text.
read -r lan network < <(python3 - "$cfg" <<'PY'
import ipaddress, pathlib, re, sys
s = pathlib.Path(sys.argv[1]).read_text()
b = re.findall(r'^    bind ([0-9.]+):9080$', s, re.M)
n = re.findall(r'^    acl trusted src ([0-9.]+/[0-9]+)$', s, re.M)
assert len(b) == len(n) == 1, 'Unexpected existing preview config; refusing upgrade.'
ip = ipaddress.IPv4Address(b[0]); net = ipaddress.IPv4Network(n[0], strict=True)
private = [ipaddress.IPv4Network(x) for x in ['10.0.0.0/8','172.16.0.0/12','192.168.0.0/16']]
assert net.prefixlen >= 24 and ip in net and any(net.subnet_of(p) for p in private)
print(ip, net)
PY
)
echo 'Set a password for the NONI Gateway admin account (12–128 characters).'
read -r -s -p 'Password: ' password; echo
read -r -s -p 'Confirm password: ' confirm; echo
[[ ${#password} -ge 12 && ${#password} -le 128 && $password == "$confirm" ]] || { echo 'Password mismatch or invalid length.'; exit 2; }
unset confirm
hash=$(printf '%s\n' "$password" | openssl passwd -6 -stdin)
[[ $hash == '$6$'* ]]
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
# Generate a dedicated local trust root and a single IP-SAN leaf. The CA key is destroyed on exit.
openssl req -x509 -newkey rsa:3072 -nodes -days 365 -sha256 -subj '/CN=NONI Gateway Local Preview CA' \
    -addext 'basicConstraints=critical,CA:TRUE,pathlen:0' -addext 'keyUsage=critical,keyCertSign,cRLSign' \
    -keyout "$tmp/ca.key" -out "$tmp/ca.crt" >/dev/null 2>&1
openssl req -new -newkey rsa:2048 -nodes -subj '/CN=NONI Gateway LAN Preview' \
    -keyout "$tmp/server.key" -out "$tmp/server.csr" >/dev/null 2>&1
cat > "$tmp/server.ext" <<EXT
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=IP:$lan
EXT
openssl x509 -req -in "$tmp/server.csr" -CA "$tmp/ca.crt" -CAkey "$tmp/ca.key" -CAcreateserial \
    -days 364 -sha256 -extfile "$tmp/server.ext" -out "$tmp/server.crt" >/dev/null 2>&1
openssl verify -CAfile "$tmp/ca.crt" -verify_ip "$lan" "$tmp/server.crt"
cat "$tmp/server.crt" "$tmp/server.key" > "$tmp/server.pem"
# No password or private key is passed as a command-line argument.
printf 'Authorization: Basic %s\n' "$(printf 'admin:%s' "$password" | base64 -w0)" > "$tmp/auth-header"
unset password
cat > "$tmp/lan.cfg" <<CFG
global
    maxconn 32

defaults
    mode http
    timeout connect 3s
    timeout client 15s
    timeout server 15s

userlist noni_preview_users
    user admin password $hash

frontend noni_preview_lan
    bind $lan:9080 ssl crt $conf/lan-server.pem ssl-min-ver TLSv1.2
    acl trusted src $network
    http-request deny unless trusted
    http-request deny unless { req.fhdr_cnt(host) eq 1 }
    http-request deny unless { req.fhdr(host) -m str $lan:9080 }
    http-request deny if METH_POST !{ req.fhdr_cnt(origin) eq 1 }
    http-request deny if METH_POST !{ req.fhdr(origin) -m str https://$lan:9080 }
    http-request auth realm "NONI Gateway" unless { http_auth(noni_preview_users) }
    http-request del-header Authorization
    http-request set-header Origin http://127.0.0.1:9080 if { req.fhdr(origin) -m str https://$lan:9080 }
    http-request set-header Host 127.0.0.1:9080
    default_backend noni_preview_loopback

backend noni_preview_loopback
    server panel 127.0.0.1:9080
CFG
unset hash
install -o root -g noni-gateway-preview -m 0640 "$tmp/server.pem" "$conf/lan-server.pem"
install -o root -g root -m 0644 "$tmp/ca.crt" "$conf/lan-ca.crt"
# Validate without exposing the secret hash in normal output. Existing service stays up on a failed preflight.
if ! /usr/sbin/haproxy -c -f "$tmp/lan.cfg"; then rm -f -- "$conf/lan-server.pem" "$conf/lan-ca.crt"; exit 1; fi
install -o root -g root -m 0600 "$cfg" "$conf/lan.cfg.before-password"
# Fail closed: after replacing the configuration, never restart the old unauthenticated listener.
fail_closed(){ set +e; systemctl disable --now "$svc"; echo 'Secure LAN preview failed its check and has been stopped. Existing production HAProxy was not changed.' >&2; }
trap 'fail_closed' ERR
systemctl stop "$svc"
install -o root -g noni-gateway-preview -m 0640 "$tmp/lan.cfg" "$conf/lan.cfg.new"
mv -f -- "$conf/lan.cfg.new" "$cfg"
systemctl start "$svc"
url="https://$lan:9080/healthz"
status=000
for attempt in {1..15}; do
    status=$(curl --noproxy '*' --cacert "$conf/lan-ca.crt" -s --max-time 2 -o /dev/null -w '%{http_code}' "$url" || true)
    [[ $status == 401 ]] && break
    sleep 1
done
[[ $status == 401 ]]
[[ $(curl --noproxy '*' --cacert "$conf/lan-ca.crt" -fsS --max-time 5 --header "@$tmp/auth-header" "$url") == ok ]]
# Verify authenticated POST has its HTTPS origin translated correctly.
curl --noproxy '*' --cacert "$conf/lan-ca.crt" -fsS --max-time 5 --header "@$tmp/auth-header" \
    -H "Origin: https://$lan:9080" -H 'Content-Type: application/json' \
    --data '{"version":1,"routes":[]}' "https://$lan:9080/api/preview" > "$tmp/result"
grep -Fq 'NONI Gateway preview ONLY' "$tmp/result"
trap - ERR
systemctl enable "$svc" >/dev/null
echo "Protected LAN preview: https://$lan:9080 (username admin)"
echo 'Verified: TLS IP certificate, anonymous 401, authenticated health and preview POST.'
echo 'Public CA certificate (copy to your workstation, verify SHA-256 before trusting):'
sha256sum "$conf/lan-ca.crt"
