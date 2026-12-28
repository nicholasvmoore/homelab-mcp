# AGENTS — homelab-mcp

Modular, strictly **read-only** Model Context Protocol (MCP) server for homelab
observability and live-state verification, written in [Blood](https://blood-lang.org).

## Instruction loading (OpenCode & Antigravity)

* Root `AGENTS.md` (this file) is auto-loaded by both OpenCode and Antigravity.
* Cross-cutting always-on rules live in `.agents/rules/*.md` — auto-discovered
  by Antigravity and loaded by OpenCode via [`opencode.json`](opencode.json):
  * [`.agents/rules/secrets.md`](.agents/rules/secrets.md) — Public repo: no secrets or personal/site data ever; pre-commit scan.
  * [`.agents/rules/verbosity.md`](.agents/rules/verbosity.md) — Concise output, verdict-first reviews, context hygiene.
  * [`.agents/rules/write-amplification.md`](.agents/rules/write-amplification.md) — No write amplification: purely request-driven, no polling loops, bound outputs/logs.
  * [`.agents/rules/security-and-blood.md`](.agents/rules/security-and-blood.md) — Blood capability boundaries (`caps: []` core), zero unaudited TLS, hardened SSH, property proofs.

## Development Workflow

```sh
blood pkg lock
blood test
blood check
blood build homelab_obs_mcp.main -o ./homelab-obs-mcp
```

## User Preferences

* **Finish end-to-end:** "proceed", "pick up", or "complete" means implement,
  verify, run proofs/checks, commit in the worktree, push, and open a PR for
  review — unless explicitly told read-only or plan-only.
* **Worktree & PR workflow:** always make changes in a worktree/branch and open
  a PR so changes go through review before merging.
* **Exhaust local access first:** run builds, tests, and local smoke checks
  yourself instead of handing manual steps to the user.
* **Respect read-only & scope:** mutate nothing when told "read only", "no
  changes", or "audit only".
* **No silent fallbacks or orphans:** on failure, stop and report instead of
  auto-falling back; enforce timeouts on subprocesses so no orphans remain.
* **No invented solutions:** prefer Blood's first-party packages (`mcp`,
  `mcp.stdio`, `jsonrpc`, `std`) and audited host binaries (`ssh`, `curl`,
  `dig`, `tailscale`) over hand-rolled protocols or unaudited TLS.
* **Prove root cause & real behavior:** separate confirmed root cause from
  theories. Never treat a no-op or grep-only check as proof — add deterministic
  `provide` tests and randomized property tests for every security boundary and
  verify live behavior.
* **Plain language & accounting:** explain findings, plans, and verdicts
  clearly without unexplained jargon.
