#!/usr/bin/env bash
# Start the twin server (which also serves the built web UI).
#
#   scripts/run.sh                 mock data on the sample store, http://localhost:8090
#   scripts/run.sh store           mock data on the real scene outputs (config/supermarket_mock.yaml)
#   scripts/run.sh sim             live data via the sim host's foxglove_bridge (config/sim.yaml;
#                                  set TWIN_BRIDGE_URL=ws://<sim-host-address>:8790)
#   scripts/run.sh sim-dds         live data over ROS 2 DDS (config/sim_dds.yaml)
#   scripts/run.sh path/to/x.yaml  any other config
#
# Flags:
#   --dev         also run the Vite dev server with hot reload (port 5180, proxies to the server)
#   --build       rebuild the web UI even if web/dist exists
#   --background  detach; the PID goes to .run/server.pid and the log to .run/server.log
#
# First run creates server/.venv and installs the web dependencies.
# Stop a background server with scripts/stop.sh.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CONFIG="$ROOT/config/mock.yaml"
DEV=0 BUILD=0 BG=0
for arg in "$@"; do
  case "$arg" in
    --dev) DEV=1 ;;
    --build) BUILD=1 ;;
    --background) BG=1 ;;
    mock) CONFIG="$ROOT/config/mock.yaml" ;;
    store) CONFIG="$ROOT/config/supermarket_mock.yaml" ;;
    sim) CONFIG="$ROOT/config/sim.yaml" ;;
    sim-dds) CONFIG="$ROOT/config/sim_dds.yaml" ;;
    *.yaml|*.yml) CONFIG="$(realpath "$arg")" ;;
    *) echo "unknown argument: $arg" >&2; exit 2 ;;
  esac
done

# Python environment. --system-site-packages lets the venv see rclpy from a sourced ROS 2 install.
if [[ ! -x "$ROOT/server/.venv/bin/python" ]]; then
  echo "[run] creating server/.venv"
  if command -v uv >/dev/null; then
    uv venv --python /usr/bin/python3 --system-site-packages "$ROOT/server/.venv"
    uv pip install --python "$ROOT/server/.venv/bin/python" -r "$ROOT/server/requirements.txt"
  else
    python3 -m venv --system-site-packages "$ROOT/server/.venv"
    "$ROOT/server/.venv/bin/pip" install -r "$ROOT/server/requirements.txt"
  fi
fi

# Web UI.
if [[ ! -d "$ROOT/web/node_modules" ]]; then (cd "$ROOT/web" && npm install --no-audit --no-fund); fi
if [[ $BUILD == 1 || ! -f "$ROOT/web/dist/index.html" ]]; then (cd "$ROOT/web" && npm run build); fi

# A ros2 source needs rclpy: source the ROS 2 install unless one is already active.
if grep -qE '^source:\s*ros2' "$CONFIG" && [[ -z "${ROS_DISTRO:-}" ]]; then
  for d in /opt/ros/jazzy /opt/ros/humble /opt/ros/*; do
    if [[ -f "$d/setup.bash" ]]; then set +u; source "$d/setup.bash"; set -u; break; fi
  done
fi

mkdir -p "$ROOT/.run"
cd "$ROOT/server"
PORT="${TWIN_PORT:-$(grep -E '^\s+port:' "$CONFIG" | head -1 | awk '{print $2}')}"
echo "[run] config $CONFIG"
echo "[run] console at http://localhost:${PORT:-8090}"
if [[ $DEV == 1 ]]; then
  (cd "$ROOT/web" && TWIN_BACKEND="http://127.0.0.1:${PORT:-8090}" npx vite) &
  echo "[run] dev UI at http://localhost:${TWIN_WEB_PORT:-5180}"
  trap 'kill 0' EXIT
fi
if [[ $BG == 1 ]]; then
  setsid .venv/bin/python -m twin_server.main --config "$CONFIG" > "$ROOT/.run/server.log" 2>&1 &
  echo $! > "$ROOT/.run/server.pid"
  echo "[run] server PID $(cat "$ROOT/.run/server.pid"), log .run/server.log"
else
  .venv/bin/python -m twin_server.main --config "$CONFIG"
fi
