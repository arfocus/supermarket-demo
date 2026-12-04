# ROS 2 Jazzy with Nav2, RTAB-Map and frontier exploration, for the store's
# navigation stacks (nav2/, scripts/run_nav.sh).
FROM ros:jazzy-ros-base
RUN apt-get update && apt-get install -y --no-install-recommends \
        ros-jazzy-navigation2 ros-jazzy-nav2-bringup ros-jazzy-rtabmap-ros \
        ros-jazzy-rosbag2-storage-mcap \
        git build-essential python3-colcon-common-extensions \
    && apt-get clean
# explore_lite (frontier exploration) has no Jazzy package: built from the
# m-explore-ros2 port at a fixed commit (BSD licence).
ARG EXPLORE_COMMIT=326cf8a0b487c34246bb8f3326afbcd69576dc60
RUN mkdir -p /opt/explore_ws/src && cd /opt/explore_ws/src \
    && git clone https://github.com/robo-friends/m-explore-ros2.git \
    && cd m-explore-ros2 && git checkout ${EXPLORE_COMMIT} \
    && cd /opt/explore_ws && . /opt/ros/jazzy/setup.sh \
    && colcon build --packages-up-to explore_lite --cmake-args -DCMAKE_BUILD_TYPE=Release \
    && rm -rf build log
