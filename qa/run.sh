#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
QA_DIR="$REPO_ROOT/qa"
SUITES_DIR="$QA_DIR/suites"

QA_FAST=0
TARGET_SUITE=""
CHECK_KNOWN_BUGS=0

usage() {
    cat <<'EOF'
Usage: ./qa/run.sh [--fast] [--suite <name>] [--check-known-bugs]

Options:
  --fast              Skip slower multi-seed sweeps and timeout sleep checks.
  --suite <name>      Run a single matching suite (for example: 01_static_security,
                      02_blood_core, or 03_e2e_stdio).
  --check-known-bugs  Run opt-in regression probes for the fixed Forgejo issue
                      #16 and report PASS/FIXED or OPEN status without failing the baseline
                      run.
  -h, --help          Show this help text.
EOF
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --fast)
            QA_FAST=1
            shift
            ;;
        --suite)
            if [ "$#" -lt 2 ]; then
                echo "error: --suite requires a suite name" >&2
                exit 2
            fi
            TARGET_SUITE="$2"
            shift 2
            ;;
        --check-known-bugs)
            CHECK_KNOWN_BUGS=1
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "error: unknown option: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

export QA_FAST
export PATH="$HOME/.blood/bin:/usr/local/bin:$PATH"

QA_TMPDIR="$(mktemp -d -t homelab-mcp-qa-XXXXXX)"
export QA_BIN="$QA_TMPDIR/homelab-obs-mcp"
cleanup() {
    rm -rf "$QA_TMPDIR"
}
trap cleanup EXIT

now_ms() {
    python3 -c 'import time; print(int(time.monotonic() * 1000))'
}

format_ms() {
    python3 - "$1" <<'PY'
import sys
ms = int(sys.argv[1])
print(f"{ms / 1000:.2f}s")
PY
}

# Collect matching suites in deterministic numbered order.
SUITES=()
for f in "$SUITES_DIR"/[0-9][0-9]_*; do
    [ -e "$f" ] || continue
    base="$(basename "$f")"
    stem="${base%.*}"
    if [ -n "$TARGET_SUITE" ]; then
        if [ "$base" != "$TARGET_SUITE" ] && [ "$stem" != "$TARGET_SUITE" ]; then
            continue
        fi
    fi
    SUITES+=("$f")
done

if [ "${#SUITES[@]}" -eq 0 ]; then
    echo "error: no QA suites matched '${TARGET_SUITE}'" >&2
    exit 2
fi

NAMES=()
STATUSES=()
DURATIONS=()
OVERALL_FAILED=0
TOTAL_START="$(now_ms)"

for suite in "${SUITES[@]}"; do
    base="$(basename "$suite")"
    stem="${base%.*}"
    t0="$(now_ms)"
    rc=0
    case "$suite" in
        *.sh)
            bash "$suite" || rc=$?
            ;;
        *.py)
            python3 "$suite" || rc=$?
            ;;
        *)
            "$suite" || rc=$?
            ;;
    esac
    t1="$(now_ms)"
    elapsed="$(format_ms $((t1 - t0)))"
    NAMES+=("$stem")
    DURATIONS+=("$elapsed")
    if [ "$rc" -eq 0 ]; then
        STATUSES+=("PASS")
    else
        STATUSES+=("FAIL (exit $rc)")
        OVERALL_FAILED=1
    fi
    echo ""
done

if [ "$CHECK_KNOWN_BUGS" -eq 1 ]; then
    t0="$(now_ms)"
    python3 "$QA_DIR/known_bugs.py"
    t1="$(now_ms)"
    elapsed="$(format_ms $((t1 - t0)))"
    NAMES+=("known_bugs (#16)")
    STATUSES+=("INFO")
    DURATIONS+=("$elapsed")
    echo ""
fi

TOTAL_END="$(now_ms)"
TOTAL_ELAPSED="$(format_ms $((TOTAL_END - TOTAL_START)))"

echo "================================================================"
printf "%-28s %-16s %s\n" "SUITE" "STATUS" "TIME"
echo "----------------------------------------------------------------"
for i in "${!NAMES[@]}"; do
    printf "%-28s %-16s %s\n" "${NAMES[$i]}" "${STATUSES[$i]}" "${DURATIONS[$i]}"
done
echo "----------------------------------------------------------------"
printf "%-28s %-16s %s\n" "TOTAL" "$( [ "$OVERALL_FAILED" -eq 0 ] && echo "PASS" || echo "FAIL" )" "$TOTAL_ELAPSED"
echo "================================================================"

exit "$OVERALL_FAILED"
