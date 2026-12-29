#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$REPO_ROOT"

export PATH="$HOME/.blood/bin:/usr/local/bin:$PATH"
if ! command -v blood >/dev/null 2>&1; then
    echo "  [FAIL] blood toolchain not found in PATH" >&2
    exit 1
fi

PASS_COUNT=0
pass() {
    PASS_COUNT=$((PASS_COUNT + 1))
    echo "  [PASS] $1"
}

echo "== Suite 02: Blood Core Proofs, Typecheck, Property Sweep & Build =="

# 1. Fetch packages and ensure package.lock is untouched
blood pkg fetch >/dev/null
git diff --exit-code package.lock >/dev/null
pass "blood pkg fetch succeeded and package.lock is unchanged"

# 2. Full workspace typecheck
blood check
pass "blood check passed"

# 3. Full Blood test suite (deterministic + default-seed property tests)
TEST_OUT="$(blood test)"
echo "$TEST_OUT" | tail -n 5
SUMMARY_LINE="$(echo "$TEST_OUT" | grep -E '^ok ' | tail -n 1 || true)"
if [ -z "$SUMMARY_LINE" ]; then
    echo "  [FAIL] unexpected blood test summary output" >&2
    exit 1
fi
pass "blood test passed ($SUMMARY_LINE)"

# 4. Multi-seed randomized property sweep
if [ "${QA_FAST:-0}" = "1" ]; then
    SEED_RANGE="1:8"
else
    SEED_RANGE="1:64"
fi
SEED_OUT="$(blood test --seeds "$SEED_RANGE")"
SEED_SUMMARY="$(echo "$SEED_OUT" | grep -E '^ok ' | tail -n 1 || true)"
if [ -z "$SEED_SUMMARY" ]; then
    echo "  [FAIL] unexpected blood test --seeds summary output" >&2
    exit 1
fi
pass "blood test --seeds $SEED_RANGE passed ($SEED_SUMMARY)"

# 5. Build CLI binary into QA_BIN or temporary directory (never leave stray binary in repo)
OWN_TMP=""
cleanup() {
    if [ -n "$OWN_TMP" ] && [ -d "$OWN_TMP" ]; then
        rm -rf "$OWN_TMP"
    fi
}
trap cleanup EXIT

if [ -n "${QA_BIN:-}" ]; then
    OUT_BIN="$QA_BIN"
else
    OWN_TMP="$(mktemp -d)"
    OUT_BIN="$OWN_TMP/homelab-obs-mcp"
fi

blood build homelab_obs_mcp.main -o "$OUT_BIN"
if [ ! -x "$OUT_BIN" ] || [ ! -s "$OUT_BIN" ]; then
    echo "  [FAIL] compiled binary missing or not executable: $OUT_BIN" >&2
    exit 1
fi
pass "blood build homelab_obs_mcp.main succeeded (clean temp output)"

echo "Suite 02 passed ($PASS_COUNT stages)"
