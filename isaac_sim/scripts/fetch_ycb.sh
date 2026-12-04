#!/usr/bin/env bash
# Download the YCB products named in config/catalog.yaml into usd/vendor/ycb.
#
# Source: the Isaac Sim 5.1 asset library (Isaac/Props/YCB/Axis_Aligned), which
# redistributes models from the YCB Object and Model Set (CC BY 4.0,
# https://www.ycbbenchmarks.com). Each object is one USD file plus one colour
# texture. Re-running skips files that are already present.
#
#   scripts/fetch_ycb.sh            # needs curl and network access
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ROOT="${ISAAC_ASSET_ROOT:-https://omniverse-content-production.s3-us-west-2.amazonaws.com/Assets/Isaac/5.1}"
SRC="${ROOT}/Isaac/Props/YCB/Axis_Aligned"
DEST="${PROJECT_DIR}/usd/vendor/ycb/Axis_Aligned"
mkdir -p "${DEST}/Materials/Textures"

names=$(grep -o 'asset: [0-9A-Za-z_]*' "${PROJECT_DIR}/config/catalog.yaml" | awk '{print $2}' | sort -u)
for name in ${names}; do
  for rel in "${name}.usd" "Materials/Textures/${name}_COLOR.png"; do
    if [[ ! -s "${DEST}/${rel}" ]]; then
      curl -fsSL -o "${DEST}/${rel}.part" "${SRC}/${rel}"
      mv "${DEST}/${rel}.part" "${DEST}/${rel}"
      echo "fetched ${rel}"
    fi
  done
done
cat > "${PROJECT_DIR}/usd/vendor/ycb/SOURCE.txt" <<EOF
YCB Object and Model Set, CC BY 4.0 (https://www.ycbbenchmarks.com).
USD conversions from the NVIDIA Isaac Sim 5.1 asset library:
${SRC}
EOF
echo "YCB assets in ${DEST}"
