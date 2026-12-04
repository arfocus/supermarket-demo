#!/usr/bin/env bash
# Start one part of a robot's navigation stack once the simulator is running:
#
#   scripts/run_nav.sh nav       Nav2 (MAP_SOURCE=slam: RTAB-Map's map; static: the store map)
#   scripts/run_nav.sh slam      RTAB-Map SLAM
#   scripts/run_nav.sh explore   frontier exploration (explore_lite)
#
# Runs in the nav2 image (docker compose services nav2, slam, explore). Nodes
# stay inactive until /clock advances, so this waits for /clock to move first.
# The params file for the mode is rendered into /tmp, where it can be read
# back: __NS__ becomes the namespace (NAV_NAMESPACE, default go2_01), and every
# node's block is nested under the namespace key so the namespaced nodes
# (/<ns>/controller_server, ...) find their parameters.
set -eo pipefail
source /opt/ros/jazzy/setup.bash
if [[ -f /opt/explore_ws/install/setup.bash ]]; then
  source /opt/explore_ws/install/setup.bash
fi
set -u
MODE="${1:-nav}"
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
NS="${NAV_NAMESPACE:-go2_01}"
case "${MODE}" in
  nav)     SRC=go2_nav2.yaml;    LAUNCH=go2_nav.launch.py ;;
  slam)    SRC=go2_rtabmap.yaml; LAUNCH=go2_slam.launch.py ;;
  explore) SRC=go2_explore.yaml; LAUNCH=go2_explore.launch.py ;;
  *) echo "usage: run_nav.sh nav|slam|explore" >&2; exit 2 ;;
esac
PARAMS="/tmp/${MODE}_${NS}.yaml"
sed "s/__NS__/${NS}/g" "${PROJECT_DIR}/nav2/params/${SRC}" \
  | python3 -c 'import sys, yaml; print(yaml.safe_dump({sys.argv[1]: yaml.safe_load(sys.stdin)}, sort_keys=False))' "${NS}" \
  > "${PARAMS}"
echo "[${MODE}] waiting for /clock to advance"
python3 - <<'PY'
import rclpy
from rosgraph_msgs.msg import Clock
rclpy.init()
node = rclpy.create_node("wait_for_clock")
seen = []
node.create_subscription(Clock, "/clock", lambda m: seen.append(m.clock.sec + m.clock.nanosec * 1e-9), 10)
while len(seen) < 2 or seen[-1] <= seen[0]:
    rclpy.spin_once(node, timeout_sec=1.0)
print(f"/clock at {seen[-1]:.2f} s")
PY
ARGS=(namespace:="${NS}" params_file:="${PARAMS}")
if [[ "${MODE}" != nav ]]; then
  exec ros2 launch "${PROJECT_DIR}/nav2/launch/${LAUNCH}" "${ARGS[@]}"
fi
ARGS+=(map_source:="${MAP_SOURCE:-slam}" map:="${PROJECT_DIR}/out/map/store_map.yaml")
# A lifecycle transition that times out under load is not retried, and the
# stack then never activates. Relaunch until the navigation lifecycle manager
# reports its nodes active, then stay with that launch.
for attempt in 1 2 3 4 5; do
  LOG="/tmp/nav_launch_${attempt}.log"
  setsid ros2 launch "${PROJECT_DIR}/nav2/launch/${LAUNCH}" "${ARGS[@]}" > >(tee "${LOG}") 2>&1 &
  pid=$!
  for _ in $(seq 1 90); do
    if grep -q "lifecycle_manager_navigation.*Managed nodes are active" "${LOG}" 2>/dev/null; then
      echo "[nav] attempt ${attempt}: Nav2 active"
      wait "${pid}"
      exit $?
    fi
    sleep 1
  done
  echo "[nav] attempt ${attempt}: not active after 90 s, relaunching"
  kill -INT -- "-${pid}" 2>/dev/null || true
  sleep 5
  kill -KILL -- "-${pid}" 2>/dev/null || true
done
echo "[nav] Nav2 did not come up" >&2
exit 1
