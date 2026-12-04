#!/usr/bin/env bash
# Rebuild an episode video: scripts/build.sh ep1 [build.py options]
#   --record        record a new real MCAP from the sim host's bridge first (needs SIM_HOST_ADDR)
#   --sync-layout   re-import foxglove/Ep1 Scout.json into the Foxglove account
#   --recapture [ID ...]  redo all captures, or only the named sources
#   --only-compose  reuse every existing clip and only render the videos
# FFMPEG defaults to the conda env in $FFENV (see README); SIM_HOST_ADDR enables the
# live dashboard and the bridge recording.
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
EP="${1:?usage: build.sh <episode> [options]}"; shift
if [[ -z "${FFMPEG:-}" && -n "${FFENV:-}" ]]; then export FFMPEG="$FFENV/bin/ffmpeg"; fi
if [[ ! -x "$HERE/.venv/bin/python" ]]; then
  uv venv --python 3.12 "$HERE/.venv"
  uv pip install --python "$HERE/.venv/bin/python" -r "$HERE/requirements.txt"
fi
if [[ ! -d "$HERE/node_modules/playwright" ]]; then (cd "$HERE" && npm install --no-audit --no-fund); fi
cd "$HERE/scripts"
exec "$HERE/.venv/bin/python" build.py "$HERE/storyboard/$EP.yaml" "$@"
