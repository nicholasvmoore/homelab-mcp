#!/usr/bin/env python3
"""Black-box end-to-end and adversarial stdio MCP test suite for homelab-obs-mcp."""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from typing import Any

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
QA_FAST = os.environ.get("QA_FAST", "0") == "1"

MOCK_UPSTREAM_CODE = r'''#!/usr/bin/env python3
import argparse
import json
import os
import sys
import time

parser = argparse.ArgumentParser()
parser.add_argument("--pidfile", default="")
parser.add_argument("--noise", action="store_true")
args = parser.parse_args()

for raw_line in sys.stdin:
    line = raw_line.strip()
    if not line:
        continue
    msg = json.loads(line)
    method = msg.get("method")
    req_id = msg.get("id")

    if method == "initialize":
        resp = {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "mock-upstream", "version": "1.0.0"},
            },
        }
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()
    elif method == "notifications/initialized":
        continue
    elif method == "tools/call":
        params = msg.get("params", {})
        tool = params.get("name", "")
        tool_args = params.get("arguments", {})

        if args.noise:
            sys.stdout.write("mock boot info line\n")
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": "2", "result": {"wrong": True}}) + "\n")
            sys.stdout.flush()

        if tool == "echo_ok":
            resp = {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "echo_tool": tool,
                    "echo_args": tool_args,
                    "ok": True,
                },
            }
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
        elif tool == "secrets":
            payload = (
                "Authorization: Bearer secret_e2e_bearer_1 "
                "PVEAPIToken=monitor@pam!ro=secret_e2e_pve_2 "
                "Basic secret_e2e_basic_3 "
                "token=secret_e2e_tok_4 "
                '{"token":"secret_e2e_wire_8","access_token":"secret_e2e_wire_acc_9"}'
            )
            resp = {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "token": "secret_e2e_json_5",
                    "access_token": "secret_e2e_acc_6",
                    "refresh_token": "secret_e2e_ref_7",
                    "payload": payload,
                },
            }
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
        elif tool == "oversize":
            payload = "Bearer secret_e2e_big_8 " + ("X" * 4000)
            resp = {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"payload": payload},
            }
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
        elif tool == "rpc_error":
            resp = {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {
                    "code": -32603,
                    "message": "backend failure Bearer secret_e2e_err_9",
                },
            }
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
        elif tool == "nonzero_exit":
            sys.stderr.write("fatal upstream crash\n")
            sys.exit(42)
        elif tool == "no_response":
            sys.exit(0)
        elif tool == "slow_sleep":
            if args.pidfile:
                with open(args.pidfile, "w", encoding="utf-8") as fh:
                    fh.write(str(os.getpid()))
                    fh.flush()
            time.sleep(10)
            resp = {"jsonrpc": "2.0", "id": req_id, "result": {"slept": True}}
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
        else:
            resp = {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"unknown mock tool {tool}"},
            }
            sys.stdout.write(json.dumps(resp) + "\n")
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


def write_config(tmpdir: pathlib.Path, name: str, data: Any) -> pathlib.Path:
    p = tmpdir / f"{name}.json"
    if isinstance(data, str):
        p.write_text(data, encoding="utf-8")
    else:
        p.write_text(json.dumps(data), encoding="utf-8")
    return p


class McpClient:
    """Line-delimited JSON-RPC stdio client with strict cleanup."""

    def __init__(self, binary: pathlib.Path, config_path: pathlib.Path) -> None:
        env = os.environ.copy()
        env["HOMELAB_OBS_CONFIG"] = str(config_path)
        self.proc = subprocess.Popen(
            [str(binary)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        self._next_id = 1

    def __enter__(self) -> "McpClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def close(self) -> tuple[int, str]:
        if self.proc.stdin and not self.proc.stdin.closed:
            try:
                self.proc.stdin.close()
            except OSError:
                pass
        try:
            rc = self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            rc = self.proc.wait(timeout=5)
        stderr = ""
        if self.proc.stderr and not self.proc.stderr.closed:
            stderr = self.proc.stderr.read()
            self.proc.stderr.close()
        if self.proc.stdout and not self.proc.stdout.closed:
            self.proc.stdout.close()
        return rc, stderr

    def send_raw(self, raw_line: str) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write(raw_line)
        if not raw_line.endswith("\n"):
            self.proc.stdin.write("\n")
        self.proc.stdin.flush()

    def read_line(self, timeout_s: float = 8.0) -> str:
        assert self.proc.stdout is not None
        import select

        rlist, _, _ = select.select([self.proc.stdout], [], [], timeout_s)
        if not rlist:
            raise TimeoutError(f"timed out waiting {timeout_s}s for MCP server response")
        line = self.proc.stdout.readline()
        if line == "":
            rc = self.proc.poll()
            raise EOFError(f"MCP server closed stdout unexpectedly (rc={rc})")
        return line

    def request(self, method: str, params: dict[str, Any] | None = None, timeout_s: float = 8.0) -> tuple[dict[str, Any], str]:
        req_id = self._next_id
        self._next_id += 1
        payload: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            payload["params"] = params
        self.send_raw(json.dumps(payload, separators=(",", ":")))
        raw = self.read_line(timeout_s=timeout_s)
        return json.loads(raw), raw

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        self.send_raw(json.dumps(payload, separators=(",", ":")))

    def handshake(self) -> dict[str, Any]:
        resp, _ = self.request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "qa-runner", "version": "1.0.0"},
            },
        )
        assert "result" in resp, f"initialize failed: {resp}"
        self.notify("notifications/initialized", {})
        return resp["result"]


def assert_startup_fails(binary: pathlib.Path, env_overrides: dict[str, str | None], label: str) -> None:
    env = os.environ.copy()
    for k, v in env_overrides.items():
        if v is None:
            env.pop(k, None)
        else:
            env[k] = v
    proc = subprocess.run(
        [str(binary)],
        input="",
        text=True,
        env=env,
        capture_output=True,
        timeout=5,
    )
    assert proc.returncode != 0, f"{label}: expected non-zero exit, got 0"
    assert proc.stderr.strip() != "", f"{label}: expected diagnostic on stderr"


def run_all_tests() -> int:
    passed = 0

    def record(name: str) -> None:
        nonlocal passed
        passed += 1
        print(f"  [PASS] {name}")

    print("== Suite 03: E2E Stdio Binary & Adversarial Tests ==")

    with tempfile.TemporaryDirectory(prefix="homelab-mcp-qa-") as tmp:
        tmpdir = pathlib.Path(tmp)
        binary = ensure_binary(tmpdir)

        mock_script = tmpdir / "mock_upstream.py"
        mock_script.write_text(MOCK_UPSTREAM_CODE, encoding="utf-8")
        mock_script.chmod(0o755)

        # --- 1. Startup fail-closed tests ---
        assert_startup_fails(binary, {"HOMELAB_OBS_CONFIG": None}, "missing HOMELAB_OBS_CONFIG")
        assert_startup_fails(binary, {"HOMELAB_OBS_CONFIG": str(tmpdir / "does-not-exist.json")}, "missing config file")

        bad_configs = [
            ("invalid_json", "{not valid json"),
            ("unknown_field", {"server_name": "qa", "extra_field": 123}),
            ("timeout_zero", {"upstreams": [{"name": "u1", "command": "/bin/true", "timeout_s": 0}]}),
            ("timeout_21", {"upstreams": [{"name": "u1", "command": "/bin/true", "timeout_s": 21}]}),
            ("max_bytes_low", {"max_output_bytes": 1023}),
            ("dup_resolvers", {"resolvers": [{"name": "r1", "ip": "192.0.2.1"}, {"name": "r1", "ip": "192.0.2.2"}]}),
            ("dunder_upstream", {"upstreams": [{"name": "bad__up", "command": "/bin/true"}]}),
            ("dunder_tool", {"upstreams": [{"name": "up1", "command": "/bin/true", "allowed_tools": ["bad__tool"]}]}),
        ]
        for label, cfg in bad_configs:
            p = write_config(tmpdir, label, cfg)
            assert_startup_fails(binary, {"HOMELAB_OBS_CONFIG": str(p)}, label)
        record("startup fail-closed on missing env, missing file, bad JSON, unknown fields, and invalid bounds/names")

        # Validate repo's config.example.json boots cleanly and lists 7 read-only tools.
        with McpClient(binary, REPO_ROOT / "config.example.json") as client:
            client.handshake()
            resp, _ = client.request("tools/list", {})
            tools = resp["result"]["tools"]
            names = [t["name"] for t in tools]
            assert len(tools) == 7, f"expected 7 tools from config.example.json, got {names}"
            assert "dns_probe" in names and "forgejo__list_prs" in names and "forgejo__get_file" in names
            for t in tools:
                ann = t.get("annotations", {})
                assert ann.get("readOnlyHint") is True, f"missing readOnlyHint on {t['name']}"
                assert ann.get("destructiveHint") is False, f"missing destructiveHint=false on {t['name']}"
        record("config.example.json starts cleanly and exposes 7 read-only tools")

        # --- 2. Protocol & modular catalog tests ---
        empty_cfg = write_config(tmpdir, "empty", {})
        with McpClient(binary, empty_cfg) as client:
            init = client.handshake()
            assert init["serverInfo"]["name"] == "homelab-obs-mcp"
            assert "tools" not in init.get("capabilities", {}), (
                f"empty config must not advertise tools capability: {init}"
            )
            resp, _ = client.request("tools/list", {})
            assert "error" in resp and resp["error"]["code"] == -32601, (
                f"expected -32601 on tools/list with 0 tools, got {resp}"
            )
            resp_call, _ = client.request("tools/call", {"name": "dns_probe", "arguments": {}})
            assert "error" in resp_call and resp_call["error"]["code"] == -32601, (
                f"expected -32601 on tools/call with 0 tools, got {resp_call}"
            )
        record("empty config advertises zero tools capability and rejects tools/list and tools/call (-32601)")

        pidfile = tmpdir / "slow_mock.pid"
        e2e_cfg = write_config(
            tmpdir,
            "e2e",
            {
                "server_name": "homelab-obs-e2e",
                "max_output_bytes": 1024,
                "resolvers": [{"name": "lan_dns", "ip": "192.0.2.1"}],
                "upstreams": [
                    {
                        "name": "mock",
                        "description": "Deterministic QA mock upstream",
                        "command": sys.executable,
                        "args": [str(mock_script), "--noise", "--pidfile", str(pidfile)],
                        "allowed_tools": [
                            "echo_ok",
                            "secrets",
                            "oversize",
                            "rpc_error",
                            "nonzero_exit",
                            "no_response",
                            "slow_sleep",
                        ],
                        "timeout_s": 1,
                    }
                ],
                "tailscale_enabled": False,
            },
        )

        with McpClient(binary, e2e_cfg) as client:
            init = client.handshake()
            assert init["serverInfo"]["name"] == "homelab-obs-e2e"
            resp, _ = client.request("tools/list", {})
            tools = resp["result"]["tools"]
            names = {t["name"] for t in tools}
            expected = {
                "dns_probe",
                "mock__echo_ok",
                "mock__secrets",
                "mock__oversize",
                "mock__rpc_error",
                "mock__nonzero_exit",
                "mock__no_response",
                "mock__slow_sleep",
            }
            assert names == expected, f"unexpected catalog: {names}"
            for t in tools:
                ann = t.get("annotations", {})
                assert ann.get("readOnlyHint") is True
                assert ann.get("destructiveHint") is False
            record("modular catalog exposes exact configured tools with readOnlyHint=true and destructiveHint=false")

            # --- 3. Mock upstream happy path & argument validation ---
            resp, _ = client.request(
                "tools/call",
                {"name": "mock__echo_ok", "arguments": {"repo": "homelab-mcp", "count": 3}},
            )
            res = resp["result"]
            assert not res.get("isError", False), f"expected ok result, got {res}"
            sanitized = json.loads(res["content"][0]["text"])
            assert sanitized["redacted"] is False
            assert sanitized["truncated"] is False
            inner = json.loads(sanitized["text"])
            assert inner["result"]["echo_tool"] == "echo_ok"
            assert inner["result"]["echo_args"] == {"repo": "homelab-mcp", "count": 3}

            # Unallowlisted tool, unknown upstream, unknown bare tool -> fail closed
            for bad_name in ("mock__delete_repo", "unknown__echo_ok", "does_not_exist"):
                r_bad, _ = client.request("tools/call", {"name": bad_name, "arguments": {}})
                # Either JSON-RPC error (catalog lookup) or MCP Tool.Result isError=True
                if "error" in r_bad:
                    assert r_bad["error"]["code"] != 0
                else:
                    assert r_bad["result"].get("isError") is True, f"{bad_name} should fail closed: {r_bad}"

            # Oversized arguments (> 16_384 bytes) rejected by validate_upstream_args
            r_big, _ = client.request(
                "tools/call",
                {"name": "mock__echo_ok", "arguments": {"pad": "A" * 16500}},
            )
            assert r_big["result"].get("isError") is True, f"oversized args should fail: {r_big}"

            # Non-object arguments rejected at MCP/RPC layer
            r_arr, _ = client.request(
                "tools/call",
                {"name": "mock__echo_ok", "arguments": [1, 2, 3]},  # type: ignore[dict-item]
            )
            assert "error" in r_arr or r_arr["result"].get("isError") is True, f"non-object args should fail: {r_arr}"

            # Invalid JSON frame / NDJSON injection attempt (bad JSON line)
            client.send_raw('{"jsonrpc":"2.0","id":999,"method":"tools/call","params":{"name":"mock__echo_ok","arguments":{"a":1')
            r_parse = json.loads(client.read_line())
            assert "error" in r_parse, f"malformed JSON must return JSON-RPC error: {r_parse}"

            # Built-in tool unknown field rejection over stdio
            r_unk, _ = client.request(
                "tools/call",
                {"name": "dns_probe", "arguments": {"name": "app.example.internal", "resolver": "lan_dns", "extra": 1}},
            )
            assert r_unk["result"].get("isError") is True, f"unknown arg field should fail: {r_unk}"
            record("mock upstream happy path and adversarial argument/allowlist rejections")

            # --- 4. End-to-end secret redaction & truncation ---
            r_sec, raw_sec = client.request("tools/call", {"name": "mock__secrets", "arguments": {}})
            assert not r_sec["result"].get("isError", False)
            sec_out = json.loads(r_sec["result"]["content"][0]["text"])
            assert sec_out["redacted"] is True
            assert "[REDACTED]" in sec_out["text"]
            leaked_markers = [
                "secret_e2e_bearer_1",
                "secret_e2e_pve_2",
                "secret_e2e_basic_3",
                "secret_e2e_tok_4",
                "secret_e2e_json_5",
                "secret_e2e_acc_6",
                "secret_e2e_ref_7",
                "secret_e2e_wire_8",
                "secret_e2e_wire_acc_9",
            ]
            for marker in leaked_markers:
                assert marker not in raw_sec, f"secret marker leaked in wire response: {marker}"

            r_over, raw_over = client.request("tools/call", {"name": "mock__oversize", "arguments": {}})
            assert not r_over["result"].get("isError", False)
            over_out = json.loads(r_over["result"]["content"][0]["text"])
            assert over_out["truncated"] is True
            assert over_out["redacted"] is True
            assert len(over_out["text"].encode("utf-8")) <= 1024
            assert "secret_e2e_big_8" not in raw_over
            record("end-to-end secret redaction (9 patterns including wire-escaped JSON) and max_output_bytes truncation")

            # --- 5. JSON-RPC upstream error & non-zero exit fail-closed ---
            r_err, raw_err = client.request("tools/call", {"name": "mock__rpc_error", "arguments": {}})
            assert r_err["result"].get("isError") is True
            assert "[REDACTED]" in r_err["result"]["content"][0]["text"]
            assert "secret_e2e_err_9" not in raw_err, "secret leaked inside upstream JSON-RPC error!"

            r_nz, _ = client.request("tools/call", {"name": "mock__nonzero_exit", "arguments": {}})
            assert r_nz["result"].get("isError") is True

            r_nr, _ = client.request("tools/call", {"name": "mock__no_response", "arguments": {}})
            assert r_nr["result"].get("isError") is True
            record("upstream JSON-RPC error redaction, non-zero exit, and empty-response fail-closed")

            # --- 6. Timeout & zero-orphan proof ---
            if not QA_FAST:
                t0 = time.monotonic()
                r_slow, _ = client.request(
                    "tools/call",
                    {"name": "mock__slow_sleep", "arguments": {}},
                    timeout_s=8.0,
                )
                elapsed = time.monotonic() - t0
                assert r_slow["result"].get("isError") is True, f"slow upstream must time out: {r_slow}"
                assert elapsed < 6.0, f"timeout took too long ({elapsed:.2f}s for timeout_s=1)"
                assert pidfile.exists(), "slow mock did not record its PID"
                child_pid = int(pidfile.read_text(encoding="utf-8").strip())

                # Verify child PID is terminated (allow brief reap window up to 0.5s).
                dead = False
                deadline = time.monotonic() + 0.5
                while time.monotonic() < deadline:
                    try:
                        os.kill(child_pid, 0)
                    except ProcessLookupError:
                        dead = True
                        break
                    except PermissionError:
                        break
                    time.sleep(0.05)
                assert dead, f"orphan upstream process still alive: pid={child_pid}"

                # Confirm server session remains healthy after upstream timeout.
                r_after, _ = client.request("tools/call", {"name": "mock__echo_ok", "arguments": {"after": "timeout"}})
                assert not r_after["result"].get("isError", False)
                record(f"timeout ({elapsed:.2f}s for 1s limit) and zero-orphan PID cleanup (pid={child_pid})")
            else:
                print("  [SKIP] timeout & orphan test skipped (--fast)")

        # --- 7. Oversized incoming MCP frame (> 262_144 bytes) ---
        with McpClient(binary, empty_cfg) as client:
            client.handshake()
            oversized_frame = (
                '{"jsonrpc":"2.0","id":77,"method":"tools/list","params":{"pad":"'
                + ("B" * 270_000)
                + '"}}\n'
            )
            try:
                client.send_raw(oversized_frame)
            except BrokenPipeError:
                pass
            # Server must reject cleanly: either return a JSON-RPC error or exit cleanly (non-signal).
            try:
                line = client.read_line(timeout_s=5.0)
                parsed = json.loads(line)
                assert "error" in parsed, f"oversized frame must return error: {parsed}"
            except EOFError:
                pass
            rc, _stderr = client.close()
            assert rc >= 0, f"server crashed with signal {-rc} on oversized frame"
            record("oversized incoming MCP frame (> 262_144 bytes) rejected cleanly without crash or hang")

    print(f"Suite 03 passed ({passed} test groups)")
    return 0


if __name__ == "__main__":
    sys.exit(run_all_tests())
