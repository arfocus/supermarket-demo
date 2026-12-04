#!/usr/bin/env bash
# Start foxglove_bridge on 127.0.0.1:$FOXGLOVE_PORT and the mock publisher; arguments go to the publisher.
source /opt/ros/jazzy/setup.bash
ros2 run foxglove_bridge foxglove_bridge --ros-args -p port:="${FOXGLOVE_PORT:-8790}" -p address:=127.0.0.1 &
cd /app/server
exec python3 -m twin_server.mock_ros_publisher "$@"
