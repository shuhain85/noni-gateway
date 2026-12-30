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
