#!/usr/bin/env bash
# Serve the mock world through a local foxglove_bridge, to test the bridge source without the simulator:
#
#   tools/local_bridge/run_local_bridge.sh [--fps 5]     # bridge on ws://127.0.0.1:8790
#   TWIN_BRIDGE_URL=ws://127.0.0.1:8790 scripts/run.sh sim
#
# Bridge and mock publisher run in one container (Docker needed, no local ROS), on a private DDS
# domain with localhost-only discovery. Ctrl-C stops it.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
docker build -q -t twin-dashboard/local-bridge:jazzy "$ROOT/tools/local_bridge" >/dev/null
exec docker run --rm --name twin-local-bridge --network host \
  -e ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-87}" -e ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST \
  -e FOXGLOVE_PORT="${FOXGLOVE_PORT:-8790}" \
  -v "$ROOT/server:/app/server:ro" -v "$ROOT/config:/app/config:ro" -v "$ROOT/fixtures:/app/fixtures:ro" \
  twin-dashboard/local-bridge:jazzy --config ../config/supermarket_mock.yaml --transport compressed "$@"
