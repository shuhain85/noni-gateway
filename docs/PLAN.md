# v0.1.0 development plan

1. Confirm the pinned compiler validates and runs the route model. Add exact/wildcard precedence, duplicate detection, JSON schema validation, and deterministic configuration generation. Reject unmatched traffic. Do not pass arbitrary HAProxy lines or options from the UI.
2. Build a local-only Blood web panel for route add/edit/disable/remove, preview and status. Use a loopback listener and SSH port forwarding for management; do not expose it publicly. Authentication and authorization must be independent of Blood's unaudited crypto. Require origin/CSRF checks and bounded request bodies. No embedded credentials.
3. Build a narrow privileged apply service. Accept only independently validated route data. Use fixed paths/commands, a lock, staging, HAProxy syntax validation, atomic replacement, reload, post-reload health check, retained previous revision and rollback. Never run the web panel as root. Reject routes to the gateway/control plane, including via configuration aliases. Record apply events without secrets.
4. Test isolated listeners before touching ports 80/443. Route plaintext HTTP by approved Host and TLS by approved SNI, preserving backend certificates with TLS passthrough. Exact match first; wildcard matching semantics explicit. Separate sync and device-specific ports are not managed by these HTTP/TLS frontends. No automatic router changes.
5. Package for Debian 12 on Proxmox LXC with pinned Blood 0.0.28 and HAProxy. Provide install, upgrade, backup, restore, rollback and operator cutover instructions. Confirm legacy hosts, certificate renewal, client-IP visibility and safe rollback before switching live traffic. TLS passthrough does not on its own preserve the client IP; backend support is needed for PROXY protocol, so do not enable it unilaterally.

## Release gate

Local compilation, unit and negative tests, HTTP and TLS routing integration, browser checks, privilege boundary tests and failure/rollback tests all required. Blood is pre-alpha; its TLS/crypto must not be used for production security. No Actions, deployment or network changes without the owner. No public repository secrets or real infrastructure configuration.
