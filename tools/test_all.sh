#!/usr/bin/env bash
# Run every Photon package suite in dependency order.
#   tools/test_all.sh        LLVM backend
#   tools/test_all.sh --c    C backend
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
# Dependency order (BIBLE §2): core first, harness last.
packages=(photon_core photon_test photon_layout)
status=0
for pkg in "${packages[@]}"; do
  dir="$root/packages/$pkg"
  if [ ! -d "$dir" ]; then
    # A missing package is a failure: CI must never pass without running it.
    echo "== $pkg: MISSING package directory $dir" >&2
    status=1
    continue
  fi
  echo "== $pkg ${1:-}"
  if ! (cd "$dir" && NO_COLOR=1 freak test "$@"); then
    status=1
  fi
done
exit $status
