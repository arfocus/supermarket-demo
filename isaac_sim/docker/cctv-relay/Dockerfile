# ROS 2 Jazzy relay for the CCTV cameras: JPEG republishers (image_transport
# compressed plugin) and foxglove_bridge. See scripts/cctv_relay.sh.
FROM ros:jazzy-ros-base
RUN apt-get update && apt-get install -y --no-install-recommends \
        ros-jazzy-foxglove-bridge ros-jazzy-image-transport ros-jazzy-image-transport-plugins \
    && apt-get clean
