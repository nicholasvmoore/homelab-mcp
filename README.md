# homelab-obs-mcp

A modular, strictly **read-only** Model Context Protocol (MCP) server for homelab observability and live-state verification, written in [Blood](https://blood-lang.org).

## Features

- **Modular & config-driven:** Only tools backed by your `config.json` are exposed in `tools/list`:
  - `dns_probe` — Explicit-RCODE (`NOERROR`/`NXDOMAIN`) DNS lookups against allowlisted resolvers (`dig`).
  - `prom_query` — Instant PromQL queries against configured Prometheus instances over SSH.
  - `proxmox_inventory` — Read-only Proxmox VE `resources`, `storage`, and `zpools` inspection.
  - `run_probe` — Executes server-side allowlisted read-only SSH probes with optional `expect_contains` assertions.
  - `tailnet_status` — Local `tailscale status --json` summary.
  - **Stdio MCP aggregator (`upstreams` config):** Proxies allowlisted read-only tools from external stdio MCP servers (Go, Rust, TypeScript, Python, or Blood) as dynamic `<upstream>__<tool>` entries with per-upstream timeouts (`1..=20s`), strict single-line JSON object argument validation, fail-closed JSON-RPC error handling, bounded output, and secret redaction.
- **Security by construction:**
  - `core` package declares `caps: []` (compiler-enforced sans-I/O).
  - Stdio mode opens zero listening sockets. The optional persistent `serve` gateway binds only to loopback `127.0.0.1` behind a TLS reverse proxy. There is zero unaudited TLS (SSH/TLS work delegates to system `ssh`/`curl`/`dig`).
  - Hardened SSH (`-n -T`, `StrictHostKeyChecking=yes`, `ClearAllForwardings=yes`, `ForwardAgent=no`, `ForwardX11=no`, `PermitLocalCommand=no`).
  - Strict JSON schemas (`@std.Json(deny_unknown_fields)`), RFC 1123 hostname validation, strict URL validation + RFC 3986 percent-encoding for remote queries, 20s subprocess timeouts, bounded output sizes, and case-insensitive secret redaction (`bearer `, `pveapitoken=`, `basic `, `token=`, and JSON keys `token`, `access_token`, `refresh_token` including wire-escaped JSON).
  - Keep `config.json` `0600` outside agent-writable workspaces and prefer dedicated low-privilege monitoring SSH accounts.
  - **Pre-alpha note:** Blood `0.0.24` and its `mcp` packages are pre-alpha; review before deploying in sensitive environments.

## Quick Start

1. Install [Blood](https://github.com/anomalyco/blood) (`0.0.24`+) and Clang 16+.
2. Build and test:
   ```sh
   blood pkg fetch
   blood test
   blood check
   blood build homelab_obs_mcp.main -o ./homelab-mcp
   ```
3. Copy `config.example.json` to `~/.config/homelab-obs-mcp/config.json` and customize your resolvers, Prometheus/Proxmox hosts, and read-only probes.
4. Register in your MCP client (e.g., T3 Code or OpenCode) as a stdio server:
   - **Command:** `/path/to/homelab-mcp` (invoked with zero arguments or `stdio --config /path/to/config.json`)
   - **Env:** `HOMELAB_OBS_CONFIG=/path/to/config.json`

## Administrative CLI and deployment

The single `homelab-mcp` binary also includes local administration, PKI, IAM, and mTLS client bridge subcommands. Pass `--json` for structured output or `--help` on any command group:

- `bootstrap` and `break-glass`: initialize or recover the local admin account using a `0600` password file hashed via `/usr/bin/openssl passwd -6 -stdin`.
- `config import|export|validate`: validate and sync `ObsConfig` JSON with the SQLite store.
- `ca show|import|init-local|crl`: import an existing CA certificate, create a local EC P-256 CA, and export CRLs.
- `client`, `cert`, `role`, and `iam evaluate`: manage principals, sign CSRs or issue `0600` PKCS#12 bundles, manage RBAC policies with last-admin protection, and evaluate policy decisions.
- `upstream`, `module`, `settings get|set`, `audit list`, and `backup`: configure external upstreams, built-in observability modules, lock or inspect `allow_command_mutations`, inspect the audit ring buffer, and create atomic `0600` SQLite backups.
- `connect`: bridge a local stdio MCP client to a remote mTLS gateway over `/usr/bin/curl`.
- `serve --config <path>`: run the persistent loopback HTTP gateway (Streamable HTTP `/mcp`, `/api/v1`, and embedded Style G admin UI). The gateway listens on `127.0.0.1` only and expects an external TLS/mTLS reverse proxy (Caddy) to terminate TLS and inject `X-Proxy-Secret` + `Client-Cert`.

See [ops/DEPLOYMENT.md](ops/DEPLOYMENT.md) for the single-binary release build, hardened `systemd` unit ([ops/homelab-mcp.service](ops/homelab-mcp.service)), Caddy mTLS split-vhost configuration ([ops/Caddyfile.example](ops/Caddyfile.example)), and backup/restore steps.

### Gateway config (v0.0.3a)

`serve` reads a `GatewayConfig` JSON file (see [config.gateway.example.json](config.gateway.example.json)):

- `port` / loopback bind: local plaintext listener for Caddy (default `8080`).
- `db_path`: SQLite WAL database path (same store used by CLI admin commands).
- `proxy_secret_file`: `0600` file containing the shared secret Caddy sends as `X-Proxy-Secret`.
- `ca_cert_path` / `ca_key_path`: optional CA paths for PKI operations.
- `allowed_origins` / `allowed_hosts`: strict Origin/Host allowlists.
- `admin_ui_enabled`: serves the embedded Style G UI when `true`.
- `allow_command_mutations`: optional config lock; `false` forces command-mutating operations OFF regardless of the SQLite `gateway_settings.allow_command_mutations` value.
- `disable_origin_checks`: lab escape hatch (default `false`); when `true`, skips Origin/Sec-Fetch-Site cross-origin checks on admin UI/API/MCP routes. Host allowlist, session auth, and CSRF token checks still apply.

Canonical admin actions are `admin:clients:manage`, `admin:certs:issue`, `admin:certs:revoke`, `admin:upstreams:manage`, `admin:iam:manage`, `admin:audit:read`, and `admin:auth:configure`; read-only GETs also accept `admin:<resource>:read`, and `admin:*` / `admin:<resource>:*` wildcards remain supported.

The gateway uses no unaudited Blood TLS/JWT APIs; TLS/mTLS is terminated by Caddy with an operator-provided CA.

## Extending

- **Add custom read-only checks:** Add entries to `"probes"` in `config.json`—no recompile needed.
- **Add a new service module:** Add a new config struct in `core/config.blood`, a handler + schema in `core/handlers.blood`, a `ProbeRunner` method, and deterministic tests in `core/proofs_tests.blood`.
- **Run full QA checks:** Run `./qa/run.sh` for static security checks, multi-seed Blood property tests, and end-to-end stdio binary tests. See [qa/README.md](qa/README.md) for flags and instructions on adding new suites.

## License

MIT — see [LICENSE](LICENSE).
