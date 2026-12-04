#!/usr/bin/env bash
# Copy the store's scene outputs and renders from the sim host (read-only, over SSH).
#   SIM_HOST       user@address of the sim host (required)
#   SIM_SCENE_DIR  store project directory on the sim host (required)
# Writes work/scene/{scene_manifest.json, inventory_ground_truth.json, inventory.csv,
# catalog.yaml, map/}
# and work/scene/renders/*.png.
set -euo pipefail
: "${SIM_HOST:?set SIM_HOST=user@address of the sim host}"
: "${SIM_SCENE_DIR:?set SIM_SCENE_DIR to the store directory on the sim host}"
HERE="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$HERE/work/scene"
mkdir -p "$DEST/map" "$DEST/renders"
SSH=(-o BatchMode=yes -o ConnectTimeout=10)
scp -q "${SSH[@]}" "$SIM_HOST:$SIM_SCENE_DIR/out/scene_manifest.json" \
    "$SIM_HOST:$SIM_SCENE_DIR/out/inventory_ground_truth.json" \
    "$SIM_HOST:$SIM_SCENE_DIR/out/inventory.csv" "$DEST/"
scp -q "${SSH[@]}" "$SIM_HOST:$SIM_SCENE_DIR/config/catalog.yaml" "$DEST/"
scp -q "${SSH[@]}" "$SIM_HOST:$SIM_SCENE_DIR/out/map/store_map.pgm" \
    "$SIM_HOST:$SIM_SCENE_DIR/out/map/store_map.yaml" "$DEST/map/"
scp -q "${SSH[@]}" "$SIM_HOST:$SIM_SCENE_DIR/docs/media/renders/*.png" "$DEST/renders/"
echo "scene files in $DEST"
