# QA test suites

The `qa/` directory holds the modular test runner for `homelab-obs-mcp`. It uses POSIX bash, Python 3 from the standard library, and the `blood` CLI. No external pip or npm packages are required.

## Running the suite

Run every suite from the repository root:

```sh
./qa/run.sh
```

Available flags:

- `--fast`: reduces the randomized property sweep to 8 seeds and skips the live timeout sleep check.
- `--suite <name>`: runs one suite by stem or filename, such as `01_static_security`, `02_blood_core`, `03_e2e_stdio`, or `04_workspace_packages`.
- `--check-known-bugs`: runs live regression probes for the fixed Forgejo issue `#16` and prints `PASS`/`FIXED` or `OPEN`/`REGRESSION` for each probe without failing the baseline run.

`./qa/run.sh` compiles the binary into a temporary directory and deletes that directory on exit, so no build artifact stays in the working tree.

## Included suites

1. `qa/suites/01_static_security.sh`: checks that `core/package.blood` keeps `caps: []`, verifies zero unaudited `tls`, `http.tls`, or `jwt` dependencies, verifies hardened SSH flags in `cli/main.blood`, scans repository files for private IP ranges and private keys, validates `config.example.json`, and checks that no markdown document is unlinked from `README.md`.
2. `qa/suites/02_blood_core.sh`: runs `blood pkg fetch` with a lockfile diff check, runs `blood check`, runs the deterministic and property tests in `core/proofs_tests.blood` and `core/qa_tests.blood`, runs a 64-seed randomized property sweep (`blood test --seeds 1:64`), and builds `homelab_obs_mcp.main` into a temporary path.
3. `qa/suites/03_e2e_stdio.py`: executes the compiled binary over stdio using temporary RFC 5737 configs and deterministic mock upstream scripts. It tests fail-closed startup validation, modular `tools/list` output and read-only annotations, upstream allowlisting, argument size and syntax limits, end-to-end secret redaction and truncation, JSON-RPC error and non-zero exit handling, timeout enforcement with zero lingering child PIDs, and oversized incoming MCP frame rejection.
4. `qa/suites/04_workspace_packages.sh`: runs targeted `blood test` verification across `homelab_obs_store`, `homelab_obs_ui`, `homelab_obs_pki`, and `homelab_obs_connect`, confirming the WAL zero-idle-writes + `0600` backup proof, OpenSSL SAN-injection defense proofs, `0600` key permission refusal proof, and Style G XSS/CSP proofs pass cleanly with zero leftover `/tmp/homelab-*` files.
5. `qa/known_bugs.py`: opt-in regression probes invoked by `--check-known-bugs` to verify the fixed Forgejo issue `#16` stays fixed. Probe `#16-c` and `#16-d` include positive controls so an empty or failed response cannot pass as fixed (reports PASS/FIXED or OPEN/REGRESSION; exits 0).

## Adding a new suite

`qa/run.sh` discovers executable scripts matching `qa/suites/[0-9][0-9]_*` in sorted order. To cover upcoming work from issues `#7` through `#17`, drop a new numbered `.sh` or `.py` file into `qa/suites/`:

- `05_streamable_http.py`
- `06_mtls_iam.py`
- `07_gateway_e2e.py`

New suites must respect `QA_FAST=1`, read `QA_BIN` when set, clean up all temporary files and spawned child processes on exit, and use only RFC 5737 addresses (`192.0.2.0/24`, `198.51.100.0/24`, `203.0.113.0/24`) and `example.internal`.
