#!/usr/bin/env bash
set -euo pipefail
url=$1 token=$2 db=$3
curl -fsS -H "Authorization: Bearer $token" -H 'Content-Type: application/json' \
  --data-binary @"$(dirname "$0")/ccusage-sample.json" "$url"; echo
tmp=$(mktemp); trap 'rm -f "$tmp"' EXIT
curl -fsSo "$tmp" "$db"
sqlite3 "$tmp" 'SELECT host, COUNT(*), ROUND(SUM(totalCost),2) FROM daily GROUP BY host'
