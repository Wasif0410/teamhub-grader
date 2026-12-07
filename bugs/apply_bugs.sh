#!/usr/bin/env bash
# Apply the 30 planted bugs (and the visible-test deletions) to a clean copy of the app.
# Usage: bugs/apply_bugs.sh <path-to-clean-app-copy>
# Works whether or not the target is a git repository. Target files are normalized to LF first.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
target="${1:?usage: apply_bugs.sh <app-dir>}"
cd "$target"
patches=("$here"/patches/bug_*.patch "$here/patches/visible_tests.patch")
# Normalize line endings of every file the patches touch (git apply needs exact context).
for p in "${patches[@]}"; do
  for f in $(grep -E '^\+\+\+ b/' "$p" | sed 's#^+++ b/##'); do
    [ -f "$f" ] && sed -i 's/\r$//' "$f"
  done
done
for p in "${patches[@]}"; do
  git apply --check "$p"
done
for p in "${patches[@]}"; do
  git apply "$p"
  echo "applied $(basename "$p")"
done
