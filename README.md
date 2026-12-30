# NONI Gateway

Self-hosted domain routing management for Debian 12 / Proxmox LXC. Blood is the control plane; HAProxy remains the traffic engine. No database or container engine is planned for v0.1.0.

**Development checkpoint, not ready for deployment.** The first route validator passed five tests, compiler checking and lint on Debian 12 with Blood 0.0.28. This next checkpoint adds read-only JSON and HAProxy preview generation; its new code must still pass compiler and HAProxy validation. It does not apply any changes.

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
