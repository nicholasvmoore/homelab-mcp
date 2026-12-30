#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$REPO_ROOT"

PASS_COUNT=0
fail() {
    echo "  [FAIL] $1" >&2
    exit 1
}
pass() {
    PASS_COUNT=$((PASS_COUNT + 1))
    echo "  [PASS] $1"
}

echo "== Suite 01: Static Security & Public Sanitation =="

# 1. Core package must remain sans-I/O (caps: [])
if ! grep -qE '^[[:space:]]*caps:[[:space:]]*\[\][[:space:]]*$' core/package.blood; then
    fail "core/package.blood does not declare caps: []"
fi
if grep -E '^[[:space:]]*caps:' core/package.blood | grep -qvE '^[[:space:]]*caps:[[:space:]]*\[\][[:space:]]*$'; then
    fail "core/package.blood declares non-empty capabilities"
fi
pass "core/package.blood enforces caps: [] (sans-I/O)"

# 2. Zero unaudited Blood TLS/crypto dependencies
# pkg/http (v0.0.24) transitively locks tls/tls.io even for plaintext loopback use.
# Allow that narrow transitive case only; forbid direct deps and any TLS API usage.
if grep -rnE '"(tls|http\.tls|jwt)"|pkg/(tls|http/tls|jwt)' */package.blood; then
    fail "unaudited Blood TLS/crypto dependency declared in a workspace manifest"
fi
# Only gateway/package.blood may depend on pkg/http, and only for its loopback listener.
if grep -rnE '"(http)"|pkg/http' */package.blood | grep -vE '^gateway/package\.blood:'; then
    fail "pkg/http dependency declared outside gateway/package.blood"
fi
if grep -rnE '\b(http\.Tls|listen_tls|TlsListener|tls\.Config|TlsConfig)\b' core/ cli/ gateway/ ui/ pki/ connect/ store/; then
    fail "unaudited Blood TLS API usage detected in source"
fi
python3 - "$REPO_ROOT" <<'PYTLS'
import json, pathlib, sys
lock = pathlib.Path(sys.argv[1] + "/package.lock").read_text()
# Simple structural check: tls/tls.io entries are allowed only when http is present
# and no other package declares them as deps.
has_http = 'name: "http"' in lock
has_tls = 'name: "tls"' in lock or 'name: "tls.io"' in lock
if has_tls and not has_http:
    raise SystemExit("tls/tls.io present in lockfile without pkg/http")
# Forbid direct non-http deps on tls packages. Parse each LockedDep block
# independently so a package without a deps field cannot consume the next one.
import re
for m in re.finditer(r'LockedDep \{[^}]*\}', lock, re.S):
    block = m.group(0)
    name_m = re.search(r'name:\s*"([^"]+)"', block)
    if not name_m:
        raise SystemExit("malformed LockedDep block without name")
    name = name_m.group(1)
    deps_m = re.search(r'deps:\s*\[([^\]]*)\]', block)
    deps = re.findall(r'"([^"]+)"', deps_m.group(1)) if deps_m else []
    for dep in deps:
        if dep in ("tls", "tls.io", "jwt"):
            if name == "http" and dep in ("tls", "tls.io"):
                continue
            if name == "tls.io" and dep == "tls":
                continue
            raise SystemExit(f"unexpected package {name} depends on {dep}")
PYTLS
pass "zero unaudited direct tls/jwt dependencies; transitive pkg/http tls lock allowed only with no TLS API usage"

# 3. Hardened SSH flags invariant in cli/main.blood
for flag in \
    '"-n"' \
    '"-T"' \
    '"BatchMode=yes"' \
    '"StrictHostKeyChecking=yes"' \
    '"ClearAllForwardings=yes"' \
    '"ForwardAgent=no"' \
    '"ForwardX11=no"' \
    '"PermitLocalCommand=no"'; do
    if ! grep -qF "$flag" cli/main.blood; then
        fail "cli/main.blood missing hardened SSH option $flag"
    fi
done
if grep -rnE 'StrictHostKeyChecking=(no|accept-new)|/bin/sh[[:space:]]+-c' core/ cli/; then
    fail "unsafe SSH or shell invocation detected in core/ or cli/"
