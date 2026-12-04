#!/usr/bin/env bash
# Keep isaac_sim/ in this repo and the Isaac Sim project on the sim host in step.
#
# Usage:
#   scripts/sim_sync.sh pull [--delete]   sim host -> isaac_sim/
#   scripts/sim_sync.sh push [--delete]   isaac_sim/ -> sim host
#   scripts/sim_sync.sh diff              list what a push would change (dry run)
#
# The sim host's address and project directory come from scripts/sim.env
# (git-ignored, copy scripts/sim.env.example) or from the environment:
#   SIM_HOST  ssh destination, for example user@host
#   SIM_DIR   project directory on the sim host, relative to the remote home
#
# Large or machine-local files stay on the sim host and are never copied in
# either direction: MCAP recordings, downloaded vendor assets (usd/vendor/,
# fetched by scripts/fetch_ycb.sh), Isaac Sim logs, caches and .env.
# --delete removes files on the receiving side that the sending side lacks.
# The excluded paths are protected from --delete.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOCAL_DIR="$HERE/../isaac_sim"

if [[ -f "$HERE/sim.env" ]]; then
  # shellcheck disable=SC1091
  source "$HERE/sim.env"
fi
: "${SIM_HOST:?set SIM_HOST in scripts/sim.env or the environment}"
: "${SIM_DIR:?set SIM_DIR in scripts/sim.env or the environment}"

EXCLUDES=(
  --exclude 'recordings/'
  --exclude 'usd/vendor/'
  --exclude 'sim/logs/'
  --exclude '__pycache__/'
  --exclude 'node_modules/'
  --exclude '.env'
  --exclude '*.etli'
)
RSYNC=(rsync -a --info=stats1 -e 'ssh -o BatchMode=yes' "${EXCLUDES[@]}")

mode="${1:-}"
extra=()
if [[ "${2:-}" == "--delete" ]]; then
  extra=(--delete)
fi

case "$mode" in
  pull)
    mkdir -p "$LOCAL_DIR"
    "${RSYNC[@]}" "${extra[@]}" "$SIM_HOST:$SIM_DIR/" "$LOCAL_DIR/"
    ;;
  push)
    "${RSYNC[@]}" "${extra[@]}" "$LOCAL_DIR/" "$SIM_HOST:$SIM_DIR/"
    ;;
  diff)
    "${RSYNC[@]}" --dry-run --itemize-changes "$LOCAL_DIR/" "$SIM_HOST:$SIM_DIR/"
    ;;
  *)
    sed -n '2,8p' "$0"
    exit 2
    ;;
esac
