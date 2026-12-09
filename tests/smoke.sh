#!/usr/bin/env bash
# Usage: tests/smoke.sh <ingest-url> <auth-header-file> <db-url>
# <auth-header-file> holds one line, `Authorization: Bearer <token>` (like a host's `auth-header`), so the
# token never appears in shell history or in curl's command line.
set -euo pipefail
url=$1 header=$2 db=$3
[ -r "$header" ] || { echo "can't read $header" >&2; exit 1; }
curl -fsS -H @"$header" -H 'Content-Type: application/json' \
  --data-binary @"$(dirname "$0")/ccusage-sample.json" "$url"; echo
tmp=$(mktemp); trap 'rm -f "$tmp"' EXIT
curl -fsSo "$tmp" "$db"
sqlite3 "$tmp" 'SELECT host, COUNT(*), ROUND(SUM(totalCost),2) FROM daily GROUP BY host'
