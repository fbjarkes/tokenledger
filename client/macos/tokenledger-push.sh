#!/usr/bin/env bash
# Run from the repo checkout. Reads <repo>/url and <repo>/auth-header (both gitignored).
set -euo pipefail
export PATH="$HOME/.bun/bin:$PATH"          # launchd's PATH doesn't include bun
ROOT=$(cd "$(dirname "$0")/../.." && pwd)     # no readlink -f: not portable on macOS
VER="20.1.2"                                  # pin the ccusage version

out=$(mktemp); trap 'rm -f "$out"' EXIT
bun x "ccusage@$VER" daily --json > "$out"  # if ccusage fails, nothing is posted
curl -fsS --retry 5 --retry-all-errors --max-time 30 \
  -H @"$ROOT/auth-header" \
  -H 'Content-Type: application/json' \
  --data-binary @"$out" "$(cat "$ROOT/url")"