fi
pass "cli/main.blood enforces hardened SSH flags and avoids shell execution"

# 4. Strict public-repo sanitation scan (tracked and untracked non-ignored files)
python3 - "$REPO_ROOT" <<'PY'
import pathlib
import re
import subprocess
import sys

root = pathlib.Path(sys.argv[1])
proc = subprocess.run(
    ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
    cwd=root,
    check=True,
    capture_output=True,
    text=True,
)
excluded_prefixes = (".agents/rules/", ".opencode/", ".forgejo/")

# Construct PEM regex without embedding the literal CI grep trigger.
pem_pat = re.compile("BEGIN.*" + "PRIVATE" + " KEY")
rfc1918_192 = re.compile(r"(?:^|[^0-9.])192\.168\.\d{1,3}\.\d{1,3}(?:[^0-9.]|$)")
rfc1918_10 = re.compile(r"(?:^|[^0-9.])10\.\d{1,3}\.\d{1,3}\.\d{1,3}(?:[^0-9.]|$)")
rfc1918_172 = re.compile(r"(?:^|[^0-9.])172\.(?:1[6-9]|2\d|3[0-1])\.\d{1,3}\.\d{1,3}(?:[^0-9.]|$)")
cgnat_100 = re.compile(r"(?:^|[^0-9.])100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}(?:[^0-9.]|$)")

checks = [
    ("PEM private key", pem_pat),
    ("RFC 1918 192.168/16 address", rfc1918_192),
    ("RFC 1918 10/8 address", rfc1918_10),
    ("RFC 1918 172.16/12 address", rfc1918_172),
    ("Tailscale CGNAT 100.64/10 address", cgnat_100),
]

hits = []
for rel in proc.stdout.splitlines():
    if not rel or rel.startswith(excluded_prefixes):
        continue
    p = root / rel
    if not p.is_file():
        continue
    raw = p.read_bytes()
    if b"\x00" in raw:
        continue
    text = raw.decode("utf-8", errors="replace")
    for lineno, line in enumerate(text.splitlines(), 1):
        for label, pat in checks:
            if pat.search(line):
                hits.append(f"{rel}:{lineno}: {label}")

if hits:
    for h in hits:
        print(f"  [FAIL] public sanitation hit: {h}", file=sys.stderr)
    sys.exit(1)
PY
pass "public-repo sanitation scan clean (zero private IPs, CGNAT IPs, or private keys)"

# 5. Validate config.example.json structure and sanitation
python3 - "$REPO_ROOT/config.example.json" <<'PY'
import json
import pathlib
import sys

p = pathlib.Path(sys.argv[1])
data = json.loads(p.read_text(encoding="utf-8"))
assert isinstance(data, dict), "config.example.json root must be an object"
for key in ("server_name", "max_output_bytes", "resolvers", "prometheus", "proxmox", "probes", "upstreams", "tailscale_enabled"):
    assert key in data, f"config.example.json missing expected key: {key}"
assert 1024 <= data["max_output_bytes"] <= 262144
for u in data["upstreams"]:
    assert 1 <= u.get("timeout_s", 20) <= 20
PY
pass "config.example.json parses cleanly and satisfies schema bounds"

# 6. No orphan markdown docs (all non-root docs outside .agents/ must be linked from README.md)
python3 - "$REPO_ROOT" <<'PY'
import pathlib
import subprocess
import sys

root = pathlib.Path(sys.argv[1])
readme = (root / "README.md").read_text(encoding="utf-8")
proc = subprocess.run(
    ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
    cwd=root,
    check=True,
    capture_output=True,
    text=True,
)
skip = {"README.md", "AGENTS.md"}
orphans = []
for rel in proc.stdout.splitlines():
    if not rel.endswith(".md") or rel in skip or rel.startswith((".agents/", ".opencode/")):
        continue
    if rel not in readme:
        orphans.append(rel)

if orphans:
    for o in orphans:
        print(f"  [FAIL] orphan markdown doc not linked from README.md: {o}", file=sys.stderr)
    sys.exit(1)
PY
pass "zero orphan markdown docs (all docs linked from README.md)"

echo "Suite 01 passed ($PASS_COUNT checks)"
