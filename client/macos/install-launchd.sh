#!/usr/bin/env bash
# Installs a launchd job that runs tokenledger-push.sh daily at 23:xx (random minute).
# Run it from a normal Terminal session (it needs the GUI launch domain).
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
LABEL="local.fbjarkes.tokenledger-push"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$HOME/.cache/tokenledger-push.log"
MIN=$((RANDOM % 60))                          # random minute so hosts don't all post at once

for f in url auth-header; do
  [[ -s "$ROOT/$f" ]] || { echo "missing $ROOT/$f — see README (Setup, step 4)" >&2; exit 1; }
done

mkdir -p "$HOME/.cache"
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>$LABEL</string>
    <key>ProgramArguments</key>
    <array>
        <string>$ROOT/client/macos/tokenledger-push.sh</string>
    </array>
    <key>StartCalendarInterval</key>
    <dict>
        <key>Hour</key><integer>23</integer>
        <key>Minute</key><integer>$MIN</integer>
    </dict>
    <key>StandardOutPath</key><string>$LOG</string>
    <key>StandardErrorPath</key><string>$LOG</string>
</dict>
</plist>
EOF

# bootstrap fails on an already-loaded label; bootout first so this is rerunnable
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Installed $LABEL: daily at 23:$(printf '%02d' "$MIN"), logging to $LOG"
echo "Force one run now: launchctl kickstart -k gui/$(id -u)/$LABEL"
