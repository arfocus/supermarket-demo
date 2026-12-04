#!/usr/bin/env bash
# Stop a server started with scripts/run.sh --background.
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PIDFILE="$ROOT/.run/server.pid"
if [[ -f "$PIDFILE" ]] && kill "$(cat "$PIDFILE")" 2>/dev/null; then
  echo "stopped server $(cat "$PIDFILE")"
else
  echo "no running server recorded in $PIDFILE"
fi
rm -f "$PIDFILE"
