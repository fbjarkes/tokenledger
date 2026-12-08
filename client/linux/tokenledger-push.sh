#!/usr/bin/env bash
set -euo pipefail
export PATH="$HOME/.bun/bin:$PATH"          # cron's PATH doesn't include bun
CFG="$HOME/.config/tokenledger"
VER="X.Y.Z"                                  # pin the ccusage version

out=$(mktemp); trap 'rm -f "$out"' EXIT
bun x "ccusage@$VER" daily --json > "$out"  # if ccusage fails, nothing is posted
curl -fsS --retry 5 --retry-all-errors --max-time 30 \
  -H @"$CFG/auth-header" \
  -H 'Content-Type: application/json' \
  --data-binary @"$out" "$(cat "$CFG/url")"
