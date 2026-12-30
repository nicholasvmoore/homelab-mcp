#!/usr/bin/env python3
"""Opt-in regression probes for Forgejo issue #16 (fixed on master).

Invoked via `./qa/run.sh --check-known-bugs`. Verifies each #16 fix still holds
and reports PASS/FIXED or OPEN status. Redaction probes include positive controls so an
empty or failed response cannot pass as fixed. Exits 0 (informational) but
prints OPEN if a regression is detected so it can be promoted back into the
mandatory gate.
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]

MOCK_PROBE_UPSTREAM = r'''#!/usr/bin/env python3
import json
import sys

for raw in sys.stdin:
    line = raw.strip()
    if not line:
        continue
    msg = json.loads(line)
    m = msg.get("method")
    rid = msg.get("id")
    if m == "initialize":
        sys.stdout.write(json.dumps({
            "jsonrpc": "2.0",
            "id": rid,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "bug16-probe", "version": "1.0.0"},
            },
        }) + "\n")
        sys.stdout.flush()
    elif m == "tools/call":
        name = msg.get("params", {}).get("name", "")
        if name == "pct_secret":
            payload = "url=https://prom.example.internal/?token=abc%2Fsecret_pct_16"
        elif name == "multiline_json":
            payload = '{\n  "token":\n  "secret_ml_16"\n}'
        elif name == "double_escaped":
            payload = '{\\\\"token\\\\":\\\\"secret_dbl_16\\\\"}'
        else:
            payload = "ok"
        sys.stdout.write(json.dumps({
            "jsonrpc": "2.0",
            "id": rid,
            "result": {"payload": payload},
        }) + "\n")
        sys.stdout.flush()
'''


def ensure_binary(tmpdir: pathlib.Path) -> pathlib.Path:
    env_bin = os.environ.get("QA_BIN", "")
    if env_bin and os.access(env_bin, os.X_OK):
        return pathlib.Path(env_bin)
    out_bin = tmpdir / "homelab-obs-mcp"
    env = os.environ.copy()
    env["PATH"] = f"{pathlib.Path.home() / '.blood/bin'}:/usr/local/bin:{env.get('PATH', '')}"
    subprocess.run(
        ["blood", "build", "homelab_obs_mcp.main", "-o", str(out_bin)],
        cwd=REPO_ROOT,
        env=env,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=120,
    )
    return out_bin


def call_tool_once(binary: pathlib.Path, config_path: pathlib.Path, tool_name: str) -> str:
    env = os.environ.copy()
    env["HOMELAB_OBS_CONFIG"] = str(config_path)
    envelope = (
        '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"probe","version":"1.0"}}}\n'
        '{"jsonrpc":"2.0","method":"notifications/initialized","params":{}}\n'
        + json.dumps({
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": {}},
        })
        + "\n"
    )
    proc = subprocess.run(
        [str(binary)],
        input=envelope,
        text=True,
        env=env,
        capture_output=True,
        timeout=8,
    )
    assert proc.returncode == 0, f"server failed during probe: {proc.stderr}"
    return proc.stdout


def main() -> int:
    print("== Known Bug Probes (Forgejo issue #16 — fixed on master) ==")
    open_count = 0
    fixed_count = 0

    def report(bug_id: str, still_open: bool, detail: str) -> None:
        nonlocal open_count, fixed_count
        if still_open:
            open_count += 1
            print(f"  [OPEN  {bug_id}] REGRESSION: {detail}")
        else:
            fixed_count += 1
            print(f"  [PASS  {bug_id}] FIXED: {detail}")

    with tempfile.TemporaryDirectory(prefix="homelab-mcp-bug16-") as tmp:
        tmpdir = pathlib.Path(tmp)
        binary = ensure_binary(tmpdir)

        # Probe 16-a: validate_ip_literal accepts non-IP hex string "deadbeef"
        hex_cfg = tmpdir / "hex_ip.json"
        hex_cfg.write_text(
            json.dumps({"resolvers": [{"name": "hex_res", "ip": "deadbeef"}]}),
            encoding="utf-8",
        )
        env = os.environ.copy()
        env["HOMELAB_OBS_CONFIG"] = str(hex_cfg)
        p = subprocess.run([str(binary)], input="", text=True, env=env, capture_output=True, timeout=5)
        report(
            "#16-a",
            p.returncode == 0,
            'validate_ip_literal("deadbeef") accepted at startup' if p.returncode == 0 else 'validate_ip_literal("deadbeef") rejected',
        )

        # Probe 16-b: tailscale_status missing --json in cli/main.blood
        cli_src = (REPO_ROOT / "cli" / "main.blood").read_text(encoding="utf-8")
        missing_json_flag = '"/usr/bin/tailscale", ["status"]' in cli_src
        report(
            "#16-b",
            missing_json_flag,
            'cli/main.blood invokes tailscale ["status"] without "--json"' if missing_json_flag else 'cli/main.blood passes "--json" to tailscale status',
        )

        # Probes 16-c & 16-d via live mock upstream
        mock_script = tmpdir / "bug16_upstream.py"
        mock_script.write_text(MOCK_PROBE_UPSTREAM, encoding="utf-8")
        mock_script.chmod(0o755)
        up_cfg = tmpdir / "bug16_up.json"
        up_cfg.write_text(
            json.dumps({
                "upstreams": [{
                    "name": "probe",
                    "command": sys.executable,
                    "args": [str(mock_script)],
                    "allowed_tools": ["pct_secret", "multiline_json", "double_escaped"],
                    "timeout_s": 5,
                }],
            }),
            encoding="utf-8",
        )

        out_pct = call_tool_once(binary, up_cfg, "probe__pct_secret")
        pct_leaked = "secret_pct_16" in out_pct
        pct_control = "prom.example.internal" in out_pct and "[REDACTED]" in out_pct
        if pct_leaked:
            pct_detail = "sanitize_output leaks percent-encoded suffix after token="
        elif not pct_control:
            pct_detail = "probe returned no redacted payload (positive control failed)"
        else:
            pct_detail = "sanitize_output redacts percent-encoded token suffix"
        report("#16-c", pct_leaked or not pct_control, pct_detail)

        out_ml = call_tool_once(binary, up_cfg, "probe__multiline_json")
        out_dbl = call_tool_once(binary, up_cfg, "probe__double_escaped")
        ml_leaked = "secret_ml_16" in out_ml
        dbl_leaked = "secret_dbl_16" in out_dbl
        ml_control = "token" in out_ml and "[REDACTED]" in out_ml
        dbl_control = "token" in out_dbl and "[REDACTED]" in out_dbl
        if ml_leaked or dbl_leaked:
            d_detail = f"sanitize_output JSON gaps (multiline_leaked={ml_leaked}, double_escaped_leaked={dbl_leaked})"
        elif not (ml_control and dbl_control):
            d_detail = f"probe returned no redacted payload (positive controls: multiline={ml_control}, double_escaped={dbl_control})"
        else:
            d_detail = "sanitize_output redacts multiline and double-escaped JSON tokens"
        report("#16-d", ml_leaked or dbl_leaked or not (ml_control and dbl_control), d_detail)

    status = "ALL FIXED" if open_count == 0 else "REGRESSIONS DETECTED"
    print(f"Known-bug probe summary: {status} ({fixed_count} pass, {open_count} open; informational, exit 0)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
