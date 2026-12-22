#!/bin/sh
# Starts the tracker's server when you log in, so the schedule runs: prices and a snapshot daily, the statement
# check monthly from the 20th. Usage: scripts/login_agent.sh install | remove | stop | start
set -e
LABEL=local.fintrack.server
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
BACKEND="$(cd "$(dirname "$0")/.." && pwd)"
UV="$(command -v uv)"

case "$1" in
install)
  mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
  cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>WorkingDirectory</key><string>$BACKEND</string>
  <key>ProgramArguments</key>
  <array><string>$UV</string><string>run</string><string>uvicorn</string><string>app.main:app</string><string>--port</string><string>8000</string></array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>INBOX_SYNC_ENABLED</key><string>1</string>
    <key>EPF_AUTOFILL_ON_STARTUP</key><string>1</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$HOME/Library/Logs/fintrack.log</string>
  <key>StandardErrorPath</key><string>$HOME/Library/Logs/fintrack.log</string>
</dict>
</plist>
PLIST
  launchctl bootstrap "gui/$(id -u)" "$PLIST"
  echo "Installed. The server runs now and at each login. Log: ~/Library/Logs/fintrack.log" ;;
remove)
  launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
  rm -f "$PLIST"
  echo "Removed." ;;
stop)   # before running a development server on port 8000
  launchctl bootout "gui/$(id -u)/$LABEL" && echo "Stopped until the next login, or until: scripts/login_agent.sh start" ;;
start)
  launchctl bootstrap "gui/$(id -u)" "$PLIST" && echo "Started." ;;
*)
  echo "Usage: $0 install | remove | stop | start" >&2; exit 2 ;;
esac
