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
  - Zero listening sockets (stdio MCP only) and zero unaudited TLS (delegates SSH/TLS to system `ssh`/`curl`/`dig`).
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
- `upstream`, `module`, `audit list`, and `backup`: configure external upstreams, built-in observability modules, inspect the audit ring buffer, and create atomic `0600` SQLite backups.
- `connect`: bridge a local stdio MCP client to a remote mTLS gateway over `/usr/bin/curl`.

See [ops/DEPLOYMENT.md](ops/DEPLOYMENT.md) for the single-binary release build, hardened `systemd` unit ([ops/homelab-mcp.service](ops/homelab-mcp.service)), Caddy mTLS split-vhost configuration ([ops/Caddyfile.example](ops/Caddyfile.example)), and backup/restore steps.

## Extending

- **Add custom read-only checks:** Add entries to `"probes"` in `config.json`—no recompile needed.
- **Add a new service module:** Add a new config struct in `core/config.blood`, a handler + schema in `core/handlers.blood`, a `ProbeRunner` method, and deterministic tests in `core/proofs_tests.blood`.
- **Run full QA checks:** Run `./qa/run.sh` for static security checks, multi-seed Blood property tests, and end-to-end stdio binary tests. See [qa/README.md](qa/README.md) for flags and instructions on adding new suites.

## License

MIT — see [LICENSE](LICENSE).
