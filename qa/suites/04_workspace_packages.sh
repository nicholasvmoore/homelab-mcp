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

echo "== Suite 04: Workspace Package Tests (store/ui/pki/connect) =="

# Snapshot /tmp/homelab-* entries so we only flag leftovers created by this suite.
# Exclude the run.sh-owned QA_TMPDIR (mktemp -t homelab-mcp-qa-XXXXXX) which is
# intentionally live during suite execution.
BEFORE_LEFTOVERS="$(mktemp)"
AFTER_LEFTOVERS="$(mktemp)"
cleanup_snapshots() {
    rm -f "$BEFORE_LEFTOVERS" "$AFTER_LEFTOVERS"
}
trap cleanup_snapshots EXIT

list_homelab_tmp() {
    find /tmp -maxdepth 1 \( -name 'homelab-*' -o -name 'homelab_obs_*' \) -print 2>/dev/null \
        | while IFS= read -r p; do
            # Ignore the qa runner's own temp dir (and anything inside it).
            if [ -n "${QA_TMPDIR:-}" ] && { [ "$p" = "$QA_TMPDIR" ] || [[ "$p" == "$QA_TMPDIR"/* ]]; }; then
                continue
            fi
            # Ignore other live qa runner temp dirs to avoid false positives when suites run concurrently.
            base="$(basename "$p")"
            if [[ "$base" == homelab-mcp-qa-* ]] || [[ "$base" == homelab-mcp-bug16-* ]]; then
                continue
            fi
            printf '%s\n' "$p"
        done | sort -u
}

list_homelab_tmp > "$BEFORE_LEFTOVERS"

# Targeted package test runs (each package includes the named security/robustness
# proofs called out in the QA README).
for pkg in homelab_obs_store homelab_obs_ui homelab_obs_pki homelab_obs_connect; do
    OUT="$(blood test "$pkg")"
    echo "$OUT" | tail -n 5
    SUMMARY_LINE="$(echo "$OUT" | grep -E '^ok ' | tail -n 1 || true)"
    if [ -z "$SUMMARY_LINE" ]; then
        echo "  [FAIL] unexpected blood test summary for $pkg" >&2
        exit 1
    fi
    if echo "$SUMMARY_LINE" | grep -Eq 'failed=[1-9]|refused=[1-9]'; then
        echo "  [FAIL] $pkg reported failures/refusals: $SUMMARY_LINE" >&2
        exit 1
    fi
    pass "blood test $pkg ($SUMMARY_LINE)"
done

# Confirm the specific security/robustness proofs named by the QA plan are present.
assert_test_present() {
    local pkg="$1"
    local needle="$2"
    local label="$3"
    local listing
    listing="$(blood test "$pkg" --list 2>&1)"
    if ! echo "$listing" | grep -Fq "$needle"; then
        echo "  [FAIL] missing $label ($needle)" >&2
        exit 1
    fi
    pass "$label present"
}

assert_test_present homelab_obs_store \
    "store: real file WAL DB has zero idle disk writes and checkpoint_and_backup produces readable DB" \
    "store WAL zero-idle-writes + 0600 backup proof"
assert_test_present homelab_obs_pki \
    "inspect_cert_pem cannot be spoofed by crafted SAN with embedded newlines" \
    "PKI OpenSSL SAN-injection defense proof"
assert_test_present homelab_obs_pki \
    "validate_cn and validate_san_uri reject injection characters" \
    "PKI CN/SAN validation proof"
assert_test_present homelab_obs_connect \
    "check_key_permissions refuses 0644 and 0640 and accepts 0600" \
    "connect 0600 key permission refusal proof"
assert_test_present homelab_obs_ui \
    "XSS payloads are escaped across all views in both text and attribute contexts" \
    "Style G XSS escaping proof"
assert_test_present homelab_obs_ui \
    "all 7 views render valid HTML5 with expected Style G/H landmarks and strict CSP" \
    "Style G strict CSP/landmark proof"

# Zero leftover /tmp/homelab-* files from this suite (excluding live QA runner dirs).
list_homelab_tmp > "$AFTER_LEFTOVERS"
NEW_LEFTOVERS="$(comm -13 "$BEFORE_LEFTOVERS" "$AFTER_LEFTOVERS" || true)"
if [ -n "$NEW_LEFTOVERS" ]; then
    echo "  [FAIL] leftover /tmp/homelab-* files after workspace package tests:" >&2
    echo "$NEW_LEFTOVERS" >&2
    exit 1
fi
pass "zero leftover /tmp/homelab-* files (excluding live QA runner temp dirs)"

echo "Suite 04 passed ($PASS_COUNT checks)"
