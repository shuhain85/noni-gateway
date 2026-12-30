# NONI Gateway

Self-hosted domain routing management for Debian 12 / Proxmox LXC. Blood is the control plane; HAProxy remains the traffic engine. No database or container engine is planned for v0.1.0.

**Development checkpoint, not ready for deployment.** The current source is a read-only route input validator and has not yet been compiled. No live gateway changes, GitHub Actions, or routing configuration are included.

## Verify on the development machine

Run as a normal user with Blood 0.0.28 and Clang 16 or newer. These commands do not modify HAProxy or the router.

```sh
blood --version
blood check
blood test
blood lint
blood run -- check example.test 10.0.0.42 443
```

Only canonical lowercase exact hostnames, private IPv4 addresses and decimal ports 1–65535 are accepted at this checkpoint. Wildcards and normalization are subsequent work. The example uses a fictional route.

See [development plan](docs/PLAN.md). Never commit operational routes, actual addresses, passwords, private keys, backups or logs.
