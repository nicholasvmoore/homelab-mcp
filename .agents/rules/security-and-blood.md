# Security & Blood Invariants

* **Sans-I/O core:** `core/package.blood` must keep `caps: []`. All validation,
  parsing, redaction, and tool dispatch live in `core` and are tested via
  deterministic `provide` layers and randomized property tests.
* **No unaudited Blood TLS/crypto:** never depend on `pkg/tls`, `pkg/http/tls`,
  or `pkg/jwt`. Delegate SSH/TLS to audited system binaries via `std.sys.Process`
  with explicit `argv` arrays (never `/bin/sh -c`).
* **Hardened SSH:** always pass `-n -T -o BatchMode=yes -o ConnectTimeout=8
  -o StrictHostKeyChecking=yes -o ClearAllForwardings=yes -o ForwardAgent=no
  -o ForwardX11=no -o PermitLocalCommand=no --`. Never use `accept-new` or
  mutate `known_hosts`.
* **Fail closed:** all tool argument structs and config structs must use
  `@std.Json(deny_unknown_fields)`. Validate hostnames (RFC 1123), URLs,
  queries, and config fields before any subprocess call; percent-encode remote
  query parameters (RFC 3986).
* **Read-only by construction:** annotate every tool `readOnlyHint: true`,
  `destructiveHint: false`, and never accept arbitrary remote commands from MCP
  clients.
