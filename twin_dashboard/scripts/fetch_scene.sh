#!/usr/bin/env bash
# Copy the simulator's scene outputs from the sim host into fixtures/<name>/ (read-only on the sim host).
#
#   SIM_HOST=<user@sim-host-address> SIM_SCENE_DIR=<path to the scene project on the sim host> \
#     scripts/fetch_scene.sh [name]
#
# name defaults to "supermarket". Copies out/scene_manifest.json, out/inventory_ground_truth.json
# and CONTRACT.md when present. Uses SSH in batch mode, so key-based login must already work.
set -euo pipefail
: "${SIM_HOST:?set SIM_HOST, e.g. user@<sim-host-address>}"
: "${SIM_SCENE_DIR:?set SIM_SCENE_DIR to the scene project directory on the sim host}"
NAME="${1:-supermarket}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$ROOT/fixtures/$NAME"
mkdir -p "$DEST"
for f in out/scene_manifest.json out/inventory_ground_truth.json CONTRACT.md; do
  if scp -q -o BatchMode=yes "$SIM_HOST:$SIM_SCENE_DIR/$f" "$DEST/" 2>/dev/null; then
    echo "copied $f"
  else
    echo "missing $f (skipped)"
  fi
done
python3 -c "import json,sys; m=json.load(open(sys.argv[1])); print('scene', m['scene_id'], '·', len(m['shelves']), 'shelves ·', len(m['cameras']), 'cameras')" "$DEST/scene_manifest.json"
