# NONI Gateway

Self-hosted domain routing management for Debian 12 / Proxmox LXC. Blood is the control plane; HAProxy remains the traffic engine. No database or container engine is planned for v0.1.0.

**Development checkpoint, not ready for deployment.** The route validator and preview generator passed nine tests, compiler checking, lint, native build and HAProxy syntax validation on Debian 12 with Blood 0.0.28. The browser management preview is the next unverified checkpoint. Nothing applies routing changes.

## Verify on the development machine

Run as a normal user with Blood 0.0.28 and Clang 16 or newer. These commands do not modify HAProxy or the router.

```sh
blood --version
blood check
blood test
blood lint
blood run -- check example.test 10.0.0.42 443
```

The configuration accepts lowercase exact hostnames and single-label wildcards, private IPv4 addresses, ports 1–65535, and enabled/disabled state. Exact rules precede wildcard rules; a disabled exact rule blocks access even if a wildcard exists. JSON is strict and duplicate host patterns are refused. Example routes are fictional.

## Generate and validate a preview

```sh
work=$(mktemp -d)
blood build -o "$work/noni-gateway"
"$work/noni-gateway" preview examples/routes.example.json > "$work/preview.cfg"
haproxy -c -f "$work/preview.cfg"
```

The preview binds only to loopback test ports 18080 and 18443, routes HTTP by Host and TLS by SNI, and denies unrecognized hosts. Do **not** start or reload HAProxy with this configuration. No files under `/etc` are modified. This preview does not yet check whether a private destination is actually the gateway itself; independent destination validation is mandatory before live apply. See [HAProxy 2.6 configuration manual](https://docs.haproxy.org/2.6/configuration.html).

See [development plan](docs/PLAN.md). Never commit operational routes, actual addresses, passwords, private keys, backups or logs.

## Browser management preview (next checkpoint)

The panel edits a browser-memory draft, imports/exports JSON locally, and sends it to the Blood backend for configuration preview. It has no live apply, persistence, credentials, or admin operations. It listens on loopback only; keep it behind SSH and do not expose it publicly. The upstream Blood HTTP package uses early unaudited components; no TLS or crypto is used by this preview.

From the repository as an unprivileged user:

```sh
blood pkg lock
blood check
blood test
blood lint
blood build noni_gateway.panel.main -o /tmp/noni-gateway-panel
/tmp/noni-gateway-panel
```

Keep the repository as working directory so the panel can read its static assets. From your workstation create an SSH local forward (replace `GATEWAY_IP` with your gateway LAN address):

```sh
ssh -N -L 9080:127.0.0.1:9080 noniadmin@GATEWAY_IP
```

Open `http://127.0.0.1:9080`. Do not add a router port mapping for the panel. Stop the preview with Ctrl+C. No service is installed. The previous route validation checkpoint passed nine unit tests, lint, compilation and HAProxy syntax validation on the development machine. The new HTTP dependency and browser panel still require local compilation and browser testing.

### Optional persistent LAN preview

Stop the manual preview before installing. The installer accepts the built panel binary, the gateway's private LAN IP and a trusted private /24 or narrower CIDR. It runs the Blood panel on loopback under a dedicated unprivileged service account, plus a distinct HAProxy process on the LAN IP and port 9080 with a source-IP allowlist and strict Host/Origin checks. Neither service modifies the existing HAProxy service or ports 80/443. It refuses previously occupied paths or port 9080, checks the proxy configuration and rolls back a failed initial health check.

```sh
sudo bash deploy/install-preview-lan.sh /path/to/built/noni-gateway-panel LAN_IP TRUSTED_CIDR
```

This is a cleartext, unauthenticated development preview for a trusted LAN only. Do not forward port 9080 or expose it publicly. Keep actual sensitive configuration out of the preview. Live apply remains disabled. To stop LAN access and panel startup: `sudo systemctl disable --now noni-gateway-preview-lan.service noni-gateway-preview.service`. The installed proxy uses its own configuration file in `/etc/noni-gateway-preview/`.

### Password-protect the installed LAN preview

Run `sudo bash deploy/secure-preview-lan.sh` interactively after the LAN preview is installed. This one-time upgrade prompts locally for the `admin` password, retains the existing private-IP/subnet allowlist, installs TLS using a dedicated self-generated LAN CA and an IP-SAN certificate, and sets HTTP Basic authentication in the separate preview proxy. It stores a SHA-512 crypt hash, not the plaintext password; credentials are stripped before forwarding to the loopback Blood panel. The CA private key is deleted after the leaf certificate is issued. The installer verifies anonymous 401, authorized health and authorized preview POST using TLS certificate verification. If post-change checks fail, the LAN listener is disabled rather than restarting the insecure configuration. Existing production HAProxy is never restarted.

Copy the **public** `/etc/noni-gateway-preview/lan-ca.crt` to the trusted workstation via SSH, compare its SHA-256 file checksum to the installer output, then explicitly trust that dedicated CA in the workstation's certificate store. Open `https://LAN_IP:9080`, not HTTP. The leaf is valid for 364 days; renewal requires a fresh certificate/trust procedure. Do not forward port 9080 or trust an unverified certificate. Local SSH users can still reach the loopback-only preview directly; this is perimeter authentication for the LAN preview, not production admin authorization. Browser Basic authentication may retain credentials until the browser is closed. The upgrade is first-run only; password rotation and production application auth remain subsequent work.

### Branded login page upgrade

Run `sudo bash deploy/install-login-page.sh` after the HTTPS/password preview is installed. Reuses the existing password hash and certificate, installs a separate unprivileged Python 3.11 session boundary (system crypt, OS random tokens, secure cookies), and retains the Blood route engine. No plaintext passwords in Git or browser storage. The read-only overview requires no login on the trusted LAN. Unlock editing requires the existing password, with a show/hide toggle, rate limiting, 30-minute idle timeout, 8-hour maximum session and lock editing. The overview identifies the preview mode; no live managed routes exist yet. Only the preview API and static panel routes are forwarded; live routing and the primary HAProxy service stay unchanged. Existing LAN-only Basic authentication is the rollback configuration. This remains a local preview; the Blood loopback listener remains accessible to local SSH users. Production mutation authorization and password rotation are not implemented.

### Persistent draft storage

For an existing branded-login installation, run `sudo bash deploy/update-route-storage.sh`. Authenticated route changes are validated by Blood and saved atomically to `/var/lib/noni-gateway-auth/routes.json`; the previous revision is retained in `routes.previous.json`. The API requires a matching revision for writes and rejects outdated browser tabs. The read-only overview shows the number of saved drafts, not live routes. The service account owns the private state directory. This update does not bind traffic ports, modify/reload HAProxy, or touch router settings. Actual live activation is a separate step.

### LAN test router (development only)

After the existing LAN management panel and password have been installed, run
as your normal development user:

```sh
git pull --ff-only
bash deploy/setup-test-router.sh
```

No IP arguments are required. The installer uses the existing management IP
to identify the local interface, detects its subnet, and defaults to at most
a /24 if the connected network is larger. It refuses an unassigned management
address or occupied test ports, and does not change production HAProxy or NAT.

Unlock editing in the existing HTTPS management panel. **Network Settings**
shows the detected test router bind IP and trusted subnet; use the existing
admin password to save edits. The IP must already belong to a private local
interface and the trusted CIDR must be within that interface's subnet.
Saving does not change traffic. The operating system IP, management IP and
management TLS certificate are not modified by these settings.
Destination IPs are configured in individual domain routes.

Click **Apply LAN test** and confirm the admin password to activate the
saved routes and latest saved network settings. This starts an isolated
service on HTTP 18080 and HTTPS 18443 with trusted-source ACLs. It validates
the candidate with HAProxy before restarting and attempts rollback if
startup or listener checks fail. Unknown domains are rejected. The status
page shows last applied mappings and listener settings, not ongoing health.
Test routes send real requests to administrator-selected private backend
addresses; public IPs and the gateway itself are rejected. TLS passes through
to the backend; it sees the gateway source IP. No certificates are issued.

If a management request times out, check the overview and service before
retrying. A failed rollback stops the test service. Real Debian/systemd/
HAProxy integration tests are required before production use. Never forward
test ports from the Internet.

### Domain groups

Unlock editing to create, rename and remove named groups, or select domains
and move them to another group in one operation. Removing a group leaves its
routes ungrouped. The optional Group by server action groups remaining
ungrouped routes by destination IP, and adding a route inside a group
prefills common destination settings when available.

Existing ungrouped drafts are compatible and are not modified on upgrade.
Group metadata is saved atomically alongside routes and included in web
JSON exports/imports; it is stripped before Blood validation/rendering and
before test activation. Moving a route between groups does not change its
destination, enable state, port or hostname. Apply LAN test still requires
the existing password.

The trusted-LAN read-only overview lists saved domains by group, destination,
ports and saved enable state. It also identifies whether each route matches
the last successful test apply, has pending changes or has not been applied.
It does not expose editing controls or assert live server health.

### Public HTTP / TLS activation

Only after verifying LAN test routes and checking ports 80 and 443 are
available on the gateway, install public routing support on an existing
installation:

```sh
git pull --ff-only
sudo bash deploy/update-public-router.sh
```

The update installs the independent public service but does not start it.
Unlock editing, verify the LAN test has the current saved routes and
network settings, then explicitly confirm **Apply public configuration**
with the same admin password. The worker requires a matching last applied
LAN test manifest and running test service. It validates a separate HAProxy
config, binds the existing gateway IP on TCP 80/443, and attempts rollback
on startup or listener probe failure. It does not modify NAT, DNS, backend
configuration, or the LAN test listeners. Reapplying public settings
restarts the public service and can interrupt connections.

Verify both public listeners locally before changing any router forwarding.
The upstream sees the gateway's connection IP; TLS is passed through by SNI.
Unknown SNI/HTTP hostnames are rejected; applications must enforce host
authorization themselves. HTTP/3 (UDP 443), dedicated device ports, and
other TCP services are not managed. Preserve existing device NAT rules.
Do not change the origin's certificates or Cloudflare proxy settings.
External reachability, login behavior, client-IP-dependent application
behavior and the rollback plan must be checked before production cutover.
