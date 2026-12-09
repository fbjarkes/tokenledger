#!/usr/bin/env bash
# Usage: scripts/new-host-token.sh <host-name>
# Needs: openssl, sha256sum, uv. Prints a new token for the host and adds its SHA-256 hash to host_tokens.json.
set -euo pipefail
host=${1:?usage: $0 <host-name>}
root=$(cd "$(dirname "$0")/.." && pwd)
token=$(openssl rand -hex 32)
hash=$(printf %s "$token" | sha256sum | cut -d' ' -f1)
uv run --no-project python - "$root/host_tokens.json" "$hash" "$host" <<'PY'
import json, sys
path, digest, host = sys.argv[1:]
tokens = json.load(open(path))
if host in tokens.values():
    sys.exit(f"host {host!r} already has a token; remove its line first to rotate it")
tokens[digest] = host
json.dump(tokens, open(path, "w"), indent=2, sort_keys=True)
open(path, "a").write("\n")
PY
echo "Added $host to host_tokens.json. Redeploy the backend, then put this token on the host:"
echo "$token"
