#!/usr/bin/env bash
# Recreate the test repos (with their main and feature branches) from the bundles.
set -euo pipefail
cd "$(dirname "$0")"
for r in sample-shop sample-web; do
  [ -d "$r/.git" ] && { echo "$r already there"; continue; }
  git clone -q "$r.bundle" "$r"
  git -C "$r" config core.autocrlf false
  for b in $(git -C "$r" branch -r | grep -v HEAD | sed 's#origin/##'); do git -C "$r" branch -q -f "$b" "origin/$b" 2>/dev/null || true; done
  printf "review.md\nfindings.json\n" >> "$r/.git/info/exclude"
  echo "$r ready"
done
