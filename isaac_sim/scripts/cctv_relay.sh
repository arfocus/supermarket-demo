#!/usr/bin/env bash
# Relay the store's cameras for consumers on other hosts. Runs in the cctv-relay
# container (docker compose --profile relay up cctv-relay), on the sim host.
#
# For every CCTV camera and every robot camera in out/scene_manifest.json it republishes
#   <image_topic>               raw rgb8, 2.76 MB a frame at 1280 x 720
# as
#   <image_topic>/compressed    sensor_msgs/CompressedImage, JPEG
# and, unless FOXGLOVE=0, serves the topics matching FOXGLOVE_TOPIC_WHITELIST
# over WebSocket on FOXGLOVE_PORT. Clients may publish only on topics matching
# FOXGLOVE_CLIENT_TOPIC_WHITELIST (goals, velocity commands, missions).
#
# Raw frames reach this relay over UDP on the sim host itself, where bandwidth
# is not a problem; only the compressed stream needs to cross the network.
set -eo pipefail
# ROS setup scripts read unset variables, so -u is turned on only after it.
source /opt/ros/jazzy/setup.bash
set -u
# The store's robot meshes, so the bridge can serve package://store_description/... to clients.
export AMENT_PREFIX_PATH="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/ros/store_description:${AMENT_PREFIX_PATH}"
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MANIFEST="${MANIFEST:-${PROJECT_DIR}/out/scene_manifest.json}"
JPEG_QUALITY="${JPEG_QUALITY:-80}"

topics=$(python3 -c 'import json,sys
m = json.load(open(sys.argv[1]))
for c in m["cameras"]:
    print(c["image_topic"])
for r in m.get("robots", []):
    for s in r.get("sensors", []):
        if s["type"] == "camera":
            print(s["topic"])' "${MANIFEST}")
pids=()
for topic in ${topics}; do
  name="relay_$(echo "${topic}" | tr '/' '_' | sed 's/^_//')"
  ros2 run image_transport republish --ros-args -r __node:="${name}" \
      -p in_transport:=raw -p out_transport:=compressed \
      -p "out.compressed.jpeg_quality:=${JPEG_QUALITY}" \
      -r in:="${topic}" -r out/compressed:="${topic}/compressed" &
  pids+=($!)
  echo "[relay] ${topic} -> ${topic}/compressed"
done
# Compressed images only (raw frames stay on the sim host), robot state, Nav2's
# maps, plans (the controller's local plan is received_global_plan with its
# lookahead point and collision arc), footprints and goal status, TF and the
# clock. include_hidden lets the action status topics (/<ns>/..._action/status) through.
DEFAULT_TOPICS="['/clock', '/tf', '/tf_static', '.*/compressed', '.*/camera_info', \
'/[a-z0-9_]+/(odom|joint_states|imu|lidar/points|map|plan|goal_pose|cmd_vel|mission|polygon_stop)', \
'/[a-z0-9_]+/(received_global_plan|lookahead_point|lookahead_collision_arc)', \
'/rosout', '/[a-z0-9_]+/(robot_description|behavior_tree_log|cmd_vel_nav|cmd_vel_smoothed|explore/frontiers)', \
'/[a-z0-9_]+/(global|local)_costmap/(costmap|published_footprint)', \
'/[a-z0-9_]+/navigate_to_pose/_action/status']"
DEFAULT_CLIENT_TOPICS="['/[a-z0-9_]+/(goal_pose|cmd_vel|mission)']"
if [[ "${FOXGLOVE:-1}" != 0 ]]; then
  ros2 launch foxglove_bridge foxglove_bridge_launch.xml port:="${FOXGLOVE_PORT:-8790}" address:=0.0.0.0 \
      topic_whitelist:="${FOXGLOVE_TOPIC_WHITELIST:-${DEFAULT_TOPICS}}" \
      client_topic_whitelist:="${FOXGLOVE_CLIENT_TOPIC_WHITELIST:-${DEFAULT_CLIENT_TOPICS}}" include_hidden:=true &
  pids+=($!)
  echo "[relay] foxglove_bridge on ws://0.0.0.0:${FOXGLOVE_PORT:-8790}"
fi
trap 'kill "${pids[@]}" 2>/dev/null' INT TERM
wait -n "${pids[@]}"
