#!/usr/bin/env bash
# Compile the Blood example packages when the 0.0.30 toolchain is on PATH.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if ! command -v blood >/dev/null 2>&1; then
  echo "blood not on PATH; skip compile" >&2
  exit 0
fi
echo "using $(blood --version)"
for dir in purchase-allowed purchase-pay purchase-email; do
  echo "== blood check $dir =="
  (cd "$ROOT/examples/$dir" && blood check)
done
echo "example packages compile"
